"""Field -> entity mapping. Pure Python (no Home Assistant imports) so it can be
unit-tested offline against captured payloads."""

from __future__ import annotations

import json
import math
import re

# group: 1 = 第一批 2 = 第二批 3 = 第三批
# kind: sensor | binary
# confirmed=False 表示语义尚未用真实场景验证，实体名会带 (待确认)
ENTITIES: list[dict] = [
    # ---------------- 第一批 ----------------
    dict(key="electricitySurplus", name="剩余电量", kind="sensor", group=1,
         unit="%", device_class="battery", state_class="measurement", confirmed=True),
    dict(key="oilSurplus", name="剩余油量", kind="sensor", group=1,
         unit="%", state_class="measurement", confirmed=True, icon="mdi:gas-station"),
    dict(key="odometer", name="总里程", kind="sensor", group=1,
         unit="km", device_class="distance", state_class="total_increasing", confirmed=True),
    dict(key="vcuElectricitymileage", name="纯电续航", kind="sensor", group=1,
         unit="km", device_class="distance", state_class="measurement", confirmed=True, icon="mdi:map-marker-path"),
    dict(key="vcuFuelMileage", name="燃油续航", kind="sensor", group=1,
         unit="km", device_class="distance", state_class="measurement", confirmed=True, icon="mdi:map-marker-path"),
    dict(key="inCarTemperature", name="车内温度", kind="sensor", group=1,
         unit="°C", device_class="temperature", state_class="measurement", confirmed=True),
    dict(key="leftFrontTyrekPa", name="左前胎压", kind="sensor", group=1,
         unit="kPa", device_class="pressure", state_class="measurement", confirmed=True),
    dict(key="rightFrontTyrekPa", name="右前胎压", kind="sensor", group=1,
         unit="kPa", device_class="pressure", state_class="measurement", confirmed=True),
    dict(key="leftRearTyrekPa", name="左后胎压", kind="sensor", group=1,
         unit="kPa", device_class="pressure", state_class="measurement", confirmed=True),
    dict(key="rightRearTyrekPa", name="右后胎压", kind="sensor", group=1,
         unit="kPa", device_class="pressure", state_class="measurement", confirmed=True),
    dict(key="chargingFlag", name="充电状态", kind="sensor", group=1, confirmed=False,
         options={},        # 枚举未证实，保留原始值
         extra="原始枚举值，语义待确认", icon="mdi:ev-station"),
    dict(key="doorLock", name="车锁", kind="binary", group=1, device_class="lock",
         on_values=["1"], confirmed=True,
         extra="云端 0=上锁 1=解锁；HA 的 lock 类 on=未锁定，故 1→on"),
    dict(key="frontLeftDoor", name="左前门", kind="binary", group=1, device_class="door",
         icon="mdi:car-door",
         on_values=["1"], confirmed=True),
    dict(key="frontRightDoor", name="右前门", kind="binary", group=1, device_class="door",
         icon="mdi:car-door",
         on_values=["1"], confirmed=True),
    dict(key="backLeftDoor", name="左后门", kind="binary", group=1, device_class="door",
         icon="mdi:car-door",
         on_values=["1"], confirmed=True),
    dict(key="backRightDoor", name="右后门", kind="binary", group=1, device_class="door",
         icon="mdi:car-door",
         on_values=["1"], confirmed=True),
    dict(key="trunkDoor", name="后备箱", kind="binary", group=1, device_class="opening",
         icon="mdi:car-back",
         on_values=["1"], confirmed=True),
    dict(key="systemDatetime", name="车辆数据时间", kind="sensor", group=1,
         device_class="timestamp", confirmed=True),

    # ---------------- 第二批 ----------------
    dict(key="frontLeftWindowState",
         icon="mdi:car-door", name="左前车窗", kind="sensor", group=2, confirmed=False,),
    dict(key="frontRightWindowState",
         icon="mdi:car-door", name="右前车窗", kind="sensor", group=2, confirmed=False,),
    dict(key="backLeftWindowState",
         icon="mdi:car-door", name="左后车窗", kind="sensor", group=2, confirmed=False,),
    dict(key="backRightWindowState",
         icon="mdi:car-door", name="右后车窗", kind="sensor", group=2, confirmed=False,),
    dict(key="gearState", name="挡位", kind="sensor", group=2, confirmed=True,
         options={"10": "P", "11": "R", "13": "D"},
         extra="10=P 11=R 13=D（实测确认）；其它值原样保留", icon="mdi:car-shift-pattern"),
    dict(key="speedCar", name="车速", kind="sensor", group=2, unit="km/h",
         device_class="speed", state_class="measurement", confirmed=True),
    dict(key="bmsState", name="电池状态", kind="sensor", group=2, confirmed=False, options={}, icon="mdi:battery-alert"),
    dict(key="chargingGun", name="充电枪", kind="binary", group=2, device_class="plug",
         icon="mdi:ev-plug-ccs2",
         on_values=["1"]),
    dict(key="chargingCoverState", name="充电口", kind="binary", group=2, device_class="opening",
         icon="mdi:car-door",
         on_values=["1"], confirmed=True,
         extra="1=打开 0=关闭（用户实测确认）；device_class=opening，on=打开"),
    dict(key="airState", name="空调", kind="binary", group=2, device_class="power",
         icon="mdi:air-conditioner",
         on_values=["0"], confirmed=True,
         extra="云端 0=开启 1=关闭（与实际相反，用户实测确认）"),
    dict(key="engineState", name="发动机", kind="binary", group=2, device_class="running",
         icon="mdi:engine",
         on_values=["1"]),
    dict(key="online", name="在线", kind="binary", group=2, device_class="connectivity",
         on_values=["1"], confirmed=True),
    dict(key="carAntiTheftState", name="防盗状态", kind="sensor", group=2, confirmed=False, options={}, icon="mdi:shield-car"),
    dict(key="hood", name="前机舱盖", kind="binary", group=2, device_class="opening",
         icon="mdi:car",
         on_values=["1"], confirmed=True),
    dict(key="sunshadeOpening", name="遮阳帘开度", kind="sensor", group=2, unit="%",
         state_class="measurement", confirmed=False, icon="mdi:curtains"),
    dict(key="remainingCharge", name="剩余充电时长", kind="sensor", group=2, confirmed=True, fmt="duration",
         extra="云端以分钟为单位，这里格式化为「x小时x分」", icon="mdi:timer-outline"),

    # ---------------- 第三批 ----------------
    dict(key="lat", name="纬度", kind="sensor", group=3, confirmed=True, icon="mdi:latitude"),
    dict(key="lon", name="经度", kind="sensor", group=3, confirmed=True, icon="mdi:longitude"),
    dict(key="averageElectricity", name="平均电耗", kind="sensor", group=3, unit="kWh/100km",
         state_class="measurement", confirmed=True, icon="mdi:lightning-bolt"),
    dict(key="averageFuel", name="平均油耗", kind="sensor", group=3, unit="L/100km",
         state_class="measurement", confirmed=True, icon="mdi:gas-station"),
    dict(key="totalVoltage", name="总电压", kind="sensor", group=3, unit="V",
         device_class="voltage", state_class="measurement", confirmed=False),
    dict(key="totalCurrent", name="总电流", kind="sensor", group=3, unit="A",
         device_class="current", state_class="measurement", confirmed=False),
    dict(key="lAreaTemp", name="主驾设定温度", kind="sensor", group=3, unit="°C",
         device_class="temperature", state_class="measurement", confirmed=True, icon="mdi:thermostat"),
    # ---------------- 第四批：高级/内部字段（默认禁用，需在实体页面手动启用） ----------------
    dict(key="acCurrent", name="交流充电电流", kind="sensor", group=4, confirmed=True, unit="A", device_class="current", state_class="measurement"),
    dict(key="acPower", name="慢充功率", kind="sensor", group=4, confirmed=True, compute="ac_power", unit="kW", device_class="power", state_class="measurement",
         extra="由 交流充电电流 × 交流充电电压 ÷ 1000 计算", icon="mdi:ev-plug-type2"),
    dict(key="acVoltage", name="交流充电电压", kind="sensor", group=4, confirmed=True, unit="V", device_class="voltage", state_class="measurement"),
    dict(key="afterAddOilAverageEnergy", name="加油后平均能耗", kind="sensor", group=4, confirmed=True, unit="L/100km", state_class="measurement", icon="mdi:gas-station"),
    dict(key="afterAddOilAverageSpeed", name="加油后平均车速", kind="sensor", group=4, confirmed=True, unit="km/h", device_class="speed", state_class="measurement"),
    dict(key="afterAddOilMileage", name="加油后行驶里程", kind="sensor", group=4, confirmed=True, unit="km", device_class="distance", state_class="measurement"),
    dict(key="afterChargingAverageEnergy", name="充电后平均电耗", kind="sensor", group=4, confirmed=True, unit="kWh/100km", state_class="measurement", icon="mdi:lightning-bolt"),
    dict(key="afterChargingAverageSpeed", name="充电后平均车速", kind="sensor", group=4, confirmed=True, unit="km/h", device_class="speed", state_class="measurement"),
    dict(key="afterChargingMileage", name="充电后行驶里程", kind="sensor", group=4, confirmed=True, unit="km", device_class="distance", state_class="measurement"),
    dict(key="afterEnergyLowVoltageRate", name="能量分配·低压", kind="sensor", group=4, confirmed=True, unit="%", state_class="measurement", icon="mdi:chart-pie"),
    dict(key="afterEnergyOtherRate", name="能量分配·其他", kind="sensor", group=4, confirmed=True, unit="%", state_class="measurement", icon="mdi:chart-pie"),
    dict(key="afterEnergyThermalRate", name="能量分配·空调", kind="sensor", group=4, confirmed=True, unit="%", state_class="measurement", icon="mdi:chart-pie"),
    dict(key="afterEnergyTravelRate", name="能量分配·行驶", kind="sensor", group=4, confirmed=True, unit="%", state_class="measurement", icon="mdi:chart-pie"),
    dict(key="airPur", name="空气净化", kind="sensor", group=4, confirmed=False, icon="mdi:air-purifier"),
    dict(key="averageElectricityNew", name="平均电耗(原始精度)", kind="sensor", group=4, confirmed=False, unit="kWh/100km", state_class="measurement", icon="mdi:lightning-bolt"),
    dict(key="averageFuelRev", name="平均油耗(增程)", kind="sensor", group=4, confirmed=False, unit="L/100km", state_class="measurement", icon="mdi:gas-station"),
    dict(key="averageFuelRevNew", name="平均油耗(增程,原始精度)", kind="sensor", group=4, confirmed=False, unit="L/100km", state_class="measurement", icon="mdi:gas-station"),
    dict(key="avgEnergyLoss", name="平均能量损耗", kind="sensor", group=4, confirmed=False,
         unit="kWh/100km", state_class="measurement", invalid_zero=True,
         icon="mdi:chart-line-variant",
         extra="云端未上报时返回 65535，按 0 显示（属性 reported=false 标记原始值）"),
    dict(key="batteryPackInsulation", name="电池包绝缘电阻", kind="sensor", group=4, confirmed=False, icon="mdi:resistor"),
    dict(key="carExecuteTime", name="指令执行时间", kind="sensor", group=4, confirmed=False, device_class="timestamp"),
    dict(key="carReadyId", name="车辆就绪ID", kind="sensor", group=4, confirmed=False, icon="mdi:identifier"),
    dict(key="carReadyStatus", name="车辆就绪状态", kind="sensor", group=4, confirmed=False, icon="mdi:car-info"),
    dict(key="carSpoilerState", name="尾翼状态", kind="sensor", group=4, confirmed=False, icon="mdi:car-sports"),
    dict(key="chargingGunDc", name="直流充电枪", kind="binary", group=4, device_class="plug",
         icon="mdi:ev-plug-ccs2",
         on_values=["1"]),
    dict(key="chargingStationCurrent", name="充电桩电流", kind="sensor", group=4, confirmed=False, unit="A", device_class="current", state_class="measurement"),
    dict(key="chargingStationVoltage", name="充电桩电压", kind="sensor", group=4, confirmed=False, unit="V", device_class="voltage", state_class="measurement"),
    dict(key="comprehensiveMileage", name="综合续航", kind="sensor", group=4, confirmed=False, unit="km", device_class="distance", state_class="measurement", icon="mdi:map-marker-path"),
    dict(key="comprehensiveMileageCltc", name="综合续航·CLTC", kind="sensor", group=4, confirmed=False, unit="km", device_class="distance", state_class="measurement", icon="mdi:map-marker-path"),
    dict(key="comprehensiveMileageWltc", name="综合续航·WLTC", kind="sensor", group=4, confirmed=False, unit="km", device_class="distance", state_class="measurement", icon="mdi:map-marker-path"),
    dict(key="conditionTypeFlag", name="车况类型标记", kind="sensor", group=4, confirmed=False, icon="mdi:tag-outline"),
    dict(key="dSeatHeatingState", name="主驾座椅加热", kind="sensor", group=4, options={"0": "关闭", "1": "一档", "2": "二档", "3": "三档"}, confirmed=True,
         extra="0=关闭 1/2/3=一/二/三档（用户实测确认）", icon="mdi:car-seat-heater"),
    dict(key="dSeatVentilateState", name="主驾座椅通风", kind="sensor", group=4, options={"0": "关闭", "1": "一档", "2": "二档", "3": "三档"}, confirmed=True,
         extra="0=关闭 1/2/3=一/二/三档（用户实测确认）", icon="mdi:car-seat-cooler"),
    dict(key="electricityCall", name="电量提醒标记", kind="binary", group=4, device_class="problem",
         on_values=["1"], confirmed=True, extra="0=正常 1=有提醒（用户实测确认）"),
    dict(key="electricitymileage", name="纯电续航(旧口径)", kind="sensor", group=4, confirmed=False, unit="km", device_class="distance", state_class="measurement", disabled=True, icon="mdi:map-marker-path"),
    dict(key="electricitymileageCltc", name="纯电续航·CLTC(旧口径)", kind="sensor", group=4, confirmed=False, unit="km", device_class="distance", state_class="measurement", disabled=True, icon="mdi:map-marker-path"),
    dict(key="electricitymileageWltc", name="纯电续航·WLTC(旧口径)", kind="sensor", group=4, confirmed=False, unit="km", device_class="distance", state_class="measurement", disabled=True, icon="mdi:map-marker-path"),
    dict(key="fWinHeatingState", name="前风挡加热", kind="binary", group=4, device_class="heat",
         on_values=["1"]),
    dict(key="frontTrunkState", name="前备箱", kind="binary", group=4, device_class="opening",
         icon="mdi:car",
         on_values=["1"]),
    dict(key="fuelMileage", name="燃油续航(旧口径)", kind="sensor", group=4, confirmed=False, unit="km", device_class="distance", state_class="measurement", disabled=True, icon="mdi:map-marker-path"),
    dict(key="fuelMileageCltc", name="燃油续航·CLTC(旧口径)", kind="sensor", group=4, confirmed=False, unit="km", device_class="distance", state_class="measurement", disabled=True, icon="mdi:map-marker-path"),
    dict(key="fuelMileageWltc", name="燃油续航·WLTC(旧口径)", kind="sensor", group=4, confirmed=False, unit="km", device_class="distance", state_class="measurement", disabled=True, icon="mdi:map-marker-path"),
    dict(key="gloveBoxState", name="手套箱", kind="binary", group=4, device_class="opening",
         icon="mdi:car-door",
         on_values=["1"]),
    dict(key="hVoltageState", name="高压系统状态", kind="binary", group=4, device_class="power",
         icon="mdi:flash",
         on_values=["1"], confirmed=True,
         extra="0=断开 1=接通（用户实测确认）"),
    dict(key="lFrontTyre", name="左前胎压(bar)", kind="sensor", group=4, confirmed=True, unit="bar", device_class="pressure", state_class="measurement"),
    dict(key="lFrontTyreCall", name="左前胎压告警标记", kind="binary", group=4, device_class="problem",
         on_values=["1"], confirmed=True, extra="0=正常 1=告警（用户实测确认）"),
    dict(key="lFrontTyreTemp", name="左前胎温", kind="sensor", group=4, confirmed=True, unit="°C", device_class="temperature", state_class="measurement", icon="mdi:thermometer-lines"),
    dict(key="lRearTyre", name="左后胎压(bar)", kind="sensor", group=4, confirmed=True, unit="bar", device_class="pressure", state_class="measurement"),
    dict(key="lRearTyreCall", name="左后胎压告警标记", kind="binary", group=4, device_class="problem",
         on_values=["1"], confirmed=True, extra="0=正常 1=告警（用户实测确认）"),
    dict(key="lRearTyreTemp", name="左后胎温", kind="sensor", group=4, confirmed=True, unit="°C", device_class="temperature", state_class="measurement", icon="mdi:thermometer-lines"),
    dict(key="lSeatHeatingState2", name="左后座椅加热", kind="sensor", group=4, options={"0": "关闭", "1": "一档", "2": "二档", "3": "三档"}, confirmed=True,
         extra="0=关闭 1/2/3=一/二/三档（用户实测确认）", icon="mdi:car-seat-heater"),
    dict(key="lSeatVentilateState2", name="左后座椅通风", kind="sensor", group=4, options={"0": "关闭", "1": "一档", "2": "二档", "3": "三档"}, confirmed=True,
         extra="0=关闭 1/2/3=一/二/三档（用户实测确认）", icon="mdi:car-seat-cooler"),
    dict(key="liftgateOperateState", name="尾门动作状态", kind="sensor", group=4, confirmed=False, icon="mdi:car-back"),
    dict(key="mSeatHeatingState2", name="中排座椅加热", kind="sensor", group=4, options={"0": "关闭", "1": "一档", "2": "二档", "3": "三档"}, confirmed=True,
         extra="0=关闭 1/2/3=一/二/三档（用户实测确认）", icon="mdi:car-seat-heater"),
    dict(key="mSeatVentilateState2", name="中排座椅通风", kind="sensor", group=4, options={"0": "关闭", "1": "一档", "2": "二档", "3": "三档"}, confirmed=True,
         extra="0=关闭 1/2/3=一/二/三档（用户实测确认）", icon="mdi:car-seat-cooler"),
    dict(key="oilOdometer", name="燃油里程", kind="sensor", group=4, confirmed=False, unit="km", device_class="distance", state_class="total_increasing"),
    dict(key="pSeatHeatingState", name="副驾座椅加热", kind="sensor", group=4, options={"0": "关闭", "1": "一档", "2": "二档", "3": "三档"}, confirmed=True,
         extra="0=关闭 1/2/3=一/二/三档（用户实测确认）", icon="mdi:car-seat-heater"),
    dict(key="pSeatVentilateState", name="副驾座椅通风", kind="sensor", group=4, options={"0": "关闭", "1": "一档", "2": "二档", "3": "三档"}, confirmed=True,
         extra="0=关闭 1/2/3=一/二/三档（用户实测确认）", icon="mdi:car-seat-cooler"),
    dict(key="powerOnCountingStatus", name="上电计时状态", kind="sensor", group=4, confirmed=False, icon="mdi:timer-sand"),
    dict(key="rFrontTyre", name="右前胎压(bar)", kind="sensor", group=4, confirmed=True, unit="bar", device_class="pressure", state_class="measurement"),
    dict(key="rFrontTyreCall", name="右前胎压告警标记", kind="binary", group=4, device_class="problem",
         on_values=["1"], confirmed=True, extra="0=正常 1=告警（用户实测确认）"),
    dict(key="rFrontTyreTemp", name="右前胎温", kind="sensor", group=4, confirmed=True, unit="°C", device_class="temperature", state_class="measurement", icon="mdi:thermometer-lines"),
    dict(key="rRearTyre", name="右后胎压(bar)", kind="sensor", group=4, confirmed=True, unit="bar", device_class="pressure", state_class="measurement"),
    dict(key="rRearTyreCall", name="右后胎压告警标记", kind="binary", group=4, device_class="problem",
         on_values=["1"], confirmed=True, extra="0=正常 1=告警（用户实测确认）"),
    dict(key="rRearTyreTemp", name="右后胎温", kind="sensor", group=4, confirmed=True, unit="°C", device_class="temperature", state_class="measurement", icon="mdi:thermometer-lines"),
    dict(key="rSeatHeatingState2", name="右后座椅加热", kind="sensor", group=4, options={"0": "关闭", "1": "一档", "2": "二档", "3": "三档"}, confirmed=True,
         extra="0=关闭 1/2/3=一/二/三档（用户实测确认）", icon="mdi:car-seat-heater"),
    dict(key="rSeatVentilateState2", name="右后座椅通风", kind="sensor", group=4, options={"0": "关闭", "1": "一档", "2": "二档", "3": "三档"}, confirmed=True,
         extra="0=关闭 1/2/3=一/二/三档（用户实测确认）", icon="mdi:car-seat-cooler"),
    dict(key="rWinHeatingState", name="后风挡加热", kind="binary", group=4, device_class="heat",
         on_values=["1"]),
    dict(key="rearviewMirrorHeatingState", name="后视镜加热", kind="binary", group=4, device_class="heat",
         on_values=["1"]),
    dict(key="sentinelMode", name="哨兵模式", kind="sensor", group=4, confirmed=False,
         extra="原始枚举值，语义待确认", icon="mdi:cctv"),
    dict(key="steerWheelHeatLevel", name="方向盘加热", kind="sensor", group=4, confirmed=True,
         options={"1": "一档", "2": "二档", "3": "三档", "4": "关闭"}, extra="1/2/3=一/二/三档，4=关闭（用户实测）", icon="mdi:steering"),
    dict(key="sunshadeMoveState", name="遮阳帘动作状态", kind="sensor", group=4, confirmed=False, icon="mdi:curtains"),
    dict(key="time", name="车辆最后上报时间", kind="sensor", group=4, confirmed=True, device_class="timestamp"),
    dict(key="trunkLock", name="后备箱锁", kind="binary", group=4, device_class="lock",
         on_values=["1"], extra="0=上锁 1=解锁（推测，同车锁口径；HA lock 类 on=未锁定）"),
    dict(key="vcuElectricitymileageCltc", name="纯电续航·CLTC", kind="sensor", group=4, confirmed=True, unit="km", device_class="distance", state_class="measurement", icon="mdi:map-marker-path"),
    dict(key="vcuElectricitymileageWltc", name="纯电续航·WLTC", kind="sensor", group=4, confirmed=True, unit="km", device_class="distance", state_class="measurement", icon="mdi:map-marker-path"),
    dict(key="vcuFuelMileageCltc", name="燃油续航·CLTC", kind="sensor", group=4, confirmed=True, unit="km", device_class="distance", state_class="measurement", icon="mdi:map-marker-path"),
    dict(key="vcuFuelMileageWltc", name="燃油续航·WLTC", kind="sensor", group=4, confirmed=True, unit="km", device_class="distance", state_class="measurement", icon="mdi:map-marker-path"),
    dict(key="vin", name="车架号", kind="sensor", group=4, confirmed=True, icon="mdi:identifier"),

]

