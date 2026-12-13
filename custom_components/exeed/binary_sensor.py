"""Binary sensor platform for 星途 EXEED."""
from __future__ import annotations

import logging

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .entity import ExeedEntity
from .mapping import ENTITIES

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    data = hass.data[DOMAIN][entry.entry_id]
    device = data["device_info"]
    entities = [
        ExeedBinarySensor(data["coordinator"], entry, e, device)
        for e in ENTITIES
        if e["kind"] == "binary"
    ]
    async_add_entities(entities)
    _LOGGER.debug("exeed: 注册 %d 个 binary_sensor 实体", len(entities))


class ExeedBinarySensor(ExeedEntity, BinarySensorEntity):
    """Read-only open/closed style state."""

    @property
    def is_on(self):
        """HA 的 BinarySensorEntity 只看 is_on，不看 native_value。

        之前没有实现它，导致所有 binary 实体在 HA 里一律显示「未知」。
        """
        return self.native_value == "on"
