from datetime import UTC, datetime

import pytest
from open_kiln.cron import due_at, validate_schedule


@pytest.mark.parametrize(('schedule', 'instant', 'expected'), [
    ('hourly', '2026-12-10T08:00:59Z', True),
    ('@daily', '2026-12-10T08:00:00Z', False),
    ('daily', '2026-12-10T00:00:00Z', True),
    ('weekly', '2026-12-13T00:00:00Z', True),
    ('weekly', '2026-12-14T00:00:00Z', False),
    ('1-9/3,15 */2 * dec Mon-Fri', '2026-12-10T08:04:22Z', True),
    ('1-9/3,15 */2 * dec Mon-Fri', '2026-12-10T08:05:22Z', False),
    ('1-9/3,15 */2 * dec Mon-Fri', '2026-12-10T09:04:22Z', False),
    ('0 0 * * 7', '2026-12-13T00:00:00Z', True),
    ('5/20 * * jan-dec fri-sun', '2026-12-13T00:25:00Z', True),
    ('0 0 1 * mon', '2026-12-01T00:00:00Z', True),
    ('0 0 1 * mon', '2026-12-07T00:00:00Z', True),
    ('0 0 1 * mon', '2026-12-08T00:00:00Z', False),
    ('0 0 */2 * mon', '2026-12-14T00:00:00Z', False),
    ('4 15 29 FEB *', '2028-02-29T15:04:00Z', True),
])
def test_cron_fields_and_presets(schedule, instant, expected):
    assert due_at(schedule, 'UTC', datetime.fromisoformat(instant)) is expected


def test_timezone_gaps_and_repeated_hours():
    zone = 'America/New_York'
    assert due_at('daily', zone, datetime.fromisoformat('2026-12-10T05:00:00Z'))
    for instant in ('2026-11-01T05:30:00Z', '2026-11-01T06:30:00Z'):
        assert due_at('30 1 * * *', zone, datetime.fromisoformat(instant))
    for hour in range(24):
        assert not due_at('30 2 * * *', zone, datetime(2026, 3, 8, hour, 30, tzinfo=UTC))


@pytest.mark.parametrize('schedule', [
    '', 'dailyy', '* * * *', '* * * * * *', '*/0 * * * *', '0/ * * * *',
    '5-2 * * * *', '60 * * * *', '0 24 * * *', '0 0 0 * *', '0 0 * 0 *',
    '0 0 * * 8', '* * * ABC *', '0 0 * * mon,,wed', '* * * * 2#3', '*' * 1000,
])
def test_bad_cron_fails_at_configuration(schedule):
    with pytest.raises(ValueError):
        validate_schedule(schedule, 'UTC')


@pytest.mark.parametrize('zone', ['', '../UTC', 'America/Unknown_Zone'])
def test_invalid_timezone(zone):
    with pytest.raises(ValueError, match='timezone'):
        validate_schedule('hourly', zone)


def test_instant_requires_timezone():
    with pytest.raises(ValueError, match='aware'):
        due_at('* * * * *', 'UTC', datetime(2026, 12, 10))  # noqa: DTZ001 - exercises invalid input
