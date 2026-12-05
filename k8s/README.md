# Part 2: Kubernetes deployment (Minikube)

Same four services as Part 1, now running in the `parcelflow` namespace.

| File | What it creates |
|---|---|
| `00-namespace.yaml` | Namespace `parcelflow` |
| `01-configmap.yaml` | ConfigMap `parcelflow-config`: service URLs and SMTP settings |
| `examples/secret.example.yaml` | Shape of the Secret `parcelflow-secrets` (the real one is made from `.env`) |
| `10`-`13` `*-db.yaml` | Headless Service + StatefulSet + 1 Gi volume for PostgreSQL (user), PostgreSQL (dispatch), MongoDB (parcel), Redis (notification) |
| `14-mailpit.yaml` | Mailpit fake SMTP server and inbox |
| `20`-`23` `*-service.yaml` | Deployment + Service (NodePort 30001 to 30004) for the four microservices |
| `30-hpa.yaml` | HorizontalPodAutoscaler for parcel-service and dispatching-service (2 to 5 pods, 60% CPU) |
| `kustomization.yaml` | Lists every manifest above; used by `kubectl apply -k k8s/` and by the CD pipeline (which sets the image tags) |
| `monitoring/` | Prometheus (NodePort 30090), Loki, Grafana Alloy and Grafana (NodePort 30030) in the namespace `monitoring`, with alert rules and the ParcelFlow dashboard (full documentation: [docs/monitoring](../docs/monitoring/README.md)) |

## Run it

Requirements: Docker Desktop, `minikube`, `kubectl`.

```bash
docker compose down                                 # free ports 8001-8004 (Part 1 stack)
docker compose build                                # make sure the 4 images exist
minikube start
minikube addons enable metrics-server               # needed by the HPA
bash scripts/k8s_load_images.sh                     # copy the images into Minikube
bash scripts/k8s_deploy.sh                          # secret + all manifests, waits until ready
```

Check:

```bash
kubectl get pods -n parcelflow          # 4 DB pods, mailpit, 2+ pods per service, all Running 1/1
kubectl get svc -n parcelflow
kubectl get hpa -n parcelflow
```

## Test it

Terminal 1 (leave running): `bash scripts/k8s_portforward.sh`
Terminal 2: `bash scripts/smoke_test.sh` (the same test as Part 1) and open http://localhost:8025

## Service discovery check

```bash
kubectl exec -n parcelflow deploy/dispatching-service -- python -c "import urllib.request; print(urllib.request.urlopen('http://parcel-service:8000/health').read())"
```
Prints the Parcel Service health: the name `parcel-service` was resolved by Kubernetes DNS.

## Scaling (HPA) demo

```bash
kubectl get hpa -n parcelflow -w         # terminal 1: watch
bash scripts/k8s_hpa_load.sh             # terminal 2: generate load
```
CPU goes above 60% and the replicas of `parcel-service` rise from 2 toward 5. Stop the load with Ctrl+C and they scale back down after a few minutes.

## Useful commands

```bash
kubectl logs -n parcelflow deploy/parcel-service
kubectl describe pod -n parcelflow <pod-name>
kubectl rollout restart deployment/parcel-service -n parcelflow
kubectl delete namespace parcelflow       # remove everything (including data)
```
