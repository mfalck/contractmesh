"""
The command line. It works on the database directly, as the person who can open the file; the API is for
other applications and for more than one person.

Settings come from the environment:
  CONTRACTMESH_DB              the database (default: contractmesh.db here); a SQLAlchemy address for PostgreSQL
  CONTRACTMESH_RISKMESH_URL    RiskMesh's address, e.g. https://riskmesh.example
  CONTRACTMESH_RISKMESH_TOKEN  a RiskMesh API token for ContractMesh (role viewer)
  CONTRACTMESH_ASSURANCEMESH_URL    AssuranceMesh's address
  CONTRACTMESH_ASSURANCEMESH_TOKEN  an AssuranceMesh API token for ContractMesh (role viewer)
  CONTRACTMESH_OIDC_...        single sign-on for `serve`, see contractmesh/sso.py
"""

import argparse
import getpass
import io
import json
import os
import sys
from typing import Any, List, Optional

from coremesh.errors import DomainError
from coremesh.files import read_at_most, write_private
from coremesh.http.host_check import is_local
from coremesh.urls import without_password

from . import __version__, adapters, db, models, subcontractors, terms
from .api import as_dict, create_app, csv_text
from .service import ContractMesh


def database_url() -> str:
    url = os.environ.get("CONTRACTMESH_DB", "contractmesh.db")
    return url if "://" in url else f"sqlite:///{url}"


def open_service(user: Optional[str] = None) -> ContractMesh:
    return ContractMesh(db.open_database(database_url()), actor=user or _login_name())


def sso_settings() -> Any:
    """Single sign-on from the environment, or None. A setting that cannot be used stops the program."""
    from .service import ROLES
    from .sso import from_environment
    return from_environment(os.environ, ROLES)


def riskmesh_adapter() -> Any:
    url = os.environ.get("CONTRACTMESH_RISKMESH_URL")
    if not url:
        return None
    return adapters.RiskMeshHttp(url, os.environ.get("CONTRACTMESH_RISKMESH_TOKEN"))


def assurancemesh_adapter() -> Any:
    url = os.environ.get("CONTRACTMESH_ASSURANCEMESH_URL")
    if not url:
        return None
    return adapters.AssuranceMeshHttp(url, os.environ.get("CONTRACTMESH_ASSURANCEMESH_TOKEN"))


def _login_name() -> str:
    try:
        return getpass.getuser()[:100]
    except Exception:  # no login name (a service account without one)
        return "local"