FIELD_COUNT = 119

# 哨兵值（无数据）——直接当作未知，避免把 65535 km 显示成实体状态
# 额外实体（不属于 119 个车况字段）：unique_id 后缀 -> 平台
EXTRA_ENTITIES = {
    "___coord": "sensor",
    "___place": "sensor",
    "_location": "device_tracker",
}


def expected_domains(entry_id: str) -> dict[str, str]:
    """unique_id -> 该实体当前应属于的平台（domain）。"""
    expected = {
        f"{entry_id}_{e['key']}": "binary_sensor" if e.get("kind") == "binary" else "sensor"
        for e in ENTITIES
    }
    for suffix, domain in EXTRA_ENTITIES.items():
        expected[f"{entry_id}{suffix}"] = domain
    return expected


def orphan_reason(
    expected: dict[str, str], entry_id: str, unique_id: str, domain: str
) -> str | None:
    """判定一个注册表条目是否为孤儿；是则返回原因，否则 None。

    HA 的实体注册表以 (domain, platform, unique_id) 为唯一键，平台发生变化
    （sensor -> binary_sensor 等）时旧条目不会被替换而是与新条目并存，因此
    必须同时比对 domain。
    """
    if not unique_id.startswith(f"{entry_id}_"):
        return None
    want = expected.get(unique_id)
    if want is None:
        return "已从定义移除"
    if domain != want:
        return f"平台变更 {domain}→{want}"
    return None


