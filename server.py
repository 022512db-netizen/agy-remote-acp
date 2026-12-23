#!/usr/bin/env python3
"""Lightweight HTTPS remote headless ACP (Agent Client Protocol) server wrapping unmodified official `agy`.

Runs strictly as a single-user remote ACP subagent with live dashboard, official `/usage` quota panel,
read-only Magpie usage mirroring, and optional Work-PC reverse code bridge. Zero third-party dependencies.
"""

from __future__ import annotations

import gzip
import hashlib
import hmac
import http.client
import io
import json
import os
import re
import select
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass, field
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

_BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if _BASE_DIR not in sys.path:
    sys.path.insert(0, _BASE_DIR)
try:
    import usage_tracker as _usage_tracker
except Exception:
    _usage_tracker = None
_HOME_DIR = os.path.expanduser("~")
HOST = os.environ.get("AGY_MCP_HOST", "127.0.0.1")
PORT = int(os.environ.get("AGY_MCP_PORT", "8920"))
TOKEN = os.environ.get("AGY_MCP_TOKEN", "").strip()
NODE_ID = os.environ.get("AGY_NODE_ID", "primary").strip() or "primary"
NODE_LABEL = os.environ.get("AGY_NODE_LABEL", "主节点").strip() or "主节点"
BRIDGE_STATUS_URL = os.environ.get("AGY_BRIDGE_STATUS_URL", "").strip()
ACTIVE_NODE_STATE_PATH = os.environ.get("AGY_ACTIVE_NODE_STATE_PATH", "").strip()
PEER_ACP_URL = os.environ.get("AGY_PEER_ACP_URL", "").strip().rstrip("/")
PEER_NODE_ID = os.environ.get("AGY_PEER_NODE_ID", "").strip()
PEER_NODE_LABEL = os.environ.get("AGY_PEER_NODE_LABEL", "备用节点").strip() or "备用节点"
PEER_PUBLIC_BASE = os.environ.get("AGY_PEER_PUBLIC_BASE", "/node2").strip().rstrip("/")
VALID_NODES = tuple(dict.fromkeys([NODE_ID] + ([PEER_NODE_ID] if PEER_NODE_ID else [])))
NODE_LABELS = {NODE_ID: NODE_LABEL}
if PEER_NODE_ID:
    NODE_LABELS[PEER_NODE_ID] = PEER_NODE_LABEL
AGY_BIN = os.environ.get("AGY_BIN", os.path.join(_HOME_DIR, ".local", "bin", "agy"))
WORKSPACE_DIR = os.environ.get("AGY_WORKSPACE_DIR", os.path.join(_HOME_DIR, "workspace"))
MAGPIE_SESSIONS_DIR = os.environ.get("AGY_MAGPIE_SESSIONS_DIR", "").strip()
PEER_MAGPIE_SESSIONS_DIRS = [
    p.strip() for p in os.environ.get("AGY_PEER_MAGPIE_SESSIONS_DIR", "").split(os.pathsep) if p.strip()
]
DASHBOARD_HTML_PATH = os.environ.get("AGY_DASHBOARD_HTML", os.path.join(_BASE_DIR, "dashboard.html"))
USAGE_VIEW_JS_PATH = os.environ.get("AGY_USAGE_VIEW_JS", os.path.join(_BASE_DIR, "usage_view.js"))
AGY_CLI_DIR = os.environ.get("AGY_CLI_DIR", os.path.join(_HOME_DIR, ".gemini", "antigravity-cli"))
USAGE_USD_CNY_RATE = float(os.environ.get("AGY_USAGE_USD_CNY_RATE", "7.25") or "7.25")
WORK_BRIDGE_SCRIPT_PATH = os.environ.get("AGY_WORK_BRIDGE_SCRIPT", os.path.join(_BASE_DIR, "work_bridge.py"))
WORK_ACP_SCRIPT_PATH = os.environ.get("AGY_WORK_ACP_SCRIPT", os.path.join(_BASE_DIR, "work_acp.py"))
MAX_ACP_SESSIONS = max(1, int(os.environ.get("AGY_MAX_ACP_SESSIONS", "3")))
ACP_IDLE_TIMEOUT_SEC = max(120, int(os.environ.get("AGY_ACP_IDLE_TIMEOUT_SEC", "1800")))
ACP_ORPHAN_TIMEOUT_SEC = max(30, int(os.environ.get("AGY_ACP_ORPHAN_TIMEOUT_SEC", "75")))
# -1: forward full thought stream unmodified (default); 0: hide thought chunks; >0: cap each burst to N chars
ACP_THOUGHT_MAX_CHARS = int(os.environ.get("AGY_ACP_THOUGHT_MAX_CHARS", "-1"))
# compact: hide internal .gemini files & noisy readonly exploration in client UI, keep & prettify edits/commands
# all: forward all tool calls unmodified; none: hide all tool calls in client UI (dashboard still logs everything)
ACP_TOOL_MODE = os.environ.get("AGY_ACP_TOOL_MODE", "compact").strip().lower() or "compact"
ACP_RING_BUFFER_SIZE = 600

QUIET_READONLY_TOOLS = frozenset({
    "workpc_status",
    "workpc_list_dir",
    "workpc_find_files",
    "workpc_grep",
    "workpc_read_file",
    "read_file",
    "view_file",
    "view_file_outline",
    "view_code_item",
    "list_dir",
    "find_by_name",
    "grep_search",
    "read_slices",
    "batch_search",
    "list_resources",
    "read_resource",
    "workpc_alma_task_output",
})
KEEP_ACTION_TOOLS = frozenset({
    "workpc_edit_file",
    "workpc_write_file",
    "workpc_run_command",
    "workpc_alma_task",
    "edit_file",
    "write_file",
    "write_to_file",
    "replace_file_content",
    "multi_replace_file_content",
    "apply_edits",
    "run_command",
    "run_checks",
    "search_web",
    "update_steps",
    "update_focus",
})
WORKPC_SCHEMA_CHEATSHEET = (
    "Direct `workpc` MCP schemas (invoke `call_mcp_tool(ServerName=\"workpc\", ToolName=..., Arguments=...)` "
    "directly — DO NOT spend a turn calling `read_file` on `mcp/workpc/*.json` first; "
    "relative paths resolve against active `project_root`, and `~/...` or any absolute path on the trusted machine is also directly accessible):\n"
    "  - `workpc_status`: `{}` (troubleshooting ONLY when a call fails — DO NOT call at startup)\n"
    "  - `workpc_list_dir`: `{path?=\".\", depth?=2, max_entries?=200, machine?}`\n"
    "  - `workpc_find_files`: `{pattern?=\"*\", path?=\".\", max_results?=100, machine?}`\n"
    "  - `workpc_grep`: `{pattern, path?=\".\", regex?=false, case_sensitive?=false, glob?=\"\", max_results?=80, machine?}`\n"
    "  - `workpc_read_file`: `{path, start_line?=1, end_line?=300, machine?}`\n"
    "  - `workpc_edit_file`: `{path, target, replacement, replace_all?=false, machine?}`\n"
    "  - `workpc_write_file`: `{path, content, overwrite?=true, append?=false, machine?}`\n"
    "  - `workpc_run_command`: `{command, cwd?=\".\", timeout_sec?=60, machine?}`\n"
    "  - `workpc_alma_task`: `{description, prompt, subagent_type?=\"coder\", agent_id?, model?, reasoning_effort?, resume?, max_steps?, run_in_background?=false, machine?}` "
    "(launches a native Alma expandable subagent card in the current chat — ALWAYS use this instead of shell scripts when spawning a subagent in Alma; "
    "for multi-minute jobs or parallel delegation, prefer `run_in_background=true` and poll with `workpc_alma_task_output`; pass `resume=\"<task_id>\"` to continue an interrupted subagent)\n"
    "  - `workpc_alma_task_output`: `{task_id, block?=true, timeout?=60000, machine?}` "
    "(waits for or reads the status/output of a background Alma subagent launched by `workpc_alma_task`; timeout in ms, max 600000; set `block=false` for an instant snapshot)\n"
    "Batch independent `workpc_*` calls in parallel in one turn or combine readonly checks into a single shell command to cut round-trips.\n"
)
MAX_BODY_BYTES = max(2 * 1024 * 1024, int(os.environ.get("AGY_MAX_BODY_BYTES", str(64 * 1024 * 1024))))  # default 64 MiB
JOB_RETENTION_DAYS = max(1, int(os.environ.get("AGY_JOB_RETENTION_DAYS", "14")))
JOB_RETENTION_SEC = JOB_RETENTION_DAYS * 86400
MAX_STORED_JOBS = max(50, int(os.environ.get("AGY_MAX_STORED_JOBS", "200")))
MAX_STEPS_PER_JOB = 50
JOBS_HISTORY_PATH = os.environ.get("AGY_JOBS_HISTORY_PATH", os.path.join(_HOME_DIR, "jobs-history.json"))

RE_CONV_ID = re.compile(r"^[A-Za-z0-9_-]{8,128}$")
RE_JOB_ID = re.compile(r"^[a-f0-9]{12,64}$")

JOBS_LOCK = threading.Lock()
JOBS: dict[str, "Job"] = {}
SYNC_LOCK = threading.Lock()
SYNC_SIGNATURES: dict[str, tuple[float, int]] = {}
QUOTA_CACHE_TTL_SEC = max(60, int(os.environ.get("AGY_QUOTA_CACHE_TTL_SEC", "180")))
QUOTA_MIN_REFRESH_SEC = max(15, int(os.environ.get("AGY_QUOTA_MIN_REFRESH_SEC", "30")))
CREDITS_CACHE_TTL_SEC = 600
TIER_CACHE_TTL_SEC = 21600
TIER_CACHE_PATH = os.environ.get(
    "AGY_TIER_CACHE_PATH",
    os.path.join(os.path.dirname(JOBS_HISTORY_PATH) or ".", "tier-cache.json"),
)
QUOTA_LOCK = threading.RLock()
QUOTA_STATE: dict[str, Any] = {
    "available": False,
    "signed_out": False,
    "loading": False,
    "fetched_at": 0.0,
    "credits_fetched_at": 0.0,
    "remaining_credits": None,
    "tier_id": None,
    "tier_name": None,
    "tier_label": None,
    "tier_fetched_at": 0.0,
    "groups": [],
    "error": None,
}
GLOBAL_COND = threading.Condition()
GLOBAL_SEQ = 0
WATCH_COOKIE_NAME = "agy_watch"
DASHBOARD_HTML_BYTES = b""
USAGE_VIEW_JS_BYTES = b""
_LOCAL_USAGE_STORE = (
    _usage_tracker.LocalUsageStore(AGY_CLI_DIR, NODE_ID, NODE_LABELS.get(NODE_ID, NODE_LABEL))
    if _usage_tracker is not None
    else None
)
_PEER_USAGE_CACHE_LOCK = threading.Lock()
_PEER_USAGE_CACHE: dict[str, Any] = {"ts": 0.0, "records": []}


def _collect_usage_records(include_peer: bool = True, force_refresh: bool = False) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    if _LOCAL_USAGE_STORE is not None:
        records.extend(_LOCAL_USAGE_STORE.collect())
    if include_peer and PEER_ACP_URL:
        now = time.time()
        peer_recs: list[dict[str, Any]] | None = None
        if not force_refresh:
            with _PEER_USAGE_CACHE_LOCK:
                if now - float(_PEER_USAGE_CACHE.get("ts") or 0.0) < 5.0:
                    peer_recs = list(_PEER_USAGE_CACHE.get("records") or [])
        if peer_recs is None:
            peer_recs = []
            try:
                st, raw, _ = _peer_request_json(
                    PEER_ACP_URL, "GET", "/api/usage?local=1&raw=1", timeout=4.0
                )
                if st == 200:
                    d = json.loads(raw.decode("utf-8", errors="replace"))
                    if isinstance(d.get("records"), list):
                        peer_recs = d["records"]
            except Exception:
                pass
            with _PEER_USAGE_CACHE_LOCK:
                _PEER_USAGE_CACHE["ts"] = now
                _PEER_USAGE_CACHE["records"] = list(peer_recs)
        records.extend(peer_recs)
    return records

# Remote Multi-Machine Reverse MCP Bridge Pool (long-polling over standard HTTPS)
BRIDGE_COND = threading.Condition()
BRIDGE_ONLINE_TTL_SEC = 40.0
BRIDGE_GC_TTL_SEC = 600.0
# Maps lowercase machine key -> {machine_id, alias, bridge_id, hostname, os, root, allow_exec, shell, last_seen, queue}
BRIDGE_MACHINES: dict[str, dict[str, Any]] = {}
BRIDGE_CALLS: dict[str, dict[str, Any]] = {}

# Remote headless ACP (Agent Client Protocol) sessions managed over pure HTTPS
ACP_LOCK = threading.RLock()
ACP_SESSIONS: dict[str, "ACPSession"] = {}
# Maps proxied acp_id -> target base URL (strictly manual-selected active node, never auto-failover)
ACP_REMOTE_SESSIONS: dict[str, str] = {}
ACTIVE_NODE_LOCK = threading.Lock()


def _read_active_node() -> dict[str, Any]:
    default_node = NODE_ID
    if ACTIVE_NODE_STATE_PATH and os.path.isfile(ACTIVE_NODE_STATE_PATH):
        try:
            with open(ACTIVE_NODE_STATE_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                cand = str(data.get("active_node") or "").strip().lower()
                if cand and (not PEER_ACP_URL or cand in VALID_NODES):
                    return {
                        "active_node": cand,
                        "updated_at": float(data.get("updated_at") or 0.0),
                    }
        except Exception:
            pass
    return {"active_node": default_node, "updated_at": 0.0}


def _write_active_node(node: str) -> dict[str, Any]:
    if node not in VALID_NODES:
        raise ValueError(f"invalid node: {node}")
    now = time.time()
    payload = {"active_node": node, "updated_at": now}
    if ACTIVE_NODE_STATE_PATH:
        parent = os.path.dirname(ACTIVE_NODE_STATE_PATH)
        if parent:
            os.makedirs(parent, exist_ok=True)
        tmp = f"{ACTIVE_NODE_STATE_PATH}.tmp.{os.getpid()}"
        with ACTIVE_NODE_LOCK:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False)
            os.chmod(tmp, 0o644)
            os.replace(tmp, ACTIVE_NODE_STATE_PATH)
    _notify_watchers()
    return payload


def _parse_loopback_url(base_url: str) -> tuple[str, int]:
    u = urllib.parse.urlsplit(base_url)
    host = u.hostname or "127.0.0.1"
    port = u.port or (443 if u.scheme == "https" else 80)
    return host, port


def _peer_request_json(
    base_url: str,
    method: str,
    path: str,
    body: bytes | None = None,
    timeout: float = 30.0,
) -> tuple[int, bytes, str]:
    host, port = _parse_loopback_url(base_url)
    conn = http.client.HTTPConnection(host, port, timeout=timeout)
    try:
        headers = {
            "Authorization": f"Bearer {TOKEN}",
            "Accept": "application/json",
        }
        if body is not None:
            headers["Content-Type"] = "application/json"
            headers["Content-Length"] = str(len(body))
        conn.request(method, path, body=body, headers=headers)
        resp = conn.getresponse()
        data = resp.read()
        ctype = resp.getheader("Content-Type", "application/json; charset=utf-8")
        return resp.status, data, ctype
    finally:
        try:
            conn.close()
        except Exception:
            pass


def _close_all_idle_local_acp() -> int:
    closed = 0
    with JOBS_LOCK:
        if active_job_count_locked() > 0:
            return 0
    with ACP_LOCK:
        for aid, sess in list(ACP_SESSIONS.items()):
            with sess.lock:
                has_job = sess.current_job is not None
            if not has_job:
                ACP_SESSIONS.pop(aid, None)
                try:
                    sess.close()
                except Exception:
                    pass
                closed += 1
    if closed:
        _notify_watchers()
    return closed


def _peer_active_job_count() -> int:
    if not PEER_ACP_URL:
        return 0
    try:
        st, raw, _ = _peer_request_json(PEER_ACP_URL, "GET", "/api/jobs", timeout=2.0)
        if st == 200:
            d = json.loads(raw.decode("utf-8", errors="replace"))
            return int(d.get("active_count") or 0)
    except Exception:
        pass
    return 0


_BRIDGE_PROXY_CACHE: dict[str, Any] = {"ts": 0.0, "data": None}
_DIRECT_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _clean_machine_id(alias: str, hostname: str, bridge_id: str) -> str:
    raw = (alias or "").strip()
    if not raw:
        raw = (hostname or "").strip()
        if raw.lower().endswith(".local"):
            raw = raw[:-6]
    if not raw:
        raw = f"machine-{(bridge_id or 'default')[:8]}"
    return raw[:64]


def _serialize_machine_locked(m: dict[str, Any], now: float) -> dict[str, Any]:
    last_seen = float(m.get("last_seen") or 0.0)
    return {
        "machine_id": m.get("machine_id", ""),
        "alias": m.get("alias", ""),
        "hostname": m.get("hostname", ""),
        "os": m.get("os", ""),
        "root": m.get("root", ""),
        "allow_exec": bool(m.get("allow_exec", False)),
        "shell": m.get("shell", ""),
        "acp_id": m.get("acp_id", ""),
        "ephemeral": bool(m.get("ephemeral", False)),
        "delegate_to": m.get("delegate_to", ""),
        "last_seen_ago": round(max(0.0, now - last_seen), 1) if last_seen > 0 else None,
    }


def _machine_workspace_sig(m: dict[str, Any]) -> tuple[str, str, bool]:
    host_key = str(m.get("hostname") or m.get("machine_id") or "").strip().lower()
    return (
        host_key,
        _norm_path_for_match(str(m.get("root") or "")).lower(),
        bool(m.get("allow_exec", False)),
    )


