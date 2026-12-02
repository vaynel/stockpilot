#!/usr/bin/env bash
set -euo pipefail

rule=(
    -p tcp ! -s "${ES_PEER_IPV4:?}"
    -m conntrack --ctstate NEW --ctdir ORIGINAL
    --ctorigdst "${ES_HOST_IPV4:?}" --ctorigdstport 9300
    -m comment --comment stockpilot-es-peer
    -j DROP
)

case "${1:-}" in
    start)
        if ! /usr/sbin/iptables -w -C DOCKER-USER "${rule[@]}" 2>/dev/null; then
            /usr/sbin/iptables -w -I DOCKER-USER 1 "${rule[@]}"
        fi
        ;;
    stop)
        if /usr/sbin/iptables -w -C DOCKER-USER "${rule[@]}" 2>/dev/null; then
            /usr/sbin/iptables -w -D DOCKER-USER "${rule[@]}"
        fi
        ;;
    *)
        exit 2
        ;;
esac
