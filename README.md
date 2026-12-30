> [!IMPORTANT]
> **Fork personale di [realbestia1/EasyProxy](https://github.com/realbestia1/EasyProxy).**
> Questo fork nasce dal lavoro originale esclusivamente per ottimizzazioni, miglioramenti e personalizzazioni.
> È un progetto esclusivamente personale e a scopo didattico: non è affiliato all'autore originale, non offre istanze pubbliche né supporto.
> Il codice originale e i relativi crediti appartengono ai rispettivi autori. Questo fork si usa solo con Docker: per Windows, Termux e Hugging Face serve il progetto originale.
> Le differenze di ogni versione sono in [`CHANGELOG.md`](CHANGELOG.md).
>
> **Di partenza sono attivi solo gli estrattori per film e serie.** Gli altri, e servizi come Tor, NordVPN, WireGuard o il browser per le verifiche Cloudflare, si accendono in Settings → Active Features. `ppv`, `ntv`, `embedst`, `timstreams` e il tunnel Cloudflare non sono disponibili; i link `vidfast` passano da `movy`.

**Immagine Docker del fork** (solo `linux/amd64`): `ghcr.io/lightwalker01/easyproxy`

| Tag | Contenuto |
| :--- | :--- |
| `latest` | Ramo `hardened`, stabile |
| `vX.Y.Z-hN` | Versione rilasciata: `X.Y.Z` è l'ultima di EasyProxy esaminata, `N` il progressivo del fork |
| `vX.Y.Z-hN-beta.B` | Anteprima della versione `vX.Y.Z-hN`, da un ramo di lavoro. Le più vecchie vengono rimosse |
| `beta` | L'ultima anteprima pubblicata |

---

# 🚀 EasyProxy

**Universal HLS/M3U8 Proxy & Stream Extractor**
A powerful, lightweight proxy server designed to handle HLS, M3U8, and DASH (MPD) streams. It includes specialized extractors for popular streaming services, DRM support, and an integrated DVR system.

[![Python](https://img.shields.io/badge/Python-3.8+-blue.svg)](https://python.org)
[![Docker](https://img.shields.io/badge/Docker-Ready-blue.svg)](https://docker.com)
[![License](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

---

## ✨ Features

- **🌐 Universal Proxy**: Seamlessly handles HLS, M3U8, MPD (DASH), and static video files.
- **🔓 DRM Support**: ClearKey decryption via legacy mode.
- **🔐 Specialized Extractors**: Native support for Vavoo, DaddyliveHD, Sportsonline, VixSrc, DoodStream, and more.
- **📼 Integrated DVR**: Record live streams while watching or schedule background recordings.
- **🛠️ Playlist Builder**: Web interface to combine, manage, and proxy entire M3U playlists.

---

## 🚀 Quick Start

### 🐳 Docker (Recommended)
The Docker image includes EasyProxy plus integrated CF Turnstile Solver for maximum compatibility. 

To run the container and persist config/recordings on your host machine, mount the `/data` directory:

```bash
docker run -d -p 7860:7860 -v ./data:/data -e API_PASSWORD='change_me' -e ADMIN_PASSWORD='change_me' --name EasyProxy ghcr.io/lightwalker01/easyproxy:latest
```

*Access the dashboard at `http://localhost:7860`*

---

## 📦 Deployment Options

| Method | Description |
| :--- | :--- |
| **Docker** | Standard `docker build .` uses the single `Dockerfile` with solvers included. |
| **Docker Compose** | Run the complete stack (Proxy + Solvers) with `docker-compose up -d`. |

---

## ⚙️ Configuration

Most configuration settings (including Cloudflare WARP, DVR, and Proxy settings) are now managed directly from the **Admin Panel** at `http://localhost:7860/admin`.

Only basic environment variables need to be set in your `.env` file or container settings:

| Variable | Description | Default |
| :--- | :--- | :--- |
| `PORT` | Server port | `7860` |
| `API_PASSWORD` | Password to protect the proxy API and the API-facing pages (builder, URL generator, recordings). Use a long random value; `docker-compose.yml` refuses to start without it and `ADMIN_PASSWORD` | not set |
| `ADMIN_PASSWORD` | Password for the admin panel and `/api/admin/*`. When set, it overrides `API_PASSWORD` for admin access | `API_PASSWORD` |

### 🛡️ Cloudflare WARP Integration
The Docker image includes a pinned WARP registration script and `wireproxy`, providing a
userspace WireGuard SOCKS5 relay. The generated profile is saved in `/data/warp.conf`
and reused on subsequent starts.
It requires no `NET_ADMIN`, privileged mode, `/dev/net/tun`, kernel module, or
sysctl.

You can enable and configure WARP, customize the excluded domains list, and enter your license key directly from the **Admin Panel**.

### 🧭 NordVPN, Custom WireGuard & TorProxy

EasyProxy supports multiple local SOCKS5 proxies running in parallel alongside Cloudflare WARP (`127.0.0.1:1080`). Each service runs its own isolated process, port, and log stream. Bind addresses can be customized directly in the panel.

| Panel | Profile Source | Default Endpoint |
| :--- | :--- | :--- |
| `/admin/nordvpn` | NordLynx profile generated via NordVPN access token | `socks5h://127.0.0.1:1081` |
| `/admin/wireguard` | Custom pasted WireGuard configuration | `socks5h://127.0.0.1:1082` |
| `/admin/torproxy` | Tor client managed by EasyProxy | `socks5h://127.0.0.1:9050` |

---

#### 🧅 Tor Features & Behavior
* **On-Demand:** Pre-installed; starts only when activated from `/admin/torproxy`.
* **Static Circuits:** Automatic rotation is suppressed up to Tor's 30-day limit. Click **Request new IP** for a manual `NEWNYM`.
* **Geo-Pinning:** Live country lists are fetched via Onionoo. Selecting an exit country pins the circuit to that country until manually refreshed.
* **Use Case:** TCP-only. Best suited for specific route targeting rather than primary streaming traffic.

#### ⚡ Route Speed Testing
Admin speed tests perform real TCP throughput measurements via `curl` across all routes (including **Direct**):
* Displays verified egress IP.
* Strictly avoids fallback to alternative routes.
* Runs dedicated 10-second download and 10-second upload tests per route.

#### ⚙️ WireGuard Profile Parsing
Pasted profiles are auto-sanitized before the interface is created:
* **Missing parameters filled:** `DNS` (`1.1.1.1`), `MTU` (`1420`), `PersistentKeepalive` (`25`).
* **Stripped elements:** IPv6 addresses and `wg-quick` directives (`Table`, `PostUp`, `PostDown`, etc.).
* **Limitation:** Endpoints are strictly TCP-only (UDP is not proxied).


### 🧩 FlareSolverr
The Docker image includes FlareSolverr, Chromium, and Xvfb, operating entirely on-demand to optimize resource usage:
* **On-Demand Execution:** Launched only when a Cloudflare challenge is detected, and terminates immediately after completion.
* **Route Integration:** Inherits the currently selected proxy or WARP route.
* **Session Handover:** Automatically captures and applies the resulting cookies and User-Agent.
* **Fail-Closed Security:** If WARP is active and the solver route is unavailable, requests fail closed rather than falling back to a direct connection.

---

## 📖 API Usage
For detailed API documentation and testing, use the built-in **Interactive Docs** available at:
- `http://localhost:7860/docs` (Swagger UI)
- `http://localhost:7860/redoc` (ReDoc)

### 📺 Streaming Proxy
Prefix any stream URL with the proxy endpoint to handle headers and DRM.
```
http://localhost:7860/proxy/manifest.m3u8?url=<URL>
```
**Options:**
- `&clearkey=KID:KEY`: Provide keys for DASH streams.
- `&warp=off`: Force the request to bypass the WARP VPN and use the server's real IP (Direct Connection).
- `&proxy=off|torproxy|nordvpn|cwg`: Bypass all configured proxies (`off`) or force the whole stream through Tor (`torproxy`), NordVPN (`nordvpn`) or the custom WireGuard tunnel (`cwg`). Omit for automatic routing.
- `&host=<HOST>`: Force a specific extractor instead of auto-detection (e.g., `&host=vavoo`).
- `&max_res=true`: Serve only the highest video variant.
- `&h_<Header Name>=<Value>`: Pass custom headers (e.g., `&h_User-Agent=VLC`).

### 🔍 Stream Extractor
Extract direct video links from supported websites.
```
http://localhost:7860/extractor/video?d=<URL>&redirect_stream=true
```
*Tip: Open `http://localhost:7860/extractor` in your browser for a list of all parameters and supported hosts.*

### 📼 DVR & Recordings
Manage your recordings via the `/recordings` web UI or API.
- `/record?url=<URL>&name=<NAME>`: Start recording and watch simultaneously.
- Optional parameters: `extractor=<HOST>` (force a specific extractor instead of auto-detection), `max_res=1` (record only the highest video variant), `duration=<SECONDS>`, `key_id=<KID>&key=<KEY>` (ClearKey DRM), `proxy=off|torproxy|nordvpn|cwg` (bypass or force a proxy route).
- `/api/recordings/start`: Trigger a background recording (JSON body accepts the same options: `extractor`, `max_res`).

---

## 🛠️ Integrated Tools
- **Playlist Builder** (`/builder`): A visual tool to create custom M3U playlists with proxied links.
- **Server Info** (`/info`): Check status, public IP, and version information.

---

## 🤝 Contributing
Contributions are welcome!
1. **Fork** the repository.
2. **Commit** your changes (features, extractors, or bug fixes).
3. **Open a Pull Request** to the main branch.

*Found a bug? Open an [Issue](https://github.com/realbestia1/EasyProxy/issues)!*

---

## 📄 License
Distributed under the MIT License. See `LICENSE` for more information.

<div align="center">
  <p><b>⭐ If this project helped you, please give it a star! ⭐</b></p>
</div>
