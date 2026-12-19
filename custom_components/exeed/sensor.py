"""Sensor platform for 星途 EXEED."""
from __future__ import annotations

import logging

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .entity import ExeedEntity
from .mapping import ENTITIES, valid_coords

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    data = hass.data[DOMAIN][entry.entry_id]
    device = data["device_info"]
    entities = [
        ExeedSensor(data["coordinator"], entry, e, device)
        for e in ENTITIES
        if e["kind"] == "sensor"
    ]
    entities.append(ExeedCoordinateSensor(data["coordinator"], entry, device))
    entities.append(ExeedPlaceSensor(data["coordinator"], entry, device))
    async_add_entities(entities)
    _LOGGER.debug("exeed: 注册 %d 个 sensor 实体", len(entities))


class ExeedSensor(ExeedEntity, SensorEntity):
    """One read-only status field."""

    def __init__(self, coordinator, entry, entity: dict, device) -> None:
        super().__init__(coordinator, entry, entity, device)
        if entity.get("device_class") == "timestamp":
            self._attr_device_class = "timestamp"

    @property
    def native_value(self):
        if self._entity.get("device_class") == "timestamp":
            return self._parse_timestamp()
        try:
            return super().native_value
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug(
                "exeed: 解析 %s 失败: %s", self._entity.get("key"), type(err).__name__
            )
            return None

    def _parse_timestamp(self):
        """云端给的是本地时间字符串（无时区），HA 要求带时区的 datetime。"""
        raw = self._payload.get(self._entity["key"])
        if not raw:
            return None
        from homeassistant.util import dt as dt_util

        value = dt_util.parse_datetime(str(raw).replace(" ", "T"))
        if value is None:
            return None
        if value.tzinfo is None:
            tz = dt_util.get_time_zone(getattr(self.hass.config, "time_zone", None))
            value = value.replace(tzinfo=tz or dt_util.UTC)
        return value


class ExeedCoordinateSensor(ExeedEntity, SensorEntity):
    """车辆位置：优先显示逆地理编码出的中文地址，失败时退回 lat, lon。

    device_tracker 的 state 是 HA 的区域判定（在家/离家），不显示具体位置；
    这个实体用于在仪表盘上直接看到「xx 小区」这类地址。
    """

    _attr_name = "车辆地址"
    _attr_icon = "mdi:map-marker"

    def __init__(self, coordinator, entry, device) -> None:
        super().__init__(
            coordinator,
            entry,
            {"key": "__coord", "name": "车辆地址", "kind": "sensor", "confirmed": True},
            device,
        )
        self._attr_unique_id = f"{entry.entry_id}___coord"

    @property
    def native_value(self):
        if self.coordinator.address:
            return self.coordinator.address
        payload = self._payload or {}
        lat = payload.get("lat")
        lon = payload.get("lon")
        if not valid_coords(lat, lon):
            return None
        return f"{lat}, {lon}"

    @property
    def extra_state_attributes(self):
        payload = self._payload or {}
        lat, lon = payload.get("lat"), payload.get("lon")
        valid = valid_coords(lat, lon)
        return {
            "latitude": lat if valid else None,
            "longitude": lon if valid else None,
            "place": self.coordinator.place,
            "geocoded": bool(self.coordinator.address),
            "source": self.coordinator.geo_source,
        }

    @property
    def available(self) -> bool:
        return self.coordinator_ok and self.native_value is not None


class ExeedPlaceSensor(ExeedEntity, SensorEntity):
    """地点名：优先显示 AOI/POI 名称（如「xx小区」），取不到就退回完整地址。

    官方 App 的车况页显示的就是这样的地点名，而不是含省市区门牌的完整地址。
    """

    _attr_name = "地点名"
    _attr_icon = "mdi:home-map-marker"

    def __init__(self, coordinator, entry, device) -> None:
        super().__init__(
            coordinator,
            entry,
            {"key": "__place", "name": "地点名", "kind": "sensor", "confirmed": True},
            device,
        )
        self._attr_unique_id = f"{entry.entry_id}___place"

    @property
    def native_value(self):
        if self.coordinator.place:
            return self.coordinator.place
        if self.coordinator.address:
            return self.coordinator.address
        payload = self._payload or {}
        lat = payload.get("lat")
        lon = payload.get("lon")
        if not valid_coords(lat, lon):
            return None
        return f"{lat}, {lon}"

    @property
    def extra_state_attributes(self):
        payload = self._payload or {}
        lat, lon = payload.get("lat"), payload.get("lon")
        valid = valid_coords(lat, lon)
        return {
            "latitude": lat if valid else None,
            "longitude": lon if valid else None,
            "address": self.coordinator.address,
            "is_place": bool(self.coordinator.place),
            "source": self.coordinator.geo_source,
        }

    @property
    def available(self) -> bool:
        return self.coordinator_ok and self.native_value is not None
