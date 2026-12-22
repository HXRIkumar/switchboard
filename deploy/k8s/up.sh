#!/usr/bin/env bash
# Creates a small k3d cluster and deploys the system to it. Safe to run again.
set -euo pipefail
cd "$(dirname "$0")/../.."
NAME=${NAME:-switchboard}
KEDA=${KEDA:-2.21.2}
GATEWAY=${GATEWAY:-https://github.com/HXRIkumar/LLM-Gateway.git#main:gateway} # or a path to a local copy
k() { kubectl --context "k3d-$NAME" "$@"; }

docker build -q -t conduit:dev "$GATEWAY"
docker build -q -t switchboard:dev .
k3d cluster list "$NAME" >/dev/null 2>&1 ||
  k3d cluster create "$NAME" --no-lb --k3s-arg '--disable=traefik,servicelb@server:0' --kubeconfig-switch-context=false

for image in conduit:dev switchboard:dev redis:7-alpine postgres:16-alpine apache/kafka:4.1.1; do
  docker image inspect "$image" >/dev/null 2>&1 || docker pull -q "$image"
  # `k3d image import` reports success and imports nothing when Docker keeps its images in containerd.
  docker save "$image" | docker exec -i "k3d-$NAME-server-0" ctr -n k8s.io images import - >/dev/null
done

k apply --server-side -f "https://github.com/kedacore/keda/releases/download/v$KEDA/keda-$KEDA-core.yaml" >/dev/null
k wait --for=condition=Established crd/scaledobjects.keda.sh --timeout=60s >/dev/null
k apply -k deploy/k8s
for d in keda-operator keda-metrics-apiserver; do k -n keda rollout status "deploy/$d" --timeout=300s; done
for d in redis loop-db kafka conduit models meter; do k -n switchboard rollout status "deploy/$d" --timeout=300s; done
