# TXT Extractor

Telegram bot that logs into online course apps, returns every link of a batch as a `.txt`, then sends videos as playable mp4 and PDFs as documents.

55+ Appx hosts, ClassPlus, Khan GS, Physics Wallah, Careerwill, Exampur.

## Features

- Appx engine v2 (folder) and v3 (live course), two-way automatic fallback
- Custom mode `/appx <host>`
- ClassPlus org code + OTP or token, PW mobile + OTP or token, Khan GS, Careerwill, Exampur
- Auto token capture: kisi user ke login se host admin ke liye khul jaata hai
- Video pipeline: HLS/mp4 -> mp4 via ffmpeg, `supports_streaming`, Telegram me playable
- PDF pipeline: direct download as document
- Per-extraction options: batch name, quality 360/480/720/1080, thumbnail, footer
- De-duplicated output, sanitised filenames, auto cleanup
- Premium on MongoDB, force-sub, admin audit logs
- Cache, hard timeouts, per-chat locks, rate limiting
- Health endpoint with DB watchdog
- Verification tooling: `check_hosts`, `verify_api`, `free_probe`

## Layout
## Environment variables

| Key | Required | Default | Notes |
|---|---|---|---|
| API_ID | yes | - | my.telegram.org |
| API_HASH | yes | - | my.telegram.org |
| BOT_TOKEN | yes | - | @BotFather |
| SESSION_STRING | no | - | 2 GB uploads |
| OWNER_ID | recommended | 0 | auto sudo |
| SUDO_USERS | no | - | space separated |
| MONGO_URL | yes | - | Atlas SRV |
| MONGO_DB | no | txt_extractor | database |
| CHANNEL_ID | no | 0 | force-sub |
| LOG_CHANNEL | no | same | extraction log |
| PREMIUM_LOGS | no | same | premium audit |
| PREMIUM_MODE | no | 0 | 1 = paid only |
| GUEST_MODE | no | 1 | admin bina login |
| AUTO_TOKEN | no | 1 | login token auto save |
| FREE_FOR_ALL | no | 0 | 1 = token sabke liye |
| MEDIA_MODE | no | 1 | video/pdf pipeline |
| MEDIA_TIMEOUT | no | 1800 | per media cap |
| MEDIA_LIMIT | no | 10 | videos, 0 = all |
| PDF_LIMIT | no | 0 | pdfs, 0 = all |
| MAX_UPLOAD_MB | no | 50 | 2048 with session |
| MEDIA_MAX_MB | no | 50 | per file cap |
| WORKERS | no | 60 | pyrogram workers |
| PORT | no | 8080 | host injects |
| ASK_TIMEOUT | no | 300 | input wait |
| EXTRACT_TIMEOUT | no | 900 | extraction cap |
| RATE_LIMIT | no | 15 | /start cooldown |
| CACHE_TTL | no | 30 | cache minutes |
| PREVIEW_COUNT | no | 8 | preview links |

## Deploy on Render

1. Fork the repo.
2. MongoDB Atlas free M0, db user, Network Access `0.0.0.0/0`, copy SRV.
3. Render -> New -> Blueprint -> pick fork. `render.yaml` auto-detected.
4. Fill every `sync: false` variable.
5. Deploy, `/healthz` green.
6. UptimeRobot HTTP monitor on `https://<service>.onrender.com/healthz`, 5 min. 503 = MongoDB down.

Free plan: 512 MB RAM, ephemeral disk, `MEDIA_LIMIT=10` rakho.

## Docker

```bash
git clone https://github.com/<you>/TXT-EXTRACTOR && cd TXT-EXTRACTOR
cp .env.example .env && nano .env
docker build -t txt-extractor .
docker run -d --restart unless-stopped --env-file .env -p 8080:8080 txt-extractor
```

## VPS

```bash
sudo apt update && sudo apt install -y git python3-pip ffmpeg aria2
git clone https://github.com/<you>/TXT-EXTRACTOR && cd TXT-EXTRACTOR
pip3 install -r requirements.txt
cp .env.example .env && nano .env
python3 bot.py
```

### systemd

```ini
[Unit]
Description=TXT Extractor
After=network.target

[Service]
WorkingDirectory=/root/TXT-EXTRACTOR
EnvironmentFile=/root/TXT-EXTRACTOR/.env
ExecStart=/usr/bin/python3 bot.py
Restart=always

[Install]
WantedBy=multi-user.target
```

## Heroku

```bash
heroku create
heroku stack:set container
heroku config:set API_ID=... API_HASH=... BOT_TOKEN=... OWNER_ID=... MONGO_URL=...
git push heroku main
heroku ps:scale web=1
```

## Koyeb / Railway

Repo connect, env vars, start `python bot.py`, health `/healthz`.

## Commands

**User:** `/start`, `/appx <host>`, `/howto`, `/plans`, `/myplan`, `/video <link>`, `/help`

**Admin:** `/add_premium`, `/remove_premium`, `/chk_premium`, `/broadcast`, `/stats`, `/status`, `/eval`, `/sh`, `/checkhosts`, `/freecheck`, `/settoken`, `/deltoken`, `/hosttokens`

## Flow

1. Platform choose.
2. Login (ya saved token / admin guest).
3. Course ID.
4. `.txt` link extraction.
5. Batch name -> quality -> thumbnail -> footer.
6. Videos mp4 me, PDFs document me, chapter order.
7. Upload limits.

| Setup | Cap |
|---|---:|
| sirf bot token | 50 MB |
| SESSION_STRING | 2048 MB |

## Session

```bash
pip install pyrofork
python - <<'PY'
from pyrogram import Client
api_id = int(input("api_id: "))
api_hash = input("api_hash: ")
with Client("gen", api_id=api_id, api_hash=api_hash, in_memory=True) as c:
    c.send_message("me", "ok")
    print(c.export_session_string())
PY
```

Alt account behtar hai.

## Verification gate

```bash
python tools/verify_api.py --only <key>  # PASS
python tools/verify_api.py               # usable == total
```

`--prune` se failing keys hatao. Asli account se `/appx <host>` -> 5+ links.

## Free check

`python tools/free_probe.py --course 1234` ya `/freecheck <host> <course_id>`. `open = guest`, `gated = token`.

## Adding a platform

`core/apps.py` me ek line:

```python
"mycoaching": ("My Coaching", "mycoachingapi.classx.co.in", 3),
```

## Troubleshooting

| Symptom | Wajah |
|---|---|
| ConfigError: `MONGO_URL` | variable missing |
| host is not reachable | host down |
| No courses found | galat creds |
| No links found | batch khali ya API badla |
| Video Fail | link expire / 403 |
| Video Skip | `MEDIA_MAX_MB` se bada |

## Notes

- Files `downloads/` me, send hote hi delete.
- Session in-memory, restart par re-auth.
- Cache hit par videos nahi jaate.
- `verified` sirf confirmed host par.
