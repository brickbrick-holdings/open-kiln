"""Minute-resolution workflow schedules interpreted in an IANA timezone."""
import re
from datetime import UTC, datetime
from functools import lru_cache
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

_PRESETS = {'hourly': '0 * * * *', 'daily': '0 0 * * *', 'weekly': '0 0 * * 0'}
_MONTHS = dict(zip(['JAN', 'FEB', 'MAR', 'APR', 'MAY', 'JUN', 'JUL', 'AUG', 'SEP', 'OCT', 'NOV', 'DEC'], range(1, 13)))
_DAYS = dict(zip(['SUN', 'MON', 'TUE', 'WED', 'THU', 'FRI', 'SAT'], range(7)))


def _field(text, minimum, maximum, names=None):
    def number(token):
        if names and token.upper() in names:
            return names[token.upper()]
        if not re.fullmatch(r'[0-9]+', token):
            raise ValueError(f'Invalid cron field: {text}')
        return int(token)

    values = set()
    for item in text.split(','):
        span, slash, stride = item.partition('/')
        if slash and (not re.fullmatch(r'[0-9]+', stride) or int(stride) == 0):
            raise ValueError(f'Invalid cron step: {item}')
        step = int(stride) if slash else 1
        if span == '*':
            start, end = minimum, maximum
        else:
            low, dash, high = span.partition('-')
            start = number(low)
            if dash:
                end = number(high)
                if names is _DAYS and high.upper() == 'SUN' and start > 0:
                    end = 7
            else:
                end = maximum if slash else start
        if not minimum <= start <= end <= maximum:
            raise ValueError(f'Cron field {text} must use ascending values in {minimum}..{maximum}')
        values.update(range(start, end + 1, step))
    return frozenset(values)


@lru_cache(maxsize=256)
def _compile(schedule):
    if not isinstance(schedule, str) or not 1 <= len(schedule) <= 256:
        raise ValueError('Cron schedule must be 1 to 256 characters')
    preset = schedule.strip().lower().removeprefix('@')
    fields = _PRESETS.get(preset, schedule).split()
    if len(fields) != 5:
        raise ValueError('Use hourly, daily, weekly, or a five-field cron expression')
    minute, hour, day, month, weekday = fields
    return (_field(minute, 0, 59), _field(hour, 0, 23), _field(day, 1, 31),
            _field(month, 1, 12, _MONTHS), _field(weekday, 0, 7, _DAYS),
            day.startswith('*') or weekday.startswith('*'))


def _zone(timezone):
    if not isinstance(timezone, str) or not 1 <= len(timezone) <= 255:
        raise ValueError('Expected an IANA timezone')
    try:
        return ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError):
        raise ValueError(f'Unknown IANA timezone: {timezone}') from None


def validate_schedule(schedule: str, timezone: str) -> None:
    """Raise ValueError when the expression or timezone is invalid."""
    _compile(schedule)
    _zone(timezone)


def due_at(schedule: str, timezone: str, instant: datetime) -> bool:
    """Match a UTC minute in local time. DST gaps skip, repeated local minutes match twice."""
    if instant.utcoffset() is None:
        raise ValueError('Schedule evaluation requires a timezone-aware instant')
    local = instant.astimezone(UTC).astimezone(_zone(timezone))
    minutes, hours, days, months, weekdays, wildcard_day = _compile(schedule)
    weekday = local.isoweekday()
    day_matches = local.day in days
    weekday_matches = weekday in weekdays or (weekday == 7 and 0 in weekdays)
    # With two restricted day fields the traditional cron rule is OR.
    date_matches = (day_matches and weekday_matches) if wildcard_day else (day_matches or weekday_matches)
    return local.minute in minutes and local.hour in hours and local.month in months and date_matches
