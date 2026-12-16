"""共享的云端客户端构造与计价核验配置入口。"""
from __future__ import annotations

from datetime import datetime
import os
from pathlib import Path
from typing import Mapping

import httpx

from . import CloudClient, VerifiedPricing

PRICING_VERIFIED_AT_ENV = "DEEPSEEK_PRICING_VERIFIED_AT"
# docs/deepseek-cloud.md 记录的 2026-12-14 高峰档已核验费率（每 token 微元）。
VERIFIED_INPUT_MICRO_YUAN_PER_TOKEN = 2
VERIFIED_OUTPUT_MICRO_YUAN_PER_TOKEN = 8


def verified_pricing(environ: Mapping[str, str] | None = None) -> VerifiedPricing | None:
    env = os.environ if environ is None else environ
    raw = env.get(PRICING_VERIFIED_AT_ENV, "").strip()
    if not raw:
        return None
    try:
        verified_at = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if verified_at.tzinfo is None or verified_at.utcoffset() is None:
        return None
    return VerifiedPricing(
        input_micro_yuan_per_token=VERIFIED_INPUT_MICRO_YUAN_PER_TOKEN,
        output_micro_yuan_per_token=VERIFIED_OUTPUT_MICRO_YUAN_PER_TOKEN,
        verified_at=verified_at,
    )


def build_cloud_client(
    storage_root: Path,
    *,
    enabled: bool = False,
    pricing: VerifiedPricing | None = None,
    timeout: float = 10.0,
    transport: httpx.AsyncBaseTransport | None = None,
    environ: Mapping[str, str] | None = None,
) -> CloudClient:
    resolved = pricing if pricing is not None else verified_pricing(environ)
    return CloudClient(
        Path(storage_root), enabled=enabled is True, pricing=resolved,
        timeout=timeout, transport=transport,
    )
