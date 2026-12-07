"""Additional regression coverage for UK timezone boundaries."""

from datetime import UTC, datetime

import pytest

from app.clock import uk_now

pytestmark = [pytest.mark.integration, pytest.mark.regression]


@pytest.mark.parametrize(
    "utc_time, expected",
    [
        (
            datetime(2026, 10, 25, 0, 59, tzinfo=UTC),
            datetime(2026, 10, 25, 1, 59),
        ),
        (
            datetime(2026, 10, 25, 1, 0, tzinfo=UTC),
            datetime(2026, 10, 25, 1, 0),
        ),
        (
            datetime(2026, 10, 25, 1, 1, tzinfo=UTC),
            datetime(2026, 10, 25, 1, 1),
        ),
    ],
)
def test_def10_autumn_clock_transition(utc_time, expected):
    """Verify UK time around the autumn clock change."""
    assert uk_now(lambda: utc_time) == expected
