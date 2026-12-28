"""Fraud scoring engine.

Honest note: this is a transparent, rule-based scoring engine shaped like an
ML service (features -> score -> decision). It is NOT a trained ML model.
Each rule adds points and a human-readable reason, so every decision can be
explained — which real fraud teams also require.

How a real ML model plugs in later: keep the same interface
``score(transaction) -> ScoreResponse`` and replace/augment the rule weights
with a model prediction (e.g. scikit-learn) trained on labelled transactions.
The API, metrics and deployment do not change.

Storage is in-memory: decisions and velocity history reset when the pod
restarts. That is fine for pipeline/monitoring practice, not for production.
"""

from __future__ import annotations

import hashlib
import json
import threading
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone

from app.config import Settings
from app.models import Channel, Decision, ScoreRequest, ScoreResponse

# Merchant categories that fraud teams watch closely.
HIGH_RISK_CATEGORIES = {"crypto", "gambling", "gift_cards", "money_transfer", "wire_transfer"}


class IdempotencyConflict(Exception):
    """Same transaction_id was scored before with a different payload."""


class FraudScoringEngine:
    """Thread-safe scoring engine with in-memory decision + velocity store."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._lock = threading.Lock()
        # transaction_id -> (payload fingerprint, stored response)
        self._decisions: dict[str, tuple[str, ScoreResponse]] = {}
        self._order: list[str] = []  # insertion order, for listing
        # account_id -> timestamps of recent scored transactions (velocity)
        self._history: dict[str, deque[datetime]] = defaultdict(deque)

    # ------------------------------------------------------------------ API
    def score(self, txn: ScoreRequest) -> tuple[ScoreResponse, bool]:
        """Score a transaction. Returns (response, is_idempotent_replay)."""
        fingerprint = self._fingerprint(txn)
        with self._lock:
            existing = self._decisions.get(txn.transaction_id)
            if existing is not None:
                old_fingerprint, stored = existing
                if old_fingerprint != fingerprint:
                    raise IdempotencyConflict(
                        f"transaction_id {txn.transaction_id!r} was already scored "
                        "with a different payload"
                    )
                # Idempotent replay: same ID + same payload -> same decision,
                # and it does NOT count again towards velocity.
                return stored, True

            recent_count = self._recent_count(txn)
            risk_score, reasons = self._apply_rules(txn, recent_count)
            decision = self._decide(risk_score)

            response = ScoreResponse(
                transaction_id=txn.transaction_id,
                account_id=txn.account_id,
                risk_score=risk_score,
                decision=decision,
                reasons=reasons,
                model_version=self._settings.model_version,
                scored_at=datetime.now(timezone.utc),
            )
            self._decisions[txn.transaction_id] = (fingerprint, response)
            self._order.append(txn.transaction_id)
            self._history[txn.account_id].append(txn.timestamp)
            return response, False

    def get_decision(self, transaction_id: str) -> ScoreResponse | None:
        with self._lock:
            item = self._decisions.get(transaction_id)
            return item[1] if item else None

    def list_decisions(self, limit: int, offset: int) -> tuple[list[ScoreResponse], int]:
        with self._lock:
            ids = list(reversed(self._order))  # newest first
            page = ids[offset : offset + limit]
            return [self._decisions[i][1] for i in page], len(ids)

    # ---------------------------------------------------------------- rules
    def _apply_rules(self, txn: ScoreRequest, recent_count: int) -> tuple[int, list[str]]:
        s = self._settings
        score = 0
        reasons: list[str] = []

        # Rule 1: high amount (and extra for very high amount).
        if txn.amount_minor >= s.high_amount_minor * 5:
            score += 40
            reasons.append(
                f"Very high amount: {txn.amount_minor} minor units "
                f"(>= 5x high-amount limit {s.high_amount_minor})"
            )
        elif txn.amount_minor >= s.high_amount_minor:
            score += 25
            reasons.append(
                f"High amount: {txn.amount_minor} minor units "
                f"(>= limit {s.high_amount_minor})"
            )

        # Rule 2: transaction country differs from the home country.
        if txn.country != s.home_country:
            score += 20
            reasons.append(
                f"Foreign transaction: country {txn.country} != home country {s.home_country}"
            )

        # Rule 3: high-risk merchant category.
        if txn.merchant_category in HIGH_RISK_CATEGORIES:
            score += 20
            reasons.append(f"High-risk merchant category: {txn.merchant_category}")

        # Rule 4: velocity — many transactions from one account in a short window.
        if recent_count >= s.velocity_max_transactions:
            score += 25
            reasons.append(
                f"High velocity: {recent_count} transactions from this account "
                f"in the last {s.velocity_window_seconds} seconds"
            )
        elif recent_count >= max(2, s.velocity_max_transactions - 2):
            score += 10
            reasons.append(
                f"Elevated velocity: {recent_count} transactions from this account "
                f"in the last {s.velocity_window_seconds} seconds"
            )

        # Rule 5: round amount (common in manual fraud / testing stolen cards).
        if txn.amount_minor >= 10_000 and txn.amount_minor % 10_000 == 0:
            score += 5
            reasons.append("Round amount (multiple of 100.00)")

        # Rule 6: night-time transaction (00:00-04:59 UTC).
        if txn.timestamp.hour < 5:
            score += 10
            reasons.append(f"Night-time transaction at {txn.timestamp.hour:02d}:00 UTC")

        # Rule 7: card-not-present online channel is riskier than POS.
        if txn.channel == Channel.ONLINE:
            score += 10
            reasons.append("Online (card-not-present) channel")

        if not reasons:
            reasons.append("No risk rules triggered")

        return min(score, 100), reasons

    def _decide(self, risk_score: int) -> Decision:
        if risk_score >= self._settings.block_threshold:
            return Decision.BLOCK
        if risk_score >= self._settings.review_threshold:
            return Decision.REVIEW
        return Decision.ALLOW

    # -------------------------------------------------------------- helpers
    def _recent_count(self, txn: ScoreRequest) -> int:
        """Count this account's transactions inside the velocity window.

        Uses the transaction timestamp (not wall-clock now), so tests and
        replayed events behave deterministically.
        """
        window_start = txn.timestamp - timedelta(seconds=self._settings.velocity_window_seconds)
        history = self._history[txn.account_id]
        # Drop entries older than the window so memory stays bounded.
        while history and history[0] < window_start:
            history.popleft()
        return sum(1 for ts in history if window_start <= ts <= txn.timestamp)

    @staticmethod
    def _fingerprint(txn: ScoreRequest) -> str:
        payload = json.dumps(txn.model_dump(mode="json"), sort_keys=True)
        return hashlib.sha256(payload.encode()).hexdigest()
