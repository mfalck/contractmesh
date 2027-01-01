# Changelog

## Unreleased

### Security

- A database password is hidden in more cases when an address is shown (CoreMesh 0.2.2).
- Calls to the other programs on this computer never go through a proxy that is set for the network.
- A cell in the Excel import can have at most 100 numbers or limits.
- The rule for a shared server is written down: a database for each customer, as a token is not limited to a project
  ([docs/security.md](docs/security.md#on-a-shared-server-a-database-for-each-customer)).

### Corrected

- A text in a CSV file cannot become a formula in a spreadsheet that separates with `;`, as Danish Excel does (CoreMesh
  0.2.1).
- A requirement is flagged when one it depends on or refines gets a new wording, and when the document it comes from gets a
  new version. *Needs attention* lists the requirements that are still from an earlier version.
- What a control's conclusion rests on is read from AssuranceMesh: a failed test, evidence that is not reviewed, not
  sufficient or expired, a place not assessed, and a period without proof. New weaknesses flag the requirements.
- Two different end dates, on a supplier and in its contract, are pointed out. RiskMesh reads the one in the contract
  (`contracts_until` on a supplier, `contract` on an agreement).
- The list of requirements has the day it was made, the day of the conclusion, a newer version of the source and what the
  controls lack.

- A new high or critical finding on a control flags the requirements that rest on it, also when another finding was closed
  so that the number is the same, and so does one that became more severe. *Needs attention* names the open high and
  critical findings. An AssuranceMesh from before it named them is compared by how many there are.
- A supplier's or customer's LEI is checked when it is recorded: RiskMesh refuses a wrong one, and then read nothing. A
  supplier with details of an exit plan has an exit plan, its last test is not in the future, and its contract does not
  end before it starts.
- `verify-audit`, and the check of a backup, also compare the records with the log, so that one changed, added or removed
  in the database itself shows. Of a project that was deleted whole, the log says how many records went with it, not which.

### Added

- **CSV files that open in columns in a Danish Excel**, separated with `;` and with `1234,5` (CoreMesh 0.2.3): `export
  --danish-excel` on the command line, `?danish_excel=true` in the API. Without it the files are as before.
- **Links from Excel:** a column with the customer's requirements that a subcontractor's requirement fulfils, so that two
  contracts can be compared as soon as they are imported.
- **Limits from Excel:** the import reads a column with limits as figures (*Notice: at most 4 hours*), in English and Danish.
- **Subcontractors:** what the customers require against what each subcontractor has promised. A requirement has its
  limits as figures (*notice of an incident: at most 4 hours*), and the program compares them with those in the contract with
  the subcontractor: looser, the same, with margin, or not possible to say. It also says what is not passed on to a
  subcontractor it concerns, until someone says why it need not be, and when their contract ends before the customer's. On the
  new *Subcontractors* page, in *Needs attention*, with `contractmesh subcontractors <project>`, and over the API
  (`GET /projects/{project}/subcontractors`). The database becomes schema version 5.
- Suppliers with their exit plans, services, customers and agreements are kept in the desktop program, on the page
  *Suppliers and customers*. Before, they could only be recorded over the API or moved from RiskMesh.
- An activity says who did it, and someone else must verify it: the name that did it is refused, and with a login the
  account that marked it done. **Applications that verify activities over the API must name someone else in `verified_by`
  than who did it** (`done_by` with the state; the owner, when it is not given). Each verification is kept with the version
  it was of (`GET /activities/{id}/verifications`), and `version` with a verification refuses one that has changed since it
  was read. When what is to be done or for which gaps changes, a done activity goes back to being worked on; other
  evidence needs a new verification. The database becomes schema version 4.
- *Needs attention* also shows the gaps and activities that are due soon.
- A requirement can be mapped to a control objective in AssuranceMesh, as to a control. It then shows the target, the last
  measurement, who is responsible and the conclusion made there. A compliance conclusion can rest on that conclusion.
  `sync` flags what rests on an objective when its conclusion, target or controls changed, or it was measured off the target
  since. It needs an AssuranceMesh with control objectives; with an earlier one the controls are read as before.
- Every review of evidence is kept, with who made it, when, and what it looked at; before, a new review replaced the
  last. A reference that was registered wrongly can be corrected with a reason. What it was is kept, and a review of
  something else than what is now registered is marked until someone reviews it again. On the new *Evidence* page, and
  over the API (`POST /evidence/{id}/correct`, `GET /evidence/{id}/history`). The database becomes schema version 3.
- The desktop program records what was only recorded over the API: a contract's documents and their versions
  (*Add document…*, *New document version…* on Contracts), links from a gap or requirement to a risk in RiskMesh
  (*Link to a risk…*), and analysis requests, sent to RiskMesh and answered, on the new *Risk analysis* page. A risk is
  chosen by its name from RiskMesh's list; when RiskMesh is not set up or does not answer, the form says what to do
  and offers the risks already linked here. The RiskMesh adapter reads that list from `GET /api/risks`.
- Sign-ins are in the audit log as `SIGN_IN`, with the caller's address: each sign-in with the identity provider,
  and the first use of an API token or session from an address in a day (or since `serve` started).
- `docs/security.md` says how to put a proxy with TLS in front of `serve`, and why that rather than TLS in `serve`.

### Changed

- uvicorn must be at least 0.54.0, psycopg 3.3.11 and PySide6 6.12.1. Older ones were accepted, but not tested.
  Install again after updating (`pip install -e`).
- The desktop program opens on *Needs attention*.

- The desktop program starts in English until another language is chosen, as RiskMesh does; before, it followed the
  computer's language. A language that was chosen is kept.
- Single sign-on is CoreMesh 0.2's `coremesh.sso` instead of ContractMesh's own copy; settings, routes and session
  tokens are as before. CoreMesh is now `coremesh[sql,http,oidc,sso]` 0.2.0.

- The desktop program records contracts, gaps, milestones and activities, maps a requirement to a control and ends
  the mapping, and keeps a project's holidays. A control is chosen by its number and title from AssuranceMesh's list,
  and that is kept as its name; when AssuranceMesh is not set up or does not answer, the form says what to do. Gaps are moved on and closed with evidence, and activities are verified
  with evidence, by the same rules as over the API. *Needs attention* also opens gaps, activities and milestones.
- A conclusion in the desktop program can rest on what AssuranceMesh has concluded about the mapped controls, also the
  first time; before, only on what the last conclusion rested on. The form says what has happened to a control since, and
  which have no conclusion yet. A tick (`mappings_hold` over the API) confirms the mappings that were marked for review;
  before, the requirement stayed marked after it was assessed again.
- The desktop program shows and makes links between requirements, such as from a customer's requirement to what a
  subcontractor has promised, with the wording of both. The same link cannot be made twice.
- *Needs attention* says which requirements a control is mapped to, and opens the first of them.
- Why something must be looked at again is said in Danish in the desktop program.
- A title in a list can be read also when the window is narrow or the owners' names are long.

- An analysis request tells RiskMesh which request it is and the control status it was based on; RiskMesh 1.1
  records both with the run. An older RiskMesh, which refuses the field, is asked without it.
- Single sign-on with OpenID Connect (`CONTRACTMESH_OIDC_*`), with the identity provider RiskMesh and
  AssuranceMesh use: a person is `issuer|subject` in the audit log, gets the role their claims map to, and a
  session token (`cms_`) of 8 hours. Someone the map gives no role is refused, and the refusal is logged.

- The database has a schema version, and a new version migrates an older database when it opens it: in one
  transaction, after a copy of a SQLite file is kept beside it. A database from a newer ContractMesh is refused, and one
  lacking a column that no migration adds is refused with the column's name (`migrations.py`).
- The tests that use a database run on PostgreSQL too when `CONTRACTMESH_TEST_POSTGRES` is set, and CI runs them
  against PostgreSQL 16.

### Changed

- Where evidence and a contract document version are kept (`reference`, `location`) can be longer than 500
  characters, as a SharePoint link often is. Schema version 2 widens the columns on PostgreSQL.

### Fixed

- A text longer than its column, such as a project name over 200 characters, is refused naming the field. Before,
  SQLite kept it and PostgreSQL refused it with the driver's message.
- On PostgreSQL times were kept in the server's time zone and read back as UTC; every connection now uses UTC.
- The test that every API route names its role checked no route with FastAPI 0.165, which keeps included
  routers nested; it now finds them, and fails if it finds fewer than 40.

### Security

- CoreMesh is installed by address and checksum, not by its name, which anyone could take on PyPI.

### Added

- Projects, contracts, contract documents and their versions; suppliers, services, customers and
  agreements (moved here from RiskMesh, which reads them over the API).
- Requirements of six kinds, in a hierarchy, with versions, source references, interpretations,
  questions and their answers, applicability decisions and relationships.
- Mappings to AssuranceMesh controls, with coverage and rationale, replaced rather than changed.
- Compliance assessments of a requirement's version, resting on named evidence or control assessments.
- Evidence references with a review state and expiry; gaps of five kinds with closure criteria;
  milestones and activities with implementation and verification apart; deadlines in calendar or
  working days from the commencement date.
- Risk links and analysis requests to RiskMesh through an adapter, with a mock.
- A desktop program (`contractmesh gui`, the `gui` extra) in Danish and English: the requirements with their history and
  a person's decisions and conclusions, what needs attention, and requirements from a workbook with the same preview.
- Requirements from an Excel workbook (`requirement import`): English and Danish headers, a preview of every row before
  anything is stored, and a later edition of the workbook as new versions of what changed.
- `sync`: reads the controls from AssuranceMesh and flags the mappings and conclusions that rest on one that changed.
- Backup and restore of a SQLite database; a project exported whole as JSON, or deleted by an administrator.
- On the dashboard: milestones, missing and weak evidence, overdue reviews, controls to review and risks to reassess, with
  filters and the address of each record.
- An analysis request keeps the control status it was prepared with.
- A dashboard, a CSV status overview, an API (`/api/v1`) with tokens and roles, and a command line.
- An audit log with a hash chain (CoreMesh), with the caller, the user acted for and the correlation id.
