# termux-airdrop-agent

AI Web Task Agent for **Termux + Telegram + GitHub**.

Tujuan: bantu **scan → classify → plan → execute** tugas/quest/misi airdrop secara semi-otomatis di HP (Termux), dikontrol lewat Telegram. Login session disimpan; OTP/2FA di-pause dan minta input user.

> ⚠️ **Safe mode ON by default.** Agent **tidak** menandatangani transaksi wallet, tidak kirim seed/private key, tidak purchase. Task risky butuh `/approve`.

## Architecture

```
AI WEB TASK AGENT
        │
 SESSION MANAGER ── invalid? ──► LOGIN MANAGER (email/pass → OTP pause via Telegram)
        │
   TASK SCANNER → TASK CLASSIFIER → AUTO | MANUAL | UNSUPPORTED
        │
   AI REQUIREMENT ANALYSIS → TASK PLANNER → SAFETY CHECK → TASK EXECUTOR
        │                                      (click/input/scroll)
   VERIFY RESULT → retry / manual / done
        │
   STATUS MANAGER → TASK DATABASE → NEXT TASK
        │
   TELEGRAM BOT (control + notify)
```

## Features

- Telegram bot control (`/scan`, `/run`, `/login`, `/otp`, `/approve`, …)
- Persistent browser session (Playwright storage state)
- OTP / 2FA pause → user kirim `/otp 123456`
- Task classifier: auto / manual / unsupported
- Planner: heuristic + optional LLM (OpenAI / OpenRouter / Groq)
- Safety gate (block wallet sign / pay / seed)
- SQLite task DB + screenshots
- Termux install script

## Quick start (Termux)

```bash
pkg install -y git python
git clone https://github.com/sixdevilxd/termux-airdrop-agent.git
cd termux-airdrop-agent
bash scripts/install_termux.sh
nano .env   # isi token & id
source .venv/bin/activate
python main.py bot
```

Atau:

```bash
bash scripts/run_bot.sh
```

## .env yang wajib diisi

Copy dari `.env.example`:

| Key | Wajib | Keterangan |
|-----|-------|------------|
| `TELEGRAM_BOT_TOKEN` | ✅ | Dari [@BotFather](https://t.me/BotFather) |
| `TELEGRAM_ALLOWED_USER_ID` | ✅ | Numeric id kamu dari [@userinfobot](https://t.me/userinfobot) |
| `TELEGRAM_NOTIFY_CHAT_ID` | optional | Default = allowed user id |
| `DEFAULT_TASK_URL` | recommended | URL quest board default |
| `SITE_EMAIL` / `SITE_PASSWORD` | optional | Bisa login interaktif nanti |
| `LLM_PROVIDER` | optional | `none` \| `openai` \| `openrouter` \| `groq` |
| `OPENAI_API_KEY` / `OPENROUTER_API_KEY` / `GROQ_API_KEY` | optional | Sesuai provider |
| `SAFE_MODE` | recommended | `true` |
| `HEADLESS` | recommended | `true` di Termux |
| `MAX_RETRIES` | optional | default `3` |
| `SCAN_INTERVAL_SEC` | optional | default `60` |
| `HTTP_PROXY` / `HTTPS_PROXY` | optional | Jika pakai proxy |

**Jangan commit file `.env`.**

## Telegram commands

| Command | Fungsi |
|---------|--------|
| `/status` | Status agent + counters |
| `/run` | Start auto loop |
| `/stop` | Stop loop |
| `/scan [url]` | Scan quest board |
| `/login [url]` | Login + save session |
| `/otp <code>` | Kirim OTP/2FA |
| `/add title \| url` | Tambah task manual |
| `/tasks` | List task |
| `/next` | Proses 1 task |
| `/approve <id>` | Izinkan task risky |
| `/skip <id>` | Skip task |
| `/session` | Cek session state |

## CLI (tanpa Telegram)

```bash
python main.py status
python main.py add "Daily check-in" --url "https://example.com/quest"
python main.py scan "https://example.com/quests"
python main.py next
python main.py loop
```

## Project layout

```
termux-airdrop-agent/
├── main.py
├── requirements.txt
├── .env.example
├── config/settings.yaml
├── scripts/install_termux.sh
├── scripts/run_bot.sh
├── data/                 # db, sessions, screenshots (gitignored runtime)
└── src/
    ├── agent.py          # orchestrator
    ├── browser.py
    ├── session_manager.py
    ├── login_manager.py
    ├── scanner.py
    ├── classifier.py
    ├── planner.py
    ├── llm.py
    ├── safety.py
    ├── executor.py
    ├── status_manager.py
    ├── telegram_bot.py
    ├── db.py
    ├── models.py
    └── config.py
```

## Safety notes

- Default **SAFE_MODE=true** menolak aksi wallet/payment.
- Captcha / KYC / biometric → `manual` atau `unsupported`.
- Selalu review task sebelum `/approve`.
- Jangan simpan seed phrase di `.env` atau chat.

## Limitations (v0.1)

- Scanner generik (CSS heuristics) — site spesifik mungkin butuh selector custom.
- Playwright di Android/Termux bisa ribet; jika Chromium gagal, pakai device lain atau remote browser.
- Belum ada plugin per-project airdrop (tinggal ditambah di `scanner`/`planner`).

## License

MIT
