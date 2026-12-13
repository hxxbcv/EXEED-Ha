"""Shared entity base for 星途 EXEED."""
from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import ATTR_CONFIRMED, ATTR_RAW_VALUE, DOMAIN
from .mapping import to_state


class ExeedEntity(CoordinatorEntity):
    """Base entity bound to one status field."""

    _attr_has_entity_name = True

    def __init__(self, coordinator, entry, entity: dict, device: DeviceInfo) -> None:
        super().__init__(coordinator)
        self._entry = entry
        self._entity = entity
        self._attr_unique_id = f"{entry.entry_id}_{entity['key']}"
        # 第四批高级字段默认禁用：装了不刷屏，需要时在实体设置里手动启用
        self._attr_entity_registry_enabled_default = not entity.get("disabled", False)  # 现已全部默认启用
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
        # 1. icon_on / icon_off 按状态切换（见下面的 icon property）；
        # 2. mapping 里显式写的 icon（sensor 用）；
        # 3. HA 的 device_class 内置图标（binary 全部走这条，图标随状态变化）。
        # binary 实体即使写了 icon 也不用，否则会盖掉 device_class 的动态图标；
        # battery 类的 sensor 同理，交给前端按电量画电池。
        is_binary = entity.get("kind") == "binary"
        if is_binary or entity.get("device_class") == "battery":
            self._attr_icon = None
        else:
            self._attr_icon = entity.get("icon")
        self._icon_on = entity.get("icon_on")
        self._icon_off = entity.get("icon_off")
        # 不要依赖 HA 的 _attr_extra_state_attributes：2026.x 起它只有类型注解、
        # 没有类级默认值，未赋值时访问会抛 AttributeError（曾导致实体添加失败）。
        self._exeed_attrs: dict = {}
        self._attr_device_info = device

    @property
    def icon(self):
        """状态相关的图标对（如充电口的插头/断开插头），否则回落到固定图标。"""
        if self._icon_on or self._icon_off:
            return self._icon_on if self.native_value == "on" else self._icon_off
        return getattr(self, "_attr_icon", None)

    @property
    def _payload(self) -> dict:
        data = self.coordinator.data or {}
        if isinstance(data, dict) and isinstance(data.get("data"), str):
            import json

            try:
                return json.loads(data["data"])
            except ValueError:
                return {}
        return data if isinstance(data, dict) else {}

    @property
    def available(self) -> bool:
        try:
            return super().available and self.native_value is not None
        except Exception:  # noqa: BLE001 - 单个实体解析失败不应影响整体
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
