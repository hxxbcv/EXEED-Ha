# 星途 EXEED · Home Assistant 只读车况集成

<img src="icon.png" width="96" alt="星途 EXEED">


[![HACS Custom](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://github.com/hacs/integration)
[![Tests](https://github.com/hxxbcv/EXEED-Ha/actions/workflows/tests.yml/badge.svg)](https://github.com/hxxbcv/EXEED-Ha/actions/workflows/tests.yml)
[![License: PolyForm NC](https://img.shields.io/badge/license-PolyForm%20Noncommercial-blue)](LICENSE)

把星途（EXEED）车辆的电量、油量、续航、里程、胎压、门窗锁状态等**只读**数据接入 Home Assistant。

> 所有实体都带语义匹配的图标（开关量用 HA 原生 `device_class` 动态图标，多值/文本实体用 MDI 图标）。

> 本项目**只读**：不包含解锁、开空调、寻车、启动等任何写操作指令。

---

## ⚠️ 免责声明

- 本项目通过逆向分析**自己账号、自己车辆**的 App 网络通信实现，**非官方接口**。
- 云端接口随时可能变更、加密升级或被封禁，**不保证长期可用**。
- 使用本集成产生的任何后果（账号风险、数据错误、车辆状态误判等）由使用者自行承担。
- 请勿用于商业用途，请勿用于批量控制他人车辆。
- 建议仅用于**自己拥有的车辆**，并且只在只读场景使用。

---

## 这是什么 / 不是什么

| 是 | 不是 |
|---|---|
| 一个 HA 自定义集成（`custom_components/exeed`） | 官方 SDK |
| 只读车况实体：119 个（sensor/binary_sensor，113 个默认启用；6 个「旧口径」默认禁用）+ `车辆地址` / `地点名` 2 个 + 1 个 device_tracker，共 122 个 | 车控工具 |
| 云端轮询（Cloud Polling） | 本地 CAN/OBD 接入 |
| 需要一次性的 eApp token（约 30 天有效，过期需重新抓） | 无需配置的即插即用 |

---

## 特性

- 云端 **119 个字段** → **119 个车况实体**（其中 `慢充功率` 由 `acCurrent/acVoltage` 派生；113 个默认启用，6 个「旧口径」重复项默认禁用），另有 `车辆地址`、`地点名`（逆地理编码）与 `device_tracker`，共 122 个实体
- 语义未证实的枚举**不瞎翻译**：实体名带 `(待确认)`，原始值放 `raw_value` 属性
- `DataUpdateCoordinator` 统一轮询，所有实体共享一次请求
- **token 全生命周期管理**：`sdk_token`（12 天）自动刷新、eApp token 每 6 小时保活、到期前 7 天日志预警、失效触发 reauth
- 网络/服务异常按指数退避（60s→120s→…，封顶 1 小时；一次成功即恢复原间隔），token 失效才抛 `ConfigEntryAuthFailed`
- `diagnostics` 默认脱敏（token/VIN/坐标/签名一律打码）
- 零第三方依赖（只用 Home Assistant 自带的 `aiohttp`）

---

## 验证状态（诚实标注）

| 能力 | 状态 | 证据 |
|---|---|---|
| TSP 请求签名 | ✅ 已验证 | 11/11 真实抓包样本离线复算一致 |
| 车况读取（119 字段） | ✅ 已验证 | 线上实测 200，`tests/test_live.py` |
| `sdk_token` 自动刷新 | ✅ 已验证 | `sdk/refreshToken` 直接返回 NTSP token，无需手机 |
| 公告牌/配置类接口 | ✅ 已验证 | eApp 网关签名 26/26 |
| 短信验证码登录 | ⚠️ 未闭环 | 未找到星途的短信登录入口（EXEED 原生登录页调用路径未知） |
| 首次认证 | ⚠️ 需粘贴一次 eApp token | 见下文「获取 token」 |
| 枚举语义（充电状态、挡位、电池状态等） | ⚠️ 未证实 | 名字带 `(待确认)`，需要实车场景对照 |

**关于轮询会不会唤醒车辆**：不会。云端接口返回的是车辆**最后一次上报**的缓存数据（响应里 `time` 字段就是上次上报时间，`systemDatetime` 是服务端当前时间）。车辆自己按事件（行驶、充电、被唤醒）上报。实测：App 自己每 10 秒轮询，车辆 `online` 依然是 0，反证「轮询 ≠ 唤醒」。

---

## 安装

### 方式一：HACS（推荐）

1. HACS → 集成 → 右上角 ⋮ → 自定义存储库
2. 填入本仓库地址，类别选「集成」
3. 搜索「星途 EXEED」安装，重启 Home Assistant
4. 设置 → 设备与服务 → 添加集成 → 搜索「星途 EXEED」

### 方式二：手动

```bash
cp -r custom_components/exeed /path/to/homeassistant/config/custom_components/
# 重启 Home Assistant
```

要求 Home Assistant 2024.11 及以上。

---

## 配置：获取 eApp token

当前版本需要手动粘贴一次 eApp token（有效期约 **30 天**，以 JWT 里的 `exp` 为准）。

1. 打开手机 App「星途」并登录，确保能看到车况
2. 用抓包工具（如 Reqable、Charles、mitmproxy）抓 `https://eapp-gw.lionaitech.com` 的请求
3. 在任意请求头里找到 `Authorization: Bearer eyJ...`，复制 `eyJ` 开头的整串
4. 在 HA 集成配置里粘贴（**不需要带 `Bearer `**；带了会自动去掉）

关于 token 长什么样：

- 它是标准 JWT，形如 `eyJhbGciOi... .eyJhdWQiOi... .签名`，被两个 `.` 分成三段
- 你会看到 **`eyJ` 出现两次**（第一段是头部、第二段是载荷），这是正常的，不是复制重复
- 整串通常 1–2 KB，很长；复制完整即可
- 填错（漏字符、带 `Bearer`、带换行）都会返回 401

> 也可以用手机 App 的 `logcat` 或本地存档来取，但请注意：**token 等同于登录凭据，不要提交到任何仓库或聊天群**。

集成会校验 token → 拉取车辆列表 → 自动换取 `sdk_token` → 读取车况。

---

### 基础车况（18）

<details><summary>展开表格</summary>

| 实体 | 字段 | 类型 | 单位 |
|---|---|---|---|
| 剩余电量 | `electricitySurplus` | sensor | % |
| 剩余油量 | `oilSurplus` | sensor | % |
| 总里程 | `odometer` | sensor | km |
| 纯电续航 | `vcuElectricitymileage` | sensor | km |
| 燃油续航 | `vcuFuelMileage` | sensor | km |
| 车内温度 | `inCarTemperature` | sensor | °C |
| 左前胎压 | `leftFrontTyrekPa` | sensor | kPa |
| 右前胎压 | `rightFrontTyrekPa` | sensor | kPa |
| 左后胎压 | `leftRearTyrekPa` | sensor | kPa |
| 右后胎压 | `rightRearTyrekPa` | sensor | kPa |
| 充电状态 ⚠️ | `chargingFlag` | sensor | — |
| 车锁 | `doorLock` | binary | 已锁定 / 未锁定 |
| 左前门 | `frontLeftDoor` | binary | 开/关 |
| 右前门 | `frontRightDoor` | binary | 开/关 |
| 左后门 | `backLeftDoor` | binary | 开/关 |
| 右后门 | `backRightDoor` | binary | 开/关 |
| 后备箱 | `trunkDoor` | binary | 开/关 |
| 车辆数据时间 | `systemDatetime` | sensor | — |

</details>

### 车身与动力（16）

<details><summary>展开表格</summary>

| 实体 | 字段 | 类型 | 单位 |
|---|---|---|---|
| 左前车窗 | `frontLeftWindowState` | sensor | 原始值 |
| 右前车窗 | `frontRightWindowState` | sensor | 原始值 |
| 左后车窗 | `backLeftWindowState` | sensor | 原始值 |
| 右后车窗 | `backRightWindowState` | sensor | 原始值 |
| 挡位 | `gearState` | sensor | P/R/D |
| 车速 | `speedCar` | sensor | km/h |
| 电池状态 ⚠️ | `bmsState` | sensor | — |
| 充电枪 ⚠️ | `chargingGun` | binary | 开/关 |
| 充电口 | `chargingCoverState` | binary | 打开 / 关闭 |
| 空调 | `airState` | binary | 开 / 关（云端 0=开 1=关） |
| 发动机 ⚠️ | `engineState` | binary | 开/关 |
| 在线 | `online` | binary | 开/关 |
| 防盗状态 ⚠️ | `carAntiTheftState` | sensor | — |
| 前机舱盖 | `hood` | binary | 开/关 |
| 遮阳帘开度 ⚠️ | `sunshadeOpening` | sensor | % |
| 剩余充电时长 | `remainingCharge` | sensor | `x小时x分`（分钟来自云端） |

</details>

### 位置与能耗（7）

<details><summary>展开表格</summary>

| 实体 | 字段 | 类型 | 单位 |
|---|---|---|---|
| 纬度 | `lat` | sensor | — |
| 经度 | `lon` | sensor | — |
| 平均电耗 | `averageElectricity` | sensor | kWh/100km |
| 平均油耗 | `averageFuel` | sensor | L/100km |
| 总电压 ⚠️ | `totalVoltage` | sensor | V |
| 总电流 ⚠️ | `totalCurrent` | sensor | A |
| 主驾设定温度 | `lAreaTemp` | sensor | °C |

另有一个 `device_tracker` 实体（车辆位置，`source_type: gps`），其属性里也带 `地址`。

**车辆地址 / 地点名（逆地理编码）**：云端只给经纬度，官方 App 在手机上用高德 SDK 转成「xx小区」这类地点名。集成复刻了这一行为，暴露两个实体：

| 实体 | 内容 | 示例 |
| --- | --- | --- |
| `地点名` | 坐标所属的 AOI / 社区 / 最近 POI 名 | `示例小区` |
| `车辆地址` | 完整地址，**不带省份**，从「xx市」开始 | `示例市示例区示例路1号示例小区` |

地点名取不到时（例如车停在无 POI 的路边），`地点名` 会直接显示 `车辆地址` 的内容；两者都取不到才退回 `纬度, 经度` 文本。取值优先级：AOI（小区/园区）→ 社区 → 300 米内最近的 POI → 楼栋 → 道路门牌。

**填一个免费的高德 Key，地点名才准**（否则 OSM/Nominatim 在国内只能给到行政区划级）：

1. 打开 <https://lbs.amap.com/>，注册/登录后进「控制台 → 应用管理 → 我的应用」；
2. 「创建新应用」→ 添加 Key，**服务平台选「Web 服务」**（不要选 Android/iOS，那是给 App SDK 用的）；
3. 把生成的 Key 粘进「配置 → 高德 Web 服务 Key」；
4. 保存后下一次刷新数据时地址就会更新（坐标没变则沿用缓存，缓存有效期 7 天）；
5. 若高德返回 key 无效/配额用尽（`INVALID_USER_KEY`、`DAILY_QUERY_OVER_LIMIT` 等），集成会暂停调用高德 1 小时后再试，期间自动降级到 Nominatim / BigDataCloud；高德恢复后会自动重新尝试。

**坐标系**：云端原始 `lat/lon` 实测是 **GCJ-02**（v0.3.7 之前直接和 HA 的 WGS-84 zone 比对会偏 400–500 米）。高德只认 GCJ-02，所以逆地理编码直接用原始坐标请求、不做任何转换；只有给实体/地图用的坐标才转成 WGS-84（`payload_to_wgs84`，往返误差 <2 米）。

</details>

### 高级 / 内部字段（78，其中 6 个「旧口径」默认禁用）

<details><summary>展开表格</summary>

这些字段大多是多口径冗余、哨兵值（`65535`）、内部量或语义未证实的枚举。为方便逐项确认，v0.2.6 起全部默认启用；嫌刷屏可在实体设置里单独禁用。

#### 续航、能耗与里程（多口径原始值）（30）

| 实体 | 字段 | 类型 | 单位 |
|---|---|---|---|
| 交流充电电压 | `acVoltage` | sensor | V |
| 慢充功率 | `acPower` | sensor | kW（= 交流电流 × 交流电压 ÷ 1000） |
| 交流充电电流 | `acCurrent` | sensor | A |
| 充电后平均电耗 | `afterChargingAverageEnergy` | sensor | kWh/100km |
| 充电后行驶里程 | `afterChargingMileage` | sensor | km |
| 充电桩电压 ⚠️ | `chargingStationVoltage` | sensor | V |
| 充电桩电流 ⚠️ | `chargingStationCurrent` | sensor | A |
| 加油后平均能耗 | `afterAddOilAverageEnergy` | sensor | L/100km |
| 加油后行驶里程 | `afterAddOilMileage` | sensor | km |
| 平均油耗(增程) ⚠️ | `averageFuelRev` | sensor | L/100km |
| 平均油耗(增程,原始精度) ⚠️ | `averageFuelRevNew` | sensor | L/100km |
| 平均电耗(原始精度) ⚠️ | `averageElectricityNew` | sensor | kWh/100km |
| 燃油续航(旧口径，默认禁用) | `fuelMileage` | sensor | km |
| 燃油续航·CLTC(旧口径，默认禁用) | `fuelMileageCltc` | sensor | km |
| 燃油续航·CLTC | `vcuFuelMileageCltc` | sensor | km |
| 燃油续航·WLTC(旧口径，默认禁用) | `fuelMileageWltc` | sensor | km |
| 燃油续航·WLTC | `vcuFuelMileageWltc` | sensor | km |
| 燃油里程 ⚠️ | `oilOdometer` | sensor | km |
| 电池包绝缘电阻 ⚠️ | `batteryPackInsulation` | sensor | — |
| 纯电续航(旧口径，默认禁用) | `electricitymileage` | sensor | km |
| 纯电续航·CLTC | `vcuElectricitymileageCltc` | sensor | km |
| 纯电续航·CLTC(旧口径，默认禁用) | `electricitymileageCltc` | sensor | km |
| 纯电续航·WLTC | `vcuElectricitymileageWltc` | sensor | km |
| 纯电续航·WLTC(旧口径，默认禁用) | `electricitymileageWltc` | sensor | km |
| 综合续航 ⚠️ | `comprehensiveMileage` | sensor | km |
| 综合续航·CLTC ⚠️ | `comprehensiveMileageCltc` | sensor | km |
| 综合续航·WLTC ⚠️ | `comprehensiveMileageWltc` | sensor | km |
| 能量分配·低压 | `afterEnergyLowVoltageRate` | sensor | % |
| 能量分配·其他 | `afterEnergyOtherRate` | sensor | % |
| 能量分配·空调 | `afterEnergyThermalRate` | sensor | % |
| 能量分配·行驶 | `afterEnergyTravelRate` | sensor | % |

#### 胎压/胎温冗余（bar 与 kPa 双口径）（12）

| 实体 | 字段 | 类型 | 单位 |
|---|---|---|---|
| 右前胎压(bar) | `rFrontTyre` | sensor | bar |
| 右前胎压告警标记 | `rFrontTyreCall` | binary | 有问题 / 正常 |
| 右前胎温 | `rFrontTyreTemp` | sensor | °C |
| 右后胎压(bar) | `rRearTyre` | sensor | bar |
| 右后胎压告警标记 | `rRearTyreCall` | binary | 有问题 / 正常 |
| 右后胎温 | `rRearTyreTemp` | sensor | °C |
| 左前胎压(bar) | `lFrontTyre` | sensor | bar |
| 左前胎压告警标记 | `lFrontTyreCall` | binary | 有问题 / 正常 |
| 左前胎温 | `lFrontTyreTemp` | sensor | °C |
| 左后胎压(bar) | `lRearTyre` | sensor | bar |
| 左后胎压告警标记 | `lRearTyreCall` | binary | 有问题 / 正常 |
| 左后胎温 | `lRearTyreTemp` | sensor | °C |

#### 座椅、加热与车身内部状态（33）

| 实体 | 字段 | 类型 | 单位 |
|---|---|---|---|
| 上电计时状态 ⚠️ | `powerOnCountingStatus` | sensor | — |
| 中排座椅加热 | `mSeatHeatingState2` | sensor | 0=关闭，1/2/3=一/二/三档 |
| 中排座椅通风 | `mSeatVentilateState2` | sensor | 0=关闭，1/2/3=一/二/三档 |
| 主驾座椅加热 | `dSeatHeatingState` | sensor | 0=关闭，1/2/3=一/二/三档 |
| 主驾座椅通风 | `dSeatVentilateState` | sensor | 0=关闭，1/2/3=一/二/三档 |
| 前备箱 ⚠️ | `frontTrunkState` | binary | — |
| 前风挡加热 ⚠️ | `fWinHeatingState` | binary | — |
| 副驾座椅加热 | `pSeatHeatingState` | sensor | 0=关闭，1/2/3=一/二/三档 |
| 副驾座椅通风 | `pSeatVentilateState` | sensor | 0=关闭，1/2/3=一/二/三档 |
| 右后座椅加热 | `rSeatHeatingState2` | sensor | 0=关闭，1/2/3=一/二/三档 |
| 右后座椅通风 | `rSeatVentilateState2` | sensor | 0=关闭，1/2/3=一/二/三档 |
| 后备箱锁 ⚠️ | `trunkLock` | binary | — |
| 后视镜加热 ⚠️ | `rearviewMirrorHeatingState` | binary | — |
| 后风挡加热 ⚠️ | `rWinHeatingState` | binary | — |
| 哨兵模式 | `sentinelMode` | sensor | 原始值 |
| 尾翼状态 ⚠️ | `carSpoilerState` | sensor | — |
| 尾门动作状态 ⚠️ | `liftgateOperateState` | sensor | — |
| 左后座椅加热 | `lSeatHeatingState2` | sensor | 0=关闭，1/2/3=一/二/三档 |
| 左后座椅通风 | `lSeatVentilateState2` | sensor | 0=关闭，1/2/3=一/二/三档 |
| 手套箱 ⚠️ | `gloveBoxState` | binary | — |
| 指令执行时间 ⚠️ | `carExecuteTime` | sensor | — |
| 方向盘加热 | `steerWheelHeatLevel` | sensor | 一档/二档/三档/关闭（1/2/3/4） |
| 电量提醒标记 | `electricityCall` | binary | 有问题 / 正常 |
| 直流充电枪 ⚠️ | `chargingGunDc` | binary | — |
| 空气净化 ⚠️ | `airPur` | sensor | — |
| 车况类型标记 ⚠️ | `conditionTypeFlag` | sensor | — |
| 车架号 | `vin` | sensor | — |
| 车辆就绪ID ⚠️ | `carReadyId` | sensor | — |
| 车辆就绪状态 ⚠️ | `carReadyStatus` | sensor | — |
| 车辆最后上报时间 | `time` | sensor | — |
| 遮阳帘动作状态 ⚠️ | `sunshadeMoveState` | sensor | — |
| 高压系统状态 | `hVoltageState` | binary | 开 / 关 |

#### 状态标记与时间（3）

| 实体 | 字段 | 类型 | 单位 |
|---|---|---|---|
| 充电后平均车速 | `afterChargingAverageSpeed` | sensor | km/h |
| 加油后平均车速 | `afterAddOilAverageSpeed` | sensor | km/h |
| 平均能量损耗 ⚠️ | `avgEnergyLoss` | sensor | kWh/100km（云端未上报时为 0，属性 `reported=false`） |

---

</details>

## 工作原理

```
HA 集成
  │  ① eApp 请求（手机号账号体系）
  ├─► https://eapp-gw.lionaitech.com        签名: sha256(排序拼接 + &secretKey=KEY) → base64 upper
  │      /user/app/user/v1/sdk/refreshToken  {sdk_token, sdk_refresh_token}
  │
  │  ② 车况请求（NTSP/TSP 体系）
  └─► https://cloudrivechery.mychery.com
         /eAppData/vehicleRealtimeData/getVehicleConditionData
         签名: HMAC-SHA256(key=dtsp_app_secret, "appId=..&data=..&requestId=..&version=0100&secretKey=..&nonce=..&timestamp=..")
         headers: access_token(NTSP JWT) / userId / nonce / timestamp
```

详细协议（含字段含义、错误码、验证方法）见 [`docs/PROTOCOL.md`](docs/PROTOCOL.md)。

### Token 生命周期

```
eApp token（约 30 天）
   └─ 每 6 小时保活 / 到期前 7 天预警 / 失效 → reauth
        └─ sdk_token（12 天）—— 车况请求用
             └─ 到期前 1 小时自动刷新
```

**不需要手机在线**：`sdk_token` 是纯云端换取，集成运行期间手机可以关机。

---

## 数据更新与轮询

- 默认 **60 秒**，集成选项里可调（30–3600 秒）
- 云端返回缓存，**不会唤醒车辆**
- 想更省调用可设 300 秒；想要更实时可设 30 秒（不建议更快，对服务端不礼貌）
- 车辆真实数据刷新频率取决于车辆上报：行驶/充电时高频，静止长期停放时可能几小时才更新一次

---

## 隐私与安全

- 集成**不写入** token 到日志；`diagnostics.py` 对 token/VIN/经纬度/签名做脱敏
- 仓库内**不含**任何真实 VIN、手机号、坐标、token（测试用合成样本）
- 请勿在 Issue 里粘贴 token 或完整车况 JSON —— 里面有 VIN 和位置

---

## 已知限制

1. **首次认证未闭环**：短信验证码登录的入口还没找到，目前需要粘贴一次 eApp token（约 30 天有效，需定期更新）
2. **接口非官方**：云端升级后签名/端点可能失效
3. **枚举语义部分未证实**：如 `chargingFlag=3`、`gearState=10` 的真实含义需要实车对照
4. **仅验证过星纪元 ES 增程**（`exceed-star` 品牌 / `400253366666659811` appId）
5. 车辆深度休眠时数据可能长时间不更新（表现与官方 App 一致）

---

## 开发与测试

```bash
# 离线测试（签名复算 + 字段映射，无需 HA、不联网）
python3 tests/test_offline.py

# 在线测试（需要自己的账号，注意别把输出贴出来）
export EXEED_EAPP_TOKEN="eyJ..."
export EXEED_VIN="你的VIN"
python3 tests/test_live.py

# 用自己抓的 logcat 抓包验证签名实现
python3 tools/verify_capture.py capture.txt
```

`tests/fixtures/samples.json` 全部是**合成数据**，真实抓包样本不进入仓库。

### 目录结构

```
.
├── custom_components/exeed/
│   ├── __init__.py        # 配置入口、设备信息、平台转发
│   ├── api.py             # eApp/TSP 签名、token 刷新、车况请求
│   ├── auth.py            # token 台账、保活、过期预警
│   ├── config_flow.py     # 配置/选项/reauth
│   ├── const.py           # 端点与 App 级常量
│   ├── coordinator.py     # DataUpdateCoordinator
│   ├── mapping.py         # 119 个实体定义（含 1 个派生、6 个旧口径默认禁用）
│   ├── entity.py          # 实体基类
│   ├── sensor.py / binary_sensor.py / device_tracker.py
│   └── diagnostics.py     # 脱敏诊断
├── docs/PROTOCOL.md       # 协议与验证说明
├── tests/
└── tools/verify_capture.py
```

---

## 常见问题

**Q：eApp token 会过期吗？**
约 30 天（实测 `exp` 距签发约 25–30 天）。集成每 6 小时调用一次续期接口，并在到期前 7 天写日志提醒；失效后在集成页面重新认证即可。

**Q：数据一直不更新？**
看实体「车辆数据时间」——它表示车辆**最后一次上报**的时间，而「systemDatetime」是服务端当前时间。车辆休眠或离线时数据不会变，这与官方 App 表现一致；轮询只读云端缓存，**不会唤醒车辆**。

**Q：响应里有 119 个字段，实体也是 119 个吗？**
不是，是 122 个实体。云端 119 个字段对应 `mapping.ENTITIES` 里的 119 个实体定义（其中 `慢充功率` 由 `acCurrent`/`acVoltage` 计算得出，其余 118 个是按字段名一一对应；`steeringWheelState` 已并入「方向盘加热」，不再单独建实体），再加 `车辆地址`、`地点名` 两个派生实体和 1 个 `device_tracker`，共 122 个。其中 6 个「旧口径」续航实体默认禁用。多口径冗余（CLTC/WLTC 双续航、bar 与 kPa 双胎压）、哨兵值（65535）、内部量和行程统计也在其中；嫌实体列表长，可在实体设置里逐个禁用。

**Q：会不会让车机耗电或导致账号异常？**
不会。取的是云端缓存，不唤醒车辆；默认 60 秒一次，可在集成选项里调（最小 30 秒）。

**Q：粘贴 token 要不要带 `Bearer `？**
不用。集成会自动补上 `Authorization: Bearer <token>`；你粘贴 `Bearer eyJ...` 也可以，代码会先剥掉前缀再发。但不要粘成 `Bearer Bearer eyJ...`，那样会被服务端判 401。顺带说明：token 里 `eyJ` 出现两次是 JWT 的头部和载荷，属正常。

**Q：车辆位置为什么显示「离家」而不是地址？**
`device_tracker` 的 state 是 HA 按 zone 计算的结果（在家 / 离家 / 某个区域名），这是 HA 的通用行为。具体地点看 `地点名` 实体（如「xx小区」），完整地址看 `车辆地址` 实体或 `device_tracker` 的 `地址` 属性；`纬度`/`经度` 两个数值实体和地图卡片上的车辆标记也都在。
逆地理编码失败时会退回「纬度, 经度」形式的坐标文本，不影响其它实体；云端未定位（空值或 `0,0`）时位置实体与地址会显示未知，不会停在旧位置或出现在几内亚湾。

**Q：为什么必须手动填一次 token？**
星途账号的登录接口在 App 运行时动态拼接，静态分析拿不到；目前只能从自己的 App 抓一次 token（有效期约 30 天，过期需再抓一次）。后续若补上短信登录，就不需要这一步了。

---

## License

本项目采用 [PolyForm Noncommercial License 1.0.0](LICENSE)：**允许个人使用、研究、修改和再分发，禁止任何商业用途。**

- ✅ 自己家用、改代码、分享给朋友、写文章/拍视频
- ✅ 非营利组织、教育机构、公共研究机构使用
- ❌ 打包进商业产品、做成收费服务、或以任何形式售卖
- 商业授权请联系作者

