#!/usr/bin/env python3
"""Zero-dependency remote headless ACP (Agent Client Protocol) client for agy-remote-acp.

Supports two modes over pure standard HTTPS (port 443, firewall-friendly, Windows/macOS/Linux):

1. Standard ACP stdio proxy mode (default — plug directly into Alma, T3 Code, Zed, or any ACP host):
     python work_acp.py --url https://agy.example.com --token <YOUR_TOKEN>
   Optional default model & thinking level lock for hosts without a model picker:
     python work_acp.py --model gemini-4-neon --effort xhigh
   (also reads AGY_ACP_URL, AGY_ACP_TOKEN, AGY_ACP_MODEL, AGY_ACP_EFFORT)

2. Direct headless ACP subagent mode (-p / --prompt):
     python work_acp.py --model gemini-4-neon --effort xhigh -p "Check my code and fix the bug"
     python work_acp.py --model gemini-4-carbon --effort high --session <ID> --json -p "Continue"
   Also stays 100% compatible with combined model IDs such as --model gemini-4-neon-xhigh.
"""

from __future__ import annotations

import argparse
import http.client
import json
import os
import signal
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

ALLOWED_EFFORTS = ("low", "medium", "high", "xhigh")
INTERNAL_ID_PREFIX = "__work_acp_cfg_"


def _ensure_utf8_stdio() -> None:
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def _parse_config_options(config_options: Any) -> tuple[set[str], str | None, str | None, list[str]]:
    base_models: set[str] = set()
    cur_model: str | None = None
    cur_effort: str | None = None
    effort_choices: list[str] = []
    if not isinstance(config_options, list):
        return base_models, cur_model, cur_effort, effort_choices
    for opt in config_options:
        if not isinstance(opt, dict):
            continue
        oid = opt.get("id")
        cur = opt.get("currentValue")
        opts = opt.get("options") if isinstance(opt.get("options"), list) else []
        if oid == "model":
            if isinstance(cur, str) and cur.strip():
                cur_model = cur.strip()
            for item in opts:
                if isinstance(item, dict) and isinstance(item.get("value"), str):
                    base_models.add(item["value"].strip())
        elif oid == "thought_level":
            if isinstance(cur, str) and cur.strip():
                cur_effort = cur.strip()
            for item in opts:
                if isinstance(item, dict) and isinstance(item.get("value"), str):
                    effort_choices.append(item["value"].strip())
    return base_models, cur_model, cur_effort, effort_choices


