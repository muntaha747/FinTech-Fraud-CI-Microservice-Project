"""Prometheus metrics.

Label rule: use the route pattern (e.g. /api/v1/fraud/decisions/{transaction_id}),
never the raw URL with IDs in it. Raw IDs create unlimited label values and
slow Prometheus down — this is called "high cardinality".
"""

from prometheus_client import Counter, Histogram

HTTP_REQUESTS_TOTAL = Counter(
    "http_requests_total",
    "Total HTTP requests by method, route pattern and status",
    ["method", "path", "status"],
)

HTTP_REQUEST_DURATION_SECONDS = Histogram(
    "http_request_duration_seconds",
    "HTTP request latency in seconds",
    ["method", "path"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0),
)

FRAUD_DECISIONS_TOTAL = Counter(
    "fraud_decisions_total",
    "Fraud decisions by outcome",
    ["decision"],
)

FRAUD_RISK_SCORE = Histogram(
    "fraud_risk_score",
    "Distribution of fraud risk scores (0-100)",
    buckets=(10, 20, 30, 40, 50, 60, 70, 80, 90, 100),
)
