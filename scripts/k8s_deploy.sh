#!/usr/bin/env bash
# Deploy everything to the cluster. Run from the project root (where .env and k8s/ are).
set -e
NS=parcelflow
[ -f .env ] || { echo "ERROR: .env not found. Run: cp .env.example .env  (and set your passwords)"; exit 1; }

echo "1) Namespace"
kubectl apply -f k8s/00-namespace.yaml

echo "2) Secret (created from your .env file, never stored in git)"
kubectl create secret generic parcelflow-secrets --from-env-file=.env -n $NS --dry-run=client -o yaml | kubectl apply -f -

echo "3) Everything else (ConfigMap, databases, services, HPA), listed in k8s/kustomization.yaml"
kubectl apply -k k8s/

echo "4) Waiting for the databases"
for db in user-db dispatch-db parcel-db notification-db; do
  kubectl rollout status statefulset/$db -n $NS --timeout=180s
done
echo "5) Waiting for the services"
for d in mailpit user-service dispatching-service parcel-service notification-service; do
  kubectl rollout status deployment/$d -n $NS --timeout=180s
done
echo
kubectl get pods -n $NS
echo
echo "Next: bash scripts/k8s_portforward.sh   (then, in another terminal: bash scripts/smoke_test.sh)"
