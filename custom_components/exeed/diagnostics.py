"""Redacted diagnostics for 星途 EXEED."""
from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .const import DOMAIN


def token_exp(token: str | None) -> int | None:
    """exp of a JWT (tolerates the NTSP prefix), or None."""
    import base64
    import json

    if not token:
        return None
    raw = token[4:] if token.startswith("NTSP") else token
    parts = raw.split(".")
    if len(parts) < 2:
        return None
    try:
        claims = json.loads(base64.urlsafe_b64decode(parts[1] + "=" * (-len(parts[1]) % 4)))
    except Exception:  # noqa: BLE001
        return None
    exp = claims.get("exp")
    return int(exp) if isinstance(exp, (int, float)) else None

# 一律小写；_redact() 用 k.lower() 比对，键名大小写不影响命中。
REDACT_KEYS = {
    "eapp_token", "sdk_token", "sdk_refresh_token", "access_token", "token",
    "vin", "lat", "lon", "mobile", "phone", "telephone", "sign",
    "user_id", "userid", "amap_key", "amapkey",
}
# 含 VIN / 经纬度 / 地址的实体不暴露 state 值。
SENSITIVE_ENTITY_KEYS = {"vin", "lat", "lon", "coord", "place", "location", "address"}
# Fields that are safe to expose from the status payload.
KEEP_FIELDS = {
    "electricitySurplus", "oilSurplus", "odometer", "chargingFlag", "doorLock",
    "frontLeftDoor", "frontRightDoor", "backLeftDoor", "backRightDoor",
    "trunkDoor", "hood", "leftFrontTyrekPa", "rightFrontTyrekPa",
    "leftRearTyrekPa", "rightRearTyrekPa", "inCarTemperature", "speedCar",
    "gearState", "bmsState", "systemDatetime",
}


def _redact(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {k: ("**redacted**" if k.lower() in REDACT_KEYS else _redact(v))
                for k, v in obj.items()}
    if isinstance(obj, list):
        return [_redact(v) for v in obj]
    return obj


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    data = hass.data.get(DOMAIN, {}).get(entry.entry_id, {})
    coordinator = data.get("coordinator")
    payload = coordinator.data or {} if coordinator else {}
    if isinstance(payload.get("data"), str):
        import json

        try:
            payload = json.loads(payload["data"])
        except ValueError:
            payload = {}
    status = {k: payload.get(k) for k in KEEP_FIELDS if k in payload}

    # --- why might entities show no data? capture coordinator + entity facts ---
    coord_info: dict[str, Any] = {}
    if coordinator is not None:
        last_exc = getattr(coordinator, "last_exception", None)
        coord_info = {
            "last_update_success": coordinator.last_update_success,
            "update_interval_s": (
                coordinator.update_interval.total_seconds()
                if coordinator.update_interval
                else None
            ),
            "failures": getattr(coordinator, "failures", None),
            "last_exception": f"{type(last_exc).__name__}: {last_exc}" if last_exc else None,
            "eapp_token_exp": (getattr(coordinator, "token_info", None) or {}).get("exp"),
            "sdk_token_exp": (
                token_exp(getattr(data.get("api"), "sdk_token", None))
            ),
        }

    ents: list[dict[str, Any]] = []
    reg = er.async_get(hass)
    for item in reg.entities.values():
        if item.config_entry_id != entry.entry_id:
            continue
        state = hass.states.get(item.entity_id)
        suffix = (
            item.unique_id[len(entry.entry_id):].lstrip("_")
            if item.unique_id.startswith(entry.entry_id)
            else item.unique_id
        )
        sensitive = suffix in SENSITIVE_ENTITY_KEYS or any(
            suffix.endswith(f"_{k}") for k in SENSITIVE_ENTITY_KEYS
        )
        ents.append(
            {
                "entity_id": item.entity_id,
                "disabled": item.disabled_by is not None,
                "state": (
                    "**redacted**"
                    if sensitive
                    else (state.state if state else "<not in state machine>")
                ),
            }
        )
    entities_info = {
        "total": len(ents),
        "enabled": sum(1 for e in ents if not e["disabled"]),
        "disabled": sum(1 for e in ents if e["disabled"]),
        "states_sample": ents[:12],
    }
    return {
        "entry": _redact(dict(entry.data)),
        "coordinator": coord_info,
        "entities": entities_info,
        "options": _redact(dict(entry.options)),
        "status_fields_present": len(payload) if isinstance(payload, dict) else 0,
        "status_sample": status,
    }
