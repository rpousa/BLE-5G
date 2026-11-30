#!/bin/bash
# UE PC, run with sudo: one Bluetooth n3iwue attach, captured (30 Nov 2026).
#   sudo ./ble_capture_ue.sh [seconds]   attaches BLE2 (boards.json ble2 = GLNAOWUSDREB4, hci_bb v8 on the VCOM),
#   starts btmon on it for [seconds] (default 300), then n3iwue2 (IMSI 042) and its ble2 link to the core PC hci0,
#   and waits for the PDU session. Everything stays up afterwards (stop: ./nrlink.sh down --role ue, or by hand).
set -u
cd "$(dirname "$(readlink -f "$0")")" || exit 1
[ "$(id -u)" = 0 ] || { echo "run with sudo" >&2; exit 1; }
PY=/home/debian/nxp/venv/bin/python S=${1:-300} OUT=logs/attach K=2
CORE_BT=A0:C5:89:8D:1C:B9 N3IWF_IP=192.168.70.139 YAML=/home/debian/oai/deploy/nrlink/n3iwue-ue.yaml
U() { sudo -u debian "$@"; }
U mkdir -p "$OUT" logs/n3ue
ONLY=$K ./ble_attach.sh || exit 1
sn=$("$PY" -c "import json; print(json.load(open('boards.json'))['ble$K'])")
addr=$("$PY" -I /home/debian/nxp/hci_probe.py "$sn" --addr 2>/dev/null || true)
[ -n "$addr" ] || addr=$(cat /run/nrlink-ble/btattach-ble$K.addr 2>/dev/null)
h=""; for x in /sys/class/bluetooth/hci*; do n=${x##*/}; timeout 5 hciconfig "$n" </dev/null 2>/dev/null | grep -qi "BD Address: $addr" && h=$n; done
[ -n "$h" ] || { echo "BLE$K ($sn, $addr) is not an adapter"; exit 1; }
echo "BLE$K $sn = $h ($addr)"
setsid nohup sh -c "timeout $S btmon -i $h -w $OUT/ble_ue.btsnoop >/dev/null 2>&1; chown debian:debian $OUT/ble_ue.btsnoop" </dev/null >/dev/null 2>&1 &
sleep 1; echo "btmon on $h: capturing for $S s -> $OUT/ble_ue.btsnoop"
# n3iwue2 config for the Bluetooth path (as nrlink.sh n3ue_conf with --transport ble)
grep -q "IPSecIfaceName: ble$K " logs/n3ue/n3ue$K.yaml 2>/dev/null && echo "n3iwue$K config kept (saved SQN)" || U bash -c "sed -e 's/MSIN: 0000000040/MSIN: 000000004$K/' -e 's/IPSecIfaceName: eth0/IPSecIfaceName: ble$K/' -e 's/IPSecIfaceAddr: 192.168.70.160/IPSecIfaceAddr: 10.70.0.1$K/' -e 's/IkeSaSPI: 0x000000000006f708/IkeSaSPI: 0x000000000006f74$K/' -e 's/IPSecSA3gppControlPlaneSPI: 0x00000002/IPSecSA3gppControlPlaneSPI: 0x0000004$K/' /home/debian/oai/deploy/free5gc/config/n3uecfg.yaml > logs/n3ue/n3ue$K.yaml"
docker rm -f nrlink-n3iwue$K >/dev/null 2>&1
N3UE1_IF=ble1 N3UE2_IF=ble2 docker compose -f "$YAML" up -d --no-deps n3iwue$K >/dev/null 2>&1 || { echo "n3iwue$K did not start"; exit 1; }
pid=$(docker inspect -f '{{.State.Pid}}' nrlink-n3iwue$K)
date +%s.%N > "$OUT/ble_t0"
setsid nohup "$PY" -u ble_ip_link.py --connect "$CORE_BT" --local "$addr" --index $K --netns "$pid" --route "$N3IWF_IP/32" \
  > logs/ble$K.log 2>&1 < /dev/null &
for i in $(seq 120); do sleep 1; grep -q "ble$K: up" logs/ble$K.log && { echo "ble$K link up after $i s"; break; }; done
for i in $(seq 120); do sleep 1
  ip=$(docker exec nrlink-n3iwue$K ip -4 -o addr 2>/dev/null | awk '$4 ~ /^12\.1\.1\./ {print $2, $4}')
  [ -n "$ip" ] && { echo "n3iwue$K PDU session up after $i s: $ip"; date +%s.%N > "$OUT/ble_t1"; break; }
done
[ -n "${ip:-}" ] || { echo "n3iwue$K: no PDU session; logs/ble$K.log:"; tail -5 logs/ble$K.log; }
chown -R debian:debian "$OUT" logs/n3ue logs/ble$K.log 2>/dev/null
