# -*- coding: utf-8 -*-

"""
图片加载线程编排。

网格预览与单图完整画质分别由多组后台线程并行读取：
- 预览图默认 4 个线程（单张解码较轻，可并行度较高）；
- 完整画质默认 2 个线程（大图内存占用大，避免同时占用过多内存）。
同一时间每条链路只跑一批，可视范围变化后在下一批补读。
"""

import gc
import os
from pathlib import Path

from PySide6.QtCore import QObject, QThread, QTimer, Signal

from .. import settings
from ..loader import ImageLoader


def _worker_count(preferred):
    """按 CPU 核心数限制并行线程数。"""

    cores = os.cpu_count() or 1
    return max(1, min(preferred, cores))


def _as_int(value, default):
    """配置项可能是字符串，转成整数并回退默认值。"""

    try:
        number = int(value)
    except (TypeError, ValueError):
        return default

    return number if number > 0 else default


class LoaderManager(QObject):
    """管理预览图与完整画质两条加载链路。"""

    statusMessage = Signal(str)

    def __init__(self, view, parent=None):

        super().__init__(parent)

        self.view = view

        # 暂停后不再启动新的读取（移动文件时避免占用源文件）
        self._paused = False

        # 预览图链路
        self._preview_threads = []
        self._preview_loaders = []
        self._preview_active = 0
        self._preview_generation = 0
        self._preview_busy = False

        # 完整画质链路
        self._hq_threads = []
        self._hq_loaders = []
        self._hq_active = 0
        self._hq_generation = 0
        self._hq_busy = False

    # --------------------------------------------------------
    # 暂停 / 恢复 / 停止
    # --------------------------------------------------------

    def pause(self):
        """暂停读取并结束当前线程（移动文件前调用）。"""

        self._paused = True
        self.stop()

    def resume(self):
        """恢复读取。"""

        self._paused = False

    def stop(self):
        """停止两条链路的所有线程，并让在途结果失效。"""

        for loader in self._preview_loaders + self._hq_loaders:
            loader.stop()

        for thread in self._preview_threads + self._hq_threads:
            thread.quit()
            thread.wait(1500)

        # 递增代号：旧线程之后发出的结果会被忽略
        self._preview_generation += 1
        self._hq_generation += 1

        self._preview_threads = []
        self._preview_loaders = []
        self._preview_active = 0
        self._preview_busy = False

        self._hq_threads = []
        self._hq_loaders = []
        self._hq_active = 0
        self._hq_busy = False

    # --------------------------------------------------------
    # 预览图
    # --------------------------------------------------------

    def load_visible(self, lo, hi):

        if self._paused or self._preview_busy:
            return

        if not self.view.paths or hi < lo:
            return

        # 可视区域 + 少量预读
        pad = self.view.columns() * 2
        lo2 = max(0, lo - pad)
        hi2 = min(len(self.view.paths) - 1, hi + pad)

        missing = [
            (i, self.view.paths[i])
            for i in range(lo2, hi2 + 1)
            if i not in self.view.images and i not in self.view.errors
        ]

        if not missing:
            return

        self._start_preview_batch(
            missing,
            f"当前读取/显示：{lo2 + 1}~{hi2 + 1} / {len(self.view.paths)}",
        )

    def load_all(self):
        """加载当前文件夹的全部缩略图（勾选「全部加载缩略图」时使用）。"""

        if self._paused or self._preview_busy:
            return

        if not self.view.paths:
            return

        missing = [
            (i, path)
            for i, path in enumerate(self.view.paths)
            if i not in self.view.images and i not in self.view.errors
        ]

        if not missing:
            return

        self._start_preview_batch(
            missing, f"正在加载全部缩略图：{len(self.view.paths)} 张"
        )

    def _start_preview_batch(self, missing, status):

        self._preview_generation += 1
        generation = self._preview_generation
        self._preview_active = 0

        workers = _worker_count(_as_int(settings.get("preview_workers"), 4))

        # 轮流分配，让各线程处理的图片均匀分散
        for slot in range(workers):
            queue = missing[slot::workers]
            if queue:
                self._start_preview_worker(queue, generation)

        if self._preview_active == 0:
            return

        self._preview_busy = True
        self.statusMessage.emit(status)

    def _start_preview_worker(self, queue, generation):

        thread = QThread(self)
        loader = ImageLoader(
            max_edge=_as_int(settings.get("preview_max_edge"), 1280)
        )
        loader.set_queue(queue)

        # 记录批次代号，回调里用它丢弃过期结果
        loader.generation = generation

        # 必须连接 QObject 的绑定方法：这样信号才会跨线程排队到主线程执行。
        # 若连接 lambda，槽会在工作线程里直接执行，触碰界面对象会报
        # "Cannot create children for a parent that is in a different thread"。
        loader.loaded.connect(self._on_preview_loaded)
        loader.failed.connect(self._on_preview_failed)
        loader.finished.connect(thread.quit)
        loader.finished.connect(self._on_preview_worker_done)
        thread.finished.connect(thread.deleteLater)

        loader.moveToThread(thread)
        thread.started.connect(loader.run)

        self._preview_threads.append(thread)
        self._preview_loaders.append(loader)
        self._preview_active += 1
        thread.start()

    def _is_current(self, current_generation):
        """判断当前发来信号的工作线程是否属于最新批次。"""

        loader = self.sender()
        return getattr(loader, "generation", None) == current_generation

    def _on_preview_loaded(self, index, image):

        if not self._is_current(self._preview_generation):
            return

        self.view.set_image(index, image)

    def _on_preview_failed(self, index, error):

        if not self._is_current(self._preview_generation):
            return

        self.view.set_error(index, error)

    def _on_preview_worker_done(self):

        if not self._is_current(self._preview_generation):
            return

        self._preview_active -= 1
        if self._preview_active > 0:
            return

        self._preview_busy = False
        self._preview_threads = []
        self._preview_loaders = []
        gc.collect()

        # 滚动后可视区域可能已经变化，继续补读下一批
        QTimer.singleShot(0, self._continue_preview)

    def _continue_preview(self):

        # 勾选「全部加载」时不受可视范围限制，继续补读剩余缩略图
        if self.view.load_all:
            self.load_all()
        else:
            self.load_visible(*self.view.visible_range())

    # --------------------------------------------------------
    # 完整画质
    # --------------------------------------------------------

    def load_hq(self):
        """单图模式下，为当前可见的图片读取完整画质。"""

        if self._paused or self._hq_busy:
            return

        if not self.view.paths or self.view.columns() != 1:
            return

        tile = max(1, self.view.tile_size())
        scroll_y = self.view.verticalScrollBar().value()
        first_row = scroll_y // tile
        last_row = min(
            len(self.view.paths) - 1,
            (scroll_y + self.view.viewport().height() - 1) // tile,
        )

        needed = []
        for i in range(first_row, last_row + 1):
            # 网格预览一律是降采样图，单图模式需重新完整读取
            if i in self.view.hq_images or i in self.view.hq_failed:
                continue
            needed.append((i, self.view.paths[i]))

        if not needed:
            return

        self._hq_generation += 1
        generation = self._hq_generation
        self._hq_active = 0

        workers = _worker_count(_as_int(settings.get("hq_workers"), 2))

        for slot in range(workers):
            queue = needed[slot::workers]
            if queue:
                self._start_hq_worker(queue, generation)

        self._hq_busy = self._hq_active > 0

    def _start_hq_worker(self, queue, generation):

        thread = QThread(self)
        loader = ImageLoader(full=True)
        loader.set_queue(queue)

        # 记录批次代号，回调里用它丢弃过期结果
        loader.generation = generation

        # 同预览链路：连接绑定方法，保证槽在主线程执行
        loader.loaded.connect(self._on_hq_loaded)
        loader.failed.connect(self._on_hq_failed)
        loader.finished.connect(thread.quit)
        loader.finished.connect(self._on_hq_worker_done)
        thread.finished.connect(thread.deleteLater)

        loader.moveToThread(thread)
        thread.started.connect(loader.run)

        self._hq_threads.append(thread)
        self._hq_loaders.append(loader)
        self._hq_active += 1
        thread.start()

    def _on_hq_loaded(self, index, image):

        if not self._is_current(self._hq_generation):
            return

        self.view.set_hq_image(index, image)

    def _on_hq_failed(self, index, error):

        if not self._is_current(self._hq_generation):
            return

        self.view.hq_failed.add(index)

        name = (
            Path(self.view.paths[index]).name
            if 0 <= index < len(self.view.paths)
            else str(index)
        )
        print(f"[完整画质失败] {name} -> {error}", flush=True)

    def _on_hq_worker_done(self):

        if not self._is_current(self._hq_generation):
            return

        self._hq_active -= 1
        if self._hq_active > 0:
            return

        self._hq_busy = False
        self._hq_threads = []
        self._hq_loaders = []
        gc.collect()
        QTimer.singleShot(0, self.load_hq)
