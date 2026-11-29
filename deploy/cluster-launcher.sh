#!/bin/sh
# AgentFleet v5 cluster launcher: the supervised deployment route for
# machines without a working systemd user bus (this VM is one:
# `systemctl --user` answers "Failed to connect to bus"). On a host
# with systemd, prefer a unit modelled on deploy/agentfleet.service.
#
# Usage:
#   deploy/cluster-launcher.sh start|stop|status [ROOT] [NODES]
#
# ROOT is the deployment directory (default ./agentfleet-cluster-live):
# it holds the pidfile, the cluster log, the per-node store
# directories, the coordinator store, coordinator.json (API URL and
# operator token), and secret.txt (the cluster secret, mode 600,
# generated on first start if absent). Nothing is written outside
# ROOT and the repo.
set -eu

CMD="${1:-status}"
ROOT="${2:-./agentfleet-cluster-live}"
NODES="${3:-3}"
REPO="$(cd "$(dirname "$0")/.." && pwd)"
PIDFILE="$ROOT/cluster.pid"
LOG="$ROOT/cluster.log"

_health() {
    python3 - "$ROOT" <<'PYEOF'
import json, os, sys, urllib.request
root = sys.argv[1]
try:
    with open(os.path.join(root, "coordinator.json")) as f:
        info = json.load(f)
    with urllib.request.urlopen(info["url"] + "/health", timeout=5) as r:
        print(r.read().decode())
except Exception as e:
    print(f"health check failed: {e}")
    sys.exit(1)
PYEOF
}

case "$CMD" in
    start)
        mkdir -p "$ROOT"
        if [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
            echo "already running (pid $(cat "$PIDFILE"))"
            exit 0
        fi
        if [ ! -f "$ROOT/secret.txt" ]; then
            (umask 077; head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n' \
                > "$ROOT/secret.txt")
        fi
        AGENTFLEET_SECRET="$(cat "$ROOT/secret.txt")" \
            nohup python3 "$REPO/cluster.py" --nodes "$NODES" --root "$ROOT" \
            >> "$LOG" 2>&1 &
        echo $! > "$PIDFILE"
        echo "started (pid $(cat "$PIDFILE"), root $ROOT, log $LOG)"
        ;;
    stop)
        if [ ! -f "$PIDFILE" ]; then
            echo "not running (no pidfile)"
            exit 0
        fi
        PID="$(cat "$PIDFILE")"
        if kill -0 "$PID" 2>/dev/null; then
            kill -TERM "$PID"
            for _ in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20; do
                kill -0 "$PID" 2>/dev/null || break
                sleep 0.5
            done
            if kill -0 "$PID" 2>/dev/null; then
                echo "pid $PID did not stop on SIGTERM; leaving it alone"
                exit 1
            fi
        fi
        rm -f "$PIDFILE"
        echo "stopped (pid $PID)"
        ;;
    status)
        if [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
            echo "running (pid $(cat "$PIDFILE"), root $ROOT)"
            _health || true
        else
            echo "not running"
        fi
        ;;
    *)
        echo "usage: $0 start|stop|status [ROOT] [NODES]" >&2
        exit 2
        ;;
esac
