# Fraud Detection Service

Python + FastAPI microservice that scores a transaction and returns
`ALLOW`, `REVIEW`, or `BLOCK` with human-readable reasons.

> Honest note: this is a **transparent rule-based scoring engine shaped like
> an ML service** (features -> score -> decision). It is **not** a trained ML
> model. See "Next steps" for how a real model plugs in behind the same API.

## Architecture

```text
Payment service / client
        |  POST /api/v1/fraud/score
        v
FastAPI app (app/main.py)
  - request-id + JSON log middleware (Loki)
  - Prometheus metrics middleware
  - validation (Pydantic, app/models.py)
        |
        v
Scoring engine (app/scoring.py)
  - rules with weights -> risk_score 0-100 -> decision
  - in-memory decision store (idempotency) + velocity history
```

Money rule: amounts are integer **minor units**. `amount_minor: 1234` means 12.34.

## Run locally

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
make run
# service on http://localhost:8080  (docs at /docs)
```

Run command (for your Dockerfile): the app listens on **port 8080** and starts with

```bash
uvicorn app.main:app --host 0.0.0.0 --port 8080
```

Tests and lint:

```bash
make test   # pytest + coverage
make lint   # ruff
```

## API

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/v1/fraud/score` | Score one transaction |
| GET | `/api/v1/fraud/decisions/{transaction_id}` | Get a stored decision |
| GET | `/api/v1/fraud/decisions?limit=20&offset=0` | List decisions, newest first |
| GET | `/healthz` | Liveness probe |
| GET | `/readyz` | Readiness probe |
| GET | `/metrics` | Prometheus metrics |
| GET | `/debug/error`, `/debug/slow` | Only when `ENABLE_DEBUG_ENDPOINTS=true` (troubleshooting practice) |

Normal transaction (expect `ALLOW`):

```bash
curl -s -X POST localhost:8080/api/v1/fraud/score \
  -H 'Content-Type: application/json' \
  -d '{
    "transaction_id": "txn-1001",
    "account_id": "acc-42",
    "amount_minor": 2500,
    "currency": "CAD",
    "merchant_category": "groceries",
    "country": "CA",
    "device_id": "device-1",
    "timestamp": "2026-12-23T15:00:00Z",
    "channel": "POS"
  }'
```

Suspicious transaction (expect `BLOCK` with several reasons):

```bash
curl -s -X POST localhost:8080/api/v1/fraud/score \
  -H 'Content-Type: application/json' \
  -d '{
    "transaction_id": "txn-1002",
    "account_id": "acc-42",
    "amount_minor": 600000,
    "currency": "CAD",
    "merchant_category": "crypto",
    "country": "RU",
    "timestamp": "2026-12-23T03:00:00Z",
    "channel": "ONLINE"
  }'
```

Idempotency: scoring the same `transaction_id` with the same payload returns
the stored decision. Same ID with a **different** payload returns `409`.
Errors always look like `{"error": {"code": "...", "message": "...", "request_id": "..."}}`.

## Scoring rules (weights)

| Rule | Points |
|---|---|
| Amount >= `HIGH_AMOUNT_MINOR` (default 1000.00) | +25 |
| Amount >= 5x that limit | +40 (instead of +25) |
| Country != `HOME_COUNTRY` | +20 |
| High-risk category (crypto, gambling, gift_cards, money_transfer, wire_transfer) | +20 |
| Velocity: >= `VELOCITY_MAX_TRANSACTIONS` in the window | +25 |
| Velocity: elevated (close to the max) | +10 |
| Round amount (multiple of 100.00) | +5 |
| Night-time (00:00-04:59 UTC) | +10 |
| Online / card-not-present channel | +10 |

Decision: score >= `BLOCK_THRESHOLD` (70) -> `BLOCK`,
>= `REVIEW_THRESHOLD` (40) -> `REVIEW`, else `ALLOW`. Score is capped at 100.

