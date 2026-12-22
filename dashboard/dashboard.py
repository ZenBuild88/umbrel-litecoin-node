#!/usr/bin/env python3
"""Litecoin Node dashboard and Umbrel home-screen widget API.

Reads Litecoin Core's cookie file and exposes sync status. It does not proxy
arbitrary RPC and it never returns the cookie.
"""

from __future__ import annotations

import base64
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

STATS_REFRESH = "30s"
SYNC_REFRESH = "5s"
MWEB_REFRESH = "60s"
CACHE_SECONDS = 2.0
STALE_SECONDS = 120.0
RPC_TIMEOUT = 8.0
MWEB_TIMEOUT = 8.0
MWEB_CACHE_SECONDS = 60.0
DEFAULT_MWEB_API = "https://litecoinspace.org/api/v1/mweb"
# Bundled store icon, served at /icon.png so the page never depends on
# the network for its own logo.
ICON_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icon.png")

_lock = threading.Lock()
_cache: dict[str, Any] = {"at": 0.0, "view": None}
_mweb_lock = threading.Lock()
_mweb_cache: dict[str, Any] = {"at": 0.0, "data": None}


def env_int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def cookie_path() -> str:
    override = os.environ.get("LITECOIN_COOKIE", "").strip()
    if override:
        return override
    data = os.environ.get("LITECOIN_DATA", "/data")
    network = os.environ.get("LITECOIN_NETWORK", "main").strip() or "main"
    if network == "regtest":
        return os.path.join(data, "regtest", ".cookie")
    if network == "test":
        return os.path.join(data, "testnet3", ".cookie")
    return os.path.join(data, ".cookie")


def read_cookie() -> tuple[str, str]:
    with open(cookie_path(), "r", encoding="utf-8") as handle:
        raw = handle.read().strip()
    user, password = raw.split(":", 1)
    if not user or not password:
        raise ValueError("cookie file is incomplete")
    return user, password


def rpc(method: str, params: list[Any] | None = None) -> Any:
    user, password = read_cookie()
    token = base64.b64encode(f"{user}:{password}".encode()).decode("ascii")
    host = os.environ.get("RPC_HOST", "litecoind").strip() or "litecoind"
    port = env_int("RPC_PORT", 9332)
    payload = json.dumps(
        {"jsonrpc": "1.0", "id": "litecoin-node", "method": method, "params": params or []}
    ).encode()
    request = urllib.request.Request(
        f"http://{host}:{port}/",
        data=payload,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Basic {token}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=RPC_TIMEOUT) as response:
            body = json.loads(response.read().decode())
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", "replace")
        try:
            parsed = json.loads(detail)
        except json.JSONDecodeError:
            raise RuntimeError(f"RPC HTTP {error.code}") from error
        message = (parsed.get("error") or {}).get("message") or f"RPC HTTP {error.code}"
        raise RuntimeError(message) from error
    if body.get("error"):
        raise RuntimeError(body["error"].get("message") or "RPC error")
    return body.get("result")


def format_bytes(num: int) -> tuple[str, str]:
    value = float(max(0, num))
    units = ["B", "KB", "MB", "GB", "TB", "PB"]
    unit = units[0]
    for unit in units:
        if value < 1000 or unit == units[-1]:
            break
        value /= 1000.0
    if unit == "B":
        return str(int(value)), unit
    if value >= 100:
        text = f"{value:.0f}"
    elif value >= 10:
        text = f"{value:.1f}"
    else:
        text = f"{value:.2f}"
    return text, unit


def format_percent(percent: float) -> str:
    if percent >= 100:
        return "100%"
    if percent >= 10:
        return f"{percent:.1f}%"
    return f"{percent:.2f}%"


def format_count(value: int | None) -> str:
    if value is None:
        return "—"
    return f"{value:,}"


def core_version(subversion: str, numeric: Any) -> str:
    match = re.search(r":([0-9]+\.[0-9]+[^/]*)/", subversion or "")
    if match:
        return match.group(1)
    if numeric is None:
        return "—"
    return str(numeric)


