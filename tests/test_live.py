"""在线集成测试：真实调用云端，验证 token 链路与车况读取。

用法：
    export EXEED_EAPP_TOKEN="eyJ..."
    export EXEED_VIN="你的VIN"
    python3 tests/test_live.py

需要 aiohttp（HA 环境自带；独立运行用 pip install aiohttp）。
注意：输出含车辆数据，请勿直接贴到公开 Issue。
"""
from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "custom_components" / "exeed"))

import mapping  # noqa: E402
from api import ExeedApi  # noqa: E402


async def main() -> int:
    token = os.environ.get("EXEED_EAPP_TOKEN")
    vin = os.environ.get("EXEED_VIN")
    if not token or not vin:
        print("SKIP: 需要设置 EXEED_EAPP_TOKEN 与 EXEED_VIN 环境变量")
        return 0

    try:
        import aiohttp
    except ImportError:
        print("SKIP: 缺少 aiohttp（pip install aiohttp）")
        return 0

    async with aiohttp.ClientSession() as session:
        api = ExeedApi(session, vin=vin, eapp_token=token)
        vehicles = await api.async_vehicles()
        print(f"车辆数: {len(vehicles)}")
        if not vehicles:
            print("WARN: 该账号下没有车辆")
            return 1

        await api.async_refresh_sdk_token()
        # 不打印 userId/ntspUserId（账号级标识，可能被贴到公开 issue）。
        print("sdk_token 刷新: 成功")

        status = await api.async_fetch_status()
        raw = status.get("data") if isinstance(status.get("data"), str) else status
        import json
        payload = json.loads(raw) if isinstance(raw, str) else raw
        print(f"字段数: {len(payload)} / {mapping.FIELD_COUNT}")

        for key in ("electricitySurplus", "oilSurplus", "odometer", "leftFrontTyrekPa", "time"):
            print(f"  {key} = {payload.get(key)}")

    print("LIVE OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
