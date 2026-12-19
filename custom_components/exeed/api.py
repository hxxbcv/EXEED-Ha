"""Cloud API client for 星途 EXEED (read-only)."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import secrets
import time
from typing import Any

try:  # aiohttp is provided by Home Assistant at runtime
    import aiohttp
except ImportError:  # pragma: no cover - offline unit tests
    aiohttp = None

try:
    from .const import (
        EAPP_APPID,
        EAPP_BASE,
        EAPP_SECRET,
        PATH_SDK_REFRESH,
        PATH_TSP_STATUS,
        PATH_VEH_DETAILS,
        PATH_VEH_LIST,
        TSP_APPID,
        TSP_BASE,
        TSP_SECRET,
        TSP_VERSION,
    )
except ImportError:  # pragma: no cover
    from const import (
        EAPP_APPID,
        EAPP_BASE,
        EAPP_SECRET,
        PATH_SDK_REFRESH,
        PATH_TSP_STATUS,
        PATH_VEH_DETAILS,
        PATH_VEH_LIST,
        TSP_APPID,
        TSP_BASE,
        TSP_SECRET,
        TSP_VERSION,
    )

_LOGGER = logging.getLogger(__name__)


class ExeedError(Exception):
    """Base error."""


class ExeedAuthError(ExeedError):
    """Token invalid / expired."""


class ExeedApiError(ExeedError):
    """Remote returned a business error."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


# --------------------------------------------------------------------------- #
# 签名（eApp: SHA256+base64；TSP: HMAC-SHA256+base64，both upper-case）
# --------------------------------------------------------------------------- #
def eapp_sign(params: dict[str, str]) -> str:
    preimage = "&".join(f"{k}={params[k]}" for k in sorted(params))
    preimage += "&secretKey=" + EAPP_SECRET
    return base64.b64encode(hashlib.sha256(preimage.encode()).digest()).decode().upper()


def tsp_sign(data_json: str, request_id: str, ts: str, nonce: str) -> str:
    preimage = (
        f"appId={TSP_APPID}&data={data_json}&requestId={request_id}"
        f"&version={TSP_VERSION}&secretKey={TSP_SECRET}"
        f"&nonce={nonce}&timestamp={ts}"
    )
    digest = hmac.new(TSP_SECRET.encode(), preimage.encode(), hashlib.sha256).digest()
    return base64.b64encode(digest).decode().upper()


def random_string(length: int = 32) -> str:
    alphabet = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
    return "".join(secrets.choice(alphabet) for _ in range(length))


def jwt_exp(token: str) -> int | None:
    """Return exp (epoch seconds) from a Bearer token, without verification."""
    if not token:
        return None
    raw = token[4:] if token.startswith("NTSP") else token
    parts = raw.split(".")
    if len(parts) < 2:
        return None
    payload = parts[1] + "=" * (-len(parts[1]) % 4)
    try:
        claims = json.loads(base64.urlsafe_b64decode(payload))
    except Exception:  # noqa: BLE001 - token may be opaque
        return None
    exp = claims.get("exp")
    return int(exp) if isinstance(exp, (int, float)) else None


def normalize_token(token: str) -> str:
    """Users often paste "Bearer <token>" (or quoted text) — accept all of it."""
    t = (token or "").strip().strip('"').strip("'")
    while t.lower().startswith("bearer"):
        t = t[len("bearer"):].strip()
    return t