class RemoteACPClient:
    def __init__(self, base_url: str, token: str, auto_approve: bool = True) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token.strip()
        self.auto_approve = auto_approve
        self.acp_id: str | None = None
        self.stop_event = threading.Event()
        self.last_seq = 0
        self._closed_lock = threading.Lock()
        self._closed_remote = False

    def _headers(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        h = {
            "Authorization": f"Bearer {self.token}",
            "User-Agent": "agy-remote-acp/1.1",
        }
        if extra:
            h.update(extra)
        return h

    def _urlopen_retry(
        self,
        req: urllib.request.Request,
        timeout: float = 8.0,
        attempts: int = 3,
    ) -> bytes:
        last_exc: Exception | None = None
        for idx in range(max(1, attempts)):
            try:
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    return resp.read()
            except urllib.error.HTTPError as exc:
                if exc.code in (502, 503, 504) and idx + 1 < attempts and not self.stop_event.is_set():
                    last_exc = exc
                    time.sleep(0.4 * (idx + 1))
                    continue
                raise
            except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException) as exc:
                last_exc = exc
                if idx + 1 < attempts and not self.stop_event.is_set():
                    time.sleep(0.4 * (idx + 1))
                    continue
                raise
        assert last_exc is not None
        raise last_exc

    def open(self) -> str:
        payload = json.dumps({"auto_approve": self.auto_approve}).encode("utf-8")
        req = urllib.request.Request(
            f"{self.base_url}/api/acp/sessions",
            data=payload,
            headers=self._headers({"Content-Type": "application/json"}),
            method="POST",
        )
        try:
            raw = self._urlopen_retry(req, timeout=8.0, attempts=3)
            data = json.loads(raw.decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:300]
            raise RuntimeError(f"创建远程 ACP 会话失败（HTTP {exc.code}）：{detail}") from exc
        acp_id = str(data.get("acp_id") or "").strip()
        if not acp_id:
            raise RuntimeError("服务端未返回有效 acp_id")
        self.acp_id = acp_id
        return acp_id

    def send(self, obj: dict[str, Any]) -> None:
        if not self.acp_id:
            raise RuntimeError("ACP session not opened")
        payload = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            f"{self.base_url}/api/acp/sessions/{self.acp_id}/send",
            data=payload,
            headers=self._headers({"Content-Type": "application/json"}),
            method="POST",
        )
        try:
            self._urlopen_retry(req, timeout=8.0, attempts=3)
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:300]
            raise RuntimeError(f"发送 ACP 消息失败（HTTP {exc.code}）：{detail}") from exc

    def close(self) -> None:
        self.stop_event.set()
        with self._closed_lock:
            if self._closed_remote or not self.acp_id:
                return
            self._closed_remote = True
            aid = self.acp_id
        req = urllib.request.Request(
            f"{self.base_url}/api/acp/sessions/{aid}",
            headers=self._headers(),
            method="DELETE",
        )
        try:
            with urllib.request.urlopen(req, timeout=8) as resp:
                resp.read()
        except Exception:
            pass

    def stream_events(self, on_rpc_line) -> None:
        backoff = 0.5
        while not self.stop_event.is_set() and self.acp_id:
            url = f"{self.base_url}/api/acp/sessions/{self.acp_id}/events?after={self.last_seq}"
            req = urllib.request.Request(
                url,
                headers=self._headers({"Accept": "text/event-stream", "Cache-Control": "no-cache"}),
                method="GET",
            )
            try:
                with urllib.request.urlopen(req, timeout=90) as resp:
                    backoff = 0.5
                    ev_name = "message"
                    ev_id: int | None = None
                    data_lines: list[str] = []
                    while not self.stop_event.is_set():
                        raw = resp.readline()
                        if not raw:
                            break
                        line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
                        if not line:
                            if data_lines:
                                payload = "\n".join(data_lines)
                                if ev_id is not None and ev_id > self.last_seq:
                                    self.last_seq = ev_id
                                if ev_name == "rpc":
                                    on_rpc_line(payload)
                                elif ev_name == "closed":
                                    self.stop_event.set()
                                    return
                            ev_name = "message"
                            ev_id = None
                            data_lines = []
                            continue
                        if line.startswith(":"):
                            continue
                        if line.startswith("event:"):
                            ev_name = line[6:].strip()
                        elif line.startswith("id:"):
                            try:
                                ev_id = int(line[3:].strip())
                            except ValueError:
                                ev_id = None
                        elif line.startswith("data:"):
                            val = line[5:]
                            if val.startswith(" "):
                                val = val[1:]
                            data_lines.append(val)
            except urllib.error.HTTPError as exc:
                if exc.code in (401, 403, 404, 410):
                    sys.stderr.write(f"[work_acp] 远端会话结束或不可用（HTTP {exc.code}）\n")
                    sys.stderr.flush()
                    self.stop_event.set()
                    return
                if not self.stop_event.is_set():
                    time.sleep(backoff)
                    backoff = min(3.0, backoff * 1.5)
            except Exception:
                if not self.stop_event.is_set():
                    time.sleep(backoff)
                    backoff = min(3.0, backoff * 1.5)


