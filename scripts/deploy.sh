#!/usr/bin/env bash
# Deploy only the e-Paper frontend (driver/render + systemd timer) to pi0wh.
#
# The balance backend is the separate ai-balance-service repo/container and is
# intentionally NOT managed here.
#
# Usage: ./scripts/deploy.sh [target-host]
#   target-host defaults to dr@192.168.1.79 (pi0wh on LAN)
set -euo pipefail

TARGET="${1:-dr@192.168.1.79}"
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

echo "== sync epaper files -> ${TARGET}:/home/dr/epaper-balance"
rsync -az --delete \
  --exclude .git --exclude __pycache__ --exclude '*.png' \
  "${REPO_DIR}/epaper/" "${TARGET}:/home/dr/epaper-balance/epaper/"
rsync -az --delete \
  "${REPO_DIR}/systemd/" "${TARGET}:/home/dr/epaper-balance/systemd/"
rsync -az "${REPO_DIR}/README.md" "${TARGET}:/home/dr/epaper-balance/README.md"

echo "== install epaper systemd timer"
for unit in epaper-balance.service epaper-balance.timer; do
  scp -q "${REPO_DIR}/systemd/${unit}" "${TARGET}:/tmp/${unit}"
done
ssh "${TARGET}" 'sudo install -m 644 /tmp/epaper-balance.service /tmp/epaper-balance.timer /etc/systemd/system/ && rm -f /tmp/epaper-balance.service /tmp/epaper-balance.timer && sudo systemctl daemon-reload && sudo systemctl enable --now epaper-balance.timer'

echo "== done. Verify on target:"
echo "  systemctl list-timers epaper-balance.timer"
echo "  journalctl -u epaper-balance.service -n 20 --no-pager"
echo "  curl -s http://127.0.0.1:4120/quota | head"