def _print(value: Any) -> None:
    print(json.dumps(as_dict(value), indent=2, ensure_ascii=False, default=str))


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="contractmesh", description=__doc__.split("\n\n")[0].strip())
    p.add_argument("--version", action="version", version=f"ContractMesh {__version__}")
    p.add_argument("--user", help="who makes the changes, for the audit log (default: your login name)")
    sub = p.add_subparsers(dest="command", required=True)

    sub.add_parser("info", help="where the database is, and the other programs")

    gui = sub.add_parser("gui", help="the desktop program (needs the gui extra)")
    gui.add_argument("--language", choices=("da", "en"), help="default: the one chosen last, or English")

    serve = sub.add_parser("serve", help="run the API")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8100)
    serve.add_argument("--no-login", action="store_true",
                       help="no tokens: one person on this computer (refused for another host)")
    serve.add_argument("--docs", action="store_true", help="serve /docs")

    tokens = sub.add_parser("token", help="API tokens for other applications and people").add_subparsers(
        dest="token_command", required=True)
    t = tokens.add_parser("create")
    t.add_argument("name")
    t.add_argument("--role", choices=("viewer", "editor", "admin"), default="viewer")
    t.add_argument("--days", type=int, default=90)
    tokens.add_parser("revoke").add_argument("name")

    project = sub.add_parser("project").add_subparsers(dest="project_command", required=True)
    pa = project.add_parser("add")
    pa.add_argument("key")
    pa.add_argument("name")
    pa.add_argument("--commencement", help="the contract's commencement date (YYYY-MM-DD)")
    project.add_parser("list").add_argument("--archived", action="store_true")

    pe = project.add_parser("export", help="everything recorded about it, as JSON")
    pe.add_argument("project")
    pe.add_argument("--out", required=True, help="a new file")
    project.add_parser("archive").add_argument("project")
    pd = project.add_parser("delete", help="delete an archived project and its history")
    pd.add_argument("project")
    pd.add_argument("--confirm", required=True, metavar="KEY", help="the project's key once more")
    pd.add_argument("--reason", required=True)

    sub.add_parser("sync", help="read the controls from AssuranceMesh and flag what rests on a changed one")
    sub.add_parser("backup", help="a checked copy of the database (SQLite)").add_argument("file")
    rs = sub.add_parser("restore", help="put a backup in place of the database; revokes the API tokens")
    rs.add_argument("file")
    rs.add_argument("--replace", action="store_true", help="also when there is data (which is kept beside it)")

    req = sub.add_parser("requirement").add_subparsers(dest="requirement_command", required=True)
    ra = req.add_parser("add")
    ra.add_argument("project")
    ra.add_argument("key")
    ra.add_argument("title")
    ra.add_argument("--text", required=True, help="the wording, or a summary of it")
    ra.add_argument("--source", required=True, help="where it is, e.g. 'Appendix 7, 4.2'")
    ra.add_argument("--kind", default="CONTRACTUAL")
    ra.add_argument("--parent")
    ra.add_argument("--owner")
    ra.add_argument("--days", type=int, help="deadline: days after the commencement")
    ra.add_argument("--working-days", action="store_true")
    rl = req.add_parser("list")
    rl.add_argument("project")
    rl.add_argument("--search")
    req.add_parser("show").add_argument("requirement_id")
    ri = req.add_parser("import", help="requirements from an Excel workbook: first only what would happen")
    ri.add_argument("project")
    ri.add_argument("file", help="an .xlsx file with a row per requirement")
    ri.add_argument("--sheet", help="default: the one with the most requirements")
    ri.add_argument("--column", action="append", default=[], metavar="FIELD=HEADER",
                    help="name a column by hand, e.g. text=Kravtekst; 'owner=' leaves the owner out")
    ri.add_argument("--source", help="where the requirements come from when a row does not say, e.g. 'Appendix 7, 1.2'")
    ri.add_argument("--contract", help="the contract the new requirements belong to (its key)")
    ri.add_argument("--kind", default="CONTRACTUAL", choices=models.REQUIREMENT_KINDS, help="when a row does not say")
    ri.add_argument("--apply", action="store_true", help="write (without: only say what would happen)")
    ri.add_argument("--update", action="store_true", help="also change the requirements that are here; needs --reason")
    ri.add_argument("--reason", help="why they change, kept with each new version")
    ri.add_argument("--skip-errors", action="store_true", help="import the rest when some rows cannot be used")

    chain = sub.add_parser("subcontractors", help="what is passed on to each subcontractor, and whether it is enough")
    chain.add_argument("project")
    dash = sub.add_parser("dashboard")
    dash.add_argument("project")
    dash.add_argument("--contract", help="only this contract's requirements")
    dash.add_argument("--compliance", choices=models.COMPLIANCE)
    dash.add_argument("--owner")
    dash.add_argument("--days", type=int, default=30, help="deadlines within this many days")

    export = sub.add_parser("export", help="a status overview as CSV")
    export.add_argument("project")
    export.add_argument("--out", help="file (default: standard output)")
    export.add_argument("--danish-excel", action="store_true",
                        help="opens in columns in a Danish Excel: separated with ; and with 1234,5")

    sub.add_parser("verify-audit", help="check the audit log's hash chain")

    imp = sub.add_parser("import-riskmesh", help="move suppliers, services and customers from a RiskMesh export")
    imp.add_argument("file", help="from `riskmesh export` or GET /api/export")
    imp.add_argument("--apply", action="store_true", help="write (without: only say what would happen)")
    return p


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return _run(args)
    except DomainError as e:
        print(f"{type(e).__name__}: {e}", file=sys.stderr)
        return 1
    except (ValueError, OSError, adapters.Unavailable) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1


def _short(value: Any, longest: int = 70) -> str:
    text = " ".join(str("(nothing)" if value is None else value).split())
    return text if len(text) <= longest else text[:longest - 1] + "…"


