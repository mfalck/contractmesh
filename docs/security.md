# Security

## What can go wrong

| Risk | What is done | What is left |
|---|---|---|
| Someone else reads the database file | A new SQLite file, a backup and an export are readable by their owner only | The files are not encrypted: use disk encryption |
| A caller without rights reads or changes | API tokens kept as hashes, with expiry; a role on every route, or it is refused; single sign-on (OpenID Connect) gives people a session of at most 24 hours, with the role from their claims | There are no local users or passwords; someone closed at the identity provider keeps a session until it runs out |
| Tokens or data are read on the network | Calls to other programs need https, except to this computer; a proxy with TLS in front of `serve`, set up as in [TLS](#tls-a-proxy-in-front-of-serve) | `serve` itself speaks http, so the proxy is the operator's to run and keep |
| A conclusion is changed afterwards | It cannot be changed, only replaced; every change is in the audit log | Someone with the database file can remove the newest entries of the log unseen: note the head hash from `backup` elsewhere |
| A restored backup makes a revoked token valid | Every token is revoked by a restore | New tokens must be made |
| A damaged or altered backup is restored | It is checked first, and what was there is kept beside the database | |
| Injection | SQLAlchemy with bound values; unknown fields are refused; CSV cells are not run as formulas | |
| A stolen token gives access to every customer | Tokens expire and can be revoked | A token or session has a role, but is not limited to a project: any of them can read every project in the database. See [the rule for a shared server](#on-a-shared-server-a-database-for-each-customer) |
| Confidential contract text spreads | Documents and evidence are references; nothing is sent anywhere by itself | Requirement texts are in the database, the audit log, exports and backups |

**Deleting a project does not remove it from the audit log.** The log's entries say what was recorded, including
wording, and are chained, so removing one would break the chain. Earlier backups hold the project too. To be rid of the
data altogether, delete the database and its backups; use a database for each customer if that may be needed.

## On a shared server: a database for each customer

A token, or a session from single sign-on, can read every project in the database it belongs to. So on a server that
several people or programs share, **each customer has a ContractMesh database of its own, and an AssuranceMesh database
of its own**, each with its own `serve` and tokens. This holds until tokens and sessions can be limited to a project,
which is not built.

- A program that reads for two customers has a token for each.
- Suppliers, services and controls that customers share are then kept once in each database.
- RiskMesh reads from one address for each program, so it also needs data of its own for each customer. One RiskMesh
  over all customers needs access to all of them, which is what this rule avoids.
- Only those who run the server have access to the database files: the desktop program and the command line open the
  database directly, without a token.

One person on their own computer can keep every customer in one database.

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
| 2.1 Single sign-on | Yes | OpenID Connect through `coremesh.sso`; not yet tried against a real identity provider |
| 2.2 HTTPS only | Operator | A proxy that redirects and sets HSTS, as in [TLS](#tls-a-proxy-in-front-of-serve) |
| 2.3 Security headers | Yes | CSP, no framing, no caching |
| 2.4 Password policy | Not applicable | There are no passwords |
| 2.5 Security libraries | Yes | SQLAlchemy and FastAPI |
| 2.6 Dependency patching | Partly | Known vulnerabilities are looked up on each push and weekly; only CoreMesh is pinned, by checksum |
| 2.7 Logging | Partly | Changes, exports, refused requests and sign-ins are logged, the last two with the caller's address. A sign-in with an API token is its first use from an address in a day (or since `serve` started), not every request. Changed wording is in the log |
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

## TLS: a proxy in front of `serve`

`serve` speaks plain http on `127.0.0.1:8100`. Before anyone else uses it, put a proxy with TLS in front, on the
same computer, and keep `serve` on `127.0.0.1` so that nothing reaches it but the proxy.

**Why a proxy, not TLS in `serve`.** It is the simpler to keep: there is no code in ContractMesh for it, the
proxy renews its certificate by itself, sends plain http over to https, and sets HSTS. TLS in `serve` would do
none of the three: a new certificate would mean a restart, and a second listener would be needed for the
redirect. The same proxy can serve AssuranceMesh (`127.0.0.1:8200`) under a name of its own.

With [Caddy](https://caddyserver.com) (one program, also on Windows), a `Caddyfile`:

```text
contractmesh.example.org {
    reverse_proxy 127.0.0.1:8100
    header Strict-Transport-Security "max-age=31536000"
}
```

- Caddy gets a certificate for a public name by itself. For a name only inside the organisation, give it the
  organisation's certificate (`tls cert.pem key.pem` in the block), or `tls internal` and trust Caddy's root on
  the clients.
- Single sign-on: register `https://contractmesh.example.org/api/v1/auth/oidc/callback` at the identity provider
  and set it as `CONTRACTMESH_OIDC_REDIRECT_URI`. The login cookie is then only sent over https.
- The caller's address in the audit log: uvicorn takes it from the proxy's `X-Forwarded-For` when the proxy is on
  `127.0.0.1`. A proxy on another computer must be named in `FORWARDED_ALLOW_IPS`, or every entry has the proxy's
  address.
- Other programs, such as RiskMesh, then call `https://contractmesh.example.org`.
- Check it: `curl -I http://contractmesh.example.org/health` answers with a redirect, and
  `curl -I https://contractmesh.example.org/health` with `Strict-Transport-Security`.
