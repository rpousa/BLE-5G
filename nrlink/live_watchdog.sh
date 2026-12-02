#!/usr/bin/env bash
# live_watchdog.sh core|ue: restarts the OAI containers of the live AGV demo when they crash.
# Started by `nrlink.sh live start` and stopped first by `nrlink.sh live stop`; it acts only while the live
# server (core) or the live agent (UE) is running, so intentional stops are never undone.
#   core: oai-vnf exited (e.g. rrc_gNB.c assertion on RRC re-establishment) -> restart oai-pnf, start oai-vnf
#         gnb_bridge lost the gNB board (USB re-enumerated, "write failed: [Errno 5]") or died -> restart it with the
#         same arguments (it finds the board by itself, also on its new /dev/ttyACM*)
#   ue:   a sidelink nrUE agvc-sl*/agvc-slf* exited (e.g. "sci1_size == len" assertion) -> docker start it
#         (and restart the forwarder in its network namespace);
#         oai-nrue1..3 removed -> recreate them (the chain controller only starts/stops them);
#         the AGVs have not moved for STALL_S (a deadlock of their hold rules, 2 Dec) -> keep the agent's log as
#         logs/live_agent.stall-<time>.log and restart the live run (detached: it restarts this watchdog too)
# Every action is logged to logs/live_watchdog.log (stdout).
set -u
ROLE=${1:?core|ue}
HERE=$(cd "$(dirname "$0")" && pwd)
PID=$HERE/logs/pids
EVERY=${WATCHDOG_EVERY:-10}       # seconds between checks
HOLD=${WATCHDOG_HOLD:-60}         # seconds to leave a container alone after restarting it
COMPOSE_DIR=${COMPOSE_DIR:-$HOME/oai/deploy/nrlink}
STALL_S=${WATCHDOG_STALL:-180}    # seconds without any AGV moving before the live run is restarted
LIVE_LOG=$HERE/logs/agvc/live.jsonl

log() { echo "$(date +%T) $*"; }
alive() { [ -f "$PID/$1.pid" ] && kill -0 "$(cat "$PID/$1.pid")" 2>/dev/null; }
state() { docker inspect -f '{{.State.Status}}' "$1" 2>/dev/null; }
declare -A last=()
held() { local t=${last[$1]:-0}; [ $(( $(date +%s) - t )) -lt "$HOLD" ]; }
mark() { last[$1]=$(date +%s); }
why() { docker logs --tail 40 "$1" 2>&1 | grep -m1 -E "Assertion|Exiting|Segmentation|Aborted" | cut -c1-160; }

declare -a bridge_args=()
bridge_restart() {   # bridge_restart <why>: stop gnb_bridge, keep its log, start it again with the same arguments
  local p; p=$(cat "$PID/gnb_bridge.pid" 2>/dev/null)
  log "gnb_bridge: $1"
  if [ -n "$p" ] && kill -0 "$p" 2>/dev/null; then
    kill "$p"; for _ in 1 2 3 4 5; do kill -0 "$p" 2>/dev/null || break; sleep 1; done; kill -9 "$p" 2>/dev/null
  fi
  cp "$HERE/logs/gnb_bridge.log" "$HERE/logs/gnb_bridge.log.$(date +%Y%m%d-%H%M%S)" 2>/dev/null
  (cd "$HERE" && nohup "${bridge_args[@]}" > logs/gnb_bridge.log 2>&1 & echo $! > "$PID/gnb_bridge.pid")
  sleep 5
  if grep -q "listening on udp" "$HERE/logs/gnb_bridge.log"; then log "restarted gnb_bridge: ${bridge_args[*]:1}"
  else log "gnb_bridge restart FAILED: $(tail -2 "$HERE/logs/gnb_bridge.log" | tr '\n' ' ' | cut -c1-160)"; fi
  mark gnb_bridge
}

