"""The API: deny by default, tokens and roles, the audit of who, correlation ids and the CSV export."""

import pytest
from conftest import CONTROL, RISK, api_routes
from coremesh.authorization import Roles
from fastapi.testclient import TestClient

from contractmesh import adapters
from contractmesh.api import create_app, csv_text


@pytest.fixture
def tokens(cm):
    return {role: cm.create_token(f"{role}-app", role) for role in ("viewer", "editor", "admin")}


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def test_every_route_says_which_role_it_needs(cm):
    routes = [(path, endpoint) for path, endpoint in api_routes(create_app(cm)) if path.startswith("/api/")]
    assert len(routes) > 40
    assert [path for path, endpoint in routes if Roles.required(endpoint) is None] == []


def test_without_a_valid_token_nothing_is_answered_and_the_refusal_is_audited(cm, tokens):
    client = TestClient(create_app(cm))
    assert client.get("/api/v1/projects").status_code == 401
    assert client.get("/api/v1/projects", headers=bearer("cm_invented")).status_code == 401
    assert client.get("/health").status_code == 200
    cm.revoke_token("viewer-app")
    assert client.get("/api/v1/projects", headers=bearer(tokens["viewer"])).status_code == 401
    refused = [e for e in cm.audit_log(entity_type="request") if e["action"] == "REFUSED"]
    assert len(refused) == 3 and refused[0]["changes"]["path"] == "/api/v1/projects"


def test_the_first_use_of_a_token_from_an_address_is_a_sign_in_in_the_audit_log(cm, tokens):
    client = TestClient(create_app(cm))
    for _ in range(3):
        assert client.get("/api/v1/projects", headers=bearer(tokens["viewer"])).status_code == 200
    assert client.get("/api/v1/projects", headers=bearer(tokens["editor"])).status_code == 200
    signed_in = [e for e in cm.audit_log(entity_type="request") if e["action"] == "SIGN_IN"]
    assert [(e["actor"], e["changes"]["how"], e["changes"]["address"]) for e in signed_in] == [
        ("token:viewer-app", "API token", "testclient"), ("token:editor-app", "API token", "testclient")]
    assert signed_in[0]["changes"]["role"] == "viewer" and signed_in[0]["changes"]["path"] == "/api/v1/projects"


def test_roles_decide_what_a_token_may_do(cm, tokens):
    client = TestClient(create_app(cm))
    body = {"key": "OUT-1", "name": "Outsourcing (invented)"}
    assert client.post("/api/v1/projects", json=body, headers=bearer(tokens["viewer"])).status_code == 403
    assert client.post("/api/v1/projects", json=body, headers=bearer(tokens["editor"])).status_code == 201
    assert client.get("/api/v1/audit-log", headers=bearer(tokens["editor"])).status_code == 403
    assert client.get("/api/v1/audit-log", headers=bearer(tokens["admin"])).status_code == 200


def test_the_audit_log_keeps_the_caller_the_user_behind_it_and_the_correlation_id(cm, tokens):
    client = TestClient(create_app(cm))
    r = client.post("/api/v1/projects", json={"key": "OUT-1", "name": "x"},
                    headers={**bearer(tokens["editor"]), "X-On-Behalf-Of": "ann@riskmesh",
                             "X-Correlation-ID": "req-789", "X-Change-Reason": "New contract"})
    assert r.status_code == 201 and r.headers["x-correlation-id"] == "req-789"
    entry = cm.audit_log(entity_type="Project")[0]
    assert entry["actor"] == "token:editor-app" and entry["on_behalf_of"] == "ann@riskmesh"
    assert entry["correlation_id"] == "req-789" and entry["reason"] == "New contract"
    assert entry["actor_id"]


