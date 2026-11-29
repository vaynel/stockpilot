#!/usr/bin/env bash
# Builds the web app and puts it where nginx serves it over HTTPS. Run after every change to frontend or deploy.
# Usage: bash scripts/deploy-web.sh
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root/frontend"
env -u VITE_DEMO npm run build
install -d /var/www/stockpilot
rsync -a --delete dist/ /var/www/stockpilot/
# nginx workers cannot read /etc/stockpilot-tls, so the public certificate of the authority is copied out.
install -m 644 /etc/stockpilot-tls/ca.crt /var/www/stockpilot-ca.crt
install -m 644 "$root/deploy/nginx-headers.conf" /etc/nginx/snippets/stockpilot-headers.conf
install -m 644 "$root/deploy/nginx-proxy.conf" /etc/nginx/snippets/stockpilot-proxy.conf
install -m 644 "$root/deploy/nginx.conf" /etc/nginx/sites-available/stockpilot
ln -sf /etc/nginx/sites-available/stockpilot /etc/nginx/sites-enabled/stockpilot
rm -f /etc/nginx/sites-enabled/default
nginx -t
systemctl reload nginx
echo "deployed: https://$(hostname -I | cut -d' ' -f1)/"
