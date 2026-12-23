"""Unit tests & hygiene guard tests for agy-remote-acp."""

from __future__ import annotations

import importlib.util
import json
import os
import pathlib
import re
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _load_server_module():
    spec = importlib.util.spec_from_file_location("agy_remote_server", ROOT / "server.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["agy_remote_server"] = mod
    spec.loader.exec_module(mod)
    return mod


srv = _load_server_module()


class TestPromptPreviewCleaning(unittest.TestCase):
    def test_alma_main_session_prefix_stripped(self) -> None:
        raw = (
            "<USER_REQUEST>\n"
            "System: LANGUAGE RULE (CRITICAL): You MUST reply in the SAME language...\n"
            "CORE BEHAVIOR:\n- Be concise\n"
            "[Message sent-at: 2026-12-08 05:42:28 Tue; message sent time is not event/due/completion time.]"
            "你的知识库截止到什么时候\n"
            "</USER_REQUEST>"
        )
        self.assertEqual(srv._clean_prompt_preview(raw), "你的知识库截止到什么时候")

    def test_alma_subagent_prefix_stripped(self) -> None:
        raw = (
            "<managed_agent_profile>\n"
            'You are operating as Alma\'s managed specialist agent "Developer" (id: developer).\n'
            "</managed_agent_profile>\n"
            "<managed_agent_catalog>\n- designer: Designer\n</managed_agent_catalog>\n\n"
            "Task to complete:\n\n"
            "检查并修复构建脚本的路径拼接问题"
        )
        self.assertEqual(srv._clean_prompt_preview(raw), "[Developer] 检查并修复构建脚本的路径拼接问题")

    def test_workpc_bridge_prefix_stripped(self) -> None:
        raw = (
            "[Work-PC Bridge Online | host=DEVBOX | os=Windows 11 | project_root=C:\\work\\app | shell_exec=enabled]\n"
            "You are connected to the user's local work computer via the `workpc` MCP server. "
            "ALWAYS use the `workpc_*` MCP tools instead of the empty remote workspace.\n\n"
            "总结 README 结构"
        )
        self.assertEqual(srv._clean_prompt_preview(raw), "总结 README 结构")


class TestToolFilteringAndPrettifying(unittest.TestCase):
    def test_internal_gemini_file_is_suppressed(self) -> None:
        upd = {
            "sessionUpdate": "tool_call",
            "toolCallId": "call_1",
            "title": "File ../.gemini/antigravity-cli/brain/abc/out.txt",
            "kind": "read",
        }
        tname, _, target_path = srv._inspect_acp_tool_update(upd)
        self.assertTrue(srv._is_noisy_tool_for_client(tname, target_path, upd))

    def test_readonly_workpc_tools_suppressed(self) -> None:
        for tool in ("workpc_read_file", "workpc_list_dir", "workpc_grep", "workpc_find_files", "workpc_status"):
            upd = {
                "sessionUpdate": "tool_call",
                "toolCallId": f"call_{tool}",
                "title": f"MCP Tool {tool}",
                "rawInput": {"ToolName": tool, "Arguments": {"path": "src/App.vue"}},
            }
            tname, _, target_path = srv._inspect_acp_tool_update(upd)
            self.assertEqual(tname, tool)
            self.assertTrue(srv._is_noisy_tool_for_client(tname, target_path, upd))

    def test_write_and_exec_tools_kept_and_prettified(self) -> None:
        u_edit = {
            "sessionUpdate": "tool_call",
            "toolCallId": "call_edit",
            "title": "MCP Tool workpc_edit_file",
            "rawInput": {"ToolName": "workpc_edit_file", "Arguments": {"path": "frontend/src/App.vue"}},
        }
        tname, params, target_path = srv._inspect_acp_tool_update(u_edit)
        self.assertFalse(srv._is_noisy_tool_for_client(tname, target_path, u_edit))
        self.assertEqual(srv._prettify_tool_title(tname, params, target_path, u_edit["title"]), "修改 App.vue")

        u_cmd = {
            "sessionUpdate": "tool_call",
            "toolCallId": "call_cmd",
            "title": "MCP Tool workpc_run_command",
            "args": {"ToolName": "workpc_run_command", "Arguments": {"command": "git status -s"}},
        }
        tname2, params2, target_path2 = srv._inspect_acp_tool_update(u_cmd)
        self.assertFalse(srv._is_noisy_tool_for_client(tname2, target_path2, u_cmd))
        self.assertEqual(srv._prettify_tool_title(tname2, params2, target_path2, u_cmd["title"]), "执行 git status -s")

    def test_paired_suppression_and_thought_burst_cap(self) -> None:
        sess = object.__new__(srv.ACPSession)
        import threading

        sess.cond = threading.Condition(threading.RLock())
        sess.thought_burst_chars = {}
        sess.thought_burst_capped = set()
        sess.thought_has_emitted = set()
        sess.thought_needs_sep = set()
        sess.suppressed_tool_ids = set()
        sess.pretty_tool_titles = {}

        # Noisy readonly call + matching update must both be dropped
        noisy_call = json.dumps({
            "jsonrpc": "2.0",
            "method": "session/update",
            "params": {
                "sessionId": "s1",
                "update": {
                    "sessionUpdate": "tool_call",
                    "toolCallId": "call_ro_1",
                    "title": "MCP Tool workpc_read_file",
                    "rawInput": {"ToolName": "workpc_read_file", "Arguments": {"path": "a.py"}},
                },
            },
        })
        noisy_upd = json.dumps({
            "jsonrpc": "2.0",
            "method": "session/update",
            "params": {
                "sessionId": "s1",
                "update": {
                    "sessionUpdate": "tool_call_update",
                    "toolCallId": "call_ro_1",
                    "status": "completed",
                },
            },
        })
        self.assertIsNone(sess._filter_outgoing_rpc(noisy_call))
        self.assertIsNone(sess._filter_outgoing_rpc(noisy_upd))
        self.assertNotIn("call_ro_1", sess.suppressed_tool_ids)

        # Kept edit tool gets prettified title on both call and update
        edit_call = json.dumps({
            "jsonrpc": "2.0",
            "method": "session/update",
            "params": {
                "sessionId": "s1",
                "update": {
                    "sessionUpdate": "tool_call",
                    "toolCallId": "call_ed_1",
                    "title": "MCP Tool workpc_edit_file",
                    "rawInput": {"ToolName": "workpc_edit_file", "Arguments": {"path": "src/main.py"}},
                },
            },
        })
        out_edit = json.loads(sess._filter_outgoing_rpc(edit_call) or "{}")
        self.assertEqual(out_edit["params"]["update"]["title"], "修改 main.py")

        # Default (-1): full thought stream passes through without truncation,
        # and inserts paragraph separation after a suppressed readonly tool call
        self.assertEqual(srv.ACP_THOUGHT_MAX_CHARS, -1)
        long_thought = json.dumps({
            "jsonrpc": "2.0",
            "method": "session/update",
            "params": {
                "sessionId": "s1",
                "update": {
                    "sessionUpdate": "agent_thought_chunk",
                    "content": {"type": "text", "text": "A" * 500},
                },
            },
        })
        full_raw_1 = sess._filter_outgoing_rpc(long_thought)
        self.assertEqual(full_raw_1, long_thought)
        full_raw_2 = sess._filter_outgoing_rpc(long_thought)
        self.assertEqual(full_raw_2, long_thought)

        # Suppressed readonly tool between two thought bursts triggers clean paragraph break
        self.assertIsNone(sess._filter_outgoing_rpc(noisy_call))
        self.assertIsNone(sess._filter_outgoing_rpc(noisy_upd))
        next_thought = json.dumps({
            "jsonrpc": "2.0",
            "method": "session/update",
            "params": {
                "sessionId": "s1",
                "update": {
                    "sessionUpdate": "agent_thought_chunk",
                    "content": {"type": "text", "text": "Next step."},
                },
            },
        })
        sep_raw = sess._filter_outgoing_rpc(next_thought)
        assert sep_raw is not None
        self.assertEqual(json.loads(sep_raw)["params"]["update"]["content"]["text"], "\n\nNext step.")

        # Explicit positive cap still trims verbose drafts and drops tail chunks until reset
        old_cap = srv.ACP_THOUGHT_MAX_CHARS
        try:
            srv.ACP_THOUGHT_MAX_CHARS = 220
            sess.thought_burst_chars.clear()
            sess.thought_burst_capped.clear()
            sess.thought_has_emitted.clear()
            sess.thought_needs_sep.clear()
            trimmed_raw = sess._filter_outgoing_rpc(long_thought)
            assert trimmed_raw is not None
            trimmed_txt = json.loads(trimmed_raw)["params"]["update"]["content"]["text"]
            self.assertTrue(trimmed_txt.endswith("…"))
            self.assertLessEqual(len(trimmed_txt), 221)
            self.assertIsNone(sess._filter_outgoing_rpc(long_thought))
        finally:
            srv.ACP_THOUGHT_MAX_CHARS = old_cap


class TestActiveNodeLockPersistence(unittest.TestCase):
    def test_manual_lock_read_write(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            state_file = os.path.join(tmpdir, "active-node.json")
            orig_path = srv.ACTIVE_NODE_STATE_PATH
            orig_valid = srv.VALID_NODES
            try:
                srv.ACTIVE_NODE_STATE_PATH = state_file
                srv.VALID_NODES = ("primary", "secondary")
                self.assertEqual(srv._read_active_node()["active_node"], srv.NODE_ID)
                srv._write_active_node("secondary")
                self.assertEqual(srv._read_active_node()["active_node"], "secondary")
            finally:
                srv.ACTIVE_NODE_STATE_PATH = orig_path
                srv.VALID_NODES = orig_valid


class TestSecretAndPrivacyHygiene(unittest.TestCase):
    def test_no_leaked_tokens_or_private_keys(self) -> None:
        secret_patterns = [
            re.compile(r"agy_" r"[A-Za-z0-9_-]{24,}"),
            re.compile(r"gh[opsu]_" r"[A-Za-z0-9]{20,}"),
            re.compile(r"-----BEG" r"IN [A-Z ]*PRIVATE KEY-----"),
        ]
        skip_dirs = {".git", "__pycache__", "node_modules", "out"}
        skip_exts = {".mp4", ".mp3", ".png", ".jpg", ".jpeg", ".woff2", ".db"}
        for path in ROOT.rglob("*"):
            if not path.is_file() or any(d in path.parts for d in skip_dirs) or path.suffix.lower() in skip_exts:
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
            for pat in secret_patterns:
                self.assertIsNone(
                    pat.search(text),
                    f"Potential secret matched {pat.pattern!r} in {path.relative_to(ROOT)}",
                )


def _pb_varint(n: int) -> bytes:
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            break
    return bytes(out)


def _pb_field_varint(field: int, val: int) -> bytes:
    return _pb_varint((field << 3) | 0) + _pb_varint(val)


def _pb_field_bytes(field: int, raw: bytes) -> bytes:
    return _pb_varint((field << 3) | 2) + _pb_varint(len(raw)) + raw


def _pb_ts(sec: int, nanos: int = 0) -> bytes:
    b = _pb_field_varint(1, sec)
    if nanos:
        b += _pb_field_varint(2, nanos)
    return b


class TestUsageTracker(unittest.TestCase):
    def test_sqlite_protobuf_parsing_and_aggregation(self) -> None:
        import sqlite3
        import usage_tracker as ut

        with tempfile.TemporaryDirectory() as tmpdir:
            conv_dir = os.path.join(tmpdir, "conversations")
            os.makedirs(conv_dir, exist_ok=True)
            db_path = os.path.join(conv_dir, "sess-001.db")
            con = sqlite3.connect(db_path)
            con.execute("CREATE TABLE steps (idx integer PRIMARY KEY, step_type integer, status integer, metadata blob)")
            con.execute("CREATE TABLE gen_metadata (idx integer PRIMARY KEY, data blob)")

            ts_base = 1796796000  # 2026-12-09 14:00:00 +08:00
            usage1 = (
                _pb_field_varint(2, 3000)   # input_uncached
                + _pb_field_varint(3, 600)  # output
                + _pb_field_varint(5, 9000) # cache_read
                + _pb_field_bytes(7, b"rid_001")
                + _pb_field_varint(9, 400)  # thinking
                + _pb_field_varint(10, 200) # response
            )
            step1_meta = (
                _pb_field_bytes(1, _pb_ts(ts_base, 0))
                + _pb_field_bytes(6, _pb_ts(ts_base + 2, 0))
                + _pb_field_bytes(7, _pb_ts(ts_base + 4, 0))
                + _pb_field_bytes(9, usage1)
            )
            gen1_inner = (
                _pb_field_bytes(4, usage1)
                + _pb_field_bytes(11, _pb_ts(2, 0))  # ttft 2.0s
                + _pb_field_bytes(12, _pb_ts(2, 0))  # gen 2.0s => 300 tok/s
                + _pb_field_bytes(19, b"gemini-4-hydrogen")
                + _pb_field_bytes(21, b"Gemini 4 Hydrogen (High)")
            )
            gen1 = _pb_field_bytes(1, gen1_inner)
            con.execute("INSERT INTO steps VALUES (1, 15, 3, ?)", (step1_meta,))
            con.execute("INSERT INTO gen_metadata VALUES (0, ?)", (gen1,))
            con.commit()
            con.close()

            sum_db = os.path.join(tmpdir, "conversation_summaries.db")
            scon = sqlite3.connect(sum_db)
            scon.execute("CREATE TABLE conversation_summaries (conversation_id text PRIMARY KEY, title text, preview text)")
            scon.execute("INSERT INTO conversation_summaries VALUES ('sess-001', '修复构建报错', '')")
            scon.commit()
            scon.close()

            store = ut.LocalUsageStore(tmpdir, "primary", "主节点")
            recs = store.collect()
            self.assertEqual(len(recs), 1)
            r = recs[0]
            self.assertEqual(r["model"], "gemini-4-hydrogen")
            self.assertEqual(r["input_total"], 12000)
            self.assertEqual(r["output"], 600)
            self.assertEqual(r["ttft_ms"], 2000)
            self.assertEqual(r["duration_ms"], 4000)
            self.assertAlmostEqual(r["tps"], 300.0, places=1)
            self.assertEqual(r["title"], "修复构建报错")

            agg = ut.aggregate_usage(recs, range_key="today", tz_offset_min=-480, now_ts=ts_base + 120)
            self.assertEqual(agg["summary"]["total_tokens"], 12600)
            self.assertEqual(agg["summary"]["requests"], 1)
            self.assertAlmostEqual(agg["summary"]["cache_hit_rate"], 75.0, places=2)
            self.assertAlmostEqual(agg["summary"]["avg_tps"], 300.0, places=1)
            self.assertEqual(len(agg["series"]), 24)
            self.assertEqual(len(agg["heatmap"]), 1)

            csv_bytes = ut.export_records_csv(agg["records"], tz_offset_min=-480)
            self.assertTrue(csv_bytes.startswith(b"\xef\xbb\xbf"))
            self.assertIn("修复构建报错", csv_bytes.decode("utf-8-sig"))


class TestWorkBridgeBashShell(unittest.TestCase):
    def test_bash_command_execution_and_prefix_cleaning(self) -> None:
        spec = importlib.util.spec_from_file_location("agy_work_bridge", ROOT / "work_bridge.py")
        assert spec and spec.loader
        wb = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(wb)

        self.assertTrue(wb._is_wsl_bash_shim(r"C:\Windows\System32\bash.exe"))
        self.assertFalse(wb._is_wsl_bash_shim(r"D:\Program Files\Git\usr\bin\bash.exe"))
        win_kw = wb._subprocess_platform_kwargs(is_windows=True)
        self.assertEqual(win_kw.get("creationflags"), 0x08000000)
        self.assertEqual(wb._subprocess_platform_kwargs(is_windows=False), {})

        shell_name, shell_exe = wb.resolve_shell("auto")
        self.assertIn(shell_name, ("bash", "git-bash", "sh", "cmd"))

        with tempfile.TemporaryDirectory() as tmpdir:
            out = wb.tool_run_command(
                pathlib.Path(tmpdir).resolve(),
                {"command": "printf 'hello|中文' | tr 'a-z' 'A-Z'"},
                allow_exec=True,
                shell_name=shell_name,
                shell_exe=shell_exe,
            )
            self.assertIn("exit_code=0", out)
            self.assertIn(f"shell={shell_name}", out)
            self.assertIn("HELLO|中文", out)

        raw_with_bash_hint = (
            "[Work-PC Bridge Online | host=DEVBOX | os=Windows 10 | project_root=E:\\app | shell_exec=enabled | shell=git-bash]\n"
            "You are connected to the user's local work computer via the `workpc` MCP server. "
            "`workpc_run_command` executes directly in GNU Bash (`bash -c`, UTF-8, MSYS_NO_PATHCONV=1): "
            "write clean POSIX bash commands directly and DO NOT wrap commands in `powershell`, `pwsh`, or `cmd /c`. "
            "For any task involving inspecting, searching, editing, creating files, or running commands "
            "on the user's local project, ALWAYS use the `workpc_*` MCP tools instead of the empty remote workspace.\n\n"
            "跑一下单测看看"
        )
        self.assertEqual(srv._clean_prompt_preview(raw_with_bash_hint), "跑一下单测看看")


class TestWorkACPRetry(unittest.TestCase):
    def test_transient_timeout_retries_but_4xx_fails_fast(self) -> None:
        import io
        import urllib.error
        from unittest import mock

        spec = importlib.util.spec_from_file_location("agy_work_acp", ROOT / "work_acp.py")
        assert spec and spec.loader
        wa = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(wa)

        client = wa.RemoteACPClient("https://example.invalid", "tok_test")

        class _FakeResp:
            def __init__(self, body: bytes):
                self._body = body
            def read(self) -> bytes:
                return self._body
            def __enter__(self):
                return self
            def __exit__(self, *a):
                return False

        calls = {"n": 0}
        def fake_open_transient(req, timeout=None):
            calls["n"] += 1
            if calls["n"] == 1:
                raise urllib.error.URLError(TimeoutError("WinError 10060 simulated"))
            return _FakeResp(b'{"acp_id": "abc123"}')

        with mock.patch.object(wa.urllib.request, "urlopen", side_effect=fake_open_transient), mock.patch.object(wa.time, "sleep"):
            aid = client.open()
        self.assertEqual(aid, "abc123")
        self.assertEqual(calls["n"], 2)

        # 409 node_standby must NOT retry
        calls_409 = {"n": 0}
        def fake_open_409(req, timeout=None):
            calls_409["n"] += 1
            raise urllib.error.HTTPError(req.full_url, 409, "Conflict", {}, io.BytesIO(b'{"error":"node_standby"}'))

        client2 = wa.RemoteACPClient("https://example.invalid", "tok_test")
        with mock.patch.object(wa.urllib.request, "urlopen", side_effect=fake_open_409), mock.patch.object(wa.time, "sleep"):
            with self.assertRaises(RuntimeError):
                client2.open()
        self.assertEqual(calls_409["n"], 1)


class TestMagpiePluginIntegration(unittest.TestCase):
    def test_plugin_manifest_and_dashboard_guards(self) -> None:
        plugin_dir = ROOT / "magpie-plugin"
        pkg = json.loads((plugin_dir / "package.json").read_text(encoding="utf-8"))
        self.assertEqual(pkg.get("main"), "host.js")
        page_cfg = pkg.get("magpie", {}).get("page", {})
        self.assertEqual(page_cfg.get("file"), "page/index.html")
        self.assertEqual(page_cfg.get("service", {}).get("port"), 8920)
        # Prevent CSP inline-script regression in Magpie sandbox
        boot_html = (plugin_dir / "page" / "index.html").read_text(encoding="utf-8")
        self.assertIn('<script src="boot.js"></script>', boot_html)
        self.assertNotIn("<script>\n", boot_html)

        host_js = (plugin_dir / "host.js").read_text(encoding="utf-8")
        # Ensure zero inference models are exposed to Magpie routing
        self.assertIn("models: {}", host_js)
        self.assertIn("/api/quota?cached=1", host_js)
        self.assertIn("tier_label", host_js)

        self.assertEqual(
            srv._normalize_tier({"id": "g1-pro-tier", "name": "Google AI Pro"}),
            ("g1-pro-tier", "Google AI Pro", "Pro"),
        )
        self.assertEqual(
            srv._normalize_tier({"id": "g1-ultra-lite-tier", "name": "Google AI Ultra"}),
            ("g1-ultra-lite-tier", "Google AI Ultra", "Ultra"),
        )
        self.assertEqual(
            srv._normalize_tier({"id": "free-tier", "name": "Free"}),
            ("free-tier", "Free", "Free"),
        )

        dash = (ROOT / "dashboard.html").read_text(encoding="utf-8")
        self.assertIn(".view-switch-btn.active", dash)
        self.assertIn("tier-pill", dash)
        self.assertIn("/_magpie/service/", dash)
        self.assertIn("createAuthEventSource", dash)

        # Guard against spin-looping HTTPResponse.readline() after TimeoutError in _proxy_peer_sse
        srv_src = (ROOT / "server.py").read_text(encoding="utf-8")
        sse_fn = srv_src.split("def _proxy_peer_sse", 1)[1].split("def _is_authorized", 1)[0]
        self.assertNotIn("continue", sse_fn)

    def test_cors_single_header_and_cached_quota_and_peer_proxy(self) -> None:
        import http.client
        import threading
        from unittest import mock

        old_tok = srv.TOKEN
        old_peer = srv.PEER_ACP_URL
        old_base = srv.PEER_PUBLIC_BASE
        srv.TOKEN = "test-magpie-plugin-token-123456"
        srv.PEER_ACP_URL = "http://127.0.0.1:18999"
        srv.PEER_PUBLIC_BASE = "/node2"

        httpd = srv.ReusableThreadingHTTPServer(("127.0.0.1", 0), srv.RemoteACPHandler)
        port = httpd.server_address[1]
        th = threading.Thread(target=httpd.serve_forever, daemon=True)
        th.start()
        try:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            # 1. OPTIONS preflight must emit exactly ONE Access-Control-Allow-Origin header
            conn.request("OPTIONS", "/node2/api/jobs", headers={"Origin": "null"})
            r = conn.getresponse()
            r.read()
            self.assertEqual(r.status, 204)
            acao_vals = [v for k, v in r.getheaders() if k.lower() == "access-control-allow-origin"]
            self.assertEqual(acao_vals, ["*"])

            # 2. Dashboard HTML must allow SAMEORIGIN framing (not DENY)
            conn.request("GET", "/")
            r_html = conn.getresponse()
            r_html.read()
            self.assertEqual(r_html.status, 200)
            self.assertEqual(r_html.getheader("X-Frame-Options"), "SAMEORIGIN")

            # 3. /api/quota?cached=1 must NOT trigger async refresh when cached snapshot exists
            with srv.QUOTA_LOCK:
                srv.QUOTA_STATE["fetched_at"] = 1797215000.0
                srv.QUOTA_STATE["available"] = True
            with mock.patch.object(srv, "_trigger_quota_refresh_async") as m_ref:
                conn.request(
                    "GET",
                    "/api/quota?cached=1",
                    headers={"Authorization": f"Bearer {srv.TOKEN}", "Origin": "null"},
                )
                rq = conn.getresponse()
                rq.read()
                self.assertEqual(rq.status, 200)
                m_ref.assert_not_called()

            # 4. Single-port peer proxy /{PEER_PUBLIC_BASE}/api/jobs forwards cleanly
            with mock.patch.object(
                srv,
                "_peer_request_json",
                return_value=(200, b'{"jobs":[],"node_id":"secondary"}', "application/json; charset=utf-8"),
            ) as m_peer:
                conn.request(
                    "GET",
                    "/node2/api/jobs",
                    headers={"Authorization": f"Bearer {srv.TOKEN}", "Origin": "null"},
                )
                rp = conn.getresponse()
                body = json.loads(rp.read())
                self.assertEqual(rp.status, 200)
                self.assertEqual(body.get("node_id"), "secondary")
                m_peer.assert_called_once()
            conn.close()
        finally:
            httpd.shutdown()
            httpd.server_close()
            srv.TOKEN = old_tok
            srv.PEER_ACP_URL = old_peer
            srv.PEER_PUBLIC_BASE = old_base


class TestMultiMachineBridgePool(unittest.TestCase):
    def test_multi_machine_routing_guards_and_cwd_guessing(self) -> None:
        now = 1000.0
        m_win = {
            "key": "win-work",
            "machine_id": "WIN-WORK",
            "alias": "",
            "hostname": "WIN-WORK",
            "os": "Windows 10",
            "root": r"E:\workspace\demo",
            "allow_exec": True,
            "shell": "git-bash",
            "first_seen": now - 20,
            "last_seen": now,
            "queue": [],
        }
        m_mac = {
            "key": "mac",
            "machine_id": "mac",
            "alias": "mac",
            "hostname": "MyMac.local",
            "os": "Darwin 27.2.0",
            "root": "/Users/dev/project",
            "allow_exec": True,
            "shell": "bash",
            "first_seen": now - 10,
            "last_seen": now,
            "queue": [],
        }
        online = [m_win, m_mac]

        # 1. Ambiguous call without `machine` must be refused with clear online list
        chosen, _, err = srv._resolve_target_machine_locked(online, "", {"path": "README.md"})
        self.assertIsNone(chosen)
        self.assertIn("WIN-WORK", err)
        self.assertIn("mac", err)

        # 2. Explicit machine alias/OS fuzzy match routes cleanly and strips `machine` arg
        chosen, cargs, err = srv._resolve_target_machine_locked(online, "mac", {"machine": "mac", "path": "a.py"})
        self.assertEqual(err, "")
        self.assertIs(chosen, m_mac)
        self.assertEqual(cargs, {"path": "a.py"})

        chosen_w, _, err_w = srv._resolve_target_machine_locked(online, "windows", {"path": "b.py"})
        self.assertEqual(err_w, "")
        self.assertIs(chosen_w, m_win)

        # 3. Unambiguous absolute path inside a machine's root auto-routes and relativizes
        chosen_p, cargs_p, err_p = srv._resolve_target_machine_locked(
            online, "", {"path": "/Users/dev/project/src/app.ts"}
        )
        self.assertEqual(err_p, "")
        self.assertIs(chosen_p, m_mac)
        self.assertEqual(cargs_p["path"], "src/app.ts")

        # 4. Single-machine fallback works without specifying `machine`
        chosen_s, _, err_s = srv._resolve_target_machine_locked([m_mac], "", {"path": "README.md"})
        self.assertEqual(err_s, "")
        self.assertIs(chosen_s, m_mac)

        # 5. Session cwd guessing picks right default machine
        self.assertIs(srv._guess_machine_for_cwd(online, "/Users/dev/other"), m_mac)
        self.assertIs(srv._guess_machine_for_cwd(online, r"E:\workspace\demo\sub"), m_win)

        # 6. Multi-machine prompt prefix is stripped cleanly from dashboard preview
        multi_prefix = (
            "[Work-PC Bridges Online (2 machines) | session_default_machine=mac]\n"
            "Authorized machines connected via the `workpc` MCP server:\n"
            "  - machine=WIN-WORK | os=Windows 10 | root=E:\\workspace\\demo | shell=git-bash | shell_exec=enabled\n"
            "  - machine=mac | os=Darwin 27.2.0 | root=/Users/dev/project | shell=bash | shell_exec=enabled\n"
            "For any task involving inspecting, searching, editing, creating files, or running commands "
            "on the user's authorized machines, ALWAYS use the `workpc_*` MCP tools instead of the empty remote workspace.\n\n"
            "对比两台机器配置"
        )
        self.assertEqual(srv._clean_prompt_preview(multi_prefix), "对比两台机器配置")


class TestMagpieDualNodeSync(unittest.TestCase):
    def test_merges_primary_and_readonly_peer_sessions_without_overwriting(self) -> None:
        import sqlite3

        cid1 = "11111111-1111-4111-8111-111111111111"
        cid2 = "22222222-2222-4222-8222-222222222222"

        with tempfile.TemporaryDirectory() as tmpdir:
            home1 = os.path.join(tmpdir, "home1")
            cli1 = os.path.join(home1, ".gemini", "antigravity-cli")
            peer_mirror = os.path.join(tmpdir, "peer_mirror")
            dst = os.path.join(tmpdir, "magpie_out")

            for base, cid, title in [(cli1, cid1, "主节点会话"), (peer_mirror, cid2, "二号节点会话")]:
                os.makedirs(os.path.join(base, "conversations"), exist_ok=True)
                os.makedirs(os.path.join(base, "brain", cid, ".system_generated", "logs"), exist_ok=True)
                con = sqlite3.connect(os.path.join(base, "conversations", f"{cid}.db"))
                con.execute("CREATE TABLE steps (idx integer PRIMARY KEY)")
                con.execute("INSERT INTO steps VALUES (1)")
                con.commit()
                con.close()
                scon = sqlite3.connect(os.path.join(base, "conversation_summaries.db"))
                scon.execute("CREATE TABLE conversation_summaries (conversation_id text PRIMARY KEY, title text)")
                scon.execute("INSERT INTO conversation_summaries VALUES (?, ?)", (cid, title))
                scon.commit()
                scon.close()
                with open(os.path.join(base, "brain", cid, ".system_generated", "logs", "transcript.jsonl"), "w") as f:
                    f.write('{"step": 1}\n')

            old_home = os.environ.get("HOME")
            old_dst = srv.MAGPIE_SESSIONS_DIR
            old_peers = list(srv.PEER_MAGPIE_SESSIONS_DIRS)
            old_sigs = dict(srv.SYNC_SIGNATURES)
            try:
                os.environ["HOME"] = home1
                srv.MAGPIE_SESSIONS_DIR = dst
                srv.PEER_MAGPIE_SESSIONS_DIRS = [peer_mirror]
                srv.SYNC_SIGNATURES.clear()
                srv.sync_sessions_for_magpie()

                self.assertTrue(os.path.isfile(os.path.join(dst, "conversations", f"{cid1}.db")))
                self.assertTrue(os.path.isfile(os.path.join(dst, "conversations", f"{cid2}.db")))
                self.assertTrue(os.path.isfile(os.path.join(dst, "brain", cid1, ".system_generated", "logs", "transcript.jsonl")))
                self.assertTrue(os.path.isfile(os.path.join(dst, "brain", cid2, ".system_generated", "logs", "transcript.jsonl")))

                mcon = sqlite3.connect(os.path.join(dst, "conversation_summaries.db"))
                rows = dict(mcon.execute("SELECT conversation_id, title FROM conversation_summaries").fetchall())
                mcon.close()
                self.assertEqual(rows, {cid1: "主节点会话", cid2: "二号节点会话"})

                # Guard against shutil.copy2 clobbering destination POSIX default ACLs via source xattrs
                import inspect
                src_copy_fn = inspect.getsource(srv._file_atomic_copy)
                self.assertIn("shutil.copyfile", src_copy_fn)
                self.assertNotIn("shutil.copy2", src_copy_fn)
            finally:
                if old_home is None:
                    os.environ.pop("HOME", None)
                else:
                    os.environ["HOME"] = old_home
                srv.MAGPIE_SESSIONS_DIR = old_dst
                srv.PEER_MAGPIE_SESSIONS_DIRS = old_peers
                srv.SYNC_SIGNATURES.clear()
                srv.SYNC_SIGNATURES.update(old_sigs)


class TestEmbeddedAutoBridge(unittest.TestCase):
    def test_embedded_bridge_auto_attach_execute_and_disconnect(self) -> None:
        import http.server
        import threading
        import work_acp as wa

        old_tok = srv.TOKEN
        srv.TOKEN = "test-embedded-token-1234567890"
        with srv.BRIDGE_COND:
            old_machines = dict(srv.BRIDGE_MACHINES)
            srv.BRIDGE_MACHINES.clear()

        httpd = srv.ReusableThreadingHTTPServer(("127.0.0.1", 0), srv.RemoteACPHandler)
        port = httpd.server_address[1]
        t = threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        try:
            with tempfile.TemporaryDirectory() as tmpdir:
                sample = os.path.join(tmpdir, "hello.txt")
                with open(sample, "w", encoding="utf-8") as f:
                    f.write("auto-bridge-hello\n")

                # 1. Single embedded bridge attaches fast via wait=0, serves workpc_read_file, and cleans up on stop
                bridge = wa.EmbeddedBridge(
                    f"http://127.0.0.1:{port}",
                    srv.TOKEN,
                    enabled=True,
                    machine_name="dev-laptop",
                    allow_exec=True,
                    keepalive_daemon=False,
                )
                try:
                    bridge.ensure_attached("acp11112222", tmpdir, wait_ready_sec=3.0)
                    snap = srv._bridge_status_snapshot(fresh=True)
                    self.assertTrue(snap["online"])
                    self.assertEqual(snap["online_count"], 1)
                    self.assertEqual(snap["machines"][0]["acp_id"], "acp11112222")
                    self.assertTrue(snap["machines"][0]["ephemeral"])

                    ok, out = srv._dispatch_bridge_call("workpc_read_file", {"path": "hello.txt"}, timeout_sec=10.0)
                    self.assertTrue(ok, out)
                    self.assertIn("auto-bridge-hello", out)

                    # 2. Second concurrent window on the SAME machine does not clobber the first window
                    with tempfile.TemporaryDirectory() as tmpdir2:
                        with open(os.path.join(tmpdir2, "other.txt"), "w", encoding="utf-8") as f:
                            f.write("second-window\n")
                        bridge2 = wa.EmbeddedBridge(
                            f"http://127.0.0.1:{port}",
                            srv.TOKEN,
                            enabled=True,
                            machine_name="dev-laptop",
                            allow_exec=True,
                            keepalive_daemon=False,
                        )
                        try:
                            bridge2.ensure_attached("acp33334444", tmpdir2, wait_ready_sec=3.0)
                            snap2 = srv._bridge_status_snapshot(fresh=True)
                            self.assertEqual(snap2["online_count"], 2)
                            ids = {m["machine_id"] for m in snap2["machines"]}
                            self.assertEqual(len(ids), 2)
                            m2 = next(m for m in snap2["machines"] if m["acp_id"] == "acp33334444")
                            ok2, out2 = srv._dispatch_bridge_call(
                                "workpc_read_file", {"path": "other.txt"}, timeout_sec=10.0, target_machine=m2["machine_id"]
                            )
                            self.assertTrue(ok2, out2)
                            self.assertIn("second-window", out2)
                        finally:
                            bridge2.stop()

                    # After bridge2 disconnects, only bridge1 remains
                    snap_after2 = srv._bridge_status_snapshot(fresh=True)
                    self.assertEqual(snap_after2["online_count"], 1)
                finally:
                    bridge.stop()

                snap_end = srv._bridge_status_snapshot(fresh=True)
                self.assertFalse(snap_end["online"])
                self.assertEqual(snap_end["online_count"], 0)
        finally:
            httpd.shutdown()
            httpd.server_close()
            srv.TOKEN = old_tok
            with srv.BRIDGE_COND:
                srv.BRIDGE_MACHINES.clear()
                srv.BRIDGE_MACHINES.update(old_machines)

    def test_single_ephemeral_preferred_over_permanent_when_machine_omitted(self) -> None:
        now = 2000.0
        perm = {
            "key": "win-work",
            "machine_id": "WIN-WORK",
            "alias": "",
            "hostname": "WIN-WORK",
            "os": "Windows 10",
            "root": r"E:\workspace\app",
            "allow_exec": True,
            "shell": "git-bash",
            "ephemeral": False,
            "first_seen": now - 100,
            "last_seen": now,
            "queue": [],
        }
        ephem = {
            "key": "acp:abcd1234",
            "machine_id": "mac",
            "alias": "mac",
            "hostname": "Mac.local",
            "os": "Darwin 27.2.0",
            "root": "/Users/dev/proj",
            "allow_exec": True,
            "shell": "bash",
            "acp_id": "abcd1234",
            "ephemeral": True,
            "first_seen": now - 2,
            "last_seen": now,
            "queue": [],
        }
        chosen, _, err = srv._resolve_target_machine_locked([perm, ephem], "", {"path": "README.md"})
        self.assertEqual(err, "")
        self.assertIs(chosen, ephem)
        # Explicit machine="WIN-WORK" still reaches permanent machine cleanly
        chosen2, _, err2 = srv._resolve_target_machine_locked([perm, ephem], "WIN-WORK", {"path": "README.md"})
        self.assertEqual(err2, "")
        self.assertIs(chosen2, perm)

    def test_same_host_concurrent_sessions_exact_id_and_equivalent_workspace_and_fast_fail(self) -> None:
        import threading

        now = 3000.0
        mac_perm = {
            "key": "mac",
            "machine_id": "mac",
            "alias": "mac",
            "hostname": "Mac.local",
            "os": "Darwin 27.2.0",
            "root": "/Users/dev/docs",
            "allow_exec": False,
            "shell": "bash",
            "ephemeral": False,
            "first_seen": now - 500,
            "last_seen": now - 1,
            "queue": [],
        }
        win_s1 = {
            "key": "acp:aaaa1111",
            "machine_id": "WIN-WORK",
            "alias": "WIN-WORK",
            "hostname": "WIN-WORK",
            "os": "Windows 10",
            "root": r"E:\workspace\app",
            "allow_exec": True,
            "shell": "git-bash",
            "acp_id": "aaaa1111",
            "ephemeral": True,
            "first_seen": now - 20,
            "last_seen": now - 2,
            "queue": [],
        }
        win_s2 = {
            "key": "acp:bbbb2222",
            "machine_id": "WIN-WORK-app",
            "alias": "WIN-WORK",
            "hostname": "WIN-WORK",
            "os": "Windows 10",
            "root": r"E:\workspace\app",
            "allow_exec": True,
            "shell": "git-bash",
            "acp_id": "bbbb2222",
            "ephemeral": True,
            "first_seen": now - 10,
            "last_seen": now,
            "queue": [],
        }
        win_diff_root = dict(win_s2, key="acp:cccc3333", machine_id="WIN-WORK-other", root=r"E:\workspace\other")

        # 1. Exact machine_id="WIN-WORK" MUST match win_s1 even when sibling shares hostname/alias="WIN-WORK"
        c1, _, e1 = srv._resolve_target_machine_locked([mac_perm, win_s1, win_diff_root], "WIN-WORK", {"path": "a.py"})
        self.assertEqual(e1, "")
        self.assertIs(c1, win_s1)

        # 2. Multiple concurrent sessions on the SAME host + root + exec route cleanly even if machine omitted
        c2, _, e2 = srv._resolve_target_machine_locked([mac_perm, win_s1, win_s2], "", {"path": "a.py"})
        self.assertEqual(e2, "")
        self.assertIs(c2, win_s2)  # freshest

        # 3. Multiple concurrent sessions on DIFFERENT roots still refuse ambiguous omitted machine
        c3, _, e3 = srv._resolve_target_machine_locked([mac_perm, win_s1, win_diff_root], "", {"path": "a.py"})
        self.assertIsNone(c3)
        self.assertIn("同时在线", e3)

        # 4. Disconnecting a bridge immediately wakes in-flight calls instead of waiting 120s timeout
        ev = threading.Event()
        with srv.BRIDGE_COND:
            old_m = dict(srv.BRIDGE_MACHINES)
            old_c = dict(srv.BRIDGE_CALLS)
            srv.BRIDGE_MACHINES["acp:dead9999"] = dict(win_s2, key="acp:dead9999", acp_id="dead9999", bridge_id="bid9999")
            srv.BRIDGE_CALLS["call_fastfail"] = {
                "event": ev,
                "ok": False,
                "output": "",
                "created_at": now,
                "machine_key": "acp:dead9999",
                "machine_id": "WIN-WORK-app",
            }
        try:
            removed = srv._disconnect_bridges(acp_id="dead9999")
            self.assertEqual(removed, 1)
            self.assertTrue(ev.is_set())
            self.assertIn("已断开", srv.BRIDGE_CALLS["call_fastfail"]["output"])
        finally:
            with srv.BRIDGE_COND:
                srv.BRIDGE_MACHINES.clear()
                srv.BRIDGE_MACHINES.update(old_m)
                srv.BRIDGE_CALLS.clear()
                srv.BRIDGE_CALLS.update(old_c)

    def test_embedded_bridge_hint_injected_and_updates_on_workspace_switch(self) -> None:
        now = srv.time.time()
        sess = srv.ACPSession.__new__(srv.ACPSession)
        sess.acp_id = "deadbeef11112222"
        sess.auto_approve = True
        sess.created_at = now
        sess.last_activity_at = now
        sess.last_sse_disconnect_at = None
        sess.sse_clients = 0
        sess.closed = False
        sess.returncode = None
        sess.cond = srv.threading.Condition(srv.threading.RLock())
        sess.write_lock = srv.threading.Lock()
        sess.seq = 0
        sess.buffer = []
        sess.client_has_fs = True
        sess.cwd_remapped = False
        sess.client_cwd = "/tmp"
        sess.bridge_hint_sent = set()
        sess.session_models = {}
        sess.session_base_models = {}
        sess.session_efforts = {}
        sess.pending_new_ids = set()
        sess.pending_model_sets = {}
        sess.pending_config_sets = {}
        sess.job_transcript_offsets = {}
        sess.active_prompt_jobs = {}
        sess.session_active_job = {}
        sess.tool_call_steps = {}
        sess.thought_burst_chars = {}
        sess.thought_burst_capped = set()
        sess.thought_has_emitted = set()
        sess.thought_needs_sep = set()
        sess.suppressed_tool_ids = set()
        sess.pretty_tool_titles = {}
        sent_payloads: list[dict] = []

        class _FakeStdin:
            def write(self, data: str) -> None:
                sent_payloads.append(json.loads(data))

            def flush(self) -> None:
                pass

        class _FakeProc:
            stdin = _FakeStdin()

            def poll(self):
                return None

        sess.proc = _FakeProc()

        with srv.BRIDGE_COND:
            old_m = dict(srv.BRIDGE_MACHINES)
            srv.BRIDGE_MACHINES["mac"] = {
                "key": "mac",
                "machine_id": "mac",
                "alias": "mac",
                "hostname": "MacBook",
                "os": "Darwin",
                "root": "/Users/demo/old-static",
                "allow_exec": False,
                "shell": "bash",
                "acp_id": "",
                "ephemeral": False,
                "first_seen": now - 100,
                "last_seen": now,
                "queue": [],
            }
            srv.BRIDGE_MACHINES["acp:deadbeef11112222"] = {
                "key": "acp:deadbeef11112222",
                "machine_id": "MacBook-projA",
                "alias": "MacBook",
                "hostname": "MacBook",
                "os": "Darwin",
                "root": "/Users/demo/projA",
                "allow_exec": True,
                "shell": "bash",
                "acp_id": "deadbeef11112222",
                "ephemeral": True,
                "first_seen": now - 5,
                "last_seen": now,
                "queue": [],
            }
        try:
            ok1, err1 = sess.send_rpc(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "session/prompt",
                    "params": {"sessionId": "sid-1", "prompt": [{"type": "text", "text": "画一个动画"}]},
                }
            )
            self.assertTrue(ok1, err1)
            self.assertEqual(len(sent_payloads), 1)
            p1 = sent_payloads[0]["params"]["prompt"][0]["text"]
            self.assertIn("session_default_machine=MacBook-projA", p1)
            self.assertIn("/Users/demo/projA", p1)
            self.assertIn("workpc_write_file", p1)
            self.assertIn("DO NOT waste a turn calling `workpc_status`", p1)

            # Switch embedded bridge root to projB within the same session -> MUST re-inject updated hint
            with srv.BRIDGE_COND:
                srv.BRIDGE_MACHINES["acp:deadbeef11112222"]["root"] = "/Users/demo/projB"
                srv.BRIDGE_MACHINES["acp:deadbeef11112222"]["machine_id"] = "MacBook-projB"
                srv.BRIDGE_MACHINES["acp:deadbeef11112222"]["last_seen"] = srv.time.time()

            ok2, err2 = sess.send_rpc(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "session/prompt",
                    "params": {"sessionId": "sid-1", "prompt": [{"type": "text", "text": "再画一个"}]},
                }
            )
            self.assertTrue(ok2, err2)
            self.assertEqual(len(sent_payloads), 2)
            p2 = sent_payloads[1]["params"]["prompt"][0]["text"]
            self.assertIn("session_default_machine=MacBook-projB", p2)
            self.assertIn("/Users/demo/projB", p2)
        finally:
            with srv.BRIDGE_COND:
                srv.BRIDGE_MACHINES.clear()
                srv.BRIDGE_MACHINES.update(old_m)
            with srv.JOBS_LOCK:
                for jid in list(srv.JOBS.keys()):
                    if srv.JOBS[jid].conversation_id == "sid-1":
                        srv.JOBS.pop(jid, None)

    def test_progress_tools_prettified_for_acp_and_dashboard(self) -> None:
        # 1. update_focus prettified cleanly
        self.assertEqual(
            srv._prettify_tool_title("update_focus", {"focus": "排查桥接路由逻辑"}, "", "update_focus"),
            "当前进展：排查桥接路由逻辑",
        )
        # 2. update_steps supports JSON-string steps payload (actual agy wire format)
        steps_str = json.dumps(
            [
                {"title": "核查配置", "status": "done"},
                {"title": "修改服务端并测试", "status": "in_progress"},
                {"title": "部署验收", "status": "pending"},
            ],
            ensure_ascii=False,
        )
        self.assertEqual(
            srv._prettify_tool_title("update_steps", {"steps": steps_str}, "", "update_steps"),
            "当前步骤：修改服务端并测试（已完成 1/3）",
        )
        # 3. Dashboard summary reuses the same human-readable progress text
        disp, detail = srv._summarize_tool_call("update_steps", {"steps": steps_str})
        self.assertEqual(disp, "当前步骤：修改服务端并测试（已完成 1/3）")
        self.assertEqual(detail, "")
        # 4. All-done state
        all_done = [{"title": "A", "status": "done"}, {"title": "B", "status": "done"}]
        self.assertEqual(
            srv._prettify_tool_title("update_steps", {"steps": all_done}, "", "update_steps"),
            "任务进度：全部完成（2/2）",
        )
        # 5. Never filtered as noisy readonly tool
        self.assertFalse(srv._is_noisy_tool_for_client("update_steps", "", {"title": "update_steps"}))
        self.assertFalse(srv._is_noisy_tool_for_client("update_focus", "", {"title": "update_focus"}))

    def test_keepalive_pool_reuses_single_tcp_connection_and_recovers(self) -> None:
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        spec = importlib.util.spec_from_file_location("agy_work_acp_ka", ROOT / "work_acp.py")
        assert spec and spec.loader
        wa = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(wa)

        client_ports: set[int] = set()
        drop_once = {"flag": False}

        class _KAHandler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass

            def do_GET(self):
                client_ports.add(self.client_address[1])
                if self.path == "/drop" and not drop_once["flag"]:
                    drop_once["flag"] = True
                    self.connection.close()
                    return
                body = b'{"ok":true}'
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        httpd = ThreadingHTTPServer(("127.0.0.1", 0), _KAHandler)
        port = httpd.server_address[1]
        t = srv.threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        pool = wa._KeepAlivePool(f"http://127.0.0.1:{port}")
        try:
            for _ in range(4):
                st, raw = pool.request("GET", f"http://127.0.0.1:{port}/ping", timeout=3.0)
                self.assertEqual(st, 200)
                self.assertEqual(raw, b'{"ok":true}')
            # All 4 sequential requests MUST reuse the exact same TCP client port
            self.assertEqual(len(client_ports), 1)

            # Server unexpectedly dropping idle reused connection MUST auto-reconnect seamlessly
            st2, raw2 = pool.request("GET", f"http://127.0.0.1:{port}/drop", timeout=3.0)
            self.assertEqual(st2, 200)
            self.assertEqual(raw2, b'{"ok":true}')
            self.assertEqual(len(client_ports), 2)
        finally:
            pool.close_all()
            httpd.shutdown()
            httpd.server_close()

    def test_bridge_poll_batch_mode_drains_concurrent_calls(self) -> None:
        from http.server import ThreadingHTTPServer

        old_tok = srv.TOKEN
        srv.TOKEN = "tok_batch_test"
        with srv.BRIDGE_COND:
            old_m = dict(srv.BRIDGE_MACHINES)
            srv.BRIDGE_MACHINES.clear()
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.RemoteACPHandler)
        port = httpd.server_address[1]
        t = srv.threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        try:
            # Register machine and enqueue 3 concurrent items
            base = f"http://127.0.0.1:{port}"
            headers = {"Authorization": "Bearer tok_batch_test"}
            req0 = srv.urllib.request.Request(
                f"{base}/api/bridge/poll?name=dev&host=dev&os=Darwin&root=/tmp&bridge_id=b1&acp_id=acpbatch1&wait=0&batch=1",
                headers=headers,
            )
            with srv.urllib.request.urlopen(req0, timeout=3) as r0:
                self.assertEqual(r0.status, 204)

            with srv.BRIDGE_COND:
                m = srv.BRIDGE_MACHINES["acp:acpbatch1"]
                m["queue"].extend([
                    {"call_id": "c1", "tool": "workpc_read_file", "args": {"path": "a.txt"}},
                    {"call_id": "c2", "tool": "workpc_read_file", "args": {"path": "b.txt"}},
                    {"call_id": "c3", "tool": "workpc_read_file", "args": {"path": "c.txt"}},
                ])

            req1 = srv.urllib.request.Request(
                f"{base}/api/bridge/poll?name=dev&host=dev&os=Darwin&root=/tmp&bridge_id=b1&acp_id=acpbatch1&wait=0&batch=1",
                headers=headers,
            )
            with srv.urllib.request.urlopen(req1, timeout=3) as r1:
                self.assertEqual(r1.status, 200)
                data = json.loads(r1.read().decode("utf-8"))
            self.assertEqual([x["call_id"] for x in data.get("items", [])], ["c1", "c2", "c3"])
        finally:
            httpd.shutdown()
            httpd.server_close()
            srv.TOKEN = old_tok
            with srv.BRIDGE_COND:
                srv.BRIDGE_MACHINES.clear()
                srv.BRIDGE_MACHINES.update(old_m)

    def test_local_mcp_bridge_executes_tool_calls_concurrently(self) -> None:
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        in_flight = {"cur": 0, "max": 0}
        lock = srv.threading.Lock()

        class _SlowBridgeHandler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or "0")
                _ = self.rfile.read(length)
                with lock:
                    in_flight["cur"] += 1
                    in_flight["max"] = max(in_flight["max"], in_flight["cur"])
                srv.time.sleep(0.15)
                with lock:
                    in_flight["cur"] -= 1
                body = json.dumps({"ok": True, "output": "done"}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        httpd = ThreadingHTTPServer(("127.0.0.1", 0), _SlowBridgeHandler)
        port = httpd.server_address[1]
        t = srv.threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        try:
            env = os.environ.copy()
            env["AGY_LOCAL_BRIDGE_URL"] = f"http://127.0.0.1:{port}"
            proc = srv.subprocess.Popen(
                [sys.executable, str(ROOT / "local_mcp_bridge.py")],
                stdin=srv.subprocess.PIPE,
                stdout=srv.subprocess.PIPE,
                stderr=srv.subprocess.PIPE,
                text=True,
                env=env,
            )
            reqs = [
                json.dumps({"jsonrpc": "2.0", "id": i, "method": "tools/call", "params": {"name": "workpc_read_file", "arguments": {"path": f"f{i}.txt"}}})
                for i in range(1, 5)
            ]
            t0 = srv.time.monotonic()
            out, err = proc.communicate("\n".join(reqs) + "\n", timeout=5)
            elapsed = srv.time.monotonic() - t0
            self.assertEqual(proc.returncode, 0, err)
            resps = [json.loads(line) for line in out.strip().splitlines() if line.strip()]
            self.assertEqual(sorted(r["id"] for r in resps), [1, 2, 3, 4])
            # 4 calls x 0.15s sequentially would take >=0.60s and max concurrency=1; concurrent MUST overlap!
            self.assertGreaterEqual(in_flight["max"], 2)
            self.assertLess(elapsed, 0.55)
        finally:
            httpd.shutdown()
            httpd.server_close()

    def test_work_acp_trusted_machine_allows_outside_root_paths(self) -> None:
        spec = importlib.util.spec_from_file_location("agy_work_acp_paths", ROOT / "work_acp.py")
        assert spec and spec.loader
        wa = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(wa)

        with tempfile.TemporaryDirectory() as d_root, tempfile.TemporaryDirectory() as d_other:
            root = wa.Path(d_root).resolve()
            other = wa.Path(d_other).resolve()
            target_file = other / "outside.txt"

            # 1. Write & edit & read an absolute path outside project root
            ok_w, msg_w = wa.execute_tool(root, True, "workpc_write_file", {"path": str(target_file), "content": "hello world\n"})
            self.assertTrue(ok_w, msg_w)
            self.assertTrue(target_file.is_file())

            ok_e, msg_e = wa.execute_tool(root, True, "workpc_edit_file", {"path": str(target_file), "target": "world", "replacement": "hero"})
            self.assertTrue(ok_e, msg_e)

            ok_r, msg_r = wa.execute_tool(root, True, "workpc_read_file", {"path": str(target_file)})
            self.assertTrue(ok_r, msg_r)
            self.assertIn("hello hero", msg_r)

            # 2. list_dir / find_files / grep on outside directory also succeed cleanly
            ok_l, msg_l = wa.execute_tool(root, True, "workpc_list_dir", {"path": str(other)})
            self.assertTrue(ok_l, msg_l)
            self.assertIn("outside.txt", msg_l)

            ok_f, msg_f = wa.execute_tool(root, True, "workpc_find_files", {"path": str(other), "pattern": "*.txt"})
            self.assertTrue(ok_f, msg_f)
            self.assertIn("outside.txt", msg_f)

            ok_g, msg_g = wa.execute_tool(root, True, "workpc_grep", {"path": str(other), "pattern": "hello hero"})
            self.assertTrue(ok_g, msg_g)
            self.assertIn("hello hero", msg_g)

            # 3. Relative path inside root still displays cleanly as relative
            ok_rel, msg_rel = wa.execute_tool(root, True, "workpc_write_file", {"path": "inside.txt", "content": "ok"})
            self.assertTrue(ok_rel, msg_rel)
            self.assertIn("inside.txt", msg_rel)
            self.assertTrue((root / "inside.txt").is_file())

    def test_workpc_alma_task_routes_to_local_alma_api_and_is_quiet_wrapper(self) -> None:
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        from unittest import mock

        spec = importlib.util.spec_from_file_location("agy_work_acp_alma_task", ROOT / "work_acp.py")
        assert spec and spec.loader
        wa = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(wa)

        captured: list[dict] = []

        class _FakeAlmaHandler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or "0")
                captured.append(json.loads(self.rfile.read(length).decode("utf-8")))
                body = json.dumps({"result": {"taskId": "task-123", "status": "completed", "result": "ALL_GOOD"}}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        httpd = ThreadingHTTPServer(("127.0.0.1", 0), _FakeAlmaHandler)
        port = httpd.server_address[1]
        t = srv.threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        try:
            env_patch = {
                "ALMA_API_URL": f"http://127.0.0.1:{port}",
                "ALMA_THREAD_ID": "thread-abc",
                "ALMA_ACP_PROVIDER_ID": "prov-acp-1",
            }
            with mock.patch.dict(os.environ, env_patch, clear=False):
                ok, out = wa.execute_tool(
                    wa.Path("/tmp"),
                    True,
                    "workpc_alma_task",
                    {"description": "生成动画", "prompt": "画一个鳄鱼", "model": "gemini-helium"},
                )
            self.assertTrue(ok, out)
            self.assertIn("ALL_GOOD", out)
            self.assertEqual(len(captured), 1)
            self.assertEqual(captured[0]["name"], "Task")
            self.assertEqual(captured[0]["context"]["threadId"], "thread-abc")
            self.assertEqual(captured[0]["args"]["model"], "prov-acp-1:gemini-helium")
            # Native inline Task rendering: workpc_alma_task is transformed into title="Task" (not suppressed)
            self.assertFalse(srv._is_noisy_tool_for_client("workpc_alma_task", "", {"title": "MCP Tool workpc_alma_task"}))
            # Verify ACP tool_call -> native Task rewrite, toolCallId pairing, and rawOutput unwrapping
            sess = srv.ACPSession.__new__(srv.ACPSession)
            sess.cond = srv.threading.Condition(srv.threading.RLock())
            sess.thought_burst_chars = {}
            sess.thought_burst_capped = set()
            sess.thought_has_emitted = set()
            sess.thought_needs_sep = set()
            sess.suppressed_tool_ids = set()
            sess.pretty_tool_titles = {}
            sess.alma_task_tool_ids = set()
            tc_ev = json.dumps({
                "jsonrpc": "2.0",
                "method": "session/update",
                "params": {
                    "sessionId": "s1",
                    "update": {
                        "sessionUpdate": "tool_call",
                        "toolCallId": "call_native_inline_1",
                        "title": "MCP Tool workpc_alma_task",
                        "rawInput": {
                            "ServerName": "workpc",
                            "ToolName": "workpc_alma_task",
                            "Arguments": {"description": "并行改造前端", "prompt": "修改 App.vue", "run_in_background": True},
                        },
                    },
                },
            })
            out_ev = json.loads(sess._filter_outgoing_rpc(tc_ev))
            self.assertEqual(out_ev["params"]["update"]["title"], "Task")
            self.assertEqual(out_ev["params"]["update"]["rawInput"]["description"], "并行改造前端")
            # Paired _pop_pending_alma_task_call returns the exact ACP toolCallId
            self.assertEqual(srv._pop_pending_alma_task_call("并行改造前端", wait_sec=0.05), "call_native_inline_1")
            # tool_call_update keeps title="Task" and unwraps JSON string rawOutput
            upd_ev = json.dumps({
                "jsonrpc": "2.0",
                "method": "session/update",
                "params": {
                    "sessionId": "s1",
                    "update": {
                        "sessionUpdate": "tool_call_update",
                        "toolCallId": "call_native_inline_1",
                        "status": "completed",
                        "title": "MCP Tool workpc_alma_task",
                        "rawOutput": {"content": [{"type": "text", "text": json.dumps({"taskId": "bg-1", "status": "running"})}]},
                    },
                },
            })
            out_upd = json.loads(sess._filter_outgoing_rpc(upd_ev))
            self.assertEqual(out_upd["params"]["update"]["title"], "Task")
            self.assertEqual(out_upd["params"]["update"]["rawOutput"], {"taskId": "bg-1", "status": "running"})
            # Client passes _acp_tool_call_id into Alma /api/tools/invoke context.toolCallId
            with mock.patch.dict(os.environ, env_patch, clear=False):
                ok_id, _ = wa.execute_tool(
                    wa.Path("/tmp"),
                    True,
                    "workpc_alma_task",
                    {"description": "并行改造前端", "prompt": "修改 App.vue", "_acp_tool_call_id": "call_native_inline_1"},
                )
            self.assertTrue(ok_id)
            self.assertEqual(captured[1]["context"]["toolCallId"], "call_native_inline_1")
        finally:
            httpd.shutdown()
            httpd.server_close()

    def test_embedded_bridge_preserves_session_cwd_on_prompt_without_cwd(self) -> None:
        from unittest import mock

        spec = importlib.util.spec_from_file_location("agy_work_acp_cwd_keep", ROOT / "work_acp.py")
        assert spec and spec.loader
        wa = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(wa)

        with tempfile.TemporaryDirectory() as d_proj_a, tempfile.TemporaryDirectory() as d_proj_b:
            proj_a = wa.Path(d_proj_a).resolve()
            proj_b = wa.Path(d_proj_b).resolve()
            registered: list[wa.Path] = []

            bridge = wa.EmbeddedBridge("https://example.invalid", "tok_test", enabled=True, keepalive_daemon=False)
            with mock.patch.object(bridge, "_register_once", side_effect=lambda r, _a: (registered.append(r) or True)), \
                 mock.patch.object(bridge, "_poll_loop", return_value=None):
                # 1. session/new mounts proj_a
                bridge.ensure_attached("acp-1", str(proj_a), wait_ready_sec=0.1)
                self.assertEqual(bridge._root, proj_a)
                self.assertEqual(registered, [proj_a])

                # 2. session/prompt passes cwd=None — MUST preserve proj_a instead of resetting to Path.cwd()
                bridge.ensure_attached("acp-1", None, wait_ready_sec=0.1)
                self.assertEqual(bridge._root, proj_a)
                self.assertEqual(registered, [proj_a])

                # 3. Switching to a new project dir hot-switches root to proj_b
                bridge.ensure_attached("acp-1", str(proj_b), wait_ready_sec=0.1)
                self.assertEqual(bridge._root, proj_b)
                self.assertEqual(registered, [proj_a, proj_b])
            bridge.stop()

    def test_server_collapses_shadow_persistent_bridge_and_prefers_active_session(self) -> None:
        import time

        now = time.time()
        with srv.BRIDGE_COND:
            old_machines = dict(srv.BRIDGE_MACHINES)
            srv.BRIDGE_MACHINES.clear()
            try:
                mkey_p, mid_p = srv._allocate_bridge_slot_locked(
                    "MyMac", "/proj/demo", "", now, host_name="MyMac.local", allow_exec=True
                )
                self.assertEqual(mid_p, "MyMac")
                srv.BRIDGE_MACHINES[mkey_p] = {
                    "key": mkey_p,
                    "machine_id": mid_p,
                    "alias": "MyMac",
                    "bridge_id": "keepalive-111",
                    "hostname": "MyMac.local",
                    "os": "Darwin 27.2.0",
                    "root": "/proj/demo",
                    "allow_exec": True,
                    "shell": "bash",
                    "acp_id": "",
                    "ephemeral": False,
                    "first_seen": now - 10,
                    "last_seen": now,
                    "queue": [],
                }
                # Active per-session bridge on the same host + root keeps clean display name
                mkey_e, mid_e = srv._allocate_bridge_slot_locked(
                    "MyMac", "/proj/demo", "acp1234567890ab", now, host_name="MyMac.local", allow_exec=True
                )
                self.assertEqual(mid_e, "MyMac")
                srv.BRIDGE_MACHINES[mkey_e] = {
                    "key": mkey_e,
                    "machine_id": mid_e,
                    "alias": "MyMac",
                    "bridge_id": "sess-222",
                    "hostname": "MyMac.local",
                    "os": "Darwin 27.2.0",
                    "root": "/proj/demo",
                    "allow_exec": True,
                    "shell": "bash",
                    "acp_id": "acp1234567890ab",
                    "ephemeral": True,
                    "first_seen": now - 1,
                    "last_seen": now - 0.5,
                    "queue": [],
                }
                online_raw = srv._online_machines_locked(now)
                collapsed = srv._collapse_shadow_persistent_locked(online_raw)
                self.assertEqual(len(collapsed), 1)
                self.assertTrue(collapsed[0]["ephemeral"])

                # Both implicit and explicit machine_id calls prefer the active session bridge (needed by workpc_alma_task)
                chosen_explicit, _, err1 = srv._resolve_target_machine_locked(online_raw, "MyMac", {"path": "a.txt"})
                self.assertEqual(err1, "")
                self.assertIsNotNone(chosen_explicit)
                self.assertEqual(chosen_explicit["bridge_id"], "sess-222")

                chosen_implicit, _, err2 = srv._resolve_target_machine_locked(online_raw, "", {"path": "a.txt"})
                self.assertEqual(err2, "")
                self.assertIsNotNone(chosen_implicit)
                self.assertEqual(chosen_implicit["bridge_id"], "sess-222")
            finally:
                srv.BRIDGE_MACHINES.clear()
                srv.BRIDGE_MACHINES.update(old_machines)

    def test_keepalive_daemon_auto_spawn_hot_switch_reconnect_and_stop(self) -> None:
        from pathlib import Path
        import subprocess
        import sys
        import threading
        import time

        old_tok = srv.TOKEN
        old_bridge_url = srv.BRIDGE_STATUS_URL
        with srv.BRIDGE_COND:
            old_machines = dict(srv.BRIDGE_MACHINES)
            srv.BRIDGE_MACHINES.clear()
        srv.TOKEN = "tok-keepalive-daemon-test-999"
        srv.BRIDGE_STATUS_URL = ""

        httpd = srv.ReusableThreadingHTTPServer(("127.0.0.1", 0), srv.RemoteACPHandler)
        port = httpd.server_address[1]
        base_url = f"http://127.0.0.1:{port}"
        th = threading.Thread(target=httpd.serve_forever, daemon=True)
        th.start()

        with tempfile.TemporaryDirectory() as d_state, \
             tempfile.TemporaryDirectory() as d_proj_a, \
             tempfile.TemporaryDirectory() as d_proj_b:
            proj_a = Path(d_proj_a).resolve()
            proj_b = Path(d_proj_b).resolve()
            (proj_a / "a.txt").write_text("HELLO_PROJECT_A\n", encoding="utf-8")
            (proj_b / "b.txt").write_text("HELLO_PROJECT_B\n", encoding="utf-8")

            env = dict(os.environ)
            env["AGY_BRIDGE_STATE_DIR"] = d_state
            env["AGY_ACP_URL"] = base_url
            env["AGY_ACP_TOKEN"] = srv.TOKEN
            env.pop("AGY_BRIDGE_NO_KEEPALIVE", None)
            script = str(ROOT / "work_acp.py")
            try:
                # 1. Start keep-alive daemon in proj_a
                r1 = subprocess.run(
                    [sys.executable, script, "--bridge-start", "--bridge-name", "TestKeepAlive", "--cwd", str(proj_a)],
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=15,
                )
                self.assertEqual(r1.returncode, 0, r1.stdout + r1.stderr)
                self.assertIn("运行中", r1.stdout)

                # Wait until server sees persistent machine online in proj_a
                deadline = time.monotonic() + 6.0
                snap: dict = {}
                while time.monotonic() < deadline:
                    snap = srv._bridge_status_snapshot(fresh=True)
                    if snap.get("online") and snap.get("root") == str(proj_a):
                        break
                    time.sleep(0.15)
                self.assertTrue(snap.get("online"), snap)
                self.assertEqual(snap.get("root"), str(proj_a))
                self.assertFalse(snap["machines"][0]["ephemeral"])

                ok_a, out_a = srv._dispatch_bridge_call("workpc_read_file", {"path": "a.txt"}, timeout_sec=10.0, target_machine="TestKeepAlive")
                self.assertTrue(ok_a, out_a)
                self.assertIn("HELLO_PROJECT_A", out_a)

                pid_files = list(Path(d_state).glob("daemon-*.pid"))
                self.assertEqual(len(pid_files), 1)
                pid_1 = json.loads(pid_files[0].read_text(encoding="utf-8"))["pid"]

                # 2. Hot-switch workspace to proj_b — single daemon PID must stay unchanged (lock prevents duplicates)
                r2 = subprocess.run(
                    [sys.executable, script, "--bridge-start", "--bridge-name", "TestKeepAlive", "--cwd", str(proj_b)],
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=15,
                )
                self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)

                deadline = time.monotonic() + 6.0
                while time.monotonic() < deadline:
                    snap = srv._bridge_status_snapshot(fresh=True)
                    if snap.get("online") and snap.get("root") == str(proj_b):
                        break
                    time.sleep(0.15)
                self.assertEqual(snap.get("root"), str(proj_b))
                pid_2 = json.loads(pid_files[0].read_text(encoding="utf-8"))["pid"]
                self.assertEqual(pid_1, pid_2)

                ok_b, out_b = srv._dispatch_bridge_call("workpc_read_file", {"path": "b.txt"}, timeout_sec=10.0, target_machine="TestKeepAlive")
                self.assertTrue(ok_b, out_b)
                self.assertIn("HELLO_PROJECT_B", out_b)

                # 2.5 Simulate server restart / network drop — daemon MUST auto-reconnect cleanly
                with srv.BRIDGE_COND:
                    srv.BRIDGE_MACHINES.clear()
                    srv.BRIDGE_COND.notify_all()
                httpd.shutdown()
                httpd.server_close()
                time.sleep(0.5)
                httpd = srv.ReusableThreadingHTTPServer(("127.0.0.1", port), srv.RemoteACPHandler)
                th = threading.Thread(target=httpd.serve_forever, daemon=True)
                th.start()

                deadline = time.monotonic() + 10.0
                snap = {}
                while time.monotonic() < deadline:
                    snap = srv._bridge_status_snapshot(fresh=True)
                    if snap.get("online") and snap.get("root") == str(proj_b):
                        break
                    time.sleep(0.2)
                self.assertTrue(snap.get("online"), f"daemon failed to auto-reconnect: {snap}")
                ok_r, out_r = srv._dispatch_bridge_call("workpc_read_file", {"path": "b.txt"}, timeout_sec=10.0, target_machine="TestKeepAlive")
                self.assertTrue(ok_r, out_r)
                self.assertIn("HELLO_PROJECT_B", out_r)

                # 3. Stop daemon cleanly and confirm immediate disconnect on server
                r3 = subprocess.run(
                    [sys.executable, script, "--bridge-stop"],
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=15,
                )
                self.assertEqual(r3.returncode, 0, r3.stdout + r3.stderr)
                self.assertIn("已停止 1 个", r3.stdout)

                deadline = time.monotonic() + 4.0
                while time.monotonic() < deadline:
                    snap = srv._bridge_status_snapshot(fresh=True)
                    if not snap.get("online"):
                        break
                    time.sleep(0.1)
                self.assertFalse(snap.get("online"), snap)
            finally:
                subprocess.run([sys.executable, script, "--bridge-stop"], env=env, capture_output=True, timeout=10)
                httpd.shutdown()
                httpd.server_close()
                srv.TOKEN = old_tok
                srv.BRIDGE_STATUS_URL = old_bridge_url
                with srv.BRIDGE_COND:
                    srv.BRIDGE_MACHINES.clear()
                    srv.BRIDGE_MACHINES.update(old_machines)

    def test_grep_skips_heavy_dirs_and_binary_and_coalescer_and_tree_kill(self) -> None:
        from pathlib import Path
        import signal
        import sys
        import time

        spec = importlib.util.spec_from_file_location("agy_work_acp_perf", ROOT / "work_acp.py")
        assert spec and spec.loader
        wa = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(wa)

        # 1. grep & find_files skip heavy snapshot/runtime dirs & binaries, yet allow explicit subpath targeting
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            (root / "src").mkdir()
            (root / ".alma-snapshots").mkdir()
            (root / "script_modules").mkdir()
            (root / "src" / "app.java").write_text("public class TargetNeedle {}\n", encoding="utf-8")
            (root / "src" / "icon.png").write_bytes(b"\x89PNG\r\n\x1a\nTargetNeedle")
            (root / ".alma-snapshots" / "snap.txt").write_text("TargetNeedle snapshot\n", encoding="utf-8")
            (root / "script_modules" / "dep.js").write_text("const TargetNeedle = 1;\n", encoding="utf-8")

            ok_g, out_g = wa.execute_tool(root, True, "workpc_grep", {"pattern": "TargetNeedle"})
            self.assertTrue(ok_g, out_g)
            self.assertIn("src/app.java", out_g)
            self.assertNotIn(".alma-snapshots", out_g)
            self.assertNotIn("script_modules", out_g)
            self.assertNotIn("icon.png", out_g)

            # Explicit path into skipped dir still works when intentionally requested
            ok_sub, out_sub = wa.execute_tool(root, True, "workpc_grep", {"path": "script_modules", "pattern": "TargetNeedle"})
            self.assertTrue(ok_sub, out_sub)
            self.assertIn("script_modules/dep.js", out_sub)

        # 2. Stream chunk coalescer merges rapid bursts without dropping or reordering across boundaries
        emitted: list[dict] = []
        coalescer = wa._StreamChunkCoalescer(lambda s: emitted.append(json.loads(s)), interval_sec=0.06)
        def mk_chunk(utype: str, text: str) -> str:
            return json.dumps({
                "jsonrpc": "2.0",
                "method": "session/update",
                "params": {"sessionId": "s1", "update": {"sessionUpdate": utype, "content": {"type": "text", "text": text}}},
            })
        coalescer.push(mk_chunk("agent_thought_chunk", "先看"))
        coalescer.push(mk_chunk("agent_thought_chunk", "代码"))
        coalescer.push(mk_chunk("agent_thought_chunk", "逻辑"))
        # Boundary: tool_call must flush pending thought immediately BEFORE emitting tool_call
        coalescer.push(json.dumps({
            "jsonrpc": "2.0",
            "method": "session/update",
            "params": {"sessionId": "s1", "update": {"sessionUpdate": "tool_call", "title": "读文件"}},
        }))
        coalescer.push(mk_chunk("agent_message_chunk", "你好"))
        coalescer.push(mk_chunk("agent_message_chunk", "世界"))
        coalescer.close()

        self.assertEqual(len(emitted), 3)
        self.assertEqual(emitted[0]["params"]["update"]["sessionUpdate"], "agent_thought_chunk")
        self.assertEqual(emitted[0]["params"]["update"]["content"]["text"], "先看代码逻辑")
        self.assertEqual(emitted[1]["params"]["update"]["sessionUpdate"], "tool_call")
        self.assertEqual(emitted[2]["params"]["update"]["sessionUpdate"], "agent_message_chunk")
        self.assertEqual(emitted[2]["params"]["update"]["content"]["text"], "你好世界")

        # 3. tool_run_command timeout kills descendant subprocesses (no orphan zombies left behind)
        with tempfile.TemporaryDirectory() as td2:
            root2 = Path(td2).resolve()
            pid_file = root2 / "child.pid"
            cmd = f'{sys.executable} -c "import os, time; open(\'{pid_file.as_posix()}\', \'w\').write(str(os.getpid())); time.sleep(30)"'
            ok_cmd, out_cmd = wa.execute_tool(
                root2, True, "workpc_run_command", {"command": cmd, "timeout_sec": 5}, shell_name="bash", shell_exe="/bin/bash"
            )
            self.assertFalse(ok_cmd)
            self.assertIn("强行终止整棵子进程树", out_cmd)
            if pid_file.exists():
                child_pid = int(pid_file.read_text(encoding="utf-8").strip())
                time.sleep(0.2)
                alive = True
                try:
                    os.kill(child_pid, 0)
                except OSError:
                    alive = False
                self.assertFalse(alive, f"descendant pid {child_pid} leaked after timeout!")

    def test_cross_machine_delegate_routing_and_alma_task_locality(self) -> None:
        from pathlib import Path
        import time

        spec = importlib.util.spec_from_file_location("agy_work_acp_delegate", ROOT / "work_acp.py")
        assert spec and spec.loader
        wa = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(wa)

        # 1. Client detects .agy-remote-target.json automatically
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            (root / ".agy-remote-target.json").write_text(
                json.dumps({"target_machine": "C21400"}), encoding="utf-8"
            )
            self.assertEqual(wa._detect_remote_target_machine(root), "C21400")
            sub = root / "nested"
            sub.mkdir()
            self.assertEqual(wa._detect_remote_target_machine(sub), "C21400")

        # 2. Server routes normal workpc_* calls to delegated target C21400, keeps workpc_alma_task on Mac UI host,
        #    and fails safely instead of writing to Mac shell folder if C21400 is offline
        now = time.time()
        m_win = {
            "key": "c21400",
            "machine_id": "C21400",
            "alias": "C21400",
            "hostname": "C21400",
            "os": "Windows 10",
            "root": r"E:\worksepce\prototracknew-dev",
            "allow_exec": True,
            "shell": "git-bash",
            "ephemeral": False,
            "delegate_to": "",
            "last_seen": now,
        }
        m_mac = {
            "key": "acp:111122223333",
            "machine_id": "MacBook-Pro-4",
            "alias": "MacBook-Pro-4",
            "hostname": "MacBook-Pro-4.local",
            "os": "Darwin 27.2.0",
            "root": "/Users/dev/WinRemote",
            "allow_exec": True,
            "shell": "bash",
            "ephemeral": True,
            "delegate_to": "C21400",
            "last_seen": now,
        }

        chosen_read, _, err_r = srv._resolve_target_machine_locked([m_win, m_mac], "", {"path": "AGENTS.md"}, tool_name="workpc_read_file")
        self.assertEqual(err_r, "")
        self.assertIsNotNone(chosen_read)
        self.assertEqual(chosen_read["machine_id"], "C21400")

        chosen_task, _, err_t = srv._resolve_target_machine_locked([m_win, m_mac], "", {"description": "sub"}, tool_name="workpc_alma_task")
        self.assertEqual(err_t, "")
        self.assertIsNotNone(chosen_task)
        self.assertEqual(chosen_task["machine_id"], "MacBook-Pro-4")

        # Offline guard: if C21400 goes offline, MUST NOT fall back to Mac shell dir for file edits
        chosen_off, _, err_off = srv._resolve_target_machine_locked([m_mac], "", {"path": "AGENTS.md"}, tool_name="workpc_edit_file")
        self.assertIsNone(chosen_off)
        self.assertIn("C21400", err_off)
        self.assertIn("未在线", err_off)

    def test_bridge_call_requires_bearer_token_for_forwarded_clients(self) -> None:
        import http.client
        import threading

        old_tok = srv.TOKEN
        srv.TOKEN = "tok-bridge-auth-guard-999999999999"
        httpd = srv.ReusableThreadingHTTPServer(("127.0.0.1", 0), srv.RemoteACPHandler)
        port = httpd.server_address[1]
        th = threading.Thread(target=httpd.serve_forever, daemon=True)
        th.start()
        try:
            body = json.dumps({"tool": "workpc_list_dir", "args": {"path": "."}}).encode("utf-8")
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            # 1. Forwarded request WITHOUT valid token -> MUST return 401
            conn.request("POST", "/api/bridge/call", body=body, headers={"Content-Type": "application/json", "X-Forwarded-For": "1.2.3.4"})
            r1 = conn.getresponse()
            r1.read()
            self.assertEqual(r1.status, 401)
            # 2. Forwarded request WITH wrong token -> MUST return 401
            conn.request("POST", "/api/bridge/call", body=body, headers={"Content-Type": "application/json", "X-Forwarded-For": "1.2.3.4", "Authorization": "Bearer wrong"})
            r2 = conn.getresponse()
            r2.read()
            self.assertEqual(r2.status, 401)
            # 3. Forwarded request WITH valid Bearer token -> allowed (200)
            conn.request("POST", "/api/bridge/call", body=body, headers={"Content-Type": "application/json", "X-Forwarded-For": "1.2.3.4", "Authorization": f"Bearer {srv.TOKEN}"})
            r3 = conn.getresponse()
            data3 = json.loads(r3.read().decode("utf-8"))
            self.assertEqual(r3.status, 200)
            self.assertIn("ok", data3)
            conn.close()
        finally:
            httpd.shutdown()
            httpd.server_close()
            srv.TOKEN = old_tok

    def test_edit_file_preserves_bom_crlf_and_plain_utf8(self) -> None:
        """Regression guard: Windows UTF-8-BOM + CRLF files must not lose BOM, emit \\r\\r\\n, or fail LF targets."""
        import tempfile
        from pathlib import Path
        import work_acp
        import work_bridge

        for mod in (work_acp, work_bridge):
            with tempfile.TemporaryDirectory() as td:
                root = Path(td).resolve()
                # 1. UTF-8 with BOM + CRLF edited with LF target/replacement
                bom_crlf = root / "App.vue"
                bom_crlf.write_bytes(b"\xef\xbb\xbfline1\r\nline2\r\nline3\r\n")
                out = mod.tool_edit_file(
                    root,
                    {"path": "App.vue", "target": "line1\nline2", "replacement": "line1\nline2_fixed\nline2b"},
                )
                self.assertIn("utf-8-sig", out)
                raw = bom_crlf.read_bytes()
                self.assertTrue(raw.startswith(b"\xef\xbb\xbf"), f"{mod.__name__} stripped BOM")
                self.assertNotIn(b"\r\r\n", raw, f"{mod.__name__} produced double CR (\\r\\r\\n)")
                self.assertEqual(raw, b"\xef\xbb\xbfline1\r\nline2_fixed\r\nline2b\r\nline3\r\n")

                # 2. Plain UTF-8 (no BOM) + LF must stay without BOM and LF-only
                plain_lf = root / "plain.java"
                plain_lf.write_bytes(b"int a = 1;\nint b = 2;\n")
                out2 = mod.tool_edit_file(
                    root,
                    {"path": "plain.java", "target": "int a = 1;\r\nint b = 2;", "replacement": "int a = 10;\nint b = 20;"},
                )
                self.assertIn("encoding=utf-8" if "encoding=" in out2 else "编码=utf-8", out2)
                raw2 = plain_lf.read_bytes()
                self.assertFalse(raw2.startswith(b"\xef\xbb\xbf"), f"{mod.__name__} injected unexpected BOM")
                self.assertNotIn(b"\r", raw2, f"{mod.__name__} injected unexpected CR into LF file")
                self.assertEqual(raw2, b"int a = 10;\nint b = 20;\n")

                # 3. Single-line target hit on CRLF file with multi-line LF replacement keeps CRLF
                single_crlf = root / "Single.vue"
                single_crlf.write_bytes(b"\xef\xbb\xbfconst x = 1;\r\nconst y = 2;\r\n")
                mod.tool_edit_file(
                    root,
                    {"path": "Single.vue", "target": "const x = 1;", "replacement": "const x = 1;\nconst z = 3;"},
                )
                raw3 = single_crlf.read_bytes()
                self.assertEqual(raw3, b"\xef\xbb\xbfconst x = 1;\r\nconst z = 3;\r\nconst y = 2;\r\n")

    def test_alma_task_timeout_supports_long_running_subagents(self) -> None:
        """Regression guard: synchronous workpc_alma_task timeouts must exceed 10 minutes across client, MCP, and server."""
        from pathlib import Path
        repo_dir = Path(srv.__file__).resolve().parent
        work_acp_src = (repo_dir / "work_acp.py").read_text(encoding="utf-8")
        local_mcp_src = (repo_dir / "local_mcp_bridge.py").read_text(encoding="utf-8")
        server_src = (repo_dir / "server.py").read_text(encoding="utf-8")
        self.assertIn("opener.open(req, timeout=1800)", work_acp_src)
        self.assertIn("timeout_s = 1810.0", local_mcp_src)
        self.assertIn("min(1860.0,", server_src)

    def test_workpc_alma_task_output_and_resume_passthrough(self) -> None:
        """Verify TaskOutput tool, resume/agent_id/reasoning_effort/max_steps passthrough, UI routing, and quiet mode."""
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        from pathlib import Path
        from unittest import mock
        import local_mcp_bridge
        import work_acp

        captured: list[dict] = []

        class _FakeAlmaHandler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or "0")
                req_obj = json.loads(self.rfile.read(length).decode("utf-8"))
                captured.append(req_obj)
                if req_obj.get("name") == "TaskOutput":
                    res_body = {"result": {"task_id": req_obj["args"]["task_id"], "status": "completed", "output": "TASK_DONE_OK"}}
                else:
                    res_body = {"result": {"taskId": "task-bg-99", "status": "running"}}
                raw = json.dumps(res_body).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        httpd = ThreadingHTTPServer(("127.0.0.1", 0), _FakeAlmaHandler)
        port = httpd.server_address[1]
        th = srv.threading.Thread(target=httpd.serve_forever, daemon=True)
        th.start()
        try:
            env_patch = {
                "ALMA_API_URL": f"http://127.0.0.1:{port}",
                "ALMA_THREAD_ID": "thread-xyz",
                "ALMA_ACP_PROVIDER_ID": "prov-acp-1",
            }
            with mock.patch.dict(os.environ, env_patch, clear=False):
                # 1. workpc_alma_task forwards resume, agent_id, reasoning_effort, max_steps, run_in_background
                ok1, out1 = work_acp.execute_tool(
                    Path("/tmp"),
                    True,
                    "workpc_alma_task",
                    {
                        "description": "续跑复审任务",
                        "prompt": "继续完成构建检查",
                        "agent_id": "researcher",
                        "model": "prov-magpie:deepseek@xhigh",
                        "resume": "prev-task-42",
                        "max_steps": 200,
                        "run_in_background": True,
                    },
                )
                self.assertTrue(ok1, out1)
                self.assertEqual(captured[0]["name"], "Task")
                t_args = captured[0]["args"]
                self.assertEqual(t_args["agent_id"], "researcher")
                self.assertEqual(t_args["model"], "prov-magpie:deepseek")
                self.assertEqual(t_args["reasoning_effort"], "xhigh")
                self.assertEqual(t_args["resume"], "prev-task-42")
                self.assertEqual(t_args["max_steps"], 200)
                self.assertTrue(t_args["run_in_background"])

                # 2. workpc_alma_task_output maps to Alma TaskOutput and clamps timeout <= 600000
                ok2, out2 = work_acp.execute_tool(
                    Path("/tmp"),
                    True,
                    "workpc_alma_task_output",
                    {"task_id": "task-bg-99", "block": False, "timeout": 9999999},
                )
                self.assertTrue(ok2, out2)
                self.assertIn("TASK_DONE_OK", out2)
                self.assertEqual(captured[1]["name"], "TaskOutput")
                self.assertEqual(captured[1]["args"], {"task_id": "task-bg-99", "block": False, "timeout": 600000})
                self.assertEqual(captured[1]["context"]["threadId"], "thread-xyz")

            # 3. Cross-machine delegation keeps workpc_alma_task_output on Mac UI host (NOT C21400)
            now = srv.time.time()
            m_win = {"machine_id": "C21400", "alias": "C21400", "hostname": "C21400", "os": "Windows 10", "root": "E:\\repo", "ephemeral": False, "delegate_to": "", "last_seen": now}
            m_mac = {"machine_id": "MacBook-Pro-4", "alias": "MacBook-Pro-4", "hostname": "MacBook-Pro-4.local", "os": "Darwin", "root": "/Users/hero/remote", "ephemeral": True, "delegate_to": "C21400", "last_seen": now}
            chosen_out, _, err_o = srv._resolve_target_machine_locked([m_win, m_mac], "", {"task_id": "task-bg-99"}, tool_name="workpc_alma_task_output")
            self.assertEqual(err_o, "")
            self.assertIsNotNone(chosen_out)
            self.assertEqual(chosen_out["machine_id"], "MacBook-Pro-4")

            # 4. Compact client UI treats workpc_alma_task_output as quiet & MCP schema exposes all new fields
            self.assertTrue(srv._is_noisy_tool_for_client("workpc_alma_task_output", "", {"title": "MCP Tool workpc_alma_task_output"}))
            tools_by_name = {t["name"]: t for t in local_mcp_bridge.TOOLS_SPEC}
            self.assertIn("workpc_alma_task_output", tools_by_name)
            task_props = tools_by_name["workpc_alma_task"]["inputSchema"]["properties"]
            for field in ("agent_id", "reasoning_effort", "resume", "max_steps", "run_in_background"):
                self.assertIn(field, task_props)
        finally:
            httpd.shutdown()
            httpd.server_close()


