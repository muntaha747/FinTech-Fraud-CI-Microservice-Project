"""HTTP API tests through FastAPI's TestClient."""

from tests.conftest import make_txn


def test_health_and_ready(client):
    assert client.get("/healthz").json()["status"] == "ok"
    assert client.get("/readyz").json()["status"] == "ready"


def test_score_normal_transaction(client):
    resp = client.post("/api/v1/fraud/score", json=make_txn())
    assert resp.status_code == 200
    body = resp.json()
    assert body["decision"] == "ALLOW"
    assert body["model_version"] == "rules-v1"
    assert resp.headers["x-request-id"]


def test_score_suspicious_transaction(client):
    resp = client.post(
        "/api/v1/fraud/score",
        json=make_txn(
            transaction_id="txn-bad",
            amount_minor=600_000,
            merchant_category="gambling",
            country="RU",
            channel="ONLINE",
            timestamp="2026-12-23T03:00:00Z",
        ),
    )
    assert resp.status_code == 200
    assert resp.json()["decision"] == "BLOCK"


def test_get_and_list_decisions(client):
    client.post("/api/v1/fraud/score", json=make_txn())
    got = client.get("/api/v1/fraud/decisions/txn-1")
    assert got.status_code == 200
    assert got.json()["transaction_id"] == "txn-1"

    listed = client.get("/api/v1/fraud/decisions?limit=10&offset=0")
    assert listed.status_code == 200
    assert listed.json()["total"] == 1

    missing = client.get("/api/v1/fraud/decisions/nope")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "not_found"


def test_idempotency_over_http(client):
    first = client.post("/api/v1/fraud/score", json=make_txn())
    second = client.post("/api/v1/fraud/score", json=make_txn())
    assert first.json() == second.json()

    conflict = client.post("/api/v1/fraud/score", json=make_txn(amount_minor=5_000))
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "http_error"


def test_validation_errors_use_error_format(client):
    bad_amount = client.post("/api/v1/fraud/score", json=make_txn(amount_minor=-5))
    assert bad_amount.status_code == 422
    assert bad_amount.json()["error"]["code"] == "validation_error"

    bad_currency = client.post("/api/v1/fraud/score", json=make_txn(currency="XXX"))
    assert bad_currency.status_code == 422

    unknown_field = client.post("/api/v1/fraud/score", json=make_txn(surprise=True))
    assert unknown_field.status_code == 422


def test_metrics_endpoint_exposes_fraud_metrics(client):
    client.post("/api/v1/fraud/score", json=make_txn())
    resp = client.get("/metrics")
    assert resp.status_code == 200
    assert "http_requests_total" in resp.text
    assert "fraud_decisions_total" in resp.text
    assert "fraud_risk_score" in resp.text


def test_debug_endpoints_when_enabled(client):
    assert client.get("/debug/error").status_code == 500
