# ZanoWatcher

[![Build & Release ZanoWatcher Portable](https://github.com/Arefgh72/ZanoWatcher/actions/workflows/build-release.yml/badge.svg)](https://github.com/Arefgh72/ZanoWatcher/actions/workflows/build-release.yml)

A lightweight, **portable Windows watch-only monitor** for the [Zano](https://zano.org) privacy blockchain.  
ZanoWatcher runs quietly minimized in your Windows System Tray, monitors one or more watch-only wallets on a configurable timer, evaluates deposit & balance targets, and sends real-time notifications via **Windows Toast** and a **user-locked Telegram Bot**.

Download pre-built Windows portable releases from: **[GitHub Releases](https://github.com/Arefgh72/ZanoWatcher/releases)**

> **Strictly Non-Custodial / Watch-Only:** ZanoWatcher never accepts or stores full mnemonic spend seeds. It cannot sign or spend transactions.

---

## Key Features

- **100% Portable Windows App:** Stores all data (`data/vault.enc`, `data/state.json`, `data/wallets/`) alongside `ZanoWatcher.exe` with no registry clutter (optional startup entry uses standard `HKCU` user key).
- **Multi-Wallet Watch-Only Support:**
  - Import **Auditable Tracking Seeds** (`aZx...:<view_key>:<timestamp>`)
  - Import **Watch-Only `.wallet` files** (preserving `.outkey2ki` cleanly with graceful `store` flushes)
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

For transparency and security, this repository does **not** ship compiled Zano binaries. You must place the official `simplewallet.exe` into the `./bin/` folder:

1. **Download Official Zano CLI Release:**
   - Go to [github.com/hyle-team/zano/releases](https://github.com/hyle-team/zano/releases) (or [zano.org/downloads](https://zano.org/downloads)).
   - Download the latest Windows x64 CLI archive: `zano-win-x64-cli-release-v*.zip` (Zano `v2.2.3+` recommended).
2. **Verify Integrity (Strongly Recommended):**
   - Check the official SHA-256 checksum in PowerShell:
     ```powershell
     Get-FileHash .\zano-win-x64-cli-release-*.zip -Algorithm SHA256
     ```
   - Official Zano Build Signer PGP Fingerprint:
     `8095 41D2 C95F 794B 986E 879F A92B 86C2 F79F 971A`  
     ([Verification Guide](https://docs.zano.org/docs/build/how-to-verify-builds))
3. **Place `simplewallet.exe`:**
   - Extract the archive and copy `simplewallet.exe` into `./bin/simplewallet.exe`, **or** launch `ZanoWatcher.exe` and use the built-in Setup Wizard to browse/import and verify its SHA-256 hash automatically.

---

## Step 2: How to Get a Watch-Only Wallet or Tracking Seed

Because Zano encrypts addresses, amounts, and balances on-chain, a plain `Zx...` public address cannot be queried on a block explorer. To monitor a wallet without giving ZanoWatcher any ability to spend funds, choose **one** of these two methods (also built directly into the app's **? Watch-Only Guide**):

### Option A: Auditable Wallet Tracking Seed (`aZx...`) — Recommended
Tracks **both incoming deposits and outgoing spends** accurately.  
*(Note: Standard `Zx...` wallets cannot be converted to auditable; create an auditable wallet and transfer funds to it.)*

1. Open PowerShell inside the `ZanoWatcher` folder (where `./bin/simplewallet.exe` is placed) and create a new auditable wallet:
   ```powershell
   .\bin\simplewallet.exe --offline-mode --generate-new-auditable-wallet=my_auditable.wallet
   ```
2. Set a wallet password when prompted, and back up your 26-word recovery phrase safely (`show_seed`).
3. Copy the **`tracking seed`** printed in the console (`aZx...:<64-hex-view-key>:<timestamp>`).
   * To display it again later, open `my_auditable.wallet` and run `tracking_seed`.
4. Keep `my_auditable.wallet` safe in your main Zano Desktop/CLI wallet, and paste **only the Tracking Seed** into **ZanoWatcher -> Wallets & Targets -> + Add Watch-Only Wallet**.

### Option B: Watch-Only `.wallet` File (From ANY Existing `Zx...` Wallet)
Use this if your funds are already in a standard `Zx...` wallet (CLI or Zano Desktop GUI). It detects **all incoming deposits** safely with zero spend capability.  
*(Limitation: Watch-only files from standard `Zx...` wallets cannot detect external outgoing spends unless `.outkey2ki` key images are synced.)*

1. Locate your existing `.wallet` file (in Zano Desktop GUI, open your wallet -> **Details** to find its file path).
2. Open PowerShell inside the `ZanoWatcher` folder and open your wallet **offline**:
   ```powershell
   .\bin\simplewallet.exe --offline-mode --wallet-file="C:\path\to\your_wallet.wallet"
   ```
3. Enter your wallet password, then export a read-only watch wallet:
   ```text
   save_watch_only my_watchonly.wallet YOUR_WATCH_PASSWORD
   exit
   ```
4. In **ZanoWatcher -> Wallets & Targets -> + Add Watch-Only Wallet -> Watch-Only .wallet File**, browse to `my_watchonly.wallet` and enter `YOUR_WATCH_PASSWORD`.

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

Run the included build script to create a clean portable folder in `dist/ZanoWatcher/`:

```powershell
.\build_portable.bat
```

Package `dist/ZanoWatcher/` together with its `bin/` directory as `ZanoWatcher-Win64-Portable.zip`.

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
