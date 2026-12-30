"""
The other applications, as ContractMesh sees them. Every call to RiskMesh or AssuranceMesh goes through here;
nothing reads their databases.

Each has a mock (for tests, and to use ContractMesh before the other application is there) and an HTTP adapter
that calls the verified endpoints. When the other application cannot be reached, the call fails with
Unavailable and ContractMesh carries on: what it has is shown with its age.

RiskMesh, as it is today (verified against RiskMesh 1.1):
  POST /api/simulations          runs (or reuses) an analysis of residual risk; the answer has the run and
                                 per risk mean, p50, p90, p95, p99 and tvar99
  GET  /api/runs/{run_id}        the stored result of a run, the same shape
  GET  /api/risks/{risk_id}      a risk
  GET  /api/risks                the risks, to choose one by its name
"""

import datetime as dt
import uuid
from typing import Any, Dict, List, Optional

from coremesh.urls import is_secure_url

FIGURES = ("mean", "p50", "p90", "p95", "p99", "tvar99", "prob_any_loss")
TIMEOUT = 30.0


class Unavailable(RuntimeError):
    """The other application could not be reached, or did not answer as agreed."""


def _client(base_url: str, token: Optional[str], what: str) -> Any:
    import httpx
    if not is_secure_url(base_url):
        raise ValueError(f"{what} must be an https address (http only on this computer), not {base_url!r}.")
    headers = {"Accept": "application/json", "User-Agent": "ContractMesh"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    # http is only to this computer: then no proxy is used, which would be given the token in clear text
    return httpx.Client(base_url=base_url.rstrip("/"), headers=headers, timeout=TIMEOUT, follow_redirects=False,
                        trust_env=not base_url.strip().lower().startswith("http:"))


def _get(client: Any, path: str, **kwargs: Any) -> Any:
    return _call(client, "GET", path, **kwargs)


def _call(client: Any, method: str, path: str, correlation_id: Optional[str] = None, **kwargs: Any) -> Any:
    import httpx
    headers = {"X-Correlation-ID": correlation_id} if correlation_id else {}
    try:
        r = client.request(method, path, headers=headers, **kwargs)
    except httpx.HTTPError as e:
        raise Unavailable(f"{client.base_url} could not be reached ({type(e).__name__}).") from None
    if r.status_code == 404:
        return None
    if r.status_code in (401, 403):
        raise Unavailable(f"{client.base_url} refused ContractMesh's token ({r.status_code}).")
    if r.status_code >= 400:
        raise Unavailable(f"{client.base_url} answered {r.status_code} to {method} {path}.")
    try:
        return r.json()
    except ValueError:
        raise Unavailable(f"{client.base_url} did not answer with JSON.") from None


def figures_for(report: Dict[str, Any], risk_ids: List[str]) -> Dict[str, Any]:
    """What ContractMesh keeps of a RiskMesh result: the run, and the figures of the risks it asked about."""
    run = report.get("run") or {}
    wanted = set(risk_ids)
    risks = [{"id": r.get("id"), "name": r.get("name"), **{k: r.get(k) for k in FIGURES}}
             for r in report.get("risks") or [] if not wanted or r.get("id") in wanted]
    missing = sorted(wanted - {r["id"] for r in risks})
    return {"method": f"RiskMesh {report.get('engine', '?')}", "version": run.get("package_version"),
            "run_id": run.get("id"), "run_number": run.get("number"), "fingerprint": run.get("fingerprint"),
            "residual": report.get("residual"), "currency": run.get("currency"),
            "calculated_at": run.get("created_at"), "risks": risks, "not_in_riskmesh": missing}


class RiskMeshMock:
    """Answers like RiskMesh, without RiskMesh. Every answer says that it is invented."""

    def __init__(self, available: bool = True):
        self.available = available
        self.runs: Dict[str, Dict[str, Any]] = {}
        self.risks: Dict[str, Dict[str, Any]] = {}

    def submit(self, request: Any) -> str:
        if not self.available:
            raise Unavailable("RiskMesh (mock) is switched off.")
        run_id = str(uuid.uuid4())
        ids = [r["id"] for r in request.risks or []]
        self.runs[run_id] = {
            "engine": "mock", "residual": True,
            "run": {"id": run_id, "number": len(self.runs) + 1, "package_version": "mock", "currency": "DKK",
                    "created_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")},
            "risks": [{"id": i, "name": (self.risks.get(i) or {}).get("name", i), "mean": 0.0, "p50": 0.0,
                       "p90": 0.0, "p95": 0.0, "p99": 0.0, "tvar99": 0.0, "prob_any_loss": 0.0}
                      for i in ids if i in self.risks]}
        return run_id

    def result(self, remote_id: Optional[str], risk_ids: Optional[List[str]] = None) -> Optional[Dict[str, Any]]:
        if not self.available:
            raise Unavailable("RiskMesh (mock) is switched off.")
        report = self.runs.get(remote_id or "")
        if report is None:
            return None
        ids = [r["id"] for r in report["risks"]] if risk_ids is None else risk_ids
        return {**figures_for(report, ids), "invented": True}

    def risk(self, risk_id: str) -> Optional[Dict[str, Any]]:
        if not self.available:
            raise Unavailable("RiskMesh (mock) is switched off.")
        return self.risks.get(risk_id)

    def list_risks(self) -> List[Dict[str, Any]]:
        if not self.available:
            raise Unavailable("RiskMesh (mock) is switched off.")
        return [{"id": i, "name": r.get("name")} for i, r in self.risks.items()]


