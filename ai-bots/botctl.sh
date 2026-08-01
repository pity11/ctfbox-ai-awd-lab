#!/usr/bin/env bash
set -euo pipefail

SERVICE=ctfbox-ai-bots.service

case "${1:-status}" in
  start)
    systemctl start "$SERVICE"
    ;;
  stop)
    systemctl stop "$SERVICE"
    ;;
  restart)
    systemctl restart "$SERVICE"
    ;;
  status)
    systemctl status "$SERVICE" --no-pager
    ;;
  logs)
    journalctl -u "$SERVICE" -n "${2:-100}" --no-pager
    ;;
  reset-state)
    if systemctl is-active --quiet "$SERVICE"; then
      echo "stop $SERVICE before resetting state" >&2
      exit 1
    fi
    find /opt/ctfbox-lab/ai-bots/state -maxdepth 1 -type f -name 'team-*.json' -delete 2>/dev/null || true
    ;;
  *)
    echo "usage: $0 {start|stop|restart|status|logs [N]|reset-state}" >&2
    exit 2
    ;;
esac
