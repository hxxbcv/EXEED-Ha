# Changelog

## v0.4.1
- **修复孤儿实体没有被清理**：HA 的实体注册表以 `(domain, platform, unique_id)` 为唯一键，实体从 `sensor` 改成 `binary_sensor` 时旧条目不会被替换、而是与新条目并存（表现为实体数 131 而不是 122）。清理逻辑现在同时比对 `unique_id` 和平台：定义里已删除的、或平台与当前定义不符的条目都会自动移除
- 清理函数改为返回删除数量并打印每个被删实体及原因（`(已从定义移除)` / `(平台变更 sensor→binary_sensor)`），便于日志排查
- 判定逻辑抽成 `mapping.expected_domains()` / `mapping.orphan_reason()` 两个纯函数，离线测试新增 8 条断言

## v0.3.0
- 挡位枚举确认：`10=P`、`11=R`、`13=D`（其它值原样显示）
- 新增「车辆地址精度」选项：完整地址 / 到区县 / 到城市，可控制 `车辆地址` 显示的长短
- 文档与代码注释里的个人位置信息（省市区、小区、经纬度）全部改为占位符

## v0.2.9
- 回退 v0.2.8 的「手动刷新」模式：轮询不会唤醒车辆，恢复定时轮询（默认 60 秒，可在选项调整）
- 新增 `车辆地址`：把云端返回的经纬度逆地理编码成中文地址，`device_tracker` 属性里也带 `地址`；支持在选项里填高德 Web 服务 Key（不填则用 OSM 等公共服务兜底）
- 修复 `车内温度` 实体图标（`mdi:thermometer-car` 不是有效图标，改为 `mdi:thermometer-auto`）
- `车辆坐标` 实体更名为 `车辆地址`，原坐标值作为 `latitude`/`longitude` 属性保留

## v0.2.7
- 迁移：旧安装里 `disabled_by=INTEGRATION` 的实体（原 78 个高级字段）会自动重新启用一次；用户手动禁用的（`disabled_by=USER`）不受影响

## v0.2.6
- 加入官方 App 图标：`brand/icon.png`、`brand/logo.png` 及深色变体（取自官方 APK 的启动图标）
- 119 个实体全部默认启用（原 78 个高级字段默认禁用），方便逐项确认；不想看可在实体设置里禁用
- 新增 `sensor.车辆坐标`：直接显示云端返回的经纬度（device_tracker 的 state 只显示在家/离家，这是 HA 的区域判定）
- device_tracker 补充 `位置` 属性与定位精度

## v0.2.5
- 修复「实体全部不可用 / 集成不再提供此实体」：`_attr_extra_state_attributes` 在 HA 2026.x 只有类型注解、无默认值，未赋值时访问抛 `AttributeError` 导致实体添加失败；改用自有属性字典 + `getattr` 兜底
- 修复「车辆数据时间」实体：云端返回的是不带时区的本地时间，HA timestamp 实体要求带时区，现按 HA 配置时区补全
- `available` / `native_value` 增加异常兜底，单个字段异常不再连累整批实体
- device_tracker 改为 `CoordinatorEntity` 子类并返回 `SourceType.GPS`

## v0.2.4
- 仓库发布自动化：push tag 时自动生成 GitHub Release（HACS 据此显示版本号）
- 新增 CHANGELOG

## v0.2.3
- 诊断信息增强：新增 `coordinator`（`last_update_success` / `last_exception` / 刷新间隔 / token 到期时间）与 `entities`（总数、启用数、前 12 个状态）两段
- 加载成功时输出 INFO 日志（字段数 + 已加载平台），便于排查「实体不出数」
- 新增本次 tag 的自动 Release 流程

## v0.2.2
- 修复：粘贴带 `Bearer ` 前缀的 token 会被拼成 `Bearer Bearer` 导致 401；现在自动归一化
- 文档：说明 JWT 结构（`eyJ` 出现两次是头部+载荷，属正常）

## v0.2.1
- `manifest.json` 指向真实仓库地址，补充 `issue_tracker`
- README 增加 HACS / Actions / License 徽章

## v0.2.0
- 119 个车况字段全部暴露为实体：41 个默认启用，78 个高级字段默认禁用
- 65535 等哨兵值识别为「未知」
- 修复 timestamp 类实体误读 `systemDatetime` 的问题

## v0.1.0
- 首个可用版本：eApp token + 直连 TSP 读取车况（只读）
- 两套签名（eApp SHA-256 / TSP HMAC-SHA256）实现与离线测试
