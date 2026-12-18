#!/usr/bin/env bash
# Deploy the epaper display client (epaper/) and its systemd units to pi0wh.
#
# Usage: ./scripts/deploy.sh [target-host]
#   target-host defaults to dr@192.168.1.79 (pi0wh on LAN)
#
# Scope: this repo only owns the e-ink display. The balance snapshot service
# (ai-balance-service, http://127.0.0.1:4120) lives in its own checkout on
# pi0wh and is NOT touched here.
set -euo pipefail

TARGET="${1:-dr@192.168.1.79}"
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

echo "== sync epaper/ -> ${TARGET}:/home/dr/epaper-balance/epaper/"
rsync -az --delete \
  --exclude __pycache__ --exclude '*.png' \
  "${REPO_DIR}/epaper/" "${TARGET}:/home/dr/epaper-balance/epaper/"

echo "== install epaper systemd units"
for unit in epaper-balance.service epaper-balance.timer; do
  scp -q "${REPO_DIR}/systemd/${unit}" "${TARGET}:/tmp/${unit}"
done
ssh "${TARGET}" 'sudo install -m 644 /tmp/epaper-balance.service /tmp/epaper-balance.timer /etc/systemd/system/ && rm -f /tmp/epaper-balance.service /tmp/epaper-balance.timer && sudo systemctl daemon-reload && sudo systemctl enable epaper-balance.timer && sudo systemctl restart epaper-balance.timer'

echo "== done. Verify on target:"
echo "  curl -s http://127.0.0.1:4120/healthz"
echo "  systemctl list-timers epaper-balance.timer"
echo "  journalctl -u epaper-balance.service -n 20 --no-pager"
