from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any

from app.constants import (
    DEFAULT_NODES,
    DEFAULT_POLL_INTERVAL_SEC,
    PERIODIC_STORE_INTERVAL_SEC,
    VAULT_SCHEMA_VERSION,
    ZANO_DEFAULT_CONFIRMATIONS,
)


class VaultMode(str, Enum):
    DPAPI = "dpapi"
    MASTER_PASSWORD = "master_password"


class WalletSourceType(str, Enum):
    TRACKING_SEED = "tracking_seed"
    WATCH_ONLY_FILE = "watch_only_file"


class WalletRuntimeState(str, Enum):
    STOPPED = "stopped"
    STARTING = "starting"
    SYNCING_INITIAL = "syncing_initial"
    WATCHING = "watching"
    RECONNECTING = "reconnecting"
    ERROR = "error"
    PAUSED = "paused"


class TxAlertState(str, Enum):
    PENDING = "pending"
    CONFIRMED = "confirmed"


@dataclass
class NodeConfig:
    id: str
    name: str
    url: str
    is_builtin: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> NodeConfig:
        return cls(
            id=str(data["id"]),
            name=str(data["name"]),
            url=str(data["url"]),
            is_builtin=bool(data.get("is_builtin", False)),
        )


@dataclass
class TargetRule:
    notify_on_deposit: bool = True
    min_deposit_zano: float = 0.0
    required_confirmations: int = ZANO_DEFAULT_CONFIRMATIONS
    notify_mempool_pending: bool = False
    notify_balance_target: bool = False
    target_balance_zano: float = 0.0
    watch_confidential_assets: bool = True
    notify_windows: bool = True
    notify_telegram: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> TargetRule:
        if not data:
            return cls()
        return cls(
            notify_on_deposit=bool(data.get("notify_on_deposit", True)),
            min_deposit_zano=float(data.get("min_deposit_zano", 0.0)),
            required_confirmations=max(
                0, int(data.get("required_confirmations", ZANO_DEFAULT_CONFIRMATIONS))
            ),
            notify_mempool_pending=bool(data.get("notify_mempool_pending", False)),
            notify_balance_target=bool(data.get("notify_balance_target", False)),
            target_balance_zano=float(data.get("target_balance_zano", 0.0)),
            watch_confidential_assets=bool(data.get("watch_confidential_assets", True)),
            notify_windows=bool(data.get("notify_windows", True)),
            notify_telegram=bool(data.get("notify_telegram", True)),
        )


@dataclass
class WalletConfig:
    id: str
    label: str
    source_type: WalletSourceType
    wallet_filename: str
    wallet_password: str
    address_preview: str = ""
    enabled: bool = True
    targets: TargetRule = field(default_factory=TargetRule)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "label": self.label,
            "source_type": self.source_type.value,
            "wallet_filename": self.wallet_filename,
            "wallet_password": self.wallet_password,
            "address_preview": self.address_preview,
            "enabled": self.enabled,
            "targets": self.targets.to_dict(),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> WalletConfig:
        return cls(
            id=str(data["id"]),
            label=str(data["label"]),
            source_type=WalletSourceType(data["source_type"]),
            wallet_filename=str(data["wallet_filename"]),
            wallet_password=str(data.get("wallet_password", "")),
            address_preview=str(data.get("address_preview", "")),
            enabled=bool(data.get("enabled", True)),
            targets=TargetRule.from_dict(data.get("targets")),
        )


@dataclass
class TelegramConfig:
    enabled: bool = False
    bot_token: str = ""
    bot_username: str = ""
    authorized_chat_id: int | None = None
    authorized_username: str = ""
    allow_remote_commands: bool = True

    @property
    def is_paired(self) -> bool:
        return bool(self.bot_token and self.authorized_chat_id is not None)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> TelegramConfig:
        if not data:
            return cls()
        raw_chat_id = data.get("authorized_chat_id")
        return cls(
            enabled=bool(data.get("enabled", False)),
            bot_token=str(data.get("bot_token", "")),
            bot_username=str(data.get("bot_username", "")),
            authorized_chat_id=int(raw_chat_id) if raw_chat_id is not None else None,
            authorized_username=str(data.get("authorized_username", "")),
            allow_remote_commands=bool(data.get("allow_remote_commands", True)),
        )


