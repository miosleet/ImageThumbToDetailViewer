# -*- coding: utf-8 -*-

"""
文件搬运后台线程。

复制 / 移动到新筛选文件夹或指定文件夹都在独立线程中执行，
通过信号回传进度与结果，避免阻塞主界面。
"""

from PySide6.QtCore import QThread, Signal

from . import transfer_service


class TransferThread(QThread):
    """在后台复制 / 移动文件（Windows 下为 robocopy 多线程）。"""

    progress = Signal(int, int)              # 已处理, 总数
    done = Signal(str, int, object, object)  # 目标目录, 成功数, 冲突列表, 失败列表
    failed = Signal(str)

    def __init__(self, sources, target, move, parent=None):

        super().__init__(parent)

        self._sources = list(sources)
        self._target = str(target)
        self._move = move
        self._cancelled = False

    def cancel(self):
        """请求在下一个文件组前停止（用于关闭窗口）。"""

        self._cancelled = True

    def run(self):

        try:
            result = transfer_service.transfer_files(
                self._sources,
                self._target,
                self._move,
                on_progress=self.progress.emit,
                should_stop=lambda: self._cancelled,
            )

            if self._cancelled:
                return

            self.done.emit(
                self._target,
                result.copied,
                result.conflicts,
                result.failed,
            )

        except Exception as e:
            self.failed.emit(f"{type(e).__name__}: {e}")
