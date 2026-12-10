"""Durable workflow admissions tied to source revisions or UTC clock minutes."""
import logging
import threading
from datetime import datetime, timedelta, timezone
from typing import Callable, Protocol
from uuid import NAMESPACE_URL, uuid5

from fastapi import HTTPException

from .cron import due_at
from .execution_context import workflow_ancestry, workflow_draft_only
from .storage import dumps


logger = logging.getLogger(__name__)


class SchedulerBackend(Protocol):
    def visit_workspaces(self, visit: Callable[[str], None]) -> None:
        """Call visit inside each workspace's principal and exclusive scheduler lock.

        Distributed backends must use a separate connection for the scheduler
        lock so each admitted job is committed before its worker reads it.
        """
        ...


class LocalSchedulerBackend:
    def __init__(self, store):
        self.store = store

    def visit_workspaces(self, visit):
        for workspace in self.store.list('workspace'):
            visit(workspace['id'])


def event(w, flow, trigger, identity):
    ident = uuid5(NAMESPACE_URL, dumps([w, flow['id'], trigger['type'], identity])).hex
    return {'id': ident, 'workflow_id': flow['id'], 'version': flow['version'], 'trigger': trigger,
            'identity': identity, 'ancestry': list(workflow_ancestry.get()),
            'draft_only': workflow_draft_only.get(), 'attempts': 0}


def revision_events(store, w, dataset_id, revision_id):
    """Stage the matching workflow versions in the revision's own transaction."""
    watched = {'type': 'on_ingest', 'dataset_id': dataset_id}
    ancestors = workflow_ancestry.get()
    return [('trigger_event', event(w, flow, watched, revision_id))
            for flow in store.list('workflow', w)
            if flow['id'] not in ancestors and watched in flow.get('triggers', [])]


class Scheduler:
    def __init__(self, store, backend, submit):
        self.store, self.backend, self.submit = store, backend, submit
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._tick_lock = threading.Lock()
        self._thread = None

    def start(self):
        if self.backend is not None:
            self._thread = threading.Thread(target=self._loop, name='kiln-workflow-scheduler', daemon=True)
            self._thread.start()

    def stop(self):
        self._stop.set()
        self._wake.set()
        if self._thread:
            self._thread.join()

    def notify(self):
        self._wake.set()

    def _loop(self):
        while not self._stop.is_set():
            self._wake.clear()
            try:
                self.tick()
            except Exception:
                logger.exception('Could not scan scheduled workspaces')
            if not self._stop.is_set():
                self._wake.wait(10)

    def tick(self, instant=None):
        instant = (instant or datetime.now(timezone.utc)).astimezone(timezone.utc)
        def visit(w):
            try:
                self._workspace(w, instant)
            except Exception:
                logger.exception('Could not process workspace workflow triggers')
        with self._tick_lock:
            self.backend.visit_workspaces(visit)

    def _workspace(self, w, instant):
        minute = instant.replace(second=0, microsecond=0)
        pending = {item['id']: item for item in self.store.list('trigger_event', w)}
        flows = {flow['id']: flow for flow in self.store.list('workflow', w)}
        for flow in flows.values():
            for trigger in flow.get('triggers', []):
                if trigger['type'] != 'cron' or minute < datetime.fromisoformat(flow['updated_at']):
                    continue
                if due_at(trigger['schedule'], trigger.get('timezone', 'UTC'), minute):
                    item = event(w, flow, trigger, minute.isoformat())
                    if item['id'] not in pending and not self._has_run(w, item['id']):
                        self.store.put('trigger_event', item, w)
                        pending[item['id']] = item
        for item in pending.values():
            if item.get('retry_at') and datetime.fromisoformat(item['retry_at']) > instant:
                continue
            flow = flows.get(item['workflow_id'])
            if not flow or item['trigger'] not in flow.get('triggers', []) or self._has_run(w, item['id']):
                self.store.delete('trigger_event', item['id'], w)
                continue
            try:
                if flow['version'] != item['version']:
                    # The source event belongs to the definition saved at that revision.
                    version_id = flow['id'] + ':' + str(item['version'])
                    flow = {**self.store.get('workflow_version', version_id, w), 'id': flow['id']}
                self.submit(w, flow, item)
            except (HTTPException, KeyError, ValueError) as exc:
                # Keep every admission distinguishable from an already-executed run.
                if isinstance(exc, HTTPException) and (exc.status_code in (402, 429) or exc.status_code >= 500):
                    item['attempts'] += 1
                    delay = min(300, 2 ** min(9, item['attempts']))
                    item['retry_at'] = (instant + timedelta(seconds=delay)).isoformat()
                    self.store.put('trigger_event', item, w)
                    continue
                self.store.audit(w, 'workflow_trigger_failed', workflow_id=flow['id'],
                                 trigger_source=item['trigger']['type'], event_id=item['id'], error=str(exc)[:500])
            self.store.delete('trigger_event', item['id'], w)

    def _has_run(self, w, ident):
        try:
            self.store.get('run', ident, w)
            return True
        except KeyError:
            return False
