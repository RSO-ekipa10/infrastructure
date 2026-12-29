#!/usr/bin/env bash
# The end-to-end run on one machine (README.md).
#
#   run.sh all              build, up, start, flows and down: from nothing to a table, and nothing left behind
#   run.sh build            the services whose code is newer than their dist/
#   run.sh up               what the services depend on
#   run.sh start            the seven services
#   run.sh flows [step ..]  the checks, all steps or the ones named
#   run.sh storm [seconds]  many people at once while services are killed, then every credit is counted
#   run.sh down             stop and delete everything of this run
set -euo pipefail

here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
REPOS_DIR=$(cd "${REPOS_DIR:-$here/../../..}" && pwd)
export REPOS_DIR
services=(tenants payments audit markets trading market-data market-maker) # in the order of their ports in env.sh
container_ports=(5432 4222 8222 8081 9001 8025 8082 9108)
# With those of the second copies that a storm starts.
service_ports=(810{1..7} 910{1..7} 8115 8125 820{2,4,5} 920{2,4,5} 8215 8225)
logs=$here/logs
mkdir -p "$logs"

say() { printf '%(%T)T  %s\n' -1 "$*"; }
compose() { docker compose -f "$here/../compose.yaml" -f "$here/compose.override.yaml" "$@"; }

# Runs a command with its output in a log, of which only a failure shows the end.
quietly() {
  local log=$logs/$1.log
  shift
  "$@" > "$log" 2>&1 || {
    tail -n 25 "$log"
    say "failed: $* ($log)"
    return 1
  }
}

# The process of a service, if it still is that service: the number in an old file may be somebody else's by now.
pid_of() {
  local pid
  pid=$(cat "$logs/$1.pid" 2> /dev/null) || return 1
  [[ $(readlink "/proc/$pid/cwd") == "$(readlink -f "$REPOS_DIR/${1%-2}")" ]] && echo "$pid"
}

build() {
  local service
  for service in "${services[@]}"; do
    cd "$REPOS_DIR/$service"
    if [[ ! -e node_modules/.package-lock.json || package-lock.json -nt node_modules/.package-lock.json ]]; then
      say "$service: npm ci"
      quietly "npm-ci-$service" npm ci --ignore-scripts --no-audit --no-fund
    fi
    if [[ ! -e dist/main.js || -n $(find src package-lock.json tsconfig*.json -newer dist/main.js -print -quit) ]]; then
      say "$service: npm run build"
      quietly "build-$service" npm run build
    fi
  done
}

free_ports() {
  local port taken=()
  for port in "$@"; do
    if (exec 3<> "/dev/tcp/127.0.0.1/$port") 2> /dev/null; then taken+=("$port"); fi
  done
  if ((${#taken[@]} > 0)); then
    say "in use: port ${taken[*]}. Stop what listens there (an earlier run: run.sh down)."
    return 1
  fi
}

containers() {
  say "starting what the services depend on"
  quietly compose-up compose up -d --wait --build
}

up() {
  free_ports "${container_ports[@]}" "${service_ports[@]}"
  containers
}

start() {
  local service n=0 began=$SECONDS
  # Services from before would answer for the new ones.
  free_ports "${service_ports[@]}"
  for service in "${services[@]}"; do
    (
      cd "$REPOS_DIR/$service"
      # shellcheck source=../env.sh
      . "$here/../env.sh" "$service"
      exec node dist/main.js
    ) > "$logs/$service.log" 2>&1 &
    echo $! > "$logs/$service.pid"
  done
  for service in "${services[@]}"; do
    n=$((n + 1))
    until curl -fs -m 2 -o /dev/null "http://localhost:810$n/health/ready"; do
      if ! kill -0 "$(< "$logs/$service.pid")" 2> /dev/null || ((SECONDS - began > 90)); then
        tail -n 25 "$logs/$service.log"
        say "$service does not get ready ($logs/$service.log)"
        return 1
      fi
      sleep 0.5
    done
  done
  say "all seven services are ready after $((SECONDS - began)) s"
}

# shellcheck disable=SC2120 # the steps come from the command line, at the end
flows() {
  PYTHONDONTWRITEBYTECODE=1 python3 "$here/flows.py" "$@" | tee "$logs/flows.log"
}

storm() {
  PYTHONDONTWRITEBYTECODE=1 python3 "$here/storm.py" "$@" | tee "$logs/storm.log"
}

down() {
  local file service pid running=()
  # The second copies too: a storm that was ended from outside has left them.
  for file in "$logs"/*.pid; do
    [[ ! -e $file ]] || running+=("$(basename "$file" .pid)")
  done
  for service in "${running[@]}"; do
    if pid=$(pid_of "$service"); then kill "$pid" || true; fi
  done
  for service in "${running[@]}"; do
    # Longer than a service gives itself to shut down.
    if pid=$(pid_of "$service") && ! timeout 20 tail --pid="$pid" -f /dev/null; then
      say "$service did not stop by itself"
      kill -9 "$pid" || true
    fi
    rm -f "$logs/$service.pid"
  done
  compose logs --no-color > "$logs/compose.log" 2>&1 || true
  quietly compose-down compose down -v
  say "stopped and deleted; the logs stay in $logs"
}

all() {
  local began=$SECONDS result=0
  build
  free_ports "${container_ports[@]}" "${service_ports[@]}"
  trap down EXIT
  trap 'exit 130' INT TERM HUP
  containers
  start
  # shellcheck disable=SC2119
  flows || result=1
  say "$((SECONDS - began)) s so far"
  return "$result"
}

case ${1:-} in
  all | build | up | start | down) "$1" ;;
  flows | storm) "$1" "${@:2}" ;;
  *)
    sed -n '4,10s/^# *//p' "${BASH_SOURCE[0]}" >&2
    exit 2
    ;;
esac
