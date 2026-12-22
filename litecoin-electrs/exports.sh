# Fulcrum (LTC) electrum server — static addresses on umbrel_main_network.
#
# The 10.21.27.x block is reserved for this store's apps. Official Umbrel
# store apps use 10.21.21.x-22.x, so this avoids collisions on devices that
# run both stores.
export APP_LITECOIN_ELECTRS_NODE_IP="10.21.27.10"
export APP_LITECOIN_ELECTRS_NODE_PORT="51001"

# Fallbacks so this app's compose still renders if the Litecoin Node app's
# exports have not been sourced yet (fresh install order). The node app's
# own exports.sh is the source of truth at runtime.
export APP_LITECOIN_NODE_IP="${APP_LITECOIN_NODE_IP:-10.21.27.8}"
export APP_LITECOIN_RPC_PORT="${APP_LITECOIN_RPC_PORT:-9332}"
export APP_LITECOIN_P2P_PORT="${APP_LITECOIN_P2P_PORT:-9333}"
