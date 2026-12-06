# -*- coding: utf-8 -*-

"""
用户配置（JSON）。

保存在系统用户配置目录（由 QStandardPaths 决定）：
    Windows: %LOCALAPPDATA%\\MioSleet\\ImageThumbToDetailViewer\\config.json
    macOS  : ~/Library/Application Support/ImageThumbToDetailViewer/config.json
    Linux  : ~/.config/ImageThumbToDetailViewer/config.json

文件缺失、损坏或不可写时自动退回默认值，不影响程序运行。
"""

import json
from pathlib import Path

from PySide6.QtCore import QStandardPaths

from .constants import PREVIEW_MAX_EDGE


# 所有可持久化的配置项及其默认值
DEFAULTS = {
    # 预览图最长边（像素），越小越省内存
    "preview_max_edge": PREVIEW_MAX_EDGE,
    # 预览图 / 完整画质的并行读取线程数
    "preview_workers": 4,
    "hq_workers": 2,
    # 内存中保留的缩略图数量（勾选「全部加载缩略图」时不受限制）
    "preview_cache_size": 80,
    # 打开文件夹后是否直接加载全部缩略图
    "load_all_thumbnails": False,
    # robocopy 线程数与单次调用的文件数
    "robocopy_threads": 16,
    "robocopy_chunk": 50,
    # 上次打开的文件夹
    "last_folder": "",
    # 图片调整导出的默认值（与输入框一致，按文本保存）
    "export_format": "jpg",
    "export_max_bytes_mb": "",
    "export_long_edge": "",
    # 主窗口大小与位置
    "window_width": 1440,
    "window_height": 920,
    "window_x": None,
    "window_y": None,
}

_cache = None


def config_path() -> Path:
    """返回配置文件路径（目录不存在时自动创建）。"""

    base = QStandardPaths.writableLocation(
        QStandardPaths.StandardLocation.AppConfigLocation
    )

    folder = (
        Path(base) if base
        else Path.home() / ".config" / "ImageThumbToDetailViewer"
    )
    folder.mkdir(parents=True, exist_ok=True)

    return folder / "config.json"


def _load() -> dict:
    """读取配置；缺失或出错时返回默认值。"""

    values = dict(DEFAULTS)
    path = config_path()

    if path.is_file():
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                # 只接受已知配置项，忽略多余字段
                for key in DEFAULTS:
                    if key in data:
                        values[key] = data[key]
        except Exception as e:
            print(f"[配置] 读取失败，使用默认值：{e}", flush=True)

    return values


def get(key):
    """读取配置项（首次访问时加载文件）。"""

    global _cache

    if _cache is None:
        _cache = _load()

    return _cache.get(key, DEFAULTS.get(key))


def set(key, value):
    """修改内存中的配置，需调用 save() 才会写入文件。"""

    global _cache

    if _cache is None:
        _cache = _load()

    _cache[key] = value


def save():
    """把当前配置写入文件；失败只记录日志。"""

    global _cache

    if _cache is None:
        return

    path = config_path()
    temp = path.parent / (path.name + ".tmp")

    try:
        with open(temp, "w", encoding="utf-8") as f:
            json.dump(_cache, f, ensure_ascii=False, indent=2)
        temp.replace(path)
    except Exception as e:
        print(f"[配置] 保存失败：{e}", flush=True)