def sync_percent(blocks: int, headers: int, verification: float, ibd: bool) -> float:
    if headers <= 0:
        return 0.0
    if blocks == headers and not ibd:
        return 100.0
    percent = int(verification * 10000) / 100
    if percent >= 100:
        percent = 99.99
    if percent < 0:
        return 0.0
    return percent


def settings_view() -> dict[str, str]:
    return {
        "dbcache": os.environ.get("DBCACHE", "450").strip() or "450",
        "txindex": os.environ.get("TXINDEX", "0").strip() or "0",
        "reindexChainstate": os.environ.get("REINDEX_CHAINSTATE", "0").strip() or "0",
        "reindex": os.environ.get("REINDEX", "0").strip() or "0",
        "torP2p": os.environ.get("TOR_P2P", "0").strip() or "0",
        "mwebApi": mweb_api_url(),
    }


def mweb_api_url() -> str:
    raw = os.environ.get("MWEB_API")
    if raw is None:
        return DEFAULT_MWEB_API
    raw = raw.strip()
    if raw in ("", "0", "off", "false", "none"):
        return ""
    return raw


def mweb_fetch(url: str, path: str) -> Any:
    request = urllib.request.Request(url.rstrip("/") + path, method="GET")
    request.add_header("User-Agent", "litecoin-node-dashboard/1.0")
    with urllib.request.urlopen(request, timeout=MWEB_TIMEOUT) as response:
        return json.loads(response.read().decode())


def mweb_view() -> dict[str, Any]:
    """MWEB network stats from the configured explorer API, cached for a minute.

    Returns {"ok": bool, "error": str, ...stats}. Stats are optional: a failed
    or disabled feed never breaks the node status page.
    """
    base = mweb_api_url()
    if not base:
        return {"ok": False, "error": "MWEB feed is off (MWEB_API is empty)."}
    now = time.monotonic()
    with _mweb_lock:
        cached = _mweb_cache["data"]
        if cached is not None and now - _mweb_cache["at"] < MWEB_CACHE_SECONDS:
            return cached
    data: dict[str, Any] = {"ok": False, "error": ""}
    try:
        supply = mweb_fetch(base, "/supply/current")
        blocks = mweb_fetch(base, "/blocks/count")
        status = mweb_fetch(base, "/sync/status")
        data = {
            "ok": True,
            "error": "",
            "supplyLitoshi": int(supply.get("currentLitoshi") or 0),
            "outputCount": int(supply.get("allTimeOutputCount") or 0),
            "blockCount": int(blocks.get("count") or 0),
            "tipHeight": int(status.get("tip_height") or 0),
            "indexed": bool(status.get("indexed")),
        }
    except Exception as error:  # noqa: BLE001 - any feed failure degrades gracefully
        data = {"ok": False, "error": str(error).strip() or "MWEB feed unreachable"}
    with _mweb_lock:
        _mweb_cache["at"] = now
        _mweb_cache["data"] = data
    return data


def format_amount(litoshi: int) -> tuple[str, str]:
    """Format an LTC amount (litoshi) as (text, unit) with 1000-based units."""
    value = float(max(0, litoshi)) / 1e8
    units = ["", "K", "M", "B", "T"]
    unit = units[0]
    for unit in units:
        if value < 1000 or unit == units[-1]:
            break
        value /= 1000.0
    if unit == "":
        return f"{value:.2f}", unit
    if value >= 100:
        text = f"{value:.0f}"
    elif value >= 10:
        text = f"{value:.1f}"
    else:
        text = f"{value:.2f}"
    return text, unit