INVALID_VALUES = {"65535", "65535.0", "65535.00"}
INVALID_NUMBER = 65535.0


def value_of(payload: dict, key: str):
    """Return the raw string value for key, or None."""
    v = payload.get(key)
    if v is None or v == "":
        return None
    return v


def _to_float(value) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError, OverflowError):
        return None


def _is_sentinel(raw) -> bool:
    """65535（哨兵）判断：兼容字符串 "65535"/"65535.0"/"65535.000" 与数值 65535。

    非数字文本不会被当作哨兵（返回 False），交给后续逻辑。
    """
    if raw is None:
        return False
    text = str(raw).strip()
    if text in INVALID_VALUES:
        return True
    try:
        return float(text) == INVALID_NUMBER
    except (TypeError, ValueError, OverflowError):
        return False


def valid_coords(lat, lon) -> bool:
    """经纬度是否为可用坐标：非空、有限、在范围内，且不是 (0,0)。

    云端「未定位」时会给空值或 0,0（几内亚湾），不能拿来当车辆位置。
    """
    if lat in (None, "") or lon in (None, ""):
        return False
    try:
        lat_f, lon_f = float(lat), float(lon)
    except (TypeError, ValueError):
        return False
    if not (math.isfinite(lat_f) and math.isfinite(lon_f)):
        return False
    if not (-90 <= lat_f <= 90 and -180 <= lon_f <= 180):
        return False
    return not (lat_f == 0 and lon_f == 0)


