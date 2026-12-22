#!/usr/bin/env python3
"""Stdio MCP server registered with the official Antigravity CLI (`agy mcp add workpc`).

Forwards local workspace tool calls over loopback (127.0.0.1:8920) to the co-located
agy-mcp server, which relays them to the user's connected work PC running work_bridge.py.
Zero third-party dependencies (Python 3.12 standard library only).
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import os
import sys
import threading
import urllib.error
import urllib.request
from typing import Any

BRIDGE_BASE = os.environ.get("AGY_LOCAL_BRIDGE_URL", "http://127.0.0.1:8920").rstrip("/")
LOCAL_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
SEND_LOCK = threading.Lock()

MACHINE_PROP = {
    "type": "string",
    "description": "Optional target machine ID/alias/hostname when multiple authorized machines are online (already listed in the session header; omit to use the active workspace).",
}

TOOLS_SPEC = [
    {
        "name": "workpc_status",
        "description": "Troubleshooting only: list online authorized machines if a workpc_* tool call actually fails with an offline/routing error. Do NOT call at session start when the active workspace is already provided in the prompt header.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "workpc_list_dir",
        "description": "List files and subdirectories inside an authorized machine's project root.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "machine": MACHINE_PROP,
                "path": {"type": "string", "default": ".", "description": "Directory path (relative to active workspace, ~/..., or any absolute path on the machine)."},
                "depth": {"type": "integer", "default": 2, "minimum": 1, "maximum": 5, "description": "Directory traversal depth."},
                "max_entries": {"type": "integer", "default": 200, "minimum": 10, "maximum": 500},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "workpc_find_files",
        "description": "Find files matching a glob pattern or filename substring inside an authorized machine's project.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "machine": MACHINE_PROP,
                "pattern": {"type": "string", "default": "*", "description": "Glob pattern (e.g. '*.py', '*Service*.java') or filename substring."},
                "path": {"type": "string", "default": ".", "description": "Subdirectory or absolute path to search."},
                "max_results": {"type": "integer", "default": 100, "minimum": 1, "maximum": 300},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "workpc_grep",
        "description": "Search text or regular expression across files inside an authorized machine's project.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "machine": MACHINE_PROP,
                "pattern": {"type": "string", "description": "Text or regex pattern to search."},
                "path": {"type": "string", "default": ".", "description": "File or directory path (relative to workspace, ~/..., or absolute path)."},
                "regex": {"type": "boolean", "default": False, "description": "Interpret pattern as regex."},
                "case_sensitive": {"type": "boolean", "default": False},
                "glob": {"type": "string", "default": "", "description": "Optional filename glob filter (e.g. '*.ts', '*.java')."},
                "max_results": {"type": "integer", "default": 80, "minimum": 1, "maximum": 200},
            },
            "required": ["pattern"],
            "additionalProperties": False,
        },
    },
    {
        "name": "workpc_read_file",
        "description": "Read a text file from an authorized machine's project with line numbers.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "machine": MACHINE_PROP,
                "path": {"type": "string", "description": "File path (relative to active workspace, ~/..., or any absolute path on the machine)."},
                "start_line": {"type": "integer", "default": 1, "minimum": 1},
                "end_line": {"type": "integer", "default": 300, "minimum": 1},
            },
            "required": ["path"],
            "additionalProperties": False,
        },
    },
    {
        "name": "workpc_edit_file",
        "description": "Edit an existing file on an authorized machine by exact string replacement. By default fails if target matches 0 or multiple times unless replace_all=true.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "machine": MACHINE_PROP,
                "path": {"type": "string", "description": "File path (relative to active workspace, ~/..., or any absolute path on the machine)."},
                "target": {"type": "string", "description": "Exact existing text block to replace."},
                "replacement": {"type": "string", "description": "Replacement text block."},
                "replace_all": {"type": "boolean", "default": False},
            },
            "required": ["path", "target", "replacement"],
            "additionalProperties": False,
        },
    },
    {
        "name": "workpc_write_file",
        "description": "Create, overwrite, or append to a file inside an authorized machine's project.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "machine": MACHINE_PROP,
                "path": {"type": "string", "description": "File path (relative to active workspace, ~/..., or any absolute path on the machine)."},
                "content": {"type": "string", "description": "Full text content to write."},
                "overwrite": {"type": "boolean", "default": True},
                "append": {"type": "boolean", "default": False},
            },
            "required": ["path", "content"],
            "additionalProperties": False,
        },
    },
    {
        "name": "workpc_run_command",
        "description": "Run a shell command inside an authorized machine's project directory (for builds, tests, git status/diff, linters, etc.). Executes directly in the machine's configured shell (Bash/Git Bash when available — write clean POSIX bash commands directly and DO NOT wrap commands in PowerShell/pwsh/cmd).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "machine": MACHINE_PROP,
                "command": {"type": "string", "description": "Shell command to execute (prefer clean POSIX bash syntax when bridge shell is git-bash/bash)."},
                "cwd": {"type": "string", "default": ".", "description": "Working directory (relative to active workspace, ~/..., or any absolute path on the machine)."},
                "timeout_sec": {"type": "integer", "default": 60, "minimum": 5, "maximum": 300},
            },
            "required": ["command"],
            "additionalProperties": False,
        },
    },
    {
        "name": "workpc_alma_task",
        "description": "Launch a native Alma Task subagent directly inside the current Alma chat thread (renders as an authentic expandable Alma Task subagent card with live thinking and tool progress). For long-running or parallel subagents, pass run_in_background=true and poll with workpc_alma_task_output; pass resume='<task_id>' to continue an interrupted subagent.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "machine": MACHINE_PROP,
                "description": {"type": "string", "description": "Short 3-8 word title shown on the Alma subagent card."},
                "prompt": {"type": "string", "description": "Complete task instructions for the subagent."},
                "subagent_type": {"type": "string", "default": "coder", "description": "Alma subagent type (e.g. 'coder', 'general-purpose', 'Explore', 'Plan', 'alma-operator')."},
                "agent_id": {"type": "string", "description": "Optional Alma managed specialist profile ID (e.g. 'developer', 'researcher', 'designer', 'planner', 'evaluator', 'operator')."},
                "model": {"type": "string", "description": "Optional model ID (e.g. 'gemini-helium', 'providerId:modelId', or 'model@xhigh'; omit to inherit current chat model)."},
                "reasoning_effort": {"type": "string", "enum": ["off", "low", "medium", "high", "xhigh", "max", "ultra", "persistent"], "description": "Optional reasoning effort level for the subagent."},
                "resume": {"type": "string", "description": "Optional previous subagent task ID to resume from its saved transcript."},
                "max_steps": {"type": "integer", "minimum": 10, "maximum": 500, "description": "Optional step budget for large multi-file jobs (10-500)."},
                "run_in_background": {"type": "boolean", "default": False, "description": "Set true to launch asynchronously and return a taskId immediately; then use workpc_alma_task_output to wait for or inspect its output."},
            },
            "required": ["description", "prompt"],
            "additionalProperties": False,
        },
    },
    {
        "name": "workpc_alma_task_output",
        "description": "Wait for or inspect the status and output of an Alma Task subagent launched via workpc_alma_task (maps directly to Alma's native TaskOutput tool).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "machine": MACHINE_PROP,
                "task_id": {"type": "string", "description": "The task ID returned by workpc_alma_task."},
                "block": {"type": "boolean", "default": True, "description": "True to wait up to timeout ms for completion; false to return current status/output immediately."},
                "timeout": {"type": "integer", "default": 60000, "minimum": 0, "maximum": 600000, "description": "Max wait time in milliseconds when block=true (default 60000, max 600000)."},
            },
            "required": ["task_id"],
            "additionalProperties": False,
        },
    },
]


def call_local_status() -> tuple[bool, str]:
    try:
        with LOCAL_OPENER.open(f"{BRIDGE_BASE}/api/bridge/status", timeout=10) as r:
            d = json.loads(r.read().decode("utf-8"))
        if not d.get("online"):
            return True, "当前没有任何在线的授权机器（请在目标电脑运行 work_bridge.py）。"
        machines = d.get("machines") if isinstance(d.get("machines"), list) else []
        if not machines:
            machines = [
                {
                    "machine_id": d.get("hostname") or "default",
                    "hostname": d.get("hostname"),
                    "os": d.get("os"),
                    "root": d.get("root"),
                    "allow_exec": d.get("allow_exec"),
                    "shell": d.get("shell") or "default",
                    "last_seen_ago": d.get("last_seen_ago"),
                }
            ]
        return (
            True,
            json.dumps(
                {
                    "online": True,
                    "online_count": len(machines),
                    "machines": [
                        {
                            "machine": m.get("machine_id") or m.get("hostname"),
                            "hostname": m.get("hostname"),
                            "os": m.get("os"),
                            "project_root": m.get("root"),
                            "shell_exec_enabled": m.get("allow_exec"),
                            "shell": m.get("shell") or "default",
                            "last_seen_ago_sec": m.get("last_seen_ago"),
                        }
                        for m in machines
                    ],
                },
                ensure_ascii=False,
                indent=2,
            ),
        )
    except Exception as exc:
        return False, f"查询本地桥接状态失败：{type(exc).__name__}: {exc}"


def call_local_bridge(tool: str, args: dict[str, Any]) -> tuple[bool, str]:
    if tool == "workpc_status":
        return call_local_status()
    timeout_s = 120.0
    if tool == "workpc_alma_task":
        timeout_s = 1810.0
    elif tool == "workpc_alma_task_output":
        try:
            is_block = bool(args.get("block", True))
            wait_ms = float(args.get("timeout", 60000)) if is_block else 5000.0
            timeout_s = min(630.0, max(20.0, wait_ms / 1000.0 + 30.0))
        except (TypeError, ValueError):
            timeout_s = 90.0
    elif tool == "workpc_run_command":
        try:
            timeout_s = min(310.0, max(15.0, float(args.get("timeout_sec", 60)) + 15.0))
        except (TypeError, ValueError):
            timeout_s = 90.0
    target_machine = str(args.get("machine") or "").strip() if isinstance(args, dict) else ""
    payload = json.dumps(
        {"tool": tool, "args": args, "machine": target_machine, "timeout": timeout_s},
        ensure_ascii=False,
    ).encode("utf-8")
    req = urllib.request.Request(
        f"{BRIDGE_BASE}/api/bridge/call",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with LOCAL_OPENER.open(req, timeout=timeout_s + 10.0) as r:
            res = json.loads(r.read().decode("utf-8"))
        return bool(res.get("ok")), str(res.get("output", ""))
    except urllib.error.HTTPError as e:
        return False, f"桥接网关返回 HTTP {e.code}"
    except Exception as exc:
        return False, f"调用本地桥接失败：{type(exc).__name__}: {exc}"


def send(obj: dict[str, Any]) -> None:
    line = json.dumps(obj, ensure_ascii=False) + "\n"
    with SEND_LOCK:
        sys.stdout.write(line)
        sys.stdout.flush()


def _handle_tool_call(req_id: Any, tname: str, targs: dict[str, Any]) -> None:
    ok, text = call_local_bridge(tname, targs)
    send(
        {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "content": [{"type": "text", "text": text}],
                "isError": not ok,
            },
        }
    )


def main() -> None:
    pool = ThreadPoolExecutor(max_workers=12)
    try:
        for raw in sys.stdin:
            line = raw.strip()
            if not line:
                continue
            try:
                req = json.loads(line)
            except Exception:
                continue
            if not isinstance(req, dict):
                continue
            if "id" not in req:
                continue

            req_id = req.get("id")
            method = req.get("method")
            params = req.get("params") if isinstance(req.get("params"), dict) else {}

            if method == "initialize":
                ver = params.get("protocolVersion")
                proto = ver if isinstance(ver, str) and ver.strip() else "2024-11-05"
                send(
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {
                            "protocolVersion": proto,
                            "capabilities": {"tools": {"listChanged": False}},
                            "serverInfo": {"name": "workpc-bridge", "version": "1.1.0"},
                        },
                    }
                )
            elif method == "ping":
                send({"jsonrpc": "2.0", "id": req_id, "result": {}})
            elif method == "tools/list":
                send({"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS_SPEC}})
            elif method in ("resources/list", "prompts/list"):
                key = "resources" if method.startswith("resources") else "prompts"
                send({"jsonrpc": "2.0", "id": req_id, "result": {key: []}})
            elif method == "tools/call":
                tname = str(params.get("name") or "")
                targs = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
                pool.submit(_handle_tool_call, req_id, tname, targs)
            else:
                send(
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "error": {"code": -32601, "message": f"Method not found: {method}"},
                    }
                )
    finally:
        pool.shutdown(wait=True)


if __name__ == "__main__":
    main()
