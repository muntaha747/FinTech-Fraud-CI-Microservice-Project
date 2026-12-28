import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


@pytest.fixture()
def client() -> TestClient:
    # Fresh app (and fresh in-memory store) for every test.
    return TestClient(create_app(Settings(enable_debug_endpoints=True)))


def make_txn(**overrides) -> dict:
    """A normal, low-risk transaction. Override fields to make it suspicious."""
    txn = {
        "transaction_id": "txn-1",
        "account_id": "acc-1",
        "amount_minor": 2_500,  # 25.00
        "currency": "CAD",
        "merchant_category": "groceries",
        "country": "CA",
        "device_id": "device-1",
        "timestamp": "2026-12-23T15:00:00Z",  # daytime UTC
        "channel": "POS",
    }
    txn.update(overrides)
    return txn
