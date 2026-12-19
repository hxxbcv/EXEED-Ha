"""Device tracker for 星途 EXEED (coordinates only, read-only)."""
from __future__ import annotations

from homeassistant.components.device_tracker import SourceType, TrackerEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    data = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([ExeedTracker(data["coordinator"], entry, data["device_info"])])


class ExeedTracker(CoordinatorEntity, TrackerEntity):
    """Vehicle position reported by the cloud."""

    _attr_has_entity_name = True
    _attr_name = "车辆位置"
    _attr_icon = "mdi:car"

    def __init__(self, coordinator, entry, device) -> None:
        CoordinatorEntity.__init__(self, coordinator)
        self._attr_unique_id = f"{entry.entry_id}_location"
        self._attr_device_info = device

    @property
    def _payload(self) -> dict:
        import json

        data = self.coordinator.data or {}
        raw = data.get("data")
        if isinstance(raw, str):
            try:
                return json.loads(raw)
            except ValueError:
                return {}
        return data

    @property
    def latitude(self):
        try:
            return float(self._payload.get("lat"))
        except (TypeError, ValueError):
            return None

    @property
    def longitude(self):
        try:
            return float(self._payload.get("lon"))
        except (TypeError, ValueError):
            return None

    @property
    def source_type(self):
        return SourceType.GPS

    @property
    def location_accuracy(self) -> int:
        return 10

    @property
    def extra_state_attributes(self) -> dict:
        """补充可读坐标：HA 只把 state 显示为「在家/离家」，坐标在属性里。

        中文键保留（旧模板兼容），同时给英文别名（模板/自动化里用 ASCII 键更稳）。
        坐标是 WGS-84（payload_to_wgs84 转换后），地址来自原始 GCJ-02 逆地理编码。
        """
        lat, lon = self.latitude, self.longitude
        address = getattr(self.coordinator, "address", None)
        place = getattr(self.coordinator, "place", None)
        location = f"{lat}, {lon}" if lat is not None and lon is not None else None
        return {
            "地址": address,
            "地点名": place,
            "位置": location,
            "address": address,
            "place": place,
            "location": location,
            "source_field": "lat / lon",
        }

    @property
    def available(self) -> bool:
        # 轮询失败时必须和其它实体一样不可用，否则会一直报旧坐标（旧「在家」）。
        return (
            super().available
            and self.latitude is not None
            and self.longitude is not None
        )
