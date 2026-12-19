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
from .mapping import payload_to_wgs84, valid_coords
from .const import (
    CONF_AMAP_KEY,
    CONF_UPDATE_INTERVAL,
    DEFAULT_UPDATE_INTERVAL,
    DOMAIN,
    MIN_UPDATE_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)
# 轮询失败后的退避上限：最多 1 小时一次（轮询恢复成功后立刻回到正常间隔）。
MAX_RETRY_INTERVAL = 3600


class ExeedCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Share a single status response between every entity."""

    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry, api: ExeedApi
    ) -> None:
        interval = entry.options.get(CONF_UPDATE_INTERVAL, DEFAULT_UPDATE_INTERVAL)
        self._base_interval = max(int(interval), MIN_UPDATE_INTERVAL)
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(seconds=self._base_interval),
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
        self._last_warn_day: int | None = None
        self.token_info = token_info(api.eapp_token)
        self._warn_token_if_needed()

    def _warn_token_if_needed(self) -> None:
        """到期前 7 天起每天写一次日志提醒（距离过期天数变化才提醒）。"""
        self.token_info = token_info(self.api.eapp_token)
        if not needs_warning(self.token_info):
            return
        day = int(self.token_info.get("days_left") or 0)
        if day == self._last_warn_day:
            return
        self._last_warn_day = day
        _LOGGER.warning(
            "eApp token 将在 %.1f 天后过期，请准备重新认证", self.token_info["days_left"]
        )

    def _apply_backoff(self) -> None:
        """失败退避：interval * 2^failures，封顶 MAX_RETRY_INTERVAL 秒。"""
        delay = min(self._base_interval * (2 ** min(self.failures, 8)), MAX_RETRY_INTERVAL)
        self.update_interval = timedelta(seconds=delay)

    def _reset_backoff(self) -> None:
        self.update_interval = timedelta(seconds=self._base_interval)

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            try:
                if not self.api.sdk_token_valid():
                    await self.api.async_refresh_sdk_token()
                data = await self.api.async_fetch_status()
            except ExeedAuthError:
                # One retry: the access token may simply have expired server-side.
                try:
                    await self.api.async_refresh_sdk_token()
                    data = await self.api.async_fetch_status()
                except ExeedAuthError as err2:
                    self.failures += 1
                    self._apply_backoff()
                    raise ConfigEntryAuthFailed("eApp token 已失效，请重新认证") from err2
            self.failures = 0
            self._reset_backoff()
            self._warn_token_if_needed()
            self._persist_tokens()
            await self._async_update_address(data)  # 高德要 GCJ-02，先用原始坐标
            await self._async_maybe_keepalive()
            return payload_to_wgs84(data)
        except ExeedError as err:
            self.failures += 1
            self._apply_backoff()
            raise UpdateFailed(str(err)) from err
        except (aiohttp.ClientError, TimeoutError) as err:
            self.failures += 1
            self._apply_backoff()
            raise UpdateFailed(f"网络错误: {type(err).__name__}: {err}") from err

    def _persist_tokens(self) -> None:
        """把刷新出的 sdk_token / user_id 写回 config entry（不触发 reload）。

        只更新已有条目的 data 字段，不调用 async_reload；下一次重启 setup
        直接用新 token，不必白调一次 sdk/refreshToken。
        """
        api = self.api
        if not getattr(api, "token_changed", False):
            return
        entry = self.config_entry
        if entry is None:
            return
        entry_data = dict(entry.data)
        new_sdk = getattr(api, "sdk_token", None)
        new_uid = getattr(api, "user_id", None)
        changed = False
        if new_sdk and entry_data.get("sdk_token") != new_sdk:
            entry_data["sdk_token"] = new_sdk
            changed = True
        if new_uid and entry_data.get("user_id") != new_uid:
            entry_data["user_id"] = new_uid
            changed = True
        if not changed:
            api.token_changed = False
            return
        try:
            # HA 2024.11+ 的 async_update_entry 支持 data= 并保留其余字段；
            # 显式带 minor_version 以免旧条目（<2）在 update 时抛 ValueError。
            self.hass.config_entries.async_update_entry(
                entry, data=entry_data, minor_version=2
            )
            api.token_changed = False
        except Exception as err:  # noqa: BLE001 - 写回失败不影响本轮数据
            _LOGGER.warning("exeed: 回写 sdk_token 失败: %s", type(err).__name__)

    async def _async_update_address(self, data: dict) -> None:
        """车辆坐标不变就不重复逆地理编码。"""
        lat, lon = data.get("lat"), data.get("lon")
        if not valid_coords(lat, lon):
            # 车辆未定位（空值 / 0,0 / 非法）：旧位置地址会误导，一并清空。
            self._clear_address()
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
        else:
            # 坐标变了但这次逆地理编码失败：不能继续显示上一次位置的地址。
            self._clear_address()
        _LOGGER.debug("exeed: 车辆地址 %s / 地点名 %s", self.address, self.place)

    def _clear_address(self) -> None:
        self.address = None
        self.place = None
        self.geo_source = None
        self._address_key = None

    async def _async_maybe_keepalive(self) -> None:
        """Touch the eApp session every few hours (best effort)."""
        now = time.time()
        if now - self._last_keepalive < KEEPALIVE_INTERVAL:
            return
        self._last_keepalive = now
        await keepalive(self.api)