def run_stdio_proxy(
    client: RemoteACPClient,
    default_model: str | None = None,
    default_effort: str | None = None,
) -> int:
    stdout_lock = threading.Lock()
    state_cond = threading.Condition()
    pending_new_ids: set[Any] = set()
    session_base_models: dict[str, set[str]] = {}
    configured_sessions: set[str] = set()
    internal_responses: dict[str, dict[str, Any]] = {}
    internal_seq = [0]

    def write_stdout(raw_json: str) -> None:
        with stdout_lock:
            try:
                sys.stdout.write(raw_json + "\n")
                sys.stdout.flush()
            except BrokenPipeError:
                client.stop_event.set()

    def send_internal_and_wait(method: str, params: dict[str, Any], timeout: float = 15.0) -> dict[str, Any] | None:
        with state_cond:
            internal_seq[0] += 1
            iid = f"{INTERNAL_ID_PREFIX}{internal_seq[0]}"
        client.send({"jsonrpc": "2.0", "id": iid, "method": method, "params": params})
        deadline = time.monotonic() + timeout
        with state_cond:
            while iid not in internal_responses:
                if client.stop_event.is_set():
                    return None
                rem = deadline - time.monotonic()
                if rem <= 0:
                    return None
                state_cond.wait(timeout=min(0.5, rem))
            return internal_responses.pop(iid)

    def apply_defaults_for_session(sid: str) -> None:
        if not (default_model or default_effort) or not sid:
            return
        with state_cond:
            if sid in configured_sessions:
                return
            configured_sessions.add(sid)
            known_bases = set(session_base_models.get(sid) or set())
        if default_model:
            if default_model in known_bases:
                resp = send_internal_and_wait(
                    "session/set_config_option",
                    {"sessionId": sid, "configId": "model", "value": default_model},
                )
            else:
                resp = send_internal_and_wait(
                    "session/set_model",
                    {"sessionId": sid, "modelId": default_model},
                )
            if resp and resp.get("error"):
                sys.stderr.write(f"[work_acp] 设置默认模型失败：{resp['error']}\n")
                sys.stderr.flush()
        if default_effort:
            resp = send_internal_and_wait(
                "session/set_config_option",
                {"sessionId": sid, "configId": "thought_level", "value": default_effort},
            )
            if resp and resp.get("error"):
                sys.stderr.write(f"[work_acp] 设置默认思考强度失败：{resp['error']}\n")
                sys.stderr.flush()

    def on_rpc(raw_json: str) -> None:
        if default_model or default_effort:
            try:
                obj = json.loads(raw_json)
            except Exception:
                obj = None
            if isinstance(obj, dict):
                rid = obj.get("id")
                if isinstance(rid, str) and rid.startswith(INTERNAL_ID_PREFIX):
                    with state_cond:
                        internal_responses[rid] = obj
                        state_cond.notify_all()
                    return
                if rid is not None and "result" in obj and isinstance(obj.get("result"), dict):
                    with state_cond:
                        is_new = rid in pending_new_ids
                        if is_new:
                            pending_new_ids.discard(rid)
                    if is_new:
                        res = obj["result"]
                        sid = res.get("sessionId")
                        if isinstance(sid, str) and sid:
                            bases, _, _, _ = _parse_config_options(res.get("configOptions"))
                            with state_cond:
                                session_base_models[sid] = bases
        write_stdout(raw_json)

    client.open()
    sse_thread = threading.Thread(target=client.stream_events, args=(on_rpc,), daemon=True)
    sse_thread.start()

    try:
        for line in sys.stdin:
            if client.stop_event.is_set():
                break
            s = line.strip()
            if not s:
                continue
            try:
                obj = json.loads(s)
            except json.JSONDecodeError as exc:
                sys.stderr.write(f"[work_acp] 忽略无效 JSON 输入：{exc}\n")
                sys.stderr.flush()
                continue
            if not isinstance(obj, dict):
                continue

            if default_model or default_effort:
                method = obj.get("method")
                params = obj.get("params") if isinstance(obj.get("params"), dict) else {}
                if method in ("session/new", "session/load", "session/resume") and "id" in obj:
                    with state_cond:
                        pending_new_ids.add(obj["id"])
                elif method in ("session/set_model", "session/set_config_option"):
                    # Respect explicit user override from host UI
                    sid = str(params.get("sessionId") or "")
                    if sid:
                        with state_cond:
                            configured_sessions.add(sid)
                elif method == "session/prompt":
                    sid = str(params.get("sessionId") or "")
                    if sid:
                        apply_defaults_for_session(sid)

            try:
                client.send(obj)
            except Exception as exc:
                if "id" in obj:
                    err_frame = json.dumps(
                        {
                            "jsonrpc": "2.0",
                            "id": obj["id"],
                            "error": {"code": -32000, "message": str(exc)},
                        },
                        ensure_ascii=False,
                    )
                    write_stdout(err_frame)
                else:
                    sys.stderr.write(f"[work_acp] 发送失败：{exc}\n")
                    sys.stderr.flush()
                break
    except KeyboardInterrupt:
        pass
    finally:
        client.close()
        sse_thread.join(timeout=2.0)
    return 0


