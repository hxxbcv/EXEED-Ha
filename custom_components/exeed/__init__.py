"""星途 EXEED read-only integration for Home Assistant."""
from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.storage import Store

from .api import ExeedApi
from .const import CONF_EAPP_TOKEN, CONF_VIN, DOMAIN
from .coordinator import ExeedCoordinator
from .mapping import ENTITIES, expected_domains, orphan_reason

_LOGGER = logging.getLogger(__name__)

PLATFORMS = [Platform.SENSOR, Platform.BINARY_SENSOR, Platform.DEVICE_TRACKER]

# v0.3.2 起默认禁用：与 VCU 通道完全重复的「旧口径」续航字段
LEGACY_DUP_KEYS = (
    "electricitymileage",
    "electricitymileageCltc",
    "electricitymileageWltc",
    "fuelMileage",
    "fuelMileageCltc",
    "fuelMileageWltc",
)
MIGRATION_KEY = "0.3.2-legacy-dupes"
# v0.3.3：充电口回退为 sensor，清掉 v0.3.2 短暂存在过的 binary_sensor 孤儿实体
CLEANUP_KEY = "0.3.3-charging-cover"
# v0.3.4：方向盘加热的 binary 开关已删除（改为档位实体的码值映射），清掉旧实体
CLEANUP_KEY_034 = "0.3.4-steering-wheel"
_STORE_KEY = f"{DOMAIN}.migrations"


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up one vehicle."""
    session = async_get_clientsession(hass)
    vin = entry.data[CONF_VIN]
    api = ExeedApi(
        session,
        vin=vin,
        eapp_token=entry.data[CONF_EAPP_TOKEN],
        sdk_token=entry.data.get("sdk_token"),
        user_id=entry.data.get("user_id"),
    )
    coordinator = ExeedCoordinator(hass, entry, api)
    await coordinator.async_config_entry_first_refresh()

    device_info = DeviceInfo(
        identifiers={(DOMAIN, vin)},
        # 设备名不含 VIN 片段（会进设备注册表与 UI）；VIN 只在 entry 里。
        name="星纪元 ES",
        manufacturer="EXEED",
        model="星纪元 ES",
    )
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = {
        "coordinator": coordinator,
        "api": api,
        "device_info": device_info,
    }
    # 先清实体注册表（迁移 + 孤儿），再注册平台：平台变更后旧平台条目还占着
    # entity_id 时先 setup，会出现 _2 后缀或旧 state 残留。
    await _async_migrate_registry(hass, entry)
    await _async_cleanup_orphans(hass, entry)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    _LOGGER.info(
        "星途 %s 已加载：车况字段 %d 个，实体平台 %s",
        vin[-6:],
        len(coordinator.data or {}),
        ", ".join(p.value for p in PLATFORMS),
    )
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def _async_migrate_registry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """一次性迁移实体注册表。

    - v0.2.6：早期版本把全部实体默认禁用过，需要逐个重新启用；
    - v0.3.2：把与 VCU 通道重复的「旧口径」续航实体默认禁用。

    只动 disabled_by==INTEGRATION 的条目，用户手动禁用的（disabled_by==USER）不碰。
    迁移标记存在 .storage 里，避免用户手动改回后被反复覆盖：
    重新启用只在 MIGRATION_KEY 尚未记录时做一次，之后新增的默认禁用实体
    不会被每次启动复活。
    """
    registry = er.async_get(hass)
    store = Store(hass, 1, _STORE_KEY)
    migrated = set(((await store.async_load()) or {}).get("done", []))

    vin_suffix = entry.data[CONF_VIN][-6:]
    legacy_unique_ids = {f"{entry.entry_id}_{k}" for k in LEGACY_DUP_KEYS}
    changed = 0
    for reg in list(registry.entities.values()):
        if reg.config_entry_id != entry.entry_id or reg.platform != DOMAIN:
            continue
        if (
            CLEANUP_KEY_034 not in migrated
            and reg.entity_id.startswith("binary_sensor.")
            and reg.unique_id == f"{entry.entry_id}_steeringWheelState"
        ):
            registry.async_remove(reg.entity_id)
            changed += 1
            continue
        if (
            CLEANUP_KEY not in migrated
            and reg.entity_id.startswith("binary_sensor.")
            and reg.unique_id == f"{entry.entry_id}_chargingCoverState"
        ):
            registry.async_remove(reg.entity_id)
            changed += 1
            continue
        is_legacy = reg.unique_id in legacy_unique_ids
        if is_legacy:
            if reg.disabled_by is None and MIGRATION_KEY not in migrated:
                registry.async_update_entity(
                    reg.entity_id, disabled_by=er.RegistryEntryDisabler.INTEGRATION
                )
                changed += 1
        elif (
            MIGRATION_KEY not in migrated
            and reg.disabled_by is er.RegistryEntryDisabler.INTEGRATION
        ):
            registry.async_update_entity(reg.entity_id, disabled_by=None)
            changed += 1

    if MIGRATION_KEY not in migrated:
        migrated.add(MIGRATION_KEY)
    if CLEANUP_KEY not in migrated:
        migrated.add(CLEANUP_KEY)
    if CLEANUP_KEY_034 not in migrated:
        migrated.add(CLEANUP_KEY_034)
    await store.async_save({"done": sorted(migrated)})

    if changed:
        _LOGGER.info("星途 %s：实体注册表迁移完成，变更 %d 个实体", vin_suffix, changed)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        hass.data[DOMAIN].pop(entry.entry_id, None)
    return unload_ok


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def _async_cleanup_orphans(hass: HomeAssistant, entry: ConfigEntry) -> int:
    """删除实体表里的孤儿实体（每次加载都自动做），返回删除数量。

    判定规则见 ``mapping.orphan_reason``：unique_id 已不在定义中，或 unique_id
    仍在定义里但平台变了（典型是 sensor -> binary_sensor 后旧副本残留 —— HA 的
    注册表以 (domain, platform, unique_id) 为唯一键，平台变更不会替换旧条目）。
    只处理本配置条目、本集成、且 unique_id 以本条目 id 开头的条目。
    """
    registry = er.async_get(hass)
    expected = expected_domains(entry.entry_id)
    removed: list[str] = []
    for reg in list(registry.entities.values()):
        if reg.config_entry_id != entry.entry_id or reg.platform != DOMAIN:
            continue
        reason = orphan_reason(expected, entry.entry_id, reg.unique_id, reg.domain)
        if reason is None:
            continue
        removed.append(f"{reg.entity_id}({reason})")
        registry.async_remove(reg.entity_id)
    if removed:
        _LOGGER.info(
            "星途 %s：清理 %d 个孤儿实体：%s",
            entry.data[CONF_VIN][-6:],
            len(removed),
            ", ".join(removed),
        )
    return len(removed)
