# Litecoin Node

A one-app [umbrelOS community app store](https://github.com/getumbrel/umbrel-community-app-store) for a Litecoin Core full node.

| | |
| --- | --- |
| Store URL | `https://github.com/ZenBuild88/umbrel-litecoin-node` |
| Store id | `litecoin` (shown as Litecoin App Store) |
| App id | `litecoin-node` |
| App name | Litecoin Node |
| Litecoin Core | `litecoinproject/litecoin-core:0.21.5.8` |
| Litecoin digest | `sha256:49e3a8a41631fd7d15184014bdb5db3971faada9a00e73ad38593a60871e5067` |
| Dashboard | `ghcr.io/zenbuild88/litecoin-node-dashboard:0.21.5.8` |

Litecoin Core **0.21.5.8** is the current image on the 0.21 line. It is ahead of a previous 0.21.4 node, and blocks from 0.21.4 can be reused with `reindex-chainstate` (see below). The tag is pinned to the multi-arch manifest digest, not `:latest`.

**txindex is off.** The database cache is **450 MB**. On stop, Compose waits **30 minutes** so Litecoin Core can flush the database before it is killed.

## Add the store

On umbrelOS 2:

1. Open the App Store.
2. Open **Community App Stores**, then **Manage**.
3. Paste this URL and choose **Add**:

   `https://github.com/ZenBuild88/umbrel-litecoin-node`

4. Open the **Litecoin App Store** and install **Litecoin Node**.

The listing's icon and gallery are served from this repository's default branch. They show up after these files are on `main`.

Community app stores are not reviewed by Umbrel. Add this one only if you trust this repository.

## Install

The app installs like any other Umbrel app. It opens a dark status page on port **9340** (Umbrel's app link, for example `http://umbrel.local:9340`). Umbrel login stays in front of that page.

The home screen has two widgets, fed by the dashboard:

- **stats** — sync percent, block height, peers, and chain size (`four-stats`)
- **sync** — sync percent and a progress bar (`text-with-progress`)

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

Umbrel pulls images. It does not build this repository. The dashboard is published to GitHub Container Registry by [`.github/workflows/publish-dashboard.yml`](.github/workflows/publish-dashboard.yml) for `linux/amd64` and `linux/arm64`.

The web service in `litecoin-node/docker-compose.yml` must name that image as `tag@sha256:<manifest digest>`.

If that line still contains `REPLACE_WITH_DASHBOARD_MANIFEST_DIGEST`:

1. Merge this repository to `main` (or run the **Publish dashboard image** workflow).
2. Open the workflow run and copy the image reference from the job summary.
3. Put that reference on the `web` service, commit it to `main`.
4. If the package is private, open `https://github.com/users/ZenBuild88/packages/container/litecoin-node-dashboard/settings` and set **Change visibility** to **Public**. Umbrel pulls it with no credentials.

The workflow tries to mark the package public. GitHub often requires that click the first time.

## Layout

```text
umbrel-app-store.yml          store id "litecoin", name "Litecoin"
litecoin-node/umbrel-app.yml  manifest, widgets, settings
litecoin-node/docker-compose.yml
litecoin-node/data/litecoin/  datadir mount (empty in git)
dashboard/                    status page and widget API
assets/icon.svg               original icon
assets/gallery/               store listing placeholders
```

The icon is an original drawing for this app (silver mark on blue). It is not a file taken from Litecoin's trademark pack. The gallery pictures are layout placeholders, not a capture of a synced node.

## Checks

From a machine with Docker:

```bash
python3 dashboard/test_dashboard.py
yamllint -c .yamllint.yml umbrel-app-store.yml litecoin-node/umbrel-app.yml litecoin-node/docker-compose.yml
sudo env APP_DATA_DIR=/tmp/ltc NETWORK_IP=10.21.21.1 \
  docker compose -f litecoin-node/docker-compose.yml config --no-consistency
bash scripts/verify-regtest.sh
```

`docker compose config` without `--no-consistency` reports that `app_proxy` has no image. That service is only an `APP_HOST` / `APP_PORT` hint. umbrelOS supplies the proxy. The same pattern is in the official Umbrel app store.

`scripts/verify-regtest.sh` builds the dashboard image and runs it against `litecoinproject/litecoin-core:0.21.5.8` in regtest. It also starts the real compose entrypoint and checks that 9333 is published and 9332 is not.

Widget JSON:

- `GET /api/widget/stats` → `four-stats`, `refresh` `30s`
- `GET /api/widget/sync` → `text-with-progress`, `refresh` `5s`
- `GET /api/status` → the dashboard payload (sync percent, heights, peers, verification, chain size, version, IBD/synced)
