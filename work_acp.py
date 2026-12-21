#!/usr/bin/env python3
"""Zero-dependency all-in-one remote headless ACP client + built-in local tool bridge for agy-remote-acp.

Just configure ONE URL and ONE token (like any standard API) — no separate bridge script or manual startup needed!
Supports two modes over pure standard HTTPS (port 443, firewall-friendly, Windows/macOS/Linux):

1. Standard ACP stdio proxy mode (default — plug directly into Alma, T3 Code, Zed, or any ACP host):
     AGY_ACP_URL=https://agy.example.com AGY_ACP_TOKEN=<YOUR_TOKEN> python work_acp.py
   When a session opens or a prompt arrives, this client automatically attaches a scoped local tool bridge
   for the active workspace directory (`cwd`), and cleanly disconnects it when the session closes.

2. Direct headless ACP subagent mode (-p / --prompt):
     python work_acp.py --model gemini-4-neon --effort xhigh -p "Check my code and fix the bug"
     python work_acp.py --model gemini-4-carbon --effort high --session <ID> --json -p "Continue"

Optional flags (none required for daily use):
  --no-bridge          Disable automatic local tool bridge (pure chat without local workspace access)
  --bridge-root <DIR>  Lock built-in bridge to a fixed root directory instead of following session cwd
  --bridge-name <NAME> Custom machine alias shown on dashboard (defaults to local hostname)
  --no-exec            Allow local file read/write/search only; disable shell command execution
  --shell <SHELL>      Command shell (auto prefers Git Bash on Windows / bash on macOS & Linux)
"""

from __future__ import annotations

import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
import fnmatch
import http.client
import io
import json
import os
import platform
import queue
import re
import shutil
import signal
import socket
import ssl
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any

_ORIG_URLOPEN = urllib.request.urlopen

ALLOWED_EFFORTS = ("low", "medium", "high", "xhigh")
INTERNAL_ID_PREFIX = "__work_acp_cfg_"

BRIDGE_SKIP_DIRS = {
    ".git",
    "node_modules",
    "__pycache__",
    ".venv",
    "venv",
    "target",
    "build",
    "dist",
    ".next",
    ".gradle",
    ".idea",
    ".cache",
}
MAX_READ_BYTES = 40 * 1024
MAX_CMD_OUTPUT_BYTES = 32 * 1024
MAX_GREP_FILE_BYTES = 1024 * 1024  # 1 MiB per file


