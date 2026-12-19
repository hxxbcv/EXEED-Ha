"""离线测试：签名复算 + 字段映射。不需要 Home Assistant，也不会联网。

    python3 tests/test_offline.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "custom_components" / "exeed"))

import types  # noqa: E402

# geocode.py 只依赖 HomeAssistant 的会话获取，离线测试用轻量桩顶掉
for _name in ("homeassistant", "homeassistant.core", "homeassistant.helpers",
              "homeassistant.helpers.aiohttp_client"):
    sys.modules.setdefault(_name, types.ModuleType(_name))
sys.modules["homeassistant.core"].HomeAssistant = object  # type: ignore[attr-defined]
sys.modules["homeassistant.helpers.aiohttp_client"].async_get_clientsession = (  # type: ignore[attr-defined]
    lambda hass: None
)

import mapping  # noqa: E402
import geocode  # noqa: E402
from api import eapp_sign, tsp_sign  # noqa: E402

FAILS: list[str] = []


def check(cond: bool, msg: str) -> None:
    print(("  ✓ " if cond else "  ✗ ") + msg)
    if not cond:
        FAILS.append(msg)


def test_signatures() -> None:
    print("[1] TSP 签名复算（定值样本，防实现漂移）")
    fx = json.loads((ROOT / "tests" / "fixtures" / "samples.json").read_text("utf-8"))
    for i, case in enumerate(fx["requests"], 1):
        got = tsp_sign(case["data"], case["request_id"], case["timestamp"], case["nonce"])
        check(got == case["sign"], f"车况请求样本 {i} 签名一致")

    print("[2] eApp 签名格式（排序拼接 + secretKey）")
    params = {"apiCode": "/user/app/user/v1/veh/list", "appId": "202366703028179524",
              "randomstr": "abc", "timestamp": "1796500000000",
              "transationid": "202366703028179524202612060000000000000"}
    sig = eapp_sign(params)
    check(len(sig) == 44 and sig.endswith("="), "eApp 签名长度/填充正确")
    check(sig.isupper(), "eApp 签名为大写")


def test_token_normalize() -> None:
    print("[4] token 输入容错")
    from api import normalize_token

    raw = "eyJhbGciOi.eyJhdWQiOi.signature"
    check(normalize_token(raw) == raw, "裸 token 原样保留")
    check(normalize_token("Bearer " + raw) == raw, "去掉 Bearer 前缀")
    check(normalize_token(' "Bearer  ' + raw + ' " ') == raw, "去掉引号/空格/多余 Bearer")
    check(normalize_token(None) == "", "None 安全")


def test_mapping() -> None:
    print("[3] 字段映射（119 个云端字段 + 1 个派生实体，方向盘加热合并为档位）")
    fx = json.loads((ROOT / "tests" / "fixtures" / "samples.json").read_text("utf-8"))
    status = fx["status"]
    check(mapping.FIELD_COUNT >= 100, f"字段表覆盖 {mapping.FIELD_COUNT} 个字段")
    enabled = [e for e in mapping.ENTITIES if not e.get("disabled", False)]
    disabled = [e for e in mapping.ENTITIES if e.get("disabled", False)]
    check(len(mapping.ENTITIES) == 119, f"实体总数 {len(mapping.ENTITIES)}")
    check(len(enabled) == 113, f"默认启用 {len(enabled)} 个")
    check(len(disabled) == 6, f"默认禁用（旧口径重复项）{len(disabled)} 个")
    check(set(e["key"] for e in mapping.ENTITIES if not e["key"].startswith("acPower")) == set(status) - {"steeringWheelState"},
          "119 个云端字段全部有实体定义（含默认禁用的旧口径）")

    got = {e["key"]: mapping.to_state(e, status) for e in mapping.ENTITIES}
    check(got["electricitySurplus"][0] == 71, "剩余电量 71%")
    check(got["oilSurplus"][0] == 53, "剩余油量 53%")
    check(got["odometer"][0] == 27738.0, "总里程 27738 km")
    check(got["leftFrontTyrekPa"][0] == 235, "左前胎压 235 kPa")
    check(got["inCarTemperature"][0] == 15.5, "车内温度 15.5°C")
    # HA 的 binary_sensor lock 类：on=未锁定、off=已锁定；云端 0=上锁、1=解锁
    check(got["doorLock"][0] == "off", "车锁 0=上锁 -> off（显示已锁定）")
    lock_ent = next(e for e in mapping.ENTITIES if e["key"] == "doorLock")
    check(mapping.to_state(lock_ent, {"doorLock": "1"})[0] == "on", "车锁 1=解锁 -> on（显示未锁定）")
    check(got["frontLeftDoor"][0] == "off", "左前门 = off")
    check(got["online"][0] == "off", "在线 = off")
    check(str(got["chargingFlag"][0]) == "3", "未证实字段保留原始值")
    attrs = got["chargingFlag"][1]
    check(attrs.get("semantics_confirmed") is False, "未证实语义打 confirmed=False")
    check(got["comprehensiveMileage"][0] is None, "哨兵值 65535 视为未知")
    check(got["lFrontTyre"][0] == 2.4, "高级字段：左前胎压 2.4 bar")
    check(got["time"][0] == "2026-01-01 00:00:00", "车辆最后上报时间")
    adv = next(e for e in mapping.ENTITIES if e["key"] == "comprehensiveMileage")
    check(not adv.get("disabled", False), "高级实体也默认启用")
    check(any(e["key"] == "lat" and e["kind"] == "sensor" for e in mapping.ENTITIES), "纬度/经度作为 sensor 暴露")
    for e in mapping.ENTITIES:
        check("name" in e and "key" in e and e["kind"] in ("sensor", "binary"), f"实体定义完整: {e.get('key')}")


def test_coord_system():
    """GCJ-02 -> WGS-84：国内偏移应在 100–800 米量级，往返误差 <2 米。"""
    import mapping

    lat, lon = 39.9087, 116.3975
    wlat, wlon = mapping.gcj02_to_wgs84(lat, lon)
    check((wlat, wlon) != (lat, lon), "GCJ-02 坐标发生偏移")
    glat, glon = mapping.wgs84_to_gcj02(wlat, wlon)
    check(abs(glat - lat) < 2e-5 and abs(glon - lon) < 2e-5, "往返误差 <2 米")
    # 境外不转换
    check(mapping.gcj02_to_wgs84(35.68, 139.69) == (35.68, 139.69), "境外坐标不转换")

    payload = {"data": json.dumps({"lat": f"{lat}", "lon": f"{lon}", "vin": "LSAMPLE0000000001"})}
    out = mapping.payload_to_wgs84(payload)
    body = json.loads(out["data"])
    check(out.get("coords") == "wgs84", "payload 标记为 wgs84")
    check(abs(float(body["lat"]) - wlat) < 1e-6, "payload 纬度已转换")
    check(body["vin"] == "LSAMPLE0000000001", "payload 其它字段保持不变")
    check(payload["data"] != out["data"] and json.loads(payload["data"])["lat"] == f"{lat}",
          "不修改原始 payload")

    flat = {"lat": f"{lat}", "lon": f"{lon}", "vin": "LSAMPLE0000000001"}
    fout = mapping.payload_to_wgs84(flat)
    check(fout.get("coords") == "wgs84", "扁平 payload 标记为 wgs84")
    check(abs(float(fout["lat"]) - wlat) < 1e-6, "扁平 payload 纬度已转换")
    check(flat["lat"] == f"{lat}", "扁平 payload 不修改入参")


def test_address_and_gear():
    print("[5] 地址裁剪 / 地点名解析 / 坐标系 / 挡位枚举")
    check(mapping.strip_province("示例省示例市示例区示例路1号示例小区")
          == "示例市示例区示例路1号示例小区", "省前缀被去掉")
    check(mapping.strip_province("内蒙古自治区呼和浩特市新城区")
          == "呼和浩特市新城区", "自治区前缀被去掉")
    check(mapping.strip_province("北京市海淀区中关村大街1号") == "北京市海淀区中关村大街1号",
          "直辖市保留")
    check(mapping.strip_province(None) is None, "None 安全")
    check(mapping.strip_province("Some Road 1, City X") == "Some Road 1, City X",
          "非中文地址原样返回")

    regeo = {
        "formatted_address": "示例省示例市示例区示例路1号",
        "addressComponent": {
            "city": "示例市", "district": "示例区", "township": "示例街道",
            "neighborhood": {"name": "示例小区"},
            "building": {"name": []},
            "streetNumber": {"street": "示例路", "number": "1号"},
        },
        "aois": [{"name": "示例小区"}],
        "pois": [{"name": "远处商场", "distance": "900"},
                 {"name": "示例小区", "distance": "35"}],
    }
    check(geocode._amap_place(regeo) == "示例小区", "AOI 优先")
    check(geocode._amap_address(regeo, "示例小区") == "示例市示例区示例路1号示例小区",
          f"地址去掉省份并补地点名 -> {geocode._amap_address(regeo, '示例小区')}")

    no_aoi = {k: v for k, v in regeo.items() if k != "aois"}
    no_aoi["addressComponent"] = {**regeo["addressComponent"], "neighborhood": {"name": []}}
    check(geocode._amap_place(no_aoi) == "示例小区", "无 AOI 时退回最近 POI")
    far = {**no_aoi, "pois": [{"name": "远处商场", "distance": "900"}]}
    check(geocode._amap_place(far) is None, "超过 300 米的 POI 不采用")
    with_building = {**far, "addressComponent": {**far["addressComponent"],
                                                 "building": {"name": "3号楼"}}}
    check(geocode._amap_place(with_building) == "3号楼", "楼栋兜底")

    lat, lon = geocode.wgs84_to_gcj02(39.9087, 116.3975)
    check(abs(lat - 39.9087) < 0.01 and abs(lon - 116.3975) < 0.01, "偏移量在合理范围")
    check(geocode.wgs84_to_gcj02(40.0, -74.0) == (40.0, -74.0), "境外不转换")

    charge_cover = next(e for e in mapping.ENTITIES if e["key"] == "chargingCoverState")
    check(charge_cover["kind"] == "binary" and charge_cover.get("device_class") == "opening",
          "充电口是 binary + opening（1=打开 -> on）")
    check(charge_cover.get("icon") == "mdi:car-door", "充电口图标 mdi:car-door")
    check(mapping.to_state(charge_cover, {"chargingCoverState": "1"})[0] == "on", "充电口 1=打开")
    check(mapping.to_state(charge_cover, {"chargingCoverState": "0"})[0] == "off", "充电口 0=关闭")

    # v0.4.0：开关量改成 binary + device_class，其余实体补齐图标
    by_key = {e["key"]: e for e in mapping.ENTITIES}
    for key, dc in (("doorLock", "lock"), ("airState", "power"), ("hVoltageState", "power"),
                    ("online", "connectivity"), ("engineState", "running"),
                    ("trunkDoor", "opening"), ("chargingGun", "plug"), ("trunkLock", "lock"),
                    ("fWinHeatingState", "heat"), ("electricityCall", "problem"),
                    ("lFrontTyreCall", "problem")):
        check(by_key[key]["kind"] == "binary" and by_key[key].get("device_class") == dc,
              f"{key} 是 binary + {dc}")
    check(mapping.to_state(by_key["airState"], {"airState": "0"})[0] == "on", "空调 0=开")
    check(mapping.to_state(by_key["lFrontTyreCall"], {"lFrontTyreCall": "0"})[0] == "off",
          "胎压告警 0=正常")
    check(all(e.get("icon") or e.get("device_class") for e in mapping.ENTITIES), "每个实体都有图标来源")

    power = next(e for e in mapping.ENTITIES if e["key"] == "acPower")
    state, _ = mapping.to_state(power, {"acCurrent": "16", "acVoltage": "220"})
    check(state == 3.52, f"慢充功率 16A×220V -> {state} kW")
    check(mapping.to_state(power, {"acCurrent": "0", "acVoltage": "0"})[0] == 0, "未充电时功率 0")
    check(mapping.to_state(power, {})[0] is None, "字段缺失时功率未知")

    dur = next(e for e in mapping.ENTITIES if e["key"] == "remainingCharge")
    check(mapping.to_state(dur, {"remainingCharge": "95"})[0] == "1小时35分", "剩余 95 分 -> 1小时35分")
    check(mapping.to_state(dur, {"remainingCharge": "45"})[0] == "45分", "剩余 45 分 -> 45分")
    check(mapping.to_state(dur, {"remainingCharge": "3"})[0] == "3分", "剩余 3 分仍按分钟显示")

    for key in ("electricitymileage", "fuelMileageWltc", "electricitymileageCltc"):
        ent = next(e for e in mapping.ENTITIES if e["key"] == key)
        check(ent.get("disabled", False), f"旧口径 {key} 默认禁用")

    wheel = next(e for e in mapping.ENTITIES if e["key"] == "steerWheelHeatLevel")
    check(wheel["name"] == "方向盘加热", "档位实体改名方向盘加热")
    check(mapping.to_state(wheel, {"steerWheelHeatLevel": "2"})[0] == "二档", "方向盘 2=二档")
    check(mapping.to_state(wheel, {"steerWheelHeatLevel": "4"})[0] == "关闭", "方向盘 4=关闭")
    check(not any(e["key"] == "steeringWheelState" for e in mapping.ENTITIES), "方向盘加热 binary 已删除")
    seat = next(e for e in mapping.ENTITIES if e["key"] == "dSeatHeatingState")
    check(mapping.to_state(seat, {"dSeatHeatingState": "0"})[0] == "关闭", "座椅加热 0=关闭")
    check(mapping.to_state(seat, {"dSeatHeatingState": "3"})[0] == "三档", "座椅加热 3=三档")
    win = next(e for e in mapping.ENTITIES if e["key"] == "frontLeftWindowState")
    check(str(mapping.to_state(win, {"frontLeftWindowState": "6"})[0]) == "6", "车窗显示原始值 6")
    spoiler = next(e for e in mapping.ENTITIES if e["key"] == "carSpoilerState")
    check(str(mapping.to_state(spoiler, {"carSpoilerState": "4"})[0]) == "4", "尾翼状态不再猜测")
    gear = next(e for e in mapping.ENTITIES if e["key"] == "gearState")
    for raw, expect in (("10", "P"), ("11", "R"), ("13", "D")):
        state, _ = mapping.to_state(gear, {"gearState": raw})
        check(state == expect, f"挡位 {raw} -> {expect}")


def test_orphan_cleanup() -> None:
    print("[7] 孤儿实体判定（平台变更必须清理）")
    entry = "abc123"
    exp = mapping.expected_domains(entry)
    check(len(exp) == len(mapping.ENTITIES) + 3, "期望实体表 = 119 字段 + 3 附加")
    check(exp[f"{entry}_doorLock"] == "binary_sensor", "车锁期望为 binary_sensor")
    check(exp[f"{entry}_electricitySurplus"] == "sensor", "续航期望为 sensor")
    check(exp[f"{entry}___coord"] == "sensor" and exp[f"{entry}_location"] == "device_tracker",
          "附加实体平台正确")

    # 正常条目：不应删除
    check(mapping.orphan_reason(exp, entry, f"{entry}_doorLock", "binary_sensor") is None,
          "平台一致的实体保留")
    # 平台变更留下的旧副本：必须删除（本次 131≠122 的根因）
    r = mapping.orphan_reason(exp, entry, f"{entry}_doorLock", "sensor")
    check(r is not None and "平台变更" in r, "旧 sensor 副本被判为孤儿")
    # 定义里已经没有的 key
    check(mapping.orphan_reason(exp, entry, f"{entry}_steeringWheelState", "binary_sensor") is not None,
          "已删除定义的实体被判为孤儿")
    # 别的配置条目的 unique_id 不碰
    check(mapping.orphan_reason(exp, entry, "other_doorLock", "sensor") is None,
          "其它条目的实体不受影响")


def test_invalid_zero() -> None:
    print("[9] 哨兵值按需归零")
    ent = next(e for e in mapping.ENTITIES if e["key"] == "avgEnergyLoss")
    state, attrs = mapping.to_state(ent, {"avgEnergyLoss": "65535"})
    check(state == 0 and attrs.get("reported") is False,
          "平均能量损耗 65535 -> 0 且 reported=false")
    other = next(e for e in mapping.ENTITIES if e["key"] == "batteryPackInsulation")
    check(mapping.to_state(other, {"batteryPackInsulation": "65535"})[0] is None,
          "其余实体 65535 仍为未知")


def test_icons() -> None:
    print("[8] 图标来源")
    missing = [
        e["key"] for e in mapping.ENTITIES
        if not (e.get("icon") or e.get("device_class") or e.get("icon_on"))
    ]
    check(not missing, "119 个实体都有图标来源")
    # 用户指定图标覆盖 device_class 动态图标；没指定的仍走 device_class
    want_icon = {
        "frontLeftDoor": "mdi:car-door", "frontRightDoor": "mdi:car-door",
        "backLeftDoor": "mdi:car-door", "backRightDoor": "mdi:car-door",
        "frontLeftWindowState": "mdi:car-door", "frontRightWindowState": "mdi:car-door",
        "backLeftWindowState": "mdi:car-door", "backRightWindowState": "mdi:car-door",
        "gloveBoxState": "mdi:car-door", "chargingCoverState": "mdi:car-door",
        "engineState": "mdi:engine", "frontTrunkState": "mdi:car", "hood": "mdi:car",
        "trunkDoor": "mdi:car-back", "airState": "mdi:air-conditioner",
        "chargingGun": "mdi:ev-plug-ccs2", "chargingGunDc": "mdi:ev-plug-ccs2",
        "hVoltageState": "mdi:flash",
    }
    by_key_icon = {e["key"]: e.get("icon") for e in mapping.ENTITIES}
    bad = [f"{k}->{by_key_icon.get(k)}" for k, v in want_icon.items() if by_key_icon.get(k) != v]
    check(not bad, "指定图标已生效" + ("" if not bad else f": {bad}"))
    no_dc = [e["key"] for e in mapping.ENTITIES if e["kind"] == "binary" and not e.get("device_class")]
    check(not no_dc, "所有 binary 都有 device_class")
    dc = {e["key"]: e.get("device_class") for e in mapping.ENTITIES if e.get("device_class")}
    check(dc["trunkDoor"] == "opening" and dc["chargingGun"] == "plug"
          and dc["lFrontTyreCall"] == "problem" and dc["online"] == "connectivity",
          "关键 binary 的 device_class 正确")


def test_api_errors() -> None:
    print("[10] API 异常归一化（HTTP 错误 / 非 JSON）")
    import asyncio
    from api import ExeedApi, ExeedApiError

    class _Resp:
        def __init__(self, status, body=None, bad_json=False):
            self.status = status
            self._body = body
            self._bad = bad_json

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def json(self, content_type=None):
            if self._bad:
                raise ValueError("not json")
            return self._body

    class _Sess:
        def __init__(self, resp):
            self._resp = resp

        def post(self, *a, **k):
            return self._resp

    async def _call(coro):
        try:
            await coro
            return None
        except Exception as err:  # noqa: BLE001
            return err

    async def run():
        err = await _call(ExeedApi(_Sess(_Resp(502)), vin="V", eapp_token="t").eapp_call("/x", {}))
        check(isinstance(err, ExeedApiError), "eApp HTTP 502 -> ExeedApiError")
        err = await _call(ExeedApi(_Sess(_Resp(200, bad_json=True)), vin="V", eapp_token="t").eapp_call("/x", {}))
        check(isinstance(err, ExeedApiError), "eApp 返回非 JSON -> ExeedApiError")
        api = ExeedApi(_Sess(_Resp(503)), vin="V", eapp_token="t", sdk_token="s", user_id="u")
        err = await _call(api.async_fetch_status())
        check(isinstance(err, ExeedApiError), "TSP HTTP 503 -> ExeedApiError")
        api = ExeedApi(_Sess(_Resp(200, bad_json=True)), vin="V", eapp_token="t", sdk_token="s", user_id="u")
        err = await _call(api.async_fetch_status())
        check(isinstance(err, ExeedApiError), "TSP 返回非 JSON -> ExeedApiError")
        api = ExeedApi(_Sess(_Resp(200, body={"errorCode": "0", "body": "{}"})), vin="V", eapp_token="t")
        data = await api.eapp_call("/x", {})
        check(isinstance(data, dict), "eApp 正常返回不再误报")

    asyncio.run(run())



_PKG: dict | None = None


def _load_exeed_package() -> dict:
    """Load integration modules as a package with minimal HA/aiohttp stubs."""
    global _PKG
    if _PKG is not None:
        return _PKG
    import importlib.util

    if "aiohttp" not in sys.modules:
        aio = types.ModuleType("aiohttp")

        class ClientError(Exception):
            pass

        aio.ClientError = ClientError  # type: ignore[attr-defined]
        sys.modules["aiohttp"] = aio

    for name in (
        "homeassistant.config_entries",
        "homeassistant.exceptions",
        "homeassistant.helpers.update_coordinator",
        "homeassistant.helpers.entity_registry",
    ):
        sys.modules.setdefault(name, types.ModuleType(name))
    sys.modules["homeassistant.config_entries"].ConfigEntry = object  # type: ignore[attr-defined]
    sys.modules["homeassistant.exceptions"].ConfigEntryAuthFailed = type(  # type: ignore[attr-defined]
        "ConfigEntryAuthFailed", (Exception,), {}
    )
    uc = sys.modules["homeassistant.helpers.update_coordinator"]

    class UpdateFailed(Exception):
        pass

    class _Duc:
        __class_getitem__ = classmethod(lambda cls, item: cls)

        def __init__(self, hass, logger, name=None, update_interval=None,
                     config_entry=None):
            self.hass = hass
            self.name = name
            self.update_interval = update_interval
            self.config_entry = config_entry
            self.last_update_success = True
            self.last_exception = None

    uc.UpdateFailed = UpdateFailed  # type: ignore[attr-defined]
    uc.DataUpdateCoordinator = _Duc  # type: ignore[attr-defined]
    er = sys.modules["homeassistant.helpers.entity_registry"]
    er.async_get = lambda hass: None  # type: ignore[attr-defined]
    sys.modules["homeassistant.helpers"].entity_registry = er  # type: ignore[attr-defined]

    root = ROOT / "custom_components" / "exeed"
    pkg = types.ModuleType("exeed_pkg")
    pkg.__path__ = [str(root)]  # type: ignore[attr-defined]
    sys.modules["exeed_pkg"] = pkg
    mods: dict = {}

    def load(name):
        spec = importlib.util.spec_from_file_location(
            f"exeed_pkg.{name}", root / f"{name}.py"
        )
        mod = importlib.util.module_from_spec(spec)
        sys.modules[f"exeed_pkg.{name}"] = mod
        spec.loader.exec_module(mod)
        mods[name] = mod
        return mod

    for name in ("const", "api", "auth", "geocode", "mapping", "diagnostics", "coordinator"):
        load(name)
    _PKG = mods
    return mods


def test_review_fixes() -> None:
    print("[11] 审查修复回归（诊断脱敏 / 认证分类 / keepalive / coordinator / reauth 多车）")
    import asyncio

    mods = _load_exeed_package()
    api_mod = mods["api"]
    auth_mod = mods["auth"]
    diag_mod = mods["diagnostics"]
    coord_mod = mods["coordinator"]

    class _Resp:
        def __init__(self, status, body=None, bad_json=False):
            self.status = status
            self._body = body
            self._bad = bad_json

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def json(self, content_type=None):
            if self._bad:
                raise ValueError("not json")
            return self._body

    class _Sess:
        def __init__(self, resp):
            self._resp = resp

        def post(self, *a, **k):
            return self._resp

    async def _call(coro):
        try:
            await coro
            return None
        except Exception as err:  # noqa: BLE001
            return err

    async def run():
        err = await _call(
            api_mod.ExeedApi(_Sess(_Resp(401)), vin="V", eapp_token="t").eapp_call("/x", {})
        )
        check(isinstance(err, api_mod.ExeedAuthError), "eApp HTTP 401 -> ExeedAuthError")
        err = await _call(
            api_mod.ExeedApi(
                _Sess(_Resp(403)), vin="V", eapp_token="t", sdk_token="s", user_id="u"
            ).async_fetch_status()
        )
        check(isinstance(err, api_mod.ExeedAuthError), "TSP HTTP 403 -> ExeedAuthError")
        err = await _call(
            api_mod.ExeedApi(_Sess(_Resp(200, body=[1, 2])), vin="V", eapp_token="t")
            .eapp_call("/x", {})
        )
        check(isinstance(err, api_mod.ExeedApiError), "eApp 非 dict 响应 -> ExeedApiError")
        err = await _call(
            api_mod.ExeedApi(
                _Sess(_Resp(200, body={"resultCode": "200", "data": "not json"})),
                vin="V", eapp_token="t", sdk_token="s", user_id="u",
            ).async_fetch_status()
        )
        check(isinstance(err, api_mod.ExeedApiError), "TSP data 非法 JSON -> ExeedApiError")

        class _BadApi:
            async def eapp_call(self, *a, **k):
                raise RuntimeError("boom")

        check(await auth_mod.keepalive(_BadApi()) is False, "keepalive 吞掉异常并返回 False")

        class _Api:
            eapp_token = "x"

            def __init__(self, exc):
                self.exc = exc

            def sdk_token_valid(self):
                return True

            async def async_fetch_status(self):
                raise self.exc

        class _Entry:
            entry_id = "e1"
            options: dict = {}

        uc = sys.modules["homeassistant.helpers.update_coordinator"]
        aio_err = sys.modules["aiohttp"].ClientError

        coord = coord_mod.ExeedCoordinator(
            types.SimpleNamespace(), _Entry(), _Api(aio_err("down"))
        )
        err = await _call(coord._async_update_data())
        check(
            isinstance(err, uc.UpdateFailed) and coord.failures == 1,
            "coordinator ClientError -> UpdateFailed 且 failures+1",
        )
        coord = coord_mod.ExeedCoordinator(
            types.SimpleNamespace(), _Entry(), _Api(TimeoutError("slow"))
        )
        err = await _call(coord._async_update_data())
        check(
            isinstance(err, uc.UpdateFailed) and coord.failures == 1,
            "coordinator TimeoutError -> UpdateFailed 且 failures+1",
        )

        red = diag_mod._redact(
            {"user_id": "u1", "userId": "u2", "amap_key": "k", "eapp_token": "t"}
        )
        check(
            all(red[k] == "**redacted**" for k in ("user_id", "userId", "amap_key", "eapp_token")),
            "diagnostics 脱敏覆盖 user_id / amap_key",
        )

        entry_id = "eid"

        class _RegEnt:
            def __init__(self, entity_id, suffix):
                self.entity_id = entity_id
                self.unique_id = entry_id + "_" + suffix
                self.config_entry_id = entry_id
                self.disabled_by = None

        class _States:
            def get(self, entity_id):
                return types.SimpleNamespace(
                    state="SECRETVALUE" if entity_id.endswith("v") else "42"
                )

        e_reg = sys.modules["homeassistant.helpers.entity_registry"]
        e_reg.async_get = lambda hass: types.SimpleNamespace(
            entities={
                "sensor.v": _RegEnt("sensor.v", "vin"),
                "sensor.lat": _RegEnt("sensor.lat", "lat"),
                "sensor.e": _RegEnt("sensor.e", "electricitySurplus"),
            }
        )
        fake_entry = types.SimpleNamespace(
            entry_id=entry_id,
            data={"vin": "V", "eapp_token": "T"},
            options={"amap_key": "K"},
        )
        hass = types.SimpleNamespace(
            data={diag_mod.DOMAIN: {entry_id: {"coordinator": None, "api": None}}},
            states=_States(),
        )
        result = await diag_mod.async_get_config_entry_diagnostics(hass, fake_entry)
        samples = {e["entity_id"]: e["state"] for e in result["entities"]["states_sample"]}
        check(
            samples.get("sensor.v") == "**redacted**"
            and samples.get("sensor.lat") == "**redacted**",
            "诊断样本隐藏 VIN/经纬度实体 state",
        )
        check(samples.get("sensor.e") == "42", "诊断样本保留普通实体 state")
        check(
            result["entry"]["vin"] == "**redacted**"
            and result["options"]["amap_key"] == "**redacted**",
            "诊断 entry/options 脱敏",
        )

    asyncio.run(run())

    vehicles = [{"vin": "AAA"}, {"vin": "BBB"}]
    check(api_mod.pick_vehicle(vehicles, "BBB") == {"vin": "BBB"}, "reauth 按 VIN 在多车列表中匹配")
    check(api_mod.pick_vehicle(vehicles, "CCC") is None, "reauth 找不到 VIN 返回 None（wrong_vehicle）")
    check(api_mod.pick_vehicle(vehicles, None) == {"vin": "AAA"}, "非 reauth 取第一辆")

    cf = (ROOT / "custom_components" / "exeed" / "config_flow.py").read_text("utf-8")
    cf_code = "\n".join(
        line for line in cf.splitlines() if not line.lstrip().startswith("#")
    )
    check(
        "_get_reauth_entry(" not in cf_code
        and "async_update_reload_and_abort" in cf
        and "data_updates=new_data" in cf
        and "entry, data=new_data" not in cf,
        "config_flow 走 HA 2024.11+ 的 data_updates= 合并语义（2026.12.0 实测）",
    )
    check(
        "except ExeedAuthError" in cf and "except ExeedApiError" in cf,
        "config_flow 认证错误与 API 错误分开提示",
    )




def test_v045_fixes() -> None:
    print("[12] v0.4.5 修复（退避 / 设备名 / 地址 / 坐标重试 / 数值健壮性）")
    import asyncio

    mods = _load_exeed_package()
    coord_mod = mods["coordinator"]
    mapping_mod = mods["mapping"]
    geocode_mod = mods["geocode"]

    fx = json.loads((ROOT / "tests" / "fixtures" / "samples.json").read_text("utf-8"))
    status = fx["status"]
    # 夹具坐标是 0.0/0.0（境外/无偏移），测转换要用国内公开坐标
    sample_lat, sample_lon = "39.9087", "116.3975"

    # --- 数值健壮性 ---
    power = next(e for e in mapping_mod.ENTITIES if e["key"] == "acPower")
    check(
        mapping_mod.to_state(power, {"acCurrent": "65535", "acVoltage": "65535"})[0] is None,
        "acPower 过滤 65535 哨兵（不再算出 429 万 kW）",
    )
    check(
        mapping_mod.to_state(power, {"acCurrent": "0", "acVoltage": "220"})[0] == 0,
        "acPower 0A 仍为 0",
    )
    check(
        mapping_mod.to_state(power, {"acCurrent": "16", "acVoltage": "220"})[0] == 3.52,
        "acPower 正常值不变",
    )
    check(
        mapping_mod._is_sentinel("65535") and mapping_mod._is_sentinel("65535.000")
        and mapping_mod._is_sentinel(65535) and mapping_mod._is_sentinel(65535.0)
        and not mapping_mod._is_sentinel("other")
        and not mapping_mod._is_sentinel(None),
        "哨兵判断数值化（字符串/浮点/整数均命中）",
    )
    loss = next(e for e in mapping_mod.ENTITIES if e["key"] == "avgEnergyLoss")
    st, at = mapping_mod.to_state(loss, {"avgEnergyLoss": 65535.0})
    check(st == 0 and at.get("reported") is False, "数值 65535.0 也命中 invalid_zero")
    speed = next(e for e in mapping_mod.ENTITIES if e["key"] == "speedCar")
    check(mapping_mod.to_state(speed, {"speedCar": "inf"})[0] is None, "inf 不抛 OverflowError")
    check(mapping_mod.to_state(speed, {"speedCar": "NaN"})[0] is None, "NaN 返回 None")
    lock = next(e for e in mapping_mod.ENTITIES if e["key"] == "doorLock")
    check(mapping_mod.to_state(lock, {"doorLock": 1})[0] == "on", "JSON 数值 1 也能匹配 on_values")
    gear = next(e for e in mapping_mod.ENTITIES if e["key"] == "gearState")
    check(mapping_mod.to_state(gear, {"gearState": 13})[0] == "D", "JSON 数值挡位 13 -> D")
    heat = next(e for e in mapping_mod.ENTITIES if e["key"] == "steerWheelHeatLevel")
    check(mapping_mod.to_state(heat, {"steerWheelHeatLevel": 2})[0] == "二档", "JSON 数值档位 2 -> 二档")
    check(mapping_mod.to_state(heat, {"steerWheelHeatLevel": 2.0})[0] == "二档", "JSON 数值 2.0 -> 二档")
    check(mapping_mod.to_state(heat, {"steerWheelHeatLevel": "4"})[0] == "关闭", "方向盘 4=关闭")

    # --- geocode 二次转换重试已删 ---
    check(
        not hasattr(geocode_mod, "_amap_with_coord_guess"),
        "geocode 无二次坐标转换重试",
    )
    calls = []

    async def fake_lookup(session, lat, lon, key):
        calls.append((lat, lon))
        return {"address": "示例省示例市示例区示例路1号", "place": None, "source": "amap"}

    async def fake_amap(session, lat, lon, key):
        return {"place": None}

    async def fake_nom(session, lat, lon):
        return None

    old_amap, old_nom = geocode_mod._amap, geocode_mod._nominatim
    old_calls = []
    geocode_mod._amap = lambda s, la, lo, k: _async_result(old_calls, (la, lo), None)
    geocode_mod._nominatim = lambda s, la, lo: _async_result(old_calls, (la, lo), None)

    async def _async_result(store, args, ret):
        store.append(args)
        return ret

    try:
        geocode_mod._CACHE.clear()

        async def run_geo():
            return await geocode_mod.async_reverse_geocode(
                types.SimpleNamespace(), "39.9087", "116.3975", ""
            )

        asyncio.run(run_geo())
        check(old_calls == [(39.9087, 116.3975)], "逆地理编码只用原始坐标请求一次")
        check(
            geocode_mod._key_digest("k1") != geocode_mod._key_digest("k2")
            and geocode_mod._key_digest(None) == "",
            "缓存键含 key 摘要",
        )
    finally:
        geocode_mod._amap, geocode_mod._nominatim = old_amap, old_nom

    # --- coordinator：退避 + 认证重试 + 地址清空 ---
    class _Entry:
        entry_id = "e1"
        options = {}

    class _OkApi:
        eapp_token = "x"

        def __init__(self):
            self.sdk_calls = 0
            self.status_calls = 0

        def sdk_token_valid(self):
            return True

        async def async_refresh_sdk_token(self):
            self.sdk_calls += 1

        async def async_fetch_status(self):
            self.status_calls += 1
            return {**status, "lat": sample_lat, "lon": sample_lon}

        async def eapp_call(self, *a, **k):
            return {}

    uc = sys.modules["homeassistant.helpers.update_coordinator"]

    hass = types.SimpleNamespace()
    coord = coord_mod.ExeedCoordinator(hass, _Entry(), _OkApi())
    check(coord._base_interval == 60, "基础间隔 60 秒")
    orig = coord._async_update_address

    async def no_addr(data):
        return None

    coord._async_update_address = no_addr
    coord._async_maybe_keepalive = lambda: _async_none()
    data = asyncio.run(coord._async_update_data())
    check(data.get("coords") == "wgs84", "成功路径返回 WGS-84 payload")

    # 失败一次 -> 间隔翻倍
    class _FailApi(_OkApi):
        def __init__(self):
            super().__init__()
            self.fail = True

        async def async_fetch_status(self):
            if self.fail:
                raise coord_mod.ExeedError("boom")
            return await super().async_fetch_status()

    fapi = _FailApi()
    coord2 = coord_mod.ExeedCoordinator(hass, _Entry(), fapi)
    coord2._async_update_address = no_addr
    coord2._async_maybe_keepalive = lambda: _async_none()
    for i in range(3):
        try:
            asyncio.run(coord2._async_update_data())
        except Exception:
            pass
        check(
            coord2.update_interval.total_seconds() == 60 * (2 ** (i + 1)),
            f"第 {i + 1} 次失败后退避到 {60 * (2 ** (i + 1))} 秒",
        )
    fapi.fail = False
    asyncio.run(coord2._async_update_data())
    check(coord2.update_interval.total_seconds() == 60, "成功后恢复基础间隔")
    coord2.failures = 8
    coord2._apply_backoff()
    check(coord2.update_interval.total_seconds() == 3600, "退避封顶 3600 秒")

    # 认证错误重试一次后成功
    class _AuthRetryApi(_OkApi):
        def __init__(self):
            super().__init__()
            self.first = True

        async def async_fetch_status(self):
            self.status_calls += 1
            if self.first:
                self.first = False
                raise coord_mod.ExeedAuthError("expired")
            return {**status, "lat": sample_lat, "lon": sample_lon}

    rapi = _AuthRetryApi()
    coord3 = coord_mod.ExeedCoordinator(hass, _Entry(), rapi)
    coord3._async_update_address = no_addr
    coord3._async_maybe_keepalive = lambda: _async_none()
    out = asyncio.run(coord3._async_update_data())
    check(out.get("coords") == "wgs84" and rapi.sdk_calls == 1, "认证错误刷新后重试成功")

    # 连续认证错误 -> ConfigEntryAuthFailed
    class _AuthAlwaysApi(_OkApi):
        async def async_fetch_status(self):
            raise coord_mod.ExeedAuthError("expired")

    aapi = _AuthAlwaysApi()
    coord4 = coord_mod.ExeedCoordinator(hass, _Entry(), aapi)
    coord4._async_update_address = no_addr
    coord4._async_maybe_keepalive = lambda: _async_none()
    try:
        asyncio.run(coord4._async_update_data())
        err = None
    except Exception as exc:  # noqa: BLE001
        err = exc
    check(
        isinstance(err, sys.modules["homeassistant.exceptions"].ConfigEntryAuthFailed),
        "连续认证失败 -> ConfigEntryAuthFailed",
    )

    # 地址清空：坐标变了但逆地理编码失败
    async def fail_geo(*a, **k):
        return None

    old_rev = coord_mod.async_reverse_geocode
    coord_mod.async_reverse_geocode = fail_geo
    try:
        coord5 = coord_mod.ExeedCoordinator(hass, _Entry(), _OkApi())
        coord5.address = "旧地址"
        coord5.place = "旧地点"
        coord5._address_key = (str(sample_lat), str(sample_lon))
        asyncio.run(coord5._async_update_address({"lat": "39.9", "lon": "116.3"}))
        check(
            coord5.address is None and coord5.place is None,
            "坐标变化且逆地理编码失败时清空旧地址",
        )
    finally:
        coord_mod.async_reverse_geocode = old_rev

    # --- 设备名不含 VIN 片段 ---
    init_src = (ROOT / "custom_components" / "exeed" / "__init__.py").read_text("utf-8")
    check(
        'name="星纪元 ES"' in init_src and 'name=f"星途 {vin[-6:]}"' not in init_src,
        "DeviceInfo.name 不再含 VIN 后 6 位",
    )
    check(
        src_order_ok(init_src),
        "孤儿清理在 async_forward_entry_setups 之前",
    )

    # --- 翻译文件 ---
    en = json.loads(
        (ROOT / "custom_components" / "exeed" / "translations" / "en.json").read_text("utf-8")
    )
    zh = json.loads(
        (ROOT / "custom_components" / "exeed" / "translations" / "zh-Hans.json").read_text("utf-8")
    )
    strings = json.loads(
        (ROOT / "custom_components" / "exeed" / "strings.json").read_text("utf-8")
    )
    for label, doc in (("en", en), ("zh-Hans", zh), ("strings", strings)):
        check(
            "reauth_successful" in doc["config"]["abort"]
            and "reauth_failed" in doc["config"]["abort"],
            f"{label} 翻译包含 reauth_successful / reauth_failed",
        )
    check(en["config"]["error"]["auth"] == "Token is invalid or has expired", "en.json 为英文")
    check(
        en["config"]["abort"]["reauth_successful"] == "Re-authentication successful",
        "en.json reauth_successful 为英文",
    )

    # --- README 数字一致性 ---
    readme = (ROOT / "README.md").read_text("utf-8")
    check("120 个" not in readme and "114 个" not in readme, "README 不再写 120/114 旧数字")
    check("共 122 个" in readme and "113 个默认启用" in readme, "README 数字与代码一致")
    check("（78，其中 6 个" in readme, "README 高级字段 78 个")
    hacs = json.loads((ROOT / "hacs.json").read_text("utf-8"))
    check(
        hacs.get("homeassistant") == "2024.11.0"
        and "2024.11 及以上" in readme
        and "2024.6 及以上" not in readme,
        "hacs.json 最低 HA 版本 2024.11 与 README 一致（data_updates=）",
    )

    # --- device_tracker.available 纳入 super().available ---
    dt_src = (ROOT / "custom_components" / "exeed" / "device_tracker.py").read_text("utf-8")
    check(
        "super().available" in dt_src and '"address": address' in dt_src,
        "device_tracker available 考虑协调器状态并提供英文属性键",
    )


async def _async_none():
    return None


def src_order_ok(src: str) -> bool:
    i = src.find("_async_cleanup_orphans(hass, entry)")
    j = src.find("async_forward_entry_setups(entry, PLATFORMS)")
    return 0 <= i < j


def _async_result(store, args, ret):
    async def coro():
        store.append(args)
        return ret

    return coro()



def test_v046_fixes() -> None:
    print("[13] v0.4.6 修复（坐标有效性 / 缓存 / 熔断 / token 回写 / 迁移重复启用）")
    import asyncio

    mods = _load_exeed_package()
    coord_mod = mods["coordinator"]
    mapping_mod = mods["mapping"]
    geocode_mod = mods["geocode"]

    # --- 坐标有效性：0,0 / inf / 越界一律视为未定位 ---
    for bad in ((0, 0), ("0", "0"), ("0.0", "0.0"), ("inf", "116"), ("39", "nan"), ("95", "116"), (39, 200), (None, 116)):
        check(not mapping_mod.valid_coords(*bad), f"valid_coords({bad}) 为假")
    check(mapping_mod.valid_coords("39.9", "116.4"), "正常坐标 valid_coords 为真")

    # payload_to_wgs84 不再给 inf 标 wgs84
    infp = mapping_mod.payload_to_wgs84({"lat": "inf", "lon": "inf"})
    check(infp.get("coords") != "wgs84", "inf 坐标不标记 wgs84")
    infp2 = mapping_mod.payload_to_wgs84({"data": json.dumps({"lat": "inf", "lon": "inf"})})
    check(infp2.get("coords") != "wgs84", "嵌套 inf 坐标不标记 wgs84")

    # --- 码值 / 数值 / 负分钟 / reported 属性 ---
    heat = next(e for e in mapping_mod.ENTITIES if e["key"] == "steerWheelHeatLevel")
    check(mapping_mod.to_state(heat, {"steerWheelHeatLevel": " 2 "})[0] == "二档", "码值前后空格被 trim")
    lock = next(e for e in mapping_mod.ENTITIES if e["key"] == "doorLock")
    check(mapping_mod.to_state(lock, {"doorLock": " 1 "})[0] == "on", "binary 码值前后空格被 trim")
    dur = next(e for e in mapping_mod.ENTITIES if e["key"] == "remainingCharge")
    check(mapping_mod.to_state(dur, {"remainingCharge": "-5"})[0] is None, "负分钟返回 None")
    loss = next(e for e in mapping_mod.ENTITIES if e["key"] == "avgEnergyLoss")
    st, at = mapping_mod.to_state(loss, {"avgEnergyLoss": "120"})
    check(st == 120 and at.get("reported") is True, "invalid_zero 正常值 reported=true")
    st, at = mapping_mod.to_state(loss, {"avgEnergyLoss": "65535"})
    check(st == 0 and at.get("reported") is False, "invalid_zero 哨兵 reported=false")

    # --- 配置流 catch OSError ---
    cf = (ROOT / "custom_components" / "exeed" / "config_flow.py").read_text("utf-8")
    check("OSError" in cf and "cannot_connect" in cf, "配置流 catch OSError 归为 cannot_connect")

    # --- __init__：默认禁用重新启用只在迁移标记未写时做一次 ---
    init_src = (ROOT / "custom_components" / "exeed" / "__init__.py").read_text("utf-8")
    check(
        "MIGRATION_KEY not in migrated\n            and reg.disabled_by is er.RegistryEntryDisabler.INTEGRATION"
        in init_src,
        "INTEGRATION 重新启用受迁移标记保护（不再每次启动复活）",
    )

    # --- coordinator：无坐标清空地址 / 低质量坐标清空 ---
    class _Entry:
        entry_id = "e1"
        options = {}

    class _OkApi:
        eapp_token = "x"

        def __init__(self):
            self.sdk_calls = 0
            self.status_calls = 0
            self.sdk_token = "s"
            self.user_id = "u"
            self.token_changed = False

        def sdk_token_valid(self):
            return True

        async def async_refresh_sdk_token(self):
            self.sdk_calls += 1
            self.sdk_token = "s2"
            self.token_changed = True

        async def async_fetch_status(self):
            self.status_calls += 1
            return {"lat": "39.9", "lon": "116.4", "electricitySurplus": "50"}

        async def eapp_call(self, *a, **k):
            return {}

    hass = types.SimpleNamespace()
    coord = coord_mod.ExeedCoordinator(hass, _Entry(), _OkApi())
    coord.address = "旧地址"
    coord.place = "旧地点"
    coord.geo_source = "amap"
    asyncio.run(coord._async_update_address({"lat": "0", "lon": "0"}))
    check(coord.address is None and coord.place is None, "0,0 坐标清空旧地址")
    coord.address = "旧地址"
    asyncio.run(coord._async_update_address({"lat": "", "lon": ""}))
    check(coord.address is None, "空坐标清空旧地址")

    # --- token 回写：刷新后写回 entry.data，且只在 token_changed 时做 ---
    class _FakeEntry:
        entry_id = "e1"
        options = {}
        minor_version = 1
        data = {"sdk_token": "old", "user_id": "u0", "eapp_token": "t", "vin": "V"}

    class _FakeApi(_OkApi):
        def sdk_token_valid(self):
            return False

    class _FakeConfigEntries:
        def __init__(self):
            self.updated = []

        def async_update_entry(self, entry, data=None, minor_version=None):
            self.updated.append(data)
            entry.data = dict(data)
            if minor_version is not None:
                entry.minor_version = minor_version

    fake_ce = _FakeConfigEntries()
    hass2 = types.SimpleNamespace(config_entries=fake_ce)
    api2 = _FakeApi()
    entry2 = _FakeEntry()
    coord2 = coord_mod.ExeedCoordinator(hass2, entry2, api2)
    orig_addr = coord2._async_update_address
    coord2._async_update_address = lambda data: _async_none()
    coord2._async_maybe_keepalive = lambda: _async_none()
    asyncio.run(coord2._async_update_data())
    check(
        len(fake_ce.updated) == 1
        and fake_ce.updated[0]["sdk_token"] == "s2"
        and fake_ce.updated[0]["user_id"] == "u",
        "token 刷新后回写 entry.data",
    )
    check(entry2.minor_version == 2, "回写显式带 minor_version=2")
    # 再次轮询（token_changed 已清）不应重复写
    api2.token_changed = False
    asyncio.run(coord2._async_update_data())
    check(len(fake_ce.updated) == 1, "token 未变时不重复回写")

    # --- geocode：高德 key 失效熔断 + 降级缓存不阻挡高德恢复 ---
    geo_calls = {"amap": 0, "nom": 0}

    async def bad_amap(session, lat, lon, key):
        geo_calls["amap"] += 1
        return None

    async def ok_nom(session, lat, lon):
        geo_calls["nom"] += 1
        return {"address": "示例省示例市示例区示例路1号", "place": None, "source": "nominatim"}

    async def _get_session(hass_):
        return object()

    old_amap, old_nom = geocode_mod._amap, geocode_mod._nominatim
    old_get = geocode_mod.async_get_clientsession
    geocode_mod._amap, geocode_mod._nominatim = bad_amap, ok_nom
    geocode_mod.async_get_clientsession = _get_session
    geocode_mod._CACHE.clear()
    geocode_mod._AMAP_COOLDOWN_KEY = None
    try:
        async def run_geo():
            return await geocode_mod.async_reverse_geocode(
                types.SimpleNamespace(), "39.9", "116.4", "key1"
            )

        r = asyncio.run(run_geo())
        check(r and r["source"] == "nominatim", "高德失败时降级 Nominatim")
        # 模拟高德 key 失效熔断：直接标记冷却再请求，不应再打高德
        geocode_mod._CACHE.clear()
        geocode_mod._mark_amap_cooldown("key1")
        geo_calls["amap"] = 0
        asyncio.run(run_geo())
        check(geo_calls["amap"] == 0, "高德熔断冷却期内不再请求高德")
        check(geocode_mod._amap_in_cooldown("key1"), "熔断状态可查询")
        check(not geocode_mod._amap_in_cooldown("key2"), "熔断按 key 区分")
        # 缓存结构带来源和时间
        geocode_mod._CACHE.clear()
        asyncio.run(run_geo())
        ent = next(iter(geocode_mod._CACHE.values()))
        check("ts" in ent and "source" in ent and "result" in ent, "缓存带来源与时间戳")
        # 降级缓存超 1 天后不再阻挡（已配高德 key 时应重新尝试）
        geocode_mod._AMAP_COOLDOWN_KEY = None
        ent["ts"] -= 2 * 86400
        geo_calls["amap"] = 0
        asyncio.run(run_geo())
        check(geo_calls["amap"] == 1, "降级缓存过期后重新尝试高德")
    finally:
        geocode_mod._amap, geocode_mod._nominatim = old_amap, old_nom
        geocode_mod.async_get_clientsession = old_get
        geocode_mod._CACHE.clear()
        geocode_mod._AMAP_COOLDOWN_KEY = None

    # --- Nominatim UA 带联系方式 ---
    check(
        "github.com/hxxbcv/EXEED-Ha" in geocode_mod._NOMINATIM_UA
        and "0.3.1" not in geocode_mod._NOMINATIM_UA,
        "Nominatim UA 更新并带联系方式",
    )
    check("_NOMINATIM_INTERVAL" in geocode_mod.__dict__, "Nominatim 限速常量存在")

    # --- 实体层：payload 缓存按 coordinator.data 身份失效 ---
    # （用轻量桩，避免依赖 HA 真实类）
    ent_src = (ROOT / "custom_components" / "exeed" / "entity.py").read_text("utf-8")
    check("_payload_cache" in ent_src and "cache[0] is data" in ent_src, "entity payload 按 data 身份缓存")
    check("coordinator_ok" in ent_src, "entity 提供 coordinator_ok 避免 MRO 递归")

    # --- 设备：0,0 不显示在地图上 ---
    dt_src = (ROOT / "custom_components" / "exeed" / "device_tracker.py").read_text("utf-8")
    check("valid_coords" in dt_src, "device_tracker 使用 valid_coords 过滤 0,0/inf")


def main() -> int:
    test_signatures()
    test_mapping()
    test_token_normalize()
    test_coord_system()
    test_address_and_gear()
    test_orphan_cleanup()
    test_icons()
    test_invalid_zero()
    test_api_errors()
    test_review_fixes()
    test_v045_fixes()
    test_v046_fixes()
    print()
    if FAILS:
        print(f"FAILED ({len(FAILS)}): " + "; ".join(FAILS))
        return 1
    print("ALL CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
