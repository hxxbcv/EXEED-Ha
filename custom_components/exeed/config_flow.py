"""Config flow for 星途 EXEED."""
from __future__ import annotations

import logging
from typing import Any

import aiohttp
import voluptuous as vol

from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers import selector

from .api import ExeedApi, ExeedApiError, ExeedAuthError, normalize_token, pick_vehicle
from .const import (
    CONF_AMAP_KEY,
    CONF_EAPP_TOKEN,
    CONF_UPDATE_INTERVAL,
    CONF_VIN,
    DEFAULT_UPDATE_INTERVAL,
    DOMAIN,
    MIN_UPDATE_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)


class ExeedConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None):
        """Step 1: choose authentication method."""
        if user_input is not None:
            return await self.async_step_token()
        # 目前只有 eApp token 路径可验证，直接进入该步骤，不展示空表单
        return await self.async_step_token()

    async def async_step_token(self, user_input: dict[str, Any] | None = None):
        """eApp token based setup (the only path verified end-to-end today)."""
        errors: dict[str, str] = {}
        if user_input is not None:
            token = normalize_token(user_input[CONF_EAPP_TOKEN])
            session = async_get_clientsession(self.hass)
            api = ExeedApi(session, vin="", eapp_token=token)
            try:
                vehicles = await api.async_vehicles()
                if not vehicles:
                    errors["base"] = "no_vehicle"
                else:
                    entry = None
                    if self.source == config_entries.SOURCE_REAUTH:
                        # 不依赖 _get_reauth_entry 快捷 API（2024.11 才公开），
                        # 直接从 context 取原条目，兼容范围更宽；找不到就 abort，
                        # 不落回「新建条目」分支。
                        entry_id = self.context.get("entry_id")
                        entry = (
                            self.hass.config_entries.async_get_entry(entry_id)
                            if entry_id
                            else None
                        )
                        if entry is None:
                            # 重新认证却找不到原条目：不要落回「新建条目」分支。
                            return self.async_abort(reason="reauth_failed")
                    expected_vin = entry.data.get(CONF_VIN) if entry else None
                    vehicle = pick_vehicle(vehicles, expected_vin)
                    if expected_vin and vehicle is None:
                        errors["base"] = "wrong_vehicle"
                    elif vehicle is None:
                        vehicle = pick_vehicle(vehicles, None)
                    if vehicle is not None:
                        vin = vehicle.get("vin") or vehicle.get("VIN")
                        api.vin = vin
                        if not api.sdk_token_valid():
                            await api.async_refresh_sdk_token()
                        await api.async_vehicle_details()
                        new_data = {
                            CONF_EAPP_TOKEN: token, CONF_VIN: vin,
                            "sdk_token": api.sdk_token, "user_id": api.user_id,
                        }
                        if entry is not None:
                            # 重新认证：不能走 _abort_if_unique_id_configured（该 VIN
                            # 已被原条目占用，会直接 abort「已配置」），而是更新原条目。
                            # HA 2024.11+ 的推荐写法 data_updates= 会合并进现有 data。
                            return self.async_update_reload_and_abort(
                                entry, data_updates=new_data
                            )
                        await self.async_set_unique_id(vin)
                        self._abort_if_unique_id_configured()
                        return self.async_create_entry(
                            title=f"星途 {vin[-6:]}", data=new_data
                        )
            except ExeedAuthError as err:
                _LOGGER.warning("eApp token check failed: %s", err)
                errors["base"] = "auth"
            except ExeedApiError as err:
                _LOGGER.warning("eApp API error: %s", err)
                errors["base"] = "cannot_connect"
            except (aiohttp.ClientError, TimeoutError, OSError):
                # aiohttp 的 timeout= 到期抛的是 asyncio.TimeoutError（3.11+ 即 TimeoutError），
                # 不是 ClientError 子类；DNS/连接失败可能是 OSError（含 ssl.SSLError），
                # 都要兜住，否则配置流直接崩成 Unknown error。
                errors["base"] = "cannot_connect"
        return self.async_show_form(
            step_id="token",
            data_schema=vol.Schema(
                {vol.Required(CONF_EAPP_TOKEN): selector.TextSelector(
                    selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD))}
            ),
            errors=errors,
            description_placeholders={
                "hint": "当前仅「eApp token」路径已完整验证；短信登录链路仍在验证中。"
            },
        )

    async def async_step_reauth(self, entry_data: dict[str, Any]):
        """Re-authenticate: ask for a fresh eApp token."""
        return await self.async_step_token()

    async def async_step_sms(self, user_input: dict[str, Any] | None = None):
        """Placeholder for the SMS flow (not enabled until verified)."""
        return self.async_abort(reason="sms_not_verified")

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return ExeedOptionsFlow(config_entry)


class ExeedOptionsFlow(config_entries.OptionsFlow):
    """Polling interval options."""

    def __init__(self, entry) -> None:
        self.entry = entry

    async def async_step_init(self, user_input: dict[str, Any] | None = None):
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Optional(
                        CONF_UPDATE_INTERVAL,
                        default=self.entry.options.get(
                            CONF_UPDATE_INTERVAL, DEFAULT_UPDATE_INTERVAL),
                    ): vol.All(vol.Coerce(int), vol.Range(min=MIN_UPDATE_INTERVAL, max=3600)),
                    vol.Optional(
                        CONF_AMAP_KEY,
                        default=self.entry.options.get(CONF_AMAP_KEY, ""),
                    ): str,
                }
            ),
        )
