from __future__ import annotations

import threading
import time
from typing import Any

import requests

from app.constants import (
    EXPLORER_API_BASE,
    EXPLORER_BASE_URL,
    EXPLORER_PRICE_CACHE_TTL_SEC,
    ZANO_NATIVE_ASSET_ID,
)


class ExplorerApiClient:
    """Lightweight REST client for explorer.zano.org/api with TTL price caching."""

    def __init__(self, timeout: float = 8.0):
        self.timeout = timeout
        self._lock = threading.RLock()
        self._price_cache: dict[str, tuple[float, float]] = {}

    @staticmethod
    def get_tx_url(tx_hash: str) -> str:
        return f"{EXPLORER_BASE_URL}/transaction/{tx_hash}"

    def get_asset_price_usd(
        self, asset_id: str = ZANO_NATIVE_ASSET_ID
    ) -> float:
        now = time.time()
        with self._lock:
            cached = self._price_cache.get(asset_id)
            if cached and (now - cached[1]) < EXPLORER_PRICE_CACHE_TTL_SEC:
                return cached[0]

        try:
            resp = requests.get(
                f"{EXPLORER_API_BASE}/price",
                params={"asset_id": asset_id},
                timeout=self.timeout,
            )
            resp.raise_for_status()
            data = resp.json()
            price = float(data.get("price", 0.0) or 0.0)
            if price > 0:
                with self._lock:
                    self._price_cache[asset_id] = (price, now)
                return price
        except Exception:
            pass

        with self._lock:
            cached = self._price_cache.get(asset_id)
            return cached[0] if cached else 0.0

    def get_network_info(self) -> dict[str, Any] | None:
        try:
            resp = requests.get(
                f"{EXPLORER_API_BASE}/get_info/4294967295",
                timeout=self.timeout,
            )
            resp.raise_for_status()
            return resp.json()
        except Exception:
            return None
