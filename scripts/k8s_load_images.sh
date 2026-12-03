#!/usr/bin/env bash
# Copy the 4 service images (built by docker compose) into the Minikube cluster.
# Build them first if needed:  docker compose build
set -e
for svc in user-service dispatching-service parcel-service notification-service; do
  echo "Loading parcelflow/$svc:1.0.0 into Minikube..."
  minikube image load "parcelflow/$svc:1.0.0"
done
echo "Done. Check with: minikube image ls | grep parcelflow"