def starting_view(message: str) -> dict[str, Any]:
    view = {
        "ok": False,
        "stale": False,
        "status": "starting",
        "message": message,
        "ibd": None,
        "synced": False,
        "syncPercent": 0.0,
        "verificationProgress": 0.0,
        "blocks": None,
        "headers": None,
        "peers": None,
        "chainBytes": None,
        "version": None,
        "subversion": None,
        "chain": None,
        "txindex": None,
        "warnings": "",
    }
    view.update(settings_view())
    return view


def build_view(chain: dict[str, Any], network: dict[str, Any], indexes: dict[str, Any] | None) -> dict[str, Any]:
    blocks = int(chain.get("blocks") or 0)
    headers = int(chain.get("headers") or 0)
    verification = float(chain.get("verificationprogress") or 0)
    ibd = bool(chain.get("initialblockdownload"))
    percent = sync_percent(blocks, headers, verification, ibd)
    synced = percent >= 100 and not ibd
    subversion = str(network.get("subversion") or "")
    txindex = bool(indexes) and "txindex" in indexes
    warnings = chain.get("warnings") or ""
    if isinstance(warnings, list):
        warnings = " ".join(str(item) for item in warnings)
    view = {
        "ok": True,
        "stale": False,
        "status": "synced" if synced else "syncing",
        "message": "",
        "ibd": ibd,
        "synced": synced,
        "syncPercent": percent,
        "verificationProgress": verification,
        "blocks": blocks,
        "headers": headers,
        "peers": int(network.get("connections") or 0),
        "chainBytes": int(chain.get("size_on_disk") or 0),
        "version": core_version(subversion, network.get("version")),
        "subversion": subversion,
        "chain": chain.get("chain") or "main",
        "txindex": txindex,
        "warnings": str(warnings),
    }
    view.update(settings_view())
    return view


def collect_view() -> dict[str, Any]:
    now = time.monotonic()
    with _lock:
        cached = _cache["view"]
        if cached is not None and cached.get("ok") and now - _cache["at"] < CACHE_SECONDS:
            return cached

    try:
        chain = rpc("getblockchaininfo")
        network = rpc("getnetworkinfo")
        indexes: dict[str, Any] | None
        try:
            indexes = rpc("getindexinfo")
        except RuntimeError:
            indexes = None
        view = build_view(chain, network, indexes)
    except Exception as error:
        with _lock:
            cached = _cache["view"]
            age = now - _cache["at"]
            if cached is not None and cached.get("ok") and age < STALE_SECONDS:
                stale = dict(cached)
                stale["stale"] = True
                stale["message"] = "Showing the last reading. litecoind is busy."
                return stale
        message = str(error).strip() or "Waiting for litecoind"
        if "No such file" in message or isinstance(error, FileNotFoundError):
            message = "Waiting for litecoind to create its RPC cookie."
        return starting_view(message)

    with _lock:
        _cache["at"] = now
        _cache["view"] = view
    return view


def widget_stats(view: dict[str, Any]) -> dict[str, Any]:
    if not view.get("ok"):
        sync_text, sync_sub = "—", "starting"
        height_text, height_sub = "—", "blocks"
        peer_text = "—"
        size_text, size_unit = "—", "on disk"
    else:
        synced = bool(view["synced"])
        sync_text = format_percent(float(view["syncPercent"]))
        sync_sub = "synced" if synced else "syncing"
        blocks = int(view["blocks"])
        headers = int(view["headers"])
        height_text = f"{blocks:,}"
        height_sub = "blocks" if blocks == headers else f"of {headers:,}"
        peer_text = str(int(view["peers"]))
        size_text, size_unit = format_bytes(int(view["chainBytes"]))
    return {
        "type": "four-stats",
        "refresh": STATS_REFRESH,
        "link": "",
        "items": [
            {"title": "Sync", "text": sync_text, "subtext": sync_sub},
            {"title": "Height", "text": height_text, "subtext": height_sub},
            {"title": "Peers", "text": peer_text, "subtext": "connected"},
            {"title": "Chain", "text": size_text, "subtext": size_unit},
        ],
    }


