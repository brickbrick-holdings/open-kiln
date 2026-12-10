"""Deterministic row selection shared by the engine and portable workflow exports."""
from datetime import datetime, timezone


def _ordering(value):
    if value is None or value == '':
        return None
    if type(value) in (int, float):
        return 'number', value
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError:
            return 'text', value
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return 'timestamp', parsed
    raise ValueError('The latest ordering column must contain numbers, timestamps, or text')


def deduplicate_rows(rows, config):
    """Keep a stable subsequence of input rows and return rejected rows with a reason."""
    keys = config['key_columns']
    keep = config.get('keep', 'first')
    order_column = config.get('latest_by_column') or config.get('order_column')
    winners = {}
    reasons = {}
    for index, row in enumerate(rows):
        values = [row.get(column) for column in keys]
        if any(v is None or isinstance(v, str) and not v.strip() for v in values):
            reasons[index] = 'null_key'
            continue
        if any(isinstance(v, (list, dict)) for v in values):
            reasons[index] = 'invalid_key'
            continue
        # Dataset primary keys compare scalar text. Mixed CSV/JSON inputs can
        # represent one business key as both a number and its decimal string.
        key = tuple(str(value) for value in values)
        order = _ordering(row.get(order_column)) if keep == 'latest_by_column' else None
        if key not in winners:
            winners[key] = (index, order)
            continue
        previous, prior_order = winners[key]
        replace = keep == 'last'
        if keep == 'latest_by_column' and order is not None:
            if prior_order is not None and order[0] != prior_order[0]:
                raise ValueError(f'Inconsistent values in latest ordering column {order_column!r}')
            replace = prior_order is None or order[1] > prior_order[1]
        if replace:
            reasons[previous] = 'duplicate_key'
            winners[key] = (index, order)
        else:
            reasons[index] = 'duplicate_key'

    reason_field = '_quarantine_reason'
    columns = {column for row in rows for column in row}
    while reason_field in columns:
        reason_field += '_'
    survivors, rejected = [], []
    for index, row in enumerate(rows):
        if index in reasons:
            rejected.append({**row, reason_field: reasons[index]})
        else:
            survivors.append(row)
    return survivors, rejected
