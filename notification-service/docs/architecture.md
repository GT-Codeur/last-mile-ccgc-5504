# Architecture (Part 1)

## Service interaction

```mermaid
flowchart TB
    Client([Client: browser / Postman])
    subgraph backend [Docker network: backend]
        US[User Service<br/>FastAPI :8000]
        DS[Dispatching Service<br/>FastAPI :8000]
        PS[Parcel Service<br/>FastAPI :8000]
        NS[Notification Service<br/>FastAPI :8000]
        MP[Mailpit<br/>SMTP + inbox]
        UDB[(PostgreSQL)]
        DDB[(PostgreSQL)]
        PDB[(MongoDB)]
        NDB[(Redis)]
    end
    Client -->|8001| US
    Client -->|8002| DS
    Client -->|8003| PS
    Client -->|8004| NS
    DS -->|HTTP| PS
    PS -->|HTTP| NS
    NS -->|SMTP| MP
    US --- UDB
    DS --- DDB
    PS --- PDB
    NS --- NDB
```

Dispatching updates parcels through the Parcel Service API. The Parcel Service sends an alert to the Notification Service on every status change.

## Sequence: dispatch a parcel and deliver it

```mermaid
sequenceDiagram
    participant C as Client
    participant D as Dispatching Service
    participant P as Parcel Service
    participant N as Notification Service
    C->>D: POST /dispatches {parcel_id, driver_name}
    D->>P: GET /parcels/{id}
    P-->>D: parcel (status CREATED)
    D->>P: PATCH /parcels/{id}/status DISPATCHED
    P->>N: POST /notifications (alert)
    P-->>D: 200 parcel
    D-->>C: 201 dispatch
    C->>D: PATCH /dispatches/{id}/status DELIVERED
    D->>P: PATCH /parcels/{id}/status DELIVERED
    P->>N: POST /notifications (alert)
    P-->>D: 200 parcel
    D-->>C: 200 dispatch
```

## Parcel status flow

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

## Design decisions

| Decision | Reason |
|---|---|
| One database per service | Services are independent; no shared tables or cross-DB foreign keys |
| PostgreSQL (users, dispatches), MongoDB (parcels), Redis (notifications) | Polyglot persistence: relational data, flexible documents with history, fast alert log |
| Parcel Service owns the status rules | One place decides which status changes are valid (state machine, 409 on invalid) |
| Dispatching saves nothing if the Parcel Service call fails | Simple consistency without distributed transactions |
| Notification failures never break a parcel update | Parcel Service calls it best effort (short timeout, errors ignored) |
| Mailpit as SMTP server | Real emails can be seen at http://localhost:8025 with no mail account |
| /health and /ready endpoints | Reused as Kubernetes probes in Part 2 |
| Docker service names as hostnames | Docker DNS is the service discovery in Compose (Kubernetes DNS in Part 2) |