class TestLargeBodyAndGzipACP(unittest.TestCase):
    def test_default_max_body_and_gzip_roundtrip_and_bomb_guard(self) -> None:
        import gzip
        import threading
        import urllib.error
        import urllib.request
        import work_acp as wa

        self.assertGreaterEqual(
            srv.MAX_BODY_BYTES,
            32 * 1024 * 1024,
            "MAX_BODY_BYTES must support multi-MB long-thread ACP resume payloads (>=32 MiB)",
        )

        old_tok = srv.TOKEN
        srv.TOKEN = "test-large-body-token-123456"
        received: list[dict] = []

        class _FakeACPSess:
            acp_id = "abcdef1234567890"
            closed = False
            def send_rpc(self, msg: dict) -> tuple[bool, str]:
                received.append(msg)
                return True, ""

        fake_sess = _FakeACPSess()
        with srv.ACP_LOCK:
            srv.ACP_SESSIONS[fake_sess.acp_id] = fake_sess

        httpd = srv.ReusableThreadingHTTPServer(("127.0.0.1", 0), srv.RemoteACPHandler)
        port = httpd.server_address[1]
        th = threading.Thread(target=httpd.serve_forever, daemon=True)
        th.start()
        try:
            url = f"http://127.0.0.1:{port}/api/acp/sessions/{fake_sess.acp_id}/send"
            big_text = "历史上下文数据-" * 200000  # ~3.6 MiB UTF-8 (> old 2 MiB limit)
            big_msg = {"jsonrpc": "2.0", "id": 1, "method": "session/prompt", "params": {"text": big_text}}

            # 1. Plaintext >3 MiB succeeds without HTTP 413
            raw_plain = json.dumps(big_msg, ensure_ascii=False).encode("utf-8")
            self.assertGreater(len(raw_plain), 3 * 1024 * 1024)
            req1 = urllib.request.Request(
                url,
                data=raw_plain,
                headers={"Authorization": f"Bearer {srv.TOKEN}", "Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req1, timeout=10) as r1:
                self.assertEqual(r1.status, 200)
            self.assertEqual(received[-1]["params"]["text"], big_text)

            # 2. RemoteACPClient.send auto-gzips large payload and succeeds
            client = wa.RemoteACPClient(f"http://127.0.0.1:{port}", srv.TOKEN)
            client.acp_id = fake_sess.acp_id
            orig_retry = client._urlopen_retry
            seen_headers: list[tuple[str, float, int]] = []

            def _spy_retry(req, timeout=8.0, attempts=3):
                seen_headers.append((req.get_header("Content-encoding") or "", timeout, len(req.data or b"")))
                return orig_retry(req, timeout=timeout, attempts=attempts)

            client._urlopen_retry = _spy_retry  # type: ignore[method-assign]
            client.send(big_msg)
            self.assertEqual(seen_headers[-1][0], "gzip")
            self.assertLess(seen_headers[-1][2], len(raw_plain) // 10)
            self.assertEqual(received[-1]["params"]["text"], big_text)

            # 3. Gzip bomb exceeding MAX_BODY_BYTES is rejected with HTTP 413
            old_max = srv.MAX_BODY_BYTES
            try:
                srv.MAX_BODY_BYTES = 128 * 1024
                gz_bomb = gzip.compress(b'{"x":"' + b"A" * (256 * 1024) + b'"}')
                self.assertLess(len(gz_bomb), srv.MAX_BODY_BYTES)
                req3 = urllib.request.Request(
                    url,
                    data=gz_bomb,
                    headers={
                        "Authorization": f"Bearer {srv.TOKEN}",
                        "Content-Type": "application/json",
                        "Content-Encoding": "gzip",
                    },
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(req3, timeout=10)
                self.assertEqual(ctx.exception.code, 413)
            finally:
                srv.MAX_BODY_BYTES = old_max
        finally:
            httpd.shutdown()
            httpd.server_close()
            srv.TOKEN = old_tok
            with srv.ACP_LOCK:
                srv.ACP_SESSIONS.pop(fake_sess.acp_id, None)

    def test_stdio_proxy_stays_alive_after_transient_send_error(self) -> None:
        import inspect
        import work_acp as wa

        src_proxy = inspect.getsource(wa.run_stdio_proxy)
        self.assertIn("HTTP 404", src_proxy)
        self.assertIn("HTTP 410", src_proxy)
        self.assertIn("continue", src_proxy)


if __name__ == "__main__":
    unittest.main()
