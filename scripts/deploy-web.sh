#!/usr/bin/env bash
# Builds the web app and puts it where nginx serves it over HTTPS. Run after every change to frontend or deploy.
# Usage: bash scripts/deploy-web.sh
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root"
revision=$(git rev-parse HEAD)
# Refuse the divergent checkout that previously replaced the stock report routes.
if git show-ref --verify --quiet refs/remotes/origin/main && ! git merge-base --is-ancestor origin/main HEAD; then
  echo "운영 UI에 반영된 main 변경을 먼저 통합해 주세요." >&2
  exit 1
fi
if [[ -n $(git status --porcelain -- frontend deploy scripts/deploy-web.sh) ]]; then
  echo "배포할 화면과 배포 설정을 커밋한 후 실행해 주세요." >&2
  exit 1
fi
cd "$root/frontend"
env -u VITE_DEMO npm run build
install -d /var/www/stockpilot
printf '%s\n' "$revision" >dist/revision.txt
rsync -a dist/assets/ /var/www/stockpilot/assets/
rsync -a --delay-updates --delete-delay dist/ /var/www/stockpilot/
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