@dataclass
class AppSettings:
    poll_interval_sec: int = DEFAULT_POLL_INTERVAL_SEC
    active_node_id: str = "public_dev"
    auto_fallback_node: bool = True
    run_at_startup: bool = False
    start_minimized: bool = False
    minimize_to_tray_on_close: bool = True
    store_interval_sec: int = PERIODIC_STORE_INTERVAL_SEC

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> AppSettings:
        if not data:
            return cls()
        return cls(
            poll_interval_sec=max(
                10, int(data.get("poll_interval_sec", DEFAULT_POLL_INTERVAL_SEC))
            ),
            active_node_id=str(data.get("active_node_id", "public_dev")),
            auto_fallback_node=bool(data.get("auto_fallback_node", True)),
            run_at_startup=bool(data.get("run_at_startup", False)),
            start_minimized=bool(data.get("start_minimized", False)),
            minimize_to_tray_on_close=bool(data.get("minimize_to_tray_on_close", True)),
            store_interval_sec=max(
                60, int(data.get("store_interval_sec", PERIODIC_STORE_INTERVAL_SEC))
            ),
        )


@dataclass
class VaultData:
    schema_version: int = VAULT_SCHEMA_VERSION
    nodes: list[NodeConfig] = field(
        default_factory=lambda: [NodeConfig.from_dict(n) for n in DEFAULT_NODES]
    )
    wallets: list[WalletConfig] = field(default_factory=list)
    telegram: TelegramConfig = field(default_factory=TelegramConfig)
    settings: AppSettings = field(default_factory=AppSettings)

    def get_active_node(self) -> NodeConfig:
        for node in self.nodes:
            if node.id == self.settings.active_node_id:
                return node
        return self.nodes[0]

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "nodes": [n.to_dict() for n in self.nodes],
            "wallets": [w.to_dict() for w in self.wallets],
            "telegram": self.telegram.to_dict(),
            "settings": self.settings.to_dict(),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> VaultData:
        raw_nodes = data.get("nodes") or DEFAULT_NODES
        nodes = [NodeConfig.from_dict(n) for n in raw_nodes]
        builtin_ids = {n["id"] for n in DEFAULT_NODES}
        existing_ids = {n.id for n in nodes}
        for preset in DEFAULT_NODES:
            if preset["id"] in builtin_ids and preset["id"] not in existing_ids:
                nodes.insert(0, NodeConfig.from_dict(preset))

        wallets = [WalletConfig.from_dict(w) for w in data.get("wallets", [])]
        return cls(
            schema_version=int(data.get("schema_version", VAULT_SCHEMA_VERSION)),
            nodes=nodes,
            wallets=wallets,
            telegram=TelegramConfig.from_dict(data.get("telegram")),
            settings=AppSettings.from_dict(data.get("settings")),
        )


@dataclass
class WalletStateRecord:
    initial_sync_done: bool = False
    seen_txs: dict[str, str] = field(default_factory=dict)
    balance_target_hit: bool = False
    last_known_balance_zano: float = 0.0
    last_store_ts: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "initial_sync_done": self.initial_sync_done,
            "seen_txs": self.seen_txs,
            "balance_target_hit": self.balance_target_hit,
            "last_known_balance_zano": self.last_known_balance_zano,
            "last_store_ts": self.last_store_ts,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> WalletStateRecord:
        if not data:
            return cls()
        raw_seen = data.get("seen_txs") or {}
        seen_txs = {str(k): str(v) for k, v in raw_seen.items()}
        return cls(
            initial_sync_done=bool(data.get("initial_sync_done", False)),
            seen_txs=seen_txs,
            balance_target_hit=bool(data.get("balance_target_hit", False)),
            last_known_balance_zano=float(data.get("last_known_balance_zano", 0.0)),
            last_store_ts=float(data.get("last_store_ts", 0.0)),
        )


@dataclass
class WalletRuntimeStatus:
    wallet_id: str
    label: str
    state: WalletRuntimeState = WalletRuntimeState.STOPPED
    address: str = ""
    wallet_height: int = 0
    daemon_height: int = 0
    balance_zano: float = 0.0
    unlocked_zano: float = 0.0
    other_assets: list[dict[str, Any]] = field(default_factory=list)
    last_checked_ts: float = 0.0
    last_error: str = ""
    rpc_port: int | None = None

    @property
    def sync_percent(self) -> float:
        if self.daemon_height <= 0:
            return 0.0
        return min(100.0, max(0.0, (self.wallet_height / self.daemon_height) * 100.0))


@dataclass
class AlertEvent:
    wallet_id: str
    wallet_label: str
    event_type: str
    title: str
    message: str
    tx_hash: str = ""
    amount_display: str = ""
    usd_display: str = ""
    notify_windows: bool = True
    notify_telegram: bool = True
    timestamp: float = field(default_factory=time.time)