class ExeedApi:
    """Minimal read-only client: vehicle list, tokens and realtime status."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        vin: str,
        eapp_token: str,
        sdk_token: str | None = None,
        user_id: str | None = None,
    ) -> None:
        self._session = session
        self.vin = vin
        self.eapp_token = normalize_token(eapp_token)
        self.sdk_token = sdk_token
        self.user_id = user_id
        self.token_changed = False

    # ----------------------------- eApp gateway ---------------------------- #
    async def eapp_call(self, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        ts = time.strftime("%Y%m%d%H%M%S") + f"{int(time.time() * 1000) % 1000:03d}"
        rs = secrets.token_hex(16)
        tr = EAPP_APPID + time.strftime("%Y%m%d%H%M%S") + "".join(
            secrets.choice("0123456789") for _ in range(7)
        )
        sign_params = {
            "apiCode": path,
            "appId": EAPP_APPID,
            "randomstr": rs,
            "timestamp": ts,
            "transationid": tr,
        }
        payload = {
            "randomstr": rs,
            "apiCode": path,
            "appId": EAPP_APPID,
            "sign": eapp_sign(sign_params),
            "transationid": tr,
            "body": json.dumps(body or {}, separators=(",", ":"), ensure_ascii=False),
            "timestamp": ts,
        }
        headers = {
            "Content-Type": "application/json; charset=utf-8",
            "Authorization": "Bearer " + normalize_token(self.eapp_token),
            "terminal-type": "android",
            "enterpriseIdentity": "1",
            "source": "EXEED",
            "app-version": "2.1.1",
        }
        async with self._session.post(
            EAPP_BASE + path, json=payload, headers=headers, timeout=30
        ) as resp:
            if resp.status in (401, 403):
                raise ExeedAuthError(f"eApp HTTP {resp.status}")
            if resp.status >= 400:
                raise ExeedApiError(str(resp.status), f"eApp HTTP {resp.status}")
            try:
                data = await resp.json(content_type=None)
            except ValueError as err:
                raise ExeedApiError(
                    "invalid", f"eApp 返回非 JSON (HTTP {resp.status})"
                ) from err
        if not isinstance(data, dict):
            raise ExeedApiError("invalid", "eApp 返回格式异常")
        code = str(data.get("errorCode", data.get("code", "")))
        if code and code not in ("200", "0"):
            if code in ("401", "999", "1001", "A00002"):
                raise ExeedAuthError(f"eApp {code}: {data.get('errorMessage', '')}")
            raise ExeedApiError(code, str(data.get("errorMessage", "")))
        return data

    async def async_vehicles(self) -> list[dict[str, Any]]:
        data = await self.eapp_call(PATH_VEH_LIST, {})
        body = _json_body(data)
        return body if isinstance(body, list) else body.get("vehList", []) or []

    async def async_vehicle_details(self) -> dict[str, Any]:
        data = await self.eapp_call(PATH_VEH_DETAILS, {"vin": self.vin})
        body = _json_body(data)
        return body if isinstance(body, dict) else {}

    # ------------------------------ tokens -------------------------------- #
    async def async_refresh_sdk_token(self) -> dict[str, Any]:
        """Exchange the eApp token for an NTSP access token + refresh token."""
        data = await self.eapp_call(PATH_SDK_REFRESH, {})
        body = _json_body(data)
        if not isinstance(body, dict):
            raise ExeedApiError("invalid", "sdk/refreshToken returned no body")
        self.sdk_token = body.get("sdk_token") or self.sdk_token
        self.user_id = str(body.get("userId") or self.user_id or "")
        # 标记有新的 sdk_token / user_id，交给 coordinator 回写 entry.data，
        # 否则每次 HA 重启都拿旧 token 重新换一遍（浪费 eApp 调用）。
        self.token_changed = True
        return body

    def sdk_token_valid(self, margin: int = 3600) -> bool:
        exp = jwt_exp(self.sdk_token or "")
        return bool(exp and exp - margin > time.time())

    # --------------------------- realtime status -------------------------- #
    async def async_fetch_status(self) -> dict[str, Any]:
        if not self.sdk_token:
            await self.async_refresh_sdk_token()
        ts = str(int(time.time() * 1000))
        nonce = secrets.token_hex(16)
        request_id = random_string(32)
        data_json = json.dumps({"vin": self.vin}, separators=(",", ":"))
        body = {
            "appId": TSP_APPID,
            "data": data_json,
            "requestId": request_id,
            "version": TSP_VERSION,
            "sign": tsp_sign(data_json, request_id, ts, nonce),
        }
        headers = {
            "Content-Type": "application/json; charset=UTF8",
            "timestamp": ts,
            "nonce": nonce,
            "userId": self.user_id or "",
            "access_token": self.sdk_token or "",
        }
        async with self._session.post(
            TSP_BASE + PATH_TSP_STATUS, json=body, headers=headers, timeout=30
        ) as resp:
            if resp.status in (401, 403):
                raise ExeedAuthError(f"TSP HTTP {resp.status}")
            if resp.status >= 400:
                raise ExeedApiError(str(resp.status), f"TSP HTTP {resp.status}")
            try:
                raw = await resp.json(content_type=None)
            except ValueError as err:
                raise ExeedApiError(
                    "invalid", f"TSP 返回非 JSON (HTTP {resp.status})"
                ) from err
        if not isinstance(raw, dict):
            raise ExeedApiError("invalid", "TSP 返回格式异常")
        code = str(raw.get("resultCode", ""))
        if code in ("999", "1001"):
            raise ExeedAuthError(f"TSP {code}: {raw.get('resultMessage', '')}")
        if code not in ("", "200", "0"):
            raise ExeedApiError(code, str(raw.get("resultMessage", "")))
        payload = _json_body(raw, key="data")
        if isinstance(payload, str):
            try:
                payload = json.loads(payload)
            except json.JSONDecodeError as err:
                raise ExeedApiError("invalid", "TSP 状态字段格式异常") from err
        if not isinstance(payload, dict):
            raise ExeedApiError("invalid", "unexpected status payload")
        return payload


def pick_vehicle(
    vehicles: list[dict[str, Any]], expected_vin: str | None
) -> dict[str, Any] | None:
    """Choose the vehicle for a (re)auth flow.

    With ``expected_vin`` (re-auth), match by VIN in the whole list rather than
    trusting the first entry, because vehicle order is not guaranteed.
    """
    if expected_vin:
        for vehicle in vehicles:
            if (vehicle.get("vin") or vehicle.get("VIN")) == expected_vin:
                return vehicle
        return None
    return vehicles[0] if vehicles else None


def _json_body(data: dict[str, Any], key: str = "body") -> Any:
    body = data.get(key)
    if isinstance(body, str):
        try:
            return json.loads(body)
        except json.JSONDecodeError:
            return body
    return body
