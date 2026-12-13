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


def main() -> int:
    test_signatures()
    test_mapping()
    test_token_normalize()
    test_coord_system()
    test_address_and_gear()
    test_orphan_cleanup()
    test_icons()
    test_invalid_zero()
    print()
    if FAILS:
        print(f"FAILED ({len(FAILS)}): " + "; ".join(FAILS))
        return 1
    print("ALL CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