def _import_requirements(cm: ContractMesh, args: argparse.Namespace) -> int:
    """Shows what a workbook would do to the project's requirements, and does it with --apply."""
    from . import import_requirements as imp
    from . import terms
    if any("=" not in c for c in args.column):
        raise ValueError("--column is FIELD=HEADER, e.g. --column text=Kravtekst")
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(errors="replace")       # a character the console cannot show must not stop it
    columns = dict(c.partition("=")[::2] for c in args.column)
    sheet = imp.read(read_at_most(args.file, imp.MAX_BYTES, "The workbook"), args.file, args.sheet,
                     {f.strip(): h.strip() for f, h in columns.items()})
    options: dict = {"source": args.source, "contract": args.contract, "kind": args.kind}
    print(f"Sheet {sheet.name!r}, header in row {sheet.header_row}")
    print("  read:     " + ", ".join(f"{f} from {h!r}" for f, h in sheet.columns.items()))
    if sheet.unused:
        print("  not read: " + ", ".join(repr(h) for h in sheet.unused))
    if args.apply:
        _print(imp.apply(cm, args.project, sheet, update=args.update, reason=args.reason,
                         skip_errors=args.skip_errors, **options))
        return 0
    items = imp.plan(cm, args.project, sheet, **options)
    for i in items:
        if i.action != "same" or i.warnings:
            print(f"{i.action:<7} row {i.row:<5} {i.key:<14} {_short(i.title)}")
        for f, (old, new) in i.changes.items():
            if f == "terms":
                old, new = (", ".join(f"{t['what']}: {terms.say(t)}" for t in x or []) or None for x in (old, new))
            if f == "fulfils":
                old, new = (", ".join(x) if x else None for x in (old, new))
            print(f"          {f}: {_short(old)}  ->  {_short(new)}")
        if i.links and i.action == "create":
            print(f"          fulfils: {', '.join(i.links)}")
        for p in i.problems:
            print(f"          {p}")
        for w in i.warnings:
            print(f"          note: {w}")
    counts = {a: sum(1 for i in items if i.action == a) for a in ("create", "change", "same", "skip", "error")}
    print(f"{counts['create']} new, {counts['change']} changed, {counts['same']} the same, {counts['skip']} without "
          f"wording, {counts['error']} that cannot be used")
    print("Nothing written. Run again with --apply" + (
        ", and --update --reason \"...\" to change those that are here" if counts["change"] else "") + (
        "; correct the rows that cannot be used, or leave them out with --skip-errors" if counts["error"] else "")
        + ".", file=sys.stderr)
    return 0


