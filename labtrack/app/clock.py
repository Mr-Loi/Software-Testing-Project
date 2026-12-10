# DEF-10: all stored times are naive UK local time, not UTC.
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

UK = ZoneInfo("Europe/London")


def uk_now(source=lambda: datetime.now(UTC)):
    return source().astimezone(UK).replace(tzinfo=None, second=0, microsecond=0)
