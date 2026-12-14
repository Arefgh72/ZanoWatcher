from __future__ import annotations

import re

APP_NAME = "ZanoWatcher"
APP_VERSION = "1.0.0"
APP_TITLE = f"{APP_NAME} v{APP_VERSION} — Watch-Only Monitor"

# Single-instance lock & Windows startup registry key
APP_MUTEX_NAME = "Local\\ZanoWatcher_SingleInstance_Mutex_v1"
WIN_RUN_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
WIN_RUN_REG_VALUE = "ZanoWatcher"

# Zano blockchain constants
ZANO_NATIVE_ASSET_ID = (
    "d6329b5b1f7c0805b5c345f4957554002a2f557845f64d7645dae0e051a6498a"
)
ZANO_ATOMIC_UNITS = 10**12
ZANO_DECIMAL_PLACES = 12
ZANO_DEFAULT_MIN_FEE = 0.01
ZANO_DEFAULT_CONFIRMATIONS = 10
ZANO_MIN_CLI_VERSION = (2, 2, 0)

# Official Zano URLs & verification info
ZANO_RELEASES_URL = "https://github.com/hyle-team/zano/releases"
ZANO_DOWNLOADS_URL = "https://zano.org/downloads"
ZANO_VERIFY_GUIDE_URL = "https://docs.zano.org/docs/build/how-to-verify-builds"
ZANO_PGP_FINGERPRINT = "8095 41D2 C95F 794B 986E 879F A92B 86C2 F79F 971A"

# Explorer API & links
EXPLORER_BASE_URL = "https://explorer.zano.org"
EXPLORER_API_BASE = "https://explorer.zano.org/api"
EXPLORER_PRICE_CACHE_TTL_SEC = 60

# Built-in node presets
DEFAULT_NODES: list[dict[str, object]] = [
    {
        "id": "local_node",
        "name": "Local Zano Node (Zano Desktop / zanod)",
        "url": "http://127.0.0.1:11211",
        "is_builtin": True,
    },
    {
        "id": "public_dev",
        "name": "Official Public Dev Node (Mainnet)",
        "url": "http://37.27.100.59:10500",
        "is_builtin": True,
    },
    {
        "id": "public_https",
        "name": "Official Public HTTPS Node (Mainnet)",
        "url": "https://node.zano.org:443",
        "is_builtin": True,
    },
]

# Watcher timing defaults
DEFAULT_POLL_INTERVAL_SEC = 30
MIN_POLL_INTERVAL_SEC = 10
MAX_POLL_INTERVAL_SEC = 3600
PERIODIC_STORE_INTERVAL_SEC = 900  # 15 minutes
MAX_SEEN_TXS_PER_WALLET = 2000
NODE_FAILOVER_THRESHOLD = 3
ERROR_ALERT_COOLDOWN_SEC = 3600

# Telegram pairing & polling
TELEGRAM_API_BASE = "https://api.telegram.org"
TELEGRAM_PAIRING_TTL_SEC = 300

# Cryptography parameters (Master-Password mode)
PBKDF2_ITERATIONS = 600_000
VAULT_SCHEMA_VERSION = 1

# Validation patterns (Strict watch-only guard)
TRACKING_SEED_RE = re.compile(
    r"^aZx[1-9A-HJ-NP-Za-km-z]{85,115}:[0-9a-fA-F]{64}:\d{1,12}$"
)
ZANO_ADDRESS_RE = re.compile(
    r"^(?:aZx|Zx|iZx|aiZx|gwZ|gwiZ)[1-9A-HJ-NP-Za-km-z]{85,130}$"
)
SHA256_HEX_RE = re.compile(r"^[0-9a-fA-F]{64}$")
