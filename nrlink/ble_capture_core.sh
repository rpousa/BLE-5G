#!/bin/bash
# Core PC, run with sudo: Bluetooth access point for the attach measurement (30 Nov 2026).
#   sudo ./ble_capture_core.sh [seconds]   routing (core_routing.sh), L2CAP listener on hci0 if not running,
#                                          and an HCI capture of hci0 (btmon) for [seconds] (default 600) into logs/attach/
set -u
cd "$(dirname "$(readlink -f "$0")")" || exit 1
[ "$(id -u)" = 0 ] || { echo "run with sudo" >&2; exit 1; }
PY=/home/debian/nxp/venv/bin/python S=${1:-600} OUT=logs/attach
mkdir -p "$OUT"
./core_routing.sh && echo "routing ble+ <-> N3IWF: ok"
if pgrep -f "ble_ip_link.py --listen" >/dev/null; then echo "L2CAP listener: already running"
else
  setsid nohup "$PY" -u ble_ip_link.py --listen --hci 0 > logs/ble_link.log 2>&1 < /dev/null &
  echo $! > logs/pids/ble_link.pid; sleep 3
  pgrep -f "ble_ip_link.py --listen" >/dev/null && echo "L2CAP listener: started (logs/ble_link.log)" || { echo "listener failed:"; tail -5 logs/ble_link.log; }
fi
setsid nohup sh -c "timeout $S btmon -i hci0 -w $OUT/ble_core.btsnoop >/dev/null 2>&1; chown debian:debian $OUT/ble_core.btsnoop" </dev/null >/dev/null 2>&1 &
sleep 1; pgrep -f "btmon -i hci0" >/dev/null && echo "btmon on hci0: capturing for $S s -> $OUT/ble_core.btsnoop"
