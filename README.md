# ParcelFlow: a last-mile delivery platform

[![CI](https://github.com/GT-Codeur/last-mile-ccgc-5504/actions/workflows/ci.yml/badge.svg)](https://github.com/GT-Codeur/last-mile-ccgc-5504/actions/workflows/ci.yml)
[![CD](https://github.com/GT-Codeur/last-mile-ccgc-5504/actions/workflows/cd.yml/badge.svg)](https://github.com/GT-Codeur/last-mile-ccgc-5504/actions/workflows/cd.yml)

> **ParcelFlow:** registers parcels, assigns them to drivers, tracks them to the customer's door and e-mails the recipient at every step. It is built as four microservices that are containerized, deployed on Kubernetes, tested and released automatically by a CI/CD pipeline, and monitored with metrics, centralized logs and alerts.

---

## Contents

1. [Context: the problem](#1-context-the-problem)
2. [Solution strategy](#2-solution-strategy)
3. [Tools and technologies](#3-tools-and-technologies)
4. [Architecture](#4-architecture)
5. [Application flow](#5-application-flow)
6. [Delivery flow: from a commit to production](#6-delivery-flow-from-a-commit-to-production)
7. [Deploy it step by step](#7-deploy-it-step-by-step)
8. [Verify the deployment](#8-verify-the-deployment)
9. [Testing strategy](#9-testing-strategy)
10. [Security practices](#10-security-practices)
11. [Repository structure](#11-repository-structure)
12. [Detailed documentation](#12-detailed-documentation)

---

## 1. Context: the problem

"Last mile" is the final leg of a delivery: from the local depot to the customer's door. It is the most expensive and most visible part of logistics. A failed or late delivery is the one the customer sees and complains about.

A last-mile company has to:

- **Register parcels** coming from merchants and give each one a tracking number.
- **Assign parcels to drivers and vehicles**, then follow them through *in transit → out for delivery → delivered / failed*.
- **Keep the recipient informed** at every change of status.
- **Let staff sign in** to the tools that do all this.

Built as one monolithic application deployed by hand, such a system runs into typical problems:

| # | Problem | Consequence for the business |
|---|---|---|
| P1 | **Everything in one block.** A bug in e-mail sending can crash parcel registration. | One failure stops all deliveries. |
| P2 | **Uneven load.** Tracking and dispatching are busy at peak hours (morning loading, holidays). The user module is not. | You must scale the whole application, or it slows down at the worst moment. |
| P3 | **"It works on my machine."** Different Python versions and libraries on each laptop and server. | Bugs appear only in production. Onboarding is slow. |
| P4 | **Manual, risky releases.** Copying files and restarting servers by hand, with no automatic tests. | Releases are rare, stressful and sometimes break production. Rolling back is slow. |
| P5 | **No visibility.** When a parcel is stuck or e-mails stop, nobody knows until a customer calls. Logs sit on several machines. | Problems are found late and diagnosed slowly. |
| P6 | **Secrets in code.** Database passwords and keys written in config files and committed. | Security risk, especially in a public repository. |

The goal of the project is to design, build and operate ParcelFlow so that each of these problems has a concrete, automated answer.

---

## 2. Solution strategy

The solution follows the DevOps lifecycle: **design → package → run → automate → observe**. Each stage answers one or more of the problems above.

```mermaid
flowchart LR
    A["1. Design<br/>4 microservices<br/>1 database each"] --> B["2. Package<br/>Docker images<br/>Docker Compose"]
    B --> C["3. Run<br/>Kubernetes (minikube)<br/>self-healing, autoscaling"]
    C --> D["4. Automate<br/>GitHub Actions CI/CD<br/>tests, images, deploy, rollback"]
    D --> E["5. Observe<br/>Prometheus, Loki,<br/>Grafana, alerts"]
    E -. "feedback: alerts, dashboards" .-> A
```

| Stage | What we did | Problems solved |
|---|---|---|
| **1. Design: microservices** | We split the domain into **4 independent FastAPI services** (users, parcels, dispatching, notifications). Each has **its own database**, chosen for its data (PostgreSQL, MongoDB, Redis). They talk over REST only. Notification failures never block a parcel update. | P1, P2 |
| **2. Package: containers** | Each service is a **Docker image**: multi-stage build, slim base, non-root user, HEALTHCHECK. **Docker Compose** runs the whole system locally with one command. | P3 |
| **3. Run: orchestration** | **Kubernetes** runs 2+ replicas per service with liveness and readiness probes. It restarts crashed pods and does rolling updates. The **HorizontalPodAutoscaler** adds pods (2 → 5) when CPU passes 60 %. Configuration comes from ConfigMaps and passwords from Secrets. | P1, P2, P6 |
| **4. Automate: CI/CD** | **GitHub Actions CI** runs on every push and PR: unit tests (coverage ≥ 80 %), integration tests against real databases (Testcontainers), a full Docker Compose smoke test, then pushes the images to **GHCR** tagged with the commit SHA. **CD** deploys that exact SHA to the cluster, runs end-to-end tests against it, and **rolls back automatically** if anything fails. | P3, P4 |
| **5. Observe: monitoring and logging** | Every service writes **structured JSON logs** with a **request ID** that follows a request across services, and exposes **Prometheus metrics** (HTTP and business). **Prometheus** collects the metrics and evaluates **6 alert rules**. **Grafana Alloy** sends the logs to **Loki**. **Grafana** shows everything on one dashboard. | P5 |
| **Across all stages: security** | We keep secrets in `.env` (git-ignored), Kubernetes Secrets and GitHub encrypted secrets. Containers run as non-root, CI tokens have least privilege, and passwords are hashed with PBKDF2. | P6 |

---

## 3. Tools and technologies

| Category | Tool | Version | Why we use it |
|---|---|---|---|
| **Language and framework** | Python | 3.12 | One language for all services and tests |
| | FastAPI + Uvicorn | 0.115.0 / 0.30.6 | Fast async REST APIs with automatic validation (Pydantic) and Swagger docs at `/docs` |
| | SQLAlchemy, psycopg2 | 2.0.35 / 2.9.9 | PostgreSQL access (users, dispatches) |
| | PyMongo | 4.9.1 | MongoDB access (parcels and their history) |
| | redis-py | 5.0.8 | Redis access (notification log) |
| | PyJWT | 2.9.0 | Login tokens (JWT) |
| **Databases** | PostgreSQL | 16-alpine | Relational data: users, dispatches |
| | MongoDB | 7 | Flexible documents: parcels with an embedded status history |
| | Redis | 7-alpine | Fast store for the notification history |
| | Mailpit | latest | Fake SMTP server with a web inbox, to see real e-mails without a mail account |
| **Containers** | Docker | 24+ | Same image on every laptop, in CI and in the cluster |
| | Docker Compose | v2 | Run the 9 containers locally with one command |
| **Orchestration** | Kubernetes (minikube) | 1.37 | Replicas, self-healing, rolling updates, service discovery (DNS), Secrets and ConfigMaps |
| | kubectl + kustomize | 5.7.1 | One command deploys everything (`kubectl apply -k k8s/`). CD sets the image tag per commit |
| | metrics-server + HPA | addon | Autoscaling of parcel- and dispatching-service on CPU |
| **CI/CD** | GitHub Actions | n/a | CI on GitHub-hosted runners, CD on a **self-hosted runner** that can reach minikube |
| | GitHub Container Registry (GHCR) | n/a | Stores the 4 images, tagged `:<commit-sha>` and `:latest` |
| | GitHub encrypted secrets | n/a | `PARCELFLOW_ENV` holds all passwords for CD |
| **Testing** | pytest, pytest-cov | 8.3.3 / 5.0.0 | Unit tests with a coverage gate (≥ 80 %) |
| | FastAPI TestClient (httpx) | 0.27.2 | Call the API in-process, no server needed |
| | Testcontainers | 4.8.2 | Throwaway real PostgreSQL, MongoDB and Redis for integration tests |
| | responses | 0.25.3 | Mock HTTP calls between services in unit tests |
| | mongomock, fakeredis | 4.2.0 / 2.25.1 | In-memory MongoDB and Redis so unit tests need no database |
| **Monitoring** | Prometheus | 3.5.0 | Collects metrics every 15 s, stores them, evaluates alert rules |
| | prometheus-fastapi-instrumentator, prometheus-client | 7.1.0 / 0.26.0 | `/metrics` endpoint, HTTP and business metrics in each service |
| | cAdvisor (in the kubelet) | n/a | CPU and memory per container |
| **Logging** | Python `logging` (JSON formatter) | stdlib | One JSON object per line, with `request_id` |
| | Grafana Alloy | 1.13.0 | Collects the container logs and ships them to Loki |
| | Loki | 3.7.0 | Stores and indexes logs, queried with LogQL |
| **Visualisation** | Grafana | 12.4.0 | Dashboard, log search and alert view, provisioned from git |

---

## 4. Architecture

### 4.1 The four services

| Service | Port (Compose / Kubernetes) | Database | Responsibility |
|---|---|---|---|
| **user-service** | 8001 / 30001 | PostgreSQL | Accounts, login (JWT), profiles |
| **parcel-service** | 8003 / 30003 | MongoDB | Parcels, tracking numbers, **status rules** (state machine) and history. Alerts the Notification Service on every status change |
| **dispatching-service** | 8002 / 30002 | PostgreSQL | Assigns parcels to drivers and vehicles, moves deliveries forward. Updates parcels **through the Parcel Service API** |
| **notification-service** | 8004 / 30004 | Redis | Sends the e-mails (SMTP → Mailpit) and keeps their history |

### 4.2 Deployment view (Kubernetes)

```mermaid
flowchart TB
    U([Staff / client apps]) -->|NodePort 30001-30004| SVC
    OP([Operator]) -->|30030 Grafana<br/>30090 Prometheus| MON

    subgraph K8S[minikube cluster]
        subgraph PF[namespace parcelflow]
            SVC{{Kubernetes Services<br/>DNS + load balancing}}
            US[user-service<br/>2 pods]
            DS[dispatching-service<br/>2-5 pods, HPA]
            PS[parcel-service<br/>2-5 pods, HPA]
            NS[notification-service<br/>2 pods]
            UDB[(user-db<br/>PostgreSQL)]
            DDB[(dispatch-db<br/>PostgreSQL)]
            PDB[(parcel-db<br/>MongoDB)]
            NDB[(notification-db<br/>Redis)]
            MP[Mailpit<br/>SMTP + inbox :30025]
            SVC --> US & DS & PS & NS
            DS -->|REST| PS
            PS -->|REST| NS
            NS -->|SMTP| MP
            US --- UDB
            DS --- DDB
            PS --- PDB
            NS --- NDB
        end
        subgraph MON[namespace monitoring]
            PR[(Prometheus)]
            LK[(Loki)]
            AL[Alloy]
            GF[Grafana]
        end
        PR -. "scrape /metrics" .-> US & DS & PS & NS
        AL -. "collect logs" .-> PF
        AL --> LK
        GF --> PR & LK
    end
```

Key points:

- **Database per service.** No service reads another service's tables. Data is only shared through the APIs.
- **Service discovery.** Services call each other by name (`http://parcel-service:8000`), resolved by Kubernetes DNS. In Docker Compose, Docker DNS does the same.
- **Databases are StatefulSets** with a persistent volume. They are not exposed outside the cluster.
- **Probes.** `/health` is the liveness probe (the process is alive). `/ready` is the readiness probe (the database answers). A pod receives traffic only when it is ready.

---

## 5. Application flow

### 5.1 The life of a parcel

```mermaid
sequenceDiagram
    autonumber
    actor M as Merchant / staff
    participant U as user-service
    participant P as parcel-service
    participant D as dispatching-service
    participant N as notification-service
    participant E as Mailpit (recipient inbox)

    M->>U: POST /users, then POST /auth/login
    U-->>M: JWT access token
    M->>P: POST /parcels (sender, recipient, address, weight)
    P-->>M: 201, tracking number PCL-…, status CREATED
    M->>D: POST /dispatches (parcel_id, driver, vehicle)
    D->>P: GET /parcels/{id} (does it exist? can it be dispatched?)
    D->>P: PATCH /parcels/{id}/status DISPATCHED
    P->>N: POST /notifications
    N->>E: e-mail "your parcel is dispatched"
    D-->>M: 201 dispatch ASSIGNED
    loop IN_TRANSIT, OUT_FOR_DELIVERY, DELIVERED
        M->>D: PATCH /dispatches/{id}/status
        D->>P: PATCH /parcels/{id}/status
        P->>N: POST /notifications
        N->>E: e-mail with the new status
    end
    M->>P: GET /parcels/track/{tracking_number}
    P-->>M: status + full history
```

### 5.2 Parcel status rules

parcel-service owns these rules. Any other transition is refused with **409 Conflict**.

```mermaid
stateDiagram-v2
    [*] --> CREATED
    CREATED --> DISPATCHED
    CREATED --> CANCELLED
    DISPATCHED --> IN_TRANSIT
    DISPATCHED --> CANCELLED
    IN_TRANSIT --> OUT_FOR_DELIVERY
    OUT_FOR_DELIVERY --> DELIVERED
    OUT_FOR_DELIVERY --> DELIVERY_FAILED
    DELIVERY_FAILED --> OUT_FOR_DELIVERY
    DELIVERY_FAILED --> CANCELLED
    DELIVERED --> [*]
    CANCELLED --> [*]
```

### 5.3 Walk-through with real requests

These are real responses from the deployed system. On Kubernetes, `IP=$(minikube ip)`. With Docker Compose, replace `$IP:3000X` with `localhost:800X`.

**1. Create an account and log in**

```bash
curl -X POST http://$IP:30001/users -H 'Content-Type: application/json' \
  -d '{"full_name":"Alice Martin","email":"alice.doc@example.com","password":"S3cret!pass"}'
```
```json
{"id":40,"email":"alice.doc@example.com","full_name":"Alice Martin","created_at":"2026-12-05T00:34:04.902475"}
```
```bash
curl -X POST http://$IP:30001/auth/login -H 'Content-Type: application/json' \
  -d '{"email":"alice.doc@example.com","password":"S3cret!pass"}'
```
```json
{"access_token":"eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9…","token_type":"bearer"}
```

**2. Register a parcel.** It gets a tracking number and starts in `CREATED`.

```bash
curl -X POST http://$IP:30003/parcels -H 'Content-Type: application/json' \
  -d '{"sender_name":"Shop","recipient_name":"Bob","recipient_email":"bob@example.com","delivery_address":"1 Main St","weight_kg":1.5}'
```
```json
{"id":"6b135bf630c6024c7cd19552","tracking_number":"PCL-9F0B9BBD","status":"CREATED",
 "history":[{"status":"CREATED","note":"Parcel registered","timestamp":"2026-12-05T00:33:58.175000Z"}], …}
```

**3. Assign it to a driver.** dispatching-service checks the parcel with parcel-service and moves it to `DISPATCHED`.

```bash
curl -X POST http://$IP:30002/dispatches -H 'Content-Type: application/json' \
  -d '{"parcel_id":"6b135bf630c6024c7cd19552","driver_name":"Dan","vehicle":"Van 1"}'
```
```json
{"id":126,"parcel_id":"6b135bf630c6024c7cd19552","driver_name":"Dan","vehicle":"Van 1","status":"ASSIGNED", …}
```

**4. Move the delivery forward.** Each call updates the parcel and sends an e-mail.

```bash
for s in IN_TRANSIT OUT_FOR_DELIVERY DELIVERED; do
  curl -X PATCH http://$IP:30002/dispatches/126/status -H 'Content-Type: application/json' -d "{\"status\":\"$s\"}"
done
```

**5. Track the parcel** with its full history:

```bash
curl http://$IP:30003/parcels/track/PCL-9F0B9BBD
```
```json
{"tracking_number":"PCL-9F0B9BBD","status":"DELIVERED","history":[
  {"status":"CREATED","note":"Parcel registered"}, {"status":"DISPATCHED","note":"Assigned to Dan"},
  {"status":"IN_TRANSIT"}, {"status":"OUT_FOR_DELIVERY"}, {"status":"DELIVERED"}], …}
```

**6. The recipient was informed.** Their notifications are listed by the API and visible in Mailpit at `http://$IP:30025`.

```bash
curl "http://$IP:30004/notifications?recipient=bob@example.com"
```
```json
[{"id":430,"recipient":"bob@example.com","subject":"Parcel PCL-9F0B9BBD: delivered",
  "message":"Hello Bob, your parcel PCL-9F0B9BBD is now: delivered.","status":"SENT", …}, …]
```

**7. Business rules are enforced.** A delivered parcel cannot go back in transit:

```bash
curl -X PATCH http://$IP:30002/dispatches/126/status -H 'Content-Type: application/json' -d '{"status":"IN_TRANSIT"}'
```
```json
{"detail":"Cannot change status from DELIVERED to IN_TRANSIT"}      (HTTP 409)
```

### 5.4 API summary

Interactive docs (Swagger) are available on every service at `/docs`.

| Service | Endpoints |
|---|---|
| **User** | `POST /users`, `GET /users`, `GET /users/{id}`, `PUT /users/{id}`, `DELETE /users/{id}`, `POST /auth/login`, `GET /auth/me` |
| **Parcel** | `POST /parcels`, `GET /parcels?status=`, `GET /parcels/{id}`, `GET /parcels/track/{tracking_number}`, `PATCH /parcels/{id}/status` |
| **Dispatching** | `POST /dispatches`, `GET /dispatches?driver_name=&parcel_id=`, `GET /dispatches/{id}`, `PATCH /dispatches/{id}/status` |
| **Notification** | `POST /notifications`, `GET /notifications?recipient=`, `GET /notifications/{id}` |
| **All** | `GET /health` (liveness), `GET /ready` (readiness), `GET /metrics` (Prometheus) |

### 5.5 What happens when something fails

| Failure | Behaviour | How you see it |
|---|---|---|
| parcel-service is down | dispatching-service saves nothing and answers **503** (no half-created dispatch) | Alerts `ParcelServiceUnreachable` + `HighErrorRate`, `WARNING` logs |
| notification-service or SMTP is down | The parcel update **still succeeds**. The notification is best effort | Alert `NotificationsFailing`, "Problems between services" panel |
| A pod crashes | Kubernetes restarts it. The other replica keeps serving | Alert `ServiceDegraded` / `ServiceDown`, "Healthy pods" tile |
| Traffic peak | The HPA adds pods (up to 5) | "Healthy pods by service" and "CPU by pod" panels |
| A bad release | CD's end-to-end tests fail, and CD runs `kubectl rollout undo` | Red CD run in GitHub Actions |

---

## 6. Delivery flow: from a commit to production

```mermaid
flowchart TB
    DEV[Developer: feature branch] -->|pull request| CI1

    subgraph CI[CI: GitHub-hosted runners, .github/workflows/ci.yml]
        CI1["test (matrix x4 services)<br/>unit tests + coverage ≥ 80 %<br/>integration tests (Testcontainers)"]
        CI2["compose-smoke<br/>docker compose up --wait<br/>all 9 containers healthy"]
        CI3["push-images (main only)<br/>ghcr.io/…/&lt;service&gt;:&lt;sha&gt; and :latest"]
        CI1 --> CI2 --> CI3
    end

    CI2 -->|green PR| MERGE[Review + merge to main]
    MERGE --> CI1
    CI3 -->|workflow_run: CI succeeded| CD1

    subgraph CD[CD: self-hosted runner next to minikube, .github/workflows/cd.yml]
        CD1["Create Secrets from PARCELFLOW_ENV<br/>(parcelflow-secrets, grafana-admin)"]
        CD2["kustomize edit set image … :&lt;sha&gt;<br/>kubectl apply -k k8s/"]
        CD3[rollout status: wait for new pods]
        CD4[end-to-end tests against the cluster]
        CD5[check the monitoring stack<br/>non-blocking]
        RB[[kubectl rollout undo]]
        CD1 --> CD2 --> CD3 --> CD4 --> CD5
        CD3 -- fails --> RB
        CD4 -- fails --> RB
    end
```

- **Traceability.** The image running in the cluster carries the **commit SHA** as its tag, so you always know which code is in production.
- **Same artifact everywhere.** CD deploys the exact images that CI tested. Nothing is rebuilt.
- **Safety nets.** A PR cannot be merged with red tests. A release that fails its end-to-end tests is rolled back automatically. Only one deployment runs at a time (`concurrency: deploy`).
- **Why a self-hosted runner?** minikube runs on a laptop that GitHub's cloud runners cannot reach. The runner on that machine polls GitHub, so no inbound port is opened.

---

## 7. Deploy it step by step

There are three ways to run ParcelFlow. Start with **A** to try it, use **B** for a full Kubernetes deployment by hand, and **C** for the automated pipeline.

### Prerequisites

| Tool | Needed for | Check |
|---|---|---|
| Git | all | `git --version` |
| Docker Engine or Docker Desktop (Compose v2) | A, B, C | `docker compose version` |
| minikube (≥ 4 GB RAM free) | B, C | `minikube version` |
| kubectl | B, C | `kubectl version --client` |
| Python 3.12 | running the tests | `python3 --version` |

### A. Local run with Docker Compose (about 3 minutes)

```bash
# 1. Get the code
git clone https://github.com/GT-Codeur/last-mile-ccgc-5504.git
cd last-mile-ccgc-5504

# 2. Create your configuration (never committed). Edit the passwords.
cp .env.example .env

# 3. Build the images and start the 9 containers (4 services, 4 databases, Mailpit)
docker compose up -d --build --wait

# 4. Check: every container is "running (healthy)"
docker compose ps

# 5. Run the full business flow test
bash scripts/smoke_test.sh
```

| What | URL |
|---|---|
| Swagger UIs | http://localhost:8001/docs · :8002/docs · :8003/docs · :8004/docs |
| E-mail inbox (Mailpit) | http://localhost:8025 |

Stop with `docker compose down`. Add `-v` to also delete the data.

### B. Kubernetes on minikube, by hand

```bash
# 1. Stop the Compose stack (it uses the same ports) and build the images
docker compose down
docker compose build

# 2. Start the cluster with enough resources and enable the metrics needed by the HPA
minikube start --cpus=4 --memory=4096
minikube addons enable metrics-server

# 3. Copy the local images into minikube
bash scripts/k8s_load_images.sh

# 4. Deploy everything. The script:
#    - creates the namespaces parcelflow and monitoring
#    - creates the Secrets from .env (parcelflow-secrets, grafana-admin)
#    - runs kubectl apply -k k8s/ (databases, services, HPA, monitoring)
#    - waits until every database, service and monitoring pod is ready
bash scripts/k8s_deploy.sh

# 5. Check
kubectl get pods -n parcelflow      # 4 databases, Mailpit, 2 pods per service, all 1/1 Running
kubectl get pods -n monitoring      # prometheus, loki, alloy, grafana
kubectl get hpa  -n parcelflow
```

| What | URL (`minikube ip` gives the address) |
|---|---|
| Services | `http://<ip>:30001` … `:30004` (+ `/docs`) |
| Mailpit | `http://<ip>:30025` |
| Grafana (user `admin`, password = `GRAFANA_ADMIN_PASSWORD` from `.env`) | `http://<ip>:30030` |
| Prometheus | `http://<ip>:30090` |

To use `localhost` instead, run `bash scripts/k8s_portforward.sh` in another terminal (ports 8001–8004 and 8025), then `bash scripts/smoke_test.sh`.

Remove everything with `kubectl delete namespace parcelflow monitoring`. This also deletes the data.

### C. Automated deployment with GitHub Actions (CI/CD)

**One-time setup** (repository owner):

1. **Cluster machine:** do steps B.2 once (`minikube start`, `metrics-server`).
2. **Self-hosted runner:** in GitHub, go to *Settings → Actions → Runners → New self-hosted runner* (Linux x64). Follow the commands **in a folder outside the repository**. When asked for labels, add **`minikube`**. Start it with `./run.sh`, or install it as a service with `sudo ./svc.sh install && sudo ./svc.sh start`.
3. **Secret:** in *Settings → Secrets and variables → Actions*, create **`PARCELFLOW_ENV`** with the full content of your `.env`, including `GRAFANA_ADMIN_PASSWORD`.
4. **Images:** the GHCR packages `last-mile-ccgc-5504/<service>` must be **public**, so minikube can pull them without credentials. Set this in *Packages → package settings → Change visibility*.

**Every release after that:**

```bash
git switch -c feat/my-change
# … code + tests …
git push -u origin feat/my-change    # open a PR: CI runs tests + compose smoke test
# merge the PR once CI is green
```

The merge to `main` triggers CI (tests → images pushed with the commit SHA), then CD (secrets → deploy → wait → e2e tests → monitoring check, with rollback on failure). Follow it in the **Actions** tab. A full CD run takes about 1–2 minutes when the images are already cached on the node.

---

## 8. Verify the deployment

| Check | Command or place | Expected |
|---|---|---|
| Pods are healthy | `kubectl get pods -n parcelflow` | all `1/1 Running` |
| The system works end to end | `pytest tests/e2e` with the `*_URL` variables (see [k8s/README.md](k8s/README.md)) or `bash scripts/smoke_test.sh` | `18 passed` |
| Service discovery | `kubectl exec -n parcelflow deploy/dispatching-service -- python -c "import urllib.request;print(urllib.request.urlopen('http://parcel-service:8000/health').read())"` | parcel-service health JSON |
| Autoscaling | `kubectl get hpa -n parcelflow -w` + `bash scripts/k8s_hpa_load.sh` | replicas rise from 2 toward 5. Afterwards: `kubectl -n parcelflow delete pod load-generator` |
| Monitoring | Prometheus → *Status → Target health* | `parcelflow 8/8 up` |
| Dashboard | Grafana → *ParcelFlow overview* | all tiles green, 0 firing alerts |

The monitoring demonstration, with screenshots of alerts firing, autoscaling and request tracing, is in [docs/monitoring/README.md, section 9](docs/monitoring/README.md#9-demonstration-and-evidence).

---

## 9. Testing strategy

```mermaid
flowchart TB
    E2E["End-to-end: 18 tests<br/>real deployed system (Compose or Kubernetes)<br/>run by CD after every deployment"]
    INT["Integration: 28 tests<br/>each service against a real database (Testcontainers)"]
    UNIT["Unit: 356 tests<br/>business rules, API, logging, metrics<br/>coverage 97-100 % (gate: 80 %)"]
    UNIT --> INT --> E2E
```

| Level | Location | Runs in | Examples |
|---|---|---|---|
| Unit | `<service>/tests/unit` | CI (every push/PR) | status transitions, validation errors, JWT, JSON log format, metric counters |
| Integration | `<service>/tests/integration` | CI | SQL queries on real PostgreSQL, Mongo history, Redis storage |
| Smoke | CI job `compose-smoke` | CI | the whole stack starts and every container becomes healthy |
| End-to-end | `tests/e2e` | CD, after deploying | full delivery flow, failure cases (404/409/422), `/metrics`, `X-Request-ID` |

Run them locally:

```bash
cd parcel-service
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
pytest tests/unit --cov=app        # fast, no Docker needed
pytest tests/integration           # needs Docker (Testcontainers)
```

---

## 10. Security practices

- **No secrets in git.** Passwords and the JWT key live in `.env` (git-ignored; `.env.example` shows the format). On Kubernetes they are in **Secrets**, created from `.env` or from the GitHub secret `PARCELFLOW_ENV`.
- **Least privilege.**
  - Containers run as a **non-root** user.
  - The CI token is `contents: read`. Only the image job has `packages: write`.
  - Prometheus and Alloy have read-only RBAC.
- **Passwords** are hashed with PBKDF2-SHA256 and a salt, and never logged. Login errors don't reveal whether the e-mail exists.
- **Databases** are not exposed outside the Docker network or the cluster.
- **Logs** never contain the query string, passwords or tokens. Request IDs from clients are validated.
- **Pinned versions** for images and libraries make builds reproducible.

---

## 11. Repository structure

```text
.
├── user-service/              # FastAPI app, Dockerfile, requirements, tests/unit, tests/integration
├── parcel-service/            #   (same layout for the four services)
├── dispatching-service/
├── notification-service/
├── docker-compose.yml         # local run: 4 services + 4 databases + Mailpit
├── .env.example               # configuration template (copy to .env)
├── k8s/                       # Kubernetes manifests (kustomize)
│   ├── 00-namespace.yaml … 30-hpa.yaml
│   ├── kustomization.yaml
│   └── monitoring/            # Prometheus, Loki, Alloy, Grafana, alert rules, dashboard
├── tests/e2e/                 # end-to-end tests against a running system
├── scripts/                   # smoke test, k8s deploy, image load, port-forward, HPA load
├── .github/workflows/         # ci.yml, cd.yml
└── docs/                      # architecture and monitoring documentation
```

---

## 12. Detailed documentation

| Document | Content |
|---|---|
| [docs/architecture.md](docs/architecture.md) | Part 1: service interactions, sequence diagrams, design decisions |
| [k8s/README.md](k8s/README.md) | Part 2: every Kubernetes manifest, run/test commands, HPA demo |
| [docs/monitoring/README.md](docs/monitoring/README.md) | Part 3: metrics, logs, alerts, dashboard, with screenshots of a real demonstration |
| [.github/workflows/ci.yml](.github/workflows/ci.yml), [cd.yml](.github/workflows/cd.yml) | The pipeline itself, with comments |
