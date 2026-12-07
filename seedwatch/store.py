"""Junta qBittorrent + histórico dos *arr e decide a origem de cada torrent."""
import os
import threading
import time
import urllib.parse

from . import arr
from .qbit import Qbit

ARR_REFRESH = int(os.environ.get("ARR_REFRESH_SECONDS", "300"))

# domínio do tracker/comentário -> nome do indexador, quando o domínio do tracker
# não bate com o do site (ex.: RuTracker anuncia em *.t-ru.org)
ALIASES = {
    "t-ru.org": "RuTracker.org",
    "rutracker.org": "RuTracker.org",
    "rutracker.cc": "RuTracker.org",
    "rutracker.net": "RuTracker.org",
    "archive.org": "Internet Archive",
}

KEEP = ("hash", "name", "size", "total_size", "progress", "state", "ratio", "uploaded",
        "downloaded", "upspeed", "dlspeed", "eta", "num_seeds", "num_leechs",
        "num_complete", "num_incomplete", "added_on", "completion_on", "seeding_time",
        "save_path", "content_path", "category", "tags", "private", "last_activity",
        "amount_left", "time_active")


def host_of(url):
    try:
        return (urllib.parse.urlparse(url).hostname or "").lower()
    except ValueError:
        return ""


class Store:
    def __init__(self):
        self.qbit = Qbit()
        self.lock = threading.Lock()
        self.grabs = {}          # HASH -> grab do *arr
        self.prow_indexers = {}  # id -> {name, privacy, domains}
        self.prow_grabs = {}     # titulo normalizado -> grab do prowlarr
        self.apps = {}           # nome -> {port, url_base} (pra links na UI)
        self.arr_errors = {}
        self.arr_at = 0
        self.tracker_cache = {}  # hash -> host do 1º tracker (torrent parado vem com tracker "")
        self._refreshing = False

    # ---------- histórico dos *arr
    def refresh_arr(self):
        with self.lock:
            if self._refreshing:
                return
            self._refreshing = True
        try:
            grabs, errors, apps = {}, {}, {}
            indexers, pgrabs = self.prow_indexers, self.prow_grabs
            for name in ("radarr", "sonarr", "lidarr", "prowlarr"):
                app = arr.load_app(name)
                if not app:
                    continue
                apps[name] = {"port": app["port"], "url_base": app["url_base"]}
                try:
                    if name == "prowlarr":
                        indexers, pgrabs = arr.prowlarr_data(app)
                    else:
                        grabs.update(arr.arr_grabs(app))
                except Exception as e:  # noqa: BLE001 - app fora do ar não derruba o resto
                    errors[name] = str(e)
            with self.lock:
                self.grabs, self.prow_indexers, self.prow_grabs = grabs, indexers, pgrabs
                self.apps, self.arr_errors, self.arr_at = apps, errors, time.time()
        finally:
            with self.lock:
                self._refreshing = False

    def refresh_arr_async(self):
        threading.Thread(target=self.refresh_arr, daemon=True).start()

    def loop(self):
        while True:
            self.refresh_arr()
            time.sleep(ARR_REFRESH)

    # ---------- origem
    def _tracker_host(self, t):
        if t.get("tracker"):
            return host_of(t["tracker"])
        h = t["hash"]
        if h not in self.tracker_cache:
            host = ""
            try:
                for tr in self.qbit.trackers(h):
                    url = tr.get("url", "")
                    if url.startswith("**"):  # [DHT] / [PeX] / [LSD]
                        continue
                    host = host_of(url)
                    if host:
                        break
            except Exception:  # noqa: BLE001
                return ""
            self.tracker_cache[h] = host
        return self.tracker_cache[h]

    def _indexer_by_domain(self, host):
        if not host:
            return None
        reg = arr.registrable(host)
        if reg in ALIASES:
            alias = ALIASES[reg]
            for ix in self.prow_indexers.values():
                if ix["name"] and ix["name"].lower() == alias.lower():
                    return ix
            return {"name": alias, "privacy": None}
        for ix in self.prow_indexers.values():
            if reg in ix["domains"]:
                return ix
        return None

    def _privacy_of(self, name):
        for ix in self.prow_indexers.values():
            if ix["name"] == name:
                return ix["privacy"]
        return None

    def resolve(self, t):
        h = t["hash"].upper()
        grab = self.grabs.get(h)
        pgrab = self.prow_grabs.get(arr.norm_title(t.get("name")))
        tracker = self._tracker_host(t)
        comment = t.get("comment") or ""
        comment_url = comment if comment.startswith("http") else None

        name = (grab or {}).get("indexer") or (pgrab or {}).get("indexer")
        how = "arr" if grab and grab.get("indexer") else ("prowlarr" if name else None)
        privacy = self._privacy_of(name) if name else None
        if not name:
            for host in (host_of(comment_url) if comment_url else "", tracker):
                ix = self._indexer_by_domain(host)
                if ix:
                    name, privacy, how = ix["name"], ix.get("privacy"), "tracker"
                    break
        if not name:
            how = "tracker"
            if t.get("private"):
                name = arr.registrable(tracker) if tracker else "Privado (desconhecido)"
                privacy = "private"
            else:
                name = "Público (DHT/trackers abertos)"
                privacy = "public"
        if not privacy:
            privacy = "private" if t.get("private") else "public"

        link = comment_url or (grab or {}).get("info_url") or (pgrab or {}).get("info_url")
        if grab:
            via = grab["item"]["label"]
        elif pgrab:
            via = "Prowlarr (manual)"
        else:
            via = "Manual"
        return {
            "name": name,
            "privacy": privacy,
            "how": how,
            "tracker": tracker,
            "link": link,
            "via": via,
            "item": (grab or {}).get("item"),
            "grabbed_at": (grab or {}).get("grabbed_at") or (pgrab or {}).get("grabbed_at"),
        }

    # ---------- API
    def snapshot(self):
        torrents = self.qbit.torrents()
        if any(t["hash"].upper() not in self.grabs for t in torrents) and time.time() - self.arr_at > 60:
            self.refresh_arr_async()
        out = []
        for t in torrents:
            row = {k: t.get(k) for k in KEEP}
            row["origin"] = self.resolve(t)
            out.append(row)
        try:
            transfer = self.qbit.transfer()
        except Exception:  # noqa: BLE001
            transfer = {}
        return {
            "torrents": out,
            "transfer": {k: transfer.get(k) for k in ("dl_info_speed", "up_info_speed",
                                                      "dl_info_data", "up_info_data",
                                                      "connection_status")},
            "apps": self.apps,
            "arr_errors": self.arr_errors,
            "arr_at": self.arr_at,
            "now": time.time(),
        }

    def files(self, h):
        torrents = [t for t in self.qbit.torrents() if t["hash"] == h.lower()]
        if not torrents:
            return None
        t = torrents[0]
        rows, unique, linked, missing = [], 0, 0, 0
        for f in self.qbit.files(h):
            info = stat_file(os.path.join(t["save_path"], f["name"]))
            if info is None:
                missing += 1
            elif info["nlink"] > 1:
                linked += 1
            else:
                unique += 1
            rows.append({"name": f["name"], "size": f["size"], "progress": f["progress"],
                         "nlink": info["nlink"] if info else None})
        return {"hash": h, "name": t["name"], "save_path": t["save_path"], "files": rows,
                "linked": linked, "unique": unique, "missing": missing}

    def action(self, action, hashes, delete_files=False):
        q = self.qbit
        if action == "stop":
            q.stop(hashes)
        elif action == "start":
            q.start(hashes)
        elif action == "recheck":
            q.recheck(hashes)
        elif action == "reannounce":
            q.reannounce(hashes)
        elif action == "delete":
            q.delete(hashes, bool(delete_files))
            for h in hashes:
                self.tracker_cache.pop(h.lower(), None)
        else:
            raise ValueError(f"ação desconhecida: {action}")


def _path_candidates(path):
    """O qBit fala em /12tb/...; aqui o disco pode estar em /media/12tb/..."""
    yield path
    for pair in filter(None, os.environ.get("PATH_MAP", "").split(",")):
        src, _, dst = pair.partition("=")
        if src and path.startswith(src.rstrip("/") + "/"):
            yield dst.rstrip("/") + path[len(src.rstrip("/")):]
    yield "/media" + path


def stat_file(path):
    for p in _path_candidates(path):
        try:
            st = os.stat(p)
            return {"nlink": st.st_nlink, "path": p}
        except OSError:
            continue
    return None
