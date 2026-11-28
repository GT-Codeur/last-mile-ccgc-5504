# ParcelFlow: Microservices Project, Part 1 (Group 04, CCGC 5504 DevOps)

Four REST microservices (FastAPI), each with its own database, containerized with Docker and run together with Docker Compose.

| Service | Port (host) | Database | Role |
|---|---|---|---|
| user-service | 8001 | PostgreSQL | Register, login (JWT), user profiles |
| dispatching-service | 8002 | PostgreSQL | Assigns parcels to drivers and moves deliveries forward; updates parcels through the Parcel Service API |
| parcel-service | 8003 | MongoDB | Parcels, tracking numbers, status rules and history; alerts the Notification Service on every status change |
| notification-service | 8004 | Redis | Sends emails (via Mailpit) and keeps the notification history |

## Requirements
Docker Desktop (with Compose v2). Nothing else is needed to run it.

## Run
```bash
cp .env.example .env        # then edit the passwords/secret
docker compose up -d --build
docker compose ps           # all containers should be running / healthy
bash scripts/smoke_test.sh  # full flow test
```
Interactive API docs (Swagger): http://localhost:8001/docs, :8002/docs, :8003/docs, :8004/docs
Email inbox (Mailpit): http://localhost:8025

Stop: `docker compose down` (add `-v` to also delete the data).
Logs: `docker compose logs -f parcel-service`

## API summary
**User Service**: `POST /users`, `GET /users`, `GET /users/{id}`, `PUT /users/{id}`, `DELETE /users/{id}`, `POST /auth/login`, `GET /auth/me`, `GET /health`, `GET /ready`
**Dispatching Service**: `POST /dispatches`, `GET /dispatches?driver_name=&parcel_id=`, `GET /dispatches/{id}`, `PATCH /dispatches/{id}/status`, `GET /health`, `GET /ready`
**Parcel Service**: `POST /parcels`, `GET /parcels?status=`, `GET /parcels/{id}`, `GET /parcels/track/{tracking_number}`, `PATCH /parcels/{id}/status`, `GET /health`, `GET /ready`
**Notification Service**: `POST /notifications`, `GET /notifications?recipient=`, `GET /notifications/{id}`, `GET /health`, `GET /ready`

## Docker best practices used
- Multistage builds (dependencies built in one stage, small runtime image)
- `python:3.12-slim` base image
- Runs as a non-root user
- Secrets and URLs come from environment variables (`.env`, not committed)
- HEALTHCHECK in every image; Compose waits for healthy databases
- Databases are not exposed to the host, only on the internal network

See `docs/architecture.md` for the diagrams.