def _run(args: argparse.Namespace) -> int:
    if args.command == "info":
        print(f"ContractMesh {__version__}")
        print(f"database: {without_password(database_url())}")
        print(f"RiskMesh: {os.environ.get('CONTRACTMESH_RISKMESH_URL') or 'not configured'}")
        print(f"AssuranceMesh: {os.environ.get('CONTRACTMESH_ASSURANCEMESH_URL') or 'not configured'}")
        return 0
    cm = open_service(args.user)
    if args.command == "gui":
        try:
            import PySide6.QtWidgets  # noqa: F401
        except ImportError as e:
            print(f"The desktop program needs PySide6: pip install PySide6-Essentials ({e})", file=sys.stderr)
            return 1
        from .gui import run
        return run(cm, without_password(database_url()) or "", args.language)
    if args.command == "serve":
        if args.no_login and not is_local(args.host):
            print("--no-login only on this computer (127.0.0.1 or localhost).", file=sys.stderr)
            return 1
        sso = None if args.no_login else sso_settings()
        if not args.no_login and sso is None and cm.count(models.ApiToken) == 0:
            print("There is no API token yet: make one with `contractmesh token create <name> --role admin`, "
                  "set up single sign-on (CONTRACTMESH_OIDC_ISSUER), or run with --no-login on this computer.",
                  file=sys.stderr)
            return 1
        import uvicorn
        uvicorn.run(create_app(cm, open_without_token=args.no_login, riskmesh=riskmesh_adapter(),
                               assurancemesh=assurancemesh_adapter(), docs=args.docs, sso=sso),
                    host=args.host, port=args.port, server_header=False)
        return 0
    if args.command == "token":
        if args.token_command == "create":
            token = cm.create_token(args.name, args.role, args.days)
            print(token)
            print("Shown once: keep it in the other application's secret store.", file=sys.stderr)
        else:
            cm.revoke_token(args.name)
        return 0
    if args.command == "project":
        if args.project_command == "add":
            _print(cm.create_project(args.key, args.name, commencement_date=args.commencement))
        elif args.project_command == "archive":
            _print(cm.update_project(args.project, archived=True))
        elif args.project_command == "export":
            text = json.dumps(cm.export_project(args.project), indent=2, ensure_ascii=False)
            print(write_private(args.out, text.encode("utf-8")))
        elif args.project_command == "delete":
            _print({"deleted": cm.delete_project(args.project, args.confirm, args.reason)})
            print("The audit log and earlier backups still hold what was recorded about it.", file=sys.stderr)
        else:
            _print(cm.projects(args.archived))
        return 0
    if args.command == "sync":
        adapter = assurancemesh_adapter()
        if adapter is None:
            print("No AssuranceMesh is configured (CONTRACTMESH_ASSURANCEMESH_URL).", file=sys.stderr)
            return 1
        _print(cm.sync_controls(adapter))
        return 0
    if args.command == "backup":
        _print(cm.backup(args.file))
        return 0
    if args.command == "restore":
        _print(cm.restore(args.file, args.replace))
        return 0
    if args.command == "requirement":
        if args.requirement_command == "add":
            fields: dict = {"kind": args.kind, "parent_id": args.parent, "owner": args.owner}
            if args.days is not None:
                fields.update(deadline_days=args.days, deadline_day_kind="WORKING" if args.working_days else "CALENDAR")
            _print(cm.create_requirement(args.project, args.key, args.title, args.text,
                                         source_reference=args.source, **fields))
        elif args.requirement_command == "list":
            for r in cm.requirements(args.project, search=args.search):
                req = r["requirement"]
                print(f"{req.key:<14} {r['applicability']:<22} {r['compliance']:<20} {req.title}")
        elif args.requirement_command == "import":
            return _import_requirements(cm, args)
        else:
            _print(cm.requirement(args.requirement_id))
        return 0
    if args.command == "subcontractors":
        found = cm.subcontractors(args.project)
        for x in found["suppliers"]:
            print(f"{x['supplier']['name']}  (contract until {x['until']})" if x["until"] else
                  f"{x['supplier']['name']}  ({'no end date' if x['in_force'] else 'no contract in force'})")
            for r in sorted(x["requirements"], key=lambda r: subcontractors.STATES.index(r["state"])):
                print(f"  {r['state']:<14} {r['key']:<14} {_short(r['title'])}")
                for line in [*(subcontractors.said(c) for c in r["comparisons"] if c["result"] != terms.MEETS),
                             *r["why"]]:
                    print(f"                 {line}")
        if found["not_known_whom_it_concerns"]:
            print(f"{len(found['not_known_whom_it_concerns'])} requirements name neither a service nor a supplier")
        return 0
    if args.command == "dashboard":
        _print(cm.dashboard(args.project, args.days, contract=args.contract, compliance=args.compliance,
                            owner=args.owner))
        return 0
    if args.command == "export":
        text = csv_text(cm.export_rows(args.project), cm.EXPORT_COLUMNS, args.danish_excel)
        if args.out:
            with open(args.out, "w", encoding="utf-8-sig", newline="") as f:
                f.write(text)
        else:
            sys.stdout.write(text)
        cm.record_event("EXPORT", "project", args.project, {"format": "csv"})
        return 0
    if args.command == "import-riskmesh":
        from . import import_riskmesh
        data = import_riskmesh.read_export(args.file)
        if not args.apply:
            plan = import_riskmesh.plan(cm, data)
            for item in plan["create"]:
                print(f"create      {item['kind']:<10} {item['name'] or ''}")
            for item in plan["already_here"]:
                print(f"already     {item['kind']:<10} {item['name'] or ''}")
            for item in plan["not_moved"]:
                print(f"in RiskMesh {item['kind']:<10} {', '.join(item['stays_in_riskmesh'])}")
            print("Nothing written. Try it on a copy of the database, then run again with --apply.", file=sys.stderr)
            return 0
        _print(import_riskmesh.apply(cm, data))
        return 0
    if args.command == "verify-audit":
        result = cm.verify_audit()
        print("The audit log is intact, and the records are as it says." if result["ok"]
              else "The audit log or the records have been changed:")
        for error in result.get("errors", []):
            print(f"  {error}")
        return 0 if result["ok"] else 2
    return 1


if __name__ == "__main__":
    sys.exit(main())
