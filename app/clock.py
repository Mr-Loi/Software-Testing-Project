"""Application clock (DEF-10).

LabTrack is used in UK laboratories and users type booking times in UK local
time. The original clock returned UTC, so during British Summer Time every
'is this in the past?' and 'is this overdue?' decision was an hour out.
All stored times are now naive UK local time.
"""
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

UK = ZoneInfo("Europe/London")


def uk_now(source=lambda: datetime.now(UTC)):
    return source().astimezone(UK).replace(tzinfo=None, second=0, microsecond=0)
