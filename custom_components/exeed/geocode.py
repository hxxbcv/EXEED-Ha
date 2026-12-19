"""Reverse geocoding for the vehicle position.

云端只给 lat/lon；官方 App 在手机端用高德 SDK 逆地理编码，显示的是
「xx小区」这类 **地点名（AOI / POI）**，不是完整地址。这里复刻该行为：

1. 高德 Web 服务（extensions=all，AOI → 社区 → 最近 POI → 楼栋）
2. OSM Nominatim（拿不到小区名，只做地址兜底）
3. BigDataCloud（最后兜底）

返回 ``{"address": "xx市xx区xx路1号xx小区", "place": "xx小区"|None, "source": ...}``。
高德只认 GCJ-02；实测车厂云端给的原始坐标就是 GCJ-02（v0.3.7 之前
直接拿去和 HA 的 WGS-84 zone 比对会偏 400–500 米），因此这里直接用
原始坐标请求高德，不再做任何二次坐标转换（否则会再偏一次抓错小区）。
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import math
import time
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

try:  # 包内导入；离线测试以单文件方式加载
    from .mapping import strip_province
except ImportError:  # pragma: no cover
    from mapping import strip_province

_LOGGER = logging.getLogger(__name__)

TIMEOUT = 8
# Nominatim 公共实例要求至少 1 秒一个请求，且 UA 里要带联系方式。
_NOMINATIM_INTERVAL = 1.0
_NOMINATIM_UA = "exeed-ha/0.4.6 (Home Assistant integration; https://github.com/hxxbcv/EXEED-Ha)"
# 高德 key 失效（无权限/配额耗尽）后冷却多久再试。
_AMAP_COOLDOWN = 3600.0
# 缓存有效期：过期后即使坐标不变也重新逆地理（POI 会变）。
_CACHE_TTL = 7 * 86400
# 高德返回的错误信息里这些属于「key 本身不可用」，冷却期内不再请求。
_AMAP_FATAL_INFOS = (
    "INVALID_USER_KEY",
    "USERKEY_PLAT_NOMATCH",
    "DAILY_QUERY_OVER_LIMIT",
    "OVER_DAILY_LIMIT",
    "USER_DAILY_QUERY_OVER_LIMIT",
    "NOELIGIBLE_DAILY_QUERY",
    "ACCOUNT_NOT_ACTIVATED",
    "INSUFFICIENT_PRIVILEGES",
)
_PI = math.pi
_GCJ_A = 6378245.0
_GCJ_EE = 0.00669342162296594323
# 缓存值: {"result": ..., "ts": epoch, "source": "amap"|"nominatim"|"bigdatacloud"}
_CACHE: dict[tuple, dict[str, Any]] = {}
_CACHE_MAX = 256
_AMAP_COOLDOWN_KEY: tuple[str, float] | None = None
_NOMINATIM_NEXT_TS = 0.0


def _out_of_china(lat: float, lon: float) -> bool:
    return not (73.66 < lon < 135.05 and 3.86 < lat < 53.55)


def _transform_lat(x: float, y: float) -> float:
    ret = -100.0 + 2.0 * x + 3.0 * y + 0.2 * y * y + 0.1 * x * y
    ret += 0.2 * math.sqrt(abs(x))
    ret += (20.0 * math.sin(6.0 * x * _PI) + 20.0 * math.sin(2.0 * x * _PI)) * 2.0 / 3.0
    ret += (20.0 * math.sin(y * _PI) + 40.0 * math.sin(y / 3.0 * _PI)) * 2.0 / 3.0
    ret += (160.0 * math.sin(y / 12.0 * _PI) + 320 * math.sin(y * _PI / 30.0)) * 2.0 / 3.0
    return ret


def _transform_lon(x: float, y: float) -> float:
    ret = 300.0 + x + 2.0 * y + 0.1 * x * x + 0.1 * x * y
    ret += 0.1 * math.sqrt(abs(x))
    ret += (20.0 * math.sin(6.0 * x * _PI) + 20.0 * math.sin(2.0 * x * _PI)) * 2.0 / 3.0
    ret += (20.0 * math.sin(x * _PI) + 40.0 * math.sin(x / 3.0 * _PI)) * 2.0 / 3.0
    ret += (150.0 * math.sin(x / 12.0 * _PI) + 300.0 * math.sin(x / 30.0 * _PI)) * 2.0 / 3.0
    return ret


def wgs84_to_gcj02(lat: float, lon: float) -> tuple[float, float]:
    """WGS-84 -> GCJ-02（国境内才有偏移，境外原样返回）。"""
    if _out_of_china(lat, lon):
        return lat, lon
    dlat = _transform_lat(lon - 105.0, lat - 35.0)
    dlon = _transform_lon(lon - 105.0, lat - 35.0)
    radlat = lat / 180.0 * _PI
    magic = math.sin(radlat)
    magic = 1 - _GCJ_EE * magic * magic
    sqrtmagic = math.sqrt(magic)
    dlat = (dlat * 180.0) / ((_GCJ_A * (1 - _GCJ_EE)) / (magic * sqrtmagic) * _PI)
    dlon = (dlon * 180.0) / (_GCJ_A / sqrtmagic * math.cos(radlat) * _PI)
    return lat + dlat, lon + dlon


def _as_text(value: Any) -> str | None:
    """高德空值会返回 ``[]`` / ``""``，统一成 None。"""
    if isinstance(value, (list, tuple, dict)) or value is None:
        return None
    text = str(value).strip()
    if not text or text in ("[]", "{}", "null", "None"):
        return None
    return text


def _poi_distance(poi: dict) -> float:
    try:
        return float(poi.get("distance"))
    except (TypeError, ValueError):
        return float("inf")


def _amap_place(regeo: dict) -> str | None:
    """AoI（小区/园区）→ 社区 → 最近 POI（≤300m）→ 楼栋。"""
    comp = regeo.get("addressComponent") or {}
    candidates: list[str] = []

    aois = regeo.get("aois")
    if isinstance(aois, list):
        for aoi in aois[:3]:
            if isinstance(aoi, dict):
                name = _as_text(aoi.get("name"))
                if name:
                    candidates.append(name)

    neigh = comp.get("neighborhood")
    if isinstance(neigh, dict):
        name = _as_text(neigh.get("name"))
        if name:
            candidates.append(name)

    pois = regeo.get("pois")
    if isinstance(pois, list) and pois:
        best = min((p for p in pois if isinstance(p, dict)), key=_poi_distance, default=None)
        if best is not None and _poi_distance(best) <= 300:
            name = _as_text(best.get("name"))
            if name:
                candidates.append(name)

    building = comp.get("building")
    if isinstance(building, dict):
        name = _as_text(building.get("name"))
        if name:
            candidates.append(name)

    for name in candidates:
        if name not in ("[]", "未知"):
            return name
    return None


def _amap_address(regeo: dict, place: str | None) -> str | None:
    """完整地址，去掉省级前缀；高德没给 formatted_address 时用结构化字段拼。"""
    text = strip_province(_as_text(regeo.get("formatted_address")))
    if not text:
        comp = regeo.get("addressComponent") or {}
        parts: list[str] = []
        for key in ("city", "district", "township"):
            value = _as_text(comp.get(key))
            if value and value not in parts:
                parts.append(value)
        street = comp.get("streetNumber") or {}
        if isinstance(street, dict):
            road = _as_text(street.get("street"))
            if road:
                number = _as_text(street.get("number"))
                parts.append(f"{road}{number}" if number else road)
        text = strip_province("".join(parts)) or None
    if text and place and place not in text:
        text = f"{text}{place}"
    return text or None


async def _amap(session, lat: float, lon: float, key: str) -> dict[str, Any] | None:
    url = "https://restapi.amap.com/v3/geocode/regeo"
    params = {
        "key": key,
        "location": f"{lon:.6f},{lat:.6f}",
        "extensions": "all",
        "radius": "200",
        "homeorcorp": "1",
        "output": "json",
    }
    async with session.get(url, params=params, timeout=TIMEOUT) as resp:
        if resp.status in (401, 403, 429):
            # 网关层限流/鉴权失败：直接进入冷却，别每轮都再敲一次高德。
            _LOGGER.debug("amap regeo HTTP %s", resp.status)
            _mark_amap_cooldown(key)
            return None
        if resp.status >= 400:
            _LOGGER.debug("amap regeo HTTP %s", resp.status)
            return None
        payload: dict[str, Any] = await resp.json(content_type=None)
    if str(payload.get("status")) != "1":
        info = str(payload.get("info") or "").strip().upper()
        _LOGGER.debug("amap regeo failed: %s", info)
        if any(tag in info for tag in _AMAP_FATAL_INFOS):
            _mark_amap_cooldown(key)
        return None
    regeo = payload.get("regeocode")
    if not isinstance(regeo, dict):
        return None
    place = _amap_place(regeo)
    address = _amap_address(regeo, place)
    if not address:
        return None
    return {"address": address, "place": place, "source": "amap"}


async def _nominatim(session, lat: float, lon: float) -> dict[str, Any] | None:
    global _NOMINATIM_NEXT_TS
    now = time.monotonic()
    wait = _NOMINATIM_NEXT_TS - now
    if wait > 0:
        await asyncio.sleep(min(wait, _NOMINATIM_INTERVAL))
    _NOMINATIM_NEXT_TS = time.monotonic() + _NOMINATIM_INTERVAL
    url = "https://nominatim.openstreetmap.org/reverse"
    params = {
        "format": "jsonv2",
        "lat": f"{lat}",
        "lon": f"{lon}",
        "zoom": "18",
        "addressdetails": "1",
        "accept-language": "zh-CN",
    }
    headers = {"User-Agent": _NOMINATIM_UA}
    async with session.get(url, params=params, headers=headers, timeout=TIMEOUT) as resp:
        payload = await resp.json(content_type=None)
    if not isinstance(payload, dict) or payload.get("error"):
        return None
    addr = payload.get("address") or {}
    if not isinstance(addr, dict):
        addr = {}
    place = None
    for key in ("neighbourhood", "suburb", "quarter", "residential", "amenity", "building"):
        place = _as_text(addr.get(key))
        if place:
            break
    parts: list[str] = []
    for key in ("city", "town", "district", "county", "city_district", "road"):
        value = _as_text(addr.get(key))
        if value and value not in parts:
            parts.append(value)
    number = _as_text(addr.get("house_number"))
    text = strip_province("".join(parts))
    if number:
        text = f"{text}{number}" if text else number
    if not text:
        text = strip_province(_as_text(payload.get("display_name")))
    if text and place and place not in text:
        text = f"{text}{place}"
    if not text:
        return None
    return {"address": text, "place": place, "source": "nominatim"}


async def _bigdatacloud(session, lat: float, lon: float) -> dict[str, Any] | None:
    url = "https://api.bigdatacloud.net/data/reverse-geocode-client"
    params = {"latitude": f"{lat}", "longitude": f"{lon}", "localityLanguage": "zh"}
    async with session.get(url, params=params, timeout=TIMEOUT) as resp:
        payload = await resp.json(content_type=None)
    if not isinstance(payload, dict):
        return None
    parts: list[str] = []
    for key in ("city", "locality", "principalSubdivision"):
        value = _as_text(payload.get(key))
        if value and value not in parts:
            parts.append(value)
    text = strip_province("".join(parts))
    if not text:
        return None
    return {"address": text, "place": None, "source": "bigdatacloud"}


def _key_digest(amap_key: str | None) -> str:
    if not amap_key:
        return ""
    return hashlib.sha256(amap_key.encode("utf-8")).hexdigest()[:12]


def _cache_put(key: tuple, value: dict[str, Any], source: str) -> None:
    if len(_CACHE) >= _CACHE_MAX:
        _CACHE.clear()
    _CACHE[key] = {"result": value, "ts": time.time(), "source": source}


def _cache_get(key: tuple, source: str) -> dict[str, Any] | None:
    """取缓存。降级来源（非高德）的结果若已配高德 key，过期就重新尝试高德。"""
    hit = _CACHE.get(key)
    if not hit:
        return None
    age = time.time() - hit["ts"]
    cached_source = hit.get("source") or ""
    if source == "amap" and cached_source != "amap" and age > 86400:
        return None
    if age > _CACHE_TTL:
        return None
    return hit["result"]


def _mark_amap_cooldown(key: str) -> None:
    global _AMAP_COOLDOWN_KEY
    _AMAP_COOLDOWN_KEY = (key, time.monotonic())


def _amap_in_cooldown(key: str) -> bool:
    if not _AMAP_COOLDOWN_KEY:
        return False
    k, ts = _AMAP_COOLDOWN_KEY
    if k != key:
        return False
    return time.monotonic() - ts < _AMAP_COOLDOWN


async def async_reverse_geocode(
    hass: HomeAssistant,
    lat: Any,
    lon: Any,
    amap_key: str | None = None,
) -> dict[str, Any] | None:
    """Return ``{"address", "place", "source"}`` for lat/lon, or None."""
    try:
        lat_f, lon_f = float(lat), float(lon)
    except (TypeError, ValueError):
        return None
    if not (-90 <= lat_f <= 90 and -180 <= lon_f <= 180):
        return None
    if lat_f == 0 and lon_f == 0:
        return None

    # 键里用 key 的摘要，避免换 key 后命中旧 key 的结果；结果缓存有上限。
    cache_key = (round(lat_f, 5), round(lon_f, 5), _key_digest(amap_key))
    cached = _cache_get(cache_key, "amap" if amap_key else "")
    if cached is not None:
        return cached

    session = async_get_clientsession(hass)
    lookups = []
    if amap_key and not _amap_in_cooldown(amap_key):
        lookups.append(("amap", _amap(session, lat_f, lon_f, amap_key)))
    lookups.append(("nominatim", _nominatim(session, lat_f, lon_f)))

    for name, coro in lookups:
        try:
            result = await coro
        except Exception as err:  # noqa: BLE001 - 地理编码失败不影响主流程
            _LOGGER.debug("reverse geocode error: %s", type(err).__name__)
            continue
        if not result or not result.get("address"):
            continue
        _cache_put(cache_key, result, name)
        return result

    try:
        result = await _bigdatacloud(session, lat_f, lon_f)
    except Exception as err:  # noqa: BLE001
        _LOGGER.debug("bigdatacloud error: %s", type(err).__name__)
        result = None
    if result:
        _cache_put(cache_key, result, "bigdatacloud")
        return result
    return None