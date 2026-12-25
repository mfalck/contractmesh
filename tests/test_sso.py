"""Single sign-on: the role from the person's claims, a session that runs out, and nobody without a role."""

import datetime as dt
from typing import ClassVar
from urllib.parse import parse_qs, urlsplit

import pytest
from conftest import api_routes
from coremesh.authorization import Roles
from coremesh.oidc import OidcClient
from fastapi.testclient import TestClient

from contractmesh import models
from contractmesh.api import PUBLIC, create_app
from contractmesh.service import ROLES
from contractmesh.sso import from_environment

ISSUER = "https://login.example.invalid/tenant"
ENV = {"CONTRACTMESH_OIDC_ISSUER": ISSUER, "CONTRACTMESH_OIDC_CLIENT_ID": "contractmesh",
       "CONTRACTMESH_OIDC_REDIRECT_URI": "http://127.0.0.1:8100/api/v1/auth/oidc/callback",
       "CONTRACTMESH_OIDC_ROLE_MAP": "CM.Readers=viewer, CM.Editors=editor"}


class Provider(OidcClient):
    """CoreMesh's client, with the provider replaced: it signs in whoever `claims` names."""
    claims: ClassVar[dict] = {}

    def discovery(self):
        return {"issuer": ISSUER, "authorization_endpoint": ISSUER + "/authorize",
                "token_endpoint": ISSUER + "/token", "jwks_uri": ISSUER + "/keys"}

    def complete(self, code, login):
        assert code == "good-code"
        return {"iss": ISSUER, "sub": "s-1", "preferred_username": "ann@example.invalid", **self.claims}


@pytest.fixture
def sso():
    return from_environment(ENV, ROLES)


@pytest.fixture
def provider(sso):
    return Provider(sso.oidc)


def sign_in(client, claims, provider):
    provider.claims = claims
    start = client.get("/api/v1/auth/oidc/login", follow_redirects=False)
    assert start.status_code == 302 and start.headers["location"].startswith(ISSUER + "/authorize")
    state = parse_qs(urlsplit(start.headers["location"]).query)["state"][0]
    return client.get("/api/v1/auth/oidc/callback", params={"code": "good-code", "state": state})


def test_a_person_signs_in_with_the_role_their_claims_give(cm, sso, provider):
    client = TestClient(create_app(cm, sso=sso, oidc_client=provider))
    answer = sign_in(client, {"roles": ["CM.Readers", "CM.Editors"]}, provider)
    assert answer.status_code == 200 and answer.headers["cache-control"] == "no-store"
    session = answer.json()
    assert session["role"] == "editor" and session["user"] == "ann@example.invalid"
    assert session["token"].startswith("cms_")
    auth = {"Authorization": f"Bearer {session['token']}"}
    created = client.post("/api/v1/projects", json={"key": "P-1", "name": "Invented"}, headers=auth)
    assert created.status_code == 201
    entry = next(e for e in cm.audit_log(entity_type="Project") if e["action"] == "CREATE")
    assert entry["actor"] == "ann@example.invalid" and entry["actor_id"] == f"{ISSUER}|s-1"
    assert "'token_hash': [None, '***']" in str(cm.audit_log(entity_type="SsoSession"))


def test_a_sign_in_is_in_the_audit_log_with_the_address_once(cm, sso, provider):
    client = TestClient(create_app(cm, sso=sso, oidc_client=provider))
    token = sign_in(client, {"roles": "CM.Readers"}, provider).json()["token"]
    for _ in range(2):
        assert client.get("/api/v1/projects", headers={"Authorization": f"Bearer {token}"}).status_code == 200
    signed_in = [e for e in cm.audit_log(entity_type="request") if e["action"] == "SIGN_IN"]
    assert len(signed_in) == 1 and signed_in[0]["actor"] == "ann@example.invalid"
    assert signed_in[0]["actor_id"] == f"{ISSUER}|s-1"
    assert signed_in[0]["changes"]["how"] == "single sign-on" and signed_in[0]["changes"]["address"] == "testclient"


def test_someone_the_map_gives_no_role_is_refused_and_it_is_recorded(cm, sso, provider):
    client = TestClient(create_app(cm, sso=sso, oidc_client=provider))
    assert sign_in(client, {"roles": ["Other.Group"]}, provider).status_code == 403
    refused = [e for e in cm.audit_log(entity_type="request") if e["action"] == "REFUSED"]
    assert refused[-1]["changes"]["why"] == "single sign-on gave no role"
    assert cm.count(models.SsoSession) == 0


def test_a_callback_without_the_cookie_of_its_own_login_is_refused(cm, sso, provider):
    client = TestClient(create_app(cm, sso=sso, oidc_client=provider))
    assert client.get("/api/v1/auth/oidc/callback", params={"code": "good-code", "state": "x"}).status_code == 401


def test_a_session_runs_out_and_can_be_ended(cm, sso, provider):
    client = TestClient(create_app(cm, sso=sso, oidc_client=provider))
    token = sign_in(client, {"roles": "CM.Readers"}, provider).json()["token"]
    auth = {"Authorization": f"Bearer {token}"}
    assert client.get("/api/v1/projects", headers=auth).status_code == 200
    assert client.post("/api/v1/projects", json={"key": "P-1", "name": "x"}, headers=auth).status_code == 403
    assert client.post("/api/v1/auth/logout", headers=auth).json() == {"signed_out": True}
    assert client.get("/api/v1/projects", headers=auth).status_code == 401

    token = sign_in(client, {"roles": "CM.Readers"}, provider).json()["token"]
    with cm.sessions() as s, s.begin():
        s.info["actor"] = "test"
        for row in s.query(models.SsoSession):
            row.expires = models.now() - dt.timedelta(minutes=1)
    assert client.get("/api/v1/projects", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_the_sign_in_routes_are_the_only_ones_without_a_role(cm, sso, provider):
    app = create_app(cm, sso=sso, oidc_client=provider)
    unmarked = {path for path, endpoint in api_routes(app) if path.startswith("/api/")
                and Roles.required(endpoint) is None}
    assert unmarked == set(PUBLIC)


@pytest.mark.parametrize("change, says", [
    ({"CONTRACTMESH_OIDC_CLIENT_ID": ""}, "CLIENT_ID"),
    ({"CONTRACTMESH_OIDC_ROLE_MAP": "CM.Editors=owner"}, "ROLE_MAP"),
    ({"CONTRACTMESH_OIDC_DEFAULT_ROLE": "boss"}, "DEFAULT_ROLE"),
    ({"CONTRACTMESH_OIDC_SESSION_HOURS": "48"}, "SESSION_HOURS"),
])
def test_settings_that_cannot_be_used_are_refused_with_why(change, says):
    with pytest.raises(ValueError, match=says):
        from_environment({**ENV, **change}, ROLES)


def test_without_an_issuer_there_is_no_single_sign_on_and_a_plain_http_issuer_is_refused():
    assert from_environment({}, ROLES) is None
    with pytest.raises(ValueError, match="https"):
        OidcClient(from_environment({**ENV, "CONTRACTMESH_OIDC_ISSUER": "http://idp.example.invalid"}, ROLES).oidc)


def test_a_default_role_lets_in_those_the_map_does_not_name(cm):
    sso = from_environment({**ENV, "CONTRACTMESH_OIDC_DEFAULT_ROLE": "viewer"}, ROLES)
    provider = Provider(sso.oidc)
    client = TestClient(create_app(cm, sso=sso, oidc_client=provider))
    assert sign_in(client, {"roles": ["Other.Group"]}, provider).json()["role"] == "viewer"
