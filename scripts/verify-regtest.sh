#!/usr/bin/env bash
# Prove the dashboard against a regtest litecoind, and smoke-test the compose
# entrypoint. Removes the containers it starts.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if docker info >/dev/null 2>&1; then
  DOCKER=(docker)
else
  DOCKER=(sudo docker)
fi
export DOCKER_BIN="${DOCKER[*]}"

SMOKE_DATA=""
SMOKE_PROJECT=""

cleanup() {
  "${DOCKER[@]}" rm -f ltc-regtest ltc-dashboard >/dev/null 2>&1 || true
  "${DOCKER[@]}" network rm ltc-regtest >/dev/null 2>&1 || true
  "${DOCKER[@]}" volume rm -f ltc-regtest-data >/dev/null 2>&1 || true
  if [[ -n "${SMOKE_PROJECT}" ]]; then
    ids="$("${DOCKER[@]}" ps -aq --filter "label=com.docker.compose.project=${SMOKE_PROJECT}" || true)"
    if [[ -n "${ids}" ]]; then
      # shellcheck disable=SC2086
      "${DOCKER[@]}" stop -t 20 ${ids} >/dev/null 2>&1 || true
      # shellcheck disable=SC2086
      "${DOCKER[@]}" rm -f ${ids} >/dev/null 2>&1 || true
    fi
  fi
  if [[ -n "${SMOKE_DATA}" && -d "${SMOKE_DATA}" ]]; then
    sudo rm -rf "${SMOKE_DATA}" || true
  fi
}
trap cleanup EXIT

echo "== unit tests =="
python3 "${ROOT}/dashboard/test_dashboard.py"

echo "== yaml lint =="
yamllint -c "${ROOT}/.yamllint.yml" \
  "${ROOT}/umbrel-app-store.yml" \
  "${ROOT}/litecoin-node/umbrel-app.yml" \
  "${ROOT}/litecoin-node/docker-compose.yml" \
  "${ROOT}/litecoin-electrs/umbrel-app.yml" \
  "${ROOT}/litecoin-electrs/docker-compose.yml" \
  "${ROOT}/litecoin-rivergauge/umbrel-app.yml" \
  "${ROOT}/litecoin-rivergauge/docker-compose.yml" \
  "${ROOT}/.github/workflows/publish-dashboard.yml"

echo "== compose render check =="
python3 "${ROOT}/scripts/check-compose.py"

echo "== compose config =="
SMOKE_DATA="$(mktemp -d)"
if [[ "${DOCKER[0]}" == "sudo" ]]; then
  sudo env APP_DATA_DIR="${SMOKE_DATA}" NETWORK_IP=10.21.21.1 \
    docker compose -f "${ROOT}/litecoin-node/docker-compose.yml" config --no-consistency \
    >"${SMOKE_DATA}/config.yml"
else
  APP_DATA_DIR="${SMOKE_DATA}" NETWORK_IP=10.21.21.1 \
    docker compose -f "${ROOT}/litecoin-node/docker-compose.yml" config --no-consistency \
    >"${SMOKE_DATA}/config.yml"
fi
python3 - "${SMOKE_DATA}/config.yml" <<'PY'
import pathlib, subprocess, sys
text = pathlib.Path(sys.argv[1]).read_text()
if "9332:9332" in text:
    raise SystemExit("RPC port 9332 is published")
if 'published: "9333"' not in text and "9333:9333" not in text:
    raise SystemExit("P2P port 9333 is not published")
if "stop_grace_period: 30m" not in text:
    raise SystemExit("expected a 30 minute stop grace period")
if "-dbcache=" not in text:
    raise SystemExit("dbcache flag missing")
start = text.find("datadir=/home/litecoin/.litecoin")
end = text.find("\n    environment:", start)
if start < 0 or end < 0:
    raise SystemExit("could not find the rendered entrypoint")
script = text[start:end].replace("$$", "$")
path = pathlib.Path(sys.argv[1]).with_name("entrypoint.sh")
path.write_text(script)
subprocess.check_call(["sh", "-n", str(path)])
print("compose config ok")
PY

echo "== build dashboard =="
"${DOCKER[@]}" build -t litecoin-node-dashboard:regtest "${ROOT}/dashboard"

echo "== regtest litecoind =="
# This VM drops traffic between bridge containers. Publish RPC on loopback
# only and run the dashboard with host networking so the test can still talk
# to litecoind. The Umbrel compose file does not publish 9332.
REGTEST_DATA="${SMOKE_DATA}/regtest-data"
mkdir -p "${REGTEST_DATA}"
sudo chown 1000:1000 "${REGTEST_DATA}"
"${DOCKER[@]}" run -d --name ltc-regtest \
  -p 127.0.0.1:19332:9332 \
  -v "${REGTEST_DATA}:/data" \
  --entrypoint /bin/sh \
  litecoinproject/litecoin-core:0.21.5.8 \
  -ec 'mkdir -p /data && chown -R 1000:1000 /data && chmod 700 /data && exec gosu 1000:1000 litecoind -datadir=/data -regtest -printtoconsole=1 -server=1 -listen=0 -port=19444 -rpcport=9332 -rpcbind=0.0.0.0 -rpcallowip=127.0.0.1 -rpcallowip=172.16.0.0/12 -rpcallowip=10.0.0.0/8 -dbcache=450 -txindex=0 -prune=0' \
  >/dev/null

for _ in $(seq 1 40); do
  if "${DOCKER[@]}" exec ltc-regtest test -f /data/regtest/.cookie; then
    break
  fi
  sleep 0.5
done
"${DOCKER[@]}" exec ltc-regtest test -f /data/regtest/.cookie

