# Changelog

本文件从 v0.4.2 起补齐历史记录（此前只写到 v0.3.0，中间版本按 git 提交补写）。

## v0.4.6
- **修复 `sdk_token` 刷新后不回写**：`api.py` 刷新成功置 `token_changed`，coordinator 每轮成功后把新的 `sdk_token`/`user_id` 写回 `entry.data`（不触发 reload）。此前只存内存，HA 重启后又拿旧 token 白调一次 `sdk/refreshToken`
- **修复坐标异常值**：`payload_to_wgs84` 遇到 `inf`/`nan` 不再标记 `coords="wgs84"`；`mapping.valid_coords()` 统一把 `(0,0)`、空值、越界、非有限数视为未定位
- **device_tracker 与地址实体不再落在 (0,0)**：`latitude`/`longitude` 对无效坐标返回 None，`车辆地址`/`地点名` 回退坐标同样过滤；`coordinator._async_update_address` 在坐标缺失/无效时清空旧地址与地点名，并重置 `_address_key`
- **geocode 熔断与缓存**：高德返回 `INVALID_USER_KEY`/`DAILY_QUERY_OVER_LIMIT` 等 key 级错误后冷却 3600 秒（`_amap_in_cooldown`）；缓存值带 `source`/`ts`，降级来源（Nominatim/BigDataCloud）的缓存超过 1 天后即使已配高德 key 也会重新尝试高德；缓存 TTL 7 天；Nominatim 请求至少间隔 1 秒、UA 更新为 `exeed-ha/0.4.6 (+仓库链接)`
- **`entity.py` / `device_tracker.py` 性能与图标清理**：解析后的 payload 按 `coordinator.data` 对象身份缓存（坐标不变时复用），避免每轮对 100+ 实体反复 `json.loads`；移除从未使用的 `icon_on`/`icon_off` 动态图标逻辑；新增 `coordinator_ok` 供子类安全判断协调器状态，避免 `super().available` 经 MRO 绕回自身
- **`config_flow`**：网络异常 catch 增加 `OSError`（含 `ssl.SSLError`），归为 `cannot_connect`
- **`车辆地址`/`地点名` 属性**：`latitude`/`longitude` 属性同样经过 `valid_coords`，无效坐标输出 null；`coordinator._persist_tokens` 失败日志提升为 warning 并显式带 `minor_version=2`
- **`__init__.py`**：`disabled_by==INTEGRATION` 的实体重新启用也受 `MIGRATION_KEY` 保护（只在首次迁移执行），今后新增的默认禁用实体不会被每次启动复活
- **mapping 小修**：码值匹配前 `strip()` 前后空格；`duration` 负分钟返回 None；`invalid_zero` 实体正常值时也输出 `reported=true`
- 离线测试新增 `test_v046_fixes`（valid_coords、inf 坐标、trim、负分钟、reported、OSError、迁移标记、地址清空、token 回写、高德熔断、降级缓存、Nominatim UA）