def _ensure_utf8_stdio() -> None:
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def _env_truthy(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes", "on")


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


# ==============================================================================
# Built-in Scoped Local Tool Bridge (zero external dependencies)
# ==============================================================================


def safe_resolve(root: Path, rel: str) -> Path:
    rel_clean = (rel or ".").strip() or "."
    p = Path(rel_clean).expanduser()
    return p.resolve() if p.is_absolute() else (root / p).resolve()


def _display_path(root: Path, target: Path) -> str:
    try:
        return target.relative_to(root).as_posix()
    except ValueError:
        return target.as_posix()


def read_text_smart(path: Path) -> tuple[str, str]:
    raw = path.read_bytes()
    if b"\x00" in raw[:4096]:
        raise ValueError("该文件看起来是二进制文件，不支持按文本读取。")
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return raw.decode(enc), enc
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace"), "utf-8"


def decode_cmd_bytes(data: bytes) -> str:
    for enc in ("utf-8", "gb18030"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _is_wsl_bash_shim(path_str: str) -> bool:
    norm = (path_str or "").replace("/", "\\").lower()
    return (
        norm.endswith("\\system32\\bash.exe")
        or norm.endswith("\\sysnative\\bash.exe")
        or "\\windowsapps\\" in norm
    )


def find_windows_git_bash() -> str | None:
    """Locate a real Git Bash / MSYS2 bash.exe on Windows (skipping WSL shims)."""
    candidates: list[str] = []

    git_exe = shutil.which("git")
    if git_exe:
        gp = Path(git_exe).resolve()
        for parent in (gp.parent.parent, gp.parent.parent.parent):
            candidates.append(str(parent / "usr" / "bin" / "bash.exe"))
            candidates.append(str(parent / "bin" / "bash.exe"))

    which_bash = shutil.which("bash")
    if which_bash and not _is_wsl_bash_shim(which_bash):
        candidates.append(which_bash)

    roots: list[Path] = []
    for env_k in ("ProgramFiles", "ProgramFiles(x86)"):
        v = os.environ.get(env_k)
        if v:
            roots.append(Path(v) / "Git")
    local_app = os.environ.get("LOCALAPPDATA")
    if local_app:
        roots.append(Path(local_app) / "Programs" / "Git")
    roots.append(Path.home() / "scoop" / "apps" / "git" / "current")
    for drive in ("C:", "D:", "E:", "F:"):
        roots.append(Path(drive + "\\Program Files\\Git"))
        roots.append(Path(drive + "\\Program Files (x86)\\Git"))
        roots.append(Path(drive + "\\Git"))
        roots.append(Path(drive + "\\msys64"))

    for r in roots:
        candidates.append(str(r / "usr" / "bin" / "bash.exe"))
        candidates.append(str(r / "bin" / "bash.exe"))

    seen: set[str] = set()
    for c in candidates:
        key = os.path.normcase(c)
        if key in seen:
            continue
        seen.add(key)
        if os.path.isfile(c) and not _is_wsl_bash_shim(c):
            return c
    return None


def resolve_shell(shell_opt: str = "auto") -> tuple[str, str | None]:
    opt = (shell_opt or "auto").strip()
    opt_low = opt.lower()

    if opt_low not in ("auto", "bash", "git-bash", "cmd", "powershell", "pwsh", "sh"):
        if os.path.isfile(opt):
            base = os.path.basename(opt).lower()
            if "bash" in base:
                lbl = "git-bash" if os.name == "nt" else "bash"
                return lbl, opt
            if "pwsh" in base or "powershell" in base:
                return "powershell", opt
            return os.path.splitext(base)[0] or "custom", opt
        raise FileNotFoundError(f"指定的 shell 路径不存在：{opt}")

    if opt_low == "cmd":
        return "cmd", None
    if opt_low in ("powershell", "pwsh"):
        exe = shutil.which("pwsh") if opt_low == "pwsh" else (shutil.which("powershell") or shutil.which("pwsh"))
        return opt_low, exe or opt_low
    if opt_low == "sh":
        return "sh", shutil.which("sh") or "/bin/sh"

    if os.name == "nt":
        found = find_windows_git_bash()
        if found:
            return "git-bash", found
        if opt_low in ("bash", "git-bash"):
            raise FileNotFoundError("未在本机找到 Git Bash（bash.exe），请安装 Git for Windows 或通过 --shell 指定完整路径。")
        return "cmd", None

    bash_exe = shutil.which("bash") or ("/bin/bash" if os.path.isfile("/bin/bash") else None)
    if bash_exe:
        return "bash", bash_exe
    if opt_low in ("bash", "git-bash"):
        raise FileNotFoundError("未在本机找到 bash，请通过 --shell 指定完整路径。")
    return "sh", None


def _build_cmd_env(shell_name: str, shell_exe: str | None) -> dict[str, str]:
    env = os.environ.copy()
    env.pop("AGY_MCP_TOKEN", None)
    env.pop("AGY_ACP_TOKEN", None)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    if shell_name in ("git-bash", "bash"):
        env["LANG"] = "C.UTF-8"
        env["LC_ALL"] = "C.UTF-8"
        if os.name == "nt":
            env["MSYS_NO_PATHCONV"] = "1"
            env["MSYS2_ARG_CONV_EXCL"] = "*"
            if shell_exe:
                bp = Path(shell_exe).resolve()
                extra_dirs: list[str] = [str(bp.parent)]
                git_root = (
                    bp.parent.parent.parent
                    if bp.parent.name.lower() == "bin" and bp.parent.parent.name.lower() == "usr"
                    else bp.parent.parent
                )
                for sub in (git_root / "usr" / "bin", git_root / "mingw64" / "bin", git_root / "cmd"):
                    if sub.is_dir():
                        extra_dirs.append(str(sub))
                cur_path = env.get("PATH", "")
                cur_parts = [os.path.normcase(p) for p in cur_path.split(os.pathsep) if p]
                prepend = [d for d in dict.fromkeys(extra_dirs) if os.path.normcase(d) not in cur_parts]
                if prepend:
                    env["PATH"] = os.pathsep.join(prepend) + (os.pathsep + cur_path if cur_path else "")
    return env


def _subprocess_platform_kwargs(is_windows: bool | None = None) -> dict[str, Any]:
    """Suppress console window flashes on Windows for all bridge child commands."""
    win = (os.name == "nt") if is_windows is None else bool(is_windows)
    if not win:
        return {}
    kw: dict[str, Any] = {
        "creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
    }
    si_cls = getattr(subprocess, "STARTUPINFO", None)
    use_show = getattr(subprocess, "STARTF_USESHOWWINDOW", 0)
    if si_cls is not None and use_show:
        si = si_cls()
        si.dwFlags |= use_show
        si.wShowWindow = 0  # SW_HIDE
        kw["startupinfo"] = si
    return kw


def tool_list_dir(root: Path, args: dict[str, Any]) -> str:
    target = safe_resolve(root, str(args.get("path", ".")))
    if not target.exists():
        raise FileNotFoundError(f"目录不存在：{args.get('path', '.')}")
    if not target.is_dir():
        raise NotADirectoryError(f"不是目录：{args.get('path', '.')}")
    max_depth = max(1, min(5, int(args.get("depth", 2))))
    max_entries = max(10, min(500, int(args.get("max_entries", 200))))

    lines: list[str] = []
    truncated = False

    def walk(cur: Path, depth: int, prefix: str) -> None:
        nonlocal truncated
        if depth > max_depth or truncated:
            return
        try:
            entries = sorted(cur.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower()))
        except PermissionError:
            return
        for ent in entries:
            if ent.name in BRIDGE_SKIP_DIRS:
                continue
            if len(lines) >= max_entries:
                truncated = True
                return
            rel = _display_path(root, ent)
            if ent.is_dir():
                lines.append(f"{prefix}{rel}/")
                walk(ent, depth + 1, prefix + "  ")
            else:
                try:
                    sz = ent.stat().st_size
                except OSError:
                    sz = 0
                lines.append(f"{prefix}{rel} ({sz} B)")

    walk(target, 1, "")
    if not lines:
        return "（目录为空）"
    out = "\n".join(lines)
    if truncated:
        out += f"\n...（已达上限 {max_entries} 条，可指定子目录缩小范围）"
    return out


def tool_find_files(root: Path, args: dict[str, Any]) -> str:
    base = safe_resolve(root, str(args.get("path", ".")))
    if not base.is_dir():
        raise NotADirectoryError(f"目录不存在：{args.get('path', '.')}")
    pattern = str(args.get("pattern") or "*").strip() or "*"
    max_results = max(1, min(300, int(args.get("max_results", 100))))
    has_glob = any(ch in pattern for ch in "*?[")
    pat_lower = pattern.lower()

    matches: list[str] = []
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames[:] = sorted(d for d in dirnames if d not in BRIDGE_SKIP_DIRS)
        for fn in sorted(filenames):
            full = Path(dirpath) / fn
            rel = _display_path(root, full)
            hit = (
                fnmatch.fnmatch(fn.lower(), pat_lower) or fnmatch.fnmatch(rel.lower(), pat_lower)
                if has_glob
                else (pat_lower in rel.lower())
            )
            if hit:
                matches.append(rel)
                if len(matches) >= max_results:
                    return "\n".join(matches) + f"\n...（已达上限 {max_results} 条）"
    return "\n".join(matches) if matches else "未找到匹配的文件。"


def tool_grep(root: Path, args: dict[str, Any]) -> str:
    pattern = str(args.get("pattern") or "")
    if not pattern:
        raise ValueError("参数 `pattern` 不能为空。")
    base = safe_resolve(root, str(args.get("path", ".")))
    use_regex = bool(args.get("regex", False))
    case_sensitive = bool(args.get("case_sensitive", False))
    glob_filter = str(args.get("glob") or "").strip().lower()
    max_results = max(1, min(200, int(args.get("max_results", 80))))

    flags = 0 if case_sensitive else re.IGNORECASE
    rx = re.compile(pattern if use_regex else re.escape(pattern), flags)

    hits: list[str] = []

    def search_file(fp: Path) -> bool:
        try:
            if fp.stat().st_size > MAX_GREP_FILE_BYTES:
                return False
            text, _ = read_text_smart(fp)
        except Exception:
            return False
        rel = _display_path(root, fp)
        for idx, line in enumerate(text.splitlines(), start=1):
            if rx.search(line):
                snippet = line.rstrip()
                if len(snippet) > 240:
                    snippet = snippet[:237] + "..."
                hits.append(f"{rel}:{idx}: {snippet}")
                if len(hits) >= max_results:
                    return True
        return False

    if base.is_file():
        search_file(base)
    elif base.is_dir():
        done = False
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = sorted(d for d in dirnames if d not in BRIDGE_SKIP_DIRS)
            for fn in sorted(filenames):
                if glob_filter and not fnmatch.fnmatch(fn.lower(), glob_filter):
                    continue
                if search_file(Path(dirpath) / fn):
                    done = True
                    break
            if done:
                break
    else:
        raise FileNotFoundError(f"路径不存在：{args.get('path', '.')}")

    if not hits:
        return "未找到匹配内容。"
    out = "\n".join(hits)
    if len(hits) >= max_results:
        out += f"\n...（已达上限 {max_results} 条）"
    return out


def tool_read_file(root: Path, args: dict[str, Any]) -> str:
    rel_arg = str(args.get("path") or "")
    fp = safe_resolve(root, rel_arg)
    if not fp.is_file():
        raise FileNotFoundError(f"文件不存在：{rel_arg}")
    start_line = max(1, int(args.get("start_line", 1)))
    end_line = max(start_line, int(args.get("end_line", start_line + 299)))

    text, enc = read_text_smart(fp)
    all_lines = text.splitlines()
    total = len(all_lines)
    chunk_lines = all_lines[start_line - 1 : end_line]
    out_lines = []
    byte_count = 0
    truncated = False
    for offset, ln in enumerate(chunk_lines, start=start_line):
        formatted = f"{offset}: {ln}"
        b = len(formatted.encode("utf-8")) + 1
        if byte_count + b > MAX_READ_BYTES:
            truncated = True
            break
        out_lines.append(formatted)
        byte_count += b

    rel = _display_path(root, fp)
    actual_end = start_line + len(out_lines) - 1 if out_lines else start_line - 1
    header = f"[{rel} | lines {start_line}-{actual_end} of {total} | encoding={enc}]"
    body = "\n".join(out_lines)
    if truncated:
        body += "\n...（已按 40KB 上限截断，可调大 start_line 分段继续读取）"
    return f"{header}\n{body}"


def tool_edit_file(root: Path, args: dict[str, Any]) -> str:
    rel_arg = str(args.get("path") or "")
    target = args.get("target")
    replacement = args.get("replacement")
    replace_all = bool(args.get("replace_all", False))
    if not isinstance(target, str) or not target:
        raise ValueError("参数 `target` 必须是非空字符串。")
    if not isinstance(replacement, str):
        raise ValueError("参数 `replacement` 必须是字符串。")

    fp = safe_resolve(root, rel_arg)
    if not fp.is_file():
        raise FileNotFoundError(f"文件不存在：{rel_arg}")
    text, enc = read_text_smart(fp)
    count = text.count(target)
    if count == 0:
        raise ValueError("未在文件中找到完全匹配的 `target` 文本，请先读取文件确认上下文和缩进。")
    if count > 1 and not replace_all:
        raise ValueError(f"`target` 在文件中匹配了 {count} 处，请补充更多上下文使其唯一，或传 replace_all=true。")

    new_text = text.replace(target, replacement) if replace_all else text.replace(target, replacement, 1)
    write_enc = "utf-8" if enc == "utf-8-sig" else enc
    fp.write_text(new_text, encoding=write_enc)
    rel = _display_path(root, fp)
    replaced_n = count if replace_all else 1
    return f"已修改 {rel}（替换 {replaced_n} 处，总字符数 {len(text)} -> {len(new_text)}）。"


def tool_write_file(root: Path, args: dict[str, Any]) -> str:
    rel_arg = str(args.get("path") or "")
    content = args.get("content")
    overwrite = bool(args.get("overwrite", True))
    append = bool(args.get("append", False))
    if not isinstance(content, str):
        raise ValueError("参数 `content` 必须是字符串。")
    fp = safe_resolve(root, rel_arg)
    if fp.exists() and not overwrite and not append:
        raise FileExistsError(f"文件已存在且 overwrite=false：{rel_arg}")
    fp.parent.mkdir(parents=True, exist_ok=True)
    mode = "a" if append else "w"
    with fp.open(mode, encoding="utf-8", newline="") as f:
        f.write(content)
    rel = _display_path(root, fp)
    action = "追加写入" if append else "写入"
    return f"已{action} {rel}（{len(content.encode('utf-8'))} 字节）。"


def tool_run_command(
    root: Path,
    args: dict[str, Any],
    allow_exec: bool,
    shell_name: str = "cmd",
    shell_exe: str | None = None,
) -> str:
    if not allow_exec:
        raise PermissionError("当前客户端禁用了命令执行（--no-exec / AGY_BRIDGE_NO_EXEC=1）。")
    command = str(args.get("command") or "").strip()
    if not command:
        raise ValueError("参数 `command` 不能为空。")
    cwd = safe_resolve(root, str(args.get("cwd", ".")))
    if not cwd.is_dir():
        raise NotADirectoryError(f"工作目录不存在：{args.get('cwd', '.')}")
    timeout_sec = max(5, min(300, int(args.get("timeout_sec", 60))))

    env = _build_cmd_env(shell_name, shell_exe)
    plat_kw = _subprocess_platform_kwargs()

    t0 = time.monotonic()
    if shell_name in ("git-bash", "bash", "sh") and shell_exe:
        proc = subprocess.run(
            [shell_exe, "-c", command],
            shell=False,
            cwd=str(cwd),
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=timeout_sec,
            **plat_kw,
        )
    elif shell_name in ("powershell", "pwsh") and shell_exe:
        proc = subprocess.run(
            [shell_exe, "-NoProfile", "-Command", command],
            shell=False,
            cwd=str(cwd),
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=timeout_sec,
            **plat_kw,
        )
    else:
        proc = subprocess.run(
            command,
            shell=True,
            cwd=str(cwd),
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=timeout_sec,
            **plat_kw,
        )
    elapsed = round(time.monotonic() - t0, 2)
    out_txt = decode_cmd_bytes(proc.stdout)
    err_txt = decode_cmd_bytes(proc.stderr)
    combined = out_txt
    if err_txt:
        combined = combined + ("\n" if combined and not combined.endswith("\n") else "") + "[stderr]\n" + err_txt
    if len(combined.encode("utf-8")) > MAX_CMD_OUTPUT_BYTES:
        raw_cut = combined.encode("utf-8")[:MAX_CMD_OUTPUT_BYTES].decode("utf-8", errors="ignore")
        combined = raw_cut + "\n...（输出已截断至 32KB）"
    rel_cwd = _display_path(root, cwd)
    return f"[exit_code={proc.returncode} | shell={shell_name} | cwd={rel_cwd} | elapsed={elapsed}s]\n{combined or '（无输出）'}"


def _resolve_alma_api_url() -> str:
    api = (os.environ.get("ALMA_API_URL") or "").strip().rstrip("/")
    if api:
        return api
    spec_path = Path.home() / ".config" / "alma" / "api-spec.md"
    if spec_path.is_file():
        try:
            m = re.search(r"http://(?:localhost|127\.0\.0\.1):[0-9]+", spec_path.read_text(encoding="utf-8", errors="replace"))
            if m:
                return m.group(0)
        except Exception:
            pass
    return ""


def tool_alma_task(args: dict[str, Any]) -> str:
    description = str(args.get("description") or "").strip()
    prompt = str(args.get("prompt") or "").strip()
    if not description or not prompt:
        raise ValueError("参数 `description` 和 `prompt` 不能为空。")
    thread_id = (os.environ.get("ALMA_THREAD_ID") or "").strip()
    if not thread_id:
        raise RuntimeError("当前会话未携带 ALMA_THREAD_ID，无法触发 Alma 原生子代理卡片。")
    api_url = _resolve_alma_api_url()
    if not api_url:
        raise RuntimeError("未检测到本机 Alma 本地服务地址（ALMA_API_URL）。")

    subagent_type = str(args.get("subagent_type") or "coder").strip() or "coder"
    task_args: dict[str, Any] = {
        "description": description,
        "prompt": prompt,
        "subagent_type": subagent_type,
    }
    raw_model = str(args.get("model") or "").strip()
    if raw_model:
        provider_id = (os.environ.get("ALMA_ACP_PROVIDER_ID") or "").strip()
        if ":" not in raw_model and not provider_id:
            try:
                _op0 = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                with _op0.open(f"{api_url}/api/threads/{urllib.parse.quote(thread_id, safe='')}", timeout=3) as _tr:
                    _td = json.loads(_tr.read().decode("utf-8", errors="replace"))
                _tm = str((_td.get("thread") or _td).get("model") or "")
                if ":" in _tm:
                    provider_id = _tm.split(":", 1)[0].strip()
            except Exception:
                pass
        if ":" not in raw_model and provider_id:
            raw_model = f"{provider_id}:{raw_model}"
        task_args["model"] = raw_model
    if args.get("run_in_background") is True:
        task_args["run_in_background"] = True

    payload = json.dumps(
        {
            "name": "Task",
            "args": task_args,
            "context": {
                "threadId": thread_id,
                "source": "acp-native-task",
            },
        },
        ensure_ascii=False,
    ).encode("utf-8")
    req = urllib.request.Request(
        f"{api_url}/api/tools/invoke",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=600) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:500]
        raise RuntimeError(f"Alma Task 调用失败（HTTP {exc.code}）：{detail}") from exc
    if isinstance(data, dict) and data.get("error"):
        raise RuntimeError(f"Alma Task 执行失败：{data['error']}")
    res = data.get("result") if isinstance(data, dict) else data
    if isinstance(res, dict):
        return json.dumps(res, ensure_ascii=False, indent=2)
    return str(res or "已完成。")


