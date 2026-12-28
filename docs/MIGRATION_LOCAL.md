# MIGRATION_LOCAL — Move Language_Buddy to a home server

This runbook records the December 2026 move from Windows Docker Desktop to a
Lenovo V520s running Ubuntu Server 24.04 LTS. It also covers moving from an
existing Linux Docker host to a new one. The destination starts in Telegram
polling mode, which requires outbound internet access but no domain, public
ports, or reverse proxy. Public HTTPS and webhooks are a separate step.

## 1. Install Ubuntu Server on the destination

The original target was a Lenovo V520s (type 10NM, i3-7100, 8 GB RAM, wired
Ethernet) with a reused 256 GB SATA SSD. The bot uses an external LLM API; it
doesn't need a dedicated GPU.

1. Download the [Ubuntu Server 24.04 LTS](https://ubuntu.com/download/server)
   AMD64 ISO (AMD64 also covers Intel). Use **balenaEtcher → Flash from file**
   to write it to a USB drive. Double-check the target: flashing erases it.
   If Windows offers to format the USB afterward, cancel.
2. Connect the destination to the router by Ethernet and attach a monitor and
   keyboard. On the Lenovo, tap **F12** at startup, select the UEFI USB entry,
   and choose **Try or Install Ubuntu Server**.
3. Use the standard install, wired DHCP, the default package mirror, and no
   proxy unless your network requires one. Set a hostname, username, and
   password. Select **Install OpenSSH server**. No featured snaps are needed.
4. Choose **Use an entire disk** and verify the target SSD before confirming:
   this erases the selected disk. On the Lenovo the 256 GB SanDisk showed as
   about 238 GiB; the roughly 58 GiB Kingston was the installer USB.
   With guided LVM, the installer initially gave `/` 100 GiB. To use the rest
   for `/`, edit `ubuntu-lv` under **Used devices**, set the size to the maximum
   offered (about 235 GiB on this drive), and keep ext4 and mount point `/`.
   Leave `/boot` and `/boot/efi` alone. A fully allocated disk or volume group
   may disappear from **Available devices**.
5. Wait for the **Installation complete!** heading, select **Reboot Now**, and
   remove the USB when prompted. At the text login prompt, sign in and run
   `hostname -I` to find the LAN address.

## 2. Connect over SSH and install Docker

From your main computer on the same LAN, replace `YOUR_USER` and `SERVER_IP`
with the Ubuntu username and LAN IP:

```powershell
ssh YOUR_USER@SERVER_IP
```

Verify the host key on first connection. Run the following in the **Ubuntu
SSH session**, then reconnect after the reboot. The monitor can stay at the
login prompt; local login isn't required for SSH or Docker.

```bash
sudo apt update
sudo apt upgrade
sudo reboot
```

Install Docker Engine and Compose from the
[official Docker Ubuntu repository](https://docs.docker.com/engine/install/ubuntu/):

```bash
sudo apt update
sudo apt install ca-certificates curl git
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc
```

Paste this full block, including `EOF`:

```bash
sudo tee /etc/apt/sources.list.d/docker.sources <<EOF
Types: deb
URIs: https://download.docker.com/linux/ubuntu
Suites: $(. /etc/os-release && echo "${UBUNTU_CODENAME:-$VERSION_CODENAME}")
Components: stable
Architectures: $(dpkg --print-architecture)
Signed-By: /etc/apt/keyrings/docker.asc
EOF
```

```bash
sudo apt update
sudo apt install docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo systemctl enable --now docker
sudo docker run --rm hello-world
sudo docker compose version
```

Look for `Hello from Docker!` and a Compose version. The commands below use
`sudo` on Ubuntu as in the original setup.

## 3. Clone the code and prepare private configuration

Commit and push any application changes you want to migrate. On Ubuntu, clone
the same revision as the source. The original migration used GitHub over SSH;
the SSH key for GitHub is separate from the login to Ubuntu. Use your own
repository URL if different.

```bash
git clone git@github.com:AmadeusOnBongos/Language_Buddy.git Language_Buddy
cd Language_Buddy
git log -1 --oneline
ls Dockerfile docker-compose.yml
```

Create `.env` on the destination (leave an existing file in place):

```bash
(umask 077; cp -n .env.example .env)
chmod 600 .env
nano .env
sudo docker compose config --quiet
```

Enter the existing Telegram token and a valid key for the configured LLM
provider. Carry over any model, schedule, and `TIMEZONE` settings. Keep the
source `RAG_COLLECTION_NAME` and `EMBEDDING_MODEL` so the restored Chroma
collection remains usable. Set `BOT_MODE=polling` for the first boot.
Use `SESSION_GAP_MINUTES=30` for the conversation-based scheduler unless you
want a different quiet period. Older `.env` files may explicitly set `15`;
the new code default will not override it.
Compose sets the database URL inside the bot from `POSTGRES_*` and mounts
`/data`; the source machine's host database address isn't used. `config
--quiet` checks Compose configuration without displaying credentials or
validating them against Telegram or the LLM provider.

**Keep the destination bot stopped until both restores are done.** Git moves
the code; it doesn't move `.env` or the two Docker data volumes.

## 4. Back up the source

Run the commands for your **old host** from its project folder. Stop the old
bot before taking either backup and leave it stopped during cutover. Only one
poller should use the Telegram token. Keep the original volumes as a fallback.

The two files are:

| File | Contents |
| --- | --- |
| `language-buddy.dump` | Logical Postgres backup: sessions, exchanges, errors, LLM calls, and proactive-message records |
| `bot-data.tar.gz` | `chroma_data/` (including its index files) and `chat_id.txt` (proactive destination) |

Postgres history is used for proactive topic context; Chroma memory is used
for ordinary reply recall. Restoring one does not substitute for the other.
On newer versions the Postgres dump also carries saved `session_summaries`.
Older dumps without that table still restore normally: startup creates it,
and the bot fills it on demand as check-ins are prepared.

You don't need to copy `fastembed_cache/`; the model downloads on first use
on the new server. Omit `bot.log`: it can contain the Telegram token. The
backups contain private conversation data, so keep them in a private directory.
If `chat_id.txt` is absent on the source, omit it from the `tar` command and
send `/start` after cutover to register the destination.

### Windows source (PowerShell)

Start Docker Desktop if needed. The bot may resume when Docker starts; stop
it before continuing.

```powershell
docker compose stop bot
docker compose ps -a
docker volume ls --filter "label=com.docker.compose.project=language_buddy"
```

The original project used `language_buddy_bot_data` and
`language_buddy_postgres_data`. If the filtered list is empty, run
`docker volume ls` and find the existing source volume. Substitute its name
below; a mistyped name can cause Docker to create an empty volume.

```powershell
$backup = Join-Path $env:LOCALAPPDATA 'LanguageBuddyMigration'
New-Item -ItemType Directory -Force $backup | Out-Null

docker compose up -d --wait db
docker compose exec -T db sh -c 'umask 077; pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc -f /tmp/language-buddy.dump'
docker compose cp db:/tmp/language-buddy.dump "$backup\language-buddy.dump"

docker run --rm `
  --mount "type=volume,source=language_buddy_bot_data,target=/data,readonly" `
  --mount "type=bind,source=$backup,target=/backup" `
  postgres:16-alpine `
  tar -czf /backup/bot-data.tar.gz -C /data chroma_data chat_id.txt

Get-Item "$backup\language-buddy.dump", "$backup\bot-data.tar.gz"
```

Stop if any command fails. `docker compose cp` copies the binary dump intact
without relying on how your version of PowerShell redirects binary data.

### Linux source (Bash)

Use the existing Compose project on the old host so that the helper sees its
actual `bot_data` volume. The helper runs `tar`, not the bot entrypoint.

```bash
backup="$HOME/language-buddy-migration-source"
install -d -m 700 "$backup"
umask 077

sudo docker compose stop bot
sudo docker compose up -d --wait db
sudo docker compose exec -T db sh -c \
  'exec pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' \
  > "$backup/language-buddy.dump"
sudo docker compose run --rm --no-deps -T --entrypoint tar bot \
  -czf - -C /data chroma_data chat_id.txt > "$backup/bot-data.tar.gz"

ls -lh "$backup"
```

For comparison after restore, record the source counts while the old
database is running. This command works on both hosts (omit `sudo` on Windows):

```bash
sudo docker compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "SELECT (SELECT count(*) FROM exchanges) AS exchanges, (SELECT count(*) FROM errors) AS errors;"'
```

## 5. Transfer and inspect the backups

On the **new Ubuntu host**, create a private directory:

```bash
install -d -m 700 ~/language-buddy-migration
```

From **Windows PowerShell** on the source, using `$backup` from step 4:

```powershell
scp "$backup\language-buddy.dump" "$backup\bot-data.tar.gz" "YOUR_USER@SERVER_IP:~/language-buddy-migration/"
```

From a **Linux source**, use the same command with `/` in the local paths:

```bash
scp "$backup/language-buddy.dump" "$backup/bot-data.tar.gz" "YOUR_USER@SERVER_IP:~/language-buddy-migration/"
```

Back on the **destination**:

```bash
chmod 600 ~/language-buddy-migration/language-buddy.dump ~/language-buddy-migration/bot-data.tar.gz
ls -lh ~/language-buddy-migration/
tar -tzf ~/language-buddy-migration/bot-data.tar.gz
```

Confirm both files are nonempty and the archive lists `chroma_data/` and,
if present on the source, `chat_id.txt`. Red text in Ubuntu's `ls` usually
just marks the `.tar.gz` as compressed.

## 6. Restore on Ubuntu before starting the bot

From the clone, bring up only Postgres. A fresh database should report
`Did not find any relations.` If there are already tables, pause and identify
the destination data before restoring.

```bash
sudo docker compose up -d --wait db
sudo docker compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "\dt"'
```

```bash
sudo docker compose exec -T db sh -c \
  'exec pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --no-owner --no-privileges --single-transaction' \
  < ~/language-buddy-migration/language-buddy.dump

sudo docker compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "SELECT (SELECT count(*) FROM exchanges) AS exchanges, (SELECT count(*) FROM errors) AS errors;"'
```

Compare those counts to the source before proceeding. The single transaction
prevents a failed restore from committing only part of the backup.

Build the bot image and inspect the destination volume with a temporary
container. If it already contains `chroma_data` or `chat_id.txt`, investigate
before extracting over it.

```bash
sudo docker compose build bot
sudo docker compose run --rm --no-deps -T --entrypoint ls bot -la /data
```

```bash
sudo docker compose run --rm --no-deps -T --entrypoint tar bot \
  -xzf - -C /data < ~/language-buddy-migration/bot-data.tar.gz
```

## 7. Start the new bot and verify the move

```bash
sudo docker compose up -d bot
sudo docker compose ps
```

1. Check startup logs for `Memory store ready. Existing entries:` and compare
   the count with what you expect from the source. Allow time for FastEmbed to
   download its model if the cache is empty.
2. Send a normal Telegram message. The restored `chat_id.txt` means `/start`
   isn't required. Check for a normal reply, a `RAG retrieved ...` log entry,
   and a new Postgres exchange:

   ```bash
   sudo docker compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "SELECT id, created_at, has_errors FROM exchanges ORDER BY id DESC LIMIT 3;"'
   ```

3. Run `sudo reboot`, reconnect over SSH, and check `sudo docker compose ps`
   from the project directory **without** running `compose up` again. Send
   another Telegram message. Docker starts at boot, and the Compose services'
   `restart: unless-stopped` policy brings them back if left running.
4. Send `/next` to check the planned local time. If the restored Postgres
   dump contains a future `proactive_schedule` row for this chat, the bot
   reuses it if it's still inside waking hours. If it is overdue or the
   backup predates the schedule table, startup plans a fresh wait. The
   default waking window is 09:00–22:00 `Europe/Berlin`. Send `/end` to
   verify that a new check-in is scheduled without the 30-minute quiet period.
   Reply to the bot and check `/next` again to verify replacement.

Normal replies, restored data access, and reboot recovery were confirmed on
the Lenovo. Keep the old host stopped and retain backups outside the new
server's SSD. If rolling back before further use, stop the new bot before
starting the old one. If the new host has already handled messages, back up
its data first: the two stores don't sync back to the old host.

### Updating an existing polling deployment

After pulling the new code, set `SESSION_GAP_MINUTES=30` in `.env` if the old
value is still present, then run `sudo docker compose up -d --build bot`.
Startup adds `sessions.ended_at`, `proactive_schedule`, and `session_summaries` if missing. No
volume reset or data restore is needed. Keep the Windows bot stopped.

### Switching the Lenovo to webhooks with Caddy

Use this route on a network that permits inbound HTTPS. On the Lenovo's
current network, Caddy was reachable from the LAN, but TCP 443 timed out
from outside even after forwarding the port. Follow the [ngrok setup](#switching-the-lenovo-to-webhooks-with-ngrok)
for that deployment.

1. Choose a public hostname (a free dynamic DNS hostname is fine). Point its
   `A` record at the home public IPv4 and configure the provider's updater if
   the IP can change. Reserve the Lenovo's LAN IP in the router. Forward
   **TCP 443** to TCP 443 on the Lenovo, and allow it in the server firewall
   if one is active. The supplied Caddyfile uses HTTPS on 443 with no HTTP
   redirect listener; do not forward the bot's internal 8443 or Postgres 5432.
2. Pull the webhook changes on the Lenovo. In the server's `.env`, set
   `WEBHOOK_URL=https://YOUR_HOSTNAME` and `WEBHOOK_SECRET` to a new random
   value (generate one locally with `python3 -c 'import secrets; print(secrets.token_urlsafe(32))'`).
   Leave `WEBHOOK_PORT` at its default unless you need a different private port.
   Start **only** Caddy from the project directory:

   ```bash
   sudo docker compose up -d caddy
   sudo docker compose logs --tail=80 caddy
   ```

3. Open `https://YOUR_HOSTNAME` from a phone on mobile data with Wi‑Fi off.
   A trusted HTTPS connection showing Caddy's `Not found` response confirms
   the inbound route. Only `POST /telegram/webhook` goes to the bot; the root
   URL serves no app content. If the route cannot be made reachable, switch
   to an outbound tunnel rather than starting the bot against an unverified URL.
4. Set `BOT_MODE=webhook` in the server's `.env` and rebuild. This keeps the
   existing Postgres and bot volumes intact:

   ```bash
   sudo docker compose --profile webhook up -d --build
   sudo docker compose logs --tail=80 bot
   ```

Proceed to [webhook verification](#verifying-the-webhook).

### Switching the Lenovo to webhooks with ngrok

Use the [ngrok Linux installation instructions](https://ngrok.com/download/linux)
and save your ngrok authtoken under your regular Lenovo account. `ngrok diagnose`
checks connectivity without opening a public endpoint. A temporary tunnel to a
dummy page on the Lenovo was verified over mobile data. Keep the public TCP 443
forward disabled and Caddy stopped (`sudo docker compose stop caddy`).

Find the assigned development domain in the ngrok dashboard's **Domains**
page. Use that exact HTTPS address in the commands below (replace
`YOUR-ASSIGNED-HOSTNAME`) and in the bot's `WEBHOOK_URL`. The first switch from
foreground ngrok to a service produced a different URL; passing `--url`
explicitly and matching Telegram's registration fixed delivery.

1. In one Lenovo SSH terminal, run:

   ```bash
   ngrok http http://127.0.0.1:8443 --inspect=false --url=https://YOUR-ASSIGNED-HOSTNAME
   ```

   The `Forwarding` line shows the public `https://` address on the left and
   the Lenovo-only destination on the right. `--inspect=false` disables the
   agent's request inspection. Leave this terminal running during the test.
2. In a second terminal connected to the same Lenovo, pull the changes from
   GitHub and open the server's `.env` from the project directory. Set
   `BOT_MODE=webhook` and `WEBHOOK_URL` to the ngrok HTTPS address **without**
   `/telegram/webhook` at the end. Generate a separate value for `WEBHOOK_SECRET`:

   ```bash
   python3 -c 'import secrets; print(secrets.token_urlsafe(32))'
   ```

   Copy the generated value into `.env` and keep it private. Do not use the
   ngrok authtoken or the Telegram bot token for this setting.
3. In the same terminal, start the bot:

   ```bash
   sudo docker compose -f docker-compose.yml -f docker-compose.ngrok.yml up -d --build bot
   sudo docker compose ps bot
   sudo docker compose logs --tail=80 bot
   ```

   The first file defines the normal stack. The second forces webhook mode
   and adds `127.0.0.1:8443`, a port which only programs on the Lenovo can
   reach. The same Compose project keeps the existing data volumes. Look
   for `127.0.0.1:8443->8443/tcp` in `ps` with the default webhook port,
   and `Starting bot in webhook mode` in the logs. Use **both** `-f` options
   whenever you rebuild or recreate the bot for this deployment; `ps`, `logs`,
   `exec`, and `restart` can use the normal Compose file.

Proceed to [webhook verification](#verifying-the-webhook). Once a real
Telegram message gets a reply, move ngrok into a service.

#### Run ngrok automatically with systemd

On the Lenovo, as the same regular user who ran ngrok in the foreground, paste
the following block after replacing `YOUR-ASSIGNED-HOSTNAME`. The service runs
under that user so it can find the existing ngrok credentials. The command
fills in the username and ngrok binary path; the service file does not
contain a token.

```bash
sudo tee /etc/systemd/system/language-buddy-ngrok.service >/dev/null <<EOF
[Unit]
Description=Language Buddy ngrok tunnel
Wants=network-online.target
After=network-online.target

[Service]
User=$(id -un)
ExecStart=$(command -v ngrok) http http://127.0.0.1:8443 --inspect=false --url=https://YOUR-ASSIGNED-HOSTNAME
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF
```

In the first SSH tab, press **Ctrl+C** to stop foreground ngrok. Then run the
following in the other tab. `enable --now` starts the service and enables it
at boot. The local ngrok status endpoint shows the public URL and where it
forwards requests.

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now language-buddy-ngrok
systemctl is-active language-buddy-ngrok
curl -sS --max-time 5 http://127.0.0.1:4040/api/endpoints
```

Expect `active` and the assigned hostname forwarding to
`http://127.0.0.1:8443`. If the service is already running and you edit the
unit, run `sudo systemctl daemon-reload` and
`sudo systemctl restart language-buddy-ngrok` to apply the edit. If you also
changed `WEBHOOK_URL` in the bot's `.env`, recreate the bot so it reads the
new value and registers it with Telegram. A plain `restart` won't reload it:

```bash
sudo docker compose -f docker-compose.yml -f docker-compose.ngrok.yml up -d --no-deps --force-recreate bot
```

After confirming a real Telegram reply with foreground ngrok stopped, send
`/end` and note the time from `/next`. Reboot, reconnect over SSH, and check
`systemctl is-active language-buddy-ngrok`, the endpoint URL, and
`sudo docker compose ps -a bot db` **before** running any `compose up` command.
Send `/next` before a normal message: a still-future time should be restored,
while normal chat replaces it. Then send a normal message to verify replies.
The owner confirmed this sequence on the Lenovo.

### Verifying the webhook

Read Telegram's registration from inside the container without putting the
bot token on the command line:

```bash
sudo docker compose exec -T bot python - <<'PY'
import asyncio
import os
from telegram import Bot

async def main():
    async with Bot(os.environ["TELEGRAM_TOKEN"]) as bot:
        info = await bot.get_webhook_info()
        print("URL:", info.url)
        print("Pending updates:", info.pending_update_count)
        print("Last delivery error:", info.last_error_message)

asyncio.run(main())
PY
```

Confirm the URL uses the expected hostname and ends in `/telegram/webhook`.
Send a Telegram message, check `/next` and `/end`, then restart the bot and
confirm replies and the pending schedule recover. Check waking-hours delivery
and the summary cache separately when the next eligible check-in runs.

The bot now logs to the console. Docker keeps up to three 10 MB log files
per bot or Caddy container. After the cutover succeeds, remove the old log
if it exists with `sudo docker compose exec bot rm -f /data/bot.log`.

### Troubleshooting

Read recent bot logs with the Telegram token redacted:

```bash
sudo docker compose logs --no-color --tail=120 bot 2>&1 |
  sed -E 's/[0-9]{6,}:[A-Za-z0-9_-]{20,}/<TELEGRAM_TOKEN_REDACTED>/g'
```

Review the output for any other secrets or private chat text before sharing.

- **ngrok service is active but Telegram gets no reply:** check
   `curl -sS --max-time 5 http://127.0.0.1:4040/api/endpoints` and compare
   the public URL and destination with [Telegram's registration](#verifying-the-webhook).
   A `Started` journal entry only confirms systemd launched the process.
   Read the tunnel's service logs with
   `sudo journalctl -u language-buddy-ngrok -n 40 --no-pager`.
- **Telegram replies with the generic error; logs show Groq `401 Invalid API
  Key`:** the original migration hit this after Chroma retrieval succeeded.
  Update `LLM_API_KEY` in the server's `.env`, then run
  `sudo docker compose up -d --no-deps --force-recreate bot`. A plain
  `restart` doesn't reload the environment file; recreation keeps the data
   volumes. When using ngrok, use the two-file recreation command above to
   preserve the loopback binding. Send another message to verify.
- **Polling conflict:** check that the old bot and any local Python launcher
  are stopped before retrying.
- **No proactive send:** check `/next` or `Next proactive check-in` in the logs.
  Silence after a restart is expected. Check for `No chat_id saved`, a
  schedule persistence warning, or `Failed to send proactive message`.
  `/start` saves the chat ID and resets short-term state without erasing
  Postgres or Chroma.

See the [Project Guide](PROJECT_GUIDE.md#9-how-docker-is-used-to-deploy) for
background and the [Timeline](TIMELINE.md) for what has been verified and what
is planned next.
