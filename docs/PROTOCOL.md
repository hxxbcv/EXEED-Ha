# 协议说明（内部实现参考）

本文记录集成依赖的两套云端协议、签名算法与验证方法。所有常量见
`custom_components/exeed/const.py`。

> ⚠️ 非官方协议，随时可能变更。仅用于自己车辆的只读场景。

---

## 1. 两套体系

| 体系 | 主机 | 用途 | 签名 |
|---|---|---|---|
| eApp | `https://eapp-gw.lionaitech.com` | 账号、车辆列表、车辆详情、换取 NTSP token | `sha256(排序拼接 + secretKey)` |
| TSP/NTSP | `https://cloudrivechery.mychery.com` | 车况实时数据 | `HMAC-SHA256(secret, appId&data&requestId&version&secretKey&nonce&timestamp)` |

App 里 eApp 签名由 `AppSignTool` 完成，TSP 签名由数字化 SDK 的
`DTSPHttpParamBuilder` 完成；两者拼串规则同源（key 按字典序、`k=v&`），
但哈希方式与附加参数不同。

---

## 2. eApp 签名

```
params = {apiCode, appId, randomstr, timestamp, transationid, ...}
s = "&".join(f"{k}={v}" for k in sorted(params));  s += "&secretKey=" + EAPP_SECRET
sign = base64(sha256(s.encode())).decode().upper()
```

请求体：

```json
{
  "randomstr": "32 位随机",
  "apiCode": "/user/app/user/v1/veh/list",
  "appId": "202366703028179524",
  "sign": "...",
  "transationid": "appId + 时间戳 + 随机",
  "body": "{}",
  "timestamp": "毫秒时间戳"
}
```

请求头：

```
Authorization: Bearer <eapp_token>
terminal-type: android
enterpriseIdentity: 1
source: EXEED
app-version: 2.1.1
```

---

## 3. TSP 车况请求

```
POST https://cloudrivechery.mychery.com/eAppData/vehicleRealtimeData/getVehicleConditionData
```

请求头：

```
Content-Type: application/json; charset=UTF8
timestamp: <毫秒时间戳>
nonce: <32 位随机>
userId: <账号 userId>
access_token: <NTSP JWT>
```

请求体（`data` 是**字符串化**的 JSON，因此引号需转义）：

```json
{"appId":"400253366666659811","data":"{\"vin\":\"<VIN>\"}","requestId":"<32 位随机>","version":"0100","sign":"..."}
```

### 签名算法（已用 11/11 真实请求验证）

```python
preimage = (
    f"appId={TSP_APPID}"
    f"&data={data_json}"          # 注意：是 body 里的 data 字符串，含转义引号
    f"&requestId={request_id}"
    f"&version=0100"
    f"&secretKey={TSP_SECRET}"
    f"&nonce={nonce}"
    f"&timestamp={timestamp}"
)
sign = base64.b64encode(hmac.new(TSP_SECRET.encode(), preimage.encode(), hashlib.sha256).digest()).decode().upper()
```

要点：

- 参与签名的就是 **body 里的 key/value + 两个头**，`userId` 与 `access_token` **不参与**
- 全部小写 `appId`/`data`/`requestId`/`version`/`secretKey`，字典序正好是这个顺序
- 结果必须 `upper()`，Base64 大小写敏感

### 错误码（实测）

| 返回 | 含义 |
|---|---|
| `1000 加签参数 sign 失败` | 签名不对（最常见：少 nonce/timestamp、大小写、data 转义不一致） |
| `999 access_token 无效或已过期` | 缺少/错误的 `access_token` 头（注意不是 `Authorization`） |
| `1010 请求超时…超过 50S` | `timestamp` 比服务器时间早 **50 秒以上** → 校准时钟 |
| `1015 请求时间间隔超过 10min` | `timestamp` 比服务器时间超前 **600 秒以上** |
| `908 timestamp 参数无效` | 缺少 `timestamp` 头 |

**不存在 50 秒最小轮询间隔**：连续 2 秒发 3 次都正常，限制只在时间戳新鲜度。

---

## 4. Token 链路

```
eApp token (JWT, 实测约 30 天)
  └─ POST /user/app/user/v1/sdk/refreshToken  body {}
        → { sdk_token: NTSP JWT(约 12 天), sdk_refresh_token: (约 2 年，未实测), telephone, userId, ntspUserId }
              └─ sdk_token 用作车况请求的 access_token
```

- `sdk_token` 过期前 1 小时自动刷新（集成内实现）；失败时按指数退避重试，封顶 1 小时
- 每次刷新都必须在线，不需要手机
- eApp token 每 6 小时调一次 `/user/app/user/v1/renewalToken` 保活（该调用是否能延长 token 有效期尚未验证）
- eApp token 失效 → 车况请求连续两次 `ExeedAuthError` 后集成抛 `ConfigEntryAuthFailed` 触发 reauth，需要重新粘贴（因为短信登录入口尚未找到）
- 坐标系：车况里的 `lat/lon` 实测是 **GCJ-02**；高德逆地理编码直接用原始坐标，写入 HA 的坐标由 `payload_to_wgs84` 转成 **WGS-84**（与 HA zone/地图一致）
- 逆地理编码：高德 Web 服务优先（key 级错误熔断 1 小时、缓存 7 天但降级来源 1 天），失败时 Nominatim（限速 1 次/秒）→ BigDataCloud；`(0,0)`/空/越界/非有限数视为未定位

---

## 5. 数据新鲜度

响应字段：

- `systemDatetime` —— **服务端**处理时刻
- `time` —— 车辆**最后一次上报**的时刻

静止停放时 `time` 可能几小时不变，这**不是集成的问题**，官方 App 表现一致。
轮询接口只读缓存，不会唤醒车辆。

---

## 6. 如何自行验证签名

1. 用抓包工具抓一次 App 的车况请求，保留：`timestamp` 头、`nonce` 头、完整请求体
2. 运行：

```bash
python3 tools/verify_capture.py capture.txt
```

脚本会解析 `lion_http` 日志块并逐条复算 HMAC。

验证通过的输出形如：

```
[1/2] requestId=... OK
[2/2] requestId=... OK
2/2 通过
```