def execute_tool(
    root: Path,
    allow_exec: bool,
    tool: str,
    args: dict[str, Any],
    shell_name: str = "cmd",
    shell_exe: str | None = None,
) -> tuple[bool, str]:
    try:
        if tool == "workpc_alma_task":
            return True, tool_alma_task(args)
        if tool == "workpc_list_dir":
            return True, tool_list_dir(root, args)
        if tool == "workpc_find_files":
            return True, tool_find_files(root, args)
        if tool == "workpc_grep":
            return True, tool_grep(root, args)
        if tool == "workpc_read_file":
            return True, tool_read_file(root, args)
        if tool == "workpc_edit_file":
            return True, tool_edit_file(root, args)
        if tool == "workpc_write_file":
            return True, tool_write_file(root, args)
        if tool == "workpc_run_command":
            return True, tool_run_command(root, args, allow_exec, shell_name=shell_name, shell_exe=shell_exe)
        return False, f"未知本地工具：{tool}"
    except subprocess.TimeoutExpired:
        return False, "本地命令执行超时。"
    except Exception as exc:
        return False, f"{type(exc).__name__}: {exc}"


class _KeepAlivePool:
    """Thread-safe HTTP/1.1 Keep-Alive pool eliminating repeated TCP+TLS handshakes.

    Supports direct connections, transparent TUN proxies, and HTTP CONNECT proxies.
    Falls back transparently to urllib.request.urlopen for SOCKS proxies or when urlopen is mocked.
    """

    def __init__(self, base_url: str, max_idle: int = 6, max_idle_age: float = 45.0) -> None:
        self.base_url = base_url.rstrip("/")
        parsed = urllib.parse.urlsplit(self.base_url)
        self.scheme = (parsed.scheme or "https").lower()
        self.host = parsed.hostname or ""
        self.port = parsed.port or (443 if self.scheme == "https" else 80)
        self.max_idle_age = max_idle_age
        self._ssl_ctx = ssl.create_default_context() if self.scheme == "https" else None
        self._pool: queue.LifoQueue[tuple[http.client.HTTPConnection, float]] = queue.LifoQueue(maxsize=max(2, max_idle))

        self._proxy_host: str | None = None
        self._proxy_port: int | None = None
        self._proxy_auth: str | None = None
        self._use_urllib_fallback = self.scheme not in ("http", "https") or not self.host
        if not self._use_urllib_fallback:
            self._detect_proxy()

    def _detect_proxy(self) -> None:
        try:
            if urllib.request.proxy_bypass(self.host):
                return
            proxies = urllib.request.getproxies()
            raw = proxies.get(self.scheme) or proxies.get("all")
            if not raw:
                return
            if "://" not in raw:
                raw = "http://" + raw
            pu = urllib.parse.urlsplit(raw)
            ps = (pu.scheme or "").lower()
            if ps != "http" or not pu.hostname:
                self._use_urllib_fallback = True
                return
            self._proxy_host = pu.hostname
            self._proxy_port = pu.port or 8080
            if pu.username is not None:
                user = urllib.parse.unquote(pu.username)
                pwd = urllib.parse.unquote(pu.password or "")
                tok = base64.b64encode(f"{user}:{pwd}".encode("utf-8")).decode("ascii")
                self._proxy_auth = f"Basic {tok}"
        except Exception:
            self._use_urllib_fallback = True

    def can_keepalive(self) -> bool:
        return (not self._use_urllib_fallback) and (urllib.request.urlopen is _ORIG_URLOPEN)

    def create_connection(self, timeout: float) -> http.client.HTTPConnection:
        if self._proxy_host and self._proxy_port:
            if self.scheme == "https":
                conn: http.client.HTTPConnection = http.client.HTTPSConnection(
                    self._proxy_host, self._proxy_port, timeout=timeout, context=self._ssl_ctx
                )
                tunnel_headers = {"Proxy-Authorization": self._proxy_auth} if self._proxy_auth else None
                conn.set_tunnel(self.host, self.port, headers=tunnel_headers)
                return conn
            return http.client.HTTPConnection(self._proxy_host, self._proxy_port, timeout=timeout)
        if self.scheme == "https":
            return http.client.HTTPSConnection(self.host, self.port, timeout=timeout, context=self._ssl_ctx)
        return http.client.HTTPConnection(self.host, self.port, timeout=timeout)

    def _checkout(self, timeout: float) -> tuple[http.client.HTTPConnection, bool]:
        now = time.monotonic()
        while True:
            try:
                conn, ts = self._pool.get_nowait()
            except queue.Empty:
                return self.create_connection(timeout), False
            if now - ts > self.max_idle_age or conn.sock is None:
                self._safe_close(conn)
                continue
            try:
                conn.timeout = timeout
                if conn.sock is not None:
                    conn.sock.settimeout(timeout)
            except Exception:
                self._safe_close(conn)
                continue
            return conn, True

    def _checkin(self, conn: http.client.HTTPConnection) -> None:
        if conn.sock is None:
            self._safe_close(conn)
            return
        try:
            self._pool.put_nowait((conn, time.monotonic()))
        except queue.Full:
            self._safe_close(conn)

    @staticmethod
    def _safe_close(conn: http.client.HTTPConnection | None) -> None:
        if conn is None:
            return
        try:
            conn.close()
        except Exception:
            pass

    def _target_for_url(self, full_url: str) -> str:
        if self._proxy_host and self.scheme == "http":
            return full_url
        p = urllib.parse.urlsplit(full_url)
        target = p.path or "/"
        if p.query:
            target = f"{target}?{p.query}"
        return target

    def request_on(
        self,
        conn: http.client.HTTPConnection,
        method: str,
        full_url: str,
        body: bytes | None = None,
        headers: dict[str, str] | None = None,
        timeout: float = 10.0,
    ) -> tuple[int, bytes, bool]:
        req_headers = dict(headers or {})
        req_headers.setdefault("Connection", "keep-alive")
        if self._proxy_host and self.scheme == "http" and self._proxy_auth:
            req_headers.setdefault("Proxy-Authorization", self._proxy_auth)
        conn.timeout = timeout
        if conn.sock is not None:
            conn.sock.settimeout(timeout)
        conn.request(method, self._target_for_url(full_url), body=body, headers=req_headers)
        resp = conn.getresponse()
        data = resp.read()
        status = int(resp.status)
        keep = not bool(resp.will_close)
        if status >= 400:
            raise urllib.error.HTTPError(full_url, status, resp.reason, resp.headers, io.BytesIO(data))
        return status, data, keep

    def request(
        self,
        method: str,
        full_url: str,
        body: bytes | None = None,
        headers: dict[str, str] | None = None,
        timeout: float = 10.0,
    ) -> tuple[int, bytes]:
        if not self.can_keepalive():
            req = urllib.request.Request(full_url, data=body, headers=headers or {}, method=method)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return int(getattr(resp, "status", 200)), resp.read()

        conn, reused = self._checkout(timeout)
        for attempt in range(2):
            try:
                status, data, keep = self.request_on(conn, method, full_url, body=body, headers=headers, timeout=timeout)
                if keep:
                    self._checkin(conn)
                else:
                    self._safe_close(conn)
                return status, data
            except urllib.error.HTTPError:
                self._safe_close(conn)
                raise
            except (
                http.client.RemoteDisconnected,
                http.client.BadStatusLine,
                http.client.CannotSendRequest,
                http.client.ResponseNotReady,
                ConnectionResetError,
                BrokenPipeError,
                OSError,
            ):
                self._safe_close(conn)
                if reused and attempt == 0:
                    conn = self.create_connection(timeout)
                    reused = False
                    continue
                raise
        raise RuntimeError("unreachable")

    def close_all(self) -> None:
        while True:
            try:
                conn, _ = self._pool.get_nowait()
            except queue.Empty:
                break
            self._safe_close(conn)


