# Part 3: Monitoring and logging

ParcelFlow runs four FastAPI microservices on Kubernetes (minikube). This part makes them **observable**: you can see whether they are healthy, how fast and how often they answer, what they are doing for the business, and what went wrong when something fails. You can do all of it from one place, without `kubectl logs` or shelling into a pod.

| Pillar | Question it answers | Tool |
|---|---|---|
| **Metrics** | *How much, how fast, how many errors, how many pods?* | Prometheus (+ cAdvisor for CPU/memory) |
| **Logs** | *What exactly happened to this request?* | Structured JSON logs → Grafana Alloy → Loki |
| **Alerts** | *Is something wrong right now, and since when?* | Prometheus alert rules |
| **Visualisation** | *One screen for all of the above* | Grafana (provisioned data sources and dashboard) |

Everything is **configuration as code**. The services, the Kubernetes manifests, the Prometheus rules, the Alloy pipeline and the Grafana dashboard all live in git. The CD pipeline deploys them with the application, so you never click anything to set them up.

---

## Contents

1. [Architecture](#1-architecture)
2. [Instrumentation inside the services](#2-instrumentation-inside-the-services)
3. [Metrics: Prometheus](#3-metrics-prometheus)
4. [Logs: Alloy and Loki](#4-logs-alloy-and-loki)
5. [Alerting](#5-alerting)
6. [Grafana dashboard](#6-grafana-dashboard)
7. [Deployment (kustomize and CD)](#7-deployment-kustomize-and-cd)
8. [How to use it](#8-how-to-use-it)
9. [Demonstration and evidence](#9-demonstration-and-evidence)
10. [Tests](#10-tests)
11. [Troubleshooting](#11-troubleshooting)
12. [Design decisions and limitations](#12-design-decisions-and-limitations)
13. [File reference](#13-file-reference)

---

## 1. Architecture

### 1.1 Components

| Component | Image | Namespace | Access | Storage | Role |
|---|---|---|---|---|---|
| Prometheus | `prom/prometheus:v3.5.0` | `monitoring` | NodePort **30090** | 2 Gi PVC, 3 days / 1500 MB | Scrapes metrics, stores time series, evaluates alert rules |
| Loki | `grafana/loki:3.7.0` | `monitoring` | ClusterIP `loki:3100` | 2 Gi PVC, 72 h | Stores and indexes log lines |
| Grafana Alloy | `grafana/alloy:v1.13.0` | `monitoring` | none | emptyDir | Reads container logs through the Kubernetes API and pushes them to Loki |
| Grafana | `grafana/grafana:12.4.0` | `monitoring` | NodePort **30030** | emptyDir (everything is provisioned) | Dashboards, log search, alert view |
| 4 services | `ghcr.io/…/<service>:<sha>` | `parcelflow` | NodePorts 30001–30004 | none | Expose `/metrics` and write JSON logs to stdout |

### 1.2 Overview diagram

```mermaid
flowchart LR
    subgraph user[Operator]
        B([Browser])
    end

    subgraph pf[Namespace parcelflow]
        US[user-service x2]
        DS[dispatching-service x2..5]
        PS[parcel-service x2..5]
        NS[notification-service x2]
        DS -- HTTP + X-Request-ID --> PS
        PS -- HTTP + X-Request-ID --> NS
    end

    subgraph node[minikube node]
        KL[kubelet / cAdvisor]
        API[Kubernetes API]
    end

    subgraph mon[Namespace monitoring]
        PR[(Prometheus<br/>TSDB + alert rules)]
        AL[Grafana Alloy]
        LK[(Loki)]
        GF[Grafana]
    end

    PR -- "scrape /metrics every 15 s<br/>(pods found via Kubernetes API)" --> US & DS & PS & NS
    PR -- "scrape CPU / memory" --> KL
    PR -. "discover pods" .-> API
    AL -- "read container logs<br/>(like kubectl logs)" --> API
    AL -- "push JSON lines" --> LK
    GF -- PromQL --> PR
    GF -- LogQL --> LK
    B -- ":30030" --> GF
    B -- ":30090" --> PR
```

There are two independent paths:

- **Pull (metrics):** Prometheus asks the Kubernetes API which pods exist, then reads `http://<pod-ip>:8000/metrics` on each pod every 15 seconds. The services know nothing about Prometheus.
- **Push (logs):** the services print JSON lines to stdout. Alloy reads them through the Kubernetes API and pushes them to Loki.

Grafana stores nothing itself. It only queries Prometheus (PromQL) and Loki (LogQL).

### 1.3 Where each piece of data comes from

```mermaid
flowchart TB
    R[HTTP request arrives] --> MW[observability middleware]
    MW --> RID[request_id: reuse X-Request-ID or new uuid4]
    MW --> H[route handler]
    H --> BM[business counters<br/>parcelflow_*]
    H --> BL[business log lines<br/>'parcel created', 'login failed'...]
    MW --> AM[HTTP metrics<br/>http_requests_total, duration histogram]
    MW --> AL[access log line<br/>method, path, status, duration_ms]
    BM & AM --> M["/metrics (text format)"] --> P[(Prometheus)]
    BL & AL --> O[stdout as JSON] --> A[Alloy] --> L[(Loki)]
```

---

## 2. Instrumentation inside the services

All four services share the same module, `app/observability.py`. Each `main.py` uses it in two lines:

```python
observability.setup_logging(SERVICE)   # JSON logs on stdout
app = FastAPI(...)
observability.instrument(app)          # request_id middleware + /metrics
```

### 2.1 Structured logs (JSON)

Each log record is **one JSON object per line**, so Loki and Grafana can filter on any field without regular expressions.

| Field | Always present | Example |
|---|---|---|
| `time` | yes | `2026-12-04T23:31:44.510+00:00` (UTC, ms) |
| `level` | yes | `INFO`, `WARNING`, `ERROR` (`DEBUG` with `LOG_LEVEL=DEBUG`) |
| `service` | yes | `dispatching-service` |
| `logger` | yes | `app.main` (business event) or `http` (access log) |
| `message` | yes | `dispatch created` |
| `request_id` | inside a request | `demo-trace-1` |
| *extra fields* | depends on the event | `dispatch_id`, `parcel_id`, `from_status`, `to_status`, `status`, `duration_ms`, `error`… |
| `exception` | on errors | full traceback |

A business event and the access log line of the same request:

```json
{"time": "2026-12-04T23:31:44.510+00:00", "level": "INFO", "service": "dispatching-service", "logger": "app.main", "message": "dispatch created", "request_id": "demo-trace-1", "dispatch_id": 125, "parcel_id": "6b134d60ebe715f4c6611911"}
{"time": "2026-12-04T23:31:44.513+00:00", "level": "INFO", "service": "dispatching-service", "logger": "http", "message": "request", "request_id": "demo-trace-1", "method": "POST", "path": "/dispatches", "status": 201, "duration_ms": 61.2}
```

Rules that keep the logs useful and safe:

- **One access line per request** on logger `http`. Uvicorn's own access log is turned off so there are no duplicates.
- **Levels follow the outcome.** A 5xx is logged at `ERROR`. A business problem is logged at `WARNING`, for example `login failed`, `parcel service unavailable` or `notification failed`.
- **No noise.** `/health`, `/ready` and `/metrics` are logged at `DEBUG`, because the kubelet and Prometheus call them every few seconds.
- **No secrets or personal data.** The query string is dropped from `path`. A failed login logs no e-mail address. Passwords and tokens are never logged.

### 2.2 Request ID: following one request across services

```mermaid
sequenceDiagram
    autonumber
    participant C as Client
    participant D as dispatching-service
    participant P as parcel-service
    participant N as notification-service
    C->>D: POST /dispatches<br/>X-Request-ID: demo-trace-1
    Note over D: valid ID, so reuse it<br/>(otherwise new uuid4().hex)
    D->>P: GET /parcels/{id}<br/>X-Request-ID: demo-trace-1
    P-->>D: 200
    D->>P: PATCH /parcels/{id}/status<br/>X-Request-ID: demo-trace-1
    P->>N: POST /notifications<br/>X-Request-ID: demo-trace-1
    N-->>P: 201
    P-->>D: 200
    D-->>C: 201 Created<br/>x-request-id: demo-trace-1
```

- The middleware stores the ID in a `ContextVar`, so every log line written during the request contains it automatically.
- `observability.outgoing_headers()` adds `X-Request-ID` to every outgoing call, in `dispatching-service/app/clients.py` and `parcel-service/app/notifier.py`.
- Incoming IDs are validated against `^[A-Za-z0-9._-]{1,64}$`. Anything else is replaced, which blocks log injection and very long values.
- The ID is returned to the client in the `X-Request-ID` response header. A user reporting a problem can quote it.

The real result for `demo-trace-1` in Loki is **7 lines from 3 services** for one client call:

```text
parcel-service        GET   /parcels/6b134d60…            200   3.4 ms
parcel-service        parcel status changed  CREATED -> DISPATCHED
notification-service  notification sent      notification_id=425
notification-service  POST  /notifications                201  12.4 ms
parcel-service        PATCH /parcels/6b134d60…/status     200  32.1 ms
dispatching-service   dispatch created       dispatch_id=125
dispatching-service   POST  /dispatches                   201  61.2 ms
```

### 2.3 Metrics exposed on `/metrics`

**HTTP metrics (all services)** come from `prometheus-fastapi-instrumentator` 7.1.0:

| Metric | Type | Labels | Use |
|---|---|---|---|
| `http_requests_total` | counter | `handler`, `method`, `status` (`2xx`/`4xx`/`5xx`) | traffic and error rate |
| `http_request_duration_seconds` | histogram | `handler`, `method` (buckets 10 ms … 5 s) | latency percentiles (p95) |
| `http_request_size_bytes`, `http_response_size_bytes` | summary | `handler` | payload size |
| `http_requests_inprogress` | gauge | `handler`, `method` | concurrency |

`handler` is the **route template** (`/parcels/{parcel_id}`), not the real URL, so the number of series stays small. `/health`, `/ready` and `/metrics` are excluded.

**Business metrics** come from `prometheus-client`. They all start with `parcelflow_`:

| Service | Metric | Labels | Incremented when |
|---|---|---|---|
| user | `parcelflow_users_registered_total` | none | a user registers |
| user | `parcelflow_logins_total` | `result` = `success` / `failure` | a login is attempted |
| dispatching | `parcelflow_dispatches_created_total` | none | a parcel is assigned to a driver |
| dispatching | `parcelflow_dispatch_status_changes_total` | `status` | a dispatch moves forward |
| dispatching | `parcelflow_parcel_service_unavailable_total` | none | parcel-service cannot be reached (the client gets 503) |
| parcel | `parcelflow_parcels_created_total` | none | a parcel is created |
| parcel | `parcelflow_parcel_status_changes_total` | `status` | a parcel changes status |
| parcel | `parcelflow_notification_request_failures_total` | none | notification-service did not accept an alert |
| notification | `parcelflow_notifications_total` | `status` = `SENT` / `FAILED` | an e-mail is sent or fails |

Labels with a fixed set of values, such as `result` and `status`, are pre-initialised to 0. The series exist from start-up, so `rate()` and `increase()` work from the first event.

Example from a dispatching-service pod (`curl http://$(minikube ip):30002/metrics`):

```text
parcelflow_dispatches_created_total 46.0
parcelflow_dispatch_status_changes_total{status="IN_TRANSIT"} 28.0
parcelflow_dispatch_status_changes_total{status="OUT_FOR_DELIVERY"} 27.0
parcelflow_dispatch_status_changes_total{status="DELIVERED"} 13.0
parcelflow_dispatch_status_changes_total{status="FAILED"} 7.0
parcelflow_dispatch_status_changes_total{status="CANCELLED"} 7.0
```

---

## 3. Metrics: Prometheus

### 3.1 Automatic discovery of the pods

Each service's pod template carries three annotations (`k8s/20`–`23-*-service.yaml`):

```yaml
template:
  metadata:
    annotations:
      prometheus.io/scrape: "true"
      prometheus.io/port: "8000"
      prometheus.io/path: /metrics
```

The `parcelflow` job in [`prometheus.yml`](../../k8s/monitoring/config/prometheus.yml) uses `kubernetes_sd_configs` with `role: pod` and turns each pod into a target:

```mermaid
flowchart LR
    A[All pods in namespace parcelflow] --> B{annotation<br/>scrape = true?}
    B -- no --> X1[ignored: databases, Mailpit]
    B -- yes --> C{init container?}
    C -- yes --> X2[ignored: wait-for-db]
    C -- no --> D{phase Running?}
    D -- no --> X3[ignored: finished pods]
    D -- yes --> E["target = pod_ip:port + path<br/>labels: service, pod, namespace"]
```

Every **pod** is scraped on its own, not the Kubernetes Service. When the HPA adds a pod, Prometheus picks it up within seconds, and each replica has its own numbers. Dashboards then add them up with `sum by (service)`.

### 3.2 Jobs

| Job | Targets | Purpose |
|---|---|---|
| `prometheus` | `localhost:9090` | Prometheus' own health |
| `parcelflow` | one per service pod (8 at rest, up to 14 with the HPAs) | HTTP and business metrics; `up` for health |
| `cadvisor` | the kubelet (`https://<node>:10250/metrics/cadvisor`) | CPU and memory per container. Only `container_cpu_usage_seconds_total` and `container_memory_working_set_bytes` of namespace `parcelflow` are kept |

### 3.3 Settings and permissions

- `scrape_interval` and `evaluation_interval` are 15 s.
- Retention is `--storage.tsdb.retention.time=3d` and `--storage.tsdb.retention.size=1500MB`, inside a 2 Gi volume.
- The Deployment strategy is `Recreate`, because two Prometheus processes cannot share the same TSDB volume.
- The pod runs as non-root (uid 65534, `nobody`).
- The ServiceAccount `prometheus` has a ClusterRole with read-only access: `get/list/watch` on `pods` and `nodes`, and `get` on `nodes/metrics`.

---

## 4. Logs: Alloy and Loki

### 4.1 The Alloy pipeline

[`config.alloy`](../../k8s/monitoring/config/config.alloy) is a chain of components. Each one forwards to the next:

```mermaid
flowchart LR
    A["discovery.kubernetes<br/>pods of namespace parcelflow"] --> B["discovery.relabel<br/>labels: namespace, app, pod, container"]
    B --> C["loki.source.kubernetes<br/>read logs through the API"]
    C --> D["loki.process<br/>stage.json: read 'level'<br/>stage.labels: level becomes a label"]
    D --> E["loki.write<br/>http://loki:3100/loki/api/v1/push"]
```

- **Why through the Kubernetes API?** Alloy then needs no `hostPath` mount, no privileged access and no DaemonSet. One small Deployment is enough on a single-node cluster. Its RBAC only allows `get/list/watch` on `pods` and `pods/log`.
- **Few labels on purpose.** Loki indexes labels, not content. Only `namespace`, `app`, `pod`, `container` and `level` become labels, all with few possible values. Fields such as `request_id`, `status` or `parcel_id` stay inside the JSON and are parsed at query time with `| json`.
- **Non-JSON lines** from the databases and Mailpit pass through unchanged and simply have no `level` label.

### 4.2 Loki

[`loki.yaml`](../../k8s/monitoring/config/loki.yaml) runs Loki as a single binary: one process, filesystem storage, TSDB index (schema v13), and 72 h retention enforced by the compactor.

One setting is unusual and explained in the file. `ingester.wal.disk_full_threshold` is set to `0.98` (the default is 0.9). On minikube, the volume is a folder on the laptop's disk. When that disk passed 90 %, Loki refused all writes even though its own 2 Gi were almost empty. See [Troubleshooting](#11-troubleshooting).

### 4.3 Useful LogQL queries (Grafana → Explore → Loki)

| Goal | Query |
|---|---|
| Everything one request did | `{namespace="parcelflow"} \| json \| request_id="demo-trace-1"` |
| Warnings and errors | `{namespace="parcelflow", level=~"WARNING\|ERROR"}` |
| One service's server errors | `{app="dispatching-service"} \| json \| logger="http" \| status >= 500` |
| Slow requests (> 200 ms) | `{namespace="parcelflow"} \| json \| logger="http" \| duration_ms > 200` |
| Failed logins per minute | `sum(count_over_time({app="user-service"} \|= "login failed" [1m]))` |
| Errors per service (as a graph) | `sum by (app) (count_over_time({namespace="parcelflow", level="ERROR"}[5m]))` |

In Grafana, type the queries without the backslashes. They are only there to escape the `|` characters in this table.

---

## 5. Alerting

### 5.1 Rules

The rules live in [`alerts.yml`](../../k8s/monitoring/config/alerts.yml). Prometheus evaluates them every 15 s.

| Alert | Expression (simplified) | `for` | Severity | Meaning / first action |
|---|---|---|---|---|
| **ServiceDown** | `up{job="parcelflow"} == 0` | 1m | critical | One pod does not answer `/metrics`. Check `kubectl describe pod` and its logs. |
| **ServiceDegraded** | `count by (service)(up == 1) < 2` | 2m | warning | A service has a single healthy pod left, so there is no redundancy. |
| **HighErrorRate** | 5xx / all requests > 5 % per service | 2m | critical | Users are getting server errors. Open the "Warnings and errors" log panel. |
| **SlowResponses** | p95 latency > 0.5 s per service | 5m | warning | Saturation or a slow dependency. Check CPU and the HPA. |
| **NotificationsFailing** | `increase(parcelflow_notifications_total{status="FAILED"}[10m]) > 0` | none | warning | E-mails are not sent. Check Mailpit / SMTP. |
| **ParcelServiceUnreachable** | `increase(parcelflow_parcel_service_unavailable_total[5m]) > 0` | none | warning | dispatching-service answers 503 because parcel-service is unreachable. |

Each rule has a `summary` with the actual value, such as *"user-service has only 1 healthy pod(s)"* or *"dispatching-service: 82.22% of the requests fail (5xx)"*, and a `description` that explains the impact.

### 5.2 Lifecycle of an alert

```mermaid
stateDiagram-v2
    [*] --> Inactive
    Inactive --> Pending: condition true
    Pending --> Inactive: condition false before 'for' elapsed
    Pending --> Firing: condition still true after 'for'
    Firing --> Inactive: condition false
```

The `for` delay filters out short spikes, such as a pod restarting during a rolling update. Event-style rules (`increase(...) > 0`) have no `for`, because a single occurrence already deserves attention.

Firing alerts appear in three places:

- the **Prometheus → Alerts** page
- **Grafana → Alerting → Alert rules**, where Prometheus rules are shown read-only through the data source
- the **Firing alerts** tile of the dashboard

---

## 6. Grafana dashboard

### 6.1 Provisioning

Nothing is configured by hand. At start-up, Grafana reads:

- [`grafana-datasources.yaml`](../../k8s/monitoring/config/grafana-datasources.yaml): *Prometheus* (uid `prometheus`, the default) and *Loki* (uid `loki`)
- [`grafana-dashboards.yaml`](../../k8s/monitoring/config/grafana-dashboards.yaml): loads every JSON file in `/var/lib/grafana/dashboards` into the folder **ParcelFlow**. `allowUiUpdates: false` makes git the single source of truth.
- [`dashboards/parcelflow.json`](../../k8s/monitoring/dashboards/parcelflow.json): the dashboard itself. It is also the **home dashboard** (`GF_DASHBOARDS_DEFAULT_HOME_DASHBOARD_PATH`).

The admin password comes from the Kubernetes Secret `grafana-admin`, created by CD from the GitHub secret `PARCELFLOW_ENV` (`GRAFANA_ADMIN_PASSWORD=…`). It is never stored in git.

### 6.2 "ParcelFlow overview": 5 rows, 21 panels

Variables at the top:

- **Service:** one, several or all services.
- **request_id:** a free text box that filters the log panel.

| Row | Panels | Built on |
|---|---|---|
| **Overview** | Healthy pods (per service, red < 1, orange = 1, green ≥ 2) · Requests/s · Server errors (5xx %) · Response time p95 · Firing alerts | `up`, `http_requests_total`, `http_request_duration_seconds_bucket`, `ALERTS` |
| **Traffic and errors (RED)** | Requests/s by service · by status code · p95 by service · Errors/s by service and route | Rate, Errors, Duration method |
| **Pods and resources** | Healthy pods by service (shows the HPA working) · CPU by pod · Memory by pod | `up`, cAdvisor |
| **Business** | Parcels created · Parcels delivered · Dispatches · E-mails (SENT/FAILED) · Logins (success/failure) · Parcel status changes/min · Problems between services/min | `parcelflow_*` counters |
| **Logs (Loki)** | Warnings and errors · All logs of the selected services, filtered by `request_id` | Loki |

Each panel has a description (ⓘ icon) explaining what it shows and which alert relates to it.

Example queries behind the panels:

```promql
# Server errors (%) – "or vector(0)" shows 0 % instead of "No data" when there are no 5xx
(sum(rate(http_requests_total{job="parcelflow", status="5xx"}[$__rate_interval])) or vector(0))
  / sum(rate(http_requests_total{job="parcelflow"}[$__rate_interval]))

# p95 latency per service
histogram_quantile(0.95, sum by (service, le) (rate(http_request_duration_seconds_bucket{job="parcelflow"}[5m])))

# Parcels delivered in the selected time range
sum(increase(parcelflow_parcel_status_changes_total{status="DELIVERED"}[$__range]))
```

---

## 7. Deployment (kustomize and CD)

### 7.1 Kustomize layout

```text
k8s/
├── kustomization.yaml        # app manifests + "- monitoring"
└── monitoring/
    ├── kustomization.yaml    # resources + configMapGenerator
    ├── 00-namespace.yaml     # namespace monitoring
    ├── 10-prometheus.yaml    # SA, ClusterRole, PVC, Deployment, Service :30090
    ├── 20-loki.yaml          # PVC, Deployment, Service loki:3100
    ├── 30-alloy.yaml         # SA, ClusterRole, Deployment
    ├── 40-grafana.yaml       # Deployment, Service :30030
    ├── config/               # prometheus.yml, alerts.yml, loki.yaml, config.alloy, grafana-*.yaml
    └── dashboards/parcelflow.json
```

`configMapGenerator` turns each config file into a ConfigMap with a **content hash in its name**, for example `prometheus-config-7h2k9…`. When you change `alerts.yml`, the name changes, the Deployment references the new name, and Kubernetes restarts Prometheus with the new rules. There is no manual reload and no stale configuration.

The whole system is still deployed with **one command**: `kubectl apply -k k8s/`.

### 7.2 In the CD pipeline

```mermaid
flowchart TB
    A[CI green on main] --> B[CD job on the self-hosted minikube runner]
    B --> C["Create the Secrets from GitHub<br/>parcelflow-secrets + grafana-admin<br/>(Grafana restarted only if its password changed)"]
    C --> D["Deploy this commit's images<br/>kustomize edit set image, kubectl apply -k k8s/"]
    D --> E[Wait until the new pods are ready]
    E --> F[Check the deployed system: e2e tests<br/>including /metrics and X-Request-ID]
    F --> G["Check the monitoring stack<br/>rollout status of prometheus, loki, alloy, grafana<br/>continue-on-error: true"]
    F -- failure --> R[Roll back the application]
    E -- failure --> R
```

The monitoring check **never rolls back the application**. A broken dashboard must not take down a healthy release. Its result is still visible in the run.

For a manual deployment, `scripts/k8s_deploy.sh` does the same steps and prints the Grafana and Prometheus URLs at the end.

---

## 8. How to use it

### 8.1 Open the tools

```bash
IP=$(minikube ip)
echo "Grafana:    http://$IP:30030   (user: admin)"
echo "Prometheus: http://$IP:30090"

# Grafana admin password (stored in the Secret created by CD)
kubectl -n monitoring get secret grafana-admin -o jsonpath='{.data.password}' | base64 -d; echo
```

### 8.2 Day-to-day checks

```bash
kubectl get pods -n monitoring                              # 4 pods Running
kubectl -n monitoring logs deploy/prometheus --tail=20      # configuration errors show here
curl -s http://$(minikube ip):30003/metrics | grep parcelflow_   # one service's raw metrics
```

### 8.3 Investigate a problem: the typical path

1. The **Firing alerts** tile or the Prometheus **Alerts** page says *what* is wrong and *where*, for example `HighErrorRate service="dispatching-service"`.
2. The **Traffic and errors** row shows *since when* and *which route* (Errors/s by service and route).
3. The **Warnings and errors** log panel shows *why*, for example `parcel service unavailable … Connection refused`.
4. Copy a `request_id` from a log line into the **request_id** box to see the complete path of that request through every service.

---

## 9. Demonstration and evidence

All screenshots were taken on minikube on 2026-12-04. Times are local (UTC−5) in Grafana and UTC in the logs. The browser screenshots are cropped to the page content.

### 9.1 Everything runs

```bash
kubectl get pods -n parcelflow
kubectl get pods -n monitoring
```

![Pods of the parcelflow namespace: 2 replicas per service, one database per service, Mailpit](images/01-pods-parcelflow.png)

![Pods of the monitoring namespace: Alloy, Grafana, Loki and Prometheus are Running](images/02-pods-monitoring.png)

### 9.2 Prometheus discovers the services by itself

`http://<minikube-ip>:30090` → **Status → Target health**. The `parcelflow` job has **8/8 up**: 2 pods × 4 services, each with its `service` and `pod` labels. `cadvisor` and `prometheus` are also up. None of these targets is listed by hand.

![Prometheus Target health: cadvisor 1/1 and parcelflow 8/8 up](images/03-prometheus-targets.png)

### 9.3 The dashboard at rest, then with traffic

At rest: 2 healthy pods per service, 0 % errors, no alert firing.

![Grafana overview at rest: all tiles green](images/04-grafana-overview-idle.png)

Traffic generated by running the 18 end-to-end tests 15 times. They register users, create, dispatch and deliver parcels, and send e-mails:

```bash
IP=$(minikube ip)
for i in $(seq 1 15); do
  USER_URL=http://$IP:30001 DISPATCH_URL=http://$IP:30002 PARCEL_URL=http://$IP:30003 \
  NOTIFICATION_URL=http://$IP:30004 MAILPIT_URL=http://$IP:30025 \
  pytest tests/e2e -q -p no:cacheprovider | tail -1
done
```

The **Business** row turns those requests into business numbers:

- 85 parcels created, 48 delivered, 85 dispatches
- 377 e-mails sent, 0 failed
- 17 successful and 17 failed logins (the tests check wrong passwords on purpose)
- 0 problems between services

![Grafana Business row: parcels, dispatches, e-mails, logins](images/05-grafana-business.png)

### 9.4 Following one request (request ID)

```bash
IP=$(minikube ip)
PARCEL=$(curl -s -X POST http://$IP:30003/parcels -H 'Content-Type: application/json' \
  -d '{"sender_name":"Shop","recipient_name":"Bob","recipient_email":"bob@example.com","delivery_address":"1 Main St","weight_kg":1}' \
  | python3 -c 'import sys,json; print(json.load(sys.stdin)["id"])')
curl -i -X POST http://$IP:30002/dispatches -H 'Content-Type: application/json' \
  -H 'X-Request-ID: demo-trace-1' \
  -d "{\"parcel_id\":\"$PARCEL\",\"driver_name\":\"Dan\",\"vehicle\":\"Van 1\"}"
```

The response echoes the ID:

![curl -i answer: 201 Created with x-request-id: demo-trace-1](images/06-request-id-curl.png)

Searching Loki for `demo-trace-1` returns the 7 lines from dispatching-, parcel- and notification-service shown in [section 2.2](#22-request-id-following-one-request-across-services). Typing it in the dashboard's `request_id` box filters the log panel the same way.

Those parcel-service pods were later replaced by the HPA. `kubectl logs` no longer had their lines, but Loki did, which is the point of centralised logging.

### 9.5 Auto-scaling under load (HPA)

```bash
kubectl get hpa -n parcelflow -w        # terminal 1
bash scripts/k8s_hpa_load.sh            # terminal 2: 4 busybox loops calling GET /parcels
```

Before, CPU is 4 % of the request and there are 2 replicas:

![HPA before the load: parcel-service at 4% CPU, 2 replicas](images/07-hpa-idle.png)

Under load, CPU rises to 287 % of the request, and the HPA scales parcel-service **2 → 4 → 5** (the maximum):

![HPA under load: parcel-service CPU 287%/60%, replicas 2 to 4 to 5](images/08-hpa-scaling.png)

The dashboard shows the same event. Healthy pods for parcel-service rise to 5, CPU per pod spikes, and the load-generator pod appears in the CPU and memory panels:

![Grafana Pods and resources row during the load test](images/09-grafana-pods-resources.png)

### 9.6 Alert demo 1: a service loses its redundancy

```bash
kubectl -n parcelflow scale deploy/user-service --replicas=1     # break
kubectl -n parcelflow scale deploy/user-service --replicas=2     # restore afterwards
```

After the 2-minute `for` delay, **ServiceDegraded** fires for user-service with the message *"user-service has only 1 healthy pod(s)"*:

![Prometheus Alerts: ServiceDegraded firing, the 5 others inactive](images/10-alerts-servicedegraded.png)

![ServiceDegraded details: expression, for 2m, labels service=user-service, value 1](images/11-alert-servicedegraded-detail.png)

In Grafana, user-service turns **orange (1 pod)** and **Firing alerts = 1**. The log panel below shows the `WARNING` lines, here the deliberate failed logins from the tests:

![Grafana: user-service 1 pod in orange, 1 firing alert, warnings in the log panel](images/12-grafana-degraded-and-logs.png)

The load test was still running at the same time: parcel-service is at 5 pods and 72.8 requests/s, all `2xx`:

![Grafana: parcel-service at 5 pods and 72.8 req/s while user-service is degraded](images/13-grafana-under-load.png)

### 9.7 Alert demo 2: a dependency goes down

This simulates parcel-service crashing while dispatching-service keeps receiving requests.

```bash
# terminal 1: one dispatch request per second (unknown parcel id, so 404 while parcel-service is up)
IP=$(minikube ip)
while true; do curl -s -o /dev/null -w "%{http_code} " -X POST http://$IP:30002/dispatches \
  -H 'Content-Type: application/json' \
  -d '{"parcel_id":"000000000000000000000000","driver_name":"Demo","vehicle":"Van"}'; sleep 1; done

# terminal 2
kubectl -n parcelflow scale deploy/parcel-service --replicas=0   # break
kubectl -n parcelflow scale deploy/parcel-service --replicas=2   # restore afterwards
```

The answers switch from `404` (parcel not found) to `503` (parcel-service unavailable):

![Terminal: 404 responses turning into 503 when parcel-service is stopped](images/14-dispatch-404-to-503.png)

Two alerts fire, each pointing at a different side of the same incident:

![Prometheus Alerts: HighErrorRate and ParcelServiceUnreachable firing](images/15-alerts-two-firing.png)

- **HighErrorRate:** *"dispatching-service: 82.22% of the requests fail (5xx)"*. This is the symptom users see.

  ![HighErrorRate details: dispatching-service, 82.22%](images/16-alert-higherrorrate.png)

- **ParcelServiceUnreachable:** *"The Dispatching Service could not reach the Parcel Service (138.6 times in 5 min)"*. This is the cause.

  ![ParcelServiceUnreachable details: 138.6 times in 5 min](images/17-alert-parcelunreachable.png)

On the dashboard, Server errors reaches **100 %**, because the only traffic left is the failing dispatch calls. The status-code graph shows `5xx`, and there are **2 firing alerts**. The matching log line in Loki gives the exact technical reason:

```json
{"level": "WARNING", "service": "dispatching-service", "message": "parcel service unavailable",
 "request_id": "c8937a64ad5042059a7e373bc39080c4", "parcel_id": "000000000000000000000000",
 "error": "HTTPConnectionPool(host='parcel-service', port=8000): ... [Errno 111] Connection refused"}
```

![Grafana during the incident: 100% server errors, 2 firing alerts, 5xx in the graphs](images/18-grafana-incident.png)

With metrics, logs and alerts, one incident gets three consistent views:

| View | Shows |
|---|---|
| Alert | something is wrong, and where |
| Graph | since when, and how much |
| Log | why |

---

## 10. Tests

The observability code is covered like the rest of the services:

| Level | What is tested | Count |
|---|---|---|
| Unit: `tests/unit/test_observability.py` (identical in the 4 services) | JSON format and fields, extra fields, exceptions, levels per status, quiet paths at DEBUG, query string never logged, request ID reuse / generation / validation / response header, `/metrics` exposed and excluded handlers | 24 per service |
| Unit: `tests/unit/test_business_metrics.py` | every `parcelflow_*` counter increments on the right event; request ID forwarded to the next service (mocked with `responses`) | per service |
| End-to-end: `tests/e2e/test_observability.py` | on the deployed system, `/metrics` lists the business metrics, and `X-Request-ID` is echoed | 8 |

Totals: unit tests are 85 (user), 78 (dispatching), 131 (parcel) and 62 (notification), with 97–100 % coverage. There are 28 integration tests and 18 end-to-end tests, all passing.

The configuration files were validated with the tools' own checkers before deploying:

```bash
promtool check config prometheus.yml      # also checks alerts.yml
promtool check rules alerts.yml
loki -config.file=loki.yaml -verify-config
alloy validate config.alloy
```

---

## 11. Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| A target is missing in Prometheus | The pod has no `prometheus.io/scrape: "true"` annotation, or is not `Running` | `kubectl get pod <pod> -o jsonpath='{.metadata.annotations}'` |
| Loki logs `disk usage exceeded threshold` and drops logs | The **host** disk is above Loki's threshold (minikube volumes are host folders) | Free disk space. The threshold is 0.98 in `loki.yaml`. Then `kubectl -n monitoring rollout restart deploy/loki deploy/alloy` |
| Pods crash together (MongoDB exit 14, Prometheus, Grafana) | Host disk full | `df -h /`, then `docker builder prune`, `docker image prune` |
| Alloy shows `too far behind` or rate-limit messages after a restart | Catch-up burst of old lines | Temporary. It stops once Alloy has caught up |
| A panel shows "No data" instead of 0 | No series yet (no 5xx ever happened) | Use `or vector(0)` in the query, as in the Server errors panel |
| A new Grafana password is not taken | Grafana reads it only on first start | CD restarts Grafana when the Secret changes. Manually: `kubectl -n monitoring rollout restart deploy/grafana` |
| A config change is not applied | `kubectl apply` was not run with kustomize | Always `kubectl apply -k k8s/`. The ConfigMap hash then triggers the restart |
| Parcel pods stay at 5 after the load test | The `load-generator` pod is still running | `kubectl -n parcelflow delete pod load-generator` |

---

## 12. Design decisions and limitations

### Choices

| Decision | Reason |
|---|---|
| **Alloy** rather than Promtail | Promtail reached end of life in 2026. Alloy is its supported successor. |
| Logs read through the **Kubernetes API** | No privileged pod, no host mounts, one replica is enough on one node. |
| **Pod annotations** for discovery | Adding a service only needs three annotations. Prometheus needs no change. |
| **Single-binary Loki** on a filesystem | Fits a one-node minikube. In production, Loki would use object storage (S3/GCS) and run several replicas. |
| Alerts in **Prometheus** rather than Grafana alerting | The rules are plain YAML in git, checked by `promtool`, and versioned with the code. |
| **Pinned** image and library versions | Reproducible deployments. instrumentator 8.x requires Starlette 1.x, which FastAPI 0.115 does not support, so it is pinned to 7.1.0. |
| Monitoring check is **non-blocking** in CD | Observability problems must not roll back a healthy release. |

### Known limitations and possible improvements

- **No notifications.** Alerts are visible in Prometheus and Grafana but nobody is paged. Next step: add **Alertmanager** and route alerts to e-mail (Mailpit in this lab) or Slack.
- **Scale-to-zero is not detected as "down".** When a Deployment has 0 pods, its targets disappear, so `up` has no series. `ServiceDown` and `ServiceDegraded` stay inactive, and the Healthy pods tile keeps its last value. This is visible in screenshot 18: parcel-service still shows 3. The incident was caught by `ParcelServiceUnreachable` and `HighErrorRate`. A fix is a rule per service such as `absent(up{job="parcelflow", service="parcel-service"} == 1)`, or kube-state-metrics with `kube_deployment_status_replicas_available`.
- **Grafana uses emptyDir.** That's fine because everything is provisioned from git, but users and preferences created in the UI are lost on restart.
- **No distributed tracing.** The request ID gives correlation, but not a timing breakdown per hop. OpenTelemetry with Tempo would add spans.
- **Security for a lab setup.** NodePorts are plain HTTP, and the kubelet certificate is not verified (`insecure_skip_verify`, self-signed in minikube). In production, Grafana would sit behind an Ingress with TLS and SSO.

---

## 13. File reference

| File | Content |
|---|---|
| `*/app/observability.py` | JSON logging, request ID middleware, `/metrics` |
| `*/app/main.py` | business counters and log events |
| `dispatching-service/app/clients.py`, `parcel-service/app/notifier.py` | forward `X-Request-ID` |
| `k8s/20`–`23-*-service.yaml` | `prometheus.io/*` annotations |
| `k8s/monitoring/` | the whole monitoring stack ([section 7.1](#71-kustomize-layout)) |
| `.github/workflows/cd.yml` | `grafana-admin` Secret, "Check the monitoring stack" step |
| `scripts/k8s_deploy.sh` | manual deployment, including monitoring |
| `scripts/k8s_hpa_load.sh` | load generator for the HPA demo |
| `.env.example` | `GRAFANA_ADMIN_PASSWORD` |
| `*/tests/unit/test_observability.py`, `*/tests/unit/test_business_metrics.py`, `tests/e2e/test_observability.py` | tests of the instrumentation |
