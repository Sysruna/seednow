"""Korean public-notice date parsing helpers (KST = UTC+09:00, fixed offset)."""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))

_DATE_RE = re.compile(r"(\d{4})\s*[-./]\s*(\d{1,2})\s*[-./]\s*(\d{1,2})")
_COMPACT_RE = re.compile(r"(?<!\d)(\d{4})(\d{2})(\d{2})(?!\d)")
_TIME_RE = re.compile(r"(\d{1,2}):(\d{2})(?::(\d{2}))?")
ROLLING_HINTS = ("상시", "소진", "수시", "연중", "상시모집", "예산 소진")


def _kst_to_utc_iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_kst_datetime(
    text: str | None,
    *,
    default_time: tuple[int, int] = (18, 0),
    end_of_day: bool = False,
) -> str | None:
    """Parse a Korean notice date/datetime (assumed KST) into UTC ISO-8601.

    Date-only values default to 18:00 KST (or 23:59:59 when end_of_day=True),
    matching the conservative deadline convention of the design document.
    """
    if not text:
        return None
    s = str(text).strip()
    if not s:
        return None
    m = _DATE_RE.search(s) or _COMPACT_RE.search(s)
    if not m:
        return None
    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    tm = _TIME_RE.search(s[m.end():]) or _TIME_RE.search(s[: m.start()])
    if tm:
        hh, mm = int(tm.group(1)), int(tm.group(2))
        ss = int(tm.group(3) or 0)
    elif end_of_day:
        hh, mm, ss = 23, 59, 59
    else:
        hh, mm = default_time
        ss = 0
    try:
        dt = datetime(y, mo, d, hh, mm, ss, tzinfo=KST)
    except ValueError:
        return None
    return _kst_to_utc_iso(dt)


def parse_range(text: str | None) -> tuple[str | None, str | None]:
    """Parse '2026-12-21 ~ 2027-01-08' style ranges into (start_utc, end_utc)."""
    if not text:
        return None, None
    s = str(text)
    if any(h in s for h in ROLLING_HINTS) and not _DATE_RE.search(s):
        return None, None
    matches = list(_DATE_RE.finditer(s)) or list(_COMPACT_RE.finditer(s))
    if not matches:
        return None, None
    if len(matches) == 1:
        # single date: treat as deadline (end), no explicit start
        return None, parse_kst_datetime(s, default_time=(18, 0))
    first = matches[0]
    second = matches[1]
    start_raw = s[first.start(): first.end()]
    end_raw = s[second.start():]
    return (
        parse_kst_datetime(start_raw, default_time=(0, 0)),
        parse_kst_datetime(end_raw, default_time=(18, 0)),
    )


def looks_rolling(text: str | None) -> bool:
    if not text:
        return True
    return any(h in str(text) for h in ROLLING_HINTS)
