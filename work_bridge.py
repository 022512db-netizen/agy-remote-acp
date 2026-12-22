#!/usr/bin/env python3
"""Work-PC local tool bridge for agy-remote-acp.

Pure Python 3.8+ standard library (zero pip dependencies).
Connects outbound via standard HTTPS long-polling (no listening ports, no VPN/proxy needed)
and restricts all file/command operations strictly within the specified --root directory.

Usage:
  export AGY_MCP_URL="https://agy.example.com"
  export AGY_MCP_TOKEN="your_access_token"
  python work_bridge.py --root /path/to/your/project
  python work_bridge.py --root /path/to/project
  python work_bridge.py --root "C:\\your-project" --no-exec   # disable shell commands
"""

from __future__ import annotations

import argparse
import fnmatch
import getpass
import json
import os
import platform
import re
import shutil
import socket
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

DEFAULT_SERVER = ""
SKIP_DIRS = {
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


def log(msg: str) -> None:
    ts = time.strftime("%H:%M:%S")
    print(f"[{ts}] {msg}", flush=True)


def safe_resolve(root: Path, rel: str) -> Path:
    rel_clean = (rel or ".").strip() or "."
    p = Path(rel_clean)
    if p.is_absolute():
        target = p.resolve()
    else:
        target = (root / p).resolve()
    try:
        target.relative_to(root)
    except ValueError:
        raise PermissionError(f"路径越界：只允许访问项目目录 `{root}` 内部文件。")
    return target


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
        # e.g. D:\Program Files\Git\cmd\git.exe or ...\mingw64\bin\git.exe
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
    """Resolve the shell used by workpc_run_command.

    Returns (shell_label, executable_path). Defaults to Git Bash on Windows (when installed)
    and GNU Bash on POSIX systems for fast, clean, UTF-8 execution without PowerShell overhead.
    """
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

    # auto / bash / git-bash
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
                # Add sibling usr/bin and mingw64/bin when launching from Git root
                git_root = bp.parent.parent.parent if bp.parent.name.lower() == "bin" and bp.parent.parent.name.lower() == "usr" else bp.parent.parent
                for sub in (git_root / "usr" / "bin", git_root / "mingw64" / "bin", git_root / "cmd"):
                    if sub.is_dir():
                        extra_dirs.append(str(sub))
                cur_path = env.get("PATH", "")
                cur_parts = [os.path.normcase(p) for p in cur_path.split(os.pathsep) if p]
                prepend = [d for d in dict.fromkeys(extra_dirs) if os.path.normcase(d) not in cur_parts]
                if prepend:
                    env["PATH"] = os.pathsep.join(prepend) + (os.pathsep + cur_path if cur_path else "")
    return env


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
            if ent.name in SKIP_DIRS:
                continue
            if len(lines) >= max_entries:
                truncated = True
                return
            rel = ent.relative_to(root).as_posix()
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
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for fn in sorted(filenames):
            full = Path(dirpath) / fn
            try:
                rel = full.relative_to(root).as_posix()
            except ValueError:
                continue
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
        rel = fp.relative_to(root).as_posix()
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
            dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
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

    rel = fp.relative_to(root).as_posix()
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
    rel = fp.relative_to(root).as_posix()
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
    rel = fp.relative_to(root).as_posix()
    action = "追加写入" if append else "写入"
    return f"已{action} {rel}（{len(content.encode('utf-8'))} 字节）。"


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


def tool_run_command(
    root: Path,
    args: dict[str, Any],
    allow_exec: bool,
    shell_name: str = "cmd",
    shell_exe: str | None = None,
) -> str:
    if not allow_exec:
        raise PermissionError("当前桥接脚本启动时禁用了命令执行（--no-exec）。")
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
        combined = (combined + ("\n" if combined and not combined.endswith("\n") else "") + "[stderr]\n" + err_txt)
    if len(combined.encode("utf-8")) > MAX_CMD_OUTPUT_BYTES:
        raw_cut = combined.encode("utf-8")[:MAX_CMD_OUTPUT_BYTES].decode("utf-8", errors="ignore")
        combined = raw_cut + "\n...（输出已截断至 32KB）"
    rel_cwd = cwd.relative_to(root).as_posix()
    return f"[exit_code={proc.returncode} | shell={shell_name} | cwd={rel_cwd} | elapsed={elapsed}s]\n{combined or '（无输出）'}"


def execute_tool(
    root: Path,
    allow_exec: bool,
    tool: str,
    args: dict[str, Any],
    shell_name: str = "cmd",
    shell_exe: str | None = None,
) -> tuple[bool, str]:
    try:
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


def post_result(base_url: str, token: str, call_id: str, ok: bool, output: str) -> None:
    payload = json.dumps({"call_id": call_id, "ok": ok, "output": output}, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        f"{base_url}/api/bridge/result",
        data=payload,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as r:
        r.read()


def handle_call_async(
    base_url: str,
    token: str,
    root: Path,
    allow_exec: bool,
    shell_name: str,
    shell_exe: str | None,
    item: dict[str, Any],
) -> None:
    call_id = str(item.get("call_id") or "")
    tool = str(item.get("tool") or "")
    args = item.get("args") if isinstance(item.get("args"), dict) else {}
    brief = args.get("path") or args.get("command") or args.get("pattern") or ""
    brief_s = f"({str(brief)[:50]})" if brief else ""
    t0 = time.monotonic()
    log(f"-> 执行 {tool}{brief_s}")
    ok, output = execute_tool(root, allow_exec, tool, args, shell_name=shell_name, shell_exe=shell_exe)
    ms = int((time.monotonic() - t0) * 1000)
    try:
        post_result(base_url, token, call_id, ok, output)
        log(f"<- 完成 {tool}{brief_s} [{'OK' if ok else 'ERR'} · {ms}ms]")
    except Exception as exc:
        log(f"!! 回传结果失败 {tool}: {type(exc).__name__}: {exc}")


def main() -> None:
    ap = argparse.ArgumentParser(description="工作电脑本地开发工具桥接脚本（连接远端 Antigravity ACP 服务）")
    ap.add_argument("--root", default=".", help="允许远端反重力读写的本地项目根目录（默认当前目录）")
    ap.add_argument("--name", default=os.environ.get("AGY_BRIDGE_NAME", ""), help="本机别名（多台机器同时在线时用于区分，例如 mac / win-office，默认自动取主机名）")
    ap.add_argument("--url", default=os.environ.get("AGY_MCP_URL", DEFAULT_SERVER), help="远端服务地址（或环境变量 AGY_MCP_URL，如 https://agy.example.com）")
    ap.add_argument("--token", default=os.environ.get("AGY_MCP_TOKEN", ""), help="访问密钥（推荐放环境变量 AGY_MCP_TOKEN）")
    ap.add_argument("--no-exec", action="store_true", help="仅允许文件读写与搜索，禁用远程执行本地命令")
    ap.add_argument(
        "--shell",
        default=os.environ.get("AGY_BRIDGE_SHELL", "auto"),
        help="执行命令使用的终端（auto 默认在 Windows 优先 Git Bash，可选 bash/git-bash/cmd/powershell 或完整路径）",
    )
    args = ap.parse_args()

    root = Path(args.root).expanduser().resolve()
    if not root.is_dir():
        sys.stderr.write(f"错误：指定的项目目录不存在：{root}\n")
        sys.exit(1)

    base_url = (args.url or "").strip().rstrip("/")
    if not base_url:
        sys.stderr.write("错误：请通过 --url 或环境变量 AGY_MCP_URL 指定远端服务地址。\n")
        sys.exit(1)

    token = args.token.strip()
    if not token:
        token = getpass.getpass("请输入远程 MCP 访问密钥（不会回显）：").strip()
    if not token:
        sys.stderr.write("错误：未提供访问密钥。\n")
        sys.exit(1)

    allow_exec = not args.no_exec
    try:
        shell_name, shell_exe = resolve_shell(args.shell)
    except Exception as exc:
        sys.stderr.write(f"错误：{exc}\n")
        sys.exit(1)

    bridge_id = uuid.uuid4().hex[:12]
    hostname = socket.gethostname()
    machine_name = (args.name or "").strip() or (hostname[:-6] if hostname.lower().endswith(".local") else hostname)
    os_name = f"{platform.system()} {platform.release()}".strip()

    log("=" * 56)
    log(f"Antigravity 多机本地工具桥已启动")
    log(f"  机器标识   : {machine_name} (host={hostname})")
    log(f"  服务端地址 : {base_url}")
    log(f"  授权根目录 : {root}")
    log(f"  命令执行   : {'开启（可通过 --no-exec 关闭）' if allow_exec else '已禁用（仅文件读写/搜索）'}")
    if allow_exec:
        log(f"  命令终端   : {shell_name}{f' ({shell_exe})' if shell_exe else ''}")
    log(f"  按 Ctrl+C 可随时断开")
    log("=" * 56)

    query = urllib.parse.urlencode(
        {
            "name": machine_name,
            "host": hostname,
            "os": os_name,
            "root": str(root),
            "allow_exec": "1" if allow_exec else "0",
            "shell": shell_name,
            "bridge_id": bridge_id,
            "wait": "25",
        }
    )
    poll_url = f"{base_url}/api/bridge/poll?{query}"

    connected_once = False
    backoff = 2.0
    try:
        while True:
            req = urllib.request.Request(poll_url, headers={"Authorization": f"Bearer {token}"}, method="GET")
            try:
                with urllib.request.urlopen(req, timeout=35) as r:
                    backoff = 2.0
                    if not connected_once:
                        connected_once = True
                        log("已连上远端服务，等待远端反重力调用...")
                    if r.status == 204:
                        continue
                    data = r.read().decode("utf-8")
                    if not data.strip():
                        continue
                    item = json.loads(data)
                    if isinstance(item, dict) and item.get("call_id"):
                        threading.Thread(
                            target=handle_call_async,
                            args=(base_url, token, root, allow_exec, shell_name, shell_exe, item),
                            daemon=True,
                        ).start()
            except urllib.error.HTTPError as e:
                if e.code == 401:
                    log("错误：访问密钥校验失败（HTTP 401），请检查 AGY_MCP_TOKEN。")
                    sys.exit(2)
                log(f"服务端返回 HTTP {e.code}，{backoff:.0f}s 后重试...")
                time.sleep(backoff)
                backoff = min(15.0, backoff * 1.5)
            except Exception as exc:
                connected_once = False
                log(f"连接波动（{type(exc).__name__}），{backoff:.0f}s 后自动重连...")
                time.sleep(backoff)
                backoff = min(15.0, backoff * 1.5)
    except KeyboardInterrupt:
        log("已手动断开连接。")


if __name__ == "__main__":
    main()
