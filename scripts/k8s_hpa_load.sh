#!/usr/bin/env bash
# Generates load on parcel-service from INSIDE the cluster so the HPA scales it up.
# In a second terminal watch it with:  kubectl get hpa -n parcelflow -w
# Press Ctrl+C to stop the load; replicas scale back down after a few minutes.
kubectl run load-generator -n parcelflow --rm -i --restart=Never --image=busybox:1.36 -- /bin/sh -c \
  'for i in 1 2 3 4; do (while true; do wget -q -O- http://parcel-service:8000/parcels >/dev/null; done) & done; wait'
