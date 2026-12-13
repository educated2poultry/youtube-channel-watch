#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")/.."
if [[ $(id -u) -ne 0 ]]; then
  echo 'Run this installer with sudo on a Linux server.' >&2
  exit 1
fi
command -v systemctl >/dev/null
command -v python3 >/dev/null
if ! id youtube-watch >/dev/null 2>&1; then
  useradd --system --home-dir /var/lib/youtube-watch --shell /usr/sbin/nologin youtube-watch
fi
install -d -m 755 /opt/youtube-watch
for file in inventory.py watch.py notify.py index.html app.js style.css requirements.txt; do
  install -m 644 "$file" "/opt/youtube-watch/$file"
done
python3 -m venv /opt/youtube-watch/.venv
/opt/youtube-watch/.venv/bin/pip install -r /opt/youtube-watch/requirements.txt
install -m 644 deploy/youtube-watch.service /etc/systemd/system/youtube-watch.service
if [[ ! -f /etc/youtube-watch.env ]]; then
  install -m 600 deploy/server.env.example /etc/youtube-watch.env
fi
systemctl daemon-reload
systemctl enable youtube-watch
systemctl restart youtube-watch
systemctl --no-pager status youtube-watch