def _code_key(raw) -> str:
    """码值统一成字符串：JSON 数值 2 / 2.0 都视作 "2"，字符串原样返回。"""
    if isinstance(raw, bool):
        return str(raw).lower()
    if isinstance(raw, int):
        return str(raw)
    if isinstance(raw, float):
        return str(int(raw)) if math.isfinite(raw) and raw == int(raw) else str(raw)
    return str(raw).strip()


def _format_minutes(minutes: float) -> str:
    """分钟数 -> 「x小时y分」，不足 1 小时只显示「y分」。"""
    total = int(round(minutes))
    hours, mins = divmod(max(total, 0), 60)
    if hours and mins:
        return f"{hours}小时{mins}分"
    if hours:
        return f"{hours}小时"
    return f"{mins}分"


def _compute(kind: str, payload: dict):
    """派生实体：不直接对应某个云端字段。"""
    if kind == "ac_power":
        cur_raw = value_of(payload, "acCurrent")
        vol_raw = value_of(payload, "acVoltage")
        # 65535 是云端「未上报」哨兵，不能拿去做乘法（会得到 ~429 万 kW）。
        if cur_raw is None or vol_raw is None:
            return None
        if _is_sentinel(cur_raw) or _is_sentinel(vol_raw):
            return None
        current = _to_float(cur_raw)
        voltage = _to_float(vol_raw)
        if current is None or voltage is None:
            return None
        if not (math.isfinite(current) and math.isfinite(voltage)):
            return None
        if current <= 0 or voltage <= 0:
            return 0
        return round(current * voltage / 1000, 2)
    return None


