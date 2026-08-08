# termux-airdrop-agent

AI agent di **Termux** + kontrol **Telegram** untuk:

1. **Masuk web tertentu**
2. **Login pakai Gmail + password**
3. **Minta OTP ke kamu** (Telegram `/otp` atau ketik di Termux flow)
4. **Scan misi/quest/task** dan **pahami konteks**
5. **Kerjakan semua** misi yang bisa diotomasi
6. **Report setiap action** ke **Telegram + Termux console**

> ⚠️ **SAFE_MODE=true** default. Agent **tidak** sign wallet, **tidak** kirim seed, **tidak** bayar. Task risky → `/approve`.

Repo: https://github.com/sixdevilxd/termux-airdrop-agent

---

## Alur yang kamu minta

```
/go https://target-site.com/quests
        │
        ▼
 Buka website
        │
        ▼
 Login Gmail + password  (.env SITE_EMAIL / SITE_PASSWORD)
        │
        ▼
 Butuh OTP? ──yes──► PAUSE → kamu kirim /otp 123456
        │
        ▼
 Scan semua misi/quest/task
        │
        ▼
 Pahami konteks tiap misi (heuristic + optional LLM)
        │
        ▼
 Kerjakan satu per satu (click/input/scroll/…)
        │
        ▼
 Tiap action → report Telegram + print Termux
        │
        ▼
 Selesai semua / manual tersisa dilaporkan
```

---

## Setup Termux (pakai Debian + Chromium yang sudah ada)

Kalau di Termux kamu **sudah** punya project lama dengan **Debian (proot)** + **Chromium**, agent ini **tidak** download browser baru. Tinggal deteksi path-nya.

```bash
pkg install -y git python
git clone https://github.com/sixdevilxd/termux-airdrop-agent.git
cd termux-airdrop-agent
bash scripts/install_termux.sh          # auto-detect chromium
bash scripts/detect_chromium.sh         # cek path
nano .env                               # isi token + gmail + CHROMIUM_PATH kalau perlu
source .venv/bin/activate
python main.py bot
```

### Chromium dari Debian proot

**Opsi A — jalan dari Termux, pakai binary rootfs Debian:**
```bash
bash scripts/detect_chromium.sh
# copy path yang ketemu ke .env:
# CHROMIUM_PATH=/data/data/com.termux/files/usr/var/lib/proot-distro/installed-rootfs/debian/usr/bin/chromium
```

**Opsi B — jalanin agent di dalam Debian (paling stabil kalau Chromium cuma di proot):**
```bash
bash scripts/run_inside_debian.sh bot
# atau
PROOT_DISTRO=ubuntu bash scripts/run_inside_debian.sh mission https://site/quests
```

Di dalam Debian, pastikan:
```bash
apt update && apt install -y chromium python3 python3-venv
```

---

## `.env` yang harus diisi

| Key | Wajib | Isi |
|-----|-------|-----|
| `TELEGRAM_BOT_TOKEN` | ✅ | @BotFather |
| `TELEGRAM_ALLOWED_USER_ID` | ✅ | @userinfobot |
| `SITE_EMAIL` | ✅ untuk auto-login | **Gmail** / email login site |
| `SITE_PASSWORD` | ✅ untuk auto-login | Password |
| `CHROMIUM_PATH` | recommended | path chromium existing (auto-detect bisa isi sendiri) |
| `DEFAULT_TASK_URL` | recommended | URL quest board |
| `SAFE_MODE` | recommended | `true` |
| `HEADLESS` | recommended | `true` |
| `LLM_PROVIDER` | optional | `none` / `openai` / `openrouter` / `groq` |
| `OPENAI_API_KEY` dll | optional | biar AI lebih ngerti konteks misi |

Jangan commit `.env`.

---

## Cara pakai (paling gampang)

### A) Via Telegram (disarankan)

1. Jalankan di Termux: `python main.py bot`
2. Di Telegram:
   ```
   /go https://example.com/quests
   ```
3. Kalau agent minta OTP:
   ```
   /otp 123456
   ```
4. Lihat report live di chat + di layar Termux.

### B) Via Termux saja

```bash
python main.py mission https://example.com/quests
# OTP: agent akan pause; di mode bot lebih enak karena /otp
```

Kalau mau isi email/pass sekali jalan:

```bash
python main.py mission https://example.com/quests \
  --email kamu@gmail.com --password 'rahasia'
```

---

## Perintah Telegram

| Command | Fungsi |
|---------|--------|
| **/go `<url>`** | Full flow: buka → login Gmail → OTP → scan → pahami → kerjakan semua |
| `/doall` | Kerjakan sisa task auto |
| `/otp <code>` | Kirim OTP/2FA |
| `/login email\|pass\|url` | Login manual |
| `/scan [url]` | Scan saja |
| `/next` | Satu task |
| `/tasks` | List |
| `/approve <id>` | Izinkan risky |
| `/skip <id>` | Skip |
| `/status` | Status |
| `/stop` | Stop |

---

## Report

Setiap action agent:

- **Termux**: print timestamp + step  
- **Telegram**: pesan (kadang + screenshot)

Contoh:

```
[14:02:11] ▶️ [1] PHASE: START MISSION — https://...
[14:02:12] 🔐 [2] Buka website
[14:02:15] 🔐 [3] Isi email/Gmail — kamu@gmail.com
[14:02:18] ⏳ [4] OTP / 2FA dibutuhkan
[14:03:01] 🔎 [5] Scan misi/quest/task
[14:03:05] 🧠 [6] Pahami konteks: Daily check-in
[14:03:08] ▶️ [7] CLICK — button Check-in
[14:03:10] ✅ [8] Misi selesai: Daily check-in
```

---

## Catatan penting

- Layout tiap airdrop beda → scanner generik. Kalau site spesifik, bilang nanti ditambahin plugin selector.
- **Browser:** pakai Chromium Debian/Termux existing via `CHROMIUM_PATH` — tidak perlu `playwright install`.
- Kalau launch gagal dari Termux host, pakai `scripts/run_inside_debian.sh`.
- Google kadang minta challenge berat (captcha / phone) → itu **manual**, agent pause + report.

## License

MIT
