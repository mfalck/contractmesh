# ContractMesh

What are we contractually required to do, which controls support it, what shows that they work, and
what is missing? ContractMesh keeps a contract's requirements, their interpretation and applicability,
the mapping to controls, compliance conclusions with their evidence, gaps, remediation activities and
deadlines.

It is one of three programs that call each other over their APIs, with a shared library:

| Program | Owns |
|---|---|
| **ContractMesh** | contracts, requirements, compliance, gaps, activities, suppliers, services, customers |
| [AssuranceMesh](https://github.com/mfalck/assurancemesh) | controls, their implementations, tests, assessments, findings and assurance reports |
| [RiskMesh](https://github.com/mfalck/riskmesh) | risks, a control's effect on them, and the calculations |
| [CoreMesh](https://github.com/mfalck/coremesh) (library) | audit chain, API tokens and roles, HTTP guards, correlation ids |

ContractMesh works on its own. When RiskMesh or AssuranceMesh is not there, what it has from them is
shown as it was, and a request for analysis is kept until it can be sent. What is built is in
[docs/status.md](docs/status.md), and what comes next in [the shared roadmap](https://github.com/mfalck/coremesh/blob/main/ROADMAP.md). How to run them together:
[CoreMesh's guide](https://github.com/mfalck/coremesh/blob/main/docs/running-together.md).

## What it will not do for you

- **Compliance is never inferred.** A mapping to a control says how far the control should cover a
  requirement; it concludes nothing. A conclusion is a person's, with its rationale, and `COMPLIANT`
  must name the evidence or control assessments it rests on.
- **What was assessed stays as it was.** A requirement's new wording is a new version; the assessments
  of the earlier one are kept and flagged for review. Assessments, applicability decisions and mappings
  cannot be changed or deleted afterwards, only replaced.
- **A gap is not a risk, and a done activity does not close a gap.** A gap is linked to a risk in
  RiskMesh when that is justified. It is closed against its closure criteria, with evidence.
  Implemented and verified are separate states, for gaps and activities alike.
- **No scores.** The dashboard counts and lists; it makes no number out of gaps.
- **No documents.** Evidence is a reference to where the approved copy is kept.

## Install and start

```powershell
py -m pip install -e ".[dev]"
py -m contractmesh.cli project add OUT-1 "Outsourcing" --commencement 2026-01-05
py -m contractmesh.cli requirement add OUT-1 SEC-4.2 "Daily backup" --text "The supplier backs up customer data daily." --source "Appendix 7, 4.2" --days 30 --working-days
py -m contractmesh.cli dashboard OUT-1
py -m contractmesh.cli export OUT-1 --out status.csv          # add --danish-excel for a Danish Excel
```

The database is `contractmesh.db` in the current folder, readable only by you; set `CONTRACTMESH_DB` for
another file, or a PostgreSQL address (`postgresql+psycopg://...`, with the `postgres` extra).

A new version brings a database from an earlier one up to date when it opens it, in one transaction. A SQLite file is
copied first, beside it (`contractmesh.db.before-schema-2-...`); back up PostgreSQL with `pg_dump` before you upgrade.
A database from a newer ContractMesh is refused, not changed.

### The desktop program

```powershell
py -m pip install -e ".[gui]"
py -m contractmesh.cli gui
```

The first line is run once, in this folder. The program is in English, or in Danish when you choose it at the bottom
left (or `--language da`), and opens the same database as the command line; its address is shown at the bottom left.

- **Requirements:** search and filter, read the wording with its history, and record whether it applies, your conclusion,
  notes and questions, and a new wording. A conclusion that something is met must rest on evidence you tick.
- **Suppliers and customers:** suppliers with their contract dates, next review, subcontractors and exit plan (where to,
  how long, what it costs, when it was tested), services, customers, and what is agreed with a customer. They are the same
  in every project. One that is still used cannot be deleted.
- **Subcontractors:** per subcontractor, which requirements are passed on to it, and whether its limits are enough for ours.
  Write a requirement's limits as figures under *Edit…*, and link it to the subcontractor's (*Link to a requirement…*).
  Limits are compared when they have the same name, and the answer is certain: 1 month against 30 days is not. A
  requirement concerns the suppliers it names, or else those that its services use. One that is linked but has no
  figures is not compared: read both. When a wording changes, its figures are not trusted until someone has saved them
  again.
- **Contracts:** the project's contracts, with the customer or supplier, the status and the dates. *Add document…*
  records the main contract, an appendix or an amendment, and *New document version…* a version of it: its name, when
  it was issued, where it is kept and its SHA-256 checksum.
- **Gaps:** what is missing, against which requirement or control, its target date and closure criteria. A gap is moved on
  and closed with the evidence that the criteria are met. On the Requirements page, *Map to a control…* links a
  requirement to a control or an implementation chosen by its number and title from AssuranceMesh (set
  `CONTRACTMESH_ASSURANCEMESH_URL`; without it only the controls already used here are offered, and the form says so),
  A requirement can also be mapped to one of AssuranceMesh's control objectives: it then shows the target, the last
  measurement, who is responsible and the conclusion made there, as last read. *End a mapping…* ends one with a reason, and *New gap…* opens a gap for the requirement. *Link to a risk…*, on a gap
  or a requirement, says that it may give rise to a risk in RiskMesh, chosen by its name from RiskMesh's list (set
  `CONTRACTMESH_RISKMESH_URL`; without it, or when RiskMesh does not answer, only the risks already linked here are
  offered, and the form says so).
- **Evidence:** where the documents are kept, and every review of them, with who made it, when, and what it looked at.
  *Correct…* is for a reference that was registered wrongly: what it was is kept too, and a review of something else
  than what is now registered is marked, until someone reviews it again.
- **Plan:** milestones, and the activities that close the gaps, with dates or days after the commencement date. An
  activity is marked done, and then verified with evidence by someone else than the one who did it. What was verified is
  kept, version by version; other wording or gaps mean that it must be done and verified again, other evidence that it
  must be verified again. With a login, the account that marked it done is refused too; without one it rests on the names
  people type.
- **Needs attention:** deadlines, and what must be looked at again. Double-click a requirement, gap or activity to open
  it, or evidence to review it.
- **From Excel:** choose a workbook, see what each row becomes, and store it. Columns that are not recognised are chosen
  by hand.
- **Risk analysis:** *New analysis request…* asks RiskMesh about risks chosen by name and the gaps behind them; the
  request is kept until *Send to RiskMesh*, and stays kept, to send again, when RiskMesh is not there. *Fetch the
  answer* keeps RiskMesh's figures as they came, with the run and version.

A project's holidays, which working days skip, are set with *Edit…* under the project.

### Requirements from Excel

```powershell
py -m contractmesh.cli requirement import OUT-1 D:\krav.xlsx --source "Appendix 7, version 1.2"
py -m contractmesh.cli requirement import OUT-1 D:\krav.xlsx --source "Appendix 7, version 1.2" --apply
```

The first command writes nothing: it says which columns were read and which were not, and what each row would become. The
second stores the new requirements, all or none.

- **What it needs:** a row per requirement, with its number and its wording. Title, source, section, parent, category,
  priority, owner, function, deadline, limits, what it fulfils and notes are read when they are there. English and Danish headers are recognised;
  name others by hand: `--column "text=Our wording"`.
- **Not guessed:** "30 days after commencement" is a deadline, and "as agreed" is not: it is kept in the notes, and the
  row is marked. `03/04/2026` can be two dates and is not read.
- **Limits as figures:** a column *Limits* or *Frister og niveauer*, with a limit to a line, or `;` between them:
  `Notice of an incident: at most 4 hours`, `Oppetid: mindst 99,9 %`. Use the same name in the subcontractor's
  requirements, or they are not compared. The unit is minutes, hours, days, working days, weeks, months, years or %. If
  one of a row's limits is unclear, none of them is read, and the row is marked. *Latest 60 days* is unclear: it can
  mean 60 days before or after. When the wording changes and the limits do not, someone must save them again on the
  requirement before they are compared.
- **What a subcontractor's requirement fulfils:** a column *Fulfils* or *Opfylder krav* with the customer's numbers, such
  as `6.1, 6.2`. Import the customer's requirements first, then the subcontractor's with its contract chosen
  (`--contract U-1`), and *Subcontractors* compares them at once. A link is only added, never removed. A number that is not
  here, or that Excel may have changed (6.10 to 6.1), is not linked, and the row is marked.
- **Numbers:** format the number column as text in Excel. As a number, 4.10 is read as 4.1, and Excel can make 4.2 a date.
- **A new edition of the workbook** shows what changed. `--apply --update --reason "Version 1.3"` stores it: a new wording
  is a new version, and what was assessed on the earlier one is flagged for review. An empty cell changes nothing, and a
  requirement that is no longer in the workbook stays.
- **Rows that cannot be used** stop the import, unless `--skip-errors` leaves them out.

Nothing is concluded: applicability and compliance start as not assessed. The workbook is not kept; the audit log has its
name and SHA-256.

### The API

```powershell
py -m contractmesh.cli token create riskmesh --role viewer      # for RiskMesh, shown once
py -m contractmesh.cli token create me --role admin
py -m contractmesh.cli serve                                    # http://127.0.0.1:8100/api/v1
```

Callers send `Authorization: Bearer cm_...`. Roles: **viewer** reads, **editor** also changes, **admin**
also reads the audit log and manages tokens. A route that does not say which role it needs is refused
(a test checks there is none). `serve --no-login` is for one person on this computer and is refused for
any other host.

People can sign in with the identity provider RiskMesh uses (OpenID Connect, e.g. Entra ID or Keycloak), so
that they are the same `issuer|subject` in every Mesh application. Set `CONTRACTMESH_OIDC_ISSUER`,
`_CLIENT_ID`, `_REDIRECT_URI` (`.../api/v1/auth/oidc/callback`) and `_ROLE_MAP` (e.g.
`ContractMesh.Editors=editor,ContractMesh.Readers=viewer`); see `src/contractmesh/sso.py` for the rest.
`/api/v1/auth/oidc/login` sends the browser to the provider, and the callback answers with a session token
(`cms_...`, shown once) that lasts 8 hours. ContractMesh keeps no users: the role comes from the claims at each
sign-in, and someone the map gives no role is refused (and the refusal logged), unless
`CONTRACTMESH_OIDC_DEFAULT_ROLE` is set. `POST /api/v1/auth/logout` ends a session.

Another application can name the user it acts for in `X-On-Behalf-Of`, and a reason in
`X-Change-Reason`; the audit log keeps both, with the caller and the `X-Correlation-ID` (made if not
given, and sent back).

### AssuranceMesh

```powershell
$env:CONTRACTMESH_ASSURANCEMESH_URL = "https://assurancemesh.example"
$env:CONTRACTMESH_ASSURANCEMESH_TOKEN = "<an AssuranceMesh API token with the role viewer>"
py -m contractmesh.cli sync
```

`sync` reads the status of the controls and control objectives, and flags the mappings and conclusions that rest on one
that changed. It changes
no conclusion. Run it regularly, e.g. daily with the Task Scheduler: between two runs, a control that failed is not seen
here. The dashboard shows when the controls were last read.

### RiskMesh

```powershell
$env:CONTRACTMESH_RISKMESH_URL = "https://riskmesh.example"
$env:CONTRACTMESH_RISKMESH_TOKEN = "<a RiskMesh API token with the role viewer>"
```

An analysis request is prepared in ContractMesh, sent to RiskMesh, and its answer kept as it was: the
run, its method and version, and the figures of the risks asked about. RiskMesh calculates; ContractMesh
does not. With RiskMesh as it is today, a request runs RiskMesh's residual analysis
(`POST /api/simulations`) and reads the run back (`GET /api/runs/{id}`).

RiskMesh reads the suppliers, services, customers and agreements from ContractMesh (`riskmesh sync`, with a token of
role viewer), and then refuses changes to them there. They are recorded here: on the page *Suppliers and customers* in
the desktop program, or over the API.

## A project's data

```powershell
py -m contractmesh.cli project export OUT-1 --out out-1.json
py -m contractmesh.cli project archive OUT-1
py -m contractmesh.cli project delete OUT-1 --confirm OUT-1 --reason "The contract ended"
```

The export has every record with its history. Deleting cannot be undone, except from a backup, and **the audit log still
holds what was recorded**: see [docs/security.md](docs/security.md).

## Relative deadlines

A requirement or activity can be due a number of calendar or working days after the project's
commencement date. Working days skip weekends and the project's `holidays`. While the commencement date
is not known, such a deadline has no date and the dashboard lists it.

## Backup and restore

```powershell
py -m contractmesh.cli backup D:\backup\contractmesh-2026-12-22.db
py -m contractmesh.cli restore D:\backup\contractmesh-2026-12-22.db --replace
```

A backup can be made while the program runs. It is checked, and never replaces a file. A restore checks it again, keeps
the database that was there beside the new one, and revokes every API token: one revoked since the backup would otherwise
be valid again. Backups are not encrypted. For PostgreSQL, use `pg_dump` and `pg_restore`.

## Tests

```powershell
$env:PYTHONPATH = "src"; py -m pytest -q
```

Every test that uses a database runs on SQLite, and on PostgreSQL too when `CONTRACTMESH_TEST_POSTGRES` is an address
such as `postgresql+psycopg://contractmesh:pw@localhost:5432/contractmesh_test` (needs the `postgres` extra). That
database is emptied before each test. CI runs them against PostgreSQL 16.

## Security

- Every change, and every refused request and export, is in an audit log whose entries are chained by
  hash (`contractmesh verify-audit`), written in the same transaction as the change. The command also
  compares every record with what the log says it should be. Someone who can write in the database could
  write a new log too, so keep the newest hash somewhere else.
- API tokens are kept as SHA-256 hashes, expire (90 days by default) and can be revoked. Sessions from single
  sign-on are kept the same way and last 8 hours (at most 24); a restore ends them all.
- A CSV cell that starts with `=`, `+`, `-` or `@` is written with a `'` before it, so a spreadsheet does
  not run it as a formula.
- The HTTP guards are CoreMesh's: security headers, a body limit, and without login, the host check
  against DNS rebinding.

See [docs/security.md](docs/security.md) for what is not covered, with an assessment against MVSP, and
[SECURITY.md](SECURITY.md) to report a vulnerability. The design is in [docs/architecture.md](docs/architecture.md), and
what is and is not implemented in [docs/status.md](docs/status.md).

## Moving from RiskMesh

`contractmesh import-riskmesh <export.json>` shows which suppliers, services, customers and agreements a
RiskMesh export would add, and what stays in RiskMesh (redundancy, failover, outage cost, impact tolerance);
`--apply` adds them with RiskMesh's ids. Try it on a copy of the database first. See CoreMesh's
`docs/architecture.md`, section 6.1, for the whole move.

## Licence

Apache-2.0.