def to_state(entity: dict, payload: dict):
    """Convert a raw field into (state, attributes) without HA deps."""
    raw = value_of(payload, entity["key"])
    attrs = {
        "source_field": entity["key"],
        "semantics_confirmed": bool(entity.get("confirmed", True)),
    }
    if raw is not None:
        attrs["raw_value"] = raw
    sentinel = _is_sentinel(raw)
    if entity.get("invalid_zero"):
        attrs["reported"] = not sentinel
    if sentinel:
        if entity.get("invalid_zero"):
            return 0, attrs
        return None, attrs
    if entity["kind"] == "binary":
        if raw is None:
            return None, attrs
        on_values = {_code_key(v) for v in entity.get("on_values", [])}
        return ("on" if _code_key(raw) in on_values else "off"), attrs

    compute = entity.get("compute")
    if compute:
        state = _compute(compute, payload)
        attrs["computed"] = True
        return state, attrs

    if raw is None:
        return None, attrs

    if entity.get("fmt") == "duration":
        minutes = _to_float(raw)
        if minutes is None or not math.isfinite(minutes) or minutes < 0:
            return None, attrs
        attrs["minutes"] = minutes
        return _format_minutes(minutes), attrs
    opts = entity.get("options") or {}
    if opts:
        # 码值映射只按字符串精确匹配（"0" 与 0.0 不能靠数值相等混为一谈，
        # 否则浮点表示问题会让不同档位串值）；匹配不上就显示原始值。
        return opts.get(_code_key(raw), raw), attrs
    # numeric?
    try:
        num = float(raw)
    except (TypeError, ValueError, OverflowError):
        return raw, attrs
    if not math.isfinite(num):
        return None, attrs
    if num == int(num):
        num = int(num)
    return num, attrs