def widget_mweb(view: dict[str, Any]) -> dict[str, Any]:
    """Four-stats widget for MWEB network activity, fed by the explorer API."""
    mweb = mweb_view()
    if not mweb.get("ok"):
        items = [
            {"title": "MWEB supply", "text": "—", "subtext": "feed off"},
            {"title": "MWEB blocks", "text": "—", "subtext": "feed off"},
            {"title": "MWEB tip", "text": "—", "subtext": "feed off"},
            {"title": "MWEB outputs", "text": "—", "subtext": "feed off"},
        ]
    else:
        supply_text, supply_unit = format_amount(int(mweb["supplyLitoshi"]))
        supply_text = supply_text + (" " + supply_unit if supply_unit else "")
        items = [
            {"title": "MWEB supply", "text": supply_text, "subtext": "Ł in MWEB"},
            {"title": "MWEB blocks", "text": format_count(int(mweb["blockCount"])), "subtext": "indexed"},
            {"title": "MWEB tip", "text": format_count(int(mweb["tipHeight"])), "subtext": "MWEB indexer"},
            {"title": "MWEB outputs", "text": format_count(int(mweb["outputCount"])), "subtext": "all time"},
        ]
    return {
        "type": "four-stats",
        "refresh": MWEB_REFRESH,
        "link": "",
        "items": items,
    }


def widget_sync(view: dict[str, Any]) -> dict[str, Any]:
    if not view.get("ok"):
        percent = 0.0
        text = "—"
        label = "Starting"
        subtext = view.get("message") or "Waiting for litecoind"
    else:
        percent = float(view["syncPercent"])
        text = format_percent(percent)
        label = "Synced" if view["synced"] else "In progress"
        subtext = f"{int(view['blocks']):,} / {int(view['headers']):,}"
    progress = percent / 100
    if progress < 0:
        progress = 0.0
    if progress > 1:
        progress = 1.0
    return {
        "type": "text-with-progress",
        "refresh": SYNC_REFRESH,
        "link": "",
        "title": "Blockchain sync",
        "text": text,
        "subtext": subtext,
        "progressLabel": label,
        "progress": progress,
    }


def html_escape(value: Any) -> str:
    text = "" if value is None else str(value)
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def status_label(view: dict[str, Any]) -> str:
    if not view.get("ok"):
        return "Starting"
    if view.get("synced"):
        return "Synced"
    if view.get("ibd"):
        return "Initial block download"
    return "Syncing"


