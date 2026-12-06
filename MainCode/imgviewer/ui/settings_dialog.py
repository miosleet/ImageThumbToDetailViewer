# -*- coding: utf-8 -*-

"""
参数设置弹窗。

用于修改保存在用户配置目录（config.json）中的可调参数。
点击「保存」立即写入配置文件，各模块在下次使用时读取新值。
"""

from PySide6.QtGui import QIntValidator
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from .. import settings
from ..theme import set_button_role


class SettingsDialog(QDialog):
    """可调参数设置窗口。"""

    def __init__(self, parent=None):

        super().__init__(parent)

        self.setWindowTitle("参数设置")
        self.setMinimumWidth(560)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 20, 20, 16)
        root.setSpacing(16)

        root.addWidget(self._build_loading_box())
        root.addWidget(self._build_transfer_box())
        root.addWidget(self._build_export_box())

        button_row = QHBoxLayout()
        button_row.setSpacing(10)

        self.reset_button = QPushButton("恢复默认值")
        self.reset_button.clicked.connect(self.reset_defaults)
        button_row.addWidget(self.reset_button)

        button_row.addStretch(1)

        save_button = QPushButton("保存")
        set_button_role(save_button, "primary")
        save_button.setDefault(True)
        save_button.clicked.connect(self.accept)
        button_row.addWidget(save_button)

        cancel_button = QPushButton("取消")
        cancel_button.setAutoDefault(False)
        cancel_button.clicked.connect(self.reject)
        button_row.addWidget(cancel_button)

        root.addLayout(button_row)

        self.load_values()

    # --------------------------------------------------------
    # 界面构建
    # --------------------------------------------------------

    @staticmethod
    def _section(title):
        """构建「标题行 + 内容」的分区容器。"""

        box = QWidget()
        layout = QVBoxLayout(box)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        label = QLabel(title)
        label.setObjectName("Title")
        layout.addWidget(label)

        return box, layout

    @staticmethod
    def _hint(text):
        label = QLabel(text)
        label.setObjectName("Hint")
        label.setWordWrap(True)
        return label

    def _int_row(self, layout, text, unit, minimum, maximum, width=120):
        """构建「标签 + 整数输入框 + 单位」一行，返回输入框。"""

        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(QLabel(text))

        edit = QLineEdit()
        edit.setFixedWidth(width)
        edit.setValidator(QIntValidator(minimum, maximum, self))
        row.addWidget(edit)

        row.addWidget(QLabel(unit))
        row.addStretch(1)
        layout.addLayout(row)

        return edit

    def _build_loading_box(self):

        box, layout = self._section("图片加载")

        self.preview_edge_edit = self._int_row(
            layout, "预览最长边", "px", 64, 8192
        )
        self.preview_workers_edit = self._int_row(
            layout, "预览线程数", "个", 1, 32
        )
        self.hq_workers_edit = self._int_row(
            layout, "完整画质线程数", "个", 1, 16
        )
        self.cache_size_edit = self._int_row(
            layout, "缩略图缓存数量", "张", 10, 5000
        )

        self.load_all_check = QCheckBox("打开文件夹后加载全部缩略图")
        self.load_all_check.setToolTip(
            "勾选后打开文件夹会立即加载全部缩略图，"
            "不再按可视范围按需读取；图片较多时会占用更多内存。"
        )
        layout.addWidget(self.load_all_check)

        layout.addWidget(self._hint(
            "网格预览按「预览最长边」降采样读取，值越小越省内存；"
            "「缩略图缓存数量」是内存中保留的缩略图张数，超出后优先丢弃离可视区域最远的；"
            "勾选「加载全部缩略图」后不再按数量淘汰，缓存上限自动放宽到图片总数；"
            "完整画质始终按原图读取，线程数越多占用内存越大。"
        ))

        return box

    def _build_transfer_box(self):

        box, layout = self._section("复制 / 移动")

        self.robocopy_threads_edit = self._int_row(
            layout, "robocopy 线程数", "个", 1, 128
        )
        self.robocopy_chunk_edit = self._int_row(
            layout, "每次处理的文件数", "个", 1, 1000
        )

        layout.addWidget(self._hint(
            "仅 Windows 生效（robocopy 多线程）。机械硬盘或存储卡上线程过多反而更慢，"
            "可适当下调。"
        ))

        return box

    def _build_export_box(self):

        box, layout = self._section("图片调整导出默认值")

        format_row = QHBoxLayout()
        format_row.setSpacing(16)
        format_row.addWidget(QLabel("目标格式"))
        self.jpg_radio = QRadioButton("jpg")
        self.png_radio = QRadioButton("png")
        format_row.addWidget(self.jpg_radio)
        format_row.addWidget(self.png_radio)
        format_row.addStretch(1)
        layout.addLayout(format_row)

        size_row = QHBoxLayout()
        size_row.setSpacing(10)
        size_row.addWidget(QLabel("文件大小上限"))
        self.size_edit = QLineEdit()
        self.size_edit.setPlaceholderText("留空表示不限制")
        self.size_edit.setFixedWidth(120)
        size_row.addWidget(self.size_edit)
        size_row.addWidget(QLabel("MB"))
        size_row.addStretch(1)
        layout.addLayout(size_row)

        self.long_edge_edit = self._int_row(
            layout, "长边最大像素", "px", 1, 99999
        )

        layout.addWidget(self._hint(
            "这里的值只作为导出弹窗的初始值，弹窗内仍可临时修改；"
            "每次导出后会用当时的设置覆盖。"
        ))

        return box

    # --------------------------------------------------------
    # 读取 / 恢复 / 保存
    # --------------------------------------------------------

    def load_values(self):
        """把当前配置填入各输入框。"""

        self.preview_edge_edit.setText(str(settings.get("preview_max_edge")))
        self.preview_workers_edit.setText(str(settings.get("preview_workers")))
        self.hq_workers_edit.setText(str(settings.get("hq_workers")))
        self.cache_size_edit.setText(str(settings.get("preview_cache_size")))
        self.load_all_check.setChecked(
            bool(settings.get("load_all_thumbnails"))
        )

        self.robocopy_threads_edit.setText(str(settings.get("robocopy_threads")))
        self.robocopy_chunk_edit.setText(str(settings.get("robocopy_chunk")))

        if str(settings.get("export_format")).lower() == "png":
            self.png_radio.setChecked(True)
        else:
            self.jpg_radio.setChecked(True)

        self.size_edit.setText(str(settings.get("export_max_bytes_mb") or ""))
        self.long_edge_edit.setText(str(settings.get("export_long_edge") or ""))

    def reset_defaults(self):
        """把所有输入框恢复为内置默认值（仍需点保存才写入）。"""

        defaults = settings.DEFAULTS

        self.preview_edge_edit.setText(str(defaults["preview_max_edge"]))
        self.preview_workers_edit.setText(str(defaults["preview_workers"]))
        self.hq_workers_edit.setText(str(defaults["hq_workers"]))
        self.cache_size_edit.setText(str(defaults["preview_cache_size"]))
        self.load_all_check.setChecked(bool(defaults["load_all_thumbnails"]))

        self.robocopy_threads_edit.setText(str(defaults["robocopy_threads"]))
        self.robocopy_chunk_edit.setText(str(defaults["robocopy_chunk"]))

        if str(defaults["export_format"]).lower() == "png":
            self.png_radio.setChecked(True)
        else:
            self.jpg_radio.setChecked(True)

        self.size_edit.setText(str(defaults["export_max_bytes_mb"] or ""))
        self.long_edge_edit.setText(str(defaults["export_long_edge"] or ""))

    @staticmethod
    def _read_int(edit, name, minimum, maximum):
        """读取整数输入框，空值或超范围时抛出 ValueError。"""

        text = edit.text().strip()

        try:
            value = int(text)
        except ValueError:
            raise ValueError(f"{name}请输入 {minimum} ~ {maximum} 之间的整数。")

        if value < minimum or value > maximum:
            raise ValueError(f"{name}请输入 {minimum} ~ {maximum} 之间的整数。")

        return value

    def accept(self):
        """校验并写入配置文件。"""

        try:
            values = {
                "preview_max_edge": self._read_int(
                    self.preview_edge_edit, "预览最长边", 64, 8192
                ),
                "preview_workers": self._read_int(
                    self.preview_workers_edit, "预览线程数", 1, 32
                ),
                "hq_workers": self._read_int(
                    self.hq_workers_edit, "完整画质线程数", 1, 16
                ),
                "preview_cache_size": self._read_int(
                    self.cache_size_edit, "缩略图缓存数量", 10, 5000
                ),
                "robocopy_threads": self._read_int(
                    self.robocopy_threads_edit, "robocopy 线程数", 1, 128
                ),
                "robocopy_chunk": self._read_int(
                    self.robocopy_chunk_edit, "每次处理的文件数", 1, 1000
                ),
            }
        except ValueError as e:
            QMessageBox.warning(self, "提示", str(e))
            return

        # 长边最大像素允许留空
        long_edge = self.long_edge_edit.text().strip()
        if long_edge:
            try:
                long_edge_value = int(long_edge)
            except ValueError:
                long_edge_value = 0
            if long_edge_value <= 0:
                QMessageBox.warning(
                    self, "提示", "长边最大像素请输入正整数，或留空。"
                )
                return

        # 文件大小上限允许留空
        size_text = self.size_edit.text().strip()
        if size_text:
            try:
                megabytes = float(size_text)
            except ValueError:
                megabytes = 0
            if megabytes <= 0:
                QMessageBox.warning(
                    self, "提示", "文件大小上限请输入正数（MB），或留空。"
                )
                return

        values["export_format"] = "png" if self.png_radio.isChecked() else "jpg"
        values["export_max_bytes_mb"] = size_text
        values["export_long_edge"] = long_edge
        values["load_all_thumbnails"] = self.load_all_check.isChecked()

        for key, value in values.items():
            settings.set(key, value)

        settings.save()
        super().accept()