# ---------------------------------------------------------------- 坐标系转换
# 云端 lat/lon 是 GCJ-02（高德/腾讯系），Home Assistant 的 zone 与地图用 WGS-84。
# 两者在国内固定差 300–600 米，不转换的话 device_tracker 永远「离家」。
_GCJ_A = 6378245.0
_GCJ_EE = 0.00669342162296594323


def _gcj_out_of_china(lat: float, lon: float) -> bool:
    return not (73.66 < lon < 135.05 and 3.86 < lat < 53.55)


def _gcj_tlat(x: float, y: float) -> float:
    ret = -100.0 + 2.0 * x + 3.0 * y + 0.2 * y * y + 0.1 * x * y + 0.2 * math.sqrt(abs(x))
    ret += (20.0 * math.sin(6.0 * x * math.pi) + 20.0 * math.sin(2.0 * x * math.pi)) * 2.0 / 3.0
    ret += (20.0 * math.sin(y * math.pi) + 40.0 * math.sin(y / 3.0 * math.pi)) * 2.0 / 3.0
    ret += (160.0 * math.sin(y / 12.0 * math.pi) + 320 * math.sin(y * math.pi / 30.0)) * 2.0 / 3.0
    return ret


def _gcj_tlon(x: float, y: float) -> float:
    ret = 300.0 + x + 2.0 * y + 0.1 * x * x + 0.1 * x * y + 0.1 * math.sqrt(abs(x))
    ret += (20.0 * math.sin(6.0 * x * math.pi) + 20.0 * math.sin(2.0 * x * math.pi)) * 2.0 / 3.0
    ret += (20.0 * math.sin(x * math.pi) + 40.0 * math.sin(x / 3.0 * math.pi)) * 2.0 / 3.0
    ret += (150.0 * math.sin(x / 12.0 * math.pi) + 300.0 * math.sin(x / 30.0 * math.pi)) * 2.0 / 3.0
    return ret


