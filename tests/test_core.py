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

        # Thought burst cap trims verbose drafts and drops tail chunks until reset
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
        trimmed_raw = sess._filter_outgoing_rpc(long_thought)
        assert trimmed_raw is not None
        trimmed_txt = json.loads(trimmed_raw)["params"]["update"]["content"]["text"]
        self.assertTrue(trimmed_txt.endswith("…"))
        self.assertLessEqual(len(trimmed_txt), srv.ACP_THOUGHT_MAX_CHARS + 1)
        # Subsequent chunk in same burst is dropped
        self.assertIsNone(sess._filter_outgoing_rpc(long_thought))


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
        for path in ROOT.rglob("*"):
            if not path.is_file() or ".git" in path.parts or "__pycache__" in path.parts:
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
            for pat in secret_patterns:
                self.assertIsNone(
                    pat.search(text),
                    f"Potential secret matched {pat.pattern!r} in {path.relative_to(ROOT)}",
                )


if __name__ == "__main__":
    unittest.main()
