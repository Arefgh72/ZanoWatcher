# Security Policy

## Architectural Security Guarantees

ZanoWatcher is engineered strictly as a **non-custodial, watch-only monitoring tool**:

1. **Spend Seeds Are Strictly Blocked**
   - Full mnemonic recovery phrases (12/24/25/26-word spend seeds) are actively rejected at both the UI and core validation layers.
   - ZanoWatcher only accepts:
     - **Auditable Tracking Seeds** (`aZx...:<64-hex-view-key>:<timestamp>`)
     - **Watch-Only Wallet Files** generated externally via Zano's `save_watch_only` mechanism.
   - Consequently, neither ZanoWatcher nor an attacker compromising its configuration can spend funds.

2. **Local RPC Hardening (Ephemereal JWT Authentication)**
   - Every background `simplewallet.exe` instance binds strictly to `127.0.0.1` on an ephemeral free port.
   - At launch, ZanoWatcher generates a cryptographically random 32-byte session secret (`--jwt-secret`) in memory and signs all local JSON-RPC calls with a short-lived HS256 `Zano-Access-Token` header.
   - Unauthenticated local processes or browser scripts cannot query or interact with the wallet RPC port.

3. **Encrypted Portable Configuration (`data/vault.enc`)**
   - Sensitive configuration (Telegram bot token, authorized chat ID, watch-only file passwords, custom nodes) is never stored in plaintext.
   - Two user-selectable modes:
     - **Windows DPAPI Mode (Unattended Auto-Watch):** Protected via Windows user-bound DPAPI (`CryptProtectData`), allowing automatic background startup without password prompts.
     - **Portable Master-Password Mode:** Protected with PBKDF2-HMAC-SHA256 (600,000 iterations) + AES-256-GCM, allowing safe portability across different Windows machines.
   - All disk writes use atomic temporary-file replacement to prevent corruption on unexpected power loss.

4. **Telegram Bot Pairing Lock**
   - Setting a bot token does not immediately broadcast alerts.
   - ZanoWatcher generates a single-use cryptographic pairing code (`ZANO-XXXX-YYYY`) with a 5-minute TTL.
   - Only the Telegram account that sends the exact code in a private chat is bound (`authorized_chat_id`). All messages from any other chat or user ID are silently dropped.

5. **Official Binary Verification**
   - No third-party binaries are bundled in this repository.
   - Users fetch `simplewallet.exe` directly from official Zano releases and can verify its SHA-256 checksum inside ZanoWatcher before execution.

6. **Secret Redaction in Logs**
   - `simplewallet.exe` runs with `--log-level=0`, and ZanoWatcher's logger filters bot tokens, tracking seeds, JWT secrets, and passwords prior to disk or UI output.

## Supported Versions

| Version | Supported |
| :--- | :--- |
| `1.x` | Yes |

## Reporting a Vulnerability

If you discover a security issue in ZanoWatcher, **please do not open a public GitHub issue** with exploit details.

- Use GitHub **Private Vulnerability Reporting** (Security Advisories) on this repository, or contact the maintainer privately before public disclosure.
- Include steps to reproduce, affected version, and potential impact.
