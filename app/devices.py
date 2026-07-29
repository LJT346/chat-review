"""机型预设加载模块。

机型是一组渲染参数（viewport、外框样式、状态栏样式等），配置化维护于
``app/devices.json``，模板按参数组合渲染，不为每个机型单独写模板。
"""

from __future__ import annotations

import json
from functools import lru_cache
from typing import Any

from app import config

#: 机型预设的类型别名：devices.json 中的一个对象
Device = dict[str, Any]


@lru_cache(maxsize=1)
def load_devices() -> list[Device]:
    """读取并缓存全部机型预设。

    Returns:
        list[Device]: devices.json 中定义的机型预设列表。
    """
    with open(config.DEVICES_JSON, encoding="utf-8") as f:
        return json.load(f)


def get_device(device_id: str) -> Device:
    """按 ID 查找机型预设。

    Args:
        device_id: 机型预设 ID，如 ``iphone15pro``。

    Returns:
        Device: 对应的机型预设。

    Raises:
        ValueError: 机型 ID 不存在。
    """
    devices = load_devices()
    for d in devices:
        if d["id"] == device_id:
            return d
    raise ValueError(f"未知机型预设：{device_id}")


def has_device(device_id: str) -> bool:
    """判断机型预设是否存在。

    Args:
        device_id: 机型预设 ID。

    Returns:
        bool: 存在返回 ``True``。
    """
    return any(device["id"] == device_id for device in load_devices())
