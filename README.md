# seedwatch

Painel do qBittorrent pro ZimaOS: mostra **de onde veio cada torrent** e deixa gerenciar o seed.

- **Origem**: indexador informado pelo histórico do Radarr/Sonarr/Lidarr; se não houver, grab manual do Prowlarr (casando pelo título); se não, o domínio do tracker/comentário casado com os indexadores do Prowlarr (com apelidos tipo `t-ru.org` → RuTracker). Torrent público sem pista vira "Público".
- Cards por origem (quantidade, tamanho, enviado, ratio médio) que filtram a lista; filtro por app e estado; busca; ordenação.
- Link pra página do torrent no site e pro filme/série/artista no *arr.
- Pausar/retomar, reanunciar, verificar e remover (em lote também). Antes de apagar arquivos, confere no disco se eles têm hardlink na biblioteca.

Sem dependências (Python stdlib). Lê as API keys do `config.xml` de cada app (montado read-only).

| Env | Padrão |
|---|---|
| `PORT` | `8995` |
| `QBIT_URL` | `http://<IP da LAN>:8181` |
| `QBIT_USER` / `QBIT_PASS` | vazio (WebUI com bypass pra sub-rede) |
| `ARR_CONFIG_DIR` | `/appdata` (`<app>/config/config.xml`) |
| `ARR_REFRESH_SECONDS` | `300` |
| `PATH_MAP` | vazio; ex.: `/12tb=/media/12tb` (o padrão já tenta `/media` + caminho) |

Rodar local: `ARR_CONFIG_DIR=/DATA/AppData python3 -m seedwatch`
