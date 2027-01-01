"""
ContractMesh's API, /api/v1. Every route says which role it needs (deny by default: a route without a role is
refused, see tests/test_api.py). Callers sign in with an API token (Authorization: Bearer cm_...), or people
with the identity provider (/api/v1/auth/oidc/login gives a session token, cms_...); without any token
configured, and only on this computer, the API is open to the one person using it.

Other applications read the parties (suppliers, services, customers) with ?changed_since, and may name the user
they act for in X-On-Behalf-Of; the audit log keeps both.
"""

import datetime as dt
from typing import Any, Callable, Dict, Optional

from coremesh import sso as single_sign_on
from coremesh.caller import Caller
from coremesh.errors import AuthenticationError, ConflictError, NotFoundError, PermissionDenied, ValidationError
from coremesh.export import csv_text
from coremesh.http.body_limit import BodyLimitMiddleware
from coremesh.http.correlation import CorrelationIdMiddleware, current
from coremesh.http.headers import SecurityHeadersMiddleware
from coremesh.http.host_check import HostCheckMiddleware
from fastapi import APIRouter, Body, Depends, FastAPI, Header, Query, Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy import inspect as sa_inspect

from . import models
from .adapters import Unavailable
from .service import ROLES, ContractMesh
from .sso import SESSION_TOKEN, SsoSettings

needs = ROLES.needs


def as_dict(obj: Any) -> Any:
    """A record as JSON: its columns, dates as ISO text, never a secret."""
    if isinstance(obj, list):
        return [as_dict(x) for x in obj]
    if isinstance(obj, dict):
        return {k: as_dict(v) for k, v in obj.items()}
    if isinstance(obj, (dt.date, dt.datetime)):
        return obj.isoformat()
    if isinstance(obj, models.Base):
        out = {c.key: as_dict(getattr(obj, c.key)) for c in sa_inspect(type(obj)).column_attrs
               if c.key not in models.SECRET_FIELDS}
        if isinstance(obj, models.Evidence):
            out["state_now"] = ContractMesh.evidence_state(obj)
        return out
    return obj