## v0.4.5
- **修复坐标系二次转换**：`geocode` 的 `_amap_with_coord_guess` 曾在首次请求拿不到 POI/社区名时，把原始坐标当成 WGS-84 再做 `wgs84_to_gcj02` 重试一次（云端原始坐标实测本来就是 GCJ-02，相当于再偏约 500 米）。现删除该重试，逆地理编码一律用原始 GCJ-02 坐标请求高德；README/PROTOCOL 同步说明「云端 GCJ-02 → 高德直接用；写入 HA 的坐标才转 WGS-84」
- **`config_flow` 改用 `async_update_reload_and_abort(entry, data_updates=new_data)`**（HA 2024.11+ 合并语义，2026.12.0 实测可用），不再用整体替换的 `data=`；`hacs.json` 最低 HA 版本同步提升到 **2024.11.0**（README 同步）；配置表单 catch `(aiohttp.ClientError, TimeoutError)`，超时不再让流程抛「Unknown error」；reauth 时找不到原配置条目直接 `abort(reason="reauth_failed")`，不再落回「新建条目」
- **设置流程顺序调整**：`_async_migrate_registry` 与 `_async_cleanup_orphans` 移到 `async_forward_entry_setups` 之前，避免平台变更后旧平台实体占着 entity_id 导致新实体产生 `_2` 后缀或旧 state 残留；迁移的 legacy 集合提到循环外
- **设备名不再带 VIN 后 6 位**：`DeviceInfo.name` 由 `星途 {vin[-6:]}` 改为 `星纪元 ES`（设备注册表/界面不再出现 VIN 片段）
- **`device_tracker.available` 纳入 `super().available`**：轮询失败时位置实体与其它实体一起显示不可用，不再持续报旧坐标（旧「在家」）；属性保留中文键并新增英文别名 `address` / `place` / `location`
- **`mapping` 哨兵与数值健壮性**：65535 判定改为数值化比较（覆盖 `"65535.000"`、数值 65535.0 等）；`acPower` 派生过滤 `acCurrent`/`acVoltage` 的 65535 哨兵（之前会算出约 429 万 kW）；`on_values`/`options` 匹配先把码值归一化（`_code_key`：JSON 数值 `2`/`2.0` 与字符串 `"2"` 等价）；`inf`/`nan` 不再触发 `OverflowError`，NaN 值返回 None
- **网络异常指数退避**：`coordinator` 失败后 `update_interval = 基础间隔 × 2^failures`，封顶 `MAX_RETRY_INTERVAL = 3600` 秒，一次成功即恢复基础间隔（基础间隔不小于 `MIN_UPDATE_INTERVAL`）；eApp token 到期前 7 天起每天只在 `days_left` 变化时写一次 warning（之前只在加载时判断一次）
- **坐标变化但逆地理编码失败时清空旧地址**：不再继续显示上一次位置的 `车辆地址` / `地点名`
- **诊断 `last_exception` 只输出异常类型 + 分类码**（如 `UpdateFailed (update)`），不再输出可能带 URL/账号文案的原始 message；`SENSITIVE_ENTITY_KEYS` 改为子串匹配，覆盖 future 后缀
- **英文翻译补齐**：`translations/en.json` 全部译为英文并补齐 `reauth_successful` / `reauth_failed`；`strings.json` / `zh-Hans.json` 同步新增 `abort.reauth_failed`
- **`geocode` 缓存**：缓存键加入高德 key 摘要（sha256 前 12 位），避免换 key 后命中旧结果；容量上限 256，满则清空
- **`tests/test_live.py` 不再打印 `userId` / `ntspUserId`**
- 离线测试新增：哨兵数值化/`acPower` 哨兵/NaN/inf/数值型码值、退避（翻倍/封顶/恢复）、认证错误重试一次并成功、连续认证失败 `ConfigEntryAuthFailed`、坐标变化且逆地理编码失败清空旧地址、`geocode` 无二次转换重试、设备名与清理顺序、`config_flow` 的 `data_updates` 断言、三份翻译键、README 数字一致性
- README 数字订正：119 个实体定义（113 启用 + 6 禁用，其中 25 个 binary）+ `车辆地址`/`地点名` + `device_tracker` = 122；高级/内部字段 78 个；删除过时的「120 个（114 启用）」表述
- PROTOCOL.md：TSP 签名摘要与 §3 精确 preimage 顺序统一；补充 `sdk_token` 刷新失败退避、坐标系说明

