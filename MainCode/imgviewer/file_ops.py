# -*- coding: utf-8 -*-

"""
系统级文件操作：robocopy 复制 / 移动，以及送入回收站。

复制 / 移动统一使用 robocopy 多线程执行（仅 Windows）；
已存在的同名文件一律跳过，不修改目标文件夹中的文件。
回收站仍使用 Shell 的 SHFileOperationW。
"""

import ctypes
import os
import shutil
import subprocess
from pathlib import Path

from . import settings


FO_DELETE = 0x0003

FOF_SILENT = 0x0004
FOF_NOCONFIRMATION = 0x0010
FOF_ALLOWUNDO = 0x0040          # 删除时送入回收站
FOF_NOERRORUI = 0x0400

try:
    from ctypes import wintypes as _wt

    class _SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [
            ("hwnd", _wt.HWND),
            ("wFunc", _wt.UINT),
            ("pFrom", _wt.LPCWSTR),
            ("pTo", _wt.LPCWSTR),
            ("fFlags", ctypes.c_uint16),
            ("fAnyOperationsAborted", _wt.BOOL),
            ("hNameMappings", ctypes.c_void_p),
            ("lpszProgressTitle", _wt.LPCWSTR),
        ]
except Exception:
    _SHFILEOPSTRUCTW = None


# ============================================================
# robocopy 复制 / 移动
# ============================================================

def robocopy_path():
    """返回 robocopy 可执行文件路径；非 Windows 或找不到时返回 None。"""

    if os.name != "nt":
        return None

    found = shutil.which("robocopy")
    if found:
        return found

    fallback = (
        Path(os.environ.get("SystemRoot", r"C:\Windows"))
        / "System32" / "robocopy.exe"
    )
    return str(fallback) if fallback.is_file() else None


def _decode_line(raw):
    """robocopy 输出使用系统 OEM 代码页（中文系统为 GBK）。"""

    for encoding in ("oem", "mbcs", "utf-8"):
        try:
            return raw.decode(encoding, "replace")
        except LookupError:
            continue
    return raw.decode("utf-8", "replace")


def _as_int(value, default):
    """配置项可能是字符串，转成正整数并回退默认值。"""

    try:
        number = int(value)
    except (TypeError, ValueError):
        return default

    return number if number > 0 else default


def robocopy_files(source_dir, target_dir, names, move, on_file=None):
    """
    用 robocopy 多线程复制 / 移动一批文件。

    source_dir 与 target_dir 为目录，names 为 source_dir 下的文件名字列表。
    已存在的同名文件一律跳过（/XC /XN /XO），不会覆盖目标文件夹中的文件。
    on_file(count)：每确认完成若干文件回调一次，用于界面进度。
    返回最后一次 robocopy 的返回码（0~7 为成功，>=8 为失败）。
    """

    executable = robocopy_path()
    if executable is None:
        raise RuntimeError("robocopy 不可用")

    source_dir = Path(source_dir)
    target_dir = Path(target_dir)

    counted = set()
    code = 0

    threads = _as_int(settings.get("robocopy_threads"), 16)
    chunk_size = _as_int(settings.get("robocopy_chunk"), 50)

    for start in range(0, len(names), chunk_size):

        chunk = names[start:start + chunk_size]

        command = [
            executable,
            str(source_dir),
            str(target_dir),
            *chunk,
            f"/MT:{threads}",
            "/XC", "/XN", "/XO",      # 目标中已存在的文件一律不处理
            "/NDL",                   # 不列出目录
            "/NJH", "/NJS",           # 不打印作业头与汇总
            "/NP",                    # 不显示百分比
            "/R:1", "/W:1",           # 失败重试一次
        ]
        if move:
            command.append("/MOV")

        proc = subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )

        # 输出中的文件行以源路径（部分场景为目标路径）结尾，
        # 两种形式都登记，据此逐条识别完成的文件
        pending = {}
        for name in chunk:
            pending[str(source_dir / name).lower()] = name
            pending[str(target_dir / name).lower()] = name

        for raw in proc.stdout:

            line = _decode_line(raw).rstrip()
            if not line.strip():
                continue

            lowered = line.lower()
            matched = {pending[key] for key in pending if lowered.endswith(key)}

            for name in matched:
                counted.add(name)

            if matched:
                for key in [key for key, name in pending.items() if name in matched]:
                    pending.pop(key, None)

                # 每识别到一个文件就回调一次，进度可以实时更新
                if on_file is not None:
                    on_file(len(matched))

        code = proc.wait()

        # 日志解析可能受本地化影响，按文件是否真的出现在目标目录补一次对账
        reconciled = 0
        for name in chunk:
            if name in counted:
                continue
            if (target_dir / name).exists():
                counted.add(name)
                reconciled += 1

        if reconciled and on_file is not None:
            on_file(reconciled)

        if code >= 8:
            print(f"[robocopy] 返回码 {code}，源目录：{source_dir}", flush=True)
            break

    return code


# ============================================================
# 回收站
# ============================================================

def _shell_operation(wfunc, sources, destination, flags):
    """
    调用 SHFileOperationW。

    destination 为 None 表示不需要目标路径（例如删除）。
    返回 (result, aborted)，result == 0 表示成功。
    """

    if _SHFILEOPSTRUCTW is None:
        raise RuntimeError("当前系统不支持原生文件操作")

    # pFrom / pTo 需要以双 \0 结尾
    p_from = "\0".join(os.path.abspath(str(s)) for s in sources) + "\0\0"
    p_to = None if destination is None else os.path.abspath(str(destination)) + "\0\0"

    op = _SHFILEOPSTRUCTW()
    op.hwnd = None
    op.wFunc = wfunc
    op.pFrom = p_from
    op.pTo = p_to
    op.fFlags = flags
    op.fAnyOperationsAborted = False
    op.hNameMappings = None
    op.lpszProgressTitle = None

    func = ctypes.windll.shell32.SHFileOperationW
    func.argtypes = [ctypes.POINTER(_SHFILEOPSTRUCTW)]
    func.restype = ctypes.c_int
    result = func(ctypes.byref(op))

    print(f"[原生文件操作] wFunc={wfunc} result={result} "
          f"aborted={bool(op.fAnyOperationsAborted)}", flush=True)

    return result, bool(op.fAnyOperationsAborted)


def shell_delete_to_recycle_bin(sources):
    """移动到回收站（系统确认框由程序自己弹出，故此处抑制）。"""
    return _shell_operation(
        FO_DELETE,
        sources,
        None,
        FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI,
    )


def powershell_recycle(paths):
    """
    备用方案：通过 PowerShell 的 Microsoft.VisualBasic
    将文件移动到回收站。返回进程退出码，0 表示成功。
    """

    joined = ",".join("'" + str(p).replace("'", "''") + "'" for p in paths)
    script = (
        "Add-Type -AssemblyName Microsoft.VisualBasic; "
        f"@({joined}) | ForEach-Object {{ "
        "[Microsoft.VisualBasic.FileIO.FileSystem]::"
        "DeleteFile($_, 'OnlyErrorDialogs', 'SendToRecycleBin') }"
    )

    proc = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True,
        text=True,
    )
    return proc.returncode