## Environment variables

| Variable | Default | Meaning |
|---|---|---|
| `PORT` | `8080` | Listen port |
| `LOG_LEVEL` | `INFO` | Python log level |
| `ENVIRONMENT` | `local` | Shown on `/readyz` |
| `MODEL_VERSION` | `rules-v1` | Returned in every decision |
| `REVIEW_THRESHOLD` / `BLOCK_THRESHOLD` | `40` / `70` | Decision cut-offs |
| `HOME_COUNTRY` | `CA` | Foreign-transaction rule |
| `HIGH_AMOUNT_MINOR` | `100000` | High-amount rule (minor units) |
| `VELOCITY_WINDOW_SECONDS` | `600` | Velocity window |
| `VELOCITY_MAX_TRANSACTIONS` | `5` | Velocity limit in the window |
| `MAX_BODY_BYTES` | `65536` | Request body size limit |
| `ENABLE_DEBUG_ENDPOINTS` | `false` | `/debug/error`, `/debug/slow` |

## Monitoring (Prometheus + Loki)

Metrics: `http_requests_total{method,path,status}`,
`http_request_duration_seconds`, `fraud_decisions_total{decision}`,
`fraud_risk_score` (histogram). `path` is the route pattern, never a raw ID.

Example PromQL:

```promql
# Requests per second by status
sum(rate(http_requests_total[1m])) by (status)

# BLOCK decisions per minute
rate(fraud_decisions_total{decision="BLOCK"}[1m]) * 60

# p95 latency of the score endpoint
histogram_quantile(0.95, sum(rate(http_request_duration_seconds_bucket{path="/api/v1/fraud/score"}[5m])) by (le))

# Average risk score
rate(fraud_risk_score_sum[5m]) / rate(fraud_risk_score_count[5m])
```

Logs: one JSON line per request on stdout with `request_id`, `method`,
`path`, `status`, `duration_ms`, plus `decision`/`risk_score` on scoring.
Example LogQL:

```logql
{app="fraud-detection-service"} | json | decision="BLOCK"
{app="fraud-detection-service"} | json | status >= 500
```

## EKS notes

- Container port: **8080**. Liveness probe `GET /healthz`, readiness probe `GET /readyz`.
- Scrape `/metrics` with a ServiceMonitor (kube-prometheus-stack) or pod annotations.
- Keep `ENABLE_DEBUG_ENDPOINTS=false` outside practice environments.
- Graceful shutdown: uvicorn handles SIGTERM; give the pod a normal
  `terminationGracePeriodSeconds` so in-flight requests finish.

## Load testing (practice)

With the service running (locally or port-forwarded from EKS):

```bash
# hey: 30 seconds, 20 concurrent workers, normal transactions
hey -z 30s -c 20 -m POST -H 'Content-Type: application/json' \
  -d '{"transaction_id":"txn-load","account_id":"acc-1","amount_minor":2500,"currency":"CAD","merchant_category":"groceries","country":"CA","timestamp":"2026-12-23T15:00:00Z","channel":"POS"}' \
  http://localhost:8080/api/v1/fraud/score
```

Note: the same `transaction_id` is idempotent, so for realistic load use k6
with a unique ID per request. Watch p95 latency and `fraud_decisions_total`
in Grafana while it runs.

## Limitations and next steps

- **In-memory store**: decisions and velocity history reset on pod restart,
  and replicas do not share state. Production needs Postgres/Redis.
- **Not ML yet**: next step is training a model (e.g. scikit-learn
  gradient boosting) on labelled transactions, serving it behind the same
  `score()` interface, and keeping rules as guardrails/explanations.
- No auth yet: add API key / mTLS / JWT validation at the gateway or service.
- Event-driven option: consume payment events from Kafka instead of (or in
  addition to) synchronous HTTP scoring.
- Feature store: account history features (avg amount, usual country/device)
  would make velocity and anomaly rules much stronger.