## v0.4.4
- **修复诊断信息脱敏遗漏 `user_id`**：`REDACT_KEYS` 里写的是 `userId`，实际条目键是 `user_id`，且 `_redact()` 用 `k.lower()` 比对，导致 `user_id` 明文出现在诊断输出里。现统一小写，并补上 `user_id` / `userid`
- **修复 token 过期后的重新认证（reauth）走不通**：reauth 流程之前复用首次配置步骤，成功后被 `_abort_if_unique_id_configured()` 判定「该车辆已配置」而中止，原条目凭据不会被替换。现在 reauth 走 `async_update_reload_and_abort` 更新原条目的 `eapp_token` / `sdk_token` / `user_id`；若新 token 对应的车辆与原条目不一致，提示新的错误 `wrong_vehicle`
- **修复保活调用可能拖垮整轮轮询**：`auth.keepalive` 之前只捕获 `ExeedError`，网络异常会穿透 `_async_update_data` 导致取数成功后仍整轮失败；现在是 best effort，吞掉所有异常。同时注明 `renewalToken` 能否延长 eApp token 未经验证，并把文档里「eApp token 有效期约 2 年」更正为实测约 30 天
- **API 层错误归一化**：`eapp_call` / `async_fetch_status` 检查 HTTP 状态码（>=400 抛 `ExeedApiError`），响应非 JSON 也包装成 `ExeedApiError`；coordinator 捕获 `aiohttp.ClientError` / `TimeoutError` 转 `UpdateFailed` 并计入 `failures`，不再在 HA 日志里打整段 traceback
- **诊断信息补脱敏高德 `amap_key`**：`entry.options` 里的高德 Key 之前会明文出现在诊断输出里；同时对含 VIN / 经纬度 / 地址的实体不再输出 state 值（仅输出 `**redacted**`）
- **HTTP 401/403 归类为认证错误**：`eapp_call` 与 `async_fetch_status` 遇 HTTP 401/403 抛 `ExeedAuthError`（触发 reauth 链路），其余 >=400 才是 `ExeedApiError`；TSP 状态字段 `data` 非法 JSON 也归一化为 `ExeedApiError`
- **配置页错误提示分开**：认证失败显示 `error.auth`（「token 无效或已过期」），HTTP 5xx / 网络异常显示 `cannot_connect`；未用 import 清理
- **重新认证兼容 HA 2024.6–2024.10**：改用 `self.context["entry_id"]` + `async_get_entry` 取原条目（不使用 2024.11 才有的 `_get_reauth_entry`）；v0.4.5 起改用 `data_updates=` 合并语义并把 `hacs.json` 最低版本提升到 2024.11.0（2024.6–2024.10 上 reauth 的 `data_updates=` 会 TypeError）
- **多车账号重新认证按 VIN 匹配**：不再只取 `vehicles[0]` 比对，改为在车辆列表中按原条目的 VIN 查找，避免列表顺序变化误报 `wrong_vehicle`
- 离线测试新增 API 异常归一化（含 401/403 认证分类、非 JSON / 非 dict / 非法状态字段）断言，并补齐诊断脱敏、coordinator 网络错误、keepalive 吞异常、reauth VIN 匹配等断言
- 实体配置保持 v0.4.3 不变（此前计划的「回退到 v0.3.9」已取消）

## v0.4.3
- **图标改为按用户指定固定使用**（覆盖 `device_class` 动态图标）：充电口、四个车门、四个车窗、手套箱 `mdi:car-door`；发动机 `mdi:engine`；前备箱、前机舱盖 `mdi:car`；后备箱 `mdi:car-back`；空调 `mdi:air-conditioner`；充电枪（交流/直流）`mdi:ev-plug-ccs2`；高压系统状态 `mdi:flash`。v0.4.2 的「binary 一律用 device_class 图标」策略撤销，优先级恢复为显式 `icon` > `device_class`
- 说明：MDI 里没有 `mdi:ev-plug-ccs` 这个图标（只有 `ev-plug-ccs1` / `ev-plug-ccs2` / `ev-plug-chademo` / `ev-plug-tesla` / `ev-plug-type1` / `ev-plug-type2`），充电枪取 `ev-plug-ccs2`
- **修复「平均能量损耗」一直不可用**：该字段云端未上算时报 `65535`（哨兵值），此前一律按无效处理导致实体永远不可用。现在该实体对哨兵值显示 `0`，属性里保留 `raw_value=65535`、`reported=false` 标明是云端未上报而非真实 0；其余实体的哨兵值仍按未知处理
- 离线测试新增：18 个指定图标逐一校验、平均能量损耗 65535→0 且 `reported=false`、其余实体哨兵值仍为未知

