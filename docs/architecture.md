# ContractMesh: architecture

How the three programs divide the work, and the rules between them, is in CoreMesh's
[architecture](https://github.com/mfalck/coremesh/blob/main/docs/architecture.md). This is ContractMesh's own part.

## Overview

One Python process, one database. SQLite for one person, PostgreSQL for a server.

```text
 desktop (gui/) ─┐
 command line ───┤
                 ├─► service.py ─► models.py / db.py ─► database (with the audit log)
 API (api.py) ───┘       │
                         ├─ deadlines.py      dates from the commencement date
                         ├─ terms.py, subcontractors.py   limits as figures, ours against each subcontractor's
                         ├─ import_requirements.py, xlsx.py   a workbook's rows, checked before they are stored
                         ├─ assurance.py      what changed in a control's status
                         ├─ project_data.py   a project exported whole, or deleted
                         ├─ backup.py         a checked copy, and putting it back
                         └─ adapters.py ─► AssuranceMesh, RiskMesh (HTTP, or a mock)
```

Every rule is in `service.py`, so the desktop program, the command line and the API cannot differ.
Only `adapters.py` speaks to other programs, and nothing reads their databases.

### Decisions

| Decision | Why |
|---|---|
| Control assurance is a program of its own, AssuranceMesh | The first specification kept it as a module in ContractMesh 0.1. It was decided afterwards to have three programs that call each other's APIs. |
| What was assessed is added, never changed | A conclusion must show what it was based on. The database session refuses the change, not only the service. |
| Nothing is concluded automatically | A changed control flags what rests on it. A person concludes again. |
| A requirement's limits are written as figures by a person, on the requirement or in a column of its own in Excel, not read from the wording | A figure read wrongly would hide the very difference it is there to show. |
| Controls are read on request, not pushed | No program has to be reachable from the others. |
| All statuses are read each time | A review becomes overdue without any record changing, so "changed since" would miss it. |
| Workbooks are read by the command line and the desktop program, not over the API | The file is on the user's own computer, and the API need not take files from others. |
| The desktop program calls the service directly, as the command line does | It is for one person on their own computer. PySide6 is optional: servers do not need it. |
| Texts are translated where they are written (`tr`), not by walking the windows | What the user wrote is then never translated. |

## Who is responsible for what

| Information | ContractMesh | AssuranceMesh | RiskMesh |
|---|---|---|---|
| Projects, contracts, documents, requirements | owns | | |
| Suppliers, customers, services, agreements | owns | refers to | copies |
| Applicability, mappings, compliance conclusions | owns | | |
| Gaps, activities, milestones | owns | | |
| Control objectives, their targets, measurements and conclusions | refers to; keeps the last status read | owns | |
| Controls, implementations, tests, assessments, findings | refers to; keeps the last status read | owns | copies |
| Assurance reports | refers to | owns | copies |
| Evidence for a compliance conclusion | owns the reference | | |
| Evidence for a control | | owns the reference | |
| Risks, estimates, calculations, risk acceptance | refers to; keeps the answers it was given | | owns |

## Domain model

```text
Project ─┬─ Contract ─── ContractDocument ─── ContractDocumentVersion
         ├─ Requirement ─┬─ RequirementVersion ──► ContractDocumentVersion (its source)
         │   (hierarchy, ├─ RequirementNote          interpretation, or question and answer
         │    links)     ├─ Applicability            decision, with justification
         │               ├─ Mapping ···············► control, implementation or objective (AssuranceMesh)
         │               └─ ComplianceAssessment ··► Evidence, control assessments (AssuranceMesh)
         ├─ Gap ─┬─ RiskLink ······················► risk (RiskMesh)
         │       └─ Activity ─► Milestone
         ├─ Evidence ─┬─ EvidenceReview              may also be shared between projects
         │            └─ EvidenceCorrection
         └─ AnalysisRequest ·······················► run (RiskMesh), with its answer as it came

Supplier, Customer, Service, Agreement               shared by all projects
ControlSnapshot                                      what AssuranceMesh last said, and when
```

A dotted line is a reference to another program: `{app, type, id, label}`.

## Database design

- Every table has a UUID as text for its key, so a record can be referred to from elsewhere.
- `requirement_versions`, `applicability`, `mappings`, `compliance_assessments`, `evidence_reviews` and
  `evidence_corrections` only grow. A mapping may be
  marked as ended, and a mapping or conclusion as needing review; nothing else about them can change. The newest row
  is the current one.
- Lists of ids and references to other programs are JSON columns. The service checks that ids of our own exist.
  The database does not.
- `audit_log` is written in the same transaction as the change, and each entry holds the hash of the one before.
- `control_snapshots` is a copy, so it is not audited. The flags it leads to are.
- A new version adds missing tables when it opens a database, and runs the numbered steps in `migrations.py` that the
  database's schema version (in `contractmesh_meta`) has not had: a new column with a value for the rows there, a
  changed column. A database lacking a column that no step adds is refused, naming it. Own steps rather than Alembic:
  a few lines each, for one developer and a change now and then; see the module.
- A text longer than its column is refused before it is written, naming the field, on SQLite as on PostgreSQL.
- On PostgreSQL every connection uses UTC, so a time is kept as UTC whatever the server's own zone.

## Reading from AssuranceMesh

`contractmesh sync` (or `POST /api/v1/controls/sync`) reads `GET /api/v1/controls/status`, compares each control or
implementation that something here refers to with what was last read, and flags mappings and current conclusions when
one of these changed: a conclusion, the control's state or description, an implementation, the number of open findings,
a test that failed after the assessment, or a review that became overdue. A new assessment with the same conclusion
flags nothing.

Control objectives are read the same way, from `GET /api/v1/objectives/status`. What rests on one is flagged when its
conclusion, target, state or controls changed, when it was measured off the target after the conclusion, when its review
became overdue, or when the conclusion on one of its controls changed. An AssuranceMesh from before it had objectives
answers 404, and then only the controls are read.

- **First reading.** There is nothing to compare with, so what was recorded before the control's last change is
  flagged.
- **AssuranceMesh is down.** Nothing changes. The dashboard shows when the controls were last read.
- **A control is gone, or was never there.** It is listed. An answer without any controls at all, after earlier ones,
  is refused as the wrong AssuranceMesh.

It runs when asked. Schedule `contractmesh sync` with the operating system to have it daily.

## Asking RiskMesh

Verified against RiskMesh's code: `POST /api/simulations`, `GET /api/runs/{id}` and `GET /api/risks/{id}`.

1. A request is prepared with a question, the risks and the gaps. The last known status of the controls behind them is
   kept with it.
2. It is sent when asked. If RiskMesh is down, the request is kept as failed with the reason and can be sent again.
3. The answer is kept as it came: figures, method, version and run.

The control status is sent with the request (`request` in `POST /api/simulations`, RiskMesh 1.1 and later), and
RiskMesh records it in its audit log with the run, as ContractMesh's statement. It never calculates with it: it reads
the controls from AssuranceMesh itself, and calculates with what it had read at that time. The two can differ if one
was read later; both are on record. An older RiskMesh refuses the field, and is then asked without it.
Another analysis engine can be added as another adapter with `submit` and `result`.
