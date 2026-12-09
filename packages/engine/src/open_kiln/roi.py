"""Monthly UTC receipts derived from completed workloads and review decisions."""
import csv
import io
from datetime import datetime, timezone
from fastapi.responses import Response


METRICS = {
    'runs': 'Completed runs', 'records_processed': 'Records processed',
    'ai_extractions': 'AI extractions', 'ai_classifications': 'AI classifications',
    'exceptions_flagged': 'Low-confidence classifications', 'reviews_requested': 'Draft reviews requested',
    'reviews_approved': 'Reviews approved', 'ai_calls': 'AI row calls', 'cache_hits': 'Cache hits',
    'cache_hit_rate': 'Cache hit fraction', 'minutes_saved': 'Estimated minutes saved',
    'labor_dollars_saved': 'Estimated labor savings (USD)',
}


def monthly_receipt(store, w, month):
    month = month or datetime.now(timezone.utc).strftime('%Y-%m')
    try:
        if datetime.strptime(month, '%Y-%m').strftime('%Y-%m') != month:
            raise ValueError
    except ValueError:
        raise ValueError('Month must have the form YYYY-MM') from None
    result = dict.fromkeys(METRICS, 0)
    for run in store.list('run', w):
        if not (run.get('finished_at') or '').startswith(month + '-'):
            continue
        if run.get('status') not in ('completed', 'succeeded') or (run.get('replayed_from') and not run.get('fresh')):
            continue
        steps = run.get('steps', [])
        count = steps[0]['input_count'] if steps else store.get('revision', run['input_revision_id'], w)['row_count']
        flow = run.get('_workflow', {})
        settings = flow.get('roi') or {}
        minutes = count * settings.get('minutes_per_record', 0)
        result['runs'] += 1
        result['records_processed'] += count
        result['minutes_saved'] += minutes
        result['labor_dollars_saved'] += minutes * settings.get('labor_hourly_usd', 0) / 60
        nodes = {n['id']: n for n in flow.get('nodes', [])}
        for step in steps:
            calls = [call for call in step.get('ai_calls', []) if not call.get('replayed') and not call.get('error')]
            call_count = step.get('ai_call_count', len(calls))
            result['ai_calls'] += call_count
            result['cache_hits'] += step.get('cache_hit_count', sum(bool(c.get('cache_hit')) for c in calls))
            if step['type'] == 'ai_extract':
                result['ai_extractions'] += call_count
            if step['type'] == 'ai_classify':
                result['ai_classifications'] += call_count
                threshold = nodes.get(step['node_id'], {}).get('config', {}).get('threshold', 0)
                legacy_flags = sum(c.get('result', {}).get('confidence', 1) < threshold for c in calls)
                result['exceptions_flagged'] += step.get('review_count', legacy_flags)
    for event in store.list('audit', w):
        if event.get('created_at', '').startswith(month + '-'):
            result['reviews_requested'] += event['operation'] == 'review_requested'
            result['reviews_approved'] += event['operation'] == 'review_result' and event.get('status') == 'approved'
    result['cache_hit_rate'] = round(result['cache_hits'] / result['ai_calls'], 4) if result['ai_calls'] else 0
    for key in ('minutes_saved', 'labor_dollars_saved'):
        result[key] = round(result[key], 2)
    return {'month': month, **result}


def export_receipt(receipt, fmt):
    if fmt == 'json':
        return receipt
    month = receipt['month']
    if fmt == 'markdown':
        rows = [f'# Open Kiln ROI receipt · {month} UTC', '', '| Measure | Value |', '| --- | ---: |']
        rows += [f'| {label} | {receipt[key]} |' for key, label in METRICS.items()]
        body, ext, media = '\n'.join(rows) + '\n', 'md', 'text/markdown'
    elif fmt == 'csv':
        stream = io.StringIO(newline='')
        writer = csv.writer(stream)
        writer.writerow(['month_utc', *METRICS])
        writer.writerow([month, *[receipt[key] for key in METRICS]])
        body, ext, media = stream.getvalue(), 'csv', 'text/csv'
    else:
        raise ValueError('Format must be json, markdown or csv')
    return Response(body, media_type=media, headers={'Content-Disposition': f'attachment; filename="open-kiln-roi-{month}.{ext}"'})