## v0.4.2
- **修复车锁显示反了**：HA 的 `binary_sensor` `lock` 类语义是 **on=未锁定、off=已锁定**，之前按「on=已锁定」映射，导致车真锁着却显示「未锁定」。现改为云端 `1`（解锁）→ `on`、`0`（上锁）→ `off`；后备箱锁同口径
- 充电口 `device_class` 由 `plug` 改为 `opening`（显示「打开 / 关闭」），并按状态切换 `mdi:ev-plug-ccs2` / `mdi:power-plug-off` 两个图标
- **修复所有 binary 实体图标都是车门**：`ExeedBinarySensor.icon` 里有个兜底 `mdi:car-door`，把 `device_class` 的动态图标全盖掉了。现在 binary 一律交给 `device_class`（车门 `door-closed/door-open`、充电枪 `power-plug-off/power-plug`、胎压告警 `check-circle/alert-circle`、加热 `thermometer/fire`、在线 `close-network-outline/check-network-outline` 等），并删掉 mapping 里 22 个 binary 上写死的图标
- 图标改为统一在 `ExeedEntity` 里决定优先级：`icon_on`/`icon_off`（随状态） > mapping 显式 `icon` > `device_class` 内置图标；此前 `mapping.py` 里的 `icon` 字段其实从未被读取，sensor 平台用的是另一份写死的字典
- 删除 `sensor.py` 里重复的图标字典，`binary_sensor.py` 里重复的图标属性，图标只在 mapping 一处维护
- 离线测试新增：车锁双向语义、充电口 `opening`、119 实体图标来源全覆盖、binary 不得写死图标

## v0.4.1
- **修复孤儿实体没被清理**：HA 实体注册表以 `(domain, platform, unique_id)` 为唯一键，实体从 `sensor` 改成 `binary_sensor` 时旧条目不会替换而是并存（表现为实体数 131 而不是 122）。清理逻辑现在同时比对 unique_id 与平台，平台不符的旧副本会被删除
- 清理结果写入日志（每个被删实体附带原因：`已从定义移除` / `平台变更 sensor→binary_sensor`）
- 判定逻辑抽成纯函数 `mapping.expected_domains()` / `mapping.orphan_reason()`，离线测试 8 条断言

## v0.4.0
- 开关量实体改为 `binary_sensor` + `device_class`，直接使用 HA 内置的开关图标：车锁 `lock`、空调 `power`、充电枪/充电口 `plug`、高压系统 `power`、在线 `connectivity`、四门 `door`、后备箱/前备箱/手套箱/前机舱盖 `opening`、后备箱锁 `lock`、发动机 `running`、前/后风挡与后视镜加热 `heat`、电量提醒与四个胎压告警 `problem`（0=正常）
- 防盗状态、车辆就绪状态语义未确认，继续显示原始值
- 119 个实体补齐图标来源
- 新增孤儿实体自动清理：每次加载时删除本条目下已不存在于当前定义的实体

## v0.3.9
- 确认车锁、高压系统、座椅加热/通风、空调的云端取值语义：`doorLock` 0=上锁 1=解锁、`hVoltageState` 0=断开 1=接通、座椅 0=关闭 1/2/3=一/二/三档、`airState` 云端 0=开启 1=关闭（与实际相反）
- 车窗、哨兵模式、尾翼、尾门/遮阳帘动作状态不再猜测，一律显示云端原始值
- 主驾设定温度确认

## v0.3.8
- 修复坐标系转换在扁平 payload 形态下没有生效：`payload_to_wgs84()` 现在同时兼容 `{"data": "<json 字符串>"}` 与扁平日志两种响应形态，`device_tracker` 终于能正确显示「在家」

## v0.3.7
- 云端经纬度是 GCJ-02、HA 的 zone 用 WGS-84，固定差 400–500 米（实测原始 571 米、转换后 131 米）。取数后统一转换为 WGS-84（`gcj02_to_wgs84()`，迭代两次，往返误差 <2 米）；逆地理编码仍用原始坐标，避免多耗配额
- 全历史清理文档/测试里的真实小区名、街道与经纬度

## v0.3.6
- 仓库迁到 `hxxbcv/EXEED-Ha`，同步 manifest 与 README badge；删除「source-available」措辞

## v0.3.5
- **修复 18 个 binary 实体全部显示「未知」**：`ExeedBinarySensor` 缺 `is_on`（HA 只看 `is_on`，不看 `native_value`）
- README 实体表折叠，减少滚动

## v0.3.4
- 方向盘加热合并为一个档位实体（`steerWheelHeatLevel`：1/2/3=一/二/三档，4=关闭），删除语义不明的 `steeringWheelState` 开关，并清理旧实体
- 删除所有未确认字段的猜测枚举（10 个座椅、尾翼、尾门动作、遮阳帘动作、空气净化、车辆就绪、高压状态、哨兵模式），改显原始值
- 实体数 123 → 122