def run_single_prompt(
    client: RemoteACPClient,
    prompt_text: str,
    model_id: str | None,
    effort: str | None,
    session_id: str | None,
    cwd: str,
    json_out: bool,
) -> int:
    cond = threading.Condition()
    responses: dict[Any, dict[str, Any]] = {}
    output_chunks: list[str] = []

    def on_rpc(raw_json: str) -> None:
        try:
            obj = json.loads(raw_json)
        except Exception:
            return
        if not isinstance(obj, dict):
            return
        if "id" in obj and ("result" in obj or "error" in obj) and "method" not in obj:
            with cond:
                responses[obj["id"]] = obj
                cond.notify_all()
            return
        if obj.get("method") == "session/update":
            params = obj.get("params") or {}
            upd = params.get("update") or {}
            utype = upd.get("sessionUpdate")
            if utype == "agent_message_chunk":
                txt = (upd.get("content") or {}).get("text")
                if isinstance(txt, str) and txt:
                    output_chunks.append(txt)
                    if not json_out:
                        sys.stdout.write(txt)
                        sys.stdout.flush()
            elif utype == "tool_call":
                name = upd.get("name") or upd.get("title") or "tool"
                sys.stderr.write(f"[ACP 工具] {name}\n")
                sys.stderr.flush()

    def call(req_id: int, method: str, params: dict[str, Any], timeout: float = 120.0) -> dict[str, Any]:
        client.send({"jsonrpc": "2.0", "id": req_id, "method": method, "params": params})
        deadline = time.monotonic() + timeout
        with cond:
            while req_id not in responses:
                if client.stop_event.is_set():
                    raise RuntimeError("远端 ACP 连接已提前关闭")
                rem = deadline - time.monotonic()
                if rem <= 0:
                    raise TimeoutError(f"等待 ACP {method} 响应超时")
                cond.wait(timeout=min(1.0, rem))
            return responses.pop(req_id)

    client.open()
    sse_thread = threading.Thread(target=client.stream_events, args=(on_rpc,), daemon=True)
    sse_thread.start()
    try:
        r_init = call(
            1,
            "initialize",
            {
                "protocolVersion": 1,
                "clientCapabilities": {},
                "clientInfo": {"name": "work-acp-cli", "version": "1.1"},
            },
            timeout=25.0,
        )
        if r_init.get("error"):
            raise RuntimeError(f"ACP initialize 失败：{r_init['error']}")

        if session_id:
            r_sess = call(2, "session/resume", {"sessionId": session_id, "cwd": cwd, "mcpServers": []}, timeout=30.0)
            active_sid = session_id
        else:
            r_sess = call(2, "session/new", {"cwd": cwd, "mcpServers": []}, timeout=30.0)
            active_sid = ((r_sess.get("result") or {}).get("sessionId")) or ""
        if r_sess.get("error") or not active_sid:
            raise RuntimeError(f"建立 ACP 会话失败：{r_sess.get('error') or r_sess}")

        sess_res = r_sess.get("result") or {}
        base_models, cur_base_model, cur_effort, effort_choices = _parse_config_options(sess_res.get("configOptions"))
        active_model = cur_base_model or ((sess_res.get("models") or {}).get("currentModelId")) or "default"
        active_effort = cur_effort
        next_id = 3

        if model_id:
            if model_id in base_models:
                r_mdl = call(
                    next_id,
                    "session/set_config_option",
                    {"sessionId": active_sid, "configId": "model", "value": model_id},
                    timeout=20.0,
                )
                next_id += 1
                if r_mdl.get("error"):
                    raise RuntimeError(f"切换模型失败：{r_mdl['error']}")
                _, new_m, new_e, new_choices = _parse_config_options((r_mdl.get("result") or {}).get("configOptions"))
                active_model = new_m or model_id
                active_effort = new_e
                if new_choices:
                    effort_choices = new_choices
            else:
                r_mdl = call(
                    next_id,
                    "session/set_model",
                    {"sessionId": active_sid, "modelId": model_id},
                    timeout=20.0,
                )
                next_id += 1
                if r_mdl.get("error"):
                    raise RuntimeError(f"切换模型失败：{r_mdl['error']}")
                active_model = model_id
                active_effort = None

        if effort:
            r_eff = call(
                next_id,
                "session/set_config_option",
                {"sessionId": active_sid, "configId": "thought_level", "value": effort},
                timeout=20.0,
            )
            next_id += 1
            if r_eff.get("error"):
                hint = f"（当前模型可用档位：{', '.join(effort_choices)}）" if effort_choices else ""
                err_msg = r_eff["error"].get("message") if isinstance(r_eff["error"], dict) else str(r_eff["error"])
                raise RuntimeError(f"设置思考强度失败：{err_msg}{hint}")
            _, new_m, new_e, _ = _parse_config_options((r_eff.get("result") or {}).get("configOptions"))
            if new_m:
                active_model = new_m
            active_effort = new_e or effort

        r_prompt = call(
            next_id,
            "session/prompt",
            {"sessionId": active_sid, "prompt": [{"type": "text", "text": prompt_text}]},
            timeout=3600.0,
        )
        if r_prompt.get("error"):
            raise RuntimeError(f"ACP 执行失败：{r_prompt['error']}")

        res = r_prompt.get("result") or {}
        full_text = "".join(output_chunks)
        if json_out:
            sys.stdout.write(
                json.dumps(
                    {
                        "session_id": active_sid,
                        "model": active_model,
                        "effort": active_effort,
                        "stop_reason": res.get("stopReason"),
                        "usage": res.get("usage"),
                        "response": full_text,
                    },
                    ensure_ascii=False,
                    indent=2,
                )
                + "\n"
            )
            sys.stdout.flush()
        else:
            if full_text and not full_text.endswith("\n"):
                sys.stdout.write("\n")
                sys.stdout.flush()
            eff_part = f" effort={active_effort}" if active_effort else ""
            sys.stderr.write(f"[ACP 完成] session_id={active_sid} model={active_model}{eff_part}\n")
            sys.stderr.flush()
        return 0
    finally:
        client.close()
        sse_thread.join(timeout=2.0)


