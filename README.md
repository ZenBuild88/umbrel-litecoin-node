# Litecoin App Store

An [umbrelOS community app store](https://github.com/getumbrel/umbrel-community-app-store). The store id is `litecoin`, and every app id in this repository starts with that prefix.

| | |
| --- | --- |
| Store URL | `https://github.com/ZenBuild88/umbrel-litecoin-node` |
| Store id | `litecoin` (shown as Litecoin App Store) |
| Apps | Litecoin Node (`litecoin-node`), Fulcrum (LTC) Electrum Server (`litecoin-electrs`), RiverGauge (`litecoin-rivergauge`) |

This store's apps use static addresses in the `10.21.27.x` block of
`umbrel_main_network` (the official Umbrel store apps use `10.21.21.x`–`22.x`),
so both stores can run on the same device without address collisions.

## Litecoin Node

| | |
| --- | --- |
| App id | `litecoin-node` |
| App name | Litecoin Node |
| Litecoin Core | `litecoinproject/litecoin-core:0.21.5.8` |
| Litecoin digest | `sha256:49e3a8a41631fd7d15184014bdb5db3971faada9a00e73ad38593a60871e5067` |
| Dashboard | `ghcr.io/zenbuild88/litecoin-node-dashboard:0.21.5.8` |
| Dashboard digest | `sha256:efc950047fbf424c42924ed326c2ae4971476c6f833a2acfd416325439d9d028` |

Litecoin Core **0.21.5.8** is the current image on the 0.21 line. It is ahead of a previous 0.21.4 node, and blocks from 0.21.4 can be reused with `reindex-chainstate` (see below). The tag is pinned to the multi-arch manifest digest, not `:latest`.

**txindex is off.** The database cache is **450 MB**. On stop, Compose waits **30 minutes** so Litecoin Core can flush the database before it is killed.

## Add the store

On umbrelOS 2:

1. Open the App Store.
2. Open **Community App Stores**, then **Manage**.
3. Paste this URL and choose **Add**:

   `https://github.com/ZenBuild88/umbrel-litecoin-node`

4. Open the **Litecoin App Store** and install **Litecoin Node**, **Fulcrum (LTC) Electrum Server**, or **RiverGauge**.

The listing's icon and gallery are served from this repository's default branch. They show up after these files are on `main`.

Community app stores are not reviewed by Umbrel. Add this one only if you trust this repository.

## Litecoin Node install

Litecoin Node installs like any other Umbrel app. It opens a dark status page on port **9340** (Umbrel's app link, for example `http://umbrel.local:9340`). Umbrel login stays in front of that page.

The home screen has three widgets, fed by the dashboard:

- **stats** — sync percent, block height, peers, and chain size (`four-stats`)
- **sync** — sync percent and a progress bar (`text-with-progress`)
- **mweb** — MWEB supply, MWEB block count, MWEB indexer tip, and all-time MWEB output count (`four-stats`, 60s refresh). Fed by the MWEB_API setting; set it to `0` to disable the widget and all outbound dashboard requests.

Right-click the app icon and choose **Settings** to add them, or add them from the home screen widget editor.

### Ports and RPC

| Port | Role |
| --- | --- |
| 9333 | Litecoin peer-to-peer. Published on the Umbrel host so the node can take inbound peers. Forward it on the router only if you want peers from the internet. |
| 9332 | RPC. Not published. Other machines on the LAN cannot open it. |
| 9340 | Dashboard, through Umbrel's app proxy. |

Litecoin Core writes an RPC cookie into the data directory on each start (`__cookie__` plus a random secret). The dashboard reads that file. No RPC password is stored in this repository. The wallet is disabled.

RPC is bound inside the container and allowed only from Umbrel's Docker network (`rpcallowip=${NETWORK_IP}/16`) and from localhost. A missing `NETWORK_IP` refuses to start, instead of opening RPC to every address.

### Memory

`dbcache` is 450 MB so this node can run next to Bitcoin and DigiByte on a 16 GB Umbrel Home. Change it under **App settings → Environment variables → DBCACHE** (32–2048). The transaction index stays off unless you set `TXINDEX` to `1`.

`RPC_SERIAL_VERSION` defaults to `1`: RPC returns the legacy (pre-MWEB) transaction serialization that Electrum-LTC and most third-party wallets understand. Set it to `0` only if you specifically consume Litecoin Core 0.21.2+'s native MWEB serialization over RPC. Fulcrum's docs recommend `1` for Electrum-LTC clients, so leave it alone unless you have a reason.

### Tor P2P (optional)

Set **TOR_P2P** to `1` under **App settings → Environment variables** to route
peer-to-peer traffic through Tor. The app starts a small Tor sidecar; Litecoin
Core gets `-proxy`, `-listenonion`, and a control-port password, and listens on
an `.onion` address in addition to the clearnet port. The onion hostname appears
in the litecoind container logs (`AddLocal`/` onion address` lines) once Tor has
bootstrapped. Set it back to `0` to remove the Tor path; the sidecar exits and
the node goes back to clearnet-only P2P.

This is additive: clearnet P2P on port 9333 keeps working while Tor is on, so a
bad Tor bootstrap never strands the node.

### MWEB widget

The dashboard shows four MWEB (MimbleWimble Extension Blocks) figures from the
feed configured by **MWEB_API** (default: the Litecoin Foundation's
`litecoinspace.org`). The figures are network-wide, not this node's: MWEB supply
in Ł, indexed MWEB block count, the MWEB indexer's tip height, and the all-time
MWEB output count. Set **MWEB_API** to `0` to turn the widget off; the rest of
the dashboard never depends on it.

### Shutdown

Stopping the app in Umbrel sends Litecoin Core a normal shutdown and then waits up to 30 minutes. That is deliberate. A short kill during initial sync is what corrupts `chainstate`. Use the Umbrel stop control. Do not `docker kill` the container.

## Import existing blocks

Use this when you already have a `blocks` folder from an older Litecoin Core 0.21 node (including 0.21.4) and you do not want to download those blocks again. Do not copy a `chainstate` directory that was corrupted. `reindex-chainstate` rebuilds it from the block files.

1. Install Litecoin Node once so Umbrel creates the data directory, then stop the app and wait until it has stopped.
2. On the Umbrel, the datadir is:

   `/home/umbrel/umbrel/app-data/litecoin-node/data/litecoin`

   If you moved the app's storage in **App settings → Storage**, use that location instead. The folder Umbrel mounts is still the one that contains `blocks`, `chainstate`, and `.cookie`.
3. Copy only the old `blocks` directory into place, then give it to the app user (`1000:1000`):

   ```bash
   sudo rsync -a /path/to/old/blocks/ \
     /home/umbrel/umbrel/app-data/litecoin-node/data/litecoin/blocks/
   sudo chown -R 1000:1000 \
     /home/umbrel/umbrel/app-data/litecoin-node/data/litecoin
   ```

   The container also repairs ownership when `blocks` or `chainstate` is not already `1000:1000`. `chown` on the host avoids a long recursive fix on the next start.
4. Turn on a one-time reindex. Right-click **Litecoin Node**, choose **Settings → Environment variables**, and set **REINDEX_CHAINSTATE** to `1`.
5. Start the app. The log line `REINDEX_CHAINSTATE=1` means it is rebuilding chainstate from the copied blocks. The dashboard shows progress. Missing blocks are downloaded; blocks you copied are not.
6. When that start has finished the rebuild (the log moves on to normal peer and block messages, and the dashboard is advancing or synced), set **REINDEX_CHAINSTATE** back to `0` and restart. Leaving it at `1` rebuilds chainstate on every start.

`REINDEX` is the heavier switch. Leave it at `0` for a normal block import. Set it to `1` for one start only if you are turning `TXINDEX` on for a chain that was built without the index, or if the block index itself is damaged. Set it back to `0` afterwards. `REINDEX` already rebuilds chainstate, so you do not need both switches at once.

## Dashboard image

Umbrel pulls images. It does not build this repository. The dashboard is already published and pinned:

`ghcr.io/zenbuild88/litecoin-node-dashboard:0.21.5.8@sha256:efc950047fbf424c42924ed326c2ae4971476c6f833a2acfd416325439d9d028`

That manifest list includes `linux/amd64` and `linux/arm64`, and it can be pulled without a registry login.

[`.github/workflows/publish-dashboard.yml`](.github/workflows/publish-dashboard.yml) rebuilds that image when `dashboard/` changes on `main`. After a rebuild, copy the new manifest digest from the workflow summary into `litecoin-node/docker-compose.yml`. The tag moves; the pinned digest does not, until you update it.

## Fulcrum (LTC) Electrum Server

| | |
| --- | --- |
| App id | `litecoin-electrs` |
| App name | Fulcrum (LTC) Electrum Server |
| Engine | `cculianu/fulcrum:v2.1.4` (pinned by digest, amd64 + arm64) |
| Electrum port | **51001**, published on the Umbrel device |
| Depends on | `litecoin-node` |

Fulcrum is a fast, lightweight Electrum protocol server for Litecoin. It serves
wallet history from the Litecoin Node app over the node's RPC, so Electrum-LTC
and other Electrum-protocol wallets can use your own server instead of a public
one.

**Requirements**

- The **Litecoin Node** app must run with **TXINDEX = 1**. Fulcrum needs the
  transaction index; without it the server cannot answer address-history
  queries. Set it under the node app's **Settings → Environment variables**
  before the first sync (or use the REINDEX flow if the chain already exists).
- The node must be non-pruning (the default; `prune=0`).

**Authentication** uses the node's own RPC cookie file, mounted read-only into
the Fulcrum container (`rpccookie=`). No RPC password is created, stored, or
transmitted. Fulcrum re-reads the cookie file on every reconnect, so the pair
self-heals whenever litecoind restarts and writes a fresh cookie.

**Connecting a wallet.** In Electrum-LTC: **Tools → Networks →** (or the server
picker on first run) and point it at the Umbrel device with port 51001 (for
example `umbrel.local:51001`, or the device's LAN IP). The compose publishes
51001 on the host as raw TCP. Deliberately, this app does **not** use umbreld's
`app_proxy`: that proxy speaks HTTP, and Fulcrum speaks the Electrum wire
protocol, so proxying it as a website would reset every client connection
(ECONNRESET). Opening the app's address in a browser therefore fails by design.
Keep the port on a trusted network; there is no authentication on the Electrum
side, exactly as with any local Electrum server.

## RiverGauge

| | |
| --- | --- |
| App id | `litecoin-rivergauge` |
| App name | RiverGauge |
| Host port | **8456** (Umbrel app proxy). Container port 8000 is not published. |
| Image | `ghcr.io/zenbuild88/rivergauge-mvp:sha-b81bf00@sha256:07c9e0e0fddcad5bd06188a668845480d17059b74fc36d4844c05ae3678f0033` |
| Data | `${APP_DATA_DIR}/data` mounted at `/data` |

RiverGauge shows Colorado River Basin gauges and flood alerts from USGS and NWS data. The listing is in `litecoin-rivergauge/umbrel-app.yml`.

The image is tag `sha-b81bf00` from commit `b81bf00840ac8b4df5f6fe705c76d5f0de91b9d4`, pinned to the multi-arch manifest list `sha256:07c9e0e0fddcad5bd06188a668845480d17059b74fc36d4844c05ae3678f0033`. The image is public and pinned by that digest, so Umbrel can pull it without a registry login. The index includes linux/amd64 and linux/arm64.

The container listens on 8000, has a `GET /health` healthcheck, and runs uvicorn as uid **10001**. Compose sets `user: "0:0"` so the image can start as root, give `/data` to uid 10001, and then drop to that user. Setting the service user to 10001 would leave the Umbrel data directory unwritable. On umbrelOS 2.0.1 the `app_proxy` block is config only: the proxy runs in umbreld, not as a sidecar. `RIVERGAUGE_TRUST_PROXY_AUTH` is `1`, and `RIVERGAUGE_TRUST_PROXY_CIDRS` is `10.21.0.1/32` because umbreld proxies from the Docker bridge gateway and every app shares `umbrel_main_network`. `RIVERGAUGE_SINGLE_USER_EMAIL` is the placeholder `owner@example.com`. This repository is public and no mail is sent. `RIVERGAUGE_MAGIC_LINK_LOG` stays `1` as a recovery path. SMTP, CORS, and `RIVERGAUGE_FRONTEND_URL` are not set.

After the Umbrel login you are signed in automatically, with no second sign-in. Anyone with access to this Umbrel can use it.

The icon is an original gauge-and-river drawing at `assets/rivergauge-icon.svg`. The listing points at the PNG on this repository's default branch, the same way Litecoin Node does. It shows up after that file is on `main`.

## Layout

```text
umbrel-app-store.yml              store id "litecoin", name "Litecoin"
litecoin-node/umbrel-app.yml      manifest, widgets, settings
litecoin-node/docker-compose.yml
litecoin-node/data/litecoin/      datadir mount (empty in git)
litecoin-rivergauge/umbrel-app.yml
litecoin-rivergauge/docker-compose.yml
litecoin-rivergauge/data/         /data mount (empty in git)
dashboard/                        Litecoin status page and widget API
assets/icon.svg                   Litecoin Node icon (legacy vector copy; the PNG is the source of truth)
dashboard/icon.png                Bundled store icon served by the dashboard at /icon.png
assets/electrs-icon.png           Fulcrum app icon (square crop of the network photo)
assets/rivergauge-icon.svg        RiverGauge icon
assets/gallery/                   Store listing gallery (placeholders + Fulcrum network photo)
```

The Litecoin Node store icon is `assets/icon.png`; the same file is bundled into the dashboard image (`dashboard/icon.png`) and served at `/icon.png`, so the app page and the store listing always show the same logo. The gallery pictures are layout placeholders, not a capture of a synced node.

## Checks

From a machine with Docker:

```bash
python3 dashboard/test_dashboard.py
yamllint -c .yamllint.yml umbrel-app-store.yml \
  litecoin-node/umbrel-app.yml litecoin-node/docker-compose.yml \
  litecoin-rivergauge/umbrel-app.yml litecoin-rivergauge/docker-compose.yml
sudo env APP_DATA_DIR=/tmp/ltc NETWORK_IP=10.21.21.1 \
  docker compose -f litecoin-node/docker-compose.yml config --no-consistency
sudo env APP_DATA_DIR=/tmp/rivergauge \
  docker compose -f litecoin-rivergauge/docker-compose.yml config --no-consistency
bash scripts/verify-regtest.sh
```

`docker compose config` without `--no-consistency` reports that `app_proxy` has no image. That service is only an `APP_HOST` / `APP_PORT` hint. umbrelOS supplies the proxy. The same pattern is in the official Umbrel app store.

`scripts/verify-regtest.sh` builds the dashboard image and runs it against `litecoinproject/litecoin-core:0.21.5.8` in regtest. It also starts the real compose entrypoint and checks that 9333 is published and 9332 is not.

Widget JSON:

- `GET /api/widget/stats` → `four-stats`, `refresh` `30s`
- `GET /api/widget/sync` → `text-with-progress`, `refresh` `5s`
- `GET /api/status` → the dashboard payload (sync percent, heights, peers, verification, chain size, version, IBD/synced)
