# ZanoWatcher

[![Build & Release ZanoWatcher Portable](https://github.com/Arefgh72/ZanoWatcher/actions/workflows/build-release.yml/badge.svg)](https://github.com/Arefgh72/ZanoWatcher/actions/workflows/build-release.yml)

A lightweight, **portable Windows watch-only monitor** for the [Zano](https://zano.org) privacy blockchain.  
ZanoWatcher runs quietly minimized in your Windows System Tray, monitors one or more watch-only wallets on a configurable timer, evaluates deposit & balance targets, and sends real-time notifications via **Windows Toast** and a **user-locked Telegram Bot**.

Download pre-built Windows portable releases from: **[GitHub Releases](https://github.com/Arefgh72/ZanoWatcher/releases)**

> **Strictly Non-Custodial / Watch-Only:** ZanoWatcher never accepts or stores full mnemonic spend seeds. It cannot sign or spend transactions.

---

## Key Features

- **100% Portable Windows App:** Stores all data (`data/vault.enc`, `data/state.json`, `data/wallets/`) alongside `ZanoWatcher.exe` with no registry clutter (optional startup entry uses standard `HKCU` user key).
- **All-Drive Auto-Discovery (No Hardcoded Paths):**
  - Built-in background scanner searches `C:\`, `D:\`, `E:\`, and all mounted local/removable drives to automatically locate `simplewallet.exe` and existing `.zan` / `.wallet` files.
- **Multi-Wallet Watch-Only Support:**
  - **One-Click Convert Existing Wallet (`.zan` / `.wallet`):** Select your Zano Desktop or CLI wallet and enter its password once in RAM to export a strictly read-only copy offline (the original wallet and password are never saved).
  - **Auditable Tracking Seeds** (`aZx...:<view_key>:<timestamp>`)
  - **Import Watch-Only `.wallet` files** (preserving `.outkey2ki` cleanly with graceful `store` flushes)
  - Hard-blocks 12/24/25/26-word spend seeds at validation level.
- **24/7 Minimized Background Watcher:**
  - Closing (`X`) or minimizing hides to the **Windows System Tray** with live status icon (Green = Watching, Yellow = Syncing/Reconnecting, Red = Error/Paused).
  - Single-instance lock (re-opening `ZanoWatcher.exe` wakes the tray window instead of launching duplicates).
  - Process Watchdog automatically recovers from Windows Sleep/Hibernate or daemon disconnects.
  - Safe Windows shutdown hook (`WM_QUERYENDSESSION`) calls RPC `store` on all wallets before exit.
  - Silent initial historical sync prevents Telegram spam when adding older wallets.
- **Flexible Node Selector:**
  - Select **Local Node** (`http://127.0.0.1:11211`), **Official Public Node** (`http://37.27.100.59:10500` / `https://node.zano.org:443`), or **Add/Test Custom Nodes** (live `getinfo` check with height, sync status, and latency).
  - Optional automatic node failover on disconnect.
- **Target Rules & Notifications:**
  - Per-wallet rules: minimum deposit threshold, Mempool (`0 conf`) vs confirmed (`1–10+ confs`) alerts, total balance threshold target, native `ZANO` + Confidential Assets support.
  - Fetches live USD equivalent & explorer links from `explorer.zano.org/api`.
- **Secure Telegram Bot Pairing:**
  - Enter Bot Token -> ZanoWatcher generates a one-time pairing code (`ZANO-XXXX-YYYY`) -> send it to your bot -> your `chat_id` is permanently locked and unauthorized users are ignored.
  - Optional remote commands from the paired user: `/status`, `/balances`, `/check`.
- **Hardened Local Security:**
  - Local `simplewallet.exe` RPC ports bind to `127.0.0.1` protected by ephemeral per-session `--jwt-secret`.
  - Choice between **Windows DPAPI Mode** (unattended auto-start without password prompt) or **Portable Master-Password Mode** (PBKDF2 + AES-256-GCM).

---

## Step 1: Official Binary Setup (`simplewallet.exe`)

For transparency and security, this repository does **not** ship compiled Zano binaries. You must place the official `simplewallet.exe` into `./bin/`:

1. **Download Official Zano CLI Release:**
   - Go to [github.com/hyle-team/zano/releases](https://github.com/hyle-team/zano/releases) (or [zano.org/downloads](https://zano.org/downloads)).
   - Download the latest Windows x64 CLI archive: `zano-win-x64-cli-release-v*.zip` (Zano `v2.2.3+` recommended) and extract it anywhere on your PC.
2. **Verify Integrity (Strongly Recommended):**
   - Check the official SHA-256 checksum in PowerShell:
     ```powershell
     Get-FileHash .\zano-win-x64-cli-release-*.zip -Algorithm SHA256
     ```
   - Official Zano Build Signer PGP Fingerprint:
     `8095 41D2 C95F 794B 986E 879F A92B 86C2 F79F 971A`  
     ([Verification Guide](https://docs.zano.org/docs/build/how-to-verify-builds))
3. **Import into ZanoWatcher:**
   - Open ZanoWatcher -> **Setup & Node** -> click **`Scan All Drives (C:, D:, ...)`** (or **`Import simplewallet.exe`**) to locate and copy `simplewallet.exe` into `./bin/simplewallet.exe` automatically.

---

## Step 2: Adding Watch-Only Wallets

Because Zano encrypts addresses, amounts, and balances on-chain, a plain `Zx...` address cannot be queried on an explorer. Inside **Wallets & Targets -> + Add Watch-Only Wallet**, choose any of these three options:

### Option 1: Convert Existing Wallet (`.zan` / `.wallet`) Automatically — Easiest
1. Select **Convert Existing (`.zan`/`.wallet`)**.
2. Click **`Scan All Drives (C:, D:, ...)`** to search every drive on your PC automatically (or click **`Browse`**).
3. Enter your wallet password once (used only in memory for offline conversion; never stored).
4. ZanoWatcher exports a read-only copy into `./data/wallets/` with zero spend capability.

### Option 2: Auditable Wallet Tracking Seed (`aZx...`) — Tracks Deposits & Spends
Tracks **both incoming deposits and outgoing spends** accurately.  
*(Standard `Zx...` wallets cannot be converted to auditable; create a new auditable wallet and send funds to its `aZx...` address.)*

1. Open PowerShell inside the `ZanoWatcher` folder and run:
   ```powershell
   .\bin\simplewallet.exe --offline-mode --generate-new-auditable-wallet=my_auditable.wallet
   ```
2. Back up your 26-word recovery phrase (`show_seed`) and copy the printed **`tracking seed`** (`aZx...:<64-hex-view-key>:<timestamp>`).
3. Paste **only the Tracking Seed** into ZanoWatcher.

### Option 3: Import Already-Exported Watch-Only File
If you previously exported a watch-only `.wallet` file using `save_watch_only`, select **Watch-Only File** and locate it via **`Scan All Drives`** or **`Browse`**.

*See also: [Official Zano Auditable Wallets Docs](https://docs.zano.org/docs/use/wallet-features/auditable-wallets) and [CLI Wallet Guide](https://docs.zano.org/docs/use/wallets/cli-wallet/using-cli-wallet).*

---

## Quick Start (Running from Source)

Requirements: **Windows 10/11 (64-bit)** and **Python 3.11+**.

```powershell
git clone https://github.com/Arefgh72/ZanoWatcher.git
cd ZanoWatcher
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
python -m app.main
```

Optional CLI flag to launch directly minimized to the System Tray:
```powershell
python -m app.main --minimized
```

---

## Building the Portable Windows Release

```powershell
.\build_portable.bat
```

---

## Running Unit Tests

```powershell
python -m pytest -v
```

---

## Privacy & Public Node Notice

- Zano's public development nodes (`37.27.100.59:10500`) are provided for convenience and testing; availability is not guaranteed. Running your own local or VPS Zano daemon (`zanod`) is recommended for maximum reliability and privacy.
- Note that when watching an **Auditable Tracking Seed** (`aZx...`), transactions received by that wallet do not use Ring Signature decoys by design, and a remote daemon learns which view-key requests blocks (use a local node or Tor/VPN if network-level metadata matters).

---

## License

Released under the [MIT License](LICENSE).  
This project is an independent community tool and is not officially affiliated with the Zano core team.
