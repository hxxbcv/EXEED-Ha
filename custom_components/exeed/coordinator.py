"""DataUpdateCoordinator for 星途 EXEED."""
from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

import aiohttp

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

import time

from .api import ExeedApi, ExeedAuthError, ExeedError
from .auth import KEEPALIVE_INTERVAL, keepalive, needs_warning, token_info
from .geocode import async_reverse_geocode
from .mapping import payload_to_wgs84
from .const import (
    CONF_AMAP_KEY,
    CONF_UPDATE_INTERVAL,
    DEFAULT_UPDATE_INTERVAL,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)


class ExeedCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Share a single status response between every entity."""

    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry, api: ExeedApi
    ) -> None:
        interval = entry.options.get(CONF_UPDATE_INTERVAL, DEFAULT_UPDATE_INTERVAL)
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(seconds=interval),
            config_entry=entry,
        )
        self.api = api
        self.vehicle: dict[str, Any] = {}
        self.failures = 0
        self.amap_key = entry.options.get(CONF_AMAP_KEY, "")
        self.address: str | None = None
        self.place: str | None = None
        self.geo_source: str | None = None
        self._address_key: tuple | None = None
        self._last_keepalive = 0.0
        self.token_info = token_info(api.eapp_token)
        if needs_warning(self.token_info):
            _LOGGER.warning(
                "eApp token 将在 %.1f 天后过期，请准备重新认证", self.token_info["days_left"]
            )

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            if not self.api.sdk_token_valid():
                await self.api.async_refresh_sdk_token()
            data = await self.api.async_fetch_status()
            self.failures = 0
            await self._async_update_address(data)  # 高德要 GCJ-02，先用原始坐标
            await self._async_maybe_keepalive()
            return payload_to_wgs84(data)
        except ExeedAuthError as err:
            # One retry: the access token may simply have expired server-side.
            try:
                await self.api.async_refresh_sdk_token()
                data = await self.api.async_fetch_status()
                self.failures = 0
                await self._async_update_address(data)
                return payload_to_wgs84(data)
            except ExeedAuthError as err2:
                raise ConfigEntryAuthFailed(str(err2)) from err2
            except ExeedError as err2:
                raise UpdateFailed(str(err2)) from err2
            except (aiohttp.ClientError, TimeoutError) as err2:
                self.failures += 1
                raise UpdateFailed(f"网络错误: {type(err2).__name__}: {err2}") from err2
        except ExeedError as err:
            self.failures += 1
            raise UpdateFailed(str(err)) from err
        except (aiohttp.ClientError, TimeoutError) as err:
            self.failures += 1
            raise UpdateFailed(f"网络错误: {type(err).__name__}: {err}") from err

    async def _async_update_address(self, data: dict) -> None:
        """车辆坐标不变就不重复逆地理编码。"""
        lat, lon = data.get("lat"), data.get("lon")
        if lat in (None, "") or lon in (None, ""):
            return
        key = (str(lat), str(lon))
        if key == self._address_key and self.address:
            return
        self._address_key = key
        result = await async_reverse_geocode(self.hass, lat, lon, self.amap_key)
        if result:
            self.address = result.get("address")
            self.place = result.get("place")
            self.geo_source = result.get("source")
        _LOGGER.debug("exeed: 车辆地址 %s / 地点名 %s", self.address, self.place)

    async def _async_maybe_keepalive(self) -> None:
        """Touch the eApp session every few hours (best effort)."""
        now = time.time()
        if now - self._last_keepalive < KEEPALIVE_INTERVAL:
            return
        self._last_keepalive = now
        await keepalive(self.api)
