"""
Moves suppliers, services and customers from a RiskMesh export into ContractMesh, keeping RiskMesh's ids, so
that what RiskMesh keeps about them (redundancy, failover, outage cost) still points at the same thing.

Nothing is written unless asked (apply=True): first see what would happen, on a copy of the database.
What RiskMesh needs for its models stays in RiskMesh and is not copied: redundancy groups, failover, outage
cost per hour, impact tolerance, the customers' own loss per hour.
"""

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from coremesh.errors import ValidationError
from coremesh.files import read_at_most

from . import models
from .service import ContractMesh

MAX_BYTES = 200_000_000

SUPPLIER = {"name": "name", "company_number": "company_number", "lei": "lei", "description": "notes",
            "tier": "tier", "country": "country", "parent_company": "parent_company",
            "processes_personal_data": "processes_personal_data", "data_locations": "data_locations",
            "certifications": "certifications", "subcontractor_ids": "subcontractor_ids",
            "contract_start": "contract_start", "contract_end": "contract_end", "next_review": "next_review",
            "exit_plan": "exit_plan", "exit_weeks": "exit_weeks", "exit_cost": "exit_cost",
            "exit_alternative": "exit_alternative", "exit_tested": "exit_tested"}
SERVICE = {"name": "name", "description": "description", "criticality": "criticality",
           "supplier_ids": "supplier_ids", "rto_hours": "rto_hours", "rpo_hours": "rpo_hours",
           "ict_service_type": "ict_service_type", "data_locations": "data_locations"}
CUSTOMER = {"name": "name", "notes": "notes", "sector": "sector", "regulations": "regulations",
            "critical_function": "critical_function"}
AGREEMENT = {"service_ids": "service_ids", "contract_value": "contract_value",
             "notification_hours": "notification_hours", "audit_rights": "audit_rights",
             "exit_support": "exit_support", "penalty_per_hour": "penalty_per_hour",
             "penalty_grace_hours": "penalty_grace_hours", "penalty_cap": "penalty_cap",
             "penalty_annual_cap": "penalty_annual_cap"}
TIERS = {"CRITICAL": "CRITICAL", "IMPORTANT": "IMPORTANT"}
CRITICALITY = {"CRITICAL": "CRITICAL", "HIGH": "HIGH", "MEDIUM": "MEDIUM", "LOW": "LOW"}


def read_export(path: str) -> Dict[str, Any]:
    data = json.loads(read_at_most(str(Path(path)), MAX_BYTES, "The RiskMesh export"))
    if not isinstance(data, dict) or "version" not in data or not isinstance(data.get("suppliers", []), list):
        raise ValidationError("This is not a RiskMesh export (riskmesh export, or GET /api/export).")
    return data


def _person(data: Dict[str, Any], person_id: Optional[str]) -> Optional[str]:
    for p in data.get("persons", []):
        if p.get("id") == person_id:
            return str(p.get("name") or "") or None
    return None


def _pick(row: Dict[str, Any], mapping: Dict[str, str]) -> Dict[str, Any]:
    return {ours: row[theirs] for theirs, ours in mapping.items() if row.get(theirs) not in (None, "", [])}


def plan(cm: ContractMesh, data: Dict[str, Any]) -> Dict[str, List[Dict[str, Any]]]:
    """What the import would do: per kind, the records to create, and those that are already here."""
    out: Dict[str, List[Dict[str, Any]]] = {"create": [], "already_here": [], "not_moved": []}
    with cm.read() as s:
        def here(cls: Any, i: str) -> bool:
            return s.get(cls, i) is not None
        for row in data.get("suppliers", []):
            fields = _pick(row, SUPPLIER)
            fields["tier"] = TIERS.get(str(row.get("tier") or "").upper(), "STANDARD")
            if row.get("owner_id"):
                fields["owner"] = _person(data, row["owner_id"])
            _add(out, here(models.Supplier, row["id"]), models.Supplier, row["id"], fields)
        for row in data.get("services", []):
            fields = _pick(row, SERVICE)
            if fields.get("criticality") is not None:
                fields["criticality"] = CRITICALITY.get(str(fields["criticality"]).upper(), "MEDIUM")
            if row.get("owner_id"):
                fields["owner"] = _person(data, row["owner_id"])
            _add(out, here(models.Service, row["id"]), models.Service, row["id"], fields)
            kept = [k for k in ("redundancy_groups", "redundant_supplier_ids", "failover_hours", "failover_failure",
                                "outage_cost_per_hour", "tolerance_hours", "tolerance_probability", "asset_ids")
                    if row.get(k) not in (None, "", [])]
            if kept:
                out["not_moved"].append({"kind": "Service", "id": row["id"], "stays_in_riskmesh": kept})
        for row in data.get("customers", []):
            fields = _pick(row, CUSTOMER)
            if row.get("account_owner_id"):
                fields["account_owner"] = _person(data, row["account_owner_id"])
            _add(out, here(models.Customer, row["id"]), models.Customer, row["id"], fields)
            agreement = _pick(row, AGREEMENT)
            if agreement:
                agreement["customer_id"] = row["id"]
                existing = any(a.customer_id == row["id"] for a in s.query(models.Agreement))
                _add(out, existing, models.Agreement, None, agreement)
            if row.get("own_loss_per_outage_hour") not in (None, 0):
                out["not_moved"].append({"kind": "Customer", "id": row["id"],
                                         "stays_in_riskmesh": ["own_loss_per_outage_hour"]})
    return out


def _add(out: Dict[str, List[Dict[str, Any]]], exists: bool, cls: Any, entity_id: Optional[str],
         fields: Dict[str, Any]) -> None:
    item = {"kind": cls.__name__, "id": entity_id, "name": fields.get("name"), "fields": fields}
    out["already_here" if exists else "create"].append(item)


def apply(cm: ContractMesh, data: Dict[str, Any]) -> Dict[str, Any]:
    """Creates what plan() lists, in one transaction, in an order that keeps references valid."""
    p = plan(cm, data)
    order = {"Supplier": 0, "Service": 1, "Customer": 2, "Agreement": 3}
    kinds = {"Supplier": models.Supplier, "Service": models.Service, "Customer": models.Customer,
             "Agreement": models.Agreement}
    todo = sorted(p["create"], key=lambda x: order[x["kind"]])
    with cm.write("Moved from RiskMesh") as s:
        # subcontractors may name suppliers made later in the same import: set them after all exist
        later: Dict[str, List[str]] = {}
        made: List[Any] = []
        for kind in order:                      # one kind at a time: each refers only to those before it
            for item in (x for x in todo if x["kind"] == kind):
                fields = dict(item["fields"])
                if kind == "Supplier":
                    later[item["id"]] = fields.pop("subcontractor_ids", [])
                obj = kinds[kind](**({"id": item["id"]} if item["id"] else {}))
                cm._apply(obj, fields, cm.PARTY_FIELDS[kinds[kind]])
                s.add(obj)
                made.append(obj)
            s.flush()
        for sid, subs in later.items():
            supplier = s.get(models.Supplier, sid)
            if supplier is not None and subs:
                supplier.subcontractor_ids = subs
        for obj in made:
            cm._check_party(s, obj)
    return {"created": len(todo), "already_here": len(p["already_here"]), "not_moved": p["not_moved"]}
