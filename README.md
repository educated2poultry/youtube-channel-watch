# YouTube Channel Watch for Linux

A self-hosted channel inventory and availability monitor. Runs continuously as a Linux systemd service, without a YouTube API key. Includes a browser dashboard, saved watchlists, title search, filters, CSV export, same-title matches across watched channels, and optional email alerts.

**Availability alerts are not confirmed copyright strikes or guaranteed advance warnings.** A missing video can mean deletion, privacy changes, restrictions or extraction failures. The program never deletes your videos.

## Install on Ubuntu or Debian

Requires Python 3.10+, systemd, an internet connection and SSH access. These commands run on your Linux server, not your laptop.

```bash
sudo apt-get update
sudo apt-get install -y python3 python3-venv git ca-certificates
# Clone this repository using its GitHub Clone URL, then enter its directory.
sudo bash deploy/install.sh
```

The installer creates a dedicated `youtube-watch` service account, installs code under `/opt/youtube-watch`, and enables the service at boot. Persistent data lives under `/var/lib/youtube-watch`, independently of code updates. It preserves an existing email configuration and saved watch data.

## Open the dashboard

On your own computer, create an SSH tunnel:

```bash
ssh -N -L 8765:127.0.0.1:8765 YOUR_USER@YOUR_SERVER
```

Keep that connection open and visit **http://127.0.0.1:8765** in your browser. If port 8765 is already used locally, choose another port in both the service’s `--port` setting and both port positions in the SSH command, restart the service, then use that port in your browser.

The dashboard deliberately listens only on the server's loopback interface. SSH provides authentication and encrypted remote access. Do not expose the built-in Python HTTP server to the internet; public hosting with domain login and a reverse proxy is not included.

1. Enter a channel URL, @handle or UC channel ID.
2. Leave **No API key (public pages)** selected and scan it.
3. Choose a 1, 6, 12 or 24-hour interval, then click **Watch scanned channel**.
4. Scan and watch reference channels separately. To see matches with your own uploads, save your own channel too.
5. Pause/resume watches or run a check immediately from the dashboard.

Closing your browser, SSH tunnel or laptop does **not** stop server monitoring. The Linux service must remain running and connected to the internet. Watches resume after a reboot and overdue checks run. Browser desktop notifications require an open page, but configured email alerts do not.

## Email alerts without an open browser

No real notifications are sent until you configure your own SMTP provider and recipient:

```bash
sudoedit /etc/youtube-watch.env
```

Uncomment and fill the settings from `deploy/server.env.example`, then:

```bash
sudo systemctl restart youtube-watch
```

Port 587 uses STARTTLS; port 465 uses implicit TLS. Certificate verification is enabled. Credentials stay in the root-readable server environment file and are excluded from Git. Do not paste passwords into issues or commit them.

Alerts are saved before delivery. Pending alerts are sent in groups of up to 20; failures retry after five minutes and appear in the dashboard. Enabling email later sends previously unsent alerts as well. SMTP acceptance does not guarantee inbox delivery. A crash after sending but before saving its receipt can cause a duplicate email (at-least-once delivery).

## Detection behavior

- Public channel tabs are enumerated through yt-dlp, with no video/audio downloads and no cookies or owner login.
- An old video must be absent from two completed checks before a direct-link check is attempted.
- If its saved link still exposes metadata, no alert is generated. Otherwise the alert describes removed/private/restricted or inconclusive access accurately.
- Empty results, network failures and large listing changes are marked incomplete, preserving the old baseline. Individual alerts are suppressed if more than 10 videos AND more than 30% of the baseline disappear at once. Review these status messages manually.
- Same-title candidates normalize full titles for case, punctuation and spacing. They are not audio fingerprints or fuzzy song matches.
- Newly listed videos are added automatically. Returning videos reset their missing counters. Historical alerts remain in the log.
- A six-hour schedule can take roughly 6–12 hours to detect a change, plus processing and network delays. It cannot predict takedowns.

YouTube can block server/datacenter IP addresses or change page behavior. Failed checks do not imply removals. Sign-in challenges are not bypassed. Check channel status as well as alerts.

## Inventory and limitations

Title, URL, date, views, duration and description are recorded where available. No-key listings may omit dates, views or descriptions; blanks mean unknown. Date and minimum-view filters exclude unknown values. Search covers metadata, not transcripts or audio. CSV exports all filtered rows, not just the displayed page, and escapes spreadsheet formulas.

Shorts are marked **Shorts candidate** for non-live videos lasting 1–180 seconds. This includes ordinary short videos. Livestream/archive labels depend on available metadata. Private/unlisted owner inventory is not supported.

The optional official API mode can supply richer metadata. Enable YouTube Data API v3 in Google Cloud and enter a restricted API key; it remains in memory. Watching currently uses no-key mode, so scan in that mode before saving a watch. No OAuth flow is implemented.

Copyright notices in your own YouTube Studio and emails remain the authoritative signals. Deleting after a strike generally does not clear it; scheduled takedowns sometimes provide seven days to act, but this is not universal.

## Operate, update and back up

```bash
sudo systemctl status youtube-watch
sudo journalctl -u youtube-watch -n 100 --no-pager
sudo systemctl restart youtube-watch
sudo systemctl stop youtube-watch
```

To update this code, pull changes in your clone and rerun `sudo bash deploy/install.sh`. For a YouTube extraction breakage, update yt-dlp separately:

```bash
sudo /opt/youtube-watch/.venv/bin/pip install --upgrade yt-dlp
sudo systemctl restart youtube-watch
```

The requirements file pins the initially tested yt-dlp version; rerunning the installer reinstalls that pin. Update the pin when adopting a newly tested release.

Back up `/var/lib/youtube-watch/watch-data.json` and `/etc/youtube-watch.env` securely. Stop the service before restoring data. A file lock prevents two instances from writing the same data directory. Corrupt saved data is not silently overwritten. Alert history is retained without automatic pruning; monitor disk usage for long-lived installations.

## Run without systemd (development)

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python inventory.py --no-browser --port 8765 --data-dir ./data
```

## Tests

```bash
python3 -m unittest discover -s . -v
node --check app.js
bash -n deploy/install.sh
```

GitHub Actions runs these checks on Ubuntu. Tests use fixtures and do not send emails or create real watches. Live no-key metadata extraction was smoke-tested during development. A full Linux deployment and SMTP delivery require your server and SMTP settings.

## Sources

- [yt-dlp](https://github.com/yt-dlp/yt-dlp)
- [YouTube Data API setup](https://developers.google.com/youtube/data/getting-started)
- [YouTube copyright strike explanation](https://support.google.com/youtube/answer/2814000)
