# -*- coding: utf-8 -*-

"""
主窗口：选片助手工作台。

只负责界面组装、事件绑定与结果提示；
加载线程、拼接渲染、导出落盘、文件搬运均交由 services 处理。
"""

import gc
import os
import re
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QProcess, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .. import settings
from ..constants import is_image_file
from ..image_io import load_image
from ..services import export_service, stitch_service, transfer_service
from ..services.export_workers import BatchExportThread, StitchExportThread
from ..services.loader_manager import LoaderManager
from ..services.transfer_workers import TransferThread
from ..theme import set_button_role
from .batch_export_dialog import BatchExportDialog
from .photo_view import PhotoView
from .settings_dialog import SettingsDialog
from .single_export_dialog import SingleExportDialog


def _as_int(value, default):
    """配置项可能是字符串，转成整数并回退默认值。"""

    try:
        return int(value)
    except (TypeError, ValueError):
        return default


class MainWindow(QMainWindow):

    def __init__(self):

        super().__init__()

        self.setWindowTitle("选片助手工作台")

        # 恢复上次的窗口大小与位置
        self.resize(
            _as_int(settings.get("window_width"), 1440),
            _as_int(settings.get("window_height"), 920),
        )

        window_x = settings.get("window_x")
        window_y = settings.get("window_y")

        if isinstance(window_x, int) and isinstance(window_y, int):
            self.move(window_x, window_y)

        self.folder = None

        # 导出后台线程（同一时间只允许一个拼接 / 导出任务）
        self._export_thread = None
        self._export_verb = ""
        self._export_total = 0
        self._stitch_columns = 1

        # 文件搬运后台线程
        self._transfer_thread = None
        self._transfer_verb = ""
        self._transfer_total = 0
        self._transfer_move = False

        root = QWidget()
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(14, 14, 14, 10)
        layout.setSpacing(12)

        # ----------------------------------------------------
        # 工具栏（放入圆角面板，形成现代「工作台」观感）
        # ----------------------------------------------------

        panel = QFrame()
        panel.setObjectName("Panel")
        panel_layout = QVBoxLayout(panel)
        panel_layout.setContentsMargins(14, 14, 14, 14)
        panel_layout.setSpacing(10)

        # 第一行：打开 / 路径 / 文件名 / 匹配 / 全选 / 全不选
        top = QHBoxLayout()
        top.setSpacing(8)

        self.open_btn = QPushButton("打开文件夹")
        set_button_role(self.open_btn, "primary")
        self.open_btn.clicked.connect(self.open_folder)
        top.addWidget(self.open_btn)

        self.path_label = QLabel("未选择文件夹")
        self.path_label.setObjectName("PathLabel")
        self.path_label.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
        )
        top.addWidget(self.path_label)

        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText(
            "输入文件名或片段，英文/中文逗号分隔"
        )
        self.name_edit.returnPressed.connect(self.match_names)
        top.addWidget(self.name_edit, 2)

        for text, slot in (
            ("匹配文件名 (Enter)", self.match_names),
            ("全选 (Ctrl+A)", self.select_all),
            ("全不选 (Esc)", self.deselect_all),
        ):
            button = QPushButton(text)
            button.clicked.connect(slot)
            top.addWidget(button)

        panel_layout.addLayout(top)

        # 第二行：复制 / 移动 / 回收站 / 拼接导出
        second = QHBoxLayout()
        second.setSpacing(8)

        for text, slot, role in (
            ("复制到新筛选文件夹", self.copy_to_new_folder, None),
            ("复制到指定文件夹 (Ctrl+C)", self.copy_to_folder, None),
            ("移动到新筛选文件夹", self.move_to_new_folder, None),
            ("移动到指定文件夹 (Ctrl+X)", self.move_to_folder, None),
            ("移动到回收站 (Del / Backspace)", self.move_to_recycle_bin, "danger"),
            ("导出拼接缩略图 (Ctrl+S)", self.stitch_selected, None),
            ("图片调整导出 (Ctrl+Shift+S)", self.image_adjust_export, "primary"),
        ):
            button = QPushButton(text)
            if role:
                set_button_role(button, role)
            button.clicked.connect(slot)
            second.addWidget(button)

        second.addStretch(1)

        self.settings_button = QPushButton("参数设置")
        self.settings_button.clicked.connect(self.open_settings)
        second.addWidget(self.settings_button)

        panel_layout.addLayout(second)

        layout.addWidget(panel)

        hint = QLabel(
            "Ctrl + 滚轮：缩放；普通滚轮：滚动；横向滚轮：左右移动；"
            "Shift + 点击：范围选择；点击图片任意位置：勾选/取消；"
        )
        hint.setObjectName("Hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        # ----------------------------------------------------
        # 图片视图
        # ----------------------------------------------------

        self.view = PhotoView()
        self.loaders = LoaderManager(self.view, self)

        self.loaders.statusMessage.connect(self.statusBar().showMessage)
        self.view.checkedChanged.connect(self.sync_checked_to_edit)
        self.view.visibleRangeChanged.connect(self.loaders.load_visible)
        self.view.visibleRangeChanged.connect(self.loaders.load_hq)
        layout.addWidget(self.view, 1)

        # ----------------------------------------------------
        # 快捷键
        # Ctrl+A / Esc：全选 / 全不选
        # Ctrl+S：导出拼接缩略图
        # Ctrl+C / Ctrl+X：复制 / 移动到指定文件夹
        # Del / Backspace：移动到回收站（仅图片视图聚焦时）
        # ----------------------------------------------------

        self._shortcuts = []

        for keys, slot, widget in (
            ("Ctrl+A", self.select_all, self),
            ("Esc", self.deselect_all, self),
            ("Ctrl+S", self.stitch_selected, self),
            ("Ctrl+Shift+S", self.image_adjust_export, self),
            ("Ctrl+C", self.copy_to_folder, self),
            ("Ctrl+X", self.move_to_folder, self),
            ("Del", self.move_to_recycle_bin, self.view),
            ("Backspace", self.move_to_recycle_bin, self.view),
        ):
            shortcut = QShortcut(QKeySequence(keys), widget)
            if widget is self.view:
                shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
            shortcut.activated.connect(slot)
            self._shortcuts.append(shortcut)

        self.statusBar().showMessage("请选择一个图片文件夹")

        # 右下角导出进度：当前 / 总数
        self.progress_label = QLabel("")
        self.progress_label.setObjectName("Hint")
        self.progress_label.setMinimumWidth(180)
        self.statusBar().addPermanentWidget(self.progress_label)

    # --------------------------------------------------------
    # 文件加载
    # --------------------------------------------------------

    def open_folder(self):

        start = self.folder

        if start is None:
            # 首次打开时回到上次使用的文件夹
            last = settings.get("last_folder")
            start = Path(last) if last and Path(last).is_dir() else Path.home()

        folder = QFileDialog.getExistingDirectory(
            self, "选择图片文件夹", str(start)
        )
        if folder:
            self.load_folder(Path(folder))

    def load_folder(self, folder: Path):

        self.loaders.resume()
        self.loaders.stop()

        files = sorted(
            (p for p in folder.iterdir() if p.is_file() and is_image_file(p)),
            key=lambda p: p.name.lower(),
        )

        self.folder = folder
        self.path_label.setText(str(folder))
        self.path_label.setToolTip(str(folder))

        # 记住最近打开的文件夹
        settings.set("last_folder", str(folder))
        settings.save()
        self.view.set_files([str(p) for p in files])
        self.name_edit.clear()

        # 显式触发垃圾回收，尽快释放被淘汰图片占用的内存
        gc.collect()

        print("=" * 72)
        print(f"[文件夹] {folder}")
        print(f"[总计] {len(files)} 张图片")
        print("=" * 72, flush=True)

        if not files:
            self.statusBar().showMessage("该文件夹中没有支持的图片")
            return

        if self.view.load_all:
            self.statusBar().showMessage(
                f"共 {len(files)} 张图片，正在加载全部缩略图"
            )
            self.loaders.load_all()
        else:
            self.statusBar().showMessage(f"共 {len(files)} 张图片，正在按需读取")
            self.loaders.load_visible(*self.view.visible_range())

    # --------------------------------------------------------
    # 勾选 / 匹配
    # --------------------------------------------------------

    def match_names(self):

        if not self.view.paths:
            return

        tokens = [
            t.strip()
            for t in re.split(r"[,，]", self.name_edit.text())
            if t.strip()
        ]

        if not tokens:
            self.name_edit.clear()
            self.view.checked.clear()
            self.view.viewport().update()
            return

        names = [Path(p).name.lower() for p in self.view.paths]
        used, matched = set(), []

        # 每个 token：完整文件名优先，其次文件名包含
        for token in tokens:
            token = token.lower()
            candidates = [i for i, n in enumerate(names) if i not in used and n == token]
            if not candidates:
                candidates = [i for i, n in enumerate(names) if i not in used and token in n]
            if candidates:
                used.add(candidates[0])
                matched.append(candidates[0])

        self.view.checked = set(matched)
        self.view.last_clicked_index = matched[-1] if matched else None
        self.name_edit.setText(
            ",".join(Path(self.view.paths[i]).name for i in matched)
        )
        self.view.viewport().update()

        print(f"[匹配] 输入 {len(tokens)} 项，成功匹配 {len(matched)} 项", flush=True)

    def sync_checked_to_edit(self):

        names = [Path(self.view.paths[i]).name for i in sorted(self.view.checked)]
        self.name_edit.setText(",".join(names))

    def select_all(self):
        """勾选当前文件夹中的所有图片。"""

        if not self.view.paths:
            return

        self.view.checked = set(range(len(self.view.paths)))
        self.view.last_clicked_index = len(self.view.paths) - 1
        self.view.viewport().update()
        self.sync_checked_to_edit()

    def deselect_all(self):
        """取消所有勾选。"""

        self.view.checked.clear()
        self.view.last_clicked_index = None
        self.view.viewport().update()
        self.sync_checked_to_edit()

    # --------------------------------------------------------
    # 导出拼接缩略图
    # --------------------------------------------------------

    def stitch_selected(self):
        """
        把选中的图片按当前缩放档位的列数拼接成一张总宽 3840 的大图：
        每格为一张缩略图并带文件名，高度随行数自然增长。
        放大显示时列数为 1，即每行只有一张。

        渲染与保存放到后台线程执行，界面保持可交互。
        """

        if self._reject_if_busy():
            return

        indices = self._require_selection()

        if not indices:
            return

        # 当前档位的一行列数（放大显示时为 1）
        columns = self.view.columns()
        width, height = stitch_service.stitch_size(len(indices), columns)

        if width * height > stitch_service.STITCH_MAX_PIXELS:
            QMessageBox.warning(
                self,
                "提示",
                f"拼接图尺寸过大（{width} × {height}）。\n"
                "请减少选中数量，或先缩小到列数更多的档位再导出。",
            )
            return

        # 默认文件名：<当前文件夹名>_缩略图_<时间戳>
        if self.folder is not None:
            base = self.folder
            prefix = base.name
        else:
            base = Path.home()
            prefix = "拼接"

        default = base / f"{prefix}_缩略图_{datetime.now():%Y%m%d_%H%M%S}.png"

        path, _ = QFileDialog.getSaveFileName(
            self,
            "保存拼接缩略图",
            str(default),
            "PNG (*.png);;JPEG (*.jpg *.jpeg)",
        )

        if not path:
            return

        # 快照当前路径与已加载图片，导出期间界面变化不影响本次任务
        paths = list(self.view.paths)
        cached = {}

        for index in indices:
            image = self.view.hq_images.get(index)
            if image is None:
                image = self.view.images.get(index)
            if image is not None:
                cached[index] = image

        self._stitch_columns = columns

        worker = StitchExportThread(
            paths, indices, columns, cached, path, self
        )
        worker.done.connect(self._on_stitch_finished)

        self._start_export_thread(worker, "拼接", len(indices))

    # --------------------------------------------------------
    # 导出线程的状态与回调
    # --------------------------------------------------------

    def _start_export_thread(self, thread, verb, total):
        """启动导出线程，并在右下角显示进度。"""

        self._export_thread = thread
        self._export_verb = verb
        self._export_total = total

        thread.progress.connect(self._update_export_progress)
        thread.failed.connect(self._on_export_failed)
        thread.finished.connect(self._on_export_thread_finished)
        thread.finished.connect(thread.deleteLater)

        self.progress_label.setText(f"{verb}中：0 / {total}")
        thread.start()

    def _update_export_progress(self, current, total):
        self.progress_label.setText(
            f"{self._export_verb}中：{current} / {total}"
        )

    def _on_stitch_finished(self, count, failed, path):

        message = f"已导出 {count} 张缩略图（{self._stitch_columns} 列）到：\n{path}"
        if failed:
            message += f"\n\n其中 {failed} 张读取失败。"

        self.progress_label.setText(f"拼接完成：{count} / {count}")
        QMessageBox.information(self, "拼接完成", message)
        self.statusBar().showMessage(
            f"拼接完成：{count} 张 -> {Path(path).name}"
        )
        QTimer.singleShot(8000, self._clear_progress_if_idle)

    def _on_batch_finished(self, count, failed, target):

        self.progress_label.setText(
            f"导出完成：{count} / {self._export_total}"
        )
        self._report_export(count, failed, Path(target))
        QTimer.singleShot(8000, self._clear_progress_if_idle)

    def _on_export_failed(self, message):

        self.progress_label.setText(f"{self._export_verb}失败")
        QMessageBox.warning(
            self, "提示", f"{self._export_verb}失败：\n{message}"
        )
        self.statusBar().showMessage(f"{self._export_verb}失败")
        QTimer.singleShot(8000, self._clear_progress_if_idle)

    def _on_export_thread_finished(self):
        self._export_thread = None

    def _reject_if_busy(self):
        """已有导出或搬运任务时提示并返回 True。"""

        if self._export_thread is not None or self._transfer_thread is not None:
            QMessageBox.information(self, "提示", "已有任务正在进行，请稍候。")
            return True
        return False

    def _clear_progress_if_idle(self):
        if self._export_thread is None and self._transfer_thread is None:
            self.progress_label.clear()

    # --------------------------------------------------------
    # 图片调整导出
    # --------------------------------------------------------

    def image_adjust_export(self):
        """
        「图片调整导出」入口：按选中数量分流。

        仅选中 1 张：弹出可视化编辑弹窗（可缩放 / 旋转 / 移动 / 切片）；
        选中多张：弹出批量导出弹窗（按长边像素等比缩放）。
        """

        if self._reject_if_busy():
            return

        if self.folder is None:
            QMessageBox.warning(self, "提示", "请先打开图片文件夹。")
            return

        indices = self._require_selection()

        if not indices:
            return

        if len(indices) == 1:
            self._export_single(indices[0])
        else:
            self._export_batch(indices)

    def _report_export(self, count, failed, target_dir):
        """统一弹出导出结果提示并更新状态栏。"""

        message = f"已导出 {count} 张图片到：\n{target_dir}"
        if failed:
            message += "\n\n以下文件失败：\n" + "\n".join(
                f"{name}：{error}" for name, error in failed[:10]
            )

        QMessageBox.information(self, "导出完成", message)
        self.statusBar().showMessage(f"导出完成：{count} 张 -> {target_dir.name}")

    def _export_single(self, index):
        """单张图片：可视化编辑后按需切片导出。"""

        path = self.view.paths[index]
        source_stem = Path(path).stem

        try:
            image = load_image(path, full=True)
        except Exception as e:
            QMessageBox.warning(self, "提示", f"读取图片失败：\n{e}")
            return

        dialog = SingleExportDialog(image, source_stem, self.folder, self)

        if dialog.exec() != QDialog.DialogCode.Accepted or dialog.options is None:
            return

        options = dialog.options

        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)

        try:
            count, failed, target_dir = export_service.export_single_slices(
                options["image"], options, source_stem
            )
        finally:
            QApplication.restoreOverrideCursor()

        self._report_export(count, failed, target_dir)

    def _export_batch(self, indices):
        """多张图片：在后台线程按长边像素等比缩放导出。"""

        dialog = BatchExportDialog(len(indices), self.folder, self)

        if dialog.exec() != QDialog.DialogCode.Accepted or dialog.options is None:
            return

        worker = BatchExportThread(
            list(self.view.paths), indices, dialog.options, self
        )
        worker.done.connect(self._on_batch_finished)

        self._start_export_thread(worker, "导出", len(indices))

    # --------------------------------------------------------
    # 文件搬运
    # --------------------------------------------------------

    def selected_indices(self):

        self.match_names()
        return sorted(self.view.checked)

    def _require_selection(self):
        """返回选中的索引列表；无选择时提示用户并返回空列表。"""

        indices = self.selected_indices()

        if not indices:
            QMessageBox.information(self, "提示", "没有匹配到任何文件。")

        return indices

    def _after_transfer(self, title, message, status, success, reload=False,
                        open_folder=None):

        open_explorer = False
        open_in_app = False

        if open_folder is None:

            QMessageBox.information(self, title, message)

        else:

            # 复制 / 移动成功后，额外提供打开目标文件夹的选项
            box = QMessageBox(self)
            box.setWindowTitle(title)
            box.setIcon(QMessageBox.Icon.Information)
            box.setText(message)

            explorer_button = box.addButton(
                "在文件管理器中打开文件夹", QMessageBox.ButtonRole.ActionRole
            )
            app_button = box.addButton(
                "在选片助手中打开文件夹", QMessageBox.ButtonRole.ActionRole
            )
            ok_button = box.addButton(
                "确定", QMessageBox.ButtonRole.AcceptRole
            )
            set_button_role(ok_button, "primary")
            box.setDefaultButton(ok_button)
            box.exec()

            clicked = box.clickedButton()
            open_explorer = clicked is explorer_button
            open_in_app = clicked is app_button

        # 在选片助手中打开：直接切换到目标文件夹，不再刷新原来的文件夹
        if open_in_app:
            self.load_folder(Path(open_folder))
            self.statusBar().showMessage(status)
            return

        # 先启动文件夹窗口，避免后续整理工作 / 重新扫描目录拖慢它的出现
        if open_explorer:
            self._open_folder(open_folder)

        self.statusBar().showMessage(status)

        # 成功后取消所有勾选并清空输入框
        if success:
            self.view.checked.clear()
            self.view.last_clicked_index = None
            self.name_edit.clear()
            self.view.viewport().update()

        # 移动成功后刷新列表（源文件已不在原文件夹）。
        # 推迟到下一轮事件循环，避免 stop() 等待线程结束等耗时操作
        # 抢占资源管理器窗口的启动与绘制。
        if reload and self.folder is not None:
            QTimer.singleShot(0, self._reload_folder)

    def _reload_folder(self):

        if self.folder is not None:
            self.load_folder(self.folder)

    def _open_folder(self, folder):
        """在系统文件管理器中打开指定文件夹（Windows 使用新的 Explorer 窗口）。"""

        path = Path(folder)

        if not path.is_dir():
            QMessageBox.warning(self, "提示", "文件夹不存在，无法打开。")
            return

        try:
            if os.name == "nt":
                # 使用 Qt 的分离启动：不等待、不继承本进程的标准句柄，
                # 比 subprocess 在窗口模式下启动更快也更稳定。
                # PySide6 返回 (是否启动, 进程号)，其余绑定可能只返回 bool。
                result = QProcess.startDetached("explorer.exe", [str(path)])
                started = result[0] if isinstance(result, tuple) else result
                if not started:
                    QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
            else:
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
        except Exception as e:
            QMessageBox.warning(self, "提示", f"打开文件夹失败：\n{e}")

    def _collect(self, move):
        """收集待处理文件，返回 (indices, sources, verb)，无有效选择时返回 None。"""

        indices = self._require_selection()

        if not indices:
            return None

        sources = [self.view.paths[i] for i in indices]
        return indices, sources, ("移动" if move else "复制")

    def _transfer_to_new_folder(self, move):
        """复制 / 移动到新建的「筛选_xx」文件夹。"""

        if self._reject_if_busy():
            return

        if self.folder is None:
            QMessageBox.warning(self, "提示", "请先打开图片文件夹。")
            return

        collected = self._collect(move)
        if collected is None:
            return

        _, sources, verb = collected

        target = transfer_service.next_filter_folder(self.folder)
        self._start_transfer(sources, target, move, verb)

    def _transfer_to_folder(self, move):
        """复制 / 移动到指定文件夹。"""

        if self._reject_if_busy():
            return

        collected = self._collect(move)
        if collected is None:
            return

        _, sources, verb = collected

        start = self.folder if self.folder is not None else Path.home()
        target = QFileDialog.getExistingDirectory(
            self, f"选择要{verb}到的文件夹", str(start)
        )
        if not target:
            return

        self._start_transfer(sources, Path(target), move, verb)

    # --------------------------------------------------------
    # 搬运线程的状态与回调
    # --------------------------------------------------------

    def _start_transfer(self, sources, target, move, verb):
        """启动后台搬运线程，并在右下角显示进度。"""

        # 移动会删除源文件，先暂停读取并结束加载线程，避免文件被占用
        if move:
            self.loaders.pause()

        self._transfer_verb = verb
        self._transfer_total = len(sources)
        self._transfer_move = move

        worker = TransferThread(sources, target, move, self)
        worker.progress.connect(self._update_transfer_progress)
        worker.done.connect(self._on_transfer_finished)
        worker.failed.connect(self._on_transfer_failed)
        worker.finished.connect(self._on_transfer_thread_finished)
        worker.finished.connect(worker.deleteLater)

        self._transfer_thread = worker
        self.progress_label.setText(f"{verb}中：0 / {len(sources)}")
        worker.start()

    def _update_transfer_progress(self, current, total):
        self.progress_label.setText(
            f"{self._transfer_verb}中：{current} / {total}"
        )

    def _on_transfer_finished(self, target, copied, conflicts, failed):
        """搬运结束：提示成功数、冲突文件与失败文件。"""

        verb = self._transfer_verb

        message = f"已{verb} {copied} 个文件到：\n{target}"

        if conflicts:
            message += (
                f"\n\n以下 {len(conflicts)} 个文件在目标文件夹中已存在，"
                "已跳过（未修改目标文件）：\n" + self._format_names(conflicts)
            )

        if failed:
            message += (
                f"\n\n以下 {len(failed)} 个文件{verb}失败：\n"
                + self._format_names([name for name, _ in failed])
            )

        self.progress_label.setText(
            f"{verb}完成：{copied} / {self._transfer_total}"
        )

        self._after_transfer(
            f"{verb}完成",
            message,
            f"{verb}完成：{copied} 个文件 -> {Path(target).name}",
            copied > 0,
            reload=self._transfer_move,
            open_folder=target if copied > 0 else None,
        )

        QTimer.singleShot(8000, self._clear_progress_if_idle)

    @staticmethod
    def _format_names(names, limit=10):
        """把文件名列表格式化为提示文本，过多时只显示前若干个。"""

        shown = "\n".join(names[:limit])
        if len(names) > limit:
            shown += f"\n… 等共 {len(names)} 个"
        return shown

    def _on_transfer_failed(self, message):

        # 搬运异常时恢复正常读取
        self.loaders.resume()

        self.progress_label.setText(f"{self._transfer_verb}失败")
        QMessageBox.warning(
            self, "提示", f"{self._transfer_verb}失败：\n{message}"
        )
        self.statusBar().showMessage(f"{self._transfer_verb}失败")
        QTimer.singleShot(8000, self._clear_progress_if_idle)

    def _on_transfer_thread_finished(self):
        self._transfer_thread = None

    def move_to_recycle_bin(self):
        """将选中文件移动到回收站（需确认）。"""

        indices = self._require_selection()

        if not indices:
            return

        # 默认「是」，回车即选择「是」
        box = QMessageBox(self)
        box.setWindowTitle("移动到回收站")
        box.setIcon(QMessageBox.Icon.Question)
        box.setText(f"确定将选中的 {len(indices)} 个文件移动到回收站吗？")
        btn_yes = box.addButton("确定", QMessageBox.ButtonRole.YesRole)
        box.addButton("取消", QMessageBox.ButtonRole.NoRole)
        set_button_role(btn_yes, "primary")
        box.setDefaultButton(btn_yes)
        box.exec()

        if box.clickedButton() is not btn_yes:
            return

        sources = [self.view.paths[i] for i in indices]

        if not transfer_service.recycle_files(sources):
            QMessageBox.warning(self, "提示", "移动到回收站未完成。")
            return

        self._after_transfer(
            "已移动到回收站",
            f"已将 {len(sources)} 个文件移动到回收站。",
            f"已移动到回收站：{len(sources)} 个文件",
            True,
            reload=True,
        )

    # --------------------------------------------------------
    # 四个按钮的入口
    # --------------------------------------------------------

    def copy_to_new_folder(self):
        self._transfer_to_new_folder(move=False)

    def move_to_new_folder(self):
        self._transfer_to_new_folder(move=True)

    def copy_to_folder(self):
        self._transfer_to_folder(move=False)

    def move_to_folder(self):
        self._transfer_to_folder(move=True)

    # --------------------------------------------------------
    # 参数设置
    # --------------------------------------------------------

    def open_settings(self):
        """打开参数设置窗口，保存后立即生效。"""

        dialog = SettingsDialog(self)

        if dialog.exec() == QDialog.DialogCode.Accepted:

            # 缓存数量与「全部加载」开关可能变化，立即生效
            self.view.max_cache = _as_int(
                settings.get("preview_cache_size"), 80
            )
            self.view.load_all = bool(settings.get("load_all_thumbnails"))

            if self.view.load_all:
                # 立即补齐当前文件夹中尚未加载的缩略图
                self.loaders.load_all()

            # 关闭「全部加载」或调小上限时回收多余缓存
            self.view.trim_cache()

            self.statusBar().showMessage("参数已保存")

    # --------------------------------------------------------
    # 关闭
    # --------------------------------------------------------

    def closeEvent(self, event):

        # 等待正在执行的拼接 / 导出线程在当前图片处理完后结束
        if self._export_thread is not None:
            self._export_thread.cancel()
            self._export_thread.wait()
            self._export_thread = None

        # 搬运线程同理：让当前 robocopy 调用结束再退出
        if self._transfer_thread is not None:
            self._transfer_thread.cancel()
            self._transfer_thread.wait()
            self._transfer_thread = None

        self.loaders.stop()

        # 记住窗口大小与位置（最大化时使用还原后的几何尺寸）
        geometry = self.normalGeometry()
        settings.set("window_width", geometry.width())
        settings.set("window_height", geometry.height())
        settings.set("window_x", geometry.x())
        settings.set("window_y", geometry.y())
        settings.save()

        event.accept()
