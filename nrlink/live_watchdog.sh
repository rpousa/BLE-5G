#!/usr/bin/env bash
# live_watchdog.sh core|ue: restarts the OAI containers of the live AGV demo when they crash.
# Started by `nrlink.sh live start` and stopped first by `nrlink.sh live stop`; it acts only while the live
# server (core) or the live agent (UE) is running, so intentional stops are never undone.
#   core: oai-vnf exited (e.g. rrc_gNB.c assertion on RRC re-establishment) -> restart oai-pnf, start oai-vnf
#   ue:   a sidelink nrUE agvc-sl*/agvc-slf* exited (e.g. "sci1_size == len" assertion) -> docker start it
#         (and restart the forwarder in its network namespace);
#         oai-nrue1..3 removed -> recreate them (the chain controller only starts/stops them)
# Every action is logged to logs/live_watchdog.log (stdout).
set -u
ROLE=${1:?core|ue}
HERE=$(cd "$(dirname "$0")" && pwd)
PID=$HERE/logs/pids
EVERY=${WATCHDOG_EVERY:-10}       # seconds between checks
HOLD=${WATCHDOG_HOLD:-60}         # seconds to leave a container alone after restarting it
COMPOSE_DIR=${COMPOSE_DIR:-$HOME/oai/deploy/nrlink}

log() { echo "$(date +%T) $*"; }
alive() { [ -f "$PID/$1.pid" ] && kill -0 "$(cat "$PID/$1.pid")" 2>/dev/null; }
state() { docker inspect -f '{{.State.Status}}' "$1" 2>/dev/null; }
declare -A last=()
held() { local t=${last[$1]:-0}; [ $(( $(date +%s) - t )) -lt "$HOLD" ]; }
mark() { last[$1]=$(date +%s); }
why() { docker logs --tail 40 "$1" 2>&1 | grep -m1 -E "Assertion|Exiting|Segmentation|Aborted" | cut -c1-160; }

check_core() {
  alive live_server || return
  local s; s=$(state oai-vnf)
  if [ -n "$s" ] && [ "$s" != running ] && ! held oai-vnf; then
    log "oai-vnf $s (exit $(docker inspect -f '{{.State.ExitCode}}' oai-vnf)): $(why oai-vnf)"
    docker restart oai-pnf >/dev/null && sleep 3 && docker start oai-vnf >/dev/null \
      && log "restarted oai-pnf and oai-vnf" || log "restart of oai-pnf/oai-vnf FAILED"
    mark oai-vnf
  fi
}

check_ue() {
  alive live_agent || return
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
