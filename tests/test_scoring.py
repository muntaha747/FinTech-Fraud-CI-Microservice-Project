"""Scoring-rule tests: one test per rule, plus decision thresholds."""

from datetime import datetime, timezone

import pytest

from app.config import Settings
from app.models import Decision, ScoreRequest
from app.scoring import FraudScoringEngine, IdempotencyConflict
from tests.conftest import make_txn


def score(engine: FraudScoringEngine, **overrides):
    result, _ = engine.score(ScoreRequest(**make_txn(**overrides)))
    return result


@pytest.fixture()
def engine() -> FraudScoringEngine:
    return FraudScoringEngine(Settings())


def test_low_risk_transaction_is_allowed(engine):
    result = score(engine)
    assert result.decision == Decision.ALLOW
    assert result.risk_score == 0
    assert result.reasons == ["No risk rules triggered"]


def test_high_amount_foreign_crypto_online_is_blocked(engine):
    result = score(
        engine,
        amount_minor=600_000,  # 6,000.00 -> very high amount rule
        merchant_category="crypto",
        country="RU",
        channel="ONLINE",
        timestamp="2026-12-23T02:00:00Z",  # night-time
    )
    assert result.decision == Decision.BLOCK
    assert result.risk_score >= 70
    assert len(result.reasons) >= 4


def test_medium_risk_is_review(engine):
    # High amount (25) + foreign (20) = 45 -> REVIEW (threshold 40).
    result = score(engine, amount_minor=150_001, country="US")  # not a round amount
    assert result.decision == Decision.REVIEW
    assert result.risk_score == 45


def test_velocity_rule_triggers_after_many_transactions(engine):
    base = datetime(2026, 12, 23, 15, 0, tzinfo=timezone.utc)
    last = None
    for i in range(7):
        ts = base.replace(minute=i).isoformat().replace("+00:00", "Z")
        last = score(engine, transaction_id=f"txn-v{i}", timestamp=ts)
    # 7th transaction sees 6 recent ones -> high velocity points.
    assert any("velocity" in reason.lower() for reason in last.reasons)
    assert last.risk_score >= 25


def test_idempotent_replay_returns_same_decision(engine):
    first, replay1 = engine.score(ScoreRequest(**make_txn()))
    second, replay2 = engine.score(ScoreRequest(**make_txn()))
    assert replay1 is False
    assert replay2 is True
    assert first == second


def test_same_id_different_payload_conflicts(engine):
    engine.score(ScoreRequest(**make_txn()))
    with pytest.raises(IdempotencyConflict):
        engine.score(ScoreRequest(**make_txn(amount_minor=9_999)))


def test_list_and_get_decisions(engine):
    score(engine, transaction_id="txn-a")
    score(engine, transaction_id="txn-b")
    items, total = engine.list_decisions(limit=10, offset=0)
    assert total == 2
    assert items[0].transaction_id == "txn-b"  # newest first
    assert engine.get_decision("txn-a") is not None
    assert engine.get_decision("missing") is None
