"""Histórico de grabs do Radarr/Sonarr/Lidarr e do Prowlarr.

As API keys são lidas do config.xml de cada app (montado read-only), então
nada precisa ser configurado à mão e a chave nunca sai do servidor.
"""
import json
import os
import re
import urllib.parse
import urllib.request

CONFIG_DIR = os.environ.get("ARR_CONFIG_DIR", "/appdata")

APPS = {
    # nome: (versão da api, params extras do /history, rótulo)
    "radarr": ("v3", {"includeMovie": "true"}, "Radarr"),
    "sonarr": ("v3", {"includeSeries": "true"}, "Sonarr"),
    "lidarr": ("v1", {"includeArtist": "true", "includeAlbum": "true"}, "Lidarr"),
    "prowlarr": ("v1", {}, "Prowlarr"),
}


def _xml_value(xml, tag):
    m = re.search(rf"<{tag}>([^<]*)</{tag}>", xml)
    return m.group(1).strip() if m else ""


def load_app(name):
    path = os.path.join(CONFIG_DIR, name, "config", "config.xml")
    try:
        with open(path, encoding="utf-8") as fh:
            xml = fh.read()
    except OSError:
        return None
    key = _xml_value(xml, "ApiKey")
    port = _xml_value(xml, "Port")
    if not key or not port:
        return None
    base = _xml_value(xml, "UrlBase")
    if base and not base.startswith("/"):
        base = "/" + base
    host = os.environ.get("ARR_HOST", "127.0.0.1")
    return {"name": name, "key": key, "port": int(port), "url_base": base.rstrip("/"),
            "url": f"http://{host}:{port}{base.rstrip('/')}"}


def _get(app, path, params=None):
    ver = APPS[app["name"]][0]
    url = f"{app['url']}/api/{ver}/{path}"
    if params:
        url += "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"X-Api-Key": app["key"]})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())


def norm_title(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def strip_prowlarr(name):
    return re.sub(r"\s*\(Prowlarr\)\s*$", "", name or "").strip() or None


def arr_grabs(app):
    """{HASH: {...}} com o grab mais recente de cada download."""
    name = app["name"]
    data = _get(app, "history", {"eventType": 1, "pageSize": 10000,
                                 "sortKey": "date", "sortDirection": "descending",
                                 **APPS[name][1]})
    out = {}
    for rec in data.get("records", []):
        h = (rec.get("downloadId") or "").upper()
        if not h or h in out:
            continue
        d = rec.get("data") or {}
        item = {"app": name, "label": APPS[name][2], "port": app["port"]}
        if name == "radarr" and rec.get("movie"):
            m = rec["movie"]
            item["title"] = f"{m.get('title')} ({m.get('year')})" if m.get("year") else m.get("title")
            item["path"] = f"{app['url_base']}/movie/{m.get('titleSlug') or m.get('tmdbId')}"
        elif name == "sonarr" and rec.get("series"):
            s = rec["series"]
            item["title"] = s.get("title")
            item["path"] = f"{app['url_base']}/series/{s.get('titleSlug')}"
        elif name == "lidarr" and rec.get("artist"):
            a = rec["artist"]
            alb = (rec.get("album") or {}).get("title")
            item["title"] = f"{a.get('artistName')} — {alb}" if alb else a.get("artistName")
            item["path"] = f"{app['url_base']}/artist/{a.get('foreignArtistId')}"
        out[h] = {
            "indexer": strip_prowlarr(d.get("indexer")),
            "info_url": d.get("infoUrl") or None,
            "release_group": d.get("releaseGroup") or None,
            "grabbed_at": rec.get("date"),
            "item": item,
        }
    return out


def prowlarr_data(app):
    """Indexadores (id -> nome/domínios/privacidade) e grabs por título normalizado."""
    indexers = {}
    for ix in _get(app, "indexer"):
        domains = set()
        for u in (ix.get("indexerUrls") or []) + (ix.get("legacyUrls") or []):
            host = urllib.parse.urlparse(u).hostname
            if host:
                domains.add(registrable(host))
        indexers[ix["id"]] = {"name": ix.get("name"), "privacy": ix.get("privacy"),
                              "domains": sorted(domains)}
    grabs = {}
    data = _get(app, "history", {"eventType": 1, "pageSize": 10000,
                                 "sortKey": "date", "sortDirection": "descending"})
    for rec in data.get("records", []):
        d = rec.get("data") or {}
        key = norm_title(d.get("grabTitle"))
        if not key or key in grabs or not rec.get("successful", True):
            continue
        ix = indexers.get(rec.get("indexerId"), {})
        grabs[key] = {"indexer": ix.get("name"), "info_url": d.get("url") or None,
                      "source": d.get("source"), "grabbed_at": rec.get("date")}
    return indexers, grabs


def registrable(host):
    """tracker.bj-share.info -> bj-share.info (heurística das 2 últimas partes,
    com exceção pra sufixos tipo .com.br)."""
    parts = (host or "").lower().strip(".").split(".")
    if len(parts) >= 3 and parts[-2] in ("com", "net", "org", "co") and len(parts[-1]) == 2:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])
