#!/usr/bin/env bash
# Deploy everything to the cluster. Run from the project root (where .env and k8s/ are).
set -e
NS=parcelflow
[ -f .env ] || { echo "ERROR: .env not found. Run: cp .env.example .env  (and set your passwords)"; exit 1; }

echo "1) Namespaces"
kubectl apply -f k8s/00-namespace.yaml -f k8s/monitoring/00-namespace.yaml

echo "2) Secrets (created from your .env file, never stored in git)"
kubectl create secret generic parcelflow-secrets --from-env-file=.env -n $NS --dry-run=client -o yaml | kubectl apply -f -
GRAFANA_PW=$(grep -E '^GRAFANA_ADMIN_PASSWORD=' .env | cut -d= -f2-)
[ -n "$GRAFANA_PW" ] || { echo "ERROR: GRAFANA_ADMIN_PASSWORD is missing in .env (see .env.example)"; exit 1; }
RESULT=$(kubectl create secret generic grafana-admin --from-file=password=<(printf '%s' "$GRAFANA_PW") -n monitoring \
  --dry-run=client -o yaml | kubectl apply -f -)
echo "$RESULT"
# Grafana reads the password only at start-up: restart it when the password changed
case "$RESULT" in *configured*) kubectl rollout restart deployment/grafana -n monitoring 2>/dev/null || true ;; esac

echo "3) Everything else (ConfigMap, databases, services, HPA, monitoring), listed in k8s/kustomization.yaml"
kubectl apply -k k8s/

echo "4) Waiting for the databases"
for db in user-db dispatch-db parcel-db notification-db; do
  kubectl rollout status statefulset/$db -n $NS --timeout=180s
done
echo "5) Waiting for the services"
for d in mailpit user-service dispatching-service parcel-service notification-service; do
  kubectl rollout status deployment/$d -n $NS --timeout=180s
done
echo "6) Waiting for the monitoring stack"
for d in prometheus loki alloy grafana; do
  kubectl rollout status deployment/$d -n monitoring --timeout=180s
done
echo
kubectl get pods -n $NS
kubectl get pods -n monitoring
echo
echo "Next: bash scripts/k8s_portforward.sh   (then, in another terminal: bash scripts/smoke_test.sh)"
echo "Grafana:    http://$(minikube ip):30030   (admin / GRAFANA_ADMIN_PASSWORD of .env)"
echo "Prometheus: http://$(minikube ip):30090"