def test_a_whole_flow_over_the_api(cm, tokens):
    mock = adapters.RiskMeshMock()
    mock.risks["risk-42"] = {"id": "risk-42", "name": "Loss of customer data"}
    client = TestClient(create_app(cm, riskmesh=mock))
    h = bearer(tokens["editor"])
    assert client.post("/api/v1/projects", json={"key": "OUT-1", "name": "x", "commencement_date": "2026-01-05"},
                       headers=h).status_code == 201
    req = client.post("/api/v1/projects/OUT-1/requirements", headers=h, json={
        "key": "SEC-4.2", "title": "Daily backup", "text": "Backed up daily.", "source_reference": "App. 7, 4.2",
        "deadline_days": 30, "deadline_day_kind": "WORKING"}).json()
    assert client.post(f"/api/v1/requirements/{req['id']}/mappings", headers=h, json={
        "control": CONTROL, "coverage": "PARTIAL", "rationale": "Database only."}).status_code == 201
    bad = client.post(f"/api/v1/requirements/{req['id']}/assessments", headers=h, json={
        "conclusion": "COMPLIANT", "rationale": "Fine", "assessed_by": "Lead"})
    assert bad.status_code == 422 and "must rest on something" in bad.json()["detail"]
    gap = client.post("/api/v1/projects/OUT-1/gaps", headers=h, json={
        "key": "GAP-1", "description": "Files missing", "kind": "IMPLEMENTATION", "requirement_id": req["id"]}).json()
    assert client.post("/api/v1/risk-links", headers=h, json={"risk": RISK, "gap_id": gap["id"]}).status_code == 201
    ar = client.post("/api/v1/projects/OUT-1/analysis-requests", headers=h,
                     json={"question": "What does it cost?", "risks": [RISK]}).json()
    assert client.post(f"/api/v1/analysis-requests/{ar['id']}/send", headers=h).json()["state"] == "SENT"
    done = client.post(f"/api/v1/analysis-requests/{ar['id']}/fetch", headers=h).json()
    assert done["state"] == "ANSWERED" and done["result"]["risks"][0]["id"] == "risk-42"
    dash = client.get("/api/v1/projects/OUT-1/dashboard", headers=bearer(tokens["viewer"])).json()
    assert dash["requirements"] == 1 and dash["open_gaps"]["MEDIUM"] == 1
    csv = client.get("/api/v1/projects/OUT-1/export.csv", headers=bearer(tokens["viewer"]))
    assert csv.status_code == 200 and csv.text.splitlines()[1].startswith("SEC-4.2,Daily backup,CONTRACTUAL")
    assert "2026-02-16" in csv.text     # 30 working days after Monday 5 January
    danish = client.get("/api/v1/projects/OUT-1/export.csv?danish_excel=true", headers=bearer(tokens["viewer"]))
    assert danish.text.startswith("\ufeff") and danish.text.splitlines()[1].startswith("SEC-4.2;Daily backup;")


def test_riskmesh_reads_suppliers_and_services_changed_since(cm, tokens):
    client = TestClient(create_app(cm))
    h = bearer(tokens["editor"])
    s = client.post("/api/v1/suppliers", headers=h, json={"name": "Example Hosting A/S", "tier": "CRITICAL"}).json()
    client.post("/api/v1/services", headers=h, json={"name": "Hosting", "supplier_ids": [s["id"]]})
    v = bearer(tokens["viewer"])
    assert [x["name"] for x in client.get("/api/v1/suppliers", headers=v).json()] == ["Example Hosting A/S"]
    assert client.get("/api/v1/suppliers", params={"changed_since": "2999-01-01T00:00:00Z"}, headers=v).json() == []
    assert client.get("/api/v1/suppliers", params={"changed_since": "yesterday"}, headers=v).status_code == 422
    assert client.delete(f"/api/v1/suppliers/{s['id']}", headers=h).status_code == 409


def test_without_login_only_this_computer_is_answered(cm):
    client = TestClient(create_app(cm, open_without_token=True), base_url="http://localhost")
    assert client.get("/api/v1/projects").status_code == 200
    other = TestClient(create_app(cm, open_without_token=True), base_url="http://contractmesh.example")
    assert other.get("/api/v1/projects").status_code in (400, 403, 421)


def test_a_csv_cell_is_never_a_formula():
    text = csv_text([{"a": "=HYPERLINK(\"http://x\")", "b": "+1", "c": "-2", "d": "@SUM(A1)", "e": "ok"}], "abcde")
    assert text.splitlines()[1] == "\"'=HYPERLINK(\"\"http://x\"\")\",'+1,'-2,'@SUM(A1),ok"


def test_tokens_are_kept_as_hashes(cm):
    token = cm.create_token("riskmesh", "viewer")
    with cm.read() as s:
        from contractmesh.models import ApiToken
        stored = s.query(ApiToken).one()
    assert token not in str(vars(stored)) and stored.token_hash == cm.token_hash(token)
    assert "***" in str(cm.audit_log(entity_type="ApiToken")[0]["changes"]["token_hash"])


def test_an_analysis_request_tells_riskmesh_its_control_status_and_an_older_riskmesh_is_asked_without(cm):
    import json
    from types import SimpleNamespace

    import httpx
    sent = []

    def answer(older):
        def handle(request):
            body = json.loads(request.content)
            sent.append(body)
            if older and "request" in body:
                return httpx.Response(422, json={"detail": "Extra inputs are not permitted"})
            return httpx.Response(200, json={"run": {"id": "run-1"}})
        return handle
    request = SimpleNamespace(id="req-1", risks=[RISK], question="Covered?", control_status=[{"id": CONTROL["id"]}])
    for older in (False, True):
        client = httpx.Client(base_url="https://riskmesh.example.invalid", transport=httpx.MockTransport(answer(older)))
        rm = adapters.RiskMeshHttp("https://riskmesh.example.invalid", "rm_invented", client=client)
        assert rm.submit(request) == "run-1" and rm.status_sent is (not older)
    assert sent[0]["request"] == {"app": "contractmesh", "id": "req-1", "question": "Covered?",
                                  "control_status": [{"id": CONTROL["id"]}]}
    assert "request" not in sent[-1]