def create_app(cm: ContractMesh, *, open_without_token: bool = False, allowed_hosts: Any = (),
               riskmesh: Any = None, assurancemesh: Any = None, docs: bool = False,
               sso: Optional[SsoSettings] = None, oidc_client: Any = None) -> FastAPI:
    """open_without_token: no sign-in (one person, this computer only; the host check refuses the rest).
    sso: people sign in with the identity provider (oidc_client replaces CoreMesh's client in tests)."""
    if sso is not None and open_without_token:
        raise ValueError("Single sign-on and --no-login exclude each other.")
    app = FastAPI(title="ContractMesh", version=_version(), docs_url="/docs" if docs else None,
                  redoc_url=None, openapi_url="/openapi.json" if docs else None)
    if open_without_token:
        app.add_middleware(HostCheckMiddleware, allowed=allowed_hosts)
    app.add_middleware(BodyLimitMiddleware, larger={})
    app.add_middleware(SecurityHeadersMiddleware, docs=docs)
    app.add_middleware(CorrelationIdMiddleware)
    sign_ins = single_sign_on.SignIns()

    for error, code in ((ValidationError, 422), (NotFoundError, 404), (ConflictError, 409),
                        (AuthenticationError, 401), (PermissionDenied, 403), (Unavailable, 503)):
        app.add_exception_handler(error, _answer(code))

    async def authorize(request: Request, authorization: Optional[str] = Header(None),
                        x_on_behalf_of: Optional[str] = Header(None),
                        x_change_reason: Optional[str] = Header(None)) -> None:
        # async, so that what it sets reaches the endpoint (which runs in a thread with a copy of this context)
        endpoint = request.scope.get("endpoint")
        role = ROLES.required(endpoint)
        caller = Caller(actor=cm.local_actor, correlation_id=current(),
                        on_behalf_of=(x_on_behalf_of or "")[:200] or None,
                        reason=(x_change_reason or "")[:500] or None)
        cm.begin_request(caller)
        if role is None:          # deny by default: every route must say who may use it
            raise PermissionDenied("This route has no role and is refused.")
        if open_without_token:
            return
        token = (authorization or "")[7:].strip() if (authorization or "").lower().startswith("bearer ") else ""
        try:
            who = cm.resolve_bearer(token)
        except AuthenticationError:
            caller.actor = "anonymous"
            cm.record_event("REFUSED", "request", None, {"why": "no valid token", "method": request.method,
                                                         "path": request.url.path, "address": _address(request)})
            raise
        caller.actor, caller.actor_id, caller.role = who.actor, who.actor_id, who.role
        single_sign_on.record_sign_in(cm, sign_ins, who, request,
                                      "session" if token.startswith(SESSION_TOKEN) else "API token")
        try:
            cm.need(role)
        except PermissionDenied:
            cm.record_event("REFUSED", "request", None, {"why": f"needs {role}", "method": request.method,
                                                         "path": request.url.path, "address": _address(request)})
            raise

    v1 = APIRouter(prefix="/api/v1", dependencies=[Depends(authorize)])
    if sso is not None:
        app.include_router(single_sign_on.router(cm, sso, ROLES, oidc_client, sign_ins))

    @app.get("/health")
    def health() -> Dict[str, Any]:
        return {"ok": True, "version": _version()}

    # -- projects and contracts ------------------------------------------------------------------------------

    @v1.post("/auth/logout")
    @needs("viewer")
    def logout(authorization: Optional[str] = Header(None)) -> Any:
        """Ends the session the request was made with (a person's; an API token is revoked by an admin)."""
        token = (authorization or "")[7:].strip()
        if not token.startswith(SESSION_TOKEN):
            raise ValidationError("Only a session from single sign-on is ended here.")
        cm.end_session(token)
        return {"signed_out": True}

    @v1.get("/projects")
    @needs("viewer")
    def list_projects(archived: bool = False) -> Any:
        return as_dict(cm.projects(archived))

    @v1.post("/projects", status_code=201)
    @needs("editor")
    def create_project(body: Dict[str, Any] = Body(...)) -> Any:
        b = dict(body)
        return as_dict(cm.create_project(_pop(b, "key"), _pop(b, "name"), **b))

    @v1.get("/projects/{project}")
    @needs("viewer")
    def get_project(project: str) -> Any:
        return as_dict(cm.project(project))

    @v1.patch("/projects/{project}")
    @needs("editor")
    def update_project(project: str, body: Dict[str, Any] = Body(...)) -> Any:
        return as_dict(cm.update_project(project, cm.caller.reason, **body))

    @v1.get("/projects/{project}/export.json")
    @needs("viewer")
    def export_project(project: str) -> Any:
        return cm.export_project(project)

    @v1.post("/projects/{project}/delete")
    @needs("admin")
    def delete_project(project: str, body: Dict[str, Any] = Body(...)) -> Any:
        return {"deleted": cm.delete_project(project, _pop(dict(body), "confirm"), _pop(dict(body), "reason"))}

    @v1.get("/projects/{project}/contracts")
    @needs("viewer")
    def list_contracts(project: str) -> Any:
        return as_dict(cm.contracts(project))

    @v1.post("/projects/{project}/contracts", status_code=201)
    @needs("editor")
    def create_contract(project: str, body: Dict[str, Any] = Body(...)) -> Any:
        b = dict(body)
        return as_dict(cm.create_contract(project, _pop(b, "key"), _pop(b, "name"), **b))

    @v1.patch("/contracts/{contract_id}")
    @needs("editor")
    def update_contract(contract_id: str, body: Dict[str, Any] = Body(...)) -> Any:
        return as_dict(cm.update_contract(contract_id, cm.caller.reason, **body))

    @v1.get("/contracts/{contract_id}/documents")
    @needs("viewer")
    def list_documents(contract_id: str) -> Any:
        return as_dict(cm.documents(contract_id))

    @v1.post("/contracts/{contract_id}/documents", status_code=201)
    @needs("editor")
    def add_document(contract_id: str, body: Dict[str, Any] = Body(...)) -> Any:
        b = dict(body)
        return as_dict(cm.add_document(contract_id, _pop(b, "title"), **b))

    @v1.post("/documents/{document_id}/versions", status_code=201)
    @needs("editor")
    def add_document_version(document_id: str, body: Dict[str, Any] = Body(...)) -> Any:
        b = dict(body)
        return as_dict(cm.add_document_version(document_id, _pop(b, "label"), **b))

    # -- parties: suppliers, services, customers, agreements ------------------------------------------------

    for path, cls in (("suppliers", models.Supplier), ("services", models.Service),
                      ("customers", models.Customer), ("agreements", models.Agreement)):
        _party_routes(v1, cm, path, cls)

    # -- requirements ------------------------------------------------------------------------------------

    @v1.get("/projects/{project}/requirements")
    @needs("viewer")
    def list_requirements(project: str, kind: Optional[str] = None, owner: Optional[str] = None,
                          q: Optional[str] = None, contract: Optional[str] = None,
                          compliance: Optional[str] = None, applicability: Optional[str] = None) -> Any:
        return as_dict(cm.requirements(project, kind, owner, q, contract, compliance, applicability))

    @v1.post("/projects/{project}/requirements", status_code=201)
    @needs("editor")
    def create_requirement(project: str, body: Dict[str, Any] = Body(...)) -> Any:
        b = dict(body)
        return as_dict(cm.create_requirement(project, _pop(b, "key"), _pop(b, "title"), _pop(b, "text"), **b))

    @v1.get("/requirements/{requirement_id}")
    @needs("viewer")
    def get_requirement(requirement_id: str) -> Any:
        return as_dict(cm.requirement(requirement_id))

    @v1.patch("/requirements/{requirement_id}")
    @needs("editor")
    def update_requirement(requirement_id: str, body: Dict[str, Any] = Body(...)) -> Any:
        return as_dict(cm.update_requirement(requirement_id, cm.caller.reason, **body))

    @v1.post("/requirements/{requirement_id}/versions", status_code=201)
    @needs("editor")
    def revise_requirement(requirement_id: str, body: Dict[str, Any] = Body(...)) -> Any:
        b = dict(body)
        return as_dict(cm.revise_requirement(requirement_id, _pop(b, "text"), _pop(b, "reason"), **b))

    @v1.post("/requirements/{requirement_id}/links", status_code=201)
    @needs("editor")
    def link_requirements(requirement_id: str, body: Dict[str, Any] = Body(...)) -> Any:
        b = dict(body)
        return as_dict(cm.link_requirements(requirement_id, _pop(b, "to_id"), **b))

    @v1.get("/projects/{project}/subcontractors")
    @needs("viewer")
    def subcontractors(project: str) -> Any:
        """Per supplier: the requirements that concern it, whether they are passed on, and whether its limits are
        enough for ours."""
        return as_dict(cm.subcontractors(project))

    @v1.post("/requirements/{requirement_id}/not-passed-on")
    @needs("editor")
    def need_not_pass_on(requirement_id: str, body: Dict[str, Any] = Body(...)) -> Any:
        b = dict(body)
        return as_dict(cm.need_not_pass_on(requirement_id, _pop(b, "supplier_id"), _pop(b, "reason"),
                                           _pop(b, "decided_by"), **b))

    @v1.delete("/requirements/{requirement_id}/not-passed-on/{supplier_id}")
    @needs("editor")
    def must_pass_on(requirement_id: str, supplier_id: str) -> Any:
        return as_dict(cm.must_pass_on(requirement_id, supplier_id, cm.caller.reason))

    @v1.post("/requirements/{requirement_id}/notes", status_code=201)
    @needs("editor")
    def add_note(requirement_id: str, body: Dict[str, Any] = Body(...)) -> Any:
        b = dict(body)
        return as_dict(cm.add_note(requirement_id, _pop(b, "text"), **b))

    @v1.post("/notes/{note_id}/answer")
    @needs("editor")
    def answer_question(note_id: str, body: Dict[str, Any] = Body(...)) -> Any:
        b = dict(body)
        return as_dict(cm.answer_question(note_id, _pop(b, "answer"), _pop(b, "answered_by"), **b))

    @v1.post("/requirements/{requirement_id}/applicability", status_code=201)
    @needs("editor")
    def decide_applicability(requirement_id: str, body: Dict[str, Any] = Body(...)) -> Any:
        b = dict(body)
        return as_dict(cm.decide_applicability(requirement_id, _pop(b, "state"), _pop(b, "decided_by"), **b))

    @v1.post("/requirements/{requirement_id}/mappings", status_code=201)
    @needs("editor")
    def map_control(requirement_id: str, body: Dict[str, Any] = Body(...)) -> Any:
        b = dict(body)
        return as_dict(cm.map_control(requirement_id, _pop(b, "control"), **b))

    @v1.post("/mappings/{mapping_id}/end")
    @needs("editor")
    def end_mapping(mapping_id: str, body: Dict[str, Any] = Body(...)) -> Any:
        return as_dict(cm.end_mapping(mapping_id, _pop(dict(body), "reason")))

    @v1.post("/requirements/{requirement_id}/assessments", status_code=201)
    @needs("editor")
    def assess(requirement_id: str, body: Dict[str, Any] = Body(...)) -> Any:
        b = dict(body)
        return as_dict(cm.assess_compliance(requirement_id, _pop(b, "conclusion"), _pop(b, "rationale"),
                                            _pop(b, "assessed_by"), **b))

    @v1.post("/controls/{control_id}/changed")
    @needs("editor")
    def control_changed(control_id: str, body: Dict[str, Any] = Body(...)) -> Any:
        return as_dict(cm.control_changed(control_id, _pop(dict(body), "what")))

    @v1.get("/controls/status")
    @needs("viewer")
    def control_snapshots() -> Any:
        return as_dict(cm.control_snapshots())

    @v1.post("/controls/sync")
    @needs("editor")
    def sync_controls() -> Any:
        if assurancemesh is None:
            raise ConflictError("No AssuranceMesh is configured (CONTRACTMESH_ASSURANCEMESH_URL).")
        assurancemesh.correlation_id = current()
        return as_dict(cm.sync_controls(assurancemesh))

    # -- evidence, gaps, activities ------------------------------------------------------------------------

    @v1.get("/evidence")
    @needs("viewer")
    def list_evidence(project: Optional[str] = None) -> Any:
        return as_dict(cm.evidence(project))

    @v1.post("/evidence", status_code=201)
    @needs("editor")
    def register_evidence(body: Dict[str, Any] = Body(...)) -> Any:
        b = dict(body)
        return as_dict(cm.register_evidence(_pop(b, "title"), _pop(b, "reference"), **b))

    @v1.post("/evidence/{evidence_id}/review")
    @needs("editor")
    def review_evidence(evidence_id: str, body: Dict[str, Any] = Body(...)) -> Any:
        b = dict(body)
        return as_dict(cm.review_evidence(evidence_id, _pop(b, "state"), _pop(b, "reviewed_by"), **b))

    @v1.post("/evidence/{evidence_id}/correct")
    @needs("editor")
    def correct_evidence(evidence_id: str, body: Dict[str, Any] = Body(...)) -> Any:
        b = dict(body)
        return as_dict(cm.correct_evidence(evidence_id, _pop(b, "reason"), **b))

    @v1.get("/evidence/{evidence_id}/history")
    @needs("viewer")
    def evidence_history(evidence_id: str) -> Any:
        return as_dict(cm.evidence_history(evidence_id))

    @v1.get("/projects/{project}/gaps")
    @needs("viewer")
    def list_gaps(project: str, state: Optional[str] = None) -> Any:
        return as_dict(cm.gaps(project, state))

    @v1.post("/projects/{project}/gaps", status_code=201)
    @needs("editor")
    def create_gap(project: str, body: Dict[str, Any] = Body(...)) -> Any:
        b = dict(body)
        return as_dict(cm.create_gap(project, _pop(b, "key"), _pop(b, "description"), _pop(b, "kind"), **b))

    @v1.patch("/gaps/{gap_id}")
    @needs("editor")
    def update_gap(gap_id: str, body: Dict[str, Any] = Body(...)) -> Any:
        return as_dict(cm.update_gap(gap_id, cm.caller.reason, **body))

    @v1.post("/gaps/{gap_id}/state")
    @needs("editor")
    def set_gap_state(gap_id: str, body: Dict[str, Any] = Body(...)) -> Any:
        b = dict(body)
        return as_dict(cm.set_gap_state(gap_id, _pop(b, "state"), **b))

    @v1.post("/risk-links", status_code=201)
    @needs("editor")
    def link_risk(body: Dict[str, Any] = Body(...)) -> Any:
        b = dict(body)
        return as_dict(cm.link_risk(_pop(b, "risk"), **b))

    for path, record in (("gaps", models.Gap), ("activities", models.Activity), ("evidence", models.Evidence),
                         ("milestones", models.Milestone)):
        _record_route(v1, cm, path, record)

    @v1.get("/projects/{project}/milestones")
    @needs("viewer")
    def list_milestones(project: str) -> Any:
        return as_dict(cm.milestones(project))

    @v1.patch("/milestones/{milestone_id}")
    @needs("editor")
    def update_milestone(milestone_id: str, body: Dict[str, Any] = Body(...)) -> Any:
        return as_dict(cm.update_milestone(milestone_id, **body))

    @v1.post("/projects/{project}/milestones", status_code=201)
    @needs("editor")
    def create_milestone(project: str, body: Dict[str, Any] = Body(...)) -> Any:
        b = dict(body)
        return as_dict(cm.create_milestone(project, _pop(b, "key"), _pop(b, "name"), **b))

    @v1.get("/projects/{project}/activities")
    @needs("viewer")
    def list_activities(project: str) -> Any:
        return as_dict(cm.activities(project))

    @v1.post("/projects/{project}/activities", status_code=201)
    @needs("editor")
    def create_activity(project: str, body: Dict[str, Any] = Body(...)) -> Any:
        b = dict(body)
        return as_dict(cm.create_activity(project, _pop(b, "key"), _pop(b, "description"), **b))

    @v1.patch("/activities/{activity_id}")
    @needs("editor")
    def update_activity(activity_id: str, body: Dict[str, Any] = Body(...)) -> Any:
        return as_dict(cm.update_activity(activity_id, cm.caller.reason, **body))

    @v1.post("/activities/{activity_id}/state")
    @needs("editor")
    def set_activity_state(activity_id: str, body: Dict[str, Any] = Body(...)) -> Any:
        b = dict(body)
        return as_dict(cm.set_activity_state(activity_id, _pop(b, "state"), **b))

    @v1.post("/activities/{activity_id}/verification")
    @needs("editor")
    def verify_activity(activity_id: str, body: Dict[str, Any] = Body(...)) -> Any:
        b = dict(body)
        return as_dict(cm.verify_activity(activity_id, _pop(b, "result"), _pop(b, "verified_by"), **b))

    @v1.get("/activities/{activity_id}/verifications")
    @needs("viewer")
    def activity_decisions(activity_id: str) -> Any:
        return as_dict(cm.activity_decisions(activity_id))

    # -- risk analysis --------------------------------------------------------------------------------------

    @v1.get("/projects/{project}/analysis-requests")
    @needs("viewer")
    def list_analysis(project: str) -> Any:
        return as_dict(cm.analysis_requests(project))

    @v1.post("/projects/{project}/analysis-requests", status_code=201)
    @needs("editor")
    def prepare_analysis(project: str, body: Dict[str, Any] = Body(...)) -> Any:
        b = dict(body)
        return as_dict(cm.prepare_analysis(project, _pop(b, "question"), **b))

    @v1.post("/analysis-requests/{request_id}/send")
    @needs("editor")
    def send_analysis(request_id: str) -> Any:
        return as_dict(cm.send_analysis(request_id, _riskmesh(riskmesh)))

    @v1.post("/analysis-requests/{request_id}/fetch")
    @needs("editor")
    def fetch_analysis(request_id: str) -> Any:
        return as_dict(cm.fetch_analysis(request_id, _riskmesh(riskmesh)))

    # -- dashboard, export, audit ---------------------------------------------------------------------------

    @v1.get("/projects/{project}/dashboard")
    @needs("viewer")
    def dashboard(project: str, within_days: int = Query(30, ge=1, le=366), contract: Optional[str] = None,
                  compliance: Optional[str] = None, owner: Optional[str] = None) -> Any:
        return as_dict(cm.dashboard(project, within_days, contract=contract, compliance=compliance, owner=owner))

    @v1.get("/projects/{project}/export.csv")
    @needs("viewer")
    def export_csv(project: str, danish_excel: bool = False) -> Response:
        """danish_excel: separated with ; and with 1234,5, and with a BOM, so that it opens in columns there."""
        text = csv_text(cm.export_rows(project), cm.EXPORT_COLUMNS, danish_excel)
        cm.record_event("EXPORT", "project", project, {"format": "csv", "rows": text.count("\n") - 1})
        return Response("\ufeff" + text if danish_excel else text,
                        media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{_safe(project)}-status.csv"'})

    @v1.get("/audit-log")
    @needs("admin")
    def audit_log(entity_type: Optional[str] = None, entity_id: Optional[str] = None,
                  limit: int = Query(200, ge=1, le=10_000)) -> Any:
        return cm.audit_log(entity_type=entity_type, entity_id=entity_id, limit=limit)

    @v1.get("/audit-log/verify")
    @needs("viewer")
    def verify_audit() -> Any:
        return cm.verify_audit()

    app.include_router(v1)
    return app


def _record_route(v1: APIRouter, cm: ContractMesh, path: str, cls: Any) -> None:
    """One record by its id: what the dashboard's items point to."""

    @needs("viewer")
    def get_one(entity_id: str) -> Any:
        with cm.read() as s:
            return as_dict(cm.get(s, cls, entity_id))
    v1.add_api_route(f"/{path}/{{entity_id}}", get_one, methods=["GET"], name=f"get_{path}")


def _party_routes(v1: APIRouter, cm: ContractMesh, path: str, cls: Any) -> None:
    """Read by RiskMesh with ?changed_since (ISO time), changed here."""

    @needs("viewer")
    def list_all(changed_since: Optional[str] = None) -> Any:
        since = None
        if changed_since:
            try:
                since = dt.datetime.fromisoformat(changed_since.replace("Z", "+00:00"))
            except ValueError:
                raise ValidationError("changed_since must be an ISO time, e.g. 2026-12-21T09:00:00Z.") from None
        out = as_dict(cm.parties(cls, since))
        if path in ("suppliers", "agreements"):         # what the contracts themselves say, for who reads only this
            dates = as_dict(cm.contract_dates())
            for x in out:
                if path == "suppliers":
                    x["contracts_until"] = dates["suppliers"].get(x["id"])
                else:
                    x["contract"] = dates["contracts"].get(x["contract_id"])
        return out

    @needs("viewer")
    def get_one(entity_id: str) -> Any:
        with cm.read() as s:
            return as_dict(cm.get(s, cls, entity_id))

    @needs("editor")
    def create(body: Dict[str, Any] = Body(...)) -> Any:
        return as_dict(cm.create_party(cls, **body))

    @needs("editor")
    def update(entity_id: str, body: Dict[str, Any] = Body(...)) -> Any:
        return as_dict(cm.update_party(cls, entity_id, cm.caller.reason, **body))

    @needs("editor")
    def delete(entity_id: str) -> Response:
        cm.delete_party(cls, entity_id, cm.caller.reason)
        return Response(status_code=204)

    v1.add_api_route(f"/{path}", list_all, methods=["GET"], name=f"list_{path}")
    v1.add_api_route(f"/{path}", create, methods=["POST"], status_code=201, name=f"create_{path}")
    v1.add_api_route(f"/{path}/{{entity_id}}", get_one, methods=["GET"], name=f"get_{path}")
    v1.add_api_route(f"/{path}/{{entity_id}}", update, methods=["PATCH"], name=f"update_{path}")
    v1.add_api_route(f"/{path}/{{entity_id}}", delete, methods=["DELETE"], status_code=204, name=f"delete_{path}")


PUBLIC = single_sign_on.PUBLIC   # before anyone has signed in


def _answer(code: int) -> Callable[..., Any]:
    async def handler(_: Request, exc: Exception) -> JSONResponse:
        headers = {"WWW-Authenticate": "Bearer"} if code == 401 else None
        return JSONResponse(status_code=code, content={"detail": str(exc)}, headers=headers)
    return handler


def _pop(body: Dict[str, Any], key: str) -> Any:
    if key not in body:
        raise ValidationError(f"{key} is missing.")
    return body.pop(key)


def _riskmesh(adapter: Any) -> Any:
    if adapter is None:
        raise ConflictError("No RiskMesh is configured (CONTRACTMESH_RISKMESH_URL); the request is kept.")
    adapter.correlation_id = current()
    return adapter


_address = single_sign_on.address


def _safe(name: str) -> str:
    return "".join(c for c in name if c.isalnum() or c in "-_")[:60] or "project"


def _version() -> str:
    from . import __version__
    return __version__
