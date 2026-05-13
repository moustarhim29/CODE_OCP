"""
Unit tests for classify_status() — the core DQ classification logic.
These tests must never rely on external services or files.
"""
import pytest
from src.core.constants import classify_status, Status, DEFAULT_THRESHOLD_PCT, WARN_DELTA


@pytest.mark.parametrize("ratio,threshold,expected", [
    # PASS — above or equal to threshold
    (1.00, 0.90, Status.PASS.value),
    (0.90, 0.90, Status.PASS.value),   # boundary: exactly threshold → PASS
    (0.95, 0.90, Status.PASS.value),
    # WARN — between threshold-delta and threshold
    (0.89, 0.90, Status.WARN.value),
    (0.85, 0.90, Status.WARN.value),
    (0.80, 0.90, Status.WARN.value),   # boundary: exactly threshold-delta → WARN
    # FAIL — below threshold-delta
    (0.799, 0.90, Status.FAIL.value),
    (0.50,  0.90, Status.FAIL.value),
    (0.00,  0.90, Status.FAIL.value),
    # Edge: threshold = 1.0
    (1.00, 1.00, Status.PASS.value),
    (0.95, 1.00, Status.WARN.value),
    (0.89, 1.00, Status.FAIL.value),
    # Edge: threshold = 0.0  → everything is PASS
    (0.00, 0.00, Status.PASS.value),
    # Custom warn_delta
    (0.85, 0.90, Status.WARN.value),   # within 0.10 delta
    (0.79, 0.90, Status.FAIL.value),   # outside 0.10 delta
])
def test_classify_status(ratio: float, threshold: float, expected: str) -> None:
    assert classify_status(ratio, threshold) == expected


def test_classify_status_uses_defaults() -> None:
    """Default threshold and delta must match the constants."""
    # PASS at exactly DEFAULT_THRESHOLD_PCT
    assert classify_status(DEFAULT_THRESHOLD_PCT, DEFAULT_THRESHOLD_PCT) == Status.PASS.value
    # WARN just below
    warn_boundary = DEFAULT_THRESHOLD_PCT - 0.001
    assert classify_status(warn_boundary, DEFAULT_THRESHOLD_PCT) == Status.WARN.value
    # FAIL below warn boundary
    fail_boundary = DEFAULT_THRESHOLD_PCT - WARN_DELTA - 0.001
    assert classify_status(fail_boundary, DEFAULT_THRESHOLD_PCT) == Status.FAIL.value


def test_classify_status_custom_delta() -> None:
    """Custom warn_delta overrides WARN_DELTA."""
    # With delta=0.20, ratio=0.75 should be WARN (threshold=0.90, 0.90-0.20=0.70)
    assert classify_status(0.75, 0.90, warn_delta=0.20) == Status.WARN.value
    # With delta=0.05, ratio=0.85 is FAIL (0.90-0.05=0.85, exclusive boundary)
    assert classify_status(0.84, 0.90, warn_delta=0.05) == Status.FAIL.value