def render_page(view: dict[str, Any]) -> str:
    percent = float(view.get("syncPercent") or 0)
    width = max(0.0, min(100.0, percent))
    size_text, size_unit = ("—", "")
    if view.get("chainBytes") is not None:
        size_text, size_unit = format_bytes(int(view["chainBytes"]))
    verification = view.get("verificationProgress")
    verification_text = "—" if verification is None else f"{float(verification) * 100:.2f}%"
    banner = ""
    if view.get("reindex") == "1":
        banner = "Full reindex is on. Set REINDEX back to 0 after this start finishes."
    elif view.get("reindexChainstate") == "1":
        banner = "reindex-chainstate is on. Set REINDEX_CHAINSTATE back to 0 after this start finishes."
    warning = view.get("warnings") or ""
    message = view.get("message") or ""
    pill = "ok" if view.get("synced") else ("wait" if not view.get("ok") else "sync")
    txindex_label = "on" if view.get("txindex") else "off"
    if view.get("txindex") is None:
        txindex_label = "—"
    mweb = mweb_view()
    mweb_section = ""
    if mweb.get("ok"):
        supply_text, supply_unit = format_amount(int(mweb["supplyLitoshi"]))
        supply_text = supply_text + (" " + supply_unit if supply_unit else "")
        mweb_section = f"""
    <section class="kicker" style="margin: 26px 0 10px;">MWEB (MimbleWimble Extension Blocks)</section>
    <section class="grid">
      <article class="card"><span>MWEB supply</span><strong>{html_escape(supply_text)}</strong><em>Ł in MWEB</em></article>
      <article class="card"><span>MWEB blocks</span><strong>{html_escape(format_count(int(mweb["blockCount"])))}</strong></article>
      <article class="card"><span>MWEB tip</span><strong>{html_escape(format_count(int(mweb["tipHeight"])))}</strong></article>
    </section>"""
    tor_label = "on" if str(view.get("torP2p")) == "1" else "off"
    mweb_label = "on" if mweb.get("ok") else "off"
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta http-equiv="refresh" content="15">
  <link rel="icon" type="image/png" href="/icon.png">
  <title>Litecoin Node</title>
  <style>
    :root {{
      color-scheme: dark;
      --bg: #0c0f14;
      --card: #161b22;
      --line: #2a3341;
      --text: #e7ecf2;
      --muted: #93a0b3;
      --silver: #d5dbe3;
      --blue: #6ea2e0;
      --ok: #3dce8a;
      --sync: #e6b35c;
      --wait: #9aa6b6;
      --danger: #f0a3a3;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      min-height: 100vh;
      background:
        radial-gradient(1200px 500px at 10% -10%, rgba(53, 96, 168, 0.35), transparent 55%),
        var(--bg);
      color: var(--text);
      font: 16px/1.45 ui-sans-serif, system-ui, "Segoe UI", sans-serif;
    }}
    main {{
      width: min(920px, calc(100% - 32px));
      margin: 0 auto;
      padding: 32px 0 48px;
    }}
    header {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 16px;
      margin-bottom: 22px;
    }}
    .brand {{ display: flex; align-items: center; gap: 14px; }}
    .mark {{
      width: 48px; height: 48px; flex: 0 0 auto;
      border-radius: 12px;
    }}
    h1 {{ margin: 0; font-size: 22px; font-weight: 650; letter-spacing: -0.02em; }}
    .sub {{ color: var(--muted); font-size: 13px; margin-top: 2px; }}
    .pill {{
      border: 1px solid var(--line);
      background: #121821;
      color: var(--wait);
      border-radius: 999px;
      padding: 6px 12px;
      font-size: 13px;
      font-weight: 650;
      white-space: nowrap;
    }}
    .pill.ok {{ color: var(--ok); }}
    .pill.sync {{ color: var(--sync); }}
    .banner, .warning {{
      border-radius: 14px;
      padding: 12px 14px;
      margin-bottom: 14px;
      background: #2a2418;
      color: #f3ddb0;
      border: 1px solid #5a4a28;
    }}
    .warning {{ background: #2a1c1c; color: var(--danger); border-color: #5c3030; }}
    .hero {{
      background: linear-gradient(180deg, #1b2430, var(--card));
      border: 1px solid var(--line);
      border-radius: 22px;
      padding: 22px;
      margin-bottom: 14px;
    }}
    .kicker {{ color: var(--muted); font-size: 12px; letter-spacing: 0.12em; text-transform: uppercase; }}
    .percent {{
      margin: 6px 0 14px;
      font-size: 68px;
      line-height: 0.95;
      letter-spacing: -0.04em;
      font-variant-numeric: tabular-nums;
    }}
    .track {{
      height: 10px;
      border-radius: 999px;
      background: #0e131a;
      overflow: hidden;
      border: 1px solid #243041;
    }}
    .fill {{
      height: 100%;
      width: {width:.2f}%;
      background: linear-gradient(90deg, var(--blue), var(--silver));
    }}
    .progress-label {{ margin-top: 10px; color: var(--muted); font-size: 14px; }}
    .grid {{
      display: grid;
      grid-template-columns: repeat(3, 1fr);
      gap: 12px;
    }}
    .card {{
      background: var(--card);
      border: 1px solid var(--line);
      border-radius: 18px;
      padding: 16px 16px 14px;
      min-height: 96px;
    }}
    .card span {{ display: block; color: var(--muted); font-size: 12px; letter-spacing: 0.08em; text-transform: uppercase; }}
    .card strong {{
      display: block;
      margin-top: 8px;
      font-size: 26px;
      font-weight: 640;
      letter-spacing: -0.03em;
      font-variant-numeric: tabular-nums;
    }}
    .card em {{ font-style: normal; color: var(--muted); font-size: 14px; font-weight: 500; }}
    footer {{ margin-top: 18px; color: var(--muted); font-size: 13px; }}
    footer p {{ margin: 6px 0; }}
    @media (max-width: 720px) {{
      .percent {{ font-size: 56px; }}
      .grid {{ grid-template-columns: 1fr 1fr; }}
      header {{ align-items: flex-start; }}
    }}
  </style>
</head>
<body>
  <main>
    <header>
      <div class="brand">
        <img class="mark" src="/icon.png" alt="" width="48" height="48">
        <div>
          <h1>Litecoin Node</h1>
          <div class="sub" id="version-line">Litecoin Core {html_escape(view.get("version") or "—")} · {html_escape(view.get("chain") or "main")}</div>
        </div>
      </div>
      <div class="pill {pill}" id="status-pill">{html_escape(status_label(view))}</div>
    </header>
    {f'<div class="banner" id="banner">{html_escape(banner)}</div>' if banner else '<div class="banner" id="banner" hidden></div>'}
    {f'<div class="warning" id="warning">{html_escape(warning)}</div>' if warning else '<div class="warning" id="warning" hidden></div>'}
    <section class="hero">
      <div class="kicker">Sync</div>
      <div class="percent" id="sync-pct">{html_escape(format_percent(percent) if view.get("ok") else "—")}</div>
      <div class="track" aria-hidden="true"><div class="fill" id="sync-fill"></div></div>
      <div class="progress-label" id="progress-label">{html_escape(message or ("Chain is up to date" if view.get("synced") else "Verifying blocks"))}</div>
    </section>
    <section class="grid">
      <article class="card"><span>Block height</span><strong id="blocks">{html_escape(format_count(view.get("blocks")))}</strong></article>
      <article class="card"><span>Header height</span><strong id="headers">{html_escape(format_count(view.get("headers")))}</strong></article>
      <article class="card"><span>Peers</span><strong id="peers">{html_escape(format_count(view.get("peers")))}</strong></article>
      <article class="card"><span>Verification</span><strong id="verification">{html_escape(verification_text)}</strong></article>
      <article class="card"><span>Chain on disk</span><strong id="disk">{html_escape(size_text)} <em id="disk-unit">{html_escape(size_unit)}</em></strong></article>
      <article class="card"><span>Transaction index</span><strong id="txindex">{html_escape(txindex_label)}</strong></article>
    </section>
{mweb_section}
    <footer>
      <p id="footer-settings">Database cache {html_escape(view.get("dbcache"))} MB. Transaction index setting is {html_escape(view.get("txindex"))}. RPC stays on the internal network and uses a cookie file.</p>
      <p>Tor P2P is {html_escape(tor_label)}. The MWEB feed is {html_escape(mweb_label)}.</p>
      <p>P2P port 9333 is published for peers. A full first sync downloads the chain onto this app's data disk.</p>
    </footer>
  </main>
  <script>
    const $ = (id) => document.getElementById(id);
    function show(id, text) {{
      const node = $(id);
      if (!text) {{ node.hidden = true; node.textContent = ""; return; }}
      node.hidden = false;
      node.textContent = text;
    }}
    function paint(view) {{
      const ok = !!view.ok;
      const pct = Number(view.syncPercent || 0);
      $("sync-pct").textContent = ok ? (pct >= 100 ? "100%" : (pct >= 10 ? pct.toFixed(1) : pct.toFixed(2)) + "%") : "—";
      $("sync-fill").style.width = Math.max(0, Math.min(100, pct)) + "%";
      const pill = $("status-pill");
      pill.className = "pill " + (view.synced ? "ok" : (ok ? "sync" : "wait"));
      pill.textContent = view.synced ? "Synced" : (!ok ? "Starting" : (view.ibd ? "Initial block download" : "Syncing"));
      $("version-line").textContent = "Litecoin Core " + (view.version || "—") + " · " + (view.chain || "main");
      $("progress-label").textContent = view.message || (view.synced ? "Chain is up to date" : "Verifying blocks");
      $("blocks").textContent = view.blocks == null ? "—" : Number(view.blocks).toLocaleString("en-US");
      $("headers").textContent = view.headers == null ? "—" : Number(view.headers).toLocaleString("en-US");
      $("peers").textContent = view.peers == null ? "—" : Number(view.peers).toLocaleString("en-US");
      $("verification").textContent = view.verificationProgress == null ? "—" : (Number(view.verificationProgress) * 100).toFixed(2) + "%";
      const bytes = Number(view.chainBytes || 0);
      if (view.chainBytes == null) {{
        $("disk").textContent = "—";
      }} else {{
        const units = ["B", "KB", "MB", "GB", "TB", "PB"];
        let value = bytes, unit = "B";
        for (unit of units) {{
          if (value < 1000 || unit === "PB") break;
          value /= 1000;
        }}
        const text = unit === "B" ? String(Math.round(value)) : (value >= 100 ? value.toFixed(0) : value >= 10 ? value.toFixed(1) : value.toFixed(2));
        $("disk").textContent = text + " ";
        const em = document.createElement("em");
        em.id = "disk-unit";
        em.textContent = unit;
        $("disk").appendChild(em);
      }}
      $("txindex").textContent = view.txindex == null ? "—" : (view.txindex ? "on" : "off");
      let banner = "";
      if (view.reindex === "1") banner = "Full reindex is on. Set REINDEX back to 0 after this start finishes.";
      else if (view.reindexChainstate === "1") banner = "reindex-chainstate is on. Set REINDEX_CHAINSTATE back to 0 after this start finishes.";
      show("banner", banner);
      show("warning", view.warnings || "");
      $("footer-settings").textContent = "Database cache " + (view.dbcache || "450") + " MB. Transaction index setting is " + (view.txindex || "0") + ". RPC stays on the internal network and uses a cookie file.";
    }}
    async function tick() {{
      try {{
        const response = await fetch("/api/status", {{ cache: "no-store" }});
        paint(await response.json());
      }} catch (error) {{
        $("progress-label").textContent = "Dashboard could not refresh.";
      }}
    }}
    setInterval(tick, 5000);
  </script>
</body>
</html>
"""


class Handler(BaseHTTPRequestHandler):
    server_version = "litecoin-node-dashboard"

    def log_message(self, fmt: str, *args: Any) -> None:
        if os.environ.get("DASHBOARD_ACCESS_LOG", "").strip() == "1":
            super().log_message(fmt, *args)

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path == "/api/health":
            self._json(200, {"ok": True})
            return
        if path == "/api/status":
            self._json(200, collect_view())
            return
        if path == "/api/widget/stats":
            self._json(200, widget_stats(collect_view()))
            return
        if path == "/api/widget/sync":
            self._json(200, widget_sync(collect_view()))
            return
        if path == "/api/widget/mweb":
            self._json(200, widget_mweb(collect_view()))
            return
        if path == "/icon.png":
            self._send_file("image/png", ICON_PATH, "public, max-age=604800")
            return
        if path == "/":
            body = render_page(collect_view()).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self._json(404, {"ok": False, "message": "Not found"})

    def _send_file(self, content_type: str, path: str, cache_control: str) -> None:
        try:
            with open(path, "rb") as handle:
                body = handle.read()
        except OSError:
            self._json(404, {"ok": False, "message": "Not found"})
            return
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", cache_control)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def main() -> None:
    port = env_int("PORT", 3000)
    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    print(f"litecoin-node dashboard listening on 0.0.0.0:{port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
