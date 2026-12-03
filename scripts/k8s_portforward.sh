#!/usr/bin/env bash
# Makes the cluster services available on the same localhost ports as Docker Compose,
# so scripts/smoke_test.sh and the Swagger pages work unchanged.
# Stop Docker Compose first (docker compose down), or the ports will be busy.
NS=parcelflow
pids=()
fwd() { kubectl port-forward -n $NS "svc/$1" "$2:$3" >/dev/null & pids+=($!); }
trap 'kill "${pids[@]}" 2>/dev/null' EXIT INT TERM
fwd user-service 8001 8000
fwd dispatching-service 8002 8000
fwd parcel-service 8003 8000
fwd notification-service 8004 8000
fwd mailpit 8025 8025
echo "Forwarding: user 8001, dispatching 8002, parcel 8003, notification 8004, Mailpit inbox 8025"
echo "Press Ctrl+C to stop."
wait