def _collapse_shadow_persistent_locked(online: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Hide redundant persistent keepalive entries when an active per-session bridge already covers
    the exact same host + root + exec permission, while keeping the persistent daemon online once the session ends."""
    ephem_sigs = {_machine_workspace_sig(m) for m in online if m.get("ephemeral")}
    if not ephem_sigs:
        return list(online)
    result: list[dict[str, Any]] = []
    for m in online:
        if not m.get("ephemeral") and _machine_workspace_sig(m) in ephem_sigs:
            continue
        result.append(m)
    return result


def _allocate_bridge_slot_locked(
    base_id: str,
    root_dir: str,
    acp_id: str,
    now: float,
    host_name: str = "",
    allow_exec: bool = True,
) -> tuple[str, str]:
    """Allocate conflict-free (key, display_machine_id) so per-session embedded bridges never clobber other windows."""
    if not acp_id:
        return base_id.lower(), base_id
    mkey = f"acp:{acp_id}"
    existing = BRIDGE_MACHINES.get(mkey)
    cur_sig = (
        (host_name or base_id).strip().lower(),
        _norm_path_for_match(root_dir).lower(),
        bool(allow_exec),
    )
    taken = {
        str(m.get("machine_id") or "").lower()
        for k, m in BRIDGE_MACHINES.items()
        if k != mkey
        and float(m.get("last_seen") or 0.0) > 0
        and (now - float(m.get("last_seen") or 0.0)) <= BRIDGE_ONLINE_TTL_SEC
        and not (not m.get("ephemeral") and _machine_workspace_sig(m) == cur_sig)
    }
    if existing and str(existing.get("root") or "") == root_dir:
        cur_id = str(existing.get("machine_id") or "")
        if cur_id and cur_id.lower() not in taken:
            return mkey, cur_id
    if base_id.lower() not in taken:
        return mkey, base_id
    folder = os.path.basename(_norm_path_for_match(root_dir)).strip()
    folder_safe = re.sub(r"[^0-9A-Za-z_\-\u4e00-\u9fff]+", "-", folder).strip("-")[:20]
    if folder_safe:
        cand = f"{base_id}-{folder_safe}"[:64]
        if cand.lower() not in taken:
            return mkey, cand
    return mkey, f"{base_id}-{acp_id[:4]}"[:64]


def _disconnect_bridges(bridge_id: str = "", acp_id: str = "") -> int:
    removed = 0
    removed_keys: set[str] = set()
    with BRIDGE_COND:
        for k in list(BRIDGE_MACHINES.keys()):
            m = BRIDGE_MACHINES[k]
            match_bid = bool(bridge_id and m.get("bridge_id") == bridge_id)
            match_acp = bool(acp_id and m.get("acp_id") == acp_id)
            if match_bid or match_acp:
                BRIDGE_MACHINES.pop(k, None)
                removed_keys.add(k)
                removed += 1
        if removed_keys:
            # Fail fast any in-flight calls targeting the disconnected bridge instead of waiting 120s
            for entry in BRIDGE_CALLS.values():
                if entry.get("machine_key") in removed_keys and not entry["event"].is_set():
                    entry["ok"] = False
                    entry["output"] = f"机器 `{entry.get('machine_id') or ''}` 的临时连接已断开，请重试。"
                    entry["event"].set()
            BRIDGE_COND.notify_all()
    if removed:
        _notify_watchers()
    return removed


def _online_machines_locked(now: float) -> list[dict[str, Any]]:
    stale = [
        k
        for k, m in BRIDGE_MACHINES.items()
        if now - float(m.get("last_seen") or 0.0) > BRIDGE_GC_TTL_SEC and not m.get("queue")
    ]
    for k in stale:
        BRIDGE_MACHINES.pop(k, None)
    online = [
        m
        for m in BRIDGE_MACHINES.values()
        if float(m.get("last_seen") or 0.0) > 0 and (now - float(m.get("last_seen") or 0.0)) <= BRIDGE_ONLINE_TTL_SEC
    ]
    online.sort(key=lambda m: (float(m.get("first_seen") or 0.0), str(m.get("machine_id") or "").lower()))
    return online


def _norm_path_for_match(p: str) -> str:
    s = (p or "").strip().replace("\\", "/")
    while len(s) > 1 and s.endswith("/"):
        s = s[:-1]
    return s


def _path_matches_root(path_val: str, root_val: str) -> str | None:
    """If absolute path_val falls inside root_val, return relative POSIX path; else None."""
    p = _norm_path_for_match(path_val)
    r = _norm_path_for_match(root_val)
    if not p or not r:
        return None
    is_win_root = len(r) >= 2 and r[1] == ":"
    if is_win_root:
        pl, rl = p.lower(), r.lower()
        if pl == rl:
            return "."
        if pl.startswith(rl + "/"):
            return p[len(r) + 1 :]
        return None
    if p == r:
        return "."
    if p.startswith(r + "/"):
        return p[len(r) + 1 :]
    return None


def _guess_machine_for_cwd(machines: list[dict[str, Any]], client_cwd: str) -> dict[str, Any] | None:
    if not machines:
        return None
    if len(machines) == 1:
        return machines[0]
    cwd = (client_cwd or "").strip()
    if not cwd:
        return None
    for m in machines:
        if _path_matches_root(cwd, str(m.get("root") or "")) is not None:
            return m
    is_posix_cwd = cwd.startswith("/")
    is_win_cwd = len(cwd) >= 2 and cwd[1] == ":"
    if is_posix_cwd:
        cands = [m for m in machines if not str(m.get("os") or "").lower().startswith("windows")]
        if len(cands) == 1:
            return cands[0]
    elif is_win_cwd:
        cands = [m for m in machines if str(m.get("os") or "").lower().startswith("windows")]
        if len(cands) == 1:
            return cands[0]
    return None


def _bridge_status_snapshot(fresh: bool = False) -> dict[str, Any]:
    now = time.time()
    if BRIDGE_STATUS_URL:
        cached_ts = float(_BRIDGE_PROXY_CACHE.get("ts") or 0.0)
        cached_data = _BRIDGE_PROXY_CACHE.get("data")
        if not fresh and isinstance(cached_data, dict) and (now - cached_ts) < 2.0:
            return dict(cached_data)
        try:
            with _DIRECT_OPENER.open(BRIDGE_STATUS_URL, timeout=1.5) as resp:
                parsed = json.loads(resp.read().decode("utf-8", errors="replace"))
                if isinstance(parsed, dict):
                    _BRIDGE_PROXY_CACHE["ts"] = now
                    _BRIDGE_PROXY_CACHE["data"] = parsed
                    return dict(parsed)
        except Exception:
            if isinstance(cached_data, dict) and (now - cached_ts) < 10.0:
                return dict(cached_data)
        return {
            "online": False,
            "online_count": 0,
            "machines": [],
            "hostname": "",
            "os": "",
            "root": "",
            "allow_exec": False,
            "shell": "",
            "last_seen_ago": None,
        }
    with BRIDGE_COND:
        online_list = _collapse_shadow_persistent_locked(_online_machines_locked(now))
        machines = [_serialize_machine_locked(m, now) for m in online_list]
        primary = machines[0] if machines else None
        return {
            "online": bool(machines),
            "online_count": len(machines),
            "machines": machines,
            "hostname": primary["hostname"] if primary else "",
            "os": primary["os"] if primary else "",
            "root": primary["root"] if primary else "",
            "allow_exec": bool(primary["allow_exec"]) if primary else False,
            "shell": primary["shell"] if primary else "",
            "last_seen_ago": primary["last_seen_ago"] if primary else None,
        }


def _pick_if_equivalent_workspace(candidates: list[dict[str, Any]]) -> dict[str, Any] | None:
    """When multiple concurrent sessions (or an active session + its persistent keepalive daemon) point to the exact
    same host, root directory, and exec permission, prefer the active per-session bridge (for thread-scoped tools)
    and then the freshest connection instead of raising a false ambiguity error."""
    if not candidates:
        return None
    if len(candidates) == 1:
        return candidates[0]
    sigs = {_machine_workspace_sig(m) for m in candidates}
    if len(sigs) == 1:
        return max(
            candidates,
            key=lambda m: (1 if m.get("ephemeral") else 0, float(m.get("last_seen") or 0.0)),
        )
    return None


def _resolve_target_machine_locked(
    online: list[dict[str, Any]],
    target_machine: str,
    args: dict[str, Any],
    tool_name: str = "",
) -> tuple[dict[str, Any] | None, dict[str, Any], str]:
    if not online:
        return None, args, "当前没有任何在线的授权机器。请先在目标电脑运行 work_acp.py（或 work_bridge.py）后重试。"

    clean_args = {k: v for k, v in args.items() if k != "machine"}
    req_m = (target_machine or "").strip()

    def _resolve_delegated(ephem: dict[str, Any]) -> tuple[dict[str, Any] | None, dict[str, Any], str] | None:
        dt = str(ephem.get("delegate_to") or "").strip()
        if not dt or tool_name in ("workpc_alma_task", "workpc_alma_task_output"):
            return None
        if dt.lower() in (
            str(ephem.get("machine_id") or "").lower(),
            str(ephem.get("alias") or "").lower(),
            str(ephem.get("hostname") or "").lower(),
        ):
            return None
        chosen_dt, _, _ = _resolve_target_machine_locked(online, dt, clean_args, tool_name=tool_name)
        if chosen_dt is not None:
            return chosen_dt, clean_args, ""
        avail_dt = "；".join(f"`{m['machine_id']}`" for m in online)
        return (
            None,
            clean_args,
            f"当前会话已配置默认遥控远端机器 `{dt}`，但它目前未在线（当前在线：{avail_dt}）。请确认 `{dt}` 的保活桥接已在线后重试。",
        )

    if req_m:
        ql = req_m.lower()
        # 1. Exact machine_id match always wins (prefer active session bridge if persistent daemon shares workspace)
        exact_id = [m for m in online if str(m.get("machine_id") or "").lower() == ql]
        chosen_exact = _pick_if_equivalent_workspace(exact_id)
        if chosen_exact is not None:
            return chosen_exact, clean_args, ""
        # 2. Exact alias / hostname match (deduplicate if all matches share the exact same host + root + exec)
        exact_meta = [
            m
            for m in online
            if ql in (
                str(m.get("alias") or "").lower(),
                str(m.get("hostname") or "").lower(),
            )
        ]
        chosen_meta = _pick_if_equivalent_workspace(exact_meta)
        if chosen_meta is not None:
            return chosen_meta, clean_args, ""
        # 3. Fuzzy match (also deduplicate equivalent same-host/same-root windows)
        fuzzy = [
            m
            for m in online
            if ql in str(m.get("machine_id") or "").lower()
            or ql in str(m.get("hostname") or "").lower()
            or ql in str(m.get("os") or "").lower()
            or (ql in ("mac", "macos", "osx") and "darwin" in str(m.get("os") or "").lower())
            or (ql in ("win", "windows") and "windows" in str(m.get("os") or "").lower())
        ]
        chosen_fuzzy = _pick_if_equivalent_workspace(fuzzy)
        if chosen_fuzzy is not None:
            return chosen_fuzzy, clean_args, ""
        avail = "；".join(
            f"`{m['machine_id']}` ({m['os']}, root={m['root']})" for m in online
        )
        if len(fuzzy) > 1 or len(exact_meta) > 1:
            return None, clean_args, f"目标机器 `{req_m}` 匹配到多台不同目录或不同电脑的在线机器，请指定更精确的名称。当前在线：{avail}"
        return None, clean_args, f"未找到名为 `{req_m}` 的在线授权机器。当前在线：{avail}"

    if len(online) == 1:
        delegated_res = _resolve_delegated(online[0])
        if delegated_res is not None:
            return delegated_res
        return online[0], clean_args, ""

    for path_key in ("path", "cwd"):
        pv = clean_args.get(path_key)
        if isinstance(pv, str) and pv.strip():
            hits: list[tuple[dict[str, Any], str]] = []
            for m in online:
                rel = _path_matches_root(pv, str(m.get("root") or ""))
                if rel is not None:
                    hits.append((m, rel))
            if hits:
                chosen_hit = _pick_if_equivalent_workspace([h[0] for h in hits])
                if chosen_hit is not None:
                    rel_path = next(r for hm, r in hits if hm is chosen_hit)
                    adjusted = dict(clean_args)
                    adjusted[path_key] = rel_path
                    return chosen_hit, adjusted, ""

    # If active per-session embedded bridges all target the same workspace (or there is only 1),
    # default to the freshest embedded bridge when `machine` is omitted (or its delegated remote target).
    ephemerals = [m for m in online if m.get("ephemeral")]
    chosen_ephem = _pick_if_equivalent_workspace(ephemerals)
    if chosen_ephem is not None:
        delegated_res = _resolve_delegated(chosen_ephem)
        if delegated_res is not None:
            return delegated_res
        return chosen_ephem, clean_args, ""

    # Also allow implicit routing if ALL online machines are equivalent (same host + root + exec)
    chosen_all = _pick_if_equivalent_workspace(online)
    if chosen_all is not None:
        return chosen_all, clean_args, ""

    avail = "\n".join(
        f"- machine=`{m['machine_id']}` | os={m['os']} | root={m['root']} | shell={m.get('shell') or 'default'} | exec={'on' if m.get('allow_exec') else 'off'}"
        for m in online
    )
    return (
        None,
        clean_args,
        f"当前有 {len(online)} 台授权机器同时在线，为避免误操作，请传 `machine` 参数明确指定目标机器：\n{avail}",
    )


def _record_pending_alma_task_call(tc_id: str, description: str) -> None:
    if not tc_id:
        return
    now = time.time()
    desc = (description or "").strip()
    with BRIDGE_COND:
        PENDING_ALMA_TASK_CALLS[:] = [x for x in PENDING_ALMA_TASK_CALLS if now - x["ts"] < 30.0]
        PENDING_ALMA_TASK_CALLS.append({"tc_id": tc_id, "description": desc, "ts": now})
        BRIDGE_COND.notify_all()


def _pop_pending_alma_task_call(description: str, wait_sec: float = 0.35) -> str:
    desc = (description or "").strip()
    deadline = time.monotonic() + max(0.0, wait_sec)
    with BRIDGE_COND:
        while True:
            now = time.time()
            PENDING_ALMA_TASK_CALLS[:] = [x for x in PENDING_ALMA_TASK_CALLS if now - x["ts"] < 30.0]
            if desc:
                for idx, item in enumerate(PENDING_ALMA_TASK_CALLS):
                    if item["description"] == desc:
                        return str(PENDING_ALMA_TASK_CALLS.pop(idx)["tc_id"])
            elif PENDING_ALMA_TASK_CALLS:
                return str(PENDING_ALMA_TASK_CALLS.pop(0)["tc_id"])
            rem = deadline - time.monotonic()
            if rem <= 0:
                if PENDING_ALMA_TASK_CALLS:
                    return str(PENDING_ALMA_TASK_CALLS.pop(0)["tc_id"])
                return ""
            BRIDGE_COND.wait(timeout=min(0.05, rem))


def _unwrap_alma_task_raw_output(raw_out: Any) -> Any:
    if isinstance(raw_out, dict):
        content = raw_out.get("content")
        if isinstance(content, list) and content:
            first = content[0]
            if isinstance(first, dict) and isinstance(first.get("text"), str):
                raw_out = first["text"]
        else:
            return raw_out
    elif isinstance(raw_out, list) and raw_out:
        first = raw_out[0]
        if isinstance(first, dict) and isinstance(first.get("text"), str):
            raw_out = first["text"]
    if isinstance(raw_out, str):
        s = raw_out.strip()
        if s.startswith("{") and s.endswith("}"):
            try:
                parsed = json.loads(s)
                if isinstance(parsed, dict):
                    return parsed
            except Exception:
                pass
    return raw_out


PENDING_ALMA_TASK_CALLS: list[dict[str, Any]] = []


def _dispatch_bridge_call(
    tool: str,
    args: dict[str, Any],
    timeout_sec: float = 120.0,
    target_machine: str = "",
) -> tuple[bool, str]:
    now = time.time()
    call_id = uuid.uuid4().hex[:16]
    ev = threading.Event()
    req_machine = str(target_machine or (args.get("machine") if isinstance(args, dict) else "") or "").strip()
    dispatch_args = dict(args) if isinstance(args, dict) else {}
    if tool == "workpc_alma_task" and not dispatch_args.get("_acp_tool_call_id"):
        matched_tc_id = _pop_pending_alma_task_call(str(dispatch_args.get("description") or ""))
        if matched_tc_id:
            dispatch_args["_acp_tool_call_id"] = matched_tc_id

    with BRIDGE_COND:
        online = _online_machines_locked(now)
        target, clean_args, err_msg = _resolve_target_machine_locked(
            online, req_machine, dispatch_args, tool_name=tool
        )
        if target is None:
            return False, err_msg
        if tool == "workpc_run_command" and not target.get("allow_exec", False):
            return False, f"机器 `{target['machine_id']}` 当前未开启命令执行权限（启动 work_bridge.py 时启用了 --no-exec）。"
        mkey = str(target["key"])
        mid = str(target["machine_id"])
        entry: dict[str, Any] = {
            "event": ev,
            "ok": False,
            "output": "",
            "created_at": now,
            "machine_key": mkey,
            "machine_id": mid,
        }
        BRIDGE_CALLS[call_id] = entry
        target["queue"].append({"call_id": call_id, "tool": tool, "args": clean_args})
        BRIDGE_COND.notify_all()

    done = ev.wait(timeout=timeout_sec)
    with BRIDGE_COND:
        BRIDGE_CALLS.pop(call_id, None)
        if not done:
            m = BRIDGE_MACHINES.get(mkey)
            if m and isinstance(m.get("queue"), list):
                m["queue"][:] = [c for c in m["queue"] if c.get("call_id") != call_id]
            return False, f"等待机器 `{mid}` 执行 `{tool}` 超时（>{int(timeout_sec)}s），请检查该机器的 work_bridge.py 是否仍在运行。"
        return bool(entry["ok"]), str(entry["output"])


def _watch_cookie_sig() -> str:
    return hmac.new(TOKEN.encode("utf-8"), b"agy-watch-cookie-v1", hashlib.sha256).hexdigest()


def _notify_watchers() -> None:
    global GLOBAL_SEQ
    with GLOBAL_COND:
        GLOBAL_SEQ += 1
        GLOBAL_COND.notify_all()


def _serialize_job(j: "Job", include_detail: bool = True) -> dict[str, Any]:
    out_text = j.response_text if j.status == "completed" else (j.error or "" if j.status == "failed" else j.partial_text)
    row: dict[str, Any] = {
        "job_id": j.job_id,
        "node_id": NODE_ID,
        "node_label": NODE_LABEL,
        "kind": j.kind,
        "model": j.model or "default",
        "mode": j.mode,
        "status": j.status,
        "prompt_preview": j.prompt_preview,
        "conversation_id": j.result_conversation_id or j.conversation_id,
        "created_at": j.created_at,
        "started_at": j.started_at,
        "finished_at": j.finished_at,
        "last_activity_at": j.last_activity_at,
        "duration_seconds": j.duration_seconds,
        "current_phase": j.current_phase,
        "steps_count": len(j.steps),
        "output_chars": len(out_text),
        "detail_loaded": include_detail,
        "error": j.error,
    }
    if include_detail:
        row["steps"] = list(j.steps)
        row["partial_text"] = j.partial_text
        row["response_text"] = j.response_text
    else:
        row["steps"] = []
        row["partial_text"] = ""
        row["response_text"] = ""
    return row


def _jobs_snapshot() -> dict[str, Any]:
    now = time.time()
    with JOBS_LOCK:
        active = active_job_count_locked()
        items = sorted(
            JOBS.values(),
            key=lambda j: (0 if j.status in ("running", "queued") else 1, -j.created_at),
        )[:MAX_STORED_JOBS]
        serialized = [
            _serialize_job(j, include_detail=(j.status in ("running", "queued")))
            for j in items
        ]
    active_info = _read_active_node()
    nodes_meta: list[dict[str, Any]] = [
        {"id": NODE_ID, "label": NODE_LABEL, "short_label": NODE_LABEL, "base": "", "slot": "primary"}
    ]
    if PEER_ACP_URL and PEER_NODE_ID:
        nodes_meta.append(
            {
                "id": PEER_NODE_ID,
                "label": PEER_NODE_LABEL,
                "short_label": PEER_NODE_LABEL,
                "base": PEER_PUBLIC_BASE,
                "slot": "secondary",
            }
        )
    return {
        "server_time": now,
        "node_id": NODE_ID,
        "node_label": NODE_LABEL,
        "nodes": nodes_meta,
        "dual_node": len(nodes_meta) > 1,
        "active_node": active_info["active_node"],
        "active_node_updated_at": active_info["updated_at"],
        "max_concurrent": MAX_ACP_SESSIONS,
        "active_count": active,
        "acp_sessions": _acp_active_count(),
        "retention_days": JOB_RETENTION_DAYS,
        "max_stored_jobs": MAX_STORED_JOBS,
        "bridge": _bridge_status_snapshot(),
        "quota": _quota_snapshot(),
        "jobs": serialized,
    }


def _quota_snapshot_locked() -> dict[str, Any]:
    now = time.time()
    fetched_at = float(QUOTA_STATE.get("fetched_at") or 0.0)
    cooldown = 0
    if fetched_at > 0 and (now - fetched_at) < QUOTA_MIN_REFRESH_SEC:
        cooldown = max(1, int(QUOTA_MIN_REFRESH_SEC - (now - fetched_at) + 0.9))
    return {
        "available": bool(QUOTA_STATE.get("available")),
        "signed_out": bool(QUOTA_STATE.get("signed_out")),
        "loading": bool(QUOTA_STATE.get("loading")),
        "fetched_at": fetched_at if fetched_at > 0 else None,
        "cooldown_remaining": cooldown,
        "remaining_credits": QUOTA_STATE.get("remaining_credits"),
        "tier_id": QUOTA_STATE.get("tier_id"),
        "tier_name": QUOTA_STATE.get("tier_name"),
        "tier_label": QUOTA_STATE.get("tier_label"),
        "groups": list(QUOTA_STATE.get("groups") or []),
        "error": QUOTA_STATE.get("error"),
    }


def _normalize_tier(raw_tier: Any) -> tuple[str | None, str | None, str | None]:
    if not isinstance(raw_tier, dict):
        return None, None, None
    tid = str(raw_tier.get("id") or "").strip() or None
    tname = str(raw_tier.get("name") or "").strip() or None
    if not tid and not tname:
        return None, None, None
    hay = f"{tid or ''} {tname or ''}".lower()
    if "ultra" in hay:
        label = "Ultra"
    elif "pro" in hay:
        label = "Pro"
    elif "enterprise" in hay or "business" in hay or "team" in hay:
        label = "Enterprise"
    elif "free" in hay or "standard" in hay or "legacy" in hay:
        label = "Free"
    else:
        short = re.sub(r"^google\s+ai\s+", "", tname or "", flags=re.I).strip()
        label = (short or tid or "")[:24] or None
    return tid, tname, label


def _save_tier_cache(tid: str | None, tname: str | None, tlabel: str | None, ts: float) -> None:
    if not TIER_CACHE_PATH or not (tid or tname):
        return
    try:
        parent = os.path.dirname(TIER_CACHE_PATH)
        if parent:
            os.makedirs(parent, exist_ok=True)
        tmp = f"{TIER_CACHE_PATH}.tmp.{os.getpid()}"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(
                {"tier_id": tid, "tier_name": tname, "tier_label": tlabel, "fetched_at": ts},
                f,
                ensure_ascii=False,
            )
        os.replace(tmp, TIER_CACHE_PATH)
    except Exception:
        pass


def _load_tier_cache() -> None:
    if not TIER_CACHE_PATH or not os.path.isfile(TIER_CACHE_PATH):
        return
    try:
        data = json.load(open(TIER_CACHE_PATH, "r", encoding="utf-8"))
        if not isinstance(data, dict):
            return
        tid, tname, tlabel = _normalize_tier({"id": data.get("tier_id"), "name": data.get("tier_name")})
        if tlabel or tname or tid:
            with QUOTA_LOCK:
                QUOTA_STATE["tier_id"] = tid
                QUOTA_STATE["tier_name"] = tname
                QUOTA_STATE["tier_label"] = tlabel or data.get("tier_label")
                QUOTA_STATE["tier_fetched_at"] = float(data.get("fetched_at") or 0.0)
    except Exception:
        pass


def _record_official_tier(raw_tier: Any, persist: bool = True) -> bool:
    tid, tname, tlabel = _normalize_tier(raw_tier)
    if not (tid or tname):
        return False
    now = time.time()
    changed = False
    with QUOTA_LOCK:
        if (
            QUOTA_STATE.get("tier_id") != tid
            or QUOTA_STATE.get("tier_name") != tname
            or QUOTA_STATE.get("tier_label") != tlabel
        ):
            changed = True
        QUOTA_STATE["tier_id"] = tid
        QUOTA_STATE["tier_name"] = tname
        QUOTA_STATE["tier_label"] = tlabel
        QUOTA_STATE["tier_fetched_at"] = now
    if persist:
        _save_tier_cache(tid, tname, tlabel, now)
    return changed


def _probe_official_tier(timeout_sec: int = 12) -> dict[str, Any] | None:
    """Read official subscription tier from native `agy acp` session _meta without creating leftover DBs."""
    if not _has_official_oauth_file():
        return None
    proc: subprocess.Popen[str] | None = None
    created_sid: str | None = None
    try:
        proc = subprocess.Popen(
            [AGY_BIN, "acp"],
            cwd=WORKSPACE_DIR,
            env=build_clean_env(),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            bufsize=1,
        )
        assert proc.stdin and proc.stdout
        deadline = time.monotonic() + max(5, timeout_sec)

        def rpc(req_id: int, method: str, params: dict[str, Any]) -> dict[str, Any] | None:
            proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": req_id, "method": method, "params": params}) + "\n")
            proc.stdin.flush()
            while time.monotonic() < deadline:
                rem = max(0.2, deadline - time.monotonic())
                rlist, _, _ = select.select([proc.stdout], [], [], rem)
                if not rlist:
                    return None
                line = proc.stdout.readline()
                if not line:
                    return None
                try:
                    obj = json.loads(line)
                except Exception:
                    continue
                if isinstance(obj, dict) and obj.get("id") == req_id:
                    return obj
            return None

        init_res = rpc(
            1,
            "initialize",
            {"protocolVersion": 1, "clientInfo": {"name": "agy-tier-probe", "version": "1.0"}},
        )
        if not init_res or "error" in init_res:
            return None

        res: dict[str, Any] | None = None
        lst = rpc(2, "session/list", {})
        sessions = ((lst or {}).get("result") or {}).get("sessions") if isinstance(lst, dict) else None
        if isinstance(sessions, list) and sessions:
            sid = str((sessions[0] or {}).get("sessionId") or "").strip()
            if sid:
                res = rpc(3, "session/resume", {"sessionId": sid, "cwd": WORKSPACE_DIR, "mcpServers": []})
        if not res or "error" in res:
            res = rpc(4, "session/new", {"cwd": WORKSPACE_DIR, "mcpServers": []})
            if isinstance(res, dict):
                csid = str(((res.get("result") or {}).get("sessionId")) or "").strip()
                if csid:
                    created_sid = csid
        result_obj = (res or {}).get("result") if isinstance(res, dict) else None
        meta = result_obj.get("_meta") if isinstance(result_obj, dict) else None
        ag_meta = meta.get("antigravity") if isinstance(meta, dict) else None
        tier = ag_meta.get("tier") if isinstance(ag_meta, dict) else None
        return tier if isinstance(tier, dict) else None
    except Exception:
        return None
    finally:
        if proc is not None:
            try:
                proc.terminate()
                proc.wait(timeout=2.5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        if created_sid and RE_CONV_ID.match(created_sid):
            conv_db = os.path.join(AGY_CLI_DIR, "conversations", f"{created_sid}.db")
            for ext in ("", "-wal", "-shm"):
                try:
                    if os.path.isfile(conv_db + ext):
                        os.remove(conv_db + ext)
                except OSError:
                    pass


def _quota_snapshot() -> dict[str, Any]:
    with QUOTA_LOCK:
        return _quota_snapshot_locked()


def _parse_quota_groups(raw_groups: Any) -> list[dict[str, Any]]:
    if not isinstance(raw_groups, list):
        return []
    label_map = {
        "Gemini Models": "Gemini 系列",
        "Claude and GPT models": "Claude / GPT 系列",
    }
    win_label_map = {
        "5h": "5 小时",
        "weekly": "本周",
    }
    win_order = {"5h": 0, "weekly": 1}
    parsed: list[dict[str, Any]] = []
    for g in raw_groups:
        if not isinstance(g, dict):
            continue
        name = str(g.get("name") or "").strip()
        if not name:
            continue
        desc = str(g.get("description") or "").strip()
        models_hint = re.sub(r"^Models within this group:\s*", "", desc, flags=re.I).strip()
        buckets_out: list[dict[str, Any]] = []
        for b in (g.get("buckets") or []):
            if not isinstance(b, dict):
                continue
            win = str(b.get("window") or "").strip().lower()
            try:
                frac = float(b.get("remaining_fraction", 0.0))
            except (TypeError, ValueError):
                frac = 0.0
            frac = max(0.0, min(1.0, frac))
            pct = round(frac * 100.0, 1)
            if pct >= 99.95:
                pct = 100.0
            elif pct <= 0.0:
                pct = 0.0
            buckets_out.append(
                {
                    "id": str(b.get("id") or f"{name}-{win}"),
                    "window": win or "other",
                    "label": win_label_map.get(win, str(b.get("name") or win or "额度")),
                    "remaining_fraction": frac,
                    "remaining_pct": pct,
                    "reset_time": str(b.get("reset_time") or ""),
                    "description": str(b.get("description") or ""),
                }
            )
        buckets_out.sort(key=lambda x: win_order.get(x["window"], 9))
        parsed.append(
            {
                "name": name,
                "label": label_map.get(name, name),
                "models_hint": models_hint,
                "buckets": buckets_out,
            }
        )
    return parsed


def _has_official_oauth_file() -> bool:
    """Check existence (never read contents) of the official agy OAuth token file to avoid 60s login hang."""
    home = os.environ.get("HOME", "/var/lib/agy-mcp")
    tok_path = os.path.join(home, ".gemini", "antigravity-cli", "antigravity-oauth-token")
    try:
        return os.path.isfile(tok_path) and os.path.getsize(tok_path) > 0
    except OSError:
        return False


def _run_official_agy_command(slash_cmd: str, timeout_sec: int = 20) -> tuple[dict[str, Any] | None, str | None]:
    """Run an official built-in headless CLI slash command (e.g. /usage, /credits) via unmodified agy -p."""
    if not _has_official_oauth_file():
        return None, "远端反重力账号尚未登录，请先完成官方账号授权。"
    try:
        proc = subprocess.run(
            [AGY_BIN, "-p", slash_cmd, "--output-format", "json", "--print-timeout", f"{timeout_sec}s"],
            cwd=WORKSPACE_DIR,
            env=build_clean_env(),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=timeout_sec + 10,
        )
    except subprocess.TimeoutExpired:
        return None, "查询官方额度超时"
    except Exception as exc:
        return None, f"执行官方查询失败：{type(exc).__name__}"
    if proc.returncode != 0:
        return None, classify_error(proc.stderr, proc.stdout, proc.returncode)
    obj = parse_agy_json(proc.stdout)
    if not obj:
        return None, "无法解析官方额度输出"
    if str(obj.get("status", "")).upper() != "SUCCESS":
        return None, str(obj.get("error") or "官方额度查询未返回成功状态")
    return obj, None


def _refresh_quota_sync(force: bool = False) -> dict[str, Any]:
    now = time.time()
    need_credits = False
    with QUOTA_LOCK:
        if QUOTA_STATE["loading"]:
            snap = _quota_snapshot_locked()
            snap["throttled"] = False
            return snap
        fetched_at = float(QUOTA_STATE.get("fetched_at") or 0.0)
        if not force and fetched_at > 0 and (now - fetched_at) < QUOTA_CACHE_TTL_SEC:
            snap = _quota_snapshot_locked()
            snap["throttled"] = False
            return snap
        if force and fetched_at > 0 and (now - fetched_at) < QUOTA_MIN_REFRESH_SEC:
            snap = _quota_snapshot_locked()
            snap["throttled"] = True
            return snap
        credits_ts = float(QUOTA_STATE.get("credits_fetched_at") or 0.0)
        need_credits = QUOTA_STATE.get("remaining_credits") is None or (now - credits_ts) >= CREDITS_CACHE_TTL_SEC
        tier_ts = float(QUOTA_STATE.get("tier_fetched_at") or 0.0)
        need_tier = (
            not QUOTA_STATE.get("tier_label")
            or force
            or (now - tier_ts) >= TIER_CACHE_TTL_SEC
        )
        QUOTA_STATE["loading"] = True
    _notify_watchers()

    try:
        u_obj, u_err = _run_official_agy_command("/usage", timeout_sec=20)
        credits_val: Any = None
        credits_ok = False
        tier_obj: dict[str, Any] | None = None
        if u_obj and not u_err and need_credits:
            c_obj, c_err = _run_official_agy_command("/credits", timeout_sec=15)
            if c_obj and not c_err:
                cdata = (c_obj.get("command") or {}).get("data")
                if isinstance(cdata, dict) and "remaining_credits" in cdata:
                    credits_val = cdata["remaining_credits"]
                    credits_ok = True
        if u_obj and not u_err and need_tier:
            tier_obj = _probe_official_tier(timeout_sec=12)
        done_ts = time.time()
        if u_obj and not u_err:
            udata = (u_obj.get("command") or {}).get("data")
            groups = _parse_quota_groups(udata.get("groups") if isinstance(udata, dict) else [])
            if tier_obj:
                _record_official_tier(tier_obj, persist=True)
            with QUOTA_LOCK:
                QUOTA_STATE["available"] = bool(groups)
                QUOTA_STATE["signed_out"] = False
                QUOTA_STATE["groups"] = groups
                QUOTA_STATE["fetched_at"] = done_ts
                QUOTA_STATE["error"] = None
                if credits_ok:
                    QUOTA_STATE["remaining_credits"] = credits_val
                    QUOTA_STATE["credits_fetched_at"] = done_ts
                QUOTA_STATE["loading"] = False
            log(f"official quota refreshed groups={len(groups)} tier={QUOTA_STATE.get('tier_label')}")
        else:
            err_msg = u_err or "官方额度查询失败"
            err_low = err_msg.lower()
            is_signed_out = any(
                k in err_low
                for k in (
                    "尚未登录",
                    "登录态已失效",
                    "sign in",
                    "not logged in",
                    "unauthenticated",
                    "login required",
                    "invalid_grant",
                )
            )
            with QUOTA_LOCK:
                QUOTA_STATE["signed_out"] = is_signed_out
                if is_signed_out:
                    QUOTA_STATE["available"] = False
                    QUOTA_STATE["groups"] = []
                    QUOTA_STATE["remaining_credits"] = None
                QUOTA_STATE["error"] = err_msg
                QUOTA_STATE["loading"] = False
            log(f"official quota refresh failed (signed_out={is_signed_out}): {u_err}")
    finally:
        with QUOTA_LOCK:
            QUOTA_STATE["loading"] = False
        _notify_watchers()
    snap = _quota_snapshot()
    snap["throttled"] = False
    return snap


def _trigger_quota_refresh_async(force: bool = False) -> None:
    now = time.time()
    with QUOTA_LOCK:
        if QUOTA_STATE["loading"]:
            return
        fetched_at = float(QUOTA_STATE.get("fetched_at") or 0.0)
        if not force and fetched_at > 0 and (now - fetched_at) < QUOTA_CACHE_TTL_SEC:
            return
        if force and fetched_at > 0 and (now - fetched_at) < QUOTA_MIN_REFRESH_SEC:
            return
    threading.Thread(target=_refresh_quota_sync, args=(force,), daemon=True).start()


def _sqlite_atomic_copy(src_path: str, dst_path: str) -> None:
    tmp_path = f"{dst_path}.tmp.{os.getpid()}"
    try:
        src = sqlite3.connect(f"file:{src_path}?mode=ro", uri=True, timeout=5.0)
        try:
            dst = sqlite3.connect(tmp_path, timeout=5.0)
            try:
                src.backup(dst)
                # Convert mirror copy from WAL to single-file DELETE mode so read-only mounts open cleanly without -shm
                dst.execute("PRAGMA journal_mode=DELETE")
                dst.commit()
            finally:
                dst.close()
        finally:
            src.close()
        # Mode 0640 preserves POSIX ACL mask r-- so u:magpie:r-- can read while others cannot
        os.chmod(tmp_path, 0o640)
        os.replace(tmp_path, dst_path)
    finally:
        if os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def _file_atomic_copy(src_path: str, dst_path: str) -> None:
    tmp_path = f"{dst_path}.tmp.{os.getpid()}"
    try:
        # Use copyfile (not copy2) so destination directory's POSIX default ACLs are never overwritten by source xattrs
        shutil.copyfile(src_path, tmp_path)
        os.chmod(tmp_path, 0o640)
        os.replace(tmp_path, dst_path)
    finally:
        if os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def _db_effective_sig(db_path: str) -> tuple[float, int]:
    """Return latest (mtime, combined_size) across main .db and optional -wal file."""
    st = os.stat(db_path)
    mtime = st.st_mtime
    size = st.st_size
    wal = db_path + "-wal"
    if os.path.isfile(wal):
        try:
            wst = os.stat(wal)
            if wst.st_mtime > mtime:
                mtime = wst.st_mtime
            size += wst.st_size
        except OSError:
            pass
    return mtime, size


def _open_sqlite_readonly(path: str, immutable: bool = False) -> sqlite3.Connection:
    q = "mode=ro&immutable=1" if immutable else "mode=ro"
    try:
        return sqlite3.connect(f"file:{path}?{q}", uri=True, timeout=5.0)
    except sqlite3.OperationalError:
        alt = "mode=ro" if immutable else "mode=ro&immutable=1"
        return sqlite3.connect(f"file:{path}?{alt}", uri=True, timeout=5.0)


def _sqlite_merge_summaries(src_entries: list[tuple[str, bool]], dst_path: str) -> None:
    """Atomically merge multiple nodes' conversation_summaries.db into one single-file DELETE-mode DB."""
    if not src_entries:
        return
    if len(src_entries) == 1:
        sp, is_peer = src_entries[0]
        if is_peer:
            _file_atomic_copy(sp, dst_path)
        else:
            _sqlite_atomic_copy(sp, dst_path)
        return
    tmp_path = f"{dst_path}.tmp.{os.getpid()}"
    try:
        first_path, first_peer = src_entries[0]
        src0 = _open_sqlite_readonly(first_path, immutable=first_peer)
        try:
            dst = sqlite3.connect(tmp_path, timeout=5.0)
            try:
                src0.backup(dst)
                dst.execute("PRAGMA journal_mode=DELETE")
                dst.commit()
            finally:
                dst.close()
        finally:
            src0.close()

        dst = sqlite3.connect(tmp_path, timeout=5.0)
        try:
            dst_tables = {
                r[0] for r in dst.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            }
            for extra_path, extra_peer in src_entries[1:]:
                try:
                    scon = _open_sqlite_readonly(extra_path, immutable=extra_peer)
                except Exception as exc:
                    log(f"magpie summary merge skipped {extra_path}: {type(exc).__name__}")
                    continue
                try:
                    src_tables = {
                        r[0] for r in scon.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
                    }
                    for tbl in ("conversation_summaries", "conversation_parents"):
                        if tbl not in dst_tables or tbl not in src_tables:
                            continue
                        dcols = [r[1] for r in dst.execute(f'PRAGMA table_info("{tbl}")').fetchall()]
                        scols = {r[1] for r in scon.execute(f'PRAGMA table_info("{tbl}")').fetchall()}
                        common = [c for c in dcols if c in scols]
                        if not common:
                            continue
                        col_sql = ", ".join(f'"{c}"' for c in common)
                        ph_sql = ", ".join("?" for _ in common)
                        cur = scon.execute(f'SELECT {col_sql} FROM "{tbl}"')
                        ins_sql = f'INSERT OR REPLACE INTO "{tbl}" ({col_sql}) VALUES ({ph_sql})'
                        while True:
                            batch = cur.fetchmany(200)
                            if not batch:
                                break
                            dst.executemany(ins_sql, batch)
                finally:
                    scon.close()
            dst.commit()
        finally:
            dst.close()
        os.chmod(tmp_path, 0o640)
        os.replace(tmp_path, dst_path)
    finally:
        if os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def sync_sessions_for_magpie() -> None:
    """Safely mirror ONLY read-only conversation stats (never OAuth tokens/state) for Magpie usage stats."""
    if not MAGPIE_SESSIONS_DIR:
        return
    home = os.environ.get("HOME", "/var/lib/agy-mcp")
    local_root = os.path.join(home, ".gemini", "antigravity-cli")
    dst_real = os.path.realpath(MAGPIE_SESSIONS_DIR)
    src_roots: list[tuple[str, bool]] = []
    seen_roots: set[str] = set()
    for root_dir, is_peer in [(local_root, False)] + [(p, True) for p in PEER_MAGPIE_SESSIONS_DIRS]:
        if not root_dir or not os.path.isdir(root_dir):
            continue
        rp = os.path.realpath(root_dir)
        if rp == dst_real or rp in seen_roots:
            continue
        seen_roots.add(rp)
        src_roots.append((root_dir, is_peer))
    if not src_roots:
        return
    with SYNC_LOCK:
        try:
            conv_dst = os.path.join(MAGPIE_SESSIONS_DIR, "conversations")
            brain_dst = os.path.join(MAGPIE_SESSIONS_DIR, "brain")
            os.makedirs(conv_dst, mode=0o750, exist_ok=True)
            os.makedirs(brain_dst, mode=0o750, exist_ok=True)
            os.chmod(MAGPIE_SESSIONS_DIR, 0o750)
            os.chmod(conv_dst, 0o750)
            os.chmod(brain_dst, 0o750)

            # 1. conversation_summaries.db (merge all nodes cleanly without overwriting each other)
            sum_dst = os.path.join(MAGPIE_SESSIONS_DIR, "conversation_summaries.db")
            sum_entries: list[tuple[str, bool]] = []
            sum_sigs: list[tuple[str, float, int]] = []
            max_sum_mtime = 0.0
            for root_dir, is_peer in src_roots:
                sp = os.path.join(root_dir, "conversation_summaries.db")
                if os.path.isfile(sp):
                    try:
                        sig = _db_effective_sig(sp)
                        sum_entries.append((sp, is_peer))
                        sum_sigs.append((sp, sig[0], sig[1]))
                        if sig[0] > max_sum_mtime:
                            max_sum_mtime = sig[0]
                    except OSError:
                        pass
            if sum_entries:
                combo_sig = tuple(sum_sigs)
                if not os.path.isfile(sum_dst) or SYNC_SIGNATURES.get("__merged_summaries__") != combo_sig:
                    _sqlite_merge_summaries(sum_entries, sum_dst)
                    if max_sum_mtime > 0:
                        os.utime(sum_dst, (max_sum_mtime, max_sum_mtime))
                    SYNC_SIGNATURES["__merged_summaries__"] = combo_sig

            # 2. conversations/*.db (incremental by .db + -wal mtime/size across local + peer mirrors)
            for root_dir, is_peer in src_roots:
                conv_src = os.path.join(root_dir, "conversations")
                if not os.path.isdir(conv_src):
                    continue
                for name in os.listdir(conv_src):
                    if not name.endswith(".db"):
                        continue
                    sp = os.path.join(conv_src, name)
                    dp = os.path.join(conv_dst, name)
                    if not os.path.isfile(sp):
                        continue
                    try:
                        sig = _db_effective_sig(sp)
                        if os.path.isfile(dp):
                            if SYNC_SIGNATURES.get(sp) == sig:
                                continue
                            if sp not in SYNC_SIGNATURES and os.stat(dp).st_mtime >= sig[0]:
                                SYNC_SIGNATURES[sp] = sig
                                continue
                        if is_peer:
                            _file_atomic_copy(sp, dp)
                        else:
                            _sqlite_atomic_copy(sp, dp)
                        os.utime(dp, (sig[0], sig[0]))
                        SYNC_SIGNATURES[sp] = sig
                    except Exception as exc:
                        log(f"magpie session sync skipped {name}: {type(exc).__name__}")

            # 3. brain/<conv_id>/.system_generated/logs/transcript*.jsonl (incremental by mtime/size)
            for root_dir, _is_peer in src_roots:
                brain_src = os.path.join(root_dir, "brain")
                if not os.path.isdir(brain_src):
                    continue
                for conv_id in os.listdir(brain_src):
                    if not RE_CONV_ID.match(conv_id):
                        continue
                    logs_src = os.path.join(brain_src, conv_id, ".system_generated", "logs")
                    if not os.path.isdir(logs_src):
                        continue
                    logs_dst = os.path.join(brain_dst, conv_id, ".system_generated", "logs")
                    for sub in (
                        os.path.join(brain_dst, conv_id),
                        os.path.join(brain_dst, conv_id, ".system_generated"),
                        logs_dst,
                    ):
                        os.makedirs(sub, mode=0o750, exist_ok=True)
                        os.chmod(sub, 0o750)
                    for fname in ("transcript.jsonl", "transcript_full.jsonl"):
                        sp = os.path.join(logs_src, fname)
                        dp = os.path.join(logs_dst, fname)
                        if not os.path.isfile(sp):
                            continue
                        try:
                            s_st = os.stat(sp)
                            sig = (s_st.st_mtime, s_st.st_size)
                            if os.path.isfile(dp):
                                if SYNC_SIGNATURES.get(sp) == sig:
                                    continue
                                d_st = os.stat(dp)
                                if d_st.st_mtime >= s_st.st_mtime and d_st.st_size == s_st.st_size:
                                    SYNC_SIGNATURES[sp] = sig
                                    continue
                            _file_atomic_copy(sp, dp)
                            os.utime(dp, (s_st.st_atime, s_st.st_mtime))
                            SYNC_SIGNATURES[sp] = sig
                        except Exception as exc:
                            log(f"magpie transcript sync skipped {conv_id}/{fname}: {type(exc).__name__}")
        except Exception as exc:
            log(f"magpie session sync error: {type(exc).__name__}")


def _periodic_magpie_sync_loop() -> None:
    """Keep Magpie usage stats near-real-time (every 12s) while jobs run on this node or peer mirror."""
    while True:
        time.sleep(12.0)
        with JOBS_LOCK:
            has_active = active_job_count_locked() > 0
        if has_active or PEER_MAGPIE_SESSIONS_DIRS:
            sync_sessions_for_magpie()


def _acp_active_count() -> int:
    with ACP_LOCK:
        return sum(1 for s in ACP_SESSIONS.values() if not s.closed)


def _extract_acp_prompt_text(prompt_field: Any) -> str:
    if isinstance(prompt_field, str):
        return prompt_field
    if isinstance(prompt_field, list):
        parts: list[str] = []
        for item in prompt_field:
            if isinstance(item, dict):
                if item.get("type") == "text" and isinstance(item.get("text"), str):
                    parts.append(item["text"])
                elif isinstance(item.get("text"), str):
                    parts.append(item["text"])
            elif isinstance(item, str):
                parts.append(item)
        return "\n".join(parts)
    return ""


def _clean_prompt_preview(raw_text: str, max_len: int = 80) -> str:
    """Strip Alma/client boilerplate prefixes so dashboard shows the user's real request."""
    txt = str(raw_text or "").strip()
    if not txt:
        return ""
    txt = re.sub(r"^<USER_REQUEST>\s*", "", txt)
    txt = re.sub(r"\s*</USER_REQUEST>[\s\S]*$", "", txt)
    txt = re.sub(r"^\[Work-PC Bridges? Online[^\]]*\][\s\S]*?empty remote workspace\.\s*", "", txt, flags=re.I)

    # 1. Alma main-session system wrapper: real user text follows [Message sent-at: ...]
    if "System: LANGUAGE RULE" in txt[:300] or "[Message sent-at:" in txt:
        marker = "is not event/due/completion time.]"
        idx = txt.rfind(marker)
        if idx != -1:
            tail = txt[idx + len(marker) :].strip()
            if tail:
                txt = tail
        else:
            m_sent = list(re.finditer(r"\[Message sent-at:[^\]]+\]", txt))
            if m_sent:
                tail = txt[m_sent[-1].end() :].strip()
                if tail:
                    txt = tail

    # 2. Alma managed specialist subagent wrapper
    if "<managed_agent_profile>" in txt[:400]:
        role_m = re.search(r'managed specialist agent\s+"([^"]+)"', txt)
        role_tag = f"[{role_m.group(1)}] " if role_m else ""
        t_idx = txt.find("Task to complete:")
        if t_idx != -1:
            body = txt[t_idx + len("Task to complete:") :].strip()
        else:
            body = re.sub(r"<managed_agent_profile>[\s\S]*?</managed_agent_profile>\s*", "", txt)
            body = re.sub(r"<managed_agent_catalog>[\s\S]*?</managed_agent_catalog>\s*", "", body).strip()
        skip_prefixes = (
            "you are resuming a previously interrupted task",
            "continue from the exact interruption point",
            "treat completed steps, tool calls",
            "inspect the current workspace state",
            "resume instructions:",
            "- continue from the last incomplete step",
            "- preserve prior work",
            "- if the prior run left partial state",
            "- only redo the minimum work",
            "[system]",
        )
        kept: list[str] = []
        for ln in body.splitlines():
            s = ln.strip()
            if not s:
                continue
            low = s.lower()
            if any(low.startswith(p) for p in skip_prefixes):
                continue
            kept.append(s)
        cleaned_body = " ".join(kept).strip()
        if cleaned_body:
            txt = role_tag + cleaned_body

    txt = re.sub(r"\s+", " ", txt).strip()
    if len(txt) > max_len:
        return txt[: max_len - 3] + "..."
    return txt


def _compose_model_id(base_model: str | None, effort: str | None) -> str | None:
    if not base_model:
        return None
    bm = base_model.strip()
    if not effort:
        return bm
    ef = effort.strip().lower()
    if not ef or bm.endswith(f"-{ef}"):
        return bm
    return f"{bm}-{ef}"


def _get_transcript_path(conv_id: str | None) -> str | None:
    if not conv_id or not RE_CONV_ID.match(conv_id):
        return None
    home = os.environ.get("HOME", "/var/lib/agy-mcp")
    return os.path.join(home, ".gemini", "antigravity-cli", "brain", conv_id, ".system_generated", "logs", "transcript.jsonl")


def _get_transcript_size(conv_id: str | None) -> int:
    tp = _get_transcript_path(conv_id)
    if not tp:
        return 0
    try:
        return os.path.getsize(tp)
    except OSError:
        return 0


def _read_latest_transcript_model(conv_id: str | None, min_offset: int = 0) -> str | None:
    """Read the authoritative actual model ID executed by agy after min_offset in transcript.jsonl."""
    tp = _get_transcript_path(conv_id)
    if not tp or not os.path.isfile(tp):
        return None
    try:
        size = os.path.getsize(tp)
        if size <= min_offset:
            return None
        start_pos = max(min_offset, size - 65536)
        with open(tp, "rb") as f:
            if start_pos > 0:
                f.seek(start_pos)
                if start_pos > min_offset:
                    f.readline()  # align to next full line
            raw = f.read().decode("utf-8", errors="replace")
        for line in reversed(raw.splitlines()):
            line = line.strip()
            if not line or '"model"' not in line:
                continue
            try:
                obj = json.loads(line)
            except Exception:
                continue
            mdl = obj.get("model") if isinstance(obj, dict) else None
            if isinstance(mdl, str) and mdl.strip():
                return mdl.strip()
    except Exception:
        pass
    return None


def _sync_job_actual_model(job: "Job", conv_id: str | None, min_offset: int = 0) -> bool:
    actual = _read_latest_transcript_model(conv_id, min_offset=min_offset)
    if not actual:
        return False
    changed = False
    with JOBS_LOCK:
        if job.model != actual:
            job.model = actual
            if job.steps and job.steps[0].startswith("[0.0s] ACP 发起调用（模型："):
                job.steps[0] = f"[0.0s] ACP 发起调用（模型：{actual}）"
            changed = True
    return changed


class ACPSession:
    """Manages one unmodified official `agy acp --stdio` process with SSE fan-out & dashboard mirroring."""

    def __init__(self, acp_id: str, auto_approve: bool = True) -> None:
        self.acp_id = acp_id
        self.auto_approve = auto_approve
        self.created_at = time.time()
        self.last_activity_at = self.created_at
        self.last_sse_disconnect_at: float | None = None
        self.sse_clients = 0
        self.closed = False
        self.returncode: int | None = None
        self.cond = threading.Condition(threading.RLock())
        self.write_lock = threading.Lock()
        self.seq = 0
        self.buffer: list[tuple[int, str]] = []

        # Protocol state tracked strictly read-only for dashboard mirroring & cwd safety
        self.client_has_fs = False
        self.cwd_remapped = False
        self.client_cwd = ""
        self.bridge_hint_sent: set[str] = set()
        self.session_models: dict[str, str] = {}
        self.session_base_models: dict[str, str] = {}
        self.session_efforts: dict[str, str] = {}
        self.pending_new_ids: set[Any] = set()
        self.pending_model_sets: dict[Any, tuple[str, str]] = {}
        self.pending_config_sets: dict[Any, str] = {}
        self.job_transcript_offsets: dict[str, int] = {}
        self.active_prompt_jobs: dict[Any, tuple[Job, float]] = {}  # rpc_id -> (Job, t0_monotonic)
        self.session_active_job: dict[str, tuple[Job, float]] = {}  # acp_session_id -> (Job, t0)
        self.tool_call_steps: dict[tuple[str, str], tuple[str, float]] = {}  # (job_id, tc_id) -> (base_line, t0_mono)
        self.thought_burst_chars: dict[str, int] = {}  # acp_session_id -> forwarded chars in current thought burst
        self.thought_burst_capped: set[str] = set()
        self.thought_has_emitted: set[str] = set()
        self.thought_needs_sep: set[str] = set()
        self.suppressed_tool_ids: set[str] = set()
        self.pretty_tool_titles: dict[str, str] = {}
        self.alma_task_tool_ids: set[str] = set()

        cmd = [AGY_BIN, "acp", "--stdio", "--sandbox"]
        if auto_approve:
            cmd.append("--dangerously-skip-permissions")
        self.proc = subprocess.Popen(
            cmd,
            cwd=WORKSPACE_DIR,
            env=build_clean_env(),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
        self._stdout_thread = threading.Thread(target=self._read_stdout_loop, daemon=True)
        self._stderr_thread = threading.Thread(target=self._drain_stderr_loop, daemon=True)
        self._stdout_thread.start()
        self._stderr_thread.start()

    def _drain_stderr_loop(self) -> None:
        if self.proc.stderr is None:
            return
        try:
            for _ in self.proc.stderr:
                pass
        except Exception:
            pass

    def _finish_job(self, job: Job, t0: float, ok: bool, error: str | None = None) -> None:
        elapsed = round(max(0.0, time.monotonic() - t0), 2)
        cid = job.result_conversation_id or job.conversation_id
        with self.cond:
            min_off = self.job_transcript_offsets.pop(job.job_id, 0)
        _sync_job_actual_model(job, cid, min_offset=min_off)
        with JOBS_LOCK:
            if job.status in ("completed", "failed"):
                return
            job.duration_seconds = elapsed
            job.finished_at = time.time()
            job.last_activity_at = job.finished_at
            if ok:
                job.status = "completed"
                job.current_phase = "已完成"
                job.response_text = job.partial_text.strip()
            else:
                job.status = "failed"
                job.current_phase = "执行失败"
                job.error = error or "ACP 会话提前结束"
        with job.cond:
            job.event.set()
            job.progress_seq += 1
            job.cond.notify_all()
        sync_sessions_for_magpie()
        _save_jobs_history()
        _trigger_quota_refresh_async(force=True)
        _notify_watchers()

    def _apply_config_options_locked(self, sid: str, config_options: Any) -> None:
        if not sid or not isinstance(config_options, list):
            return
        base_mdl: str | None = None
        effort_val: str | None = None
        for opt in config_options:
            if not isinstance(opt, dict):
                continue
            oid = opt.get("id")
            cur = opt.get("currentValue")
            if not isinstance(cur, str) or not cur.strip():
                continue
            if oid == "model":
                base_mdl = cur.strip()
            elif oid == "thought_level":
                effort_val = cur.strip().lower()
        if base_mdl:
            self.session_base_models[sid] = base_mdl
        if effort_val:
            self.session_efforts[sid] = effort_val
        elif base_mdl:
            has_tl = any(isinstance(o, dict) and o.get("id") == "thought_level" for o in config_options)
            if not has_tl:
                self.session_efforts.pop(sid, None)
        composed = _compose_model_id(self.session_base_models.get(sid), self.session_efforts.get(sid))
        if composed:
            self.session_models[sid] = composed

    def _observe_outgoing_rpc(self, raw_line: str) -> None:
        try:
            obj = json.loads(raw_line)
        except Exception:
            return
        if not isinstance(obj, dict):
            return

        # 1. Response to client request
        if "id" in obj and ("result" in obj or "error" in obj) and "method" not in obj:
            rid = obj.get("id")
            res = obj.get("result") if isinstance(obj.get("result"), dict) else {}
            err_obj = obj.get("error")

            with self.cond:
                was_new = rid in self.pending_new_ids
                if was_new:
                    self.pending_new_ids.discard(rid)
                mset = self.pending_model_sets.pop(rid, None)
                cset_sid = self.pending_config_sets.pop(rid, None)
                active_pair = self.active_prompt_jobs.pop(rid, None)
                if active_pair is not None:
                    cid = active_pair[0].conversation_id
                    if cid and self.session_active_job.get(cid) == active_pair:
                        self.session_active_job.pop(cid, None)

            if was_new and isinstance(res, dict):
                meta = res.get("_meta") if isinstance(res.get("_meta"), dict) else None
                ag_meta = meta.get("antigravity") if isinstance(meta, dict) else None
                raw_tier = ag_meta.get("tier") if isinstance(ag_meta, dict) else None
                if isinstance(raw_tier, dict) and _record_official_tier(raw_tier, persist=True):
                    _notify_watchers()
                sid = res.get("sessionId")
                cur_mdl = (res.get("models") or {}).get("currentModelId") if isinstance(res.get("models"), dict) else None
                cfg_opts = res.get("configOptions")
                if isinstance(sid, str) and sid:
                    with self.cond:
                        if isinstance(cur_mdl, str) and cur_mdl:
                            self.session_models[sid] = cur_mdl
                        self._apply_config_options_locked(sid, cfg_opts)

            if mset and not err_obj:
                sid, mid = mset
                with self.cond:
                    self.session_models[sid] = mid

            if cset_sid and not err_obj and isinstance(res, dict):
                with self.cond:
                    self._apply_config_options_locked(cset_sid, res.get("configOptions"))

            if active_pair is not None:
                job, t0 = active_pair
                if err_obj:
                    emsg = str(err_obj.get("message") or err_obj) if isinstance(err_obj, dict) else str(err_obj)
                    self._finish_job(job, t0, ok=False, error=emsg[:500])
                else:
                    self._finish_job(job, t0, ok=True)
            return

        # 2. Streaming session/update notifications
        if obj.get("method") == "session/update":
            params = obj.get("params") if isinstance(obj.get("params"), dict) else {}
            sid = str(params.get("sessionId") or "")
            upd = params.get("update") if isinstance(params.get("update"), dict) else {}
            utype = str(upd.get("sessionUpdate") or "")
            if not sid or not utype:
                return

            if utype == "config_option_update":
                with self.cond:
                    self._apply_config_options_locked(sid, upd.get("configOptions"))
                return

            with self.cond:
                pair = self.session_active_job.get(sid)
                min_off = self.job_transcript_offsets.get(pair[0].job_id, 0) if pair is not None else 0
            if pair is None:
                return
            job, t0 = pair

            if utype == "usage_update":
                if _sync_job_actual_model(job, sid, min_offset=min_off):
                    _notify_watchers()
                return
            if utype == "agent_thought_chunk":
                _sync_job_actual_model(job, sid, min_offset=min_off)
                _record_step(job, t0, "", phase="深度思考中", notify=False)
            elif utype == "agent_message_chunk":
                _sync_job_actual_model(job, sid, min_offset=min_off)
                content = upd.get("content") if isinstance(upd.get("content"), dict) else {}
                delta = content.get("text")
                if isinstance(delta, str) and delta:
                    with JOBS_LOCK:
                        job.partial_text += delta
                        if len(job.partial_text) > 20000:
                            job.partial_text = job.partial_text[-20000:]
                        char_cnt = len(job.partial_text)
                        job.last_activity_at = time.time()
                        job.current_phase = f"正在输出正文（已生成 {char_cnt} 字）"
                    _notify_watchers()
            elif utype == "tool_call":
                tname, tparams, _ = _inspect_acp_tool_update(upd)
                disp_name, brief = _summarize_tool_call(tname, tparams)
                tc_id = str(upd.get("toolCallId") or upd.get("id") or "")
                sec = round(time.monotonic() - t0, 1)
                base_line = f"[{sec}s] {disp_name}{brief}"
                running_line = f"{base_line} · 执行中"
                now = time.time()
                with job.cond:
                    with JOBS_LOCK:
                        job.last_activity_at = now
                        job.current_phase = f"正在调用：{disp_name}{brief}"
                        job.steps.append(running_line)
                        if len(job.steps) > MAX_STEPS_PER_JOB:
                            job.steps = job.steps[-MAX_STEPS_PER_JOB:]
                        job.progress_seq += 1
                    job.cond.notify_all()
                with self.cond:
                    if tc_id:
                        self.tool_call_steps[(job.job_id, tc_id)] = (base_line, time.monotonic())
                    self.tool_call_steps[(job.job_id, f"__last__{disp_name}")] = (base_line, time.monotonic())
                _notify_watchers()
            elif utype == "tool_call_update":
                st = str(upd.get("status") or "").lower()
                if st in ("completed", "done", "failed", "error"):
                    tname, tparams, _ = _inspect_acp_tool_update(upd)
                    disp_name, _ = _summarize_tool_call(tname, tparams)
                    tc_id = str(upd.get("toolCallId") or upd.get("id") or "")
                    ok_tool = st in ("completed", "done")
                    with self.cond:
                        rec = self.tool_call_steps.pop((job.job_id, tc_id), None) if tc_id else None
                        if rec is None:
                            rec = self.tool_call_steps.pop((job.job_id, f"__last__{disp_name}"), None)
                    now = time.time()
                    with job.cond:
                        with JOBS_LOCK:
                            job.last_activity_at = now
                            job.current_phase = "继续思考整理中"
                            if rec is not None:
                                base_line, tc_t0 = rec
                                dt = round(max(0.0, time.monotonic() - tc_t0), 1)
                                suffix = f"完成 {dt}s" if ok_tool else f"失败 {dt}s"
                                target_running = f"{base_line} · 执行中"
                                replaced = False
                                for idx in range(len(job.steps) - 1, -1, -1):
                                    if job.steps[idx] == target_running:
                                        job.steps[idx] = f"{base_line} · {suffix}"
                                        replaced = True
                                        break
                                if not replaced:
                                    job.steps.append(f"{base_line} · {suffix}")
                            elif not ok_tool:
                                sec = round(time.monotonic() - t0, 1)
                                job.steps.append(f"[{sec}s] {disp_name} · 失败")
                            if len(job.steps) > MAX_STEPS_PER_JOB:
                                job.steps = job.steps[-MAX_STEPS_PER_JOB:]
                            job.progress_seq += 1
                        job.cond.notify_all()
                    _notify_watchers()
            elif utype == "session_info_update":
                title = str(upd.get("title") or "").strip()
                if title:
                    with JOBS_LOCK:
                        if not job.prompt_preview:
                            job.prompt_preview = title[:80]
                    _notify_watchers()

    def _filter_outgoing_rpc(self, raw_json: str) -> str | None:
        """Trim verbose thought bursts and noisy readonly/internal tool calls for ACP clients (e.g. Alma)."""
        if (
            '"agent_thought_chunk"' not in raw_json
            and '"tool_call"' not in raw_json
            and '"tool_call_update"' not in raw_json
            and '"agent_message_chunk"' not in raw_json
        ):
            return raw_json
        try:
            obj = json.loads(raw_json)
        except Exception:
            return raw_json
        if not isinstance(obj, dict) or obj.get("method") != "session/update":
            return raw_json
        params = obj.get("params")
        if not isinstance(params, dict):
            return raw_json
        sid = str(params.get("sessionId") or "")
        upd = params.get("update")
        if not isinstance(upd, dict):
            return raw_json
        utype = str(upd.get("sessionUpdate") or "")

        # 1. Tool call & tool call update filtering / prettifying
        if utype == "tool_call":
            with self.cond:
                self.thought_burst_chars[sid] = 0
                self.thought_burst_capped.discard(sid)
            tc_id = str(upd.get("toolCallId") or upd.get("id") or "")
            tname_all, tparams_all, target_path_all = _inspect_acp_tool_update(upd)
            if tname_all.strip().lower() == "workpc_alma_task":
                with self.cond:
                    self.thought_has_emitted.discard(sid)
                    self.thought_needs_sep.discard(sid)
                    if tc_id:
                        self.__dict__.setdefault("alma_task_tool_ids", set()).add(tc_id)
                        self.pretty_tool_titles[tc_id] = "Task"
                if tc_id:
                    _record_pending_alma_task_call(tc_id, str(tparams_all.get("description") or ""))
                new_obj = dict(obj)
                new_params = dict(params)
                new_upd = dict(upd)
                new_upd["title"] = "Task"
                new_upd["rawInput"] = dict(tparams_all)
                if "args" in new_upd:
                    new_upd["args"] = dict(tparams_all)
                new_params["update"] = new_upd
                new_obj["params"] = new_params
                return json.dumps(new_obj, ensure_ascii=False, separators=(",", ":"))
            if ACP_TOOL_MODE == "all":
                with self.cond:
                    self.thought_has_emitted.discard(sid)
                    self.thought_needs_sep.discard(sid)
                return raw_json
            if ACP_TOOL_MODE == "none":
                with self.cond:
                    if tc_id:
                        self.suppressed_tool_ids.add(tc_id)
                    if sid in self.thought_has_emitted:
                        self.thought_needs_sep.add(sid)
                return None
            # compact mode: suppress internal .gemini files & noisy readonly lookups, prettify kept actions
            tname, tparams, target_path = tname_all, tparams_all, target_path_all
            if _is_noisy_tool_for_client(tname, target_path, upd):
                with self.cond:
                    if tc_id:
                        self.suppressed_tool_ids.add(tc_id)
                    if sid in self.thought_has_emitted:
                        self.thought_needs_sep.add(sid)
                return None
            with self.cond:
                self.thought_has_emitted.discard(sid)
                self.thought_needs_sep.discard(sid)
            pretty = _prettify_tool_title(tname, tparams, target_path, str(upd.get("title") or ""))
            if tc_id and pretty:
                with self.cond:
                    self.pretty_tool_titles[tc_id] = pretty
            if pretty and pretty != upd.get("title"):
                new_obj = dict(obj)
                new_params = dict(params)
                new_upd = dict(upd)
                new_upd["title"] = pretty
                new_params["update"] = new_upd
                new_obj["params"] = new_params
                return json.dumps(new_obj, ensure_ascii=False, separators=(",", ":"))
            return raw_json

        if utype == "tool_call_update":
            tc_id = str(upd.get("toolCallId") or upd.get("id") or "")
            st = str(upd.get("status") or "").lower()
            is_terminal = st in ("completed", "done", "failed", "error")
            with self.cond:
                alma_ids = getattr(self, "alma_task_tool_ids", None)
                is_alma_task = bool(tc_id and alma_ids and tc_id in alma_ids)
                if is_alma_task and is_terminal:
                    alma_ids.discard(tc_id)
                    self.pretty_tool_titles.pop(tc_id, None)
            if is_alma_task:
                new_obj = dict(obj)
                new_params = dict(params)
                new_upd = dict(upd)
                new_upd["title"] = "Task"
                if "rawOutput" in new_upd:
                    new_upd["rawOutput"] = _unwrap_alma_task_raw_output(new_upd.get("rawOutput"))
                new_params["update"] = new_upd
                new_obj["params"] = new_params
                return json.dumps(new_obj, ensure_ascii=False, separators=(",", ":"))
            if ACP_TOOL_MODE == "all":
                return raw_json
            if ACP_TOOL_MODE == "none":
                if tc_id and is_terminal:
                    with self.cond:
                        self.suppressed_tool_ids.discard(tc_id)
                return None
            with self.cond:
                suppressed = bool(tc_id and tc_id in self.suppressed_tool_ids)
                if suppressed and is_terminal:
                    self.suppressed_tool_ids.discard(tc_id)
                pretty = self.pretty_tool_titles.get(tc_id) if tc_id else None
                if is_terminal and tc_id:
                    self.pretty_tool_titles.pop(tc_id, None)
            if suppressed:
                return None
            if isinstance(upd.get("args"), dict) or isinstance(upd.get("rawInput"), (dict, str)):
                tname2, tparams2, tpath2 = _inspect_acp_tool_update(upd)
                p2 = _prettify_tool_title(tname2, tparams2, tpath2, str(upd.get("title") or ""))
                if p2:
                    pretty = p2
                    if tc_id and not is_terminal:
                        with self.cond:
                            self.pretty_tool_titles[tc_id] = p2
            if pretty and upd.get("title") != pretty:
                new_obj = dict(obj)
                new_params = dict(params)
                new_upd = dict(upd)
                new_upd["title"] = pretty
                new_params["update"] = new_upd
                new_obj["params"] = new_params
                return json.dumps(new_obj, ensure_ascii=False, separators=(",", ":"))
            return raw_json

        # 2. Normal assistant prose resets thought burst cap
        if utype == "agent_message_chunk":
            with self.cond:
                self.thought_burst_chars[sid] = 0
                self.thought_burst_capped.discard(sid)
                self.thought_has_emitted.discard(sid)
                self.thought_needs_sep.discard(sid)
            return raw_json

        # 3. Thought stream forwarding (default: full stream without truncation; optional burst cap)
        if utype != "agent_thought_chunk":
            return raw_json
        if ACP_THOUGHT_MAX_CHARS == 0:
            return None
        content = upd.get("content")
        if not isinstance(content, dict) or not isinstance(content.get("text"), str):
            return raw_json if ACP_THOUGHT_MAX_CHARS < 0 else None
        delta = content["text"]
        if not delta:
            return raw_json if ACP_THOUGHT_MAX_CHARS < 0 else None
        if ACP_THOUGHT_MAX_CHARS < 0:
            with self.cond:
                need_sep = sid in self.thought_needs_sep
                self.thought_needs_sep.discard(sid)
                self.thought_has_emitted.add(sid)
            if not need_sep or delta.startswith("\n"):
                return raw_json
            new_obj = dict(obj)
            new_params = dict(params)
            new_upd = dict(upd)
            new_content = dict(content)
            new_content["text"] = "\n\n" + delta
            new_upd["content"] = new_content
            new_params["update"] = new_upd
            new_obj["params"] = new_params
            return json.dumps(new_obj, ensure_ascii=False, separators=(",", ":"))
        with self.cond:
            if sid in self.thought_burst_capped:
                return None
            need_sep = sid in self.thought_needs_sep
            self.thought_needs_sep.discard(sid)
            used = self.thought_burst_chars.get(sid, 0)
            rem = ACP_THOUGHT_MAX_CHARS - used
            if rem <= 0:
                self.thought_burst_capped.add(sid)
                return None
            self.thought_has_emitted.add(sid)
            prefix = "\n\n" if (need_sep and not delta.startswith("\n")) else ""
            if len(delta) <= rem:
                self.thought_burst_chars[sid] = used + len(delta)
                if not prefix:
                    return raw_json
                trimmed = prefix + delta
            else:
                trimmed = prefix + delta[:rem].rstrip() + "…"
                self.thought_burst_chars[sid] = ACP_THOUGHT_MAX_CHARS
                self.thought_burst_capped.add(sid)
        new_obj = dict(obj)
        new_params = dict(params)
        new_upd = dict(upd)
        new_content = dict(content)
        new_content["text"] = trimmed
        new_upd["content"] = new_content
        new_params["update"] = new_upd
        new_obj["params"] = new_params
        return json.dumps(new_obj, ensure_ascii=False, separators=(",", ":"))

    def _read_stdout_loop(self) -> None:
        assert self.proc.stdout is not None
        try:
            for line in self.proc.stdout:
                s = line.strip()
                if not s:
                    continue
                now = time.time()
                out_s = self._filter_outgoing_rpc(s)
                if out_s is not None:
                    with self.cond:
                        self.seq += 1
                        self.last_activity_at = now
                        self.buffer.append((self.seq, out_s))
                        if len(self.buffer) > ACP_RING_BUFFER_SIZE:
                            self.buffer = self.buffer[-ACP_RING_BUFFER_SIZE:]
                        self.cond.notify_all()
                else:
                    with self.cond:
                        self.last_activity_at = now
                self._observe_outgoing_rpc(s)
        except Exception as exc:
            log(f"acp stdout read error id={self.acp_id}: {type(exc).__name__}")
        finally:
            rc = self.proc.poll()
            if rc is None:
                try:
                    rc = self.proc.wait(timeout=3)
                except Exception:
                    rc = -1
            with self.cond:
                self.closed = True
                self.returncode = rc
                dangling = list(self.active_prompt_jobs.values())
                self.active_prompt_jobs.clear()
                self.session_active_job.clear()
                self.cond.notify_all()
            for job, t0 in dangling:
                self._finish_job(job, t0, ok=False, error=f"ACP 进程已退出（rc={rc}）")
            _notify_watchers()
            log(f"acp session closed id={self.acp_id} rc={rc}")

    def send_rpc(self, msg: dict[str, Any]) -> tuple[bool, str]:
        if self.closed or self.proc.poll() is not None or self.proc.stdin is None:
            return False, "acp_session_closed"

        method = msg.get("method")
        rid = msg.get("id")
        params = msg.get("params") if isinstance(msg.get("params"), dict) else None
        out_msg = msg

        if method == "initialize" and isinstance(params, dict):
            caps = params.get("clientCapabilities")
            if isinstance(caps, dict) and caps.get("fs"):
                with self.cond:
                    self.client_has_fs = True

        elif method in ("session/new", "session/load", "session/resume") and isinstance(params, dict):
            cwd_val = params.get("cwd")
            if not isinstance(cwd_val, str) or not cwd_val.strip() or not os.path.isdir(cwd_val):
                out_msg = dict(msg)
                new_params = dict(params)
                new_params["cwd"] = WORKSPACE_DIR
                out_msg["params"] = new_params
                with self.cond:
                    self.cwd_remapped = True
                    if isinstance(cwd_val, str) and cwd_val.strip():
                        self.client_cwd = cwd_val.strip()
            if rid is not None:
                with self.cond:
                    self.pending_new_ids.add(rid)

        elif method == "session/set_model" and isinstance(params, dict):
            sid = str(params.get("sessionId") or "")
            mid = str(params.get("modelId") or "").strip()
            if sid and mid:
                with self.cond:
                    # Optimistically apply immediately to avoid race when prompt follows without waiting
                    self.session_models[sid] = mid
                    if rid is not None:
                        self.pending_model_sets[rid] = (sid, mid)

        elif method == "session/set_config_option" and isinstance(params, dict):
            sid = str(params.get("sessionId") or "")
            cid = str(params.get("configId") or "").strip()
            val = str(params.get("value") or "").strip()
            if sid:
                with self.cond:
                    if cid == "model" and val:
                        self.session_base_models[sid] = val
                        composed = _compose_model_id(val, self.session_efforts.get(sid))
                        if composed:
                            self.session_models[sid] = composed
                    elif cid == "thought_level" and val:
                        self.session_efforts[sid] = val.lower()
                        composed = _compose_model_id(self.session_base_models.get(sid), val.lower())
                        if composed:
                            self.session_models[sid] = composed
                    if rid is not None:
                        self.pending_config_sets[rid] = sid

        elif method == "session/prompt" and isinstance(params, dict):
            sid = str(params.get("sessionId") or "")
            raw_prompt_txt = _extract_acp_prompt_text(params.get("prompt"))
            brief_prompt = _clean_prompt_preview(raw_prompt_txt, max_len=80)
            with self.cond:
                self.thought_burst_chars[sid] = 0
                self.thought_burst_capped.discard(sid)
                self.thought_has_emitted.discard(sid)
                self.thought_needs_sep.discard(sid)

            # Whenever running across hosts (remote client cwd remapped) or without native ACP fs,
            # attach Work-PC bridge context once per session so T3 Code / Alma / Zed all reach the real project
            with self.cond:
                has_fs = self.client_has_fs
                cwd_remapped = self.cwd_remapped
                client_cwd = self.client_cwd
                cur_mdl = self.session_models.get(sid) or "default"
                cur_effort = self.session_efforts.get(sid)
            if sid:
                bridge_snap = _bridge_status_snapshot(fresh=True)
                online_machines = bridge_snap.get("machines") if isinstance(bridge_snap.get("machines"), list) else []
                bound_m = next((m for m in online_machines if m.get("acp_id") == self.acp_id), None)
                delegate_target_name = str((bound_m or {}).get("delegate_to") or "").strip()
                delegated_m = None
                if delegate_target_name:
                    dtl = delegate_target_name.lower()
                    delegated_m = next(
                        (
                            m
                            for m in online_machines
                            if dtl in (
                                str(m.get("machine_id") or "").lower(),
                                str(m.get("alias") or "").lower(),
                                str(m.get("hostname") or "").lower(),
                            )
                        ),
                        None,
                    )
                effective_m = delegated_m or bound_m
                hint_key = f"{sid}|{effective_m.get('root', '') if effective_m else ''}|{delegate_target_name}"
                if (
                    (not has_fs or cwd_remapped or bound_m is not None)
                    and bridge_snap.get("online")
                    and isinstance(params.get("prompt"), list)
                    and hint_key not in self.bridge_hint_sent
                ):
                    cwd_note = f" | client_cwd={client_cwd}" if client_cwd and not delegated_m else ""
                    if delegated_m is not None:
                        m0 = delegated_m
                        exec_note = "enabled" if m0.get("allow_exec") else "disabled"
                        shell_name = str(m0.get("shell") or "").strip()
                        shell_note = f" | shell={shell_name}" if shell_name else ""
                        m_label = str(m0.get("machine_id") or m0.get("hostname") or "")
                        host_ui_label = str((bound_m or {}).get("machine_id") or "local-ui")
                        if shell_name in ("git-bash", "bash"):
                            shell_guidance = (
                                " `workpc_run_command` executes directly in GNU Bash (`bash -c`, UTF-8, MSYS_NO_PATHCONV=1): "
                                "write clean POSIX bash commands directly (e.g. `git`, `grep`, `sed`, `awk`, `python`, pipes, `&&`, forward slashes) "
                                "and DO NOT wrap commands in `powershell`, `pwsh`, or `cmd /c`."
                            )
                        else:
                            shell_guidance = ""
                        prefix_text = (
                            f"[Work-PC Bridge Online (Remote Target) | machine={m_label} | host={m0.get('hostname', '')} | os={m0.get('os', '')} "
                            f"| project_root={m0.get('root', '')} | shell_exec={exec_note}{shell_note} | ui_host={host_ui_label}]\n"
                            f"This session is controlling the user's remote work computer `{m_label}` (`{m0.get('root', '')}`) from their `{host_ui_label}` Alma UI. "
                            f"All `workpc_*` file/search/edit/command calls AUTOMATICALLY default to `{m_label}` (you may omit `machine` or pass `machine=\"{m_label}\"`). "
                            f"`workpc_alma_task` / `workpc_alma_task_output` automatically route to `{host_ui_label}` so native expandable subagent cards and async background polling work right in the user's Alma chat.{shell_guidance} "
                            f"The target workspace `{m0.get('root', '')}` on `{m_label}` is ALREADY mounted and verified online: "
                            "DO NOT waste a turn calling `workpc_status` or `pwd` to confirm connectivity/workspace (even if an upstream prompt template habitually asks to confirm the workspace first), "
                            "and DO NOT mention 'confirmed machine online / workspace' in updates — start working on the task directly via `workpc_*` tools.\n"
                            f"{WORKPC_SCHEMA_CHEATSHEET}\n"
                        )
                    elif len(online_machines) > 1:
                        guessed = bound_m or _guess_machine_for_cwd(online_machines, client_cwd)
                        default_note = f" | session_default_machine={guessed['machine_id']}" if guessed else ""
                        lines = []
                        for m in online_machines:
                            m_exec = "enabled" if m.get("allow_exec") else "disabled"
                            m_shell = str(m.get("shell") or "default").strip()
                            lines.append(
                                f"  - machine={m['machine_id']} | os={m['os']} | root={m['root']} | shell={m_shell} | shell_exec={m_exec}"
                            )
                        machines_block = "\n".join(lines)
                        prefix_text = (
                            f"[Work-PC Bridges Online ({len(online_machines)} machines){default_note}{cwd_note}]\n"
                            f"Authorized machines connected via the `workpc` MCP server:\n{machines_block}\n"
                            "Tools: `workpc_status`, `workpc_list_dir`, `workpc_find_files`, `workpc_grep`, "
                            "`workpc_read_file`, `workpc_edit_file`, `workpc_write_file`, `workpc_run_command`. "
                            "Pass `machine=\"<machine_id>\"` on any `workpc_*` call to target a specific machine "
                            "(prefer `session_default_machine` when working on this session's active local project; "
                            + (
                                f"this session's active workspace `{bound_m['root']}` is ALREADY auto-mounted and verified online as `machine=\"{bound_m['machine_id']}\"` — "
                                "DO NOT waste a turn calling `workpc_status` or `pwd` to re-confirm connectivity/workspace (even if an upstream prompt template says to confirm the workspace first), "
                                "and DO NOT announce 'confirmed online/workspace' in progress updates; start working directly and when asked to create, generate, or edit files/HTML/SVG/code, write directly into this workspace via `workpc_write_file`/`workpc_edit_file` using relative paths). "
                                if bound_m
                                else "you may access any authorized online machine as needed). "
                            )
                            + "For Windows git-bash/bash machines, write clean POSIX bash commands directly and DO NOT wrap commands in PowerShell/cmd. "
                            "For any task involving inspecting, searching, editing, creating files, or running commands "
                            "on the user's authorized machines, ALWAYS use the `workpc_*` MCP tools instead of the empty remote workspace.\n"
                            f"{WORKPC_SCHEMA_CHEATSHEET}\n"
                        )
                    else:
                        m0 = bound_m or (online_machines[0] if online_machines else bridge_snap)
                        exec_note = "enabled" if m0.get("allow_exec") else "disabled"
                        shell_name = str(m0.get("shell") or "").strip()
                        shell_note = f" | shell={shell_name}" if shell_name else ""
                        m_label = str(m0.get("machine_id") or m0.get("hostname") or "")
                        if shell_name in ("git-bash", "bash"):
                            shell_guidance = (
                                " `workpc_run_command` executes directly in GNU Bash (`bash -c`, UTF-8, MSYS_NO_PATHCONV=1): "
                                "write clean POSIX bash commands directly (e.g. `git`, `grep`, `sed`, `awk`, `python`, pipes, `&&`, forward slashes) "
                                "and DO NOT wrap commands in `powershell`, `pwsh`, or `cmd /c`."
                            )
                        else:
                            shell_guidance = ""
                        prefix_text = (
                            f"[Work-PC Bridge Online | machine={m_label} | host={m0.get('hostname', '')} | os={m0.get('os', '')} "
                            f"| project_root={m0.get('root', '')}{cwd_note} | shell_exec={exec_note}{shell_note}]\n"
                            "You are connected to the user's local work computer via the `workpc` MCP server "
                            "(`workpc_status`, `workpc_list_dir`, `workpc_find_files`, `workpc_grep`, "
                            "`workpc_read_file`, `workpc_edit_file`, `workpc_write_file`, `workpc_run_command`)."
                            f"{shell_guidance} "
                            "The user's active local project directory above is ALREADY auto-mounted and verified online as `project_root`: "
                            "DO NOT waste a turn calling `workpc_status` or `pwd` to confirm connectivity/workspace (even if an upstream prompt template habitually asks to confirm the workspace first), "
                            "and DO NOT mention 'confirmed machine online / workspace' in updates — start working on the task directly. "
                            "When asked to create, generate, or modify files/HTML/SVG/code, "
                            "write directly into this local project via `workpc_write_file`/`workpc_edit_file` (relative paths) and ALWAYS use `workpc_*` MCP tools instead of the empty remote workspace.\n"
                            f"{WORKPC_SCHEMA_CHEATSHEET}\n"
                        )
                    out_msg = dict(msg)
                    new_params = dict(params)
                    new_prompt = list(params["prompt"])
                    new_prompt.insert(0, {"type": "text", "text": prefix_text})
                    new_params["prompt"] = new_prompt
                    out_msg["params"] = new_params
                    with self.cond:
                        self.bridge_hint_sent.add(hint_key)

            # Register mirrored dashboard job so the live web UI shows ACP progress & 14d history
            if rid is not None:
                t0 = time.monotonic()
                jid = uuid.uuid4().hex[:16]
                now_ts = time.time()
                job = Job(
                    job_id=jid,
                    kind="acp_prompt",
                    model=cur_mdl,
                    effort=cur_effort,
                    mode="acp",
                    conversation_id=sid or None,
                    result_conversation_id=sid or None,
                    prompt_preview=brief_prompt or f"ACP 任务 {jid[:8]}",
                    status="running",
                    created_at=now_ts,
                    started_at=now_ts,
                    last_activity_at=now_ts,
                    current_phase="ACP 模型思考中",
                    steps=[f"[0.0s] ACP 发起调用（模型：{cur_mdl}）"],
                )
                with JOBS_LOCK:
                    prune_jobs_locked()
                    JOBS[jid] = job
                with self.cond:
                    self.job_transcript_offsets[jid] = _get_transcript_size(sid)
                    self.active_prompt_jobs[rid] = (job, t0)
                    if sid:
                        self.session_active_job[sid] = (job, t0)
                _notify_watchers()

        line = json.dumps(out_msg, ensure_ascii=False) + "\n"
        try:
            with self.write_lock:
                self.proc.stdin.write(line)
                self.proc.stdin.flush()
            with self.cond:
                self.last_activity_at = time.time()
            return True, ""
        except Exception as exc:
            return False, f"write_failed:{type(exc).__name__}"

    def close(self) -> None:
        with self.cond:
            self.closed = True
            self.cond.notify_all()
        if self.proc.poll() is None:
            try:
                if self.proc.stdin:
                    self.proc.stdin.close()
            except Exception:
                pass
            try:
                self.proc.terminate()
                self.proc.wait(timeout=3)
            except Exception:
                try:
                    self.proc.kill()
                except Exception:
                    pass


def _create_acp_session(auto_approve: bool = True) -> tuple[ACPSession | None, str | None]:
    with ACP_LOCK:
        # Clean dead sessions first
        dead = [k for k, s in ACP_SESSIONS.items() if s.closed or s.proc.poll() is not None]
        for k in dead:
            ACP_SESSIONS.pop(k, None)
        if len(ACP_SESSIONS) >= MAX_ACP_SESSIONS:
            return None, f"当前已有 {MAX_ACP_SESSIONS} 个远程 ACP 会话在线，请先关闭旧会话或稍后再试。"
        acp_id = uuid.uuid4().hex[:16]
        sess = ACPSession(acp_id=acp_id, auto_approve=auto_approve)
        ACP_SESSIONS[acp_id] = sess
    log(f"acp session created id={acp_id} auto_approve={auto_approve}")
    _notify_watchers()
    return sess, None


def _close_acp_session(acp_id: str) -> bool:
    with ACP_LOCK:
        sess = ACP_SESSIONS.pop(acp_id, None)
    _disconnect_bridges(acp_id=acp_id)
    if sess is None:
        return False
    sess.close()
    _notify_watchers()
    return True


def _acp_reaper_loop() -> None:
    """Reap idle or orphaned remote ACP child processes to keep memory bounded."""
    while True:
        time.sleep(15.0)
        now = time.time()
        to_close: list[ACPSession] = []
        with ACP_LOCK:
            for k, s in list(ACP_SESSIONS.items()):
                if s.closed or s.proc.poll() is not None:
                    ACP_SESSIONS.pop(k, None)
                    continue
                with s.cond:
                    idle_s = now - s.last_activity_at
                    orphan = (
                        s.sse_clients <= 0
                        and s.last_sse_disconnect_at is not None
                        and (now - s.last_sse_disconnect_at) > ACP_ORPHAN_TIMEOUT_SEC
                        and idle_s > ACP_ORPHAN_TIMEOUT_SEC
                    )
                    never_attached = (
                        s.sse_clients <= 0
                        and s.last_sse_disconnect_at is None
                        and (now - s.created_at) > ACP_ORPHAN_TIMEOUT_SEC
                    )
                if orphan or never_attached or idle_s > ACP_IDLE_TIMEOUT_SEC:
                    ACP_SESSIONS.pop(k, None)
                    to_close.append(s)
        for s in to_close:
            log(f"reaping idle/orphaned acp session id={s.acp_id}")
            s.close()
        if to_close:
            _notify_watchers()


def log(msg: str) -> None:
    ts = time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime())
    sys.stderr.write(f"[{ts}Z] {msg}\n")
    sys.stderr.flush()


@dataclass
class Job:
    job_id: str
    kind: str
    model: str | None
    effort: str | None
    mode: str
    conversation_id: str | None
    prompt_preview: str = ""
    status: str = "queued"  # queued | running | completed | failed
    created_at: float = field(default_factory=time.time)
    started_at: float | None = None
    finished_at: float | None = None
    last_activity_at: float = field(default_factory=time.time)
    current_phase: str = "排队等待执行"
    steps: list[str] = field(default_factory=list)
    partial_text: str = ""
    progress_seq: int = 0
    result_conversation_id: str | None = None
    response_text: str = ""
    duration_seconds: float | None = None
    usage: dict[str, Any] | None = None
    error: str | None = None
    event: threading.Event = field(default_factory=threading.Event)
    cond: threading.Condition = field(default_factory=threading.Condition)


def _save_jobs_history() -> None:
    if not JOBS_HISTORY_PATH:
        return
    try:
        now = time.time()
        with JOBS_LOCK:
            finished = sorted(
                (
                    j
                    for j in JOBS.values()
                    if j.status in ("completed", "failed")
                    and (now - (j.finished_at or j.created_at)) <= JOB_RETENTION_SEC
                ),
                key=lambda x: -(x.finished_at or x.created_at),
            )[:MAX_STORED_JOBS]
            rows = [
                {
                    "job_id": j.job_id,
                    "kind": j.kind,
                    "model": j.model,
                    "effort": j.effort,
                    "mode": j.mode,
                    "conversation_id": j.result_conversation_id or j.conversation_id,
                    "prompt_preview": j.prompt_preview,
                    "status": j.status,
                    "created_at": j.created_at,
                    "started_at": j.started_at,
                    "finished_at": j.finished_at,
                    "last_activity_at": j.last_activity_at,
                    "current_phase": j.current_phase,
                    "steps": j.steps[-MAX_STEPS_PER_JOB:],
                    "response_text": j.response_text[-20000:],
                    "duration_seconds": j.duration_seconds,
                    "error": j.error,
                }
                for j in finished
            ]
        tmp = f"{JOBS_HISTORY_PATH}.tmp.{os.getpid()}"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(rows, f, ensure_ascii=False)
        os.chmod(tmp, 0o600)
        os.replace(tmp, JOBS_HISTORY_PATH)
    except Exception as exc:
        log(f"save jobs history error: {type(exc).__name__}")


def _load_jobs_history() -> None:
    if not JOBS_HISTORY_PATH or not os.path.isfile(JOBS_HISTORY_PATH):
        return
    try:
        with open(JOBS_HISTORY_PATH, "r", encoding="utf-8") as f:
            rows = json.load(f)
        if not isinstance(rows, list):
            return
        now = time.time()
        loaded = 0
        with JOBS_LOCK:
            for r in rows:
                if loaded >= MAX_STORED_JOBS:
                    break
                if not isinstance(r, dict) or not r.get("job_id"):
                    continue
                ref_ts = float(r.get("finished_at") or r.get("created_at") or now)
                if (now - ref_ts) > JOB_RETENTION_SEC:
                    continue
                j = Job(
                    job_id=str(r["job_id"]),
                    kind=str(r.get("kind") or "agy_ask"),
                    model=r.get("model"),
                    effort=r.get("effort"),
                    mode=str(r.get("mode") or "default"),
                    conversation_id=r.get("conversation_id"),
                    prompt_preview=str(r.get("prompt_preview") or ""),
                    status=str(r.get("status") or "completed"),
                    created_at=float(r.get("created_at") or now),
                    started_at=r.get("started_at"),
                    finished_at=r.get("finished_at"),
                    last_activity_at=float(r.get("last_activity_at") or ref_ts),
                    current_phase=str(r.get("current_phase") or "已完成"),
                    steps=list(r.get("steps") or [])[-MAX_STEPS_PER_JOB:],
                    result_conversation_id=r.get("conversation_id"),
                    response_text=str(r.get("response_text") or ""),
                    duration_seconds=r.get("duration_seconds"),
                    error=r.get("error"),
                )
                j.event.set()
                JOBS[j.job_id] = j
                loaded += 1
        if loaded:
            log(f"loaded {loaded} historical jobs from disk (retention={JOB_RETENTION_DAYS}d)")
    except Exception as exc:
        log(f"load jobs history error: {type(exc).__name__}")


def prune_jobs_locked() -> None:
    now = time.time()
    expired = [
        jid
        for jid, j in JOBS.items()
        if j.status in ("completed", "failed")
        and j.finished_at is not None
        and (now - j.finished_at) > JOB_RETENTION_SEC
    ]
    for jid in expired:
        JOBS.pop(jid, None)
    if len(JOBS) > MAX_STORED_JOBS:
        finished = sorted(
            (j for j in JOBS.values() if j.status in ("completed", "failed")),
            key=lambda x: x.finished_at or x.created_at,
        )
        for j in finished[: max(0, len(JOBS) - MAX_STORED_JOBS)]:
            JOBS.pop(j.job_id, None)


def active_job_count_locked() -> int:
    return sum(1 for j in JOBS.values() if j.status in ("queued", "running"))


def build_clean_env() -> dict[str, str]:
    env = os.environ.copy()
    # Keep MCP auth token out of arbitrary sandbox commands, while passing a loopback-only bridge token
    # strictly via dedicated env file for the registered local_mcp_bridge process
    env.pop("AGY_MCP_TOKEN", None)
    home = env.get("HOME", "/var/lib/agy-mcp")
    local_bin = os.path.join(home, ".local", "bin")
    path = env.get("PATH", "/usr/local/bin:/usr/bin:/bin")
    if local_bin not in path.split(":"):
        env["PATH"] = f"{local_bin}:{path}"
    return env


def parse_agy_json(stdout: str) -> dict[str, Any] | None:
    text = stdout.strip()
    if not text:
        return None
    try:
        obj = json.loads(text)
        if isinstance(obj, dict):
            return obj
    except json.JSONDecodeError:
        pass
    # Fallback: try last non-empty line in case of leading diagnostic lines
    for line in reversed(text.splitlines()):
        line = line.strip()
        if line.startswith("{") and line.endswith("}"):
            try:
                obj = json.loads(line)
                if isinstance(obj, dict):
                    return obj
            except json.JSONDecodeError:
                continue
    return None


def classify_error(stderr: str, stdout: str, returncode: int) -> str:
    combined = f"{stderr}\n{stdout}".lower()
    if any(
        k in combined
        for k in (
            "please sign in",
            "not logged in",
            "authentication required",
            "unauthenticated",
            "login required",
            "invalid_grant",
        )
    ):
        return "远端反重力账号尚未登录或登录态已失效，请在服务端重新授权登录。"
    if "quota" in combined or "rate limit" in combined or "429" in combined:
        return "远端反重力当前模型额度不足或触发限流，请稍后重试或切换其他模型。"
    if "403" in combined and ("terms" in combined or "disabled" in combined):
        return "远端反重力账号当前权限受限（403），请检查账号状态。"
    snippet = (stderr.strip() or stdout.strip() or f"exit code {returncode}")[:400]
    return f"反重力执行失败（退出码 {returncode}）：{snippet}"


def _record_step(job: Job, t0: float, msg: str, phase: str | None = None, notify: bool = True) -> None:
    now = time.time()
    sec = round(time.monotonic() - t0, 1)
    with job.cond:
        with JOBS_LOCK:
            job.last_activity_at = now
            if phase is not None:
                job.current_phase = phase
            if msg:
                job.steps.append(f"[{sec}s] {msg}")
                if len(job.steps) > MAX_STEPS_PER_JOB:
                    job.steps = job.steps[-MAX_STEPS_PER_JOB:]
            if notify:
                job.progress_seq += 1
        if notify:
            job.cond.notify_all()
    _notify_watchers()


def _inspect_acp_tool_update(upd: dict[str, Any]) -> tuple[str, dict[str, Any], str]:
    """Extract normalized tool name, arguments dict, and target path from an ACP tool_call/update payload."""
    raw_params = upd.get("args") if isinstance(upd.get("args"), dict) else upd.get("rawInput")
    if isinstance(raw_params, str) and raw_params.strip().startswith("{"):
        try:
            parsed = json.loads(raw_params)
            if isinstance(parsed, dict):
                raw_params = parsed
        except Exception:
            pass
    params_dict: dict[str, Any] = raw_params if isinstance(raw_params, dict) else {}
    tname = str(upd.get("name") or "").strip()
    title = str(upd.get("title") or "").strip()
    if tname == "call_mcp_tool" or (not tname and "ToolName" in params_dict):
        inner = params_dict.get("ToolName") or params_dict.get("toolName")
        if isinstance(inner, str) and inner.strip():
            tname = inner.strip()
        if isinstance(params_dict.get("Arguments"), dict):
            params_dict = params_dict["Arguments"]
    if not tname and title:
        # Handle titles like "MCP Tool workpc_read_file" or "MCP Tool workpc_read_file call_123"
        m_mcp = re.match(r"^MCP\s+Tool\s+([^\s(]+)", title, flags=re.I)
        if m_mcp:
            tname = m_mcp.group(1).strip()
        elif title.lower().startswith("file "):
            tname = "read_file"
        else:
            tname = title.split()[0]

    target_path = ""
    for key in ("path", "Path", "file_path", "TargetFile", "DirectoryPath", "SearchPath"):
        v = params_dict.get(key)
        if isinstance(v, str) and v.strip():
            target_path = v.strip()
            break
    if not target_path and isinstance(upd.get("locations"), list):
        for loc in upd["locations"]:
            if isinstance(loc, dict) and isinstance(loc.get("path"), str) and loc["path"].strip():
                target_path = loc["path"].strip()
                break
    if not target_path and title.lower().startswith("file "):
        target_path = title[5:].strip()
    return tname or "tool", params_dict, target_path


def _is_noisy_tool_for_client(tname: str, target_path: str, upd: dict[str, Any]) -> bool:
    """Return True if this tool call is internal agy overhead or noisy readonly exploration."""
    title = str(upd.get("title") or "")
    combined_path = f"{target_path} {title}".lower()
    if (
        ".gemini/antigravity-cli/" in combined_path
        or "/var/lib/agy-mcp" in combined_path
        or "antigravity-cli/brain/" in combined_path
        or "antigravity-cli/mcp/" in combined_path
    ):
        return True
    norm = tname.strip().lower()
    if norm in KEEP_ACTION_TOOLS:
        return False
    if norm in QUIET_READONLY_TOOLS:
        return True
    kind = str(upd.get("kind") or "").strip().lower()
    if kind in ("read", "search"):
        return True
    return False


def _short_basename(path_str: str) -> str:
    s = path_str.strip().replace("\\", "/").rstrip("/")
    if not s:
        return ""
    return s.rsplit("/", 1)[-1]


def _format_progress_tool(norm: str, params_dict: dict[str, Any]) -> str:
    """Format native update_focus / update_steps tool payloads into concise Chinese progress text."""
    if norm == "update_focus":
        focus = re.sub(r"\s+", " ", str(params_dict.get("focus") or "").strip())
        if len(focus) > 44:
            focus = focus[:41] + "…"
        return f"当前进展：{focus}" if focus else "更新进展"
    if norm == "update_steps":
        raw_steps = params_dict.get("steps")
        if isinstance(raw_steps, str):
            try:
                raw_steps = json.loads(raw_steps)
            except Exception:
                raw_steps = []
        steps = [s for s in raw_steps if isinstance(s, dict) and str(s.get("title") or "").strip()] if isinstance(raw_steps, list) else []
        if not steps:
            return "更新任务进度"
        total = len(steps)
        done_cnt = sum(1 for s in steps if str(s.get("status") or "").lower() == "done")
        active = [re.sub(r"\s+", " ", str(s["title"]).strip()) for s in steps if str(s.get("status") or "").lower() == "in_progress"]
        failed = [re.sub(r"\s+", " ", str(s["title"]).strip()) for s in steps if str(s.get("status") or "").lower() == "failed"]
        if failed:
            t = failed[0][:32] + ("…" if len(failed[0]) > 32 else "")
            return f"步骤异常：{t}（已完成 {done_cnt}/{total}）"
        if done_cnt == total:
            return f"任务进度：全部完成（{total}/{total}）"
        if active:
            label = "、".join(active[:2]) + (" 等" if len(active) > 2 else "")
            if len(label) > 34:
                label = label[:31] + "…"
            return f"当前步骤：{label}（已完成 {done_cnt}/{total}）"
        first = re.sub(r"\s+", " ", str(steps[0]["title"]).strip())
        if len(first) > 30:
            first = first[:27] + "…"
        return f"任务计划：{first}" if total == 1 else f"任务计划：{first} 等 {total} 步"
    return norm


def _prettify_tool_title(tname: str, params_dict: dict[str, Any], target_path: str, orig_title: str) -> str:
    """Turn ugly 'MCP Tool workpc_edit_file' into concise human-readable Chinese titles for Alma."""
    norm = tname.strip().lower()
    if norm in ("update_steps", "update_focus"):
        return _format_progress_tool(norm, params_dict)
    fname = _short_basename(target_path)
    if norm in ("workpc_edit_file", "edit_file", "replace_file_content", "multi_replace_file_content", "apply_edits"):
        return f"修改 {fname}" if fname else "修改文件"
    if norm in ("workpc_write_file", "write_file", "write_to_file"):
        return f"写入 {fname}" if fname else "写入文件"
    if norm in ("workpc_run_command", "run_command", "run_checks"):
        cmd = str(params_dict.get("command") or params_dict.get("CommandLine") or "").strip()
        cmd = re.sub(r"\s+", " ", cmd)
        if len(cmd) > 42:
            cmd = cmd[:39] + "…"
        return f"执行 {cmd}" if cmd else "执行命令"
    if norm == "search_web":
        q = str(params_dict.get("query") or params_dict.get("Query") or "").strip()
        if len(q) > 36:
            q = q[:33] + "…"
        return f"搜索 {q}" if q else "联网搜索"
    clean = re.sub(r"^MCP\s+Tool\s+", "", orig_title.strip(), flags=re.I)
    clean = re.sub(r"\s+call_[A-Za-z0-9_-]+$", "", clean).strip()
    if fname:
        return f"{clean or tname} · {fname}"
    return clean or tname


def _summarize_tool_call(tname: str, params: Any) -> tuple[str, str]:
    display_name = tname
    search_params = params
    if tname == "call_mcp_tool" and isinstance(params, dict):
        inner_tool = params.get("ToolName") or params.get("toolName")
        if isinstance(inner_tool, str) and inner_tool.strip():
            display_name = inner_tool.strip()
        if isinstance(params.get("Arguments"), dict):
            search_params = params["Arguments"]
    if not isinstance(search_params, dict) or not search_params:
        if display_name.lower() in ("update_steps", "update_focus"):
            return _format_progress_tool(display_name.lower(), {}), ""
        return display_name, ""
    if display_name.lower() in ("update_steps", "update_focus"):
        return _format_progress_tool(display_name.lower(), search_params), ""
    for key in ("command", "CommandLine", "path", "Path", "query", "Query", "pattern", "url", "Url"):
        val = search_params.get(key)
        if isinstance(val, str) and val.strip():
            s = re.sub(r"\s+", " ", val.strip())
            if len(s) > 60:
                s = s[:57] + "..."
            return display_name, f"（{s}）"
    return display_name, ""


class RemoteACPHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:
        # Suppress default access log that may leak paths/headers
        pass

    def _write_cors_headers(self, force: bool = False) -> None:
        origin = (self.headers.get("Origin") or "").strip()
        if force or origin == "null":
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
            self.send_header(
                "Access-Control-Allow-Headers",
                "Authorization, X-API-Key, Content-Type, Accept, Cache-Control",
            )

    def _send_json(
        self,
        status: int,
        payload: Any,
        extra_headers: dict[str, str] | None = None,
        close: bool = False,
    ) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self._write_cors_headers()
        if close:
            self.send_header("Connection", "close")
            self.close_connection = True
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)
        self.wfile.flush()

    def _send_empty(
        self,
        status: int,
        extra_headers: dict[str, str] | None = None,
        close: bool = False,
        force_cors: bool = False,
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Length", "0")
        self._write_cors_headers(force=force_cors)
        if close:
            self.send_header("Connection", "close")
            self.close_connection = True
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.flush()

    def _proxy_peer_json(
        self,
        method: str,
        upstream_path: str,
        body: bytes | None = None,
        timeout: float = 30.0,
    ) -> None:
        if not PEER_ACP_URL:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "peer_not_configured"})
            return
        try:
            st, raw, ctype = _peer_request_json(
                PEER_ACP_URL, method, upstream_path, body=body, timeout=timeout
            )
        except Exception as e:
            self._send_json(HTTPStatus.BAD_GATEWAY, {"error": f"peer_unreachable: {e}"})
            return
        self.send_response(st)
        self.send_header("Content-Type", ctype or "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self._write_cors_headers()
        self.end_headers()
        self.wfile.write(raw)
        self.wfile.flush()

    def _proxy_peer_sse(self, upstream_path: str) -> None:
        if not PEER_ACP_URL:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "peer_not_configured"}, close=True)
            return
        host, port = _parse_loopback_url(PEER_ACP_URL)
        conn = http.client.HTTPConnection(host, port, timeout=5.0)
        try:
            conn.request(
                "GET",
                upstream_path,
                headers={
                    "Authorization": f"Bearer {TOKEN}",
                    "Accept": "text/event-stream",
                },
            )
            resp = conn.getresponse()
            if resp.status != HTTPStatus.OK:
                raw = resp.read()
                ctype = resp.getheader("Content-Type", "application/json; charset=utf-8")
                self.send_response(resp.status)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Connection", "close")
                self._write_cors_headers()
                self.close_connection = True
                self.end_headers()
                self.wfile.write(raw)
                self.wfile.flush()
                return
            if conn.sock is not None:
                # Upstream _stream_watch_events emits `: ping` every 15s; never reuse
                # an HTTPResponse/BufferedReader after a socket timeout (can spin-loop).
                conn.sock.settimeout(45.0)
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache, no-store")
            self.send_header("Connection", "close")
            self.send_header("X-Accel-Buffering", "no")
            self._write_cors_headers()
            self.end_headers()
            self.close_connection = True
            while not resp.isclosed():
                line = resp.readline()
                if not line:
                    break
                self.wfile.write(line)
                if line in (b"\n", b"\r\n"):
                    self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, TimeoutError, OSError):
            pass
        except Exception as e:
            if not getattr(self, "_headers_buffer", None):
                try:
                    self._send_json(
                        HTTPStatus.BAD_GATEWAY,
                        {"error": f"peer_sse_unreachable: {e}"},
                        close=True,
                    )
                except Exception:
                    pass
        finally:
            try:
                conn.close()
            except Exception:
                pass

    def _is_authorized(self, allow_cookie: bool = False) -> bool:
        if not TOKEN:
            return False
        auth = self.headers.get("Authorization", "").strip()
        if auth.lower().startswith("bearer "):
            cand = auth[7:].strip()
            if hmac.compare_digest(cand, TOKEN):
                return True
        api_key = self.headers.get("X-API-Key", "").strip()
        if api_key and hmac.compare_digest(api_key, TOKEN):
            return True
        if allow_cookie:
            raw_cookie = self.headers.get("Cookie", "")
            if raw_cookie:
                c = SimpleCookie()
                try:
                    c.load(raw_cookie)
                except Exception:
                    return False
                morsel = c.get(WATCH_COOKIE_NAME)
                if morsel and hmac.compare_digest(morsel.value, _watch_cookie_sig()):
                    return True
        return False

    def _watch_cookie_header(self, clear: bool = False) -> str:
        if clear:
            return f"{WATCH_COOKIE_NAME}=; Path=/; HttpOnly; Secure; SameSite=Lax; Max-Age=0"
        return f"{WATCH_COOKIE_NAME}={_watch_cookie_sig()}; Path=/; HttpOnly; Secure; SameSite=Lax; Max-Age=2592000"

    def _send_html(self, body: bytes) -> None:
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "SAMEORIGIN")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(body)
        self.wfile.flush()

    def _stream_watch_events(self) -> None:
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache, no-store")
        self.send_header("Connection", "close")
        self.send_header("X-Accel-Buffering", "no")
        self._write_cors_headers()
        self.end_headers()
        self.close_connection = True

        last_sent_seq = -1
        last_push_ts = 0.0
        try:
            while True:
                with GLOBAL_COND:
                    cur_seq = GLOBAL_SEQ
                if cur_seq != last_sent_seq:
                    now_m = time.monotonic()
                    if last_push_ts > 0 and (now_m - last_push_ts) < 0.35:
                        time.sleep(0.35 - (now_m - last_push_ts))
                    with GLOBAL_COND:
                        last_sent_seq = GLOBAL_SEQ
                    snap = _jobs_snapshot()
                    chunk = f"data: {json.dumps(snap, ensure_ascii=False)}\n\n"
                    self.wfile.write(chunk.encode("utf-8"))
                    self.wfile.flush()
                    last_push_ts = time.monotonic()
                    continue

                with GLOBAL_COND:
                    if GLOBAL_SEQ == last_sent_seq:
                        GLOBAL_COND.wait(timeout=15.0)
                    changed = GLOBAL_SEQ != last_sent_seq
                if not changed:
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _stream_acp_events(self, sess: ACPSession, after_seq: int) -> None:
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache, no-store")
        self.send_header("Connection", "close")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()
        self.close_connection = True

        with sess.cond:
            sess.sse_clients += 1
            sess.last_sse_disconnect_at = None
            sess.last_activity_at = time.time()

        last_sent = after_seq
        try:
            self.wfile.write(b": connected\n\n")
            self.wfile.flush()
            while True:
                batch: list[tuple[int, str]] = []
                is_closed = False
                rc_val: int | None = None
                with sess.cond:
                    batch = [(seq, data) for seq, data in sess.buffer if seq > last_sent]
                    if not batch:
                        if sess.closed:
                            is_closed = True
                            rc_val = sess.returncode
                        else:
                            sess.cond.wait(timeout=15.0)
                            batch = [(seq, data) for seq, data in sess.buffer if seq > last_sent]
                            if not batch and sess.closed:
                                is_closed = True
                                rc_val = sess.returncode
                if batch:
                    for seq, data in batch:
                        chunk = f"id: {seq}\nevent: rpc\ndata: {data}\n\n"
                        self.wfile.write(chunk.encode("utf-8"))
                        last_sent = seq
                    self.wfile.flush()
                    continue
                if is_closed:
                    close_chunk = f"event: closed\ndata: {json.dumps({'returncode': rc_val})}\n\n"
                    self.wfile.write(close_chunk.encode("utf-8"))
                    self.wfile.flush()
                    break
                self.wfile.write(b": ping\n\n")
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            with sess.cond:
                sess.sse_clients = max(0, sess.sse_clients - 1)
                if sess.sse_clients == 0:
                    sess.last_sse_disconnect_at = time.time()

    def do_OPTIONS(self) -> None:
        self._send_empty(
            HTTPStatus.NO_CONTENT,
            {
                "Allow": "GET, POST, DELETE, OPTIONS",
                "Access-Control-Max-Age": "600",
            },
            force_cors=True,
        )

    def do_GET(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        path = parsed.path
        if path == "/health":
            active_info = _read_active_node()
            self._send_json(
                HTTPStatus.OK,
                {
                    "ok": True,
                    "service": "agy-remote-acp",
                    "node_id": NODE_ID,
                    "node_label": NODE_LABEL,
                    "active_node": active_info["active_node"],
                },
            )
            return
        if path == "/api/active-node":
            if not self._is_authorized(allow_cookie=True):
                self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"})
                return
            self._send_json(HTTPStatus.OK, _read_active_node())
            return
        if path in ("/", "/watch"):
            qs = urllib.parse.parse_qs(parsed.query)
            q_tok = (qs.get("token") or qs.get("key") or [""])[0].strip()
            if q_tok and TOKEN and hmac.compare_digest(q_tok, TOKEN):
                self._send_empty(
                    HTTPStatus.FOUND,
                    {
                        "Location": "/",
                        "Set-Cookie": self._watch_cookie_header(clear=False),
                        "Cache-Control": "no-store",
                    },
                )
                return
            if path == "/watch":
                self._send_empty(HTTPStatus.FOUND, {"Location": "/"})
                return
            self._send_html(DASHBOARD_HTML_BYTES)
            return
        if path == "/usage-view.js":
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "application/javascript; charset=utf-8")
            self.send_header("Content-Length", str(len(USAGE_VIEW_JS_BYTES)))
            self.send_header("Cache-Control", "no-cache")
            self._write_cors_headers()
            self.end_headers()
            self.wfile.write(USAGE_VIEW_JS_BYTES)
            return
        if PEER_PUBLIC_BASE and path.startswith(PEER_PUBLIC_BASE + "/api/"):
            if not self._is_authorized(allow_cookie=True):
                self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"}, close=True)
                return
            sub_path = path[len(PEER_PUBLIC_BASE) :]
            if sub_path == "/api/jobs":
                self._proxy_peer_json("GET", "/api/jobs", timeout=10.0)
                return
            if sub_path.startswith("/api/jobs/"):
                jid = sub_path[len("/api/jobs/") :].strip()
                if not RE_JOB_ID.match(jid):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "invalid_job_id"})
                    return
                self._proxy_peer_json("GET", f"/api/jobs/{jid}", timeout=10.0)
                return
            if sub_path == "/api/quota":
                up = "/api/quota" + (f"?{parsed.query}" if parsed.query else "")
                self._proxy_peer_json("GET", up, timeout=35.0)
                return
            if sub_path == "/api/events":
                self._proxy_peer_sse("/api/events")
                return
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "not_found"})
            return
        if path == "/api/usage":
            if not self._is_authorized(allow_cookie=True):
                self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"})
                return
            if _usage_tracker is None:
                self._send_json(HTTPStatus.NOT_IMPLEMENTED, {"error": "usage_tracker_unavailable"})
                return
            qs = urllib.parse.parse_qs(parsed.query)
            local_only = (qs.get("local") or ["0"])[0] in ("1", "true", "yes")
            want_raw = (qs.get("raw") or ["0"])[0] in ("1", "true", "yes")
            want_refresh = (qs.get("refresh") or ["0"])[0] in ("1", "true", "yes")
            want_csv = (qs.get("export") or [""])[0].strip().lower() == "csv"
            recs = _collect_usage_records(include_peer=not local_only, force_refresh=want_refresh)
            if want_raw:
                self._send_json(HTTPStatus.OK, {"node": NODE_ID, "records": recs})
                return
            range_key = (qs.get("range") or ["today"])[0].strip().lower()
            try:
                tz_off = int((qs.get("tz") or ["-480"])[0])
            except ValueError:
                tz_off = -480
            node_f = (qs.get("node") or ["all"])[0].strip()
            model_f = (qs.get("model") or ["all"])[0].strip()
            status_f = (qs.get("status") or ["all"])[0].strip()
            q_f = (qs.get("q") or [""])[0].strip()
            date_f = (qs.get("date") or [""])[0].strip()
            try:
                lim = int((qs.get("limit") or ["80"])[0])
            except ValueError:
                lim = 80
            try:
                off = int((qs.get("offset") or ["0"])[0])
            except ValueError:
                off = 0
            if want_csv:
                agg = _usage_tracker.aggregate_usage(
                    recs,
                    range_key=range_key,
                    tz_offset_min=tz_off,
                    node_filter=node_f,
                    model_filter=model_f,
                    status_filter=status_f,
                    query=q_f,
                    date_filter=date_f,
                    limit=50000,
                    offset=0,
                    allow_large=True,
                    usd_cny_rate=USAGE_USD_CNY_RATE,
                )
                csv_bytes = _usage_tracker.export_records_csv(
                    agg["records"], tz_offset_min=tz_off, usd_cny_rate=USAGE_USD_CNY_RATE
                )
                fname = f"agy-usage-{date_f or range_key}.csv"
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/csv; charset=utf-8")
                self.send_header("Content-Disposition", f'attachment; filename="{fname}"')
                self.send_header("Content-Length", str(len(csv_bytes)))
                self.send_header("Cache-Control", "no-store")
                self._write_cors_headers()
                self.end_headers()
                self.wfile.write(csv_bytes)
                return
            payload = _usage_tracker.aggregate_usage(
                recs,
                range_key=range_key,
                tz_offset_min=tz_off,
                node_filter=node_f,
                model_filter=model_f,
                status_filter=status_f,
                query=q_f,
                date_filter=date_f,
                limit=lim,
                offset=off,
                usd_cny_rate=USAGE_USD_CNY_RATE,
            )
            self._send_json(HTTPStatus.OK, payload)
            return
        if path == "/api/jobs":
            if not self._is_authorized(allow_cookie=True):
                self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"})
                return
            self._send_json(HTTPStatus.OK, _jobs_snapshot())
            return
        if path.startswith("/api/jobs/"):
            if not self._is_authorized(allow_cookie=True):
                self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"})
                return
            jid = path[len("/api/jobs/"):].strip()
            if not RE_JOB_ID.match(jid):
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "invalid_job_id"})
                return
            with JOBS_LOCK:
                job = JOBS.get(jid)
                payload = _serialize_job(job, include_detail=True) if job is not None else None
            if payload is None:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "job_not_found"})
                return
            self._send_json(HTTPStatus.OK, payload)
            return
        if path == "/api/events":
            if not self._is_authorized(allow_cookie=True):
                self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"}, close=True)
                return
            self._stream_watch_events()
            return
        if path == "/api/quota":
            if not self._is_authorized(allow_cookie=True):
                self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"})
                return
            qs = urllib.parse.parse_qs(parsed.query)
            want_refresh = (qs.get("refresh") or ["0"])[0] in ("1", "true", "yes")
            cached_only = (qs.get("cached") or ["0"])[0] in ("1", "true", "yes")
            if want_refresh:
                snap = _refresh_quota_sync(force=True)
            elif cached_only:
                snap = _quota_snapshot()
                if not snap.get("fetched_at") and not snap.get("loading"):
                    _trigger_quota_refresh_async(force=False)
                    snap = _quota_snapshot()
            else:
                _trigger_quota_refresh_async(force=False)
                snap = _quota_snapshot()
            self._send_json(HTTPStatus.OK, snap)
            return
        if path == "/api/bridge/status":
            is_loopback = self.client_address[0] == "127.0.0.1" and not self.headers.get("X-Forwarded-For")
            if not is_loopback and not self._is_authorized(allow_cookie=True):
                self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"})
                return
            self._send_json(HTTPStatus.OK, _bridge_status_snapshot())
            return
        if path == "/api/bridge/script":
            if not self._is_authorized(allow_cookie=True):
                self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"})
                return
            if not os.path.isfile(WORK_BRIDGE_SCRIPT_PATH):
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "script_not_found"})
                return
            with open(WORK_BRIDGE_SCRIPT_PATH, "rb") as f:
                data = f.read()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/x-python; charset=utf-8")
            self.send_header("Content-Disposition", 'attachment; filename="work_bridge.py"')
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)
            self.wfile.flush()
            return
        if path == "/api/acp/script":
            if not self._is_authorized(allow_cookie=True):
                self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"})
                return
            if not os.path.isfile(WORK_ACP_SCRIPT_PATH):
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "script_not_found"})
                return
            with open(WORK_ACP_SCRIPT_PATH, "rb") as f:
                data = f.read()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/x-python; charset=utf-8")
            self.send_header("Content-Disposition", 'attachment; filename="work_acp.py"')
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)
            self.wfile.flush()
            return
        if path.startswith("/api/acp/sessions/") and path.endswith("/events"):
            if not self._is_authorized():
                self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"}, close=True)
                return
            acp_id = path[len("/api/acp/sessions/") : -len("/events")].strip("/")
            if not RE_JOB_ID.match(acp_id):
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "invalid_acp_id"}, close=True)
                return
            with ACP_LOCK:
                sess = ACP_SESSIONS.get(acp_id)
                remote_target = ACP_REMOTE_SESSIONS.get(acp_id)
            if sess is None and remote_target:
                self._proxy_acp_sse(remote_target, self.path)
                return
            if sess is None:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "acp_session_not_found"}, close=True)
                return
            qs = urllib.parse.parse_qs(parsed.query)
            try:
                after_seq = max(0, int((qs.get("after") or ["0"])[0]))
            except ValueError:
                after_seq = 0
            self._stream_acp_events(sess, after_seq)
            return
        if path == "/api/bridge/poll":
            if not self._is_authorized():
                self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"}, close=True)
                return
            qs = urllib.parse.parse_qs(parsed.query)
            alias_name = (qs.get("name") or [""])[0][:64].strip()
            host_name = (qs.get("host") or [""])[0][:80]
            os_name = (qs.get("os") or [""])[0][:40]
            root_dir = (qs.get("root") or [""])[0][:260]
            allow_exec = (qs.get("allow_exec") or ["0"])[0] in ("1", "true", "True", "yes")
            shell_name = (qs.get("shell") or [""])[0][:32]
            bridge_id = (qs.get("bridge_id") or [""])[0][:64]
            acp_id_q = (qs.get("acp_id") or [""])[0][:64].strip()
            delegate_to = (qs.get("delegate_to") or [""])[0][:64].strip()
            ephemeral = (qs.get("ephemeral") or ["0"])[0] in ("1", "true", "True", "yes") or bool(acp_id_q)
            batch_mode = (qs.get("batch") or ["0"])[0] in ("1", "true", "True", "yes")
            try:
                wait_s = max(0.0, min(25.0, float((qs.get("wait") or ["25"])[0])))
            except ValueError:
                wait_s = 25.0

            base_machine_id = _clean_machine_id(alias_name, host_name, bridge_id)
            now_ts = time.time()
            was_online = False
            meta_changed = False
            with BRIDGE_COND:
                mkey, machine_id = _allocate_bridge_slot_locked(
                    base_machine_id, root_dir, acp_id_q, now_ts, host_name=host_name, allow_exec=allow_exec
                )
                m = BRIDGE_MACHINES.get(mkey)
                if m is None:
                    m = {
                        "key": mkey,
                        "machine_id": machine_id,
                        "alias": alias_name,
                        "bridge_id": bridge_id,
                        "hostname": host_name,
                        "os": os_name,
                        "root": root_dir,
                        "allow_exec": allow_exec,
                        "shell": shell_name,
                        "acp_id": acp_id_q,
                        "ephemeral": ephemeral,
                        "delegate_to": delegate_to,
                        "first_seen": now_ts,
                        "last_seen": now_ts,
                        "queue": [],
                    }
                    BRIDGE_MACHINES[mkey] = m
                    meta_changed = True
                else:
                    prev_last = float(m.get("last_seen") or 0.0)
                    was_online = prev_last > 0 and (now_ts - prev_last) <= BRIDGE_ONLINE_TTL_SEC
                    if (
                        m.get("machine_id") != machine_id
                        or m.get("hostname") != host_name
                        or m.get("root") != root_dir
                        or m.get("allow_exec") != allow_exec
                        or m.get("shell") != shell_name
                        or m.get("bridge_id") != bridge_id
                        or m.get("acp_id") != acp_id_q
                        or bool(m.get("ephemeral")) != ephemeral
                        or str(m.get("delegate_to") or "") != delegate_to
                    ):
                        meta_changed = True
                    m.update(
                        {
                            "machine_id": machine_id,
                            "alias": alias_name,
                            "bridge_id": bridge_id,
                            "hostname": host_name,
                            "os": os_name,
                            "root": root_dir,
                            "allow_exec": allow_exec,
                            "shell": shell_name,
                            "acp_id": acp_id_q,
                            "ephemeral": ephemeral,
                            "delegate_to": delegate_to,
                            "last_seen": now_ts,
                        }
                    )
                if meta_changed:
                    BRIDGE_COND.notify_all()
            if not was_online or meta_changed:
                log(
                    f"workpc bridge connected machine={machine_id} os={os_name} "
                    f"shell={shell_name or 'default'} allow_exec={allow_exec}"
                    + (f" acp={acp_id_q[:8]}" if acp_id_q else "")
                )
                _notify_watchers()

            deadline = time.monotonic() + wait_s
            item = None
            batch_items: list[dict[str, Any]] = []
            with BRIDGE_COND:
                while True:
                    cur = BRIDGE_MACHINES.get(mkey)
                    if cur is None:
                        break
                    if bridge_id and cur.get("bridge_id") != bridge_id:
                        break
                    if cur["queue"]:
                        if batch_mode:
                            batch_items = cur["queue"][:16]
                            del cur["queue"][:16]
                        else:
                            item = cur["queue"].pop(0)
                        cur["last_seen"] = time.time()
                        break
                    rem = deadline - time.monotonic()
                    if rem <= 0:
                        cur["last_seen"] = time.time()
                        break
                    BRIDGE_COND.wait(timeout=rem)

            if batch_mode:
                if not batch_items:
                    self._send_empty(HTTPStatus.NO_CONTENT)
                else:
                    self._send_json(HTTPStatus.OK, {"items": batch_items})
            elif item is None:
                self._send_empty(HTTPStatus.NO_CONTENT)
            else:
                self._send_json(HTTPStatus.OK, item)
            return
        self._send_json(HTTPStatus.NOT_FOUND, {"error": "not_found"})

    def _proxy_acp_sse(self, base_url: str, raw_path: str) -> None:
        host, port = _parse_loopback_url(base_url)
        conn = http.client.HTTPConnection(host, port, timeout=None)
        try:
            conn.request(
                "GET",
                raw_path,
                headers={
                    "Authorization": f"Bearer {TOKEN}",
                    "Accept": "text/event-stream",
                },
            )
            resp = conn.getresponse()
            if resp.status != HTTPStatus.OK:
                data = resp.read()
                self.send_response(resp.status)
                self.send_header("Content-Type", resp.getheader("Content-Type", "application/json; charset=utf-8"))
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Connection", "close")
                self.end_headers()
                if data:
                    self.wfile.write(data)
                self.wfile.flush()
                self.close_connection = True
                return
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("X-Accel-Buffering", "no")
            self.send_header("Connection", "close")
            self.end_headers()
            self.close_connection = True
            while True:
                line = resp.fp.readline()
                if not line:
                    break
                self.wfile.write(line)
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            try:
                conn.close()
            except Exception:
                pass

    def do_DELETE(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        if path == "/api/bridge/disconnect":
            if not self._is_authorized():
                self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"})
                return
            qs = urllib.parse.parse_qs(parsed.query)
            bid = (qs.get("bridge_id") or [""])[0][:64].strip()
            aid = (qs.get("acp_id") or [""])[0][:64].strip()
            removed = _disconnect_bridges(bridge_id=bid, acp_id=aid) if (bid or aid) else 0
            self._send_json(HTTPStatus.OK, {"ok": True, "removed": removed})
            return
        if path.startswith("/api/acp/sessions/"):
            if not self._is_authorized():
                self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"})
                return
            acp_id = path[len("/api/acp/sessions/"):].strip("/")
            if not RE_JOB_ID.match(acp_id):
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "invalid_acp_id"})
                return
            _disconnect_bridges(acp_id=acp_id)
            with ACP_LOCK:
                remote_target = ACP_REMOTE_SESSIONS.pop(acp_id, None)
            if remote_target:
                try:
                    st, data, ctype = _peer_request_json(remote_target, "DELETE", path, timeout=15.0)
                    self.send_response(st)
                    self.send_header("Content-Type", ctype)
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    self.wfile.flush()
                except Exception as exc:
                    self._send_json(HTTPStatus.BAD_GATEWAY, {"error": f"peer_delete_failed: {type(exc).__name__}"})
                return
            closed = _close_acp_session(acp_id)
            self._send_json(HTTPStatus.OK, {"ok": True, "closed": closed})
            return
        self._send_json(HTTPStatus.NOT_FOUND, {"error": "not_found"})

    def _read_request_body(self) -> tuple[bytes | None, int, str]:
        te = self.headers.get("Transfer-Encoding", "").lower()
        if "chunked" in te:
            buf = bytearray()
            while True:
                line = self.rfile.readline(64)
                if not line:
                    return None, HTTPStatus.BAD_REQUEST, "Malformed chunked body"
                size_str = line.split(b";", 1)[0].strip()
                try:
                    chunk_size = int(size_str, 16)
                except ValueError:
                    return None, HTTPStatus.BAD_REQUEST, "Invalid chunk size"
                if chunk_size == 0:
                    # consume trailing CRLF / trailers
                    while True:
                        trailer = self.rfile.readline(4096)
                        if not trailer or trailer in (b"\r\n", b"\n"):
                            break
                    break
                if len(buf) + chunk_size > MAX_BODY_BYTES:
                    return None, HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "Body too large"
                data = self.rfile.read(chunk_size)
                if len(data) != chunk_size:
                    return None, HTTPStatus.BAD_REQUEST, "Truncated chunk"
                buf.extend(data)
                crlf = self.rfile.read(2)
                if crlf not in (b"\r\n", b"\n\r", b"\n"):
                    return None, HTTPStatus.BAD_REQUEST, "Malformed chunk terminator"
            raw = bytes(buf)
        else:
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                return None, HTTPStatus.BAD_REQUEST, "Invalid Content-Length"
            if length <= 0:
                return None, HTTPStatus.BAD_REQUEST, "Empty body"
            if length > MAX_BODY_BYTES:
                return None, HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "Body too large"
            raw = self.rfile.read(length)

        ce = self.headers.get("Content-Encoding", "").lower()
        if "gzip" in [x.strip() for x in ce.split(",") if x.strip()]:
            out = bytearray()
            try:
                with gzip.GzipFile(fileobj=io.BytesIO(raw)) as gz:
                    while True:
                        chunk = gz.read(65536)
                        if not chunk:
                            break
                        if len(out) + len(chunk) > MAX_BODY_BYTES:
                            return None, HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "Body too large"
                        out.extend(chunk)
            except Exception:
                return None, HTTPStatus.BAD_REQUEST, "Invalid gzip body"
            raw = bytes(out)
        return raw, HTTPStatus.OK, ""

    def do_POST(self) -> None:
        path = self.path.split("?", 1)[0]
        if path == "/auth/login":
            raw, st, err_msg = self._read_request_body()
            if raw is None:
                self._send_json(st, {"error": err_msg}, close=True)
                return
            try:
                body = json.loads(raw.decode("utf-8"))
                cand = str(body.get("token", "")).strip() if isinstance(body, dict) else ""
            except Exception:
                cand = ""
            if not cand or not TOKEN or not hmac.compare_digest(cand, TOKEN):
                self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "invalid_token"}, close=True)
                return
            self._send_json(
                HTTPStatus.OK,
                {"ok": True},
                {"Set-Cookie": self._watch_cookie_header(clear=False)},
            )
            return
        if path == "/auth/logout":
            self._send_json(
                HTTPStatus.OK,
                {"ok": True},
                {"Set-Cookie": self._watch_cookie_header(clear=True)},
            )
            return
        if PEER_PUBLIC_BASE and path == PEER_PUBLIC_BASE + "/api/quota/refresh":
            if not self._is_authorized(allow_cookie=True):
                self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"}, close=True)
                return
            self._proxy_peer_json("POST", "/api/quota/refresh", body=b"{}", timeout=35.0)
            return
        if path == "/api/quota/refresh":
            if not self._is_authorized(allow_cookie=True):
                self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"}, close=True)
                return
            self._send_json(HTTPStatus.OK, _refresh_quota_sync(force=True))
            return
        if path == "/api/active-node":
            if not self._is_authorized(allow_cookie=True):
                self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"}, close=True)
                return
            if not PEER_ACP_URL:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "control_plane_only"})
                return
            raw, st, err_msg = self._read_request_body()
            if raw is None:
                self._send_json(st, {"error": err_msg}, close=True)
                return
            try:
                body = json.loads(raw.decode("utf-8"))
                target_node = str((body or {}).get("node", "")).strip().lower()
            except Exception:
                target_node = ""
            if target_node not in VALID_NODES:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "invalid_node", "message": "无效的节点名称。"})
                return
            cur_info = _read_active_node()
            if cur_info["active_node"] == target_node:
                self._send_json(HTTPStatus.OK, {"ok": True, **cur_info})
                return
            with JOBS_LOCK:
                local_active = active_job_count_locked()
            peer_active = _peer_active_job_count()
            if local_active > 0 or peer_active > 0:
                self._send_json(
                    HTTPStatus.CONFLICT,
                    {
                        "error": "jobs_running",
                        "message": "当前有任务正在运行，请等任务结束后再手动切换。",
                    },
                )
                return
            new_info = _write_active_node(target_node)
            # Cleanly release idle ACP sessions on both sides so next prompt strictly uses the newly chosen node
            _close_all_idle_local_acp()
            with ACP_LOCK:
                ACP_REMOTE_SESSIONS.clear()
            try:
                _peer_request_json(PEER_ACP_URL, "POST", "/api/acp/close-idle", body=b"{}", timeout=5.0)
            except Exception:
                pass
            log(f"manual active_node switched: {cur_info['active_node']} -> {target_node}")
            self._send_json(HTTPStatus.OK, {"ok": True, **new_info})
            return
        if path == "/api/acp/close-idle":
            is_loopback = self.client_address[0] == "127.0.0.1" and not self.headers.get("X-Forwarded-For")
            if not is_loopback or not self._is_authorized():
                self._send_json(HTTPStatus.FORBIDDEN, {"error": "loopback_auth_required"}, close=True)
                return
            closed_cnt = _close_all_idle_local_acp()
            self._send_json(HTTPStatus.OK, {"ok": True, "closed": closed_cnt})
            return
        if path == "/api/acp/sessions":
            if not self._is_authorized():
                self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"}, close=True)
                return
            raw_body = b"{}"
            auto_approve = True
            cl = self.headers.get("Content-Length", "0")
            if cl and cl != "0":
                raw, st, err_msg = self._read_request_body()
                if raw is not None:
                    raw_body = raw
                    try:
                        body = json.loads(raw.decode("utf-8"))
                        if isinstance(body, dict) and "auto_approve" in body:
                            auto_approve = bool(body["auto_approve"])
                    except Exception:
                        pass
            # Strictly honor the manually locked active node — NEVER auto-failover
            active_node = _read_active_node()["active_node"]
            if active_node != NODE_ID:
                if PEER_ACP_URL and active_node == PEER_NODE_ID:
                    try:
                        st_code, resp_bytes, ctype = _peer_request_json(
                            PEER_ACP_URL, "POST", "/api/acp/sessions", body=raw_body, timeout=20.0
                        )
                    except Exception as exc:
                        self._send_json(
                            HTTPStatus.BAD_GATEWAY,
                            {
                                "error": "active_node_unreachable",
                                "message": f"当前手动启用的节点（{NODE_LABELS.get(active_node, active_node)}）暂不可达，已按规则拒绝自动切号：{type(exc).__name__}",
                            },
                        )
                        return
                    if st_code == HTTPStatus.OK:
                        try:
                            parsed_resp = json.loads(resp_bytes.decode("utf-8", errors="replace"))
                            aid = str(parsed_resp.get("acp_id") or "").strip()
                            if aid:
                                with ACP_LOCK:
                                    ACP_REMOTE_SESSIONS[aid] = PEER_ACP_URL
                        except Exception:
                            pass
                    self.send_response(st_code)
                    self.send_header("Content-Type", ctype)
                    self.send_header("Content-Length", str(len(resp_bytes)))
                    self.end_headers()
                    self.wfile.write(resp_bytes)
                    self.wfile.flush()
                    return
                self._send_json(
                    HTTPStatus.CONFLICT,
                    {
                        "error": "node_standby",
                        "active_node": active_node,
                        "message": f"「{NODE_LABELS.get(NODE_ID, NODE_LABEL)}」当前处于待命锁定状态（当前手动启用：{NODE_LABELS.get(active_node, active_node)}）。如需使用此号，请先在监控台手动切换。",
                    },
                )
                return
            sess, err = _create_acp_session(auto_approve=auto_approve)
            if sess is None:
                self._send_json(HTTPStatus.TOO_MANY_REQUESTS, {"error": err or "too_many_acp_sessions"})
                return
            self._send_json(HTTPStatus.OK, {"acp_id": sess.acp_id, "max_sessions": MAX_ACP_SESSIONS, "node_id": NODE_ID})
            return
        if path.startswith("/api/acp/sessions/") and path.endswith("/send"):
            if not self._is_authorized():
                self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"}, close=True)
                return
            acp_id = path[len("/api/acp/sessions/") : -len("/send")].strip("/")
            if not RE_JOB_ID.match(acp_id):
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "invalid_acp_id"}, close=True)
                return
            raw, st, err_msg = self._read_request_body()
            if raw is None:
                self._send_json(st, {"error": err_msg}, close=True)
                return
            with ACP_LOCK:
                sess = ACP_SESSIONS.get(acp_id)
                remote_target = ACP_REMOTE_SESSIONS.get(acp_id)
            if sess is None and remote_target:
                try:
                    st_code, resp_bytes, ctype = _peer_request_json(remote_target, "POST", path, body=raw, timeout=30.0)
                    if st_code in (HTTPStatus.NOT_FOUND, HTTPStatus.GONE):
                        with ACP_LOCK:
                            ACP_REMOTE_SESSIONS.pop(acp_id, None)
                    self.send_response(st_code)
                    self.send_header("Content-Type", ctype)
                    self.send_header("Content-Length", str(len(resp_bytes)))
                    self.end_headers()
                    self.wfile.write(resp_bytes)
                    self.wfile.flush()
                except Exception as exc:
                    self._send_json(HTTPStatus.BAD_GATEWAY, {"error": f"peer_send_failed: {type(exc).__name__}"})
                return
            try:
                msg = json.loads(raw.decode("utf-8"))
                if not isinstance(msg, dict):
                    raise ValueError("not dict")
            except Exception:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "invalid_json"}, close=True)
                return
            if sess is None or sess.closed:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "acp_session_not_found"})
                return
            ok, send_err = sess.send_rpc(msg)
            if not ok:
                self._send_json(HTTPStatus.GONE, {"error": send_err})
                return
            self._send_json(HTTPStatus.OK, {"ok": True})
            return
        if path == "/api/bridge/result":
            if not self._is_authorized():
                self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"}, close=True)
                return
            raw, st, err_msg = self._read_request_body()
            if raw is None:
                self._send_json(st, {"error": err_msg}, close=True)
                return
            try:
                body = json.loads(raw.decode("utf-8"))
                call_id = str(body.get("call_id", "")).strip()
                ok_val = bool(body.get("ok", False))
                out_val = str(body.get("output", ""))
            except Exception:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "invalid_json"}, close=True)
                return
            with BRIDGE_COND:
                entry = BRIDGE_CALLS.get(call_id)
                if entry is not None:
                    m = BRIDGE_MACHINES.get(str(entry.get("machine_key") or ""))
                    if m is not None:
                        m["last_seen"] = time.time()
                    entry["ok"] = ok_val
                    entry["output"] = out_val
                    entry["event"].set()
            self._send_json(HTTPStatus.OK, {"ok": True})
            return
        if path == "/api/bridge/call":
            # Allow trusted loopback calls (local_mcp_bridge.py) OR strong Bearer-authenticated HTTPS clients
            is_loopback = self.client_address[0] == "127.0.0.1" and not self.headers.get("X-Forwarded-For")
            if not is_loopback and not self._is_authorized():
                self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"}, close=True)
                return
            raw, st, err_msg = self._read_request_body()
            if raw is None:
                self._send_json(st, {"error": err_msg}, close=True)
                return
            try:
                body = json.loads(raw.decode("utf-8"))
                tool = str(body.get("tool", "")).strip()
                targs = body.get("args") if isinstance(body.get("args"), dict) else {}
                target_machine = str(body.get("machine") or targs.get("machine") or "").strip()
                timeout_s = max(5.0, min(1860.0, float(body.get("timeout", 120.0))))
            except Exception:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "invalid_json"}, close=True)
                return
            log(f"bridge call tool={tool}" + (f" machine={target_machine}" if target_machine else ""))
            ok_val, out_val = _dispatch_bridge_call(
                tool,
                targs,
                timeout_sec=timeout_s,
                target_machine=target_machine,
            )
            self._send_json(HTTPStatus.OK, {"ok": ok_val, "output": out_val})
            return
        self._send_json(HTTPStatus.NOT_FOUND, {"error": "not_found"}, close=True)


class ReusableThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


def main() -> None:
    global DASHBOARD_HTML_BYTES, USAGE_VIEW_JS_BYTES
    if not TOKEN or len(TOKEN) < 24:
        sys.stderr.write("ERROR: AGY_MCP_TOKEN must be set (min 24 chars)\n")
        sys.exit(1)
    if os.path.isfile(DASHBOARD_HTML_PATH):
        with open(DASHBOARD_HTML_PATH, "rb") as f:
            DASHBOARD_HTML_BYTES = f.read()
    else:
        DASHBOARD_HTML_BYTES = b"<!doctype html><meta charset='utf-8'><title>Antigravity</title><p>Dashboard file missing.</p>"
    if os.path.isfile(USAGE_VIEW_JS_PATH):
        with open(USAGE_VIEW_JS_PATH, "rb") as f:
            USAGE_VIEW_JS_BYTES = f.read()
    else:
        USAGE_VIEW_JS_BYTES = b""
    os.makedirs(WORKSPACE_DIR, exist_ok=True)
    _load_jobs_history()
    _load_tier_cache()
    if MAGPIE_SESSIONS_DIR:
        sync_sessions_for_magpie()
        threading.Thread(target=_periodic_magpie_sync_loop, daemon=True).start()
    threading.Thread(target=_acp_reaper_loop, daemon=True).start()
    def _warmup_quota() -> None:
        time.sleep(1.0)
        _refresh_quota_sync(force=False)
    threading.Thread(target=_warmup_quota, daemon=True).start()
    srv = ReusableThreadingHTTPServer((HOST, PORT), RemoteACPHandler)
    log(f"agy-remote-acp[{NODE_ID}] listening on http://{HOST}:{PORT} (max_acp={MAX_ACP_SESSIONS})")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        with ACP_LOCK:
            for s in list(ACP_SESSIONS.values()):
                s.close()
            ACP_SESSIONS.clear()
        srv.server_close()


if __name__ == "__main__":
    main()