def wgs84_to_gcj02(lat: float, lon: float) -> tuple[float, float]:
    """WGS-84 -> GCJ-02（境外原样返回）。"""
    if _gcj_out_of_china(lat, lon):
        return lat, lon
    dlat = _gcj_tlat(lon - 105.0, lat - 35.0)
    dlon = _gcj_tlon(lon - 105.0, lat - 35.0)
    rad = lat / 180.0 * math.pi
    magic = 1 - _GCJ_EE * math.sin(rad) ** 2
    sqrtm = math.sqrt(magic)
    dlat = (dlat * 180.0) / ((_GCJ_A * (1 - _GCJ_EE)) / (magic * sqrtm) * math.pi)
    dlon = (dlon * 180.0) / (_GCJ_A / sqrtm * math.cos(rad) * math.pi)
    return lat + dlat, lon + dlon


def gcj02_to_wgs84(lat: float, lon: float) -> tuple[float, float]:
    """GCJ-02 -> WGS-84（迭代一次即可，误差 <2 米）。"""
    if _gcj_out_of_china(lat, lon):
        return lat, lon
    glat, glon = wgs84_to_gcj02(lat, lon)
    wlat, wlon = lat - (glat - lat), lon - (glon - lon)
    for _ in range(2):
        glat2, glon2 = wgs84_to_gcj02(wlat, wlon)
        wlat -= glat2 - lat
        wlon -= glon2 - lon
    return wlat, wlon