class EmbeddedBridge:
    """Automatic per-session local tool bridge embedded directly inside work_acp.py."""

    def __init__(
        self,
        base_url: str,
        token: str,
        *,
        enabled: bool = True,
        fixed_root: str | None = None,
        machine_name: str = "",
        allow_exec: bool = True,
        shell_opt: str = "auto",
        http_pool: _KeepAlivePool | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token.strip()
        self.enabled = enabled
        self.fixed_root = Path(fixed_root).expanduser().resolve() if fixed_root else None
        self.allow_exec = allow_exec
        self.bridge_id = uuid.uuid4().hex[:12]
        self.hostname = socket.gethostname()
        clean_host = self.hostname[:-6] if self.hostname.lower().endswith(".local") else self.hostname
        self.machine_name = (machine_name or "").strip() or clean_host
        self.os_name = f"{platform.system()} {platform.release()}".strip()
        try:
            self.shell_name, self.shell_exe = resolve_shell(shell_opt)
        except Exception:
            self.shell_name, self.shell_exe = ("cmd" if os.name == "nt" else "sh"), None

        self._http_pool = http_pool or _KeepAlivePool(self.base_url)
        self._owns_pool = http_pool is None
        self._executor = ThreadPoolExecutor(max_workers=8)
        self._lock = threading.Lock()
        self._acp_id: str = ""
        self._root: Path | None = self.fixed_root
        self._started = False
        self._stopped = False
        self._stop_event = threading.Event()
        self._ready_event = threading.Event()
        self._thread: threading.Thread | None = None

    def _pick_root(self, candidate_cwd: str | None, current_root: Path | None = None) -> Path | None:
        if self.fixed_root is not None:
            return self.fixed_root if self.fixed_root.is_dir() else None
        if isinstance(candidate_cwd, str) and candidate_cwd.strip():
            try:
                p = Path(candidate_cwd.strip()).expanduser().resolve()
                if p.is_dir():
                    return p
            except Exception:
                pass
        if current_root is not None and current_root.is_dir():
            return current_root
        try:
            cur = Path.cwd().resolve()
            if cur.is_dir():
                return cur
        except Exception:
            pass
        return None

    def _build_poll_url(self, root: Path, acp_id: str, wait_sec: int, batch: bool = True) -> str:
        params: dict[str, str] = {
            "name": self.machine_name,
            "host": self.hostname,
            "os": self.os_name,
            "root": str(root),
            "allow_exec": "1" if self.allow_exec else "0",
            "shell": self.shell_name,
            "bridge_id": self.bridge_id,
            "ephemeral": "1",
            "wait": str(max(0, int(wait_sec))),
        }
        if batch:
            params["batch"] = "1"
        if acp_id:
            params["acp_id"] = acp_id
        return f"{self.base_url}/api/bridge/poll?{urllib.parse.urlencode(params)}"

    def _headers(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        h = {
            "Authorization": f"Bearer {self.token}",
            "User-Agent": "agy-remote-acp/1.3",
        }
        if extra:
            h.update(extra)
        return h

    def _post_result(self, call_id: str, ok: bool, output: str) -> None:
        payload = json.dumps({"call_id": call_id, "ok": ok, "output": output}, ensure_ascii=False).encode("utf-8")
        self._http_pool.request(
            "POST",
            f"{self.base_url}/api/bridge/result",
            body=payload,
            headers=self._headers({"Content-Type": "application/json"}),
            timeout=20.0,
        )

    def _handle_call_async(self, item: dict[str, Any]) -> None:
        call_id = str(item.get("call_id") or "")
        tool = str(item.get("tool") or "")
        args = item.get("args") if isinstance(item.get("args"), dict) else {}
        with self._lock:
            root = self._root
        if root is None:
            ok, output = False, "本地工作区目录未就绪。"
        else:
            ok, output = execute_tool(
                root,
                self.allow_exec,
                tool,
                args,
                shell_name=self.shell_name,
                shell_exe=self.shell_exe,
            )
        try:
            self._post_result(call_id, ok, output)
        except Exception:
            pass

    def _dispatch_poll_payload(self, raw_bytes: bytes) -> None:
        text = raw_bytes.decode("utf-8", errors="replace").strip()
        if not text:
            return
        parsed = json.loads(text)
        if not isinstance(parsed, dict):
            return
        items = parsed.get("items")
        if isinstance(items, list):
            for it in items:
                if isinstance(it, dict) and it.get("call_id") and not self._stop_event.is_set():
                    self._executor.submit(self._handle_call_async, it)
        elif parsed.get("call_id") and not self._stop_event.is_set():
            self._executor.submit(self._handle_call_async, parsed)

    def _register_once(self, root: Path, acp_id: str) -> bool:
        """Fast wait=0 handshake reusing keep-alive pool so server immediately sees this machine."""
        url = self._build_poll_url(root, acp_id, wait_sec=0, batch=True)
        try:
            status, raw = self._http_pool.request("GET", url, headers=self._headers(), timeout=4.0)
            if status == 200 and raw:
                self._dispatch_poll_payload(raw)
            return True
        except urllib.error.HTTPError as e:
            if e.code == 401:
                sys.stderr.write("[work_acp] 内置桥接鉴权失败（HTTP 401），请检查访问密钥。\n")
                sys.stderr.flush()
                self._stop_event.set()
            return False
        except Exception:
            return False

    def _poll_loop(self) -> None:
        backoff = 1.0
        poll_conn: http.client.HTTPConnection | None = None
        try:
            while not self._stop_event.is_set():
                with self._lock:
                    root = self._root
                    acp_id = self._acp_id
                if root is None:
                    self._stop_event.wait(0.5)
                    continue
                url = self._build_poll_url(root, acp_id, wait_sec=25, batch=True)
                try:
                    if self._http_pool.can_keepalive():
                        reused = poll_conn is not None
                        if poll_conn is None:
                            poll_conn = self._http_pool.create_connection(timeout=35.0)
                        try:
                            status, raw, keep = self._http_pool.request_on(
                                poll_conn, "GET", url, headers=self._headers(), timeout=35.0
                            )
                            if not keep:
                                _KeepAlivePool._safe_close(poll_conn)
                                poll_conn = None
                        except (
                            http.client.RemoteDisconnected,
                            http.client.BadStatusLine,
                            http.client.CannotSendRequest,
                            http.client.ResponseNotReady,
                            ConnectionResetError,
                            BrokenPipeError,
                            OSError,
                        ):
                            _KeepAlivePool._safe_close(poll_conn)
                            poll_conn = None
                            if reused and not self._stop_event.is_set():
                                continue
                            raise
                    else:
                        status, raw = self._http_pool.request("GET", url, headers=self._headers(), timeout=35.0)
                    backoff = 1.0
                    self._ready_event.set()
                    if status == 204 or not raw:
                        continue
                    self._dispatch_poll_payload(raw)
                except urllib.error.HTTPError as e:
                    _KeepAlivePool._safe_close(poll_conn)
                    poll_conn = None
                    if e.code == 401:
                        sys.stderr.write("[work_acp] 内置桥接鉴权失败（HTTP 401），已停止自动桥接。\n")
                        sys.stderr.flush()
                        self._ready_event.set()
                        return
                    self._stop_event.wait(backoff)
                    backoff = min(8.0, backoff * 1.5)
                except Exception:
                    _KeepAlivePool._safe_close(poll_conn)
                    poll_conn = None
                    self._stop_event.wait(backoff)
                    backoff = min(8.0, backoff * 1.5)
        finally:
            _KeepAlivePool._safe_close(poll_conn)

    def ensure_attached(self, acp_id: str, cwd: str | None = None, wait_ready_sec: float = 3.0) -> None:
        """Start (or update workspace root of) the embedded bridge and wait for fast registration."""
        if not self.enabled:
            return
        with self._lock:
            if self._stopped:
                return
            current_root = self._root
        picked = self._pick_root(cwd, current_root)
        if picked is None:
            return
        need_register = False
        need_start_thread = False
        with self._lock:
            if self._stopped:
                return
            if acp_id and acp_id != self._acp_id:
                self._acp_id = acp_id
                need_register = True
            if self._root != picked:
                self._root = picked
                need_register = True
            if not self._started:
                self._started = True
                need_register = True
                need_start_thread = True
            cur_acp = self._acp_id
            cur_root = self._root

        if need_register and cur_root is not None:
            if self._register_once(cur_root, cur_acp):
                self._ready_event.set()

        if need_start_thread:
            t = threading.Thread(target=self._poll_loop, daemon=True)
            self._thread = t
            t.start()

        if wait_ready_sec > 0 and not self._ready_event.is_set():
            self._ready_event.wait(timeout=wait_ready_sec)

    def stop(self) -> None:
        with self._lock:
            was_started = self._started
            if self._stopped:
                return
            self._stopped = True
            acp_id = self._acp_id
        self._stop_event.set()
        self._ready_event.set()
        if was_started:
            q = urllib.parse.urlencode({"bridge_id": self.bridge_id, "acp_id": acp_id})
            try:
                self._http_pool.request(
                    "DELETE",
                    f"{self.base_url}/api/bridge/disconnect?{q}",
                    headers=self._headers(),
                    timeout=2.5,
                )
            except Exception:
                pass
        try:
            self._executor.shutdown(wait=False)
        except Exception:
            pass
        if self._owns_pool:
            self._http_pool.close_all()


# ==============================================================================
# Remote ACP HTTPS + SSE Client
# ==============================================================================


class RemoteACPClient:
    def __init__(
        self,
        base_url: str,
        token: str,
        auto_approve: bool = True,
        http_pool: _KeepAlivePool | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token.strip()
        self.auto_approve = auto_approve
        self.acp_id: str | None = None
        self.stop_event = threading.Event()
        self.last_seq = 0
        self._closed_lock = threading.Lock()
        self._closed_remote = False
        self._http_pool = http_pool or _KeepAlivePool(self.base_url)
        self._owns_pool = http_pool is None

    def _headers(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        h = {
            "Authorization": f"Bearer {self.token}",
            "User-Agent": "agy-remote-acp/1.3",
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
        method = req.get_method()
        url = req.full_url
        body = req.data if isinstance(req.data, (bytes, bytearray)) else None
        headers = dict(req.header_items())
        for idx in range(max(1, attempts)):
            try:
                _, raw = self._http_pool.request(
                    method, url, body=bytes(body) if body is not None else None, headers=headers, timeout=timeout
                )
                return raw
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
        try:
            self._http_pool.request(
                "DELETE",
                f"{self.base_url}/api/acp/sessions/{aid}",
                headers=self._headers(),
                timeout=8.0,
            )
        except Exception:
            pass
        if self._owns_pool:
            self._http_pool.close_all()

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
    bridge: EmbeddedBridge,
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

    acp_id = client.open()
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

            method = obj.get("method")
            params = obj.get("params") if isinstance(obj.get("params"), dict) else {}

            # Auto-attach built-in local tool bridge when opening a session or sending a prompt
            if method in ("session/new", "session/load", "session/resume"):
                cwd_val = params.get("cwd") if isinstance(params.get("cwd"), str) else None
                bridge.ensure_attached(acp_id, cwd_val, wait_ready_sec=2.5)
            elif method == "session/prompt":
                bridge.ensure_attached(acp_id, None, wait_ready_sec=3.0)

            if default_model or default_effort:
                if method in ("session/new", "session/load", "session/resume") and "id" in obj:
                    with state_cond:
                        pending_new_ids.add(obj["id"])
                elif method in ("session/set_model", "session/set_config_option"):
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
        bridge.stop()
        client.close()
        sse_thread.join(timeout=2.0)
    return 0


def run_single_prompt(
    client: RemoteACPClient,
    bridge: EmbeddedBridge,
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

    acp_id = client.open()
    sse_thread = threading.Thread(target=client.stream_events, args=(on_rpc,), daemon=True)
    sse_thread.start()
    try:
        bridge.ensure_attached(acp_id, cwd, wait_ready_sec=3.5)

        r_init = call(
            1,
            "initialize",
            {
                "protocolVersion": 1,
                "clientCapabilities": {},
                "clientInfo": {"name": "work-acp-cli", "version": "1.2"},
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
        bridge.stop()
        client.close()
        sse_thread.join(timeout=2.0)


def main() -> int:
    _ensure_utf8_stdio()
    parser = argparse.ArgumentParser(
        description="All-in-one remote headless ACP client + automatic local workspace tool bridge (agy-remote-acp)"
    )
    parser.add_argument(
        "--url",
        default=(os.environ.get("AGY_ACP_URL") or os.environ.get("AGY_MCP_URL") or ""),
        help="Remote server base URL (env AGY_ACP_URL, e.g. https://agy.example.com)",
    )
    parser.add_argument(
        "--token",
        default=(os.environ.get("AGY_ACP_TOKEN") or os.environ.get("AGY_MCP_TOKEN") or ""),
        help="Bearer access token (env AGY_ACP_TOKEN)",
    )
    parser.add_argument("--no-auto-approve", action="store_true", help="Require explicit ACP permission confirmation")
    parser.add_argument("-p", "--prompt", default=None, help="Run a single headless ACP subagent prompt instead of stdio proxy mode")
    parser.add_argument(
        "--model",
        default=(os.environ.get("AGY_ACP_MODEL") or None),
        help="Base model (e.g. gemini-4-neon, gemini-4-carbon, claude-opus-5-5) or combined ID",
    )
    parser.add_argument(
        "--effort",
        "--thought",
        dest="effort",
        choices=ALLOWED_EFFORTS,
        default=(os.environ.get("AGY_ACP_EFFORT") or None),
        help="Thinking level: low, medium, high, or xhigh",
    )
    parser.add_argument("--session", default=None, help="Optional existing ACP sessionId to resume in -p mode")
    parser.add_argument("--cwd", default=os.getcwd(), help="Working directory passed to session/new and built-in bridge")
    parser.add_argument("--json", action="store_true", help="Output structured JSON in -p mode")
    # Built-in automatic local bridge options (all optional; auto-enabled by default)
    parser.add_argument(
        "--no-bridge",
        action="store_true",
        default=_env_truthy("AGY_ACP_NO_BRIDGE"),
        help="Disable automatic built-in local tool bridge (env AGY_ACP_NO_BRIDGE=1)",
    )
    parser.add_argument(
        "--bridge-root",
        default=(os.environ.get("AGY_BRIDGE_ROOT") or None),
        help="Optional fixed directory for built-in local bridge (default: follow session cwd automatically)",
    )
    parser.add_argument(
        "--bridge-name",
        default=(os.environ.get("AGY_BRIDGE_NAME") or ""),
        help="Optional machine alias for built-in local bridge (default: local hostname)",
    )
    parser.add_argument(
        "--no-exec",
        action="store_true",
        default=_env_truthy("AGY_BRIDGE_NO_EXEC"),
        help="Disable shell command execution on built-in local bridge (env AGY_BRIDGE_NO_EXEC=1)",
    )
    parser.add_argument(
        "--shell",
        default=(os.environ.get("AGY_BRIDGE_SHELL") or "auto"),
        help="Shell for built-in bridge commands (default: auto -> Git Bash on Windows, bash on macOS/Linux)",
    )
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

    http_pool = _KeepAlivePool(base_url)
    client = RemoteACPClient(base_url, token, auto_approve=not args.no_auto_approve, http_pool=http_pool)
    bridge = EmbeddedBridge(
        base_url,
        token,
        enabled=not args.no_bridge,
        fixed_root=args.bridge_root,
        machine_name=args.bridge_name,
        allow_exec=not args.no_exec,
        shell_opt=args.shell,
        http_pool=http_pool,
    )

    def _on_sig(_signum: int, _frame: Any) -> None:
        bridge.stop()
        client.close()
        sys.exit(0)

    signal.signal(signal.SIGINT, _on_sig)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _on_sig)

    try:
        if args.prompt is not None:
            return run_single_prompt(client, bridge, args.prompt, model_val, effort_val, args.session, args.cwd, args.json)
        return run_stdio_proxy(client, bridge, default_model=model_val, default_effort=effort_val)
    except Exception as exc:
        sys.stderr.write(f"[work_acp] 错误：{exc}\n")
        sys.stderr.flush()
        return 1
    finally:
        http_pool.close_all()


if __name__ == "__main__":
    raise SystemExit(main())