class RiskMeshHttp:
    """RiskMesh over its API, with a service user's token (role viewer is enough)."""

    def __init__(self, base_url: str, token: Optional[str], engine: str = "analytic", client: Any = None):
        self.client = client or _client(base_url, token, "The RiskMesh address")
        self.engine = engine
        self.asked: Dict[str, List[str]] = {}
        self.correlation_id: Optional[str] = None
        self.status_sent: Optional[bool] = None   # whether RiskMesh took the control status (None: not sent yet)

    def submit(self, request: Any) -> str:
        """Asks for a run, and tells RiskMesh which request it answers and the control status it was based on,
        which RiskMesh records with the run. A RiskMesh from before 1.1 refuses that field (422): then the
        request is sent without it, and the status stays here only."""
        ids = [r["id"] for r in request.risks or []]
        body = {"engine": self.engine, "residual": True, "label": f"ContractMesh request {request.id}"}
        about = {"app": "contractmesh", "id": str(request.id), "question": request.question,
                 "control_status": list(request.control_status or [])}
        try:
            report = _call(self.client, "POST", "/api/simulations", self.correlation_id,
                           json={**body, "request": about})
            self.status_sent = True
        except Unavailable as e:
            if " 422 " not in str(e):
                raise
            report = _call(self.client, "POST", "/api/simulations", self.correlation_id, json=body)
            self.status_sent = False
        if not isinstance(report, dict) or not (report.get("run") or {}).get("id"):
            raise Unavailable("RiskMesh did not answer with a run.")
        run_id = str(report["run"]["id"])
        self.asked[run_id] = ids
        return run_id

    def result(self, remote_id: Optional[str], risk_ids: Optional[List[str]] = None) -> Optional[Dict[str, Any]]:
        report = _get(self.client, f"/api/runs/{remote_id}", correlation_id=self.correlation_id)
        if report is None:
            return None
        return figures_for(report, risk_ids if risk_ids is not None else self.asked.get(str(remote_id), []))

    def risk(self, risk_id: str) -> Optional[Dict[str, Any]]:
        found = _get(self.client, f"/api/risks/{risk_id}", correlation_id=self.correlation_id)
        if found is None:
            return None
        return {k: found.get(k) for k in ("id", "name", "category", "status", "owner_id", "business_unit_id")}

    def list_risks(self) -> List[Dict[str, Any]]:
        """The risks by id and name, to choose from."""
        found = _get(self.client, "/api/risks", correlation_id=self.correlation_id)
        if not isinstance(found, list):
            raise Unavailable("RiskMesh did not answer with a list of risks.")
        return [{"id": str(r["id"]), "name": r.get("name")} for r in found if isinstance(r, dict) and r.get("id")]


class AssuranceMeshMock:
    """Controls and their assessments, without AssuranceMesh."""

    def __init__(self, available: bool = True):
        self.available = available
        self.controls: Dict[str, Dict[str, Any]] = {}
        self.objectives: Dict[str, Dict[str, Any]] = {}

    def control(self, control_id: str) -> Optional[Dict[str, Any]]:
        if not self.available:
            raise Unavailable("AssuranceMesh (mock) is switched off.")
        return self.controls.get(control_id)

    def statuses(self) -> List[Dict[str, Any]]:
        if not self.available:
            raise Unavailable("AssuranceMesh (mock) is switched off.")
        return [*self.controls.values(), *self.objectives.values()]


class AssuranceMeshHttp:
    """AssuranceMesh over its API (/api/v1)."""

    def __init__(self, base_url: str, token: Optional[str], client: Any = None):
        self.client = client or _client(base_url, token, "The AssuranceMesh address")
        self.correlation_id: Optional[str] = None

    def control(self, control_id: str) -> Optional[Dict[str, Any]]:
        return _get(self.client, f"/api/v1/controls/{control_id}/status", correlation_id=self.correlation_id)

    def statuses(self) -> List[Dict[str, Any]]:
        """Every control's status, and every control objective's (pull; AssuranceMesh does not call ContractMesh). All
        of them, not those changed since: a review becomes overdue without anything being changed. An AssuranceMesh
        from before it had objectives answers 404 for those, and has none."""
        controls = self._list("/api/v1/controls/status", "control")
        if controls is None:
            raise Unavailable(f"{self.client.base_url} did not answer with a list of controls.")
        return controls + (self._list("/api/v1/objectives/status", "objective") or [])

    def _list(self, path: str, kind: str) -> Optional[List[Dict[str, Any]]]:
        found = _get(self.client, path, correlation_id=self.correlation_id)
        if found is None:
            return None
        if not isinstance(found, list) or not all(
                isinstance(x, dict) and isinstance(x.get(kind), dict) and x[kind].get("id") for x in found):
            raise Unavailable(f"{self.client.base_url} did not answer with a list of {kind}s.")
        return found