check_bridge() {
  local p n
  if alive gnb_bridge; then
    p=$(cat "$PID/gnb_bridge.pid")
    mapfile -d '' -t bridge_args < "/proc/$p/cmdline"       # remembered for a restart after it died
    held gnb_bridge && return
    # the board's USB went away: every slot fails with EIO and the bridge never recovers on its own (1 Dec 05:20)
    n=$(tail -n 100 "$HERE/logs/gnb_bridge.log" 2>/dev/null | grep -c "Errno 5\|device disconnected")
    [ "$n" -ge 20 ] && bridge_restart "lost the gNB board ($n serial errors in its last 100 log lines)"
  elif [ ${#bridge_args[@]} -gt 0 ] && ! held gnb_bridge; then
    bridge_restart "died: $(grep -m1 -E "Error|Exception" "$HERE/logs/gnb_bridge.log" | cut -c1-120)"
  fi
}

check_core() {
  alive live_server || return
  check_bridge
  local s; s=$(state oai-vnf)
  if [ -n "$s" ] && [ "$s" != running ] && ! held oai-vnf; then
    log "oai-vnf $s (exit $(docker inspect -f '{{.State.ExitCode}}' oai-vnf)): $(why oai-vnf)"
    docker restart oai-pnf >/dev/null && sleep 3 && docker start oai-vnf >/dev/null \
      && log "restarted oai-pnf and oai-vnf" || log "restart of oai-pnf/oai-vnf FAILED"
    mark oai-vnf
  fi
}

pos_now=; pos_since=0
check_stall() {   # the controller logs every AGV's position each 0.2 s; positions unchanged for STALL_S = a stall
  local p t; t=$(date +%s)
  [ -f "$LIVE_LOG" ] || return
  p=$(tail -c 200000 "$LIVE_LOG" 2>/dev/null | grep '"k":"pos"' | tail -1 | grep -o '"a":\[\[[^"]*\]\]')
  [ -n "$p" ] || return
  if [ "$p" != "$pos_now" ]; then pos_now=$p; pos_since=$t; return; fi
  [ $(( t - pos_since )) -lt "$STALL_S" ] && return
  local keep; keep=live_agent.stall-$(date +%Y%m%d-%H%M).log
  log "AGVs have not moved for $(( t - pos_since )) s: restarting the live run (agent log kept as logs/$keep)"
  cp "$HERE/logs/live_agent.log" "$HERE/logs/$keep" 2>/dev/null
  setsid nohup "$HERE/nrlink.sh" live restart >> "$HERE/logs/live_watchdog.log" 2>&1 < /dev/null &
  exit 0
}

check_ue() {
  alive live_agent || return
  check_stall
  local c s i
  for c in $(docker ps -a --filter status=exited --filter status=dead --format '{{.Names}}' | grep -E '^agvc-slf?[0-9]+[mp]$'); do
    held "$c" && continue
    # the sidelink UE writes its log inside the container's mounted tree, not to docker logs
    log "$c exited (exit $(docker inspect -f '{{.State.ExitCode}}' "$c")): $(docker logs --tail 5 "$c" 2>&1 | tr '\n' ' ' | cut -c1-160)"
    docker start "$c" >/dev/null && log "started $c" || log "start of $c FAILED"
    # its forwarder agvc-slf<l><side> shares the UE's network namespace (--network container:): a restarted UE has a
    # new one, so the forwarder must restart too, or the link's relay path stays dead (1 Dec: no A-B relay after this)
    case "$c" in agvc-sl[0-9]*) f=agvc-slf${c#agvc-sl}
      [ -n "$(state "$f")" ] && { docker restart -t 2 "$f" >/dev/null && log "restarted its forwarder $f" || log "restart of $f FAILED"; } ;; esac
    mark "$c"
  done
  for i in 1 2 3; do
    c=oai-nrue$i
    if [ -z "$(state $c)" ] && ! held "$c"; then
      (cd "$COMPOSE_DIR" && NRLINK_CONF=./free5gc docker compose -f docker-compose.yaml create "$c" >/dev/null 2>&1) \
        && log "$c was missing: recreated" || log "$c is missing and could not be recreated"
      mark "$c"
    fi
  done
}

log "watchdog ($ROLE) every ${EVERY}s"
trap 'log "watchdog stopped"; exit 0' TERM INT
while :; do
  case "$ROLE" in core) check_core ;; ue) check_ue ;; *) log "unknown role $ROLE"; exit 1 ;; esac
  sleep "$EVERY" & wait $!
done
