#!/usr/bin/env python3
"""Zero-dependency all-in-one remote headless ACP client + built-in local tool bridge for agy-remote-acp.

Just configure ONE URL and ONE token (like any standard API) — no separate bridge script or manual startup needed!
Supports two modes over pure standard HTTPS (port 443, firewall-friendly, Windows/macOS/Linux):

1. Standard ACP stdio proxy mode (default — plug directly into Alma, T3 Code, Zed, or any ACP host):
     AGY_ACP_URL=https://agy.example.com AGY_ACP_TOKEN=<YOUR_TOKEN> python work_acp.py
   When a session opens or a prompt arrives, this client attaches a scoped local tool bridge for the active
   workspace (`cwd`) AND automatically starts a silent background keep-alive bridge daemon so this machine
   stays online between tasks, auto-reconnects after network drops/sleep, and hot-switches workspace roots.

2. Direct headless ACP subagent mode (-p / --prompt):
     python work_acp.py --model gemini-4-neon --effort xhigh -p "Check my code and fix the bug"
     python work_acp.py --model gemini-4-carbon --effort high --session <ID> --json -p "Continue"

3. Keep-alive daemon management (all optional; auto-started on first request):
     python work_acp.py --bridge-start   # Start background keep-alive bridge immediately
     python work_acp.py --bridge-status  # Show keep-alive bridge status
     python work_acp.py --bridge-stop    # Gracefully stop background keep-alive bridge

Optional flags (none required for daily use):
  --no-bridge          Disable automatic local tool bridge (pure chat without local workspace access)
  --no-keepalive       Keep bridge scoped only to the current session (do not spawn background daemon)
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
import gzip
import hashlib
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
    ".nuxt",
    ".turbo",
    ".gradle",
    ".idea",
    ".cache",
    ".alma-snapshots",
    ".cosmic-runtime",
    "script_modules",
    "script_modules_cache",
    "filestorage",
    "logs",
    "out",
    "coverage",
    "vendor",
    "tmp",
    ".tmp",
    "__MACOSX",
}
BRIDGE_BINARY_EXTS = {
    ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".ico", ".webp", ".svgz",
    ".pdf", ".zip", ".jar", ".war", ".ear", ".class", ".tar", ".gz", ".tgz", ".7z", ".rar",
    ".exe", ".dll", ".so", ".dylib", ".bin", ".dat", ".db", ".sqlite", ".sqlite3",
    ".woff", ".woff2", ".ttf", ".eot", ".otf",
    ".mp3", ".mp4", ".wav", ".avi", ".mov", ".mkv",
    ".pyc", ".pyo", ".o", ".obj", ".a", ".lib", ".wasm", ".map", ".lockb",
    ".xlsx", ".xls", ".docx", ".doc", ".pptx", ".ppt",
}
_SCAN_SEMAPHORE = threading.Semaphore(2)
_ACTIVE_PROCS_LOCK = threading.Lock()
_ACTIVE_PROCS: set[subprocess.Popen[Any]] = set()
MAX_READ_BYTES = 40 * 1024
MAX_CMD_OUTPUT_BYTES = 32 * 1024
MAX_GREP_FILE_BYTES = 1024 * 1024  # 1 MiB per file
MAX_SCAN_SEC = 15.0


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
    if raw.startswith(b"\xef\xbb\xbf"):
        try:
            return raw.decode("utf-8-sig"), "utf-8-sig"
        except UnicodeDecodeError:
            pass
    for enc in ("utf-8", "gb18030"):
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
    timed_out = False
    deadline = time.monotonic() + MAX_SCAN_SEC
    with _SCAN_SEMAPHORE:
        stack: list[Path] = [base]
        while stack and len(matches) < max_results:
            if time.monotonic() > deadline:
                timed_out = True
                break
            cur = stack.pop()
            try:
                with os.scandir(cur) as it:
                    entries = list(it)
            except OSError:
                continue
            dirs: list[Path] = []
            files: list[os.DirEntry[str]] = []
            for ent in entries:
                try:
                    is_dir = ent.is_dir(follow_symlinks=False)
                except OSError:
                    continue
                if is_dir:
                    if ent.name not in BRIDGE_SKIP_DIRS:
                        dirs.append(Path(ent.path))
                else:
                    files.append(ent)
            files.sort(key=lambda e: e.name.lower())
            for ent in files:
                full = Path(ent.path)
                rel = _display_path(root, full)
                hit = (
                    fnmatch.fnmatch(ent.name.lower(), pat_lower) or fnmatch.fnmatch(rel.lower(), pat_lower)
                    if has_glob
                    else (pat_lower in rel.lower())
                )
                if hit:
                    matches.append(rel)
                    if len(matches) >= max_results:
                        return "\n".join(matches) + f"\n...（已达上限 {max_results} 条）"
            dirs.sort(key=lambda d: d.name.lower(), reverse=True)
            stack.extend(dirs)
    if not matches:
        return "扫描超时（15s），请指定更精确的子目录缩小范围。" if timed_out else "未找到匹配的文件。"
    out = "\n".join(matches)
    if timed_out:
        out += "\n...（已达 15s 扫描保护上限，可指定子目录缩小范围）"
    return out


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
    ascii_needle: bytes | None = None
    if not use_regex and pattern.isascii():
        ascii_needle = pattern.encode("ascii") if case_sensitive else pattern.lower().encode("ascii")

    hits: list[str] = []
    timed_out = False

    def search_file(fp: Path, known_size: int | None = None) -> bool:
        try:
            ext = fp.suffix.lower()
            if ext in BRIDGE_BINARY_EXTS and not glob_filter:
                return False
            sz = known_size if known_size is not None else fp.stat().st_size
            if sz <= 0 or sz > MAX_GREP_FILE_BYTES:
                return False
            raw = fp.read_bytes()
            if b"\x00" in raw[:4096]:
                return False
            if ascii_needle is not None:
                hay = raw if case_sensitive else raw.lower()
                if ascii_needle not in hay:
                    return False
            text = None
            for enc in ("utf-8-sig", "utf-8", "gb18030"):
                try:
                    text = raw.decode(enc)
                    break
                except UnicodeDecodeError:
                    continue
            if text is None:
                text = raw.decode("utf-8", errors="replace")
        except Exception:
            return False
        if not rx.search(text):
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

    with _SCAN_SEMAPHORE:
        deadline = time.monotonic() + MAX_SCAN_SEC
        if base.is_file():
            search_file(base)
        elif base.is_dir():
            stack: list[Path] = [base]
            done = False
            while stack and not done:
                if time.monotonic() > deadline:
                    timed_out = True
                    break
                cur = stack.pop()
                try:
                    with os.scandir(cur) as it:
                        entries = list(it)
                except OSError:
                    continue
                dirs: list[Path] = []
                files: list[os.DirEntry[str]] = []
                for ent in entries:
                    try:
                        is_dir = ent.is_dir(follow_symlinks=False)
                    except OSError:
                        continue
                    if is_dir:
                        if ent.name not in BRIDGE_SKIP_DIRS:
                            dirs.append(Path(ent.path))
                    else:
                        files.append(ent)
                files.sort(key=lambda e: e.name.lower())
                for ent in files:
                    if time.monotonic() > deadline:
                        timed_out = True
                        done = True
                        break
                    if glob_filter and not fnmatch.fnmatch(ent.name.lower(), glob_filter):
                        continue
                    try:
                        st_size = ent.stat(follow_symlinks=False).st_size
                    except OSError:
                        continue
                    if search_file(Path(ent.path), known_size=st_size):
                        done = True
                        break
                dirs.sort(key=lambda d: d.name.lower(), reverse=True)
                stack.extend(dirs)
        else:
            raise FileNotFoundError(f"路径不存在：{args.get('path', '.')}")

    if not hits:
        return "搜索超时（15s），未在已扫描文件中找到匹配，请指定更精确的子目录缩小范围。" if timed_out else "未找到匹配内容。"
    out = "\n".join(hits)
    if len(hits) >= max_results:
        out += f"\n...（已达上限 {max_results} 条）"
    elif timed_out:
        out += "\n...（已达 15s 扫描保护上限，可指定子目录缩小范围）"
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


def _normalize_eol(s: str, eol: str) -> str:
    return s.replace("\r\n", "\n").replace("\r", "\n").replace("\n", eol)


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
    file_eol = "\r\n" if "\r\n" in text else "\n"
    match_target = target
    match_replacement = replacement
    count = text.count(match_target)
    if count == 0:
        norm_target = _normalize_eol(target, file_eol)
        if norm_target != target:
            count = text.count(norm_target)
            if count > 0:
                match_target = norm_target
                match_replacement = _normalize_eol(replacement, file_eol)
    elif file_eol == "\r\n" and "\n" in match_replacement and "\r\n" not in match_replacement:
        match_replacement = _normalize_eol(match_replacement, "\r\n")
    if count == 0:
        raise ValueError("未在文件中找到完全匹配的 `target` 文本，请先读取文件确认上下文和缩进。")
    if count > 1 and not replace_all:
        raise ValueError(f"`target` 在文件中匹配了 {count} 处，请补充更多上下文使其唯一，或传 replace_all=true。")

    new_text = text.replace(match_target, match_replacement) if replace_all else text.replace(match_target, match_replacement, 1)
    fp.write_bytes(new_text.encode(enc))
    rel = _display_path(root, fp)
    replaced_n = count if replace_all else 1
    return f"已修改 {rel}（替换 {replaced_n} 处，总字符数 {len(text)} -> {len(new_text)}，编码={enc}）。"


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


def _kill_process_tree(proc: subprocess.Popen[Any]) -> None:
    """Terminate a child command AND its entire descendant process tree (prevents orphan 100%-CPU zombies)."""
    if proc.poll() is not None:
        return
    if os.name == "nt":
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=8,
                **_subprocess_platform_kwargs(True),
            )
        except Exception:
            pass
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except Exception:
            pass
    try:
        if proc.poll() is None:
            proc.kill()
    except Exception:
        pass


def _cleanup_active_procs() -> None:
    with _ACTIVE_PROCS_LOCK:
        procs = list(_ACTIVE_PROCS)
    for p in procs:
        _kill_process_tree(p)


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
    if os.name != "nt":
        plat_kw["start_new_session"] = True

    t0 = time.monotonic()
    if shell_name in ("git-bash", "bash", "sh") and shell_exe:
        popen_args: Any = [shell_exe, "-c", command]
        use_shell = False
    elif shell_name in ("powershell", "pwsh") and shell_exe:
        popen_args = [shell_exe, "-NoProfile", "-Command", command]
        use_shell = False
    else:
        popen_args = command
        use_shell = True

    proc = subprocess.Popen(
        popen_args,
        shell=use_shell,
        cwd=str(cwd),
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        **plat_kw,
    )
    with _ACTIVE_PROCS_LOCK:
        _ACTIVE_PROCS.add(proc)
    try:
        raw_out, raw_err = proc.communicate(timeout=timeout_sec)
    except subprocess.TimeoutExpired:
        _kill_process_tree(proc)
        try:
            proc.communicate(timeout=2)
        except Exception:
            pass
        raise TimeoutError(f"命令执行超过 {timeout_sec} 秒已强行终止整棵子进程树。")
    except BaseException:
        _kill_process_tree(proc)
        raise
    finally:
        with _ACTIVE_PROCS_LOCK:
            _ACTIVE_PROCS.discard(proc)

    elapsed = round(time.monotonic() - t0, 2)
    out_txt = decode_cmd_bytes(raw_out)
    err_txt = decode_cmd_bytes(raw_err)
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
    explicit_agent_id = str(args.get("agent_id") or "").strip()
    effort = str(args.get("reasoning_effort") or "").strip().lower()
    valid_efforts = {"off", "low", "medium", "high", "xhigh", "max", "ultra", "persistent"}

    raw_model = str(args.get("model") or "").strip()
    if "@" in raw_model:
        m_head, m_tail = raw_model.rsplit("@", 1)
        if m_tail.strip().lower() in valid_efforts:
            raw_model = m_head.strip()
            if not effort:
                effort = m_tail.strip().lower()

    provider_id = (os.environ.get("ALMA_ACP_PROVIDER_ID") or "").strip()
    if raw_model and ":" not in raw_model and not provider_id:
        try:
            _op0 = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with _op0.open(f"{api_url}/api/threads/{urllib.parse.quote(thread_id, safe='')}", timeout=3) as _tr:
                _td = json.loads(_tr.read().decode("utf-8", errors="replace"))
            _tm = str((_td.get("thread") or _td).get("model") or "")
            if ":" in _tm:
                provider_id = _tm.split(":", 1)[0].strip()
        except Exception:
            pass
    if raw_model and ":" not in raw_model and provider_id:
        raw_model = f"{provider_id}:{raw_model}"

    # 读取 Alma 托管角色配置：ACP 供应商模型直接走 model 会被普通校验回落到父会话模型，需映射到绑定角色 agent_id
    profiles: list[dict[str, Any]] = []
    try:
        _op_p = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with _op_p.open(f"{api_url}/api/settings", timeout=2) as _sr:
            _sd = json.loads(_sr.read().decode("utf-8", errors="replace"))
        _raw_profiles = ((_sd.get("agents") or {}).get("profiles")) or []
        if isinstance(_raw_profiles, list):
            profiles = [p for p in _raw_profiles if isinstance(p, dict) and p.get("enabled") is not False]
    except Exception:
        profiles = []

    profile_by_id = {str(p.get("id") or "").strip(): p for p in profiles if str(p.get("id") or "").strip()}
    resolved_agent_id = ""
    if explicit_agent_id:
        resolved_agent_id = explicit_agent_id
    elif subagent_type in profile_by_id:
        resolved_agent_id = subagent_type
    elif raw_model:
        target_provider = raw_model.split(":", 1)[0].strip() if ":" in raw_model else ""
        is_acp_model = bool(target_provider and provider_id and target_provider == provider_id)
        if not is_acp_model and target_provider:
            try:
                _op_pv = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                with _op_pv.open(f"{api_url}/api/providers", timeout=2) as _pr:
                    _pd = json.loads(_pr.read().decode("utf-8", errors="replace"))
                _plist = _pd if isinstance(_pd, list) else (_pd.get("providers") or _pd.get("data") or [])
                for _pv in _plist:
                    if isinstance(_pv, dict) and str(_pv.get("id") or "") == target_provider:
                        if str(_pv.get("type") or "").lower() == "acp":
                            is_acp_model = True
                        break
            except Exception:
                pass
        if is_acp_model:
            matched = [p for p in profiles if str(p.get("model") or "").strip() == raw_model]
            if matched:
                preferred = next((p for p in matched if str(p.get("id") or "") == "developer"), matched[0])
                resolved_agent_id = str(preferred.get("id") or "").strip()

    task_args: dict[str, Any] = {
        "description": description,
        "prompt": prompt,
    }
    if resolved_agent_id:
        task_args["agent_id"] = resolved_agent_id
        pinned = str((profile_by_id.get(resolved_agent_id) or {}).get("model") or "").strip()
        if raw_model and raw_model != pinned:
            task_args["model"] = raw_model
    else:
        task_args["subagent_type"] = subagent_type
        if raw_model:
            task_args["model"] = raw_model
    if effort in valid_efforts:
        task_args["reasoning_effort"] = effort
    resume_id = str(args.get("resume") or "").strip()
    if resume_id:
        task_args["resume"] = resume_id
    raw_max_steps = args.get("max_steps")
    if raw_max_steps is not None:
        try:
            ms = int(raw_max_steps)
            if ms > 0:
                task_args["max_steps"] = max(10, min(500, ms))
        except (TypeError, ValueError):
            pass
    if args.get("run_in_background") is True:
        task_args["run_in_background"] = True

    acp_call_id = str(args.get("_acp_tool_call_id") or "").strip()
    ctx_obj: dict[str, Any] = {
        "threadId": thread_id,
        "source": "acp-native-task",
    }
    if acp_call_id:
        ctx_obj["toolCallId"] = acp_call_id
    payload = json.dumps(
        {
            "name": "Task",
            "args": task_args,
            "context": ctx_obj,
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
        with opener.open(req, timeout=1800) as resp:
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


def tool_alma_task_output(args: dict[str, Any]) -> str:
    task_id = str(args.get("task_id") or "").strip()
    if not task_id:
        raise ValueError("参数 `task_id` 不能为空。")
    api_url = _resolve_alma_api_url()
    if not api_url:
        raise RuntimeError("未检测到本机 Alma 本地服务地址（ALMA_API_URL）。")
    thread_id = (os.environ.get("ALMA_THREAD_ID") or "").strip() or "cli"
    block = bool(args.get("block", True))
    try:
        timeout_ms = int(args.get("timeout", 60000))
    except (TypeError, ValueError):
        timeout_ms = 60000
    timeout_ms = max(0, min(600000, timeout_ms))

    payload = json.dumps(
        {
            "name": "TaskOutput",
            "args": {
                "task_id": task_id,
                "block": block,
                "timeout": timeout_ms,
            },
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
    http_timeout = min(630.0, max(20.0, (timeout_ms / 1000.0 if block else 5.0) + 25.0))
    try:
        with opener.open(req, timeout=http_timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:500]
        raise RuntimeError(f"Alma TaskOutput 调用失败（HTTP {exc.code}）：{detail}") from exc
    if isinstance(data, dict) and data.get("error"):
        raise RuntimeError(f"Alma TaskOutput 执行失败：{data['error']}")
    res = data.get("result") if isinstance(data, dict) else data
    if isinstance(res, dict):
        return json.dumps(res, ensure_ascii=False, indent=2)
    return str(res or "")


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
        if tool == "workpc_alma_task_output":
            return True, tool_alma_task_output(args)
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


def _daemon_state_dir() -> Path:
    custom = (os.environ.get("AGY_BRIDGE_STATE_DIR") or "").strip()
    if custom:
        return Path(custom).expanduser().resolve()
    return Path.home() / ".config" / "agy-mcp-remote" / "daemons"


def _daemon_key(base_url: str, machine_name: str) -> str:
    raw = f"{base_url.strip().rstrip('/').lower()}|{(machine_name or '').strip().lower()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]


def _daemon_paths(base_url: str, machine_name: str) -> tuple[str, Path, Path, Path]:
    key = _daemon_key(base_url, machine_name)
    sdir = _daemon_state_dir()
    return key, sdir / f"daemon-{key}.json", sdir / f"daemon-{key}.lock", sdir / f"daemon-{key}.pid"


def _current_script_info() -> tuple[str, float]:
    try:
        p = Path(__file__).resolve()
        if p.is_file():
            return str(p), float(p.stat().st_mtime)
    except Exception:
        pass
    return "", 0.0


def _write_json_private(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        try:
            os.chmod(path.parent, 0o700)
        except OSError:
            pass
    payload = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{uuid.uuid4().hex[:6]}.tmp")
    try:
        if os.name != "nt":
            fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            try:
                os.write(fd, payload)
            finally:
                os.close(fd)
        else:
            tmp.write_bytes(payload)
        for attempt in range(4):
            try:
                os.replace(tmp, path)
                break
            except PermissionError:
                if attempt == 3:
                    raise
                time.sleep(0.03 * (attempt + 1))
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def _read_json_safe(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _acquire_daemon_lock(lock_path: Path) -> Any:
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    f = open(lock_path, "a+b")
    try:
        if os.name == "nt":
            import msvcrt

            f.seek(0, os.SEEK_END)
            if f.tell() == 0:
                f.write(b"0")
                f.flush()
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return f
    except Exception:
        try:
            f.close()
        except Exception:
            pass
        return None


def _release_daemon_lock(lock_handle: Any) -> None:
    if lock_handle is None:
        return
    try:
        if os.name == "nt":
            import msvcrt

            lock_handle.seek(0)
            msvcrt.locking(lock_handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(lock_handle.fileno(), fcntl.LOCK_UN)
    except Exception:
        pass
    try:
        lock_handle.close()
    except Exception:
        pass


def _is_daemon_lock_held(lock_path: Path) -> bool:
    if not lock_path.exists():
        return False
    h = _acquire_daemon_lock(lock_path)
    if h is None:
        return True
    _release_daemon_lock(h)
    return False


def _daemon_python_executable() -> str:
    exe = sys.executable or "python3"
    if os.name == "nt":
        cand = Path(exe).with_name("pythonw.exe")
        if cand.is_file():
            return str(cand)
    return exe


def _spawn_background_daemon(script_path: str, state_path: Path) -> bool:
    if not script_path or not Path(script_path).is_file():
        return False
    cmd = [_daemon_python_executable(), script_path, "--bridge-daemon", "--state-file", str(state_path)]
    kwargs: dict[str, Any] = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
    }
    if os.name == "nt":
        kwargs["creationflags"] = (
            getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
            | getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        )
    else:
        kwargs["start_new_session"] = True
    try:
        subprocess.Popen(cmd, **kwargs)
        return True
    except Exception:
        return False


def ensure_keepalive_daemon(
    base_url: str,
    token: str,
    root: Path,
    *,
    machine_name: str = "",
    allow_exec: bool = True,
    shell_opt: str = "auto",
    spawn_if_needed: bool = True,
) -> Path | None:
    """Persist latest workspace/config to a private state file and lazily ensure a single silent
    background keep-alive bridge daemon is running (auto-reconnecting & hot-switching workspace root)."""
    clean_url = (base_url or "").strip().rstrip("/")
    clean_tok = (token or "").strip()
    if not clean_url or not clean_tok:
        return None
    hostname = socket.gethostname()
    clean_host = hostname[:-6] if hostname.lower().endswith(".local") else hostname
    mname = (machine_name or "").strip() or clean_host
    key, state_path, lock_path, pid_path = _daemon_paths(clean_url, mname)
    script_path, script_mtime = _current_script_info()
    state = {
        "version": 1,
        "bridge_id": f"keepalive-{key}",
        "base_url": clean_url,
        "token": clean_tok,
        "machine_name": mname,
        "root": str(root),
        "allow_exec": bool(allow_exec),
        "shell_opt": shell_opt or "auto",
        "script_path": script_path,
        "script_mtime": script_mtime,
        "stop_requested": False,
        "updated_at": time.time(),
    }
    try:
        _write_json_private(state_path, state)
    except Exception:
        return None

    if not spawn_if_needed or not script_path:
        return state_path

    running = _is_daemon_lock_held(lock_path)
    if running:
        pid_info = _read_json_safe(pid_path) or {}
        old_mtime = float(pid_info.get("script_mtime") or 0.0)
        old_script = str(pid_info.get("script_path") or "")
        # If the user upgraded this script file, let the old daemon gracefully hand off and spawn the new one
        if old_script == script_path and old_mtime > 0 and abs(script_mtime - old_mtime) > 0.5:
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline and _is_daemon_lock_held(lock_path):
                time.sleep(0.1)
            if not _is_daemon_lock_held(lock_path):
                _spawn_background_daemon(script_path, state_path)
        return state_path

    _spawn_background_daemon(script_path, state_path)
    return state_path


def _detect_remote_target_machine(root: Path | None, explicit_target: str = "") -> str:
    val = (explicit_target or "").strip()
    if val:
        return val[:64]
    if root is None:
        return ""
    cur = root
    for _ in range(3):
        cfg = cur / ".agy-remote-target.json"
        if cfg.is_file():
            data = _read_json_safe(cfg) or {}
            cand = str(data.get("target_machine") or data.get("machine") or "").strip()
            if cand:
                return cand[:64]
        if cur.parent == cur:
            break
        cur = cur.parent
    return ""


class EmbeddedBridge:
    """Automatic local tool bridge embedded directly inside work_acp.py (supports both scoped per-session
    and persistent auto-reconnecting keep-alive daemon modes)."""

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
        ephemeral: bool = True,
        fixed_bridge_id: str | None = None,
        keepalive_daemon: bool = True,
        state_file: Path | None = None,
        target_machine: str = "",
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token.strip()
        self.enabled = enabled
        self.fixed_root = Path(fixed_root).expanduser().resolve() if fixed_root else None
        self.allow_exec = allow_exec
        self.shell_opt = shell_opt or "auto"
        self.ephemeral = bool(ephemeral)
        self.keepalive_daemon = bool(keepalive_daemon) and self.ephemeral
        self.state_file = state_file
        self._explicit_target = (target_machine or "").strip()
        self._delegate_to: str = _detect_remote_target_machine(self.fixed_root, self._explicit_target)
        self.bridge_id = (fixed_bridge_id or "").strip() or uuid.uuid4().hex[:12]
        self.hostname = socket.gethostname()
        clean_host = self.hostname[:-6] if self.hostname.lower().endswith(".local") else self.hostname
        self.machine_name = (machine_name or "").strip() or clean_host
        self.os_name = f"{platform.system()} {platform.release()}".strip()
        try:
            self.shell_name, self.shell_exe = resolve_shell(self.shell_opt)
        except Exception:
            self.shell_name, self.shell_exe = ("cmd" if os.name == "nt" else "sh"), None

        self._http_pool = http_pool or _KeepAlivePool(self.base_url)
        self._owns_pool = http_pool is None
        self._executor = ThreadPoolExecutor(max_workers=4)
        self._lock = threading.Lock()
        self._acp_id: str = ""
        self._root: Path | None = self.fixed_root
        self._started = False
        self._stopped = False
        self._stop_event = threading.Event()
        self._ready_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._daemon_synced_root: Path | None = None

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
            "ephemeral": "1" if self.ephemeral else "0",
            "wait": str(max(0, int(wait_sec))),
        }
        if batch:
            params["batch"] = "1"
        if acp_id:
            params["acp_id"] = acp_id
        with self._lock:
            dt = self._delegate_to
        if dt and self.ephemeral:
            params["delegate_to"] = dt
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
        unauth_streak = 0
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
                req_start = time.monotonic()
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
                    # Sleep/wake recovery: if wall-clock jumped well past poll timeout, drop stale pooled sockets
                    if (time.monotonic() - req_start) > 45.0:
                        _KeepAlivePool._safe_close(poll_conn)
                        poll_conn = None
                        self._http_pool.close_all()
                    backoff = 1.0
                    unauth_streak = 0
                    self._ready_event.set()
                    if status == 204 or not raw:
                        continue
                    self._dispatch_poll_payload(raw)
                except urllib.error.HTTPError as e:
                    _KeepAlivePool._safe_close(poll_conn)
                    poll_conn = None
                    if e.code == 401:
                        if not self.ephemeral and self.state_file is not None:
                            # Persistent daemon: check if token was rotated in state file before giving up
                            st = _read_json_safe(self.state_file)
                            new_tok = str((st or {}).get("token") or "").strip()
                            if new_tok and new_tok != self.token:
                                with self._lock:
                                    self.token = new_tok
                                unauth_streak = 0
                                backoff = 1.0
                                continue
                            unauth_streak += 1
                            if unauth_streak < 20:
                                self._stop_event.wait(15.0)
                                continue
                        sys.stderr.write("[work_acp] 内置桥接鉴权失败（HTTP 401），已停止自动桥接。\n")
                        sys.stderr.flush()
                        self._ready_event.set()
                        return
                    self._http_pool.close_all()
                    self._stop_event.wait(backoff)
                    backoff = min(10.0, backoff * 1.5)
                except Exception:
                    _KeepAlivePool._safe_close(poll_conn)
                    poll_conn = None
                    self._http_pool.close_all()
                    self._stop_event.wait(backoff)
                    backoff = min(10.0, backoff * 1.5)
        finally:
            _KeepAlivePool._safe_close(poll_conn)

    def _sync_keepalive_daemon_async(self, root: Path) -> None:
        if not self.keepalive_daemon:
            return
        with self._lock:
            if self._daemon_synced_root == root:
                return
            self._daemon_synced_root = root
            tok = self.token
            allow_exec = self.allow_exec
            shell_opt = self.shell_opt
            mname = self.machine_name
            base_url = self.base_url
        try:
            self._executor.submit(
                ensure_keepalive_daemon,
                base_url,
                tok,
                root,
                machine_name=mname,
                allow_exec=allow_exec,
                shell_opt=shell_opt,
                spawn_if_needed=True,
            )
        except Exception:
            pass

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
        detected_delegate = _detect_remote_target_machine(picked, self._explicit_target) if self.ephemeral else ""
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
            if detected_delegate != self._delegate_to:
                self._delegate_to = detected_delegate
                need_register = True
            if not self._started:
                self._started = True
                need_register = True
                need_start_thread = True
            cur_acp = self._acp_id
            cur_root = self._root
            cur_delegate = self._delegate_to

        if cur_root is not None and not cur_delegate:
            self._sync_keepalive_daemon_async(cur_root)

        if need_register and cur_root is not None:
            if self._register_once(cur_root, cur_acp):
                self._ready_event.set()

        if need_start_thread:
            t = threading.Thread(target=self._poll_loop, daemon=True)
            self._thread = t
            t.start()

        if wait_ready_sec > 0 and not self._ready_event.is_set():
            self._ready_event.wait(timeout=wait_ready_sec)

    def update_runtime_config(
        self,
        *,
        root: Path | None = None,
        token: str | None = None,
        allow_exec: bool | None = None,
        shell_opt: str | None = None,
    ) -> bool:
        """Hot-update workspace root / token / exec settings for a running keep-alive daemon."""
        changed = False
        with self._lock:
            if self._stopped:
                return False
            if root is not None and root.is_dir() and self._root != root:
                self._root = root
                changed = True
            if isinstance(token, str) and token.strip() and token.strip() != self.token:
                self.token = token.strip()
                changed = True
            if allow_exec is not None and bool(allow_exec) != self.allow_exec:
                self.allow_exec = bool(allow_exec)
                changed = True
            if isinstance(shell_opt, str) and shell_opt.strip() and shell_opt.strip() != self.shell_opt:
                self.shell_opt = shell_opt.strip()
                try:
                    self.shell_name, self.shell_exe = resolve_shell(self.shell_opt)
                except Exception:
                    pass
                changed = True
            cur_root = self._root
            cur_acp = self._acp_id
        if changed and cur_root is not None:
            self._register_once(cur_root, cur_acp)
        return changed

    def stop(self, *, disconnect: bool = True) -> None:
        with self._lock:
            was_started = self._started
            if self._stopped:
                return
            self._stopped = True
            acp_id = self._acp_id
        self._stop_event.set()
        self._ready_event.set()
        if was_started and disconnect:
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
            _cleanup_active_procs()
        except Exception:
            pass
        try:
            self._executor.shutdown(wait=False)
        except Exception:
            pass
        if self._owns_pool:
            self._http_pool.close_all()


def run_bridge_daemon(
    *,
    state_file: Path | None = None,
    base_url: str = "",
    token: str = "",
    root_dir: str = "",
    machine_name: str = "",
    allow_exec: bool = True,
    shell_opt: str = "auto",
) -> int:
    """Run the persistent, auto-reconnecting keep-alive local tool bridge daemon."""
    if state_file is not None:
        st = _read_json_safe(state_file)
        if not st:
            sys.stderr.write(f"[work_acp] 常驻桥接状态文件不存在或无效：{state_file}\n")
            return 2
        base_url = str(st.get("base_url") or base_url).strip().rstrip("/")
        token = str(st.get("token") or token).strip()
        root_dir = str(st.get("root") or root_dir or os.getcwd()).strip()
        machine_name = str(st.get("machine_name") or machine_name).strip()
        allow_exec = bool(st.get("allow_exec", allow_exec))
        shell_opt = str(st.get("shell_opt") or shell_opt or "auto").strip()
    else:
        base_url = (base_url or "").strip().rstrip("/")
        token = (token or "").strip()
        root_dir = (root_dir or os.getcwd()).strip()
        if not base_url or not token:
            sys.stderr.write("[work_acp] 启动常驻桥接需要提供服务地址与访问密钥。\n")
            return 2

    hostname = socket.gethostname()
    clean_host = hostname[:-6] if hostname.lower().endswith(".local") else hostname
    mname = machine_name or clean_host
    key, default_state_path, lock_path, pid_path = _daemon_paths(base_url, mname)
    active_state_path = state_file or default_state_path
    my_script_path, my_script_mtime = _current_script_info()

    lock_handle = _acquire_daemon_lock(lock_path)
    if lock_handle is None:
        return 0

    root_path = Path(root_dir).expanduser().resolve()
    if not root_path.is_dir():
        root_path = Path.cwd().resolve()

    if state_file is None:
        try:
            _write_json_private(
                active_state_path,
                {
                    "version": 1,
                    "bridge_id": f"keepalive-{key}",
                    "base_url": base_url,
                    "token": token,
                    "machine_name": mname,
                    "root": str(root_path),
                    "allow_exec": bool(allow_exec),
                    "shell_opt": shell_opt,
                    "script_path": my_script_path,
                    "script_mtime": my_script_mtime,
                    "stop_requested": False,
                    "updated_at": time.time(),
                },
            )
        except Exception:
            pass

    def _write_pid(cur_root: Path) -> None:
        try:
            _write_json_private(
                pid_path,
                {
                    "pid": os.getpid(),
                    "bridge_id": f"keepalive-{key}",
                    "base_url": base_url,
                    "machine_name": mname,
                    "root": str(cur_root),
                    "script_path": my_script_path,
                    "script_mtime": my_script_mtime,
                    "started_at": time.time(),
                },
            )
        except Exception:
            pass

    _write_pid(root_path)
    bridge = EmbeddedBridge(
        base_url,
        token,
        enabled=True,
        fixed_root=None,
        machine_name=mname,
        allow_exec=allow_exec,
        shell_opt=shell_opt,
        ephemeral=False,
        fixed_bridge_id=f"keepalive-{key}",
        keepalive_daemon=False,
        state_file=active_state_path,
    )

    disconnect_on_exit = {"value": True}

    def _on_sig(_signum: int, _frame: Any) -> None:
        bridge._stop_event.set()

    signal.signal(signal.SIGINT, _on_sig)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _on_sig)

    last_mtime_ns = 0
    try:
        last_mtime_ns = active_state_path.stat().st_mtime_ns
    except OSError:
        pass

    def _watch_state() -> None:
        nonlocal last_mtime_ns
        while not bridge._stop_event.is_set():
            bridge._stop_event.wait(1.0)
            if bridge._stop_event.is_set():
                break
            try:
                cur_mtime_ns = active_state_path.stat().st_mtime_ns
            except OSError:
                continue
            if cur_mtime_ns == last_mtime_ns:
                continue
            last_mtime_ns = cur_mtime_ns
            st_now = _read_json_safe(active_state_path)
            if not st_now:
                continue
            if st_now.get("stop_requested"):
                disconnect_on_exit["value"] = True
                bridge._stop_event.set()
                return
            # Graceful upgrade handoff if the script file on disk was replaced with a newer copy
            st_script = str(st_now.get("script_path") or "")
            st_mtime = float(st_now.get("script_mtime") or 0.0)
            if my_script_path and st_script == my_script_path and st_mtime > 0 and abs(st_mtime - my_script_mtime) > 0.5:
                disconnect_on_exit["value"] = False
                bridge._stop_event.set()
                return
            raw_root = str(st_now.get("root") or "").strip()
            new_root: Path | None = None
            if raw_root:
                try:
                    cand = Path(raw_root).expanduser().resolve()
                    if cand.is_dir():
                        new_root = cand
                except Exception:
                    pass
            changed = bridge.update_runtime_config(
                root=new_root,
                token=str(st_now.get("token") or "").strip() or None,
                allow_exec=bool(st_now.get("allow_exec", bridge.allow_exec)),
                shell_opt=str(st_now.get("shell_opt") or "").strip() or None,
            )
            if changed and new_root is not None:
                _write_pid(new_root)

    watcher = threading.Thread(target=_watch_state, daemon=True)
    watcher.start()
    try:
        bridge.ensure_attached("", str(root_path), wait_ready_sec=0.0)
        if bridge._thread is not None:
            while bridge._thread.is_alive() and not bridge._stop_event.is_set():
                bridge._thread.join(timeout=1.0)
    finally:
        bridge.stop(disconnect=disconnect_on_exit["value"])
        try:
            if pid_path.exists():
                cur_pid = (_read_json_safe(pid_path) or {}).get("pid")
                if cur_pid == os.getpid():
                    pid_path.unlink()
        except OSError:
            pass
        _release_daemon_lock(lock_handle)
    return 0


def cmd_bridge_status() -> int:
    sdir = _daemon_state_dir()
    files = sorted(sdir.glob("daemon-*.json")) if sdir.is_dir() else []
    if not files:
        print("当前本机没有配置过常驻保活桥接。")
        return 0
    any_running = False
    for sf in files:
        st = _read_json_safe(sf) or {}
        key = sf.stem.replace("daemon-", "", 1)
        lock_path = sdir / f"daemon-{key}.lock"
        pid_path = sdir / f"daemon-{key}.pid"
        running = _is_daemon_lock_held(lock_path)
        pid_info = _read_json_safe(pid_path) or {}
        if running:
            any_running = True
        status_str = f"运行中 (PID={pid_info.get('pid', '?')})" if running else "未运行"
        print(
            f"- [{status_str}] machine={st.get('machine_name', '')} | "
            f"url={st.get('base_url', '')} | root={pid_info.get('root') or st.get('root', '')}"
        )
    return 0 if any_running else 1


def cmd_bridge_stop() -> int:
    sdir = _daemon_state_dir()
    files = sorted(sdir.glob("daemon-*.json")) if sdir.is_dir() else []
    stopped = 0
    for sf in files:
        st = _read_json_safe(sf) or {}
        key = sf.stem.replace("daemon-", "", 1)
        lock_path = sdir / f"daemon-{key}.lock"
        pid_path = sdir / f"daemon-{key}.pid"
        if not _is_daemon_lock_held(lock_path):
            continue
        st["stop_requested"] = True
        st["updated_at"] = time.time()
        try:
            _write_json_private(sf, st)
        except Exception:
            pass
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline and _is_daemon_lock_held(lock_path):
            time.sleep(0.1)
        if _is_daemon_lock_held(lock_path):
            pid = int((_read_json_safe(pid_path) or {}).get("pid") or 0)
            if pid > 0:
                try:
                    os.kill(pid, signal.SIGTERM)
                except OSError:
                    pass
                time.sleep(0.3)
        stopped += 1
    if stopped:
        print(f"已停止 {stopped} 个后台常驻保活桥接。")
    else:
        print("当前没有运行中的后台常驻保活桥接。")
    return 0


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
        extra_headers: dict[str, str] = {"Content-Type": "application/json"}
        body = payload
        if len(payload) >= 65536:
            compressed = gzip.compress(payload, compresslevel=6)
            if len(compressed) < len(payload):
                body = compressed
                extra_headers["Content-Encoding"] = "gzip"
        req = urllib.request.Request(
            f"{self.base_url}/api/acp/sessions/{self.acp_id}/send",
            data=body,
            headers=self._headers(extra_headers),
            method="POST",
        )
        timeout = max(8.0, min(60.0, 8.0 + len(body) / (256 * 1024)))
        try:
            self._urlopen_retry(req, timeout=timeout, attempts=3)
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


class _StreamChunkCoalescer:
    """Coalesce rapid consecutive agent_thought_chunk / agent_message_chunk frames over a short window
    (default 120ms) so ACP desktop UIs (e.g. Alma on Windows) don't re-layout 40+ times/sec, while
    preserving strict ordering and zero dropped or truncated characters."""

    def __init__(self, emit_fn: Any, interval_sec: float = 0.12, max_chars: int = 4096) -> None:
        self._emit = emit_fn
        self._interval = max(0.0, float(interval_sec))
        self._max_chars = max(256, int(max_chars))
        self._lock = threading.Lock()
        self._key: tuple[str, str] | None = None
        self._template: dict[str, Any] | None = None
        self._parts: list[str] = []
        self._char_count = 0
        self._timer: threading.Timer | None = None
        self._closed = False

    def _cancel_timer_locked(self) -> None:
        if self._timer is not None:
            try:
                self._timer.cancel()
            except Exception:
                pass
            self._timer = None

    def _pop_merged_locked(self) -> str | None:
        self._cancel_timer_locked()
        if not self._parts or self._template is None:
            self._key = None
            self._template = None
            self._parts.clear()
            self._char_count = 0
            return None
        merged_text = "".join(self._parts)
        frame = dict(self._template)
        params = dict(frame["params"])
        upd = dict(params["update"])
        content = dict(upd["content"])
        content["text"] = merged_text
        upd["content"] = content
        params["update"] = upd
        frame["params"] = params
        self._key = None
        self._template = None
        self._parts.clear()
        self._char_count = 0
        return json.dumps(frame, ensure_ascii=False, separators=(",", ":"))

    def flush(self) -> None:
        with self._lock:
            payload = self._pop_merged_locked()
        if payload is not None:
            self._emit(payload)

    def push(self, raw_json: str) -> None:
        if self._interval <= 0.0 or (
            '"agent_thought_chunk"' not in raw_json and '"agent_message_chunk"' not in raw_json
        ):
            self.flush()
            self._emit(raw_json)
            return
        try:
            obj = json.loads(raw_json)
        except Exception:
            self.flush()
            self._emit(raw_json)
            return
        if not (isinstance(obj, dict) and obj.get("method") == "session/update" and "id" not in obj):
            self.flush()
            self._emit(raw_json)
            return
        params = obj.get("params")
        upd = params.get("update") if isinstance(params, dict) else None
        utype = upd.get("sessionUpdate") if isinstance(upd, dict) else None
        content = upd.get("content") if isinstance(upd, dict) else None
        sid = params.get("sessionId") if isinstance(params, dict) else None
        if (
            utype not in ("agent_thought_chunk", "agent_message_chunk")
            or not isinstance(sid, str)
            or not isinstance(content, dict)
            or content.get("type") != "text"
            or not isinstance(content.get("text"), str)
        ):
            self.flush()
            self._emit(raw_json)
            return

        delta = content["text"]
        key = (sid, utype)
        to_emit: list[str] = []
        with self._lock:
            if self._closed:
                to_emit.append(raw_json)
            else:
                if self._key is not None and self._key != key:
                    prev = self._pop_merged_locked()
                    if prev is not None:
                        to_emit.append(prev)
                if self._key is None:
                    self._key = key
                    self._template = obj
                self._parts.append(delta)
                self._char_count += len(delta)
                if self._char_count >= self._max_chars:
                    cur = self._pop_merged_locked()
                    if cur is not None:
                        to_emit.append(cur)
                elif self._timer is None:
                    t = threading.Timer(self._interval, self.flush)
                    t.daemon = True
                    self._timer = t
                    t.start()
        for item in to_emit:
            self._emit(item)

    def close(self) -> None:
        with self._lock:
            self._closed = True
            payload = self._pop_merged_locked()
        if payload is not None:
            self._emit(payload)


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

    try:
        coalesce_ms = max(0.0, float(os.environ.get("AGY_STREAM_COALESCE_MS", "120")))
    except ValueError:
        coalesce_ms = 120.0
    coalescer = _StreamChunkCoalescer(write_stdout, interval_sec=coalesce_ms / 1000.0)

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
        coalescer.push(raw_json)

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
                err_s = str(exc)
                if client.stop_event.is_set() or "HTTP 404" in err_s or "HTTP 410" in err_s:
                    break
                continue
    except KeyboardInterrupt:
        pass
    finally:
        coalescer.close()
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
    parser.add_argument(
        "--target-machine",
        default=(os.environ.get("AGY_TARGET_MACHINE") or ""),
        help="Optional default remote machine name to control from this local UI (or set .agy-remote-target.json)",
    )
    parser.add_argument(
        "--no-keepalive",
        action="store_true",
        default=_env_truthy("AGY_BRIDGE_NO_KEEPALIVE"),
        help="Keep bridge scoped only to the current session without spawning a background keep-alive daemon",
    )
    parser.add_argument("--bridge-start", action="store_true", help="Start the background keep-alive bridge immediately and exit")
    parser.add_argument("--bridge-status", action="store_true", help="Show local background keep-alive bridge status and exit")
    parser.add_argument("--bridge-stop", action="store_true", help="Stop the local background keep-alive bridge and exit")
    parser.add_argument("--bridge-daemon", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--state-file", default=None, help=argparse.SUPPRESS)
    args = parser.parse_args()

    if args.bridge_status:
        return cmd_bridge_status()
    if args.bridge_stop:
        return cmd_bridge_stop()
    if args.bridge_daemon:
        sf = Path(args.state_file).expanduser().resolve() if args.state_file else None
        return run_bridge_daemon(
            state_file=sf,
            base_url=args.url,
            token=args.token,
            root_dir=args.bridge_root or args.cwd,
            machine_name=args.bridge_name,
            allow_exec=not args.no_exec,
            shell_opt=args.shell,
        )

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

    if args.bridge_start:
        root_p = Path(args.bridge_root or args.cwd).expanduser().resolve()
        sp = ensure_keepalive_daemon(
            base_url,
            token,
            root_p,
            machine_name=args.bridge_name,
            allow_exec=not args.no_exec,
            shell_opt=args.shell,
            spawn_if_needed=True,
        )
        if sp is None:
            sys.stderr.write("错误：无法启动后台常驻保活桥接。\n")
            return 1
        time.sleep(0.35)
        return cmd_bridge_status()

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
        keepalive_daemon=not args.no_keepalive,
        target_machine=args.target_machine,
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
