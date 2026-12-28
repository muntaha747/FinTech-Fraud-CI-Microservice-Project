"""Configuration for the fraud detection service.

All settings come from environment variables so the same image can run
locally, in EKS dev, and in EKS prod with different values (12-factor style).
Nothing secret is hard-coded here.
"""

from __future__ import annotations

import os
from dataclasses import dataclass


def _get_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ValueError(f"Environment variable {name} must be an integer, got {raw!r}") from exc


def _get_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    """Runtime settings. Frozen so nobody mutates config after startup."""

    service_name: str = "fraud-detection-service"
    environment: str = "local"
    port: int = 8080
    log_level: str = "INFO"
    model_version: str = "rules-v1"

    # Decision thresholds: score >= block -> BLOCK, >= review -> REVIEW.
    review_threshold: int = 40
    block_threshold: int = 70

    # Rule tuning.
    home_country: str = "CA"
    high_amount_minor: int = 100_000  # 1,000.00 in minor units (cents)
    velocity_window_seconds: int = 600  # 10 minutes
    velocity_max_transactions: int = 5

    # Safety limits.
    max_body_bytes: int = 65_536  # 64 KiB is plenty for one transaction
    enable_debug_endpoints: bool = False

    @classmethod
    def from_env(cls) -> "Settings":
        settings = cls(
            environment=os.getenv("ENVIRONMENT", "local"),
            port=_get_int("PORT", 8080),
            log_level=os.getenv("LOG_LEVEL", "INFO").upper(),
            model_version=os.getenv("MODEL_VERSION", "rules-v1"),
            review_threshold=_get_int("REVIEW_THRESHOLD", 40),
            block_threshold=_get_int("BLOCK_THRESHOLD", 70),
            home_country=os.getenv("HOME_COUNTRY", "CA").upper(),
            high_amount_minor=_get_int("HIGH_AMOUNT_MINOR", 100_000),
            velocity_window_seconds=_get_int("VELOCITY_WINDOW_SECONDS", 600),
            velocity_max_transactions=_get_int("VELOCITY_MAX_TRANSACTIONS", 5),
            max_body_bytes=_get_int("MAX_BODY_BYTES", 65_536),
            enable_debug_endpoints=_get_bool("ENABLE_DEBUG_ENDPOINTS", False),
        )
        settings.validate()
        return settings

    def validate(self) -> None:
        if not (0 < self.port < 65_536):
            raise ValueError(f"PORT must be between 1 and 65535, got {self.port}")
        if not (0 <= self.review_threshold < self.block_threshold <= 100):
            raise ValueError(
                "Thresholds must satisfy 0 <= REVIEW_THRESHOLD < BLOCK_THRESHOLD <= 100, "
                f"got review={self.review_threshold} block={self.block_threshold}"
            )
        if len(self.home_country) != 2:
            raise ValueError(f"HOME_COUNTRY must be a 2-letter code, got {self.home_country!r}")
        if self.high_amount_minor <= 0:
            raise ValueError("HIGH_AMOUNT_MINOR must be positive")
        if self.velocity_window_seconds <= 0 or self.velocity_max_transactions <= 0:
            raise ValueError("Velocity window and max transactions must be positive")
