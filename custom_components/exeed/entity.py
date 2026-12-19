"""Shared entity base for 星途 EXEED."""
from __future__ import annotations

import json
import logging

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import ATTR_CONFIRMED, ATTR_RAW_VALUE, DOMAIN
from .mapping import to_state

_LOGGER = logging.getLogger(__name__)


class ExeedEntity(CoordinatorEntity):
    """Base entity bound to one status field."""

    _attr_has_entity_name = True

    def __init__(self, coordinator, entry, entity: dict, device: DeviceInfo) -> None:
        super().__init__(coordinator)
        self._entry = entry
        self._entity = entity
        self._attr_unique_id = f"{entry.entry_id}_{entity['key']}"
        # 默认启用；mapping 里 disabled=True 的（旧口径续航等）默认禁用，
        # 需要时在实体设置里手动启用。
        self._attr_entity_registry_enabled_default = not entity.get("disabled", False)
        self._attr_name = entity["name"]
        if not entity.get("confirmed", True):
            self._attr_name = entity["name"] + " (待确认)"
        if entity.get("unit"):
            self._attr_native_unit_of_measurement = entity["unit"]
        if entity.get("device_class"):
            self._attr_device_class = entity["device_class"]
        if entity.get("state_class"):
            self._attr_state_class = entity["state_class"]
        # 图标来源（优先级从高到低）：
        # 1. mapping 里显式写的 icon；
        # 2. HA 的 device_class 内置图标（车锁、胎压告警等，随状态变化）。
        # battery 类 sensor 例外：不写死图标，交给前端按电量画电池。
        if entity.get("device_class") == "battery":
            self._attr_icon = None
        else:
            self._attr_icon = entity.get("icon")
        # 不要依赖 HA 的 _attr_extra_state_attributes：2026.x 起它只有类型注解、
        # 没有类级默认值，未赋值时访问会抛 AttributeError（曾导致实体添加失败）。
        self._exeed_attrs: dict = {}
        self._payload_cache: tuple | None = None
        self._attr_device_info = device

    @property
    def _payload(self) -> dict:
        """解析后的车况 payload，按 coordinator.data 的对象身份缓存。

        HA 写每个实体的 state 时会依次读 state / available / attributes，
        每轮 100+ 个实体如果每次都 json.loads 会解析几百次；按 id(data) 缓存后
        coordinator 每轮产出新 dict 时自然失效。
        """
        data = self.coordinator.data
        cache = getattr(self, "_payload_cache", None)
        if cache is not None and cache[0] is data:
            return cache[1]
        if isinstance(data, dict) and isinstance(data.get("data"), str):
            try:
                parsed = json.loads(data["data"])
                if not isinstance(parsed, dict):
                    parsed = {}
            except ValueError:
                parsed = {}
        else:
            parsed = data if isinstance(data, dict) else {}
        self._payload_cache = (data, parsed)
        return parsed

    @property
    def coordinator_ok(self) -> bool:
        """协调器级可用性（不含实体自身的 native_value 判定）。

        子类重写 native_value 时若想判断「协调器正常且我这次有值」，
        用 ``self.coordinator_ok and self.native_value is not None``，避免
        ``super().available`` 经由 MRO 绕回自身的 native_value。
        """
        return bool(getattr(self.coordinator, "last_update_success", False))

    @property
    def available(self) -> bool:
        try:
            return self.coordinator_ok and self.native_value is not None
        except Exception as err:  # noqa: BLE001 - 单个实体解析失败不应影响整体
            _LOGGER.debug(
                "exeed: 解析实体 %s 失败: %s", self._entity.get("key"), type(err).__name__
            )
            return False

    @property
    def native_value(self):
        state, _attrs = to_state(self._entity, self._payload)
        return state

    @property
    def extra_state_attributes(self) -> dict:
        _state, attrs = to_state(self._entity, self._payload)
        base = dict(getattr(self, "_attr_extra_state_attributes", None) or {})
        base.update(self._exeed_attrs)
        base.update(attrs)
        if self._entity.get("extra"):
            base["note"] = self._entity["extra"]
        if self._entity["kind"] == "binary":
            base[ATTR_RAW_VALUE] = attrs.get(ATTR_RAW_VALUE)
        return base
