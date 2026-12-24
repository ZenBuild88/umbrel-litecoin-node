#!/usr/bin/env python3
"""Validate the store's compose files the way docker compose would:
parse YAML, apply ${VAR}/${VAR:-default} interpolation from the exports,
and assert the store's security invariants."""
import os
import re
import subprocess
import sys

try:
    import yaml
except ModuleNotFoundError:
    raise SystemExit("check-compose.py needs PyYAML: pip3 install pyyaml")

STORE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def run_exports(path):
    """Source an exports.sh in bash with the umbreld-provided vars and dump env."""
    script = f'''
set -euo pipefail
derive_entropy() {{ printf '%s' "derived-$1"; }}
export UMBREL_ROOT=/home/umbrel/umbrel
export APP_DATA_DIR="${{UMBREL_ROOT}}/app-data/$(basename "$(dirname "{path}")")"
# umbreld's app-script sets EXPORTS_APP_DIR to the app root and
# EXPORTS_APP_DATA_DIR to <app root>/data for the app that OWNS the exports
# file being sourced. Simulate both: the new convention sets the var, the old
# one may leave it unset, and the exports must resolve identically either way.
export EXPORTS_APP_DIR="${{UMBREL_ROOT}}/app-data/$(basename "$(dirname "{path}")")"
export EXPORTS_APP_DATA_DIR="${{UMBREL_ROOT}}/app-data/$(basename "$(dirname "{path}")")/data"
export EXPORTS_APP_ID="$(basename "$(dirname "{path}")")"
export APP_ID="$(basename "$(dirname "{path}")")"
export NETWORK_IP=10.21.0.0
export GATEWAY_IP=10.21.0.1
export TOR_PROXY_IP=10.21.21.11
export TOR_PROXY_PORT=9050
export TOR_PASSWORD=mLcLDdt5qqMxlq3wv8Din3UD44bTZHzRFhIktw38kWg=
export TOR_HASHED_PASSWORD=16:158FBE422B1A9D996073BE2B9EC38852C70CE12362CA016F8F6859C426
export DEVICE_DOMAIN_NAME=umbrel.local
. "{path}"
env | sort
'''
    out = subprocess.run(["bash", "-c", script], capture_output=True, text=True)
    if out.returncode != 0:
        raise SystemExit(f"exports.sh failed for {path}:\n{out.stderr}")
    env = {}
    for line in out.stdout.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            env[k] = v
    return env

def interpolate(text, env):
    """docker compose interpolation: ${VAR}, ${VAR:-default}, $$ -> $"""
    # docker compose turns $$ into a literal $ before expanding ${VAR}.
    text = text.replace("$$", "\ue000")
    def repl(m):
        name, default = m.group(1), m.group(2)
        if name in env and env[name] != "":
            return env[name]
        if default is not None:
            return default or ""
        raise SystemExit(f"unset variable ${{{name}}} with no default")
    return re.sub(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(:-[^}]*)?\}", repl, text)

def check_compose(path, env, checks):
    raw = open(path).read()
    rendered = interpolate(raw, env)
    doc = yaml.safe_load(rendered)
    services = doc.get("services", {})
    print(f"== {os.path.relpath(path, STORE)}: {len(services)} services: {sorted(services)}")
    checks(path, doc, rendered)
    return doc