"${DOCKER[@]}" run -d --name ltc-dashboard --network host \
  -e LITECOIN_NETWORK=regtest \
  -e LITECOIN_DATA=/data \
  -e RPC_HOST=127.0.0.1 \
  -e RPC_PORT=19332 \
  -e DBCACHE=450 \
  -e TXINDEX=0 \
  -e REINDEX_CHAINSTATE=1 \
  -e REINDEX=0 \
  --user 1000:1000 \
  -v "${REGTEST_DATA}:/data:ro" \
  litecoin-node-dashboard:regtest >/dev/null

for _ in $(seq 1 30); do
  if python3 -c 'import urllib.request; urllib.request.urlopen("http://127.0.0.1:3000/api/health", timeout=2).read()' >/dev/null 2>&1; then
    break
  fi
  sleep 0.5
done

echo "== mine regtest blocks =="
CLI=("${DOCKER[@]}" exec -u 1000:1000 ltc-regtest litecoin-cli -datadir=/data -regtest -rpcport=9332)
"${CLI[@]}" createwallet test >/dev/null
addr="$("${CLI[@]}" getnewaddress)"
"${CLI[@]}" generatetoaddress 12 "${addr}" >/dev/null

python3 - <<'PY'
import json, subprocess

def get(path):
    return subprocess.check_output(
        ["python3", "-c",
         "import urllib.request,sys; sys.stdout.write(urllib.request.urlopen('http://127.0.0.1:3000"
         + path + "', timeout=10).read().decode())"],
        text=True,
    )

status = json.loads(get("/api/status"))
stats = json.loads(get("/api/widget/stats"))
sync = json.loads(get("/api/widget/sync"))
page = get("/")
assert status["ok"] is True, status
assert status["blocks"] >= 12, status
assert status["headers"] >= status["blocks"], status
assert status["synced"] is True, status
assert status["syncPercent"] == 100, status
assert "0.21" in str(status["version"]), status
assert status["reindexChainstate"] == "1"
assert stats["type"] == "four-stats" and stats["refresh"] == "30s"
assert [item["title"] for item in stats["items"]] == ["Sync", "Height", "Peers", "Chain"]
assert stats["items"][0]["text"] == "100%"
assert stats["items"][1]["text"] == f"{status['blocks']:,}"
assert stats["items"][2]["subtext"] == "connected"
assert sync["type"] == "text-with-progress" and sync["refresh"] == "5s"
assert sync["progress"] == 1 and sync["progressLabel"] == "Synced"
for label in ("Block height", "Header height", "Peers", "Verification", "Chain on disk"):
    if label not in page:
        raise SystemExit(f"page missing {label}")
print("regtest endpoints ok", json.dumps({
    "blocks": status["blocks"],
    "headers": status["headers"],
    "peers": status["peers"],
    "version": status["version"],
    "sync": sync["text"],
    "chain": stats["items"][3],
}))
PY

echo "== production entrypoint smoke =="
# Umbrel injects app_proxy's image. Give the checker a local stand-in so
# Compose will start litecoind from the real command and port mapping.
cat >"${SMOKE_DATA}/override.yml" <<'EOF'
services:
  app_proxy:
    image: litecoinproject/litecoin-core:0.21.5.8
    entrypoint: ["true"]
  web:
    image: litecoin-node-dashboard:regtest
EOF
SMOKE_PROJECT="ltcsmoke$$"
mkdir -p "${SMOKE_DATA}/data/litecoin"
if [[ "${DOCKER[0]}" == "sudo" ]]; then
  sudo env APP_DATA_DIR="${SMOKE_DATA}" NETWORK_IP=10.21.21.1 \
    docker compose -p "${SMOKE_PROJECT}" \
    -f "${ROOT}/litecoin-node/docker-compose.yml" -f "${SMOKE_DATA}/override.yml" \
    up -d litecoind
else
  APP_DATA_DIR="${SMOKE_DATA}" NETWORK_IP=10.21.21.1 \
    docker compose -p "${SMOKE_PROJECT}" \
    -f "${ROOT}/litecoin-node/docker-compose.yml" -f "${SMOKE_DATA}/override.yml" \
    up -d litecoind
fi

cid="$("${DOCKER[@]}" ps -q --filter "label=com.docker.compose.project=${SMOKE_PROJECT}" --filter "label=com.docker.compose.service=litecoind")"
if [[ -z "${cid}" ]]; then
  echo "litecoind did not start" >&2
  "${DOCKER[@]}" logs "${cid}" || true
  exit 1
fi
ok=0
for _ in $(seq 1 40); do
  if "${DOCKER[@]}" logs "${cid}" 2>&1 | grep -q "Litecoin Core version"; then
    ok=1
    break
  fi
  sleep 1
done
if [[ "${ok}" != "1" ]]; then
  echo "litecoind did not print its version" >&2
  "${DOCKER[@]}" logs "${cid}" || true
  exit 1
fi
ports="$("${DOCKER[@]}" port "${cid}" || true)"
printf 'published ports: %s\n' "${ports:-<none>}"
grep -q "9333" <<<"${ports}"
if grep -q "9332" <<<"${ports}"; then
  echo "RPC port 9332 must not be published" >&2
  exit 1
fi
python3 - <<'PY'
import socket
s = socket.socket()
s.settimeout(1)
try:
    s.connect(("127.0.0.1", 9332))
except OSError:
    print("host port 9332 is closed")
else:
    raise SystemExit("host port 9332 accepted a connection")
PY
echo "production entrypoint smoke ok"
echo "ALL CHECKS PASSED"
