# Security

## What can go wrong

| Risk | What is done | What is left |
|---|---|---|
| Someone else reads the database file | A new SQLite file, a backup and an export are readable by their owner only | The files are not encrypted: use disk encryption |
| A caller without rights reads or changes | API tokens kept as hashes, with expiry; a role on every route, or it is refused; single sign-on (OpenID Connect) gives people a session of at most 24 hours, with the role from their claims | There are no local users or passwords; someone closed at the identity provider keeps a session until it runs out |
| Tokens or data are read on the network | Calls to other programs need https, except to this computer | `serve` itself speaks http: put a proxy with TLS in front of it before others use it |
| A conclusion is changed afterwards | It cannot be changed, only replaced; every change is in the audit log | Someone with the database file can remove the newest entries of the log unseen: note the head hash from `backup` elsewhere |
| A restored backup makes a revoked token valid | Every token is revoked by a restore | New tokens must be made |
| A damaged or altered backup is restored | It is checked first, and what was there is kept beside the database | |
| Injection | SQLAlchemy with bound values; unknown fields are refused; CSV cells are not run as formulas | |
| Confidential contract text spreads | Documents and evidence are references; nothing is sent anywhere by itself | Requirement texts are in the database, the audit log, exports and backups |

**Deleting a project does not remove it from the audit log.** The log's entries say what was recorded, including
wording, and are chained, so removing one would break the chain. Earlier backups hold the project too. To be rid of the
data altogether, delete the database and its backups; use a database for each customer if that may be needed.

## Against MVSP

An assessment by reading the code, 22 December 2026, against the checklist at
[mvsp.dev](https://mvsp.dev/mvsp.en/) as it was that day (the page gives no version). It covers ContractMesh and
AssuranceMesh, which are built alike. **Neither meets MVSP.** Many of the controls concern the organisation that runs
the program: they are the operator's.

| Control | State | Why |
|---|---|---|
| 1.1 Vulnerability reports | Partly | SECURITY.md says how; private reporting must be turned on in the repository; no safe harbour text |
| 1.2 Customer testing | Operator | The source is open and can be tested by anyone |
| 1.3 Self-assessment | Partly | This one; to be repeated each year |
| 1.4 External testing | No | No penetration test has been made |
| 1.5 Training | Operator | |
| 1.6 Compliance | Operator | |
| 1.7 Incident handling | Operator | |
| 1.8 Data handling | Operator | |
| 2.1 Single sign-on | No | CoreMesh has OpenID Connect; it is not connected |
| 2.2 HTTPS only | No | Needs a proxy, which must also redirect and set HSTS |
| 2.3 Security headers | Yes | CSP, no framing, no caching |
| 2.4 Password policy | Not applicable | There are no passwords |
| 2.5 Security libraries | Yes | SQLAlchemy and FastAPI |
| 2.6 Dependency patching | Partly | Known vulnerabilities are looked up on each push and weekly; only CoreMesh is pinned, by checksum |
| 2.7 Logging | Partly | Changes, exports and refused requests are logged. Successful sign-ins are not, an address is only kept for refusals, and changed wording is in the log |
| 2.8 Encryption | Partly | In transit to other programs; not of the database or backups |
| 3.1 List of data | Yes | Below |
| 3.2 Data flow diagram | Yes | Below |
| 3.3 Vulnerability prevention | Partly | Tests of access and of CSV formulas; no written guideline |
| 3.4 Time to fix | Partly | A reply within a week is promised, not a fix within 90 days |
| 3.5 Build and release | Partly | Version control and CI; no provenance |
| 4.1 Physical access | Operator | |
| 4.2 Logical access | Partly | Roles, expiry and revocation; no MFA |
| 4.3 Sub-processors | Not applicable | Data is sent to nobody but the operator's own RiskMesh |
| 4.4 Backup and recovery | Partly | `backup` and `restore`, tested; storing them elsewhere and rehearsing is the operator's |

### Data

| Data | Where |
|---|---|
| Contract metadata, requirement wording, interpretations | database, audit log, backups, JSON export |
| Compliance conclusions, gaps and weaknesses | the same, and the CSV overview |
| Names of owners, assessors and users | the same |
| Penalties and contract values | database, audit log, backups, JSON export |
| References to evidence (not the documents) | the same |
| API tokens | only as SHA-256 hashes |

```text
 person ── command line ──┐                       ┌─► backup, export (files)
 person, program ─ API ───┴─► ContractMesh ─► database
 RiskMesh ─ reads parties ──►     │  ▲
                                  │  └── reads control status ── AssuranceMesh
                                  └── asks for an analysis (risk ids are kept here) ──► RiskMesh
```