def node_checks(path, doc, rendered):
    services = doc["services"]
    assert "app_proxy" in services, "missing app_proxy"
    assert "litecoind" in services, "missing litecoind"
    assert "web" in services, "missing web"
    assert "tor" in services, "missing tor sidecar"
    # RPC must not be published
    ports = services["litecoind"].get("ports", [])
    assert any("9333" in str(p) for p in ports), "P2P 9333 not published"
    assert not any("9332" in str(p) for p in ports), "RPC 9332 must NOT be published"
    # grace period preserved
    assert str(services["litecoind"].get("stop_grace_period")) == "30m", "stop_grace_period lost"
    # images pinned by digest
    for name in ("litecoind", "web", "tor"):
        img = services[name]["image"]
        assert "@sha256:" in img, f"{name} image not digest-pinned: {img}"
    # tor exits when disabled
    tor_cmd = " ".join(services["tor"].get("command", []))
    assert "exit 0" in tor_cmd, "tor sidecar must exit when TOR_P2P is off"
    # litecoind entrypoint validates TOR_P2P and wires -proxy
    ltc_cmd = " ".join(services["litecoind"].get("command", []))
    assert "TOR_P2P must be 0 or 1" in ltc_cmd, "entrypoint must validate TOR_P2P"
    assert "-proxy=" in ltc_cmd and "-listenonion=1" in ltc_cmd, "tor flags missing"
    assert "-torpassword=" in ltc_cmd, "tor control password flag missing"
    # web gets MWEB_API + TOR_P2P
    web_env = services["web"].get("environment", {})
    assert "MWEB_API" in web_env, "web missing MWEB_API"
    assert "TOR_P2P" in web_env, "web missing TOR_P2P"
    # litecoind gets RPC_SERIAL_VERSION and passes -rpcserialversion
    ltc_env = services["litecoind"].get("environment", {})
    assert "RPC_SERIAL_VERSION" in ltc_env, "litecoind missing RPC_SERIAL_VERSION"
    assert "-rpcserialversion=" in ltc_cmd, "-rpcserialversion flag missing"
    print("   node checks OK")

def electrs_checks(path, doc, rendered):
    services = doc["services"]
    # Fulcrum speaks raw Electrum TCP, not HTTP. It must NOT go through
    # umbreld's app_proxy (an HTTP proxy), which would reset every client
    # connection (ECONNRESET). The Electrum port is published on the host
    # instead, so wallets reach it as raw TCP.
    assert "app_proxy" not in services, "fulcrum must not use app_proxy (HTTP proxy breaks raw TCP)"
    assert "fulcrum" in services, "missing fulcrum"
    published = [str(p) for p in services["fulcrum"].get("ports", [])]
    assert any("51001" in p for p in published), f"Electrum 51001 not published: {published}"
    fulcrum = services["fulcrum"]
    assert "@sha256:" in fulcrum["image"], "fulcrum image not digest-pinned"
    env = fulcrum.get("environment", {})
    assert env.get("bitcoind") == "10.21.27.8:9332", f"bitcoind env wrong: {env.get('bitcoind')}"
    assert env.get("rpccookie") == "/litecoin-node-data/.cookie", "rpccookie env wrong"
    assert env.get("peering") == "false", "peering must be false"
    assert env.get("announce") == "false", "announce must be false"
    vols = fulcrum.get("volumes", [])
    vol_str = " ".join(str(v) for v in vols)
    assert "/litecoin-node-data:ro" in vol_str, "node datadir read-only mount missing"
    assert "${APP_LITECOIN_NODE_DATA_DIR}" not in vol_str, "uninterpolated mount"
    nets = fulcrum.get("networks", {}).get("default", {})
    assert nets.get("ipv4_address") == "10.21.27.10", f"fulcrum IP wrong: {nets}"
    # the fulcrum command must fix /data ownership and drop to uid 1000;
    # the image has no USER directive and docker creates the bind mount as root
    ful_cmd = fulcrum.get("command", "")
    ful_cmd = " ".join(map(str, ful_cmd)) if isinstance(ful_cmd, list) else str(ful_cmd)
    assert "chown -R 1000:1000 /data" in ful_cmd, "fulcrum command must chown /data"
    assert "os.setuid(1000)" in ful_cmd, "fulcrum command must drop to uid 1000"
    assert "user" not in fulcrum, "fulcrum must not pin a user (root entrypoint needed)"
    print("   electrs checks OK")

def main():
    node_env = run_exports(os.path.join(STORE, "litecoin-node", "exports.sh"))
    electrs_env = dict(node_env)
    electrs_env.update(run_exports(os.path.join(STORE, "litecoin-electrs", "exports.sh")))
    # The electrs app's own APP_DATA_DIR must win for its compose.
    electrs_env["APP_DATA_DIR"] = "/home/umbrel/umbrel/app-data/litecoin-electrs"
    check_compose(os.path.join(STORE, "litecoin-node", "docker-compose.yml"), node_env, node_checks)
    check_compose(os.path.join(STORE, "litecoin-electrs", "docker-compose.yml"), electrs_env, electrs_checks)
    print("ALL COMPOSE CHECKS PASSED")

if __name__ == "__main__":
    main()
