from __future__ import annotations

import secrets
import time
from dataclasses import dataclass
from urllib.parse import urlparse

import requests

from app.models import NodeConfig


@dataclass
class NodeHealthResult:
    ok: bool
    url: str
    latency_ms: int = 0
    height: int = 0
    synchronized: bool = False
    version: str = ""
    error: str = ""


def normalize_node_url(raw_url: str) -> str:
    url = raw_url.strip().rstrip("/")
    if not url:
        raise ValueError("Node URL cannot be empty.")
    if "://" not in url:
        url = f"http://{url}"
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("Node URL must be a valid http:// or https:// host:port address.")
    return f"{parsed.scheme}://{parsed.netloc}"


def to_simplewallet_daemon_arg(node_url: str) -> str:
    """Convert normalized URL into simplewallet --daemon-address argument."""
    normalized = normalize_node_url(node_url)
    parsed = urlparse(normalized)
    if parsed.scheme == "https":
        return normalized
    return parsed.netloc


def test_node_connection(node_url: str, timeout: float = 6.0) -> NodeHealthResult:
    try:
        normalized = normalize_node_url(node_url)
    except ValueError as exc:
        return NodeHealthResult(ok=False, url=node_url, error=str(exc))

    endpoint = f"{normalized}/json_rpc"
    payload = {"jsonrpc": "2.0", "id": 0, "method": "getinfo"}
    t0 = time.perf_counter()
    try:
        resp = requests.post(endpoint, json=payload, timeout=timeout)
        latency_ms = round((time.perf_counter() - t0) * 1000)
        resp.raise_for_status()
        body = resp.json()
        if "error" in body:
            return NodeHealthResult(
                ok=False,
                url=normalized,
                latency_ms=latency_ms,
                error=str(body["error"]),
            )
        result = body.get("result") or {}
        if result.get("status") != "OK":
            return NodeHealthResult(
                ok=False,
                url=normalized,
                latency_ms=latency_ms,
                error=f"Daemon status: {result.get('status', 'UNKNOWN')}",
            )
        return NodeHealthResult(
            ok=True,
            url=normalized,
            latency_ms=latency_ms,
            height=int(result.get("height", 0)),
            synchronized=bool(result.get("synchronized", False)),
            version=str((result.get("mi") or {}).get("ver", "")),
        )
    except Exception as exc:
        return NodeHealthResult(ok=False, url=normalized, error=str(exc))


def fetch_asset_info_from_daemon(
    node_url: str, asset_id: str, timeout: float = 6.0
) -> dict[str, object] | None:
    try:
        normalized = normalize_node_url(node_url)
        resp = requests.post(
            f"{normalized}/json_rpc",
            json={
                "jsonrpc": "2.0",
                "id": 0,
                "method": "get_asset_info",
                "params": {"asset_id": asset_id},
            },
            timeout=timeout,
        )
        resp.raise_for_status()
        result = resp.json().get("result") or {}
        desc = result.get("asset_descriptor")
        if isinstance(desc, dict):
            return desc
    except Exception:
        pass
    return None


class NodeManager:
    def __init__(self, nodes: list[NodeConfig], active_node_id: str):
        self.nodes = nodes
        self.active_node_id = active_node_id

    def get_node(self, node_id: str) -> NodeConfig | None:
        for node in self.nodes:
            if node.id == node_id:
                return node
        return None

    def get_active_node(self) -> NodeConfig:
        found = self.get_node(self.active_node_id)
        if found:
            return found
        return self.nodes[0]

    def set_active_node(self, node_id: str) -> NodeConfig:
        node = self.get_node(node_id)
        if not node:
            raise ValueError(f"Unknown node ID: {node_id}")
        self.active_node_id = node_id
        return node

    def add_custom_node(self, name: str, raw_url: str) -> NodeConfig:
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Node name cannot be empty.")
        normalized_url = normalize_node_url(raw_url)
        for existing in self.nodes:
            if normalize_node_url(existing.url) == normalized_url:
                raise ValueError(f"Node URL already exists ({existing.name}).")
        node = NodeConfig(
            id=f"custom_{secrets.token_hex(4)}",
            name=clean_name,
            url=normalized_url,
            is_builtin=False,
        )
        self.nodes.append(node)
        return node

    def remove_custom_node(self, node_id: str) -> None:
        target = self.get_node(node_id)
        if not target:
            raise ValueError("Node not found.")
        if target.is_builtin:
            raise ValueError("Built-in preset nodes cannot be deleted.")
        self.nodes = [n for n in self.nodes if n.id != node_id]
        if self.active_node_id == node_id:
            self.active_node_id = self.nodes[0].id

    def get_fallback_candidates(self, failed_node_id: str) -> list[NodeConfig]:
        return [n for n in self.nodes if n.id != failed_node_id]
