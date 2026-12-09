"""Workspace-scoped review, receipt and template routes."""
from typing import Literal
from fastapi import APIRouter
from .models import WorkspaceSpec
from .reviews import decide, public_review
from .roi import export_receipt, monthly_receipt
from .templates import export_template, import_template


class TemplateImport(WorkspaceSpec):
    template: dict


def agency_router(store, workflows, apply_action):
    router = APIRouter()

    @router.post('/workspaces/from-template')
    def new_from_template(request: TemplateImport):
        return import_template(store, workflows, request.name, request.template)

    @router.get('/workspaces/{w}/template')
    def template(w: str):
        return export_template(store, w)

    @router.get('/workspaces/{w}/reviews')
    def reviews(w: str, status: Literal['pending', 'approved', 'rejected', 'applying', 'failed', 'all'] = 'pending'):
        store.get('workspace', w)
        return [public_review(r) for r in reversed(store.list('review', w)) if status == 'all' or status == r['status']]

    @router.post('/workspaces/{w}/reviews/{ident}/approve')
    def approve(w: str, ident: str):
        return decide(store, w, ident, True, workflows, apply_action)

    @router.post('/workspaces/{w}/reviews/{ident}/reject')
    def reject(w: str, ident: str):
        return decide(store, w, ident, False, workflows, apply_action)

    @router.get('/workspaces/{w}/roi-summary')
    def receipt(w: str, month: str | None = None, format: Literal['json', 'markdown', 'csv'] = 'json'):
        store.get('workspace', w)
        return export_receipt(monthly_receipt(store, w, month), format)

    return router
