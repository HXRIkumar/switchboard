#!/usr/bin/env bash
# Load test inside the cluster: ./loadtest.sh load | kill | crash
#
#   load   1, 8, 32 and 64 users, 75 seconds each, while the model servers scale by themselves
#   kill   64 users for 75 seconds while a gateway and a model server are deleted and a meter is killed.
#          With --hard, a model server is force-deleted as well
#   crash  64 users for 75 seconds while the process of a model server is killed three times (k3d only)
#
# The model servers are stand-ins (see models.yaml). This measures the platform, not a model.
set -euo pipefail
k() { kubectl --context "${CONTEXT:-k3d-switchboard}" -n switchboard "$@"; }

start() { # name users duration window
  k delete job "$1" --ignore-not-found --wait >/dev/null
  k create -f - >/dev/null <<Y
apiVersion: batch/v1
kind: Job
metadata: { name: $1 }
spec:
  backoffLimit: 0
  template:
    spec:
      restartPolicy: Never
      containers:
        - name: loadgen
          image: conduit:dev
          command: [/loadgen, -users, "$2", -for, $3, -window, $4, -model, support, "url=http://conduit:8080/v1"]
          env: [{ name: BENCH_KEY, value: ck-load-test }]
Y
  until [ "$(k get job "$1" -o jsonpath='{.status.ready}{.status.succeeded}')" != "0" ] && [ -n "$(k get pod -l job-name="$1" -o name)" ]; do sleep 0.5; done
}

servers() { k get deploy models -o jsonpath='{.status.readyReplicas}'; }

finish() { # name, prints the result; failed requests make the job fail, which is a result too
  while [ "$(k get job "$1" -o jsonpath='{.status.succeeded}{.status.failed}')" = "" ]; do sleep 1; done
  k logs "job/$1"
}

case "${1:-}" in
  load)
    for users in 1 8 32 64; do
      start "load-$users" "$users" 75s 15s
      began=$SECONDS timeline=""
      while [ "$(k get job "load-$users" -o jsonpath='{.status.succeeded}{.status.failed}')" = "" ]; do
        timeline+=" $((SECONDS - began))s:$(servers)"
        sleep 5
      done
      finish "load-$users"
      echo "model servers ready, by time:$timeline"
      echo
    done
    ;;
  kill)
    start kill-64 64 75s 15s
    sleep 25
    pod() { k get pod -l app="$1" --field-selector=status.phase=Running -o jsonpath="{.items[$2].metadata.name}"; }
    echo "at 25s: deleting a gateway";      k delete pod "$(pod conduit 0)" --wait=false
    sleep 12
    echo "at 37s: deleting a model server"; k delete pod "$(pod models 0)" --wait=false
    echo "        and killing a meter without warning"
    k delete pod "$(pod meter 0)" --grace-period=0 --force --wait=false 2>/dev/null
    if [ "${2:-}" = "--hard" ]; then
      sleep 12
      echo "at 49s: force-deleting a model server"
      k delete pod "$(pod models 1)" --grace-period=0 --force --wait=false 2>/dev/null
    fi
    finish kill-64
    sleep 20
    echo "requests metered, distinct, billionths of a dollar: $(k exec deploy/loop-db -- psql -U loop -Atc \
      "select count(*), count(distinct id), (sum(usd) * 1e9)::bigint from requests")"
    echo "charged by the gateways:                           $(k exec deploy/redis -- redis-cli get conduit:spent:load-test)"
    ;;
  crash)
    start crash-64 64 75s 15s
    node="docker exec ${CONTEXT:-k3d-switchboard}-server-0"
    sleep 30
    for i in 1 2 3; do
      victim=$($node crictl ps --name '^model$' -q | sort -R | head -1)
      pid=$($node crictl inspect --output go-template --template '{{.info.pid}}' "$victim")
      echo "at $((20 + 10 * i))s: kill -9 of a model server's process"
      $node kill -9 "$pid"
      sleep 10
    done
    finish crash-64
    ;;
  *) sed -n '2,10p' "$0"; exit 2 ;;
esac
