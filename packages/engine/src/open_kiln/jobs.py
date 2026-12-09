"""Bounded execution owned by a running engine instance."""
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from contextvars import ContextVar, copy_context

from fastapi import HTTPException

from .execution_context import mcp_workspace_context
from .storage import now


class JobCancelled(Exception):
    pass


_cancel = ContextVar('kiln_cancel', default=None)


def check_cancelled():
    cancelled = _cancel.get()
    if cancelled is not None and cancelled():
        raise JobCancelled('Cancelled by operator')


def failure(exc):
    if isinstance(exc, HTTPException):
        return {'error': str(exc.detail)[:1000], 'status_code': exc.status_code, 'detail': exc.detail}
    return {'error': str(exc)[:1000]}


class JobRunner:
    """One owner per data directory. Persist failures across engine restarts."""

    def __init__(self, store, workers=2, capacity=16):
        self.store = store
        self.pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix='kiln')
        self.capacity = capacity
        self.lock = threading.RLock()
        self.active = {}
        self.closed = False

    @asynccontextmanager
    async def lifespan(self, app):
        recover = getattr(self.store, 'recover_jobs', None)
        if recover is not None:
            recover()
        else:
            self.recover_local_jobs()
        try:
            yield
        finally:
            with self.lock:
                self.closed = True
                for event, _ in self.active.values():
                    event.set()
            self.pool.shutdown(wait=True)

    def recover_local_jobs(self):
        for workspace in self.store.list('workspace'):
            w = workspace['id']
            for kind in ('run', 'job'):
                for record in self.store.list(kind, w):
                    if record['status'] in ('queued', 'running'):
                        record.update(status='failed', error='Engine stopped before completion', finished_at=now())
                        self.store.put(kind, record, w)

    def submit(self, kind, w, record, execute):
        ident = record['id']
        with self.lock:
            if self.closed or len(self.active) >= self.capacity:
                raise HTTPException(429, 'Execution queue is full or shutting down')
            self.store.put(kind, record, w)
            event = threading.Event()
            context = copy_context()
            context.run(mcp_workspace_context.set, None)
            future = self.pool.submit(context.run, self._execute, kind, w, ident, event, execute)
            self.active[ident] = event, future
        return record

    def _execute(self, kind, w, ident, event, execute):
        remote = getattr(self.store, 'job_cancel_requested', None)
        heartbeat = getattr(self.store, 'job_heartbeat', None)
        next_poll = 0

        def cancelled():
            nonlocal next_poll
            if time.monotonic() >= next_poll:
                next_poll = time.monotonic() + 0.25
                if heartbeat is not None:
                    heartbeat(w, ident)
                if remote is not None and remote(w, ident):
                    event.set()
            return event.is_set()

        cookie = _cancel.set(cancelled)
        try:
            check_cancelled()
            record = self.store.get(kind, ident, w)
            record.update(status='running', started_at=now())
            self.store.put(kind, record, w)
            details = execute()
            # Workflows persist their terminal receipt themselves. Source sync
            # returns its dataset ID only after all of its changes are committed.
            if kind == 'job':
                record.update(status='succeeded', finished_at=now(), **details)
                self.store.put(kind, record, w)
        except Exception as exc:
            record = self.store.get(kind, ident, w)
            record.update(status='cancelled' if isinstance(exc, JobCancelled) else 'failed',
                          **failure(exc), finished_at=now())
            self.store.put(kind, record, w)
        finally:
            _cancel.reset(cookie)
            with self.lock:
                self.active.pop(ident, None)

    def cancel(self, w, ident):
        with self.lock:
            record = self.store.get('run', ident, w)
            if record['status'] not in ('queued', 'running'):
                return record
            remote = getattr(self.store, 'request_job_cancel', None)
            if remote is not None:
                remote(w, ident)
            active = self.active.get(ident)
            if active is not None:
                event, future = active
                event.set()
                if future.cancel():
                    self.active.pop(ident)
                    record.update(status='cancelled', finished_at=now())
                    self.store.put('run', record, w)
            return record