## v0.3.3
- 充电口改回文本 sensor（`0=关闭`、`1=打开`），避免 v0.3.2 短暂的 binary 版本造成新旧实体并存
- 剩余充电时长只做「x 小时 x 分」格式化，不再猜测「已充满/未在充电」

## v0.3.2
- 批量确认真实语义：充电后平均能耗/速度/里程、加油后三项、空调电流/电压、能量分配四项、平均电耗/油耗、VCU 四档续航、四轮胎压与胎温
- 新增 `慢充功率`（`acCurrent × acVoltage / 1000`，未充电为 0）
- 6 个与 VCU 通道重复的旧口径续航实体默认禁用
- 迁移改用 `homeassistant.helpers.storage.Store` 持久化标记，避免反复覆盖用户设置

## v0.3.1
- 新增 `地点名` 实体（高德 AOI/POI，取值链 小区 → 街区 → 最近 POI(≤300 米) → 楼栋），`车辆地址` 去掉省级前缀从「xx 市」开始
- 删除「地址精度」选项

## v0.3.0
- 挡位确认：`10=P`、`11=R`、`13=D`（其它值原样显示）
- 新增「车辆地址精度」选项：完整地址 / 到区县 / 到城市
- 文档与代码注释里的个人位置信息（省市区、小区、经纬度）全部改为占位符

## v0.2.9
- 回退 v0.2.8 的「手动刷新」模式：轮询不会唤醒车辆，恢复定时轮询（默认 60 秒，可在选项调整）
- 新增 `车辆地址`：把云端返回的经纬度逆地理编码成中文地址，`device_tracker` 属性里也带 `地址`；支持在选项里填高德 Web 服务 Key（不填则用 OSM 等公共服务兜底）
- 修复 `车内温度` 实体图标（`mdi:thermometer-car` 不是有效图标，改为 `mdi:thermometer-auto`）
- `车辆坐标` 实体更名为 `车辆地址`，原坐标值作为 `latitude`/`longitude` 属性保留

## v0.2.8
- 增加「手动刷新」模式（按钮 + `exeed.refresh` 服务），并把文档改成「取数会唤醒车辆」——**该结论是错的**，v0.3.0 前已整体回退

## v0.2.7
- 迁移：旧安装里 `disabled_by=INTEGRATION` 的实体（原 78 个高级字段）会自动重新启用一次；用户手动禁用的（`disabled_by=USER`）不受影响

## v0.2.6
- 加入官方 App 图标：`brand/icon.png`、`brand/logo.png` 及深色变体（取自官方 APK 的启动图标）
- 119 个实体全部默认启用（原 78 个高级字段默认禁用），方便逐项确认；不想看可在实体设置里禁用
- 新增 `车辆坐标` sensor：直接显示云端返回的经纬度（device_tracker 的 state 只显示在家/离家，这是 HA 的区域判定）

## v0.2.5
- **修复实体全部添加失败**：HA 2026.x 的 `Entity._attr_extra_state_attributes` 只有类型注解、没有类级默认值，访问即抛 `AttributeError`，导致实体不给注册
- timestamp 实体补齐时区（按 `hass.config.time_zone`），否则前端显示异常
- `TrackerEntity` 改为从规范模块导入

## v0.2.4
- 增加 GitHub Actions：打 tag 自动创建 Release（HACS 读 Release 而不是 tag，之前版本号显示为 commit hash）

## v0.2.3
- 诊断信息增强：附带 coordinator 状态、实体状态与原始字段；加载时打印字段数与平台

## v0.2.2
- **修复粘贴 token 失败**：自动去掉 `Bearer ` 前缀与首尾空白/引号（实测服务端只接受一次 Bearer，裸 token 会 401）
- 文档补充 JWT 结构说明（`eyJ` 出现两次是 header + payload，正常）

## v0.2.1
- manifest 指向真实仓库、补 `issue_tracker`，README 加 HACS / Actions / License 徽章

## v0.2.0
- 119 个云端字段全部做成实体（其中 78 个高级/内部字段默认禁用），离线测试覆盖全部字段与哨兵值 `65535`

## v0.1.0
- 首个公开版本：纯云端只读接入，两套签名（eApp 网关 SHA256、TSP 车况 HMAC-SHA256）复算通过，油量/电量/里程/门窗/胎压等基础实体
- 许可证采用 PolyForm Noncommercial 1.0.0（禁止商用）