def _convert_latlon(body: dict) -> bool:
    """就地把 body 的 lat/lon 换成 WGS-84，返回是否有改动。"""
    try:
        lat, lon = float(body.get("lat")), float(body.get("lon"))
    except (TypeError, ValueError):
        return False
    if not (math.isfinite(lat) and math.isfinite(lon)):
        return False
    wlat, wlon = gcj02_to_wgs84(lat, lon)
    if abs(wlat - lat) < 1e-9 and abs(wlon - lon) < 1e-9:
        return False
    body["lat"] = f"{wlat:.6f}"
    body["lon"] = f"{wlon:.6f}"
    return True


def payload_to_wgs84(data):
    """把车况 payload 里的 lat/lon 换成 WGS-84（返回新对象，不改入参）。

    兼容两种形态：``{"data": "<json 字符串>"}`` 与 API 直接返回的扁平车况 dict。
    """
    if not isinstance(data, dict):
        return data
    raw = data.get("data")
    if isinstance(raw, str):
        try:
            body = json.loads(raw)
        except ValueError:
            return data
        if not isinstance(body, dict) or not _convert_latlon(body):
            return data
        out = dict(data)
        out["data"] = json.dumps(body, ensure_ascii=False, separators=(",", ":"))
        out["coords"] = "wgs84"
        return out
    body = dict(data)
    if not _convert_latlon(body):
        return data
    body["coords"] = "wgs84"
    return body


_PROVINCE_RE = re.compile(
    r"^(?:中国\s*)?(?:[\u4e00-\u9fa5]{2,8}?(?:省|自治区|特别行政区))"
)


def strip_province(address: str | None) -> str | None:
    """去掉地址开头的省级前缀，让地址从「xx市」开始。

    只处理「xx省 / xx自治区 / xx特别行政区」，直辖市（北京市等）与
    无法识别的格式原样返回。
    """
    if not address:
        return address
    text = str(address).strip()
    if not text:
        return text
    stripped = _PROVINCE_RE.sub("", text).strip()
    return stripped or text


