"""Moving suppliers, services and customers from RiskMesh: same ids, nothing written without being asked."""

import json
from pathlib import Path

import pytest
from coremesh.errors import ValidationError

from contractmesh import import_riskmesh, models

EXPORT = Path(__file__).parent / "data" / "riskmesh_export.json"


def test_a_dry_run_writes_nothing_and_says_what_stays_in_riskmesh(cm):
    data = import_riskmesh.read_export(str(EXPORT))
    plan = import_riskmesh.plan(cm, data)
    kinds = [x["kind"] for x in plan["create"]]
    assert kinds.count("Supplier") == 3 and kinds.count("Service") == 3 and kinds.count("Customer") == 3
    assert cm.count(models.Supplier) == 0
    assert {x["kind"] for x in plan["not_moved"]} <= {"Service", "Customer"} and plan["not_moved"]


def test_the_import_keeps_ids_and_references_and_can_be_run_again(cm):
    data = import_riskmesh.read_export(str(EXPORT))
    result = import_riskmesh.apply(cm, data)
    assert result["created"] >= 9 and result["already_here"] == 0
    for kind, cls in (("suppliers", models.Supplier), ("services", models.Service), ("customers", models.Customer)):
        ids = {r["id"] for r in data[kind]}
        assert {x.id for x in cm.parties(cls)} == ids
    service = next(s for s in data["services"] if s["supplier_ids"])
    with cm.read() as s:
        assert s.get(models.Service, service["id"]).supplier_ids == service["supplier_ids"]
    again = import_riskmesh.apply(cm, data)
    assert again["created"] == 0 and again["already_here"] == result["created"]
    log = cm.audit_log(entity_type="Supplier")
    assert log[0]["reason"] == "Moved from RiskMesh"


def test_only_a_riskmesh_export_is_read(tmp_path):
    bad = tmp_path / "x.json"
    bad.write_text(json.dumps({"risks": []}), encoding="utf-8")
    with pytest.raises(ValidationError, match="not a RiskMesh export"):
        import_riskmesh.read_export(str(bad))
