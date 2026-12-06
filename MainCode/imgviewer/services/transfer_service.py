# -*- coding: utf-8 -*-

"""
文件搬运。

负责新建「筛选_xx」文件夹、复制 / 移动到目标文件夹，
以及移动到回收站。界面确认框与进度显示由调用方负责。

复制 / 移动优先使用 robocopy 多线程执行，非 Windows 平台降级为 shutil。
目标文件夹中已存在的同名文件一律跳过，不修改、不覆盖。
"""

import os
import shutil
from pathlib import Path
from typing import List, NamedTuple, Tuple

from ..file_ops import (
    powershell_recycle,
    robocopy_files,
    robocopy_path,
    shell_delete_to_recycle_bin,
)


class TransferResult(NamedTuple):
    """一次复制 / 移动的结果。"""

    copied: int                        # 成功复制 / 移动的文件数
    conflicts: List[str]               # 目标文件夹中已存在、被跳过的文件名
    failed: List[Tuple[str, str]]      # [(文件名, 错误信息)]


def next_filter_folder(folder):
    """返回最小的、当前未被占用的「筛选_xx」目录。"""

    number = 1
    while (folder / f"筛选_{number:02d}").exists():
        number += 1
    return folder / f"筛选_{number:02d}"


def transfer_files(sources, target, move, on_progress=None, should_stop=None):
    """
    把 sources 复制 / 移动到 target。

    - 已存在的同名文件直接跳过，不修改目标文件夹中的文件；
    - on_progress(已处理, 总数) 回传进度，被跳过的文件也计入已处理；
    - should_stop() 返回 True 时停止处理后续文件。

    返回 TransferResult。
    """

    target = Path(target)
    target.mkdir(parents=True, exist_ok=True)

    sources = [Path(source) for source in sources]
    total = len(sources)
    processed = 0

    # 先挑出与目标文件夹冲突的文件
    conflicts = []
    pending = []

    for source in sources:
        if (target / source.name).exists():
            conflicts.append(source.name)
        else:
            pending.append(source)

    processed += len(conflicts)
    if conflicts and on_progress is not None:
        on_progress(processed, total)

    failed_map = {}
    has_robocopy = robocopy_path() is not None

    if pending and has_robocopy:

        robocopy_pending = pending

        # 移动且源与目标在同一磁盘卷时，直接重命名即可完成（不搬运数据，瞬间完成）
        if move:

            robocopy_pending = []

            for source in pending:

                if should_stop is not None and should_stop():
                    robocopy_pending.append(source)
                    continue

                same_volume = str(source.drive).lower() == str(target.drive).lower()

                if same_volume:
                    try:
                        os.replace(source, target / source.name)
                    except OSError:
                        # 跨卷、文件被占用等情况退回 robocopy
                        robocopy_pending.append(source)
                        continue
                else:
                    robocopy_pending.append(source)
                    continue

                processed += 1
                if on_progress is not None:
                    on_progress(min(processed, total), total)

        if robocopy_pending:

            # robocopy 一次只能处理同一源目录下的文件，按目录分组
            groups = {}
            for source in robocopy_pending:
                groups.setdefault(source.parent, []).append(source)

            for source_dir, items in groups.items():

                if should_stop is not None and should_stop():
                    break

                def bump(count):
                    nonlocal processed
                    processed += count
                    if on_progress is not None:
                        on_progress(min(processed, total), total)

                code = robocopy_files(
                    source_dir, target, [item.name for item in items], move, bump
                )

                if code >= 8:
                    for item in items:
                        failed_map[item.name] = f"robocopy 返回码 {code}"

    elif pending:

        # 非 Windows：降级为 Python 标准库方案
        for source in pending:

            if should_stop is not None and should_stop():
                break

            try:
                if move:
                    shutil.move(str(source), str(target / source.name))
                else:
                    shutil.copy2(source, target / source.name)
            except Exception as e:
                failed_map[source.name] = str(e)
                print(f"[搬运失败] {source.name}: {e}", flush=True)

            processed += 1
            if on_progress is not None:
                on_progress(min(processed, total), total)

    # 以文件是否真的出现在目标文件夹为准，统计最终结果
    copied = 0
    for source in pending:
        if (target / source.name).exists():
            copied += 1
        elif source.name not in failed_map:
            failed_map[source.name] = "未完成"

    if on_progress is not None and processed < total:
        on_progress(processed, total)

    print(
        f"[搬运] 成功 {copied}，冲突 {len(conflicts)}，失败 {len(failed_map)}",
        flush=True,
    )

    return TransferResult(copied, conflicts, list(failed_map.items()))


def recycle_files(sources):
    """把文件移动到回收站，返回是否成功。"""

    ok = False

    try:
        result, aborted = shell_delete_to_recycle_bin(sources)
        ok = result == 0 and not aborted
    except Exception as e:
        print(f"[原生删除异常] {e}", flush=True)

    if not ok:
        print("[原生删除失败，改用 PowerShell 方案]", flush=True)
        try:
            ok = powershell_recycle(sources) == 0
        except Exception as e:
            print(f"[PowerShell 回收站异常] {e}", flush=True)

    return ok