def main() -> int:
    _ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="Remote headless ACP client for Antigravity (agy-remote-acp)")
    parser.add_argument("--url", default=os.environ.get("AGY_ACP_URL", ""), help="Remote server base URL (or env AGY_ACP_URL, e.g. https://agy.example.com)")
    parser.add_argument("--token", default=os.environ.get("AGY_ACP_TOKEN", ""), help="Bearer access token (or env AGY_ACP_TOKEN)")
    parser.add_argument("--no-auto-approve", action="store_true", help="Require explicit ACP permission confirmation instead of auto-approve")
    parser.add_argument("-p", "--prompt", default=None, help="Run a single headless ACP subagent prompt instead of stdio proxy mode")
    parser.add_argument(
        "--model",
        default=(os.environ.get("AGY_ACP_MODEL") or None),
        help="Base model (e.g. gemini-4-neon, gemini-4-carbon, claude-opus-5-5) or combined ID (e.g. gemini-4-neon-xhigh)",
    )
    parser.add_argument(
        "--effort",
        "--thought",
        dest="effort",
        choices=ALLOWED_EFFORTS,
        default=(os.environ.get("AGY_ACP_EFFORT") or None),
        help="Thinking level: low, medium, high, or xhigh (supported by Neon/Hydrogen)",
    )
    parser.add_argument("--session", default=None, help="Optional existing ACP sessionId to resume in -p mode")
    parser.add_argument("--cwd", default=os.getcwd(), help="Working directory label passed to session/new")
    parser.add_argument("--json", action="store_true", help="Output structured JSON in -p mode")
    args = parser.parse_args()

    token = (args.token or "").strip()
    if not token:
        sys.stderr.write("错误：请通过 --token 或环境变量 AGY_ACP_TOKEN 提供访问密钥。\n")
        return 2

    model_val = args.model.strip() if isinstance(args.model, str) and args.model.strip() else None
    effort_val = args.effort.strip().lower() if isinstance(args.effort, str) and args.effort.strip() else None

    base_url = (args.url or "").strip().rstrip("/")
    if not base_url:
        sys.stderr.write("错误：请通过 --url 或环境变量 AGY_ACP_URL 提供远端服务地址（例如 https://agy.example.com）。\n")
        return 2

    client = RemoteACPClient(base_url, token, auto_approve=not args.no_auto_approve)

    def _on_sig(_signum: int, _frame: Any) -> None:
        client.close()
        sys.exit(0)

    signal.signal(signal.SIGINT, _on_sig)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _on_sig)

    try:
        if args.prompt is not None:
            return run_single_prompt(client, args.prompt, model_val, effort_val, args.session, args.cwd, args.json)
        return run_stdio_proxy(client, default_model=model_val, default_effort=effort_val)
    except Exception as exc:
        sys.stderr.write(f"[work_acp] 错误：{exc}\n")
        sys.stderr.flush()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
