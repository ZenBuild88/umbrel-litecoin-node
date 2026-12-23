# Litecoin Node app — exported environment for this app and any app that
# declares `dependencies: [litecoin-node]` (for example litecoin-electrs).
#
# umbreld sources this file whenever it renders the app's docker-compose, and
# sources it again inside every dependent app. Keep the values stable: they are
# the addressing contract for the whole store.
#
# The 10.21.27.x block is reserved for this store's apps. Official Umbrel
# store apps use 10.21.21.x-22.x, so this avoids collisions on devices that
# run both stores.
export APP_LITECOIN_NODE_IP="10.21.27.8"
export APP_LITECOIN_RPC_PORT="9332"
export APP_LITECOIN_P2P_PORT="9333"

# Host path of the node datadir. Dependent apps mount it read-only for cookie
# authentication (for example Fulcrum's rpccookie=). umbreld sets
# EXPORTS_APP_DATA_DIR to <app root>/data for the app that OWNS this exports
# file, and EXPORTS_APP_DIR to <app root>; follow the official convention
# (getumbrel/umbrel-apps bitcoin/exports.sh): the data root is
# ${EXPORTS_APP_DATA_DIR:-${EXPORTS_APP_DIR}/data}, and the node's datadir is
# a subdirectory inside it. Do NOT append another /data — that doubles the
# path and Docker silently creates an empty directory at the result.
export APP_LITECOIN_NODE_DATA_DIR="${EXPORTS_APP_DATA_DIR:-${EXPORTS_APP_DIR}/data}/litecoin"

# Network label reported by the dashboard and used in wallet instructions.
export APP_LITECOIN_NETWORK="main"

# Deterministic per-install secret for the optional Tor P2P sidecar (TOR_P2P=1).
# derive_entropy is umbreld's seeded hash helper; the value is stable across
# restarts and never leaves the device. litecoind authenticates to the tor
# control port with it; the tor sidecar hashes it at boot.
export TOR_CONTROL_PASSWORD="$(derive_entropy "app-litecoin-node-tor-control")"
