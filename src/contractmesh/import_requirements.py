"""
Requirements from an Excel workbook: a row per requirement, with its number and its wording.

`read` finds the header row and the columns (English and Danish headers are recognised, and any column can be
named by hand). `plan` says what each row would become, without writing anything: a new requirement, a change
of one that is here, the same as it is, a row that is left out, or one that cannot be used, with every reason.
`apply` stores it in one transaction.

What the sheet does not say clearly is not guessed. A deadline that is neither a date nor a number of days
after the commencement is kept as it was written, in the notes. Nothing is concluded about a requirement:
applicability and compliance are a person's.
"""

import datetime as dt
import hashlib
import re
from dataclasses import dataclass, field
from pathlib import PurePath
from typing import Any, Dict, Iterator, List, Optional, Sequence, Set, Tuple

from coremesh import sql as audit_sql
from coremesh.errors import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import models, terms, xlsx
from .models import Contract, Requirement, RequirementLink
from .service import ContractMesh

MAX_BYTES = 20_000_000
MAX_ROWS = 10_000
MAX_HEADER_ROW = 30
MAX_IN_CELL = 100                 # numbers or limits in one cell: a text can be shared by every row

FIELDS = ("key", "title", "text", "source", "section", "parent", "kind", "category", "priority",
          "responsible_function", "owner", "deadline", "terms", "fulfils", "notes")
# Headers that are recognised, compared without case, spaces and punctuation; the first match wins.
HEADERS: Dict[str, Tuple[str, ...]] = {
    "key": ("requirement id", "requirement no", "requirement number", "requirement key", "req id", "req no", "krav id",
            "kravid", "krav nr", "kravnr", "krav nummer", "kravnummer", "key", "number", "nummer", "no", "nr", "id",
            "ref"),
    "title": ("title", "requirement title", "name", "heading", "titel", "kravtitel", "navn", "overskrift", "emne"),
    "text": ("text", "requirement text", "wording", "requirement", "requirement description", "description",
             "kravtekst", "tekst", "ordlyd", "krav", "kravbeskrivelse", "beskrivelse", "beskrivelse af krav"),
    "source": ("source", "source reference", "document", "appendix", "kilde", "dokument", "bilag", "kontraktbilag"),
    "section": ("section", "clause", "paragraph", "afsnit", "punkt", "pkt", "klausul", "kapitel"),
    "parent": ("parent", "parent requirement", "overordnet krav", "overordnet"),
    "kind": ("kind", "requirement kind", "kravart"),
    "category": ("category", "requirement type", "type", "area", "kategori", "kravtype", "område"),
    "priority": ("priority", "prioritet"),
    "responsible_function": ("responsible function", "function", "department", "ansvarlig funktion", "funktion",
                             "afdeling"),
    "owner": ("owner", "responsible", "requirement owner", "ejer", "ansvarlig", "kravejer"),
    "deadline": ("deadline", "due", "due date", "frist", "tidsfrist", "forfald"),
    "terms": ("limits", "limits as figures", "service levels", "service level", "sla", "frister og niveauer",
              "frister og niveauer som tal", "grænser", "servicemål", "serviceniveau", "serviceniveauer"),
    "fulfils": ("fulfils", "fulfils requirement", "fulfils requirements", "fulfils customer requirement", "fulfills",
                "opfylder", "opfylder krav", "opfylder kundekrav", "opfylder kundens krav"),
    "notes": ("notes", "note", "comment", "comments", "remarks", "noter", "kommentar", "kommentarer", "bemærkning",
              "bemærkninger"),
}
LIMITS = {"key": 60, "title": 300, "text": 30_000, "source": 500, "section": 100, "parent": 60, "category": 100,
          "responsible_function": 200, "owner": 200, "notes": 10_000}
KINDS = {"contractual": "CONTRACTUAL", "contract": "CONTRACTUAL", "kontrakt": "CONTRACTUAL",
         "kontraktkrav": "CONTRACTUAL", "regulatory": "REGULATORY", "lovkrav": "REGULATORY",
         "myndighedskrav": "REGULATORY", "internal policy": "INTERNAL_POLICY", "intern politik": "INTERNAL_POLICY",
         "security standard": "SECURITY_STANDARD", "sikkerhedsstandard": "SECURITY_STANDARD",
         "recommended practice": "RECOMMENDED_PRACTICE", "anbefalet praksis": "RECOMMENDED_PRACTICE",
         "customer expectation": "CUSTOMER_EXPECTATION", "kundeforventning": "CUSTOMER_EXPECTATION"}
PRIORITIES = {"low": "LOW", "lav": "LOW", "medium": "MEDIUM", "middel": "MEDIUM", "mellem": "MEDIUM", "high": "HIGH",
              "høj": "HIGH", "critical": "CRITICAL", "kritisk": "CRITICAL"}
# the fields an import can change on a requirement that is here, beside its wording
CHANGEABLE = ("title", "kind", "category", "priority", "responsible_function", "owner", "deadline", "deadline_days",
              "deadline_day_kind", "terms", "notes")

COUNTED = ("DEPENDS_ON", "REFINES")                    # the links that show what is passed on (subcontractors.py)

_DAYS = re.compile(
    r"^(?P<days>\d{1,4})\s*"
    r"(?P<kind>working days?|business days?|arbejdsdage?|hverdage?|calendar days?|kalenderdage?|days?|dage?)"
    r"\s+(?:after|from|efter|fra)\s+(?:the\s+)?(?:contract'?s?\s+)?"
    r"(?:commencement(?: date)?|contract start|kontraktstart|kontraktens ikrafttræden|ikrafttræden|"
    r"ikrafttrædelse|ikrafttrædelsesdatoen)\.?$", re.IGNORECASE)
# "Notice of an incident: at most 4 hours". Words such as "senest 60 dage" are not here: before or after something, they
# are opposite limits.
_COMPARISONS = {"AT_MOST": ("at most", "no more than", "not more than", "maximum", "max.", "max", "up to", "within",
                            "højst", "højest", "maksimalt", "maksimum", "maks.", "maks", "op til", "inden for",
                            "<=", "≤"),
                "AT_LEAST": ("at least", "no less than", "not less than", "minimum", "min.", "min", "mindst",
                             ">=", "≥")}
_UNITS = {"MINUTES": ("minutes", "minute", "minutter", "minut", "min"), "HOURS": ("hours", "hour", "timer", "time"),
          "DAYS": ("calendar days", "calendar day", "days", "day", "kalenderdage", "kalenderdag", "dage", "dag",
                   "døgn"),
          "WORKING_DAYS": ("working days", "working day", "business days", "business day", "arbejdsdage", "arbejdsdag",
                           "hverdage", "hverdag"),
          "WEEKS": ("weeks", "week", "uger", "uge"),
          "MONTHS": ("months", "month", "måneder", "måned"),
          "YEARS": ("years", "year", "år"), "PERCENT": ("%", "per cent", "percent", "procent", "pct.", "pct")}
_COMPARISON = {word: k for k, words in _COMPARISONS.items() for word in words}
_UNIT = {word: k for k, words in _UNITS.items() for word in words}


def _any(words: Dict[str, str]) -> str:
    return "|".join(re.escape(w) for w in sorted(words, key=len, reverse=True))


_LIMIT = re.compile(rf"^(?P<what>.*\S)\s*:\s*(?P<comparison>{_any(_COMPARISON)})\s*"
                    rf"(?P<value>\d{{1,9}}(?:[.,]\d{{1,6}})?)\s*(?P<unit>{_any(_UNIT)})\.?$", re.IGNORECASE)
_DAY_MONTH = re.compile(r"^(\d{1,2})([./-])(\d{1,2})\2(\d{4})$")


def _key(text: Any) -> str:
    return re.sub(r"[^a-z0-9æøå]+", " ", str(text if text is not None else "").lower()).strip()


@dataclass
class Row:
    number: int                                       # in the sheet, as Excel shows it
    values: Dict[str, Any] = field(default_factory=dict)
    problems: List[str] = field(default_factory=list)       # why it cannot be used
    warnings: List[str] = field(default_factory=list)       # what a person should look at
    as_number: bool = False                           # what it fulfils is a number in Excel, which drops a last 0


@dataclass
class Sheet:
    filename: str
    sha256: str
    name: str
    header_row: int
    columns: Dict[str, str]                           # field -> the header it was read from
    unused: List[str]                                 # the headers nothing was read from
    rows: List[Row]


@dataclass
class Item:
    """What one row would become. action: create | change | same | skip | error."""
    row: int
    action: str
    key: str = ""
    title: str = ""
    fields: Dict[str, Any] = field(default_factory=dict)
    changes: Dict[str, Tuple[Any, Any]] = field(default_factory=dict)      # field -> (here, in the sheet)
    problems: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    links: List[str] = field(default_factory=list)    # the numbers of the requirements it is to be linked to


# -- reading ------------------------------------------------------------------------------------------------

def read(content: bytes, filename: str = "", sheet: Optional[str] = None,
         columns: Optional[Dict[str, str]] = None) -> Sheet:
    """The named sheet, or the one with the most requirements. `columns` names the header of a field by hand; an empty
    header leaves the field out."""
    columns = dict(columns or {})
    unknown = set(columns) - set(FIELDS)
    if unknown:
        raise ValidationError(f"Unknown column fields: {', '.join(sorted(unknown))}. Use {', '.join(FIELDS)}.")
    if len(content) > MAX_BYTES:
        raise ValidationError(f"The workbook is larger than {MAX_BYTES // 1_000_000} MB.")
    try:
        book = xlsx.open_workbook(content)
        names = [w.title for w in book.worksheets]
        if sheet and sheet not in names:
            raise ValidationError(f"There is no sheet called {sheet!r}; the workbook has {', '.join(names)}.")
        digest = hashlib.sha256(content).hexdigest()
        found = [s for n in ([sheet] if sheet else names) if (s := _read_sheet(book[n], columns)) is not None]
    except ValidationError:
        raise
    except ValueError as e:
        raise ValidationError(f"The workbook could not be used: {e}") from e
    if not found:
        raise ValidationError("No sheet has a header row with the requirement's number and its wording. Name the "
                              "columns by hand.")
    best = max(found, key=lambda s: len(s.rows))
    best.filename, best.sha256 = PurePath(filename.replace("\\", "/")).name[:200], digest
    return best


def headers(content: bytes) -> Dict[str, List[str]]:
    """Each sheet with what may be its headers, for a person to choose from: the fullest of its first rows."""
    if len(content) > MAX_BYTES:
        raise ValidationError(f"The workbook is larger than {MAX_BYTES // 1_000_000} MB.")
    try:
        out = {}
        for sheet in xlsx.open_workbook(content).worksheets:
            best: List[str] = []
            for _, cells in zip(range(MAX_HEADER_ROW), xlsx.rows(sheet), strict=False):
                labels = list(dict.fromkeys(" ".join(str(c).split()) for c in cells if _filled(c)))
                if len(labels) > len(best):
                    best = labels
            out[sheet.title] = best
        return out
    except ValueError as e:
        raise ValidationError(f"The workbook could not be used: {e}") from e


def _find_columns(header: Sequence[Any], by_hand: Dict[str, str]) -> Dict[str, int]:
    index: Dict[str, int] = {}
    for i, h in enumerate(header):
        k = _key(h)
        if k:
            index.setdefault(k, i)
    found: Dict[str, int] = {}
    for f in by_hand:                                      # what was named by hand is taken first
        if _key(by_hand[f]) in index:
            found[f] = index[_key(by_hand[f])]
    for f in FIELDS:
        if f not in by_hand:
            at = next((index[_key(h)] for h in HEADERS[f] if _key(h) in index
                       and index[_key(h)] not in found.values()), None)
            if at is not None:
                found[f] = at
    if "text" not in found and "title" in found and "text" not in by_hand:
        found["text"] = found.pop("title")                 # one column of words: it is the wording
    return found


def _read_sheet(sheet: Any, by_hand: Dict[str, str]) -> Optional[Sheet]:
    rows = xlsx.rows(sheet)
    for number, header in enumerate(rows, start=1):
        if number > MAX_HEADER_ROW:
            return None
        cols = _find_columns(header, by_hand)
        if "key" in cols and "text" in cols:
            missing = [f"{f}={h!r}" for f, h in by_hand.items() if h.strip() and f not in cols]
            if missing:
                raise ValidationError(f"The sheet {sheet.title!r} has no column for {', '.join(missing)}.")
            labels = [" ".join(str(h).split()) if h is not None else "" for h in header]
            return Sheet("", "", sheet.title, number, {f: labels[i] for f, i in cols.items()},
                         [h for i, h in enumerate(labels) if h and i not in cols.values()],
                         list(_read_rows(rows, number, cols)))
    return None


def _read_rows(rows: Iterator[Tuple[Any, ...]], header_row: int, cols: Dict[str, int]) -> Iterator[Row]:
    for number, cells in enumerate(rows, start=header_row + 1):
        got = {f: cells[i] for f, i in cols.items() if i < len(cells) and _filled(cells[i])}
        if not got:
            continue
        if number - header_row > MAX_ROWS:
            raise ValidationError(f"The sheet has more than {MAX_ROWS:,} rows. Import it in parts.")
        yield _row(number, got)


def _filled(value: Any) -> bool:
    return value is not None and str(value).strip() != ""


def _row(number: int, got: Dict[str, Any]) -> Row:
    row = Row(number)
    for f in ("key", "parent"):
        if f in got:
            row.values[f] = _requirement_key(row, f, got[f])
    for f in ("title", "text", "source", "section", "category", "responsible_function", "owner", "notes"):
        if f in got:
            value = _text(got[f])
            row.values[f] = value if f in ("text", "notes") else " ".join(value.split())
    for f, words in (("kind", KINDS), ("priority", PRIORITIES)):
        if f in got:
            known = words.get(_key(got[f]))
            if known:
                row.values[f] = known
            else:
                row.warnings.append(f"the {f} {_text(got[f])!r} is not known and is left out")
    if "deadline" in got:
        _deadline(row, got["deadline"])
    if "fulfils" in got:
        _fulfils(row, got["fulfils"])
    if "terms" in got:
        _terms(row, got["terms"])
    if "key" not in row.values and not row.problems:
        row.problems.append("it has no number")
    for f, limit in LIMITS.items():
        if len(row.values.get(f) or "") > limit:
            row.problems.append(f"the {f} is longer than {limit:,} characters")
    return row


def _text(value: Any) -> str:
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, dt.datetime) and value.time() == dt.time():
        value = value.date()
    return "\n".join(line.rstrip() for line in str(value).strip().splitlines())


def _requirement_key(row: Row, f: str, value: Any) -> str:
    what = "number" if f == "key" else "parent's number"
    if isinstance(value, (dt.date, dt.time)):
        row.problems.append(f"Excel has made the {what} a date ({_text(value)}): format the column as text and "
                            "write it again")
        return ""
    if isinstance(value, float) and not value.is_integer():
        row.warnings.append(f"the {what} {value} is a number in Excel, which drops a last 0: 4.10 reads as 4.1. "
                            "Format the column as text")
    return " ".join(_text(value).split())


def _deadline(row: Row, value: Any) -> None:
    """A date, or days after the commencement. Anything else is kept as written in `deadline_text`."""
    if isinstance(value, dt.datetime):
        row.values["deadline"] = value.date()
        return
    if isinstance(value, dt.date):
        row.values["deadline"] = value
        return
    text = " ".join(_text(value).split())
    m = _DAYS.match(text)
    if m:
        working = m["kind"].lower().startswith(("work", "business", "arbejds", "hverdag"))
        row.values.update(deadline_days=int(m["days"]), deadline_day_kind="WORKING" if working else "CALENDAR")
        return
    date, why = date_from_text(text)
    if date:
        row.values["deadline"] = date
        return
    row.values["deadline_text"] = text
    row.warnings.append(f"the deadline {text!r} is {why}: it is kept in the notes, and no date is set")


def _fulfils(row: Row, value: Any) -> None:
    """The numbers of the requirements it helps to keep, with a comma, ; or line between them."""
    if isinstance(value, (dt.date, dt.time)):
        row.warnings.append(f"Excel has made the number it fulfils a date ({_text(value)}), and it is not linked: "
                            "format the column as text and write it again")
        return
    keys = [" ".join(x.split()) for x in re.split(r"[;,\n]", _text(value), maxsplit=MAX_IN_CELL)]
    if len(keys) > MAX_IN_CELL:
        row.warnings.append(f"it is not linked: the cell has more than {MAX_IN_CELL} numbers")
        return
    row.values["fulfils"] = [k for k in dict.fromkeys(keys) if k]
    row.as_number = isinstance(value, float) and not value.is_integer()


def _terms(row: Row, value: Any) -> None:
    """One limit to a line, or with ; between them. All of the cell's limits are read, or none: one that is left out
    unseen would look like one nobody has promised."""
    found = []
    lines = re.split(r"[;\n]", _text(value), maxsplit=MAX_IN_CELL)
    if len(lines) > MAX_IN_CELL:
        row.warnings.append(f"the limits are left out: the cell has more than {MAX_IN_CELL}")
        return
    for line in (" ".join(x.split()) for x in lines):
        if not line:
            continue
        term = limit_from_text(line)
        if term is None:
            row.warnings.append(f"the limit {line!r} is not read, and none of the row's limits are: write it as "
                                "'Notice of an incident: at most 4 hours'")
            return
        found.append(term)
    try:
        row.values["terms"] = terms.check(found)
    except ValidationError as e:
        row.warnings.append(f"the limits are left out: {e}")


def limit_from_text(text: str) -> Optional[Dict[str, Any]]:
    """The limit, or None when it is not certain what it says. 1.500 is one thousand five hundred in Danish and
    one and a half in English, and is not read."""
    m = _LIMIT.match(text)
    if m is None:
        return None
    unit = _UNIT[m["unit"].lower()]
    whole, _, part = m["value"].replace(",", ".").partition(".")
    if len(part) == 3 and unit != "PERCENT" and int(whole):
        return None
    value = float(f"{whole}.{part or 0}")
    return {"what": m["what"], "comparison": _COMPARISON[m["comparison"].lower()],
            "value": int(value) if value.is_integer() else value, "unit": unit}


def date_from_text(text: str) -> Tuple[Optional[dt.date], str]:
    """The date, or why there is none. Day before month, except that 03/04/2026 could be either and is not read."""
    other = "not a date or a number of days after the commencement"
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
            return dt.date.fromisoformat(text), ""
        m = _DAY_MONTH.match(text)
        if m:
            day, month = int(m[1]), int(m[3])
            if m[2] == "/" and day <= 12 and month <= 12 and day != month:
                return None, "either of two dates"
            return dt.date(int(m[4]), month, day), ""
    except ValueError:
        pass
    return None, other


# -- what it would do ----------------------------------------------------------------------------------------

def plan(cm: ContractMesh, project: str, sheet: Sheet, *, source: Optional[str] = None, contract: Optional[str] = None,
         kind: str = "CONTRACTUAL") -> List[Item]:
    """What each row would become, in the sheet's order. Nothing is written. `source` is where the requirements come
    from when the row does not say, e.g. "Appendix 7, version 1.2"."""
    with cm.read() as s:
        return _plan(cm, s, project, sheet, source, contract, kind)


def _plan(cm: ContractMesh, s: Session, project: str, sheet: Sheet, source: Optional[str], contract: Optional[str],
          kind: str) -> List[Item]:
    if kind not in models.REQUIREMENT_KINDS:
        raise ValidationError(f"The kind must be one of {', '.join(models.REQUIREMENT_KINDS)}.")
    source = " ".join((source or "").split()) or None
    if source and len(source) > LIMITS["source"]:
        raise ValidationError(f"The source is longer than {LIMITS['source']} characters.")
    p = cm._project(s, project)
    contract_id = cm._by_key(s, Contract, p.id, contract).id if contract else None
    here = {r.key: r for r in s.scalars(select(Requirement).where(Requirement.project_id == p.id))}
    numbers: Dict[str, List[int]] = {}
    for row in sheet.rows:
        if row.values.get("key") and row.values.get("text"):
            numbers.setdefault(row.values["key"].casefold(), []).append(row.number)
    items = [_item(cm, s, row, here, numbers, source, contract_id, kind) for row in sheet.rows]
    _check_parents(items, here)
    _check_links(s, items, {row.number for row in sheet.rows if row.as_number}, here, contract_id)
    return items


def _item(cm: ContractMesh, s: Session, row: Row, here: Dict[str, Requirement], numbers: Dict[str, List[int]],
          source: Optional[str], contract_id: Optional[str], kind: str) -> Item:
    v = dict(row.values)
    item = Item(row.number, "error", v.get("key") or "", v.get("title") or "", problems=list(row.problems),
                warnings=list(row.warnings))
    if not v.get("text"):
        item.action = "skip"               # a heading in the sheet, or an empty line with a number
        item.problems = ["it has no wording"]
        return item
    late = v.pop("deadline_text", None)
    if late:
        v["notes"] = "\n".join(x for x in (v.get("notes"), f"Deadline as written: {late}") if x)
    if not v.get("title"):
        v.pop("title", None)
        item.title = _title_from(v["text"])
    same = numbers.get(item.key.casefold(), [])
    if len(same) > 1:
        item.problems.append(f"the number is used in rows {', '.join(map(str, same))}")
    item.fields = v
    found = here.get(item.key)
    if found is None:
        near = next((k for k in here if k.casefold() == item.key.casefold()), None)
        if near and item.key:
            item.problems.append(f"the project has {near!r}, which differs only in capitals")
        v.setdefault("title", item.title)
        v.setdefault("kind", kind)
        v.setdefault("source", source)
        if contract_id:
            v["contract_id"] = contract_id
        if not v["source"]:
            item.problems.append("it does not say where it comes from: give the source")
        item.action = "create"
    else:
        item.title = v.get("title") or found.title
        item.changes = _changes(cm, s, found, v, here)
        if "text" in item.changes and found.terms and "terms" not in item.changes:
            item.warnings.append("the wording changes and its limits do not: they are not compared until someone has "
                                 "saved them again")
        item.action = "change" if item.changes else "same"
    if item.problems:
        item.action = "error"
    return item


def _title_from(text: str, longest: int = 100) -> str:
    """The first sentence or line, when the sheet has no title: cut between two words if it is long."""
    first = re.split(r"(?<=[.;:!?])\s", text.splitlines()[0], maxsplit=1)[0].strip().rstrip(".:;") or text[:longest]
    if len(first) <= longest:
        return first
    return first[:longest].rsplit(" ", 1)[0].rstrip(" ,;:") + " …"


def _changes(cm: ContractMesh, s: Session, found: Requirement, v: Dict[str, Any], here: Dict[str, Requirement]
             ) -> Dict[str, Tuple[Any, Any]]:
    """What differs from the requirement that is here. A cell that is empty in the sheet changes nothing."""
    out: Dict[str, Tuple[Any, Any]] = {}
    old = cm._current_version(s, found.id).text
    if " ".join(old.split()) != " ".join(v["text"].split()):
        out["text"] = (old, v["text"])
    new = dict(v)
    if "deadline" in new:                                  # a date takes the place of a number of days, and back
        new.setdefault("deadline_days", None)
    elif "deadline_days" in new:
        new["deadline"] = None
    if "terms" in new and _by_what(new["terms"]) == _by_what(found.terms or []):
        del new["terms"]                                   # only in another order
    for f in CHANGEABLE:
        if f in new and new[f] != getattr(found, f):
            out[f] = (getattr(found, f), new[f])
    if v.get("parent"):
        was = next((r.key for r in here.values() if r.id == found.parent_id), None)
        if was != v["parent"]:
            out["parent"] = (was, v["parent"])
    return out


def _by_what(limits: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    return {t["what"]: t for t in limits}


def _check_parents(items: List[Item], here: Dict[str, Requirement]) -> None:
    """A parent must be here or come with the import, and no requirement may be below itself."""
    key_of = {r.id: k for k, r in here.items()}
    above = {k: key_of.get(r.parent_id or "") for k, r in here.items()}
    usable = {i.key for i in items if i.action != "error" and i.action != "skip"}
    for i in items:
        if i.key in usable:
            above[i.key] = i.fields.get("parent") or above.get(i.key)
    again = True
    while again:                               # a row that fails takes those below it with it
        again = False
        for i in items:
            parent = i.fields.get("parent")
            if i.action in ("error", "skip") or not parent:
                continue
            if parent not in here and parent not in usable:
                i.problems.append(f"its parent {parent!r} is not in the project or among the rows that can be used")
            else:
                seen, at = {i.key}, above.get(i.key)
                while at and at not in seen:
                    seen.add(at)
                    at = above.get(at)
                if at:
                    i.problems.append("it is below itself")
            if i.problems:
                i.action, again = "error", True
                if i.key not in here:
                    usable.discard(i.key)


def _check_links(s: Session, items: List[Item], as_number: Set[int], here: Dict[str, Requirement],
                 contract_id: Optional[str]) -> None:
    """Which requirements each row is to be linked to. A link is only added, never removed, and only to a number that is
    certain: a wrong one would say that something is passed on when it is not."""
    usable = {i.key for i in items if i.action not in ("error", "skip")} | set(here)
    key_of = {r.id: k for k, r in here.items()}
    linked: Dict[str, List[str]] = {}
    for link in s.scalars(select(RequirementLink).where(RequirementLink.kind.in_(COUNTED))):
        if link.from_id in key_of and link.to_id in key_of:
            linked.setdefault(key_of[link.to_id], []).append(key_of[link.from_id])
    with_supplier = set(s.scalars(select(Contract.id).where(Contract.supplier_id.is_not(None))))
    for i in items:
        wanted = i.fields.pop("fulfils", [])
        if i.action in ("error", "skip"):
            continue
        new = []
        for key in wanted:
            if key == i.key:
                i.warnings.append("it is said to fulfil itself, and is not linked")
            elif key not in usable:
                i.warnings.append(f"it is not linked to {key!r}, which is not in the project or among the rows that "
                                  "can be used")
            elif i.row in as_number and f"{key}0" in usable:
                i.warnings.append(f"it is not linked: the number is {key!r} or '{key}0', as Excel drops a last 0. "
                                  "Format the column as text")
            else:
                new.append(key)
        before = sorted(linked.get(i.key, []))
        added = [k for k in new if k not in before]
        if new and (here[i.key].contract_id if i.key in here else contract_id) not in with_supplier:
            i.warnings.append("it is not in a contract with a supplier, so the link does not show that anything is "
                              "passed on: choose the subcontractor's contract")
        if added:
            i.links = added
            if i.action != "create":
                i.changes["fulfils"] = (before or None, before + added)
                i.action = "change"


# -- storing ------------------------------------------------------------------------------------------------

def apply(cm: ContractMesh, project: str, sheet: Sheet, *, source: Optional[str] = None, contract: Optional[str] = None,
          kind: str = "CONTRACTUAL", update: bool = False, reason: Optional[str] = None,
          skip_errors: bool = False) -> Dict[str, Any]:
    """
    Stores the plan in one transaction, made again on what is here now. Requirements that are here are only
    changed with `update` and a reason: a new wording is a new version, and what was assessed on the earlier one is
    flagged for review. Rows that cannot be used stop the import unless they are to be left out.
    """
    reason = (reason or "").strip() or None
    if update and not reason:
        raise ValidationError("Say why the requirements change: the reason is kept with each new version.")
    where = f"{sheet.filename or 'a workbook'}, sheet {sheet.name}"
    with cm.write(f"{reason or 'Imported'} ({where})") as s:
        items = _plan(cm, s, project, sheet, source, contract, kind)
        errors = [i for i in items if i.action == "error"]
        if errors and not skip_errors:
            raise ValidationError(f"{len(errors)} rows cannot be used, and nothing was written. The first is row "
                                  f"{errors[0].row}: {'; '.join(errors[0].problems)}.")
        p = cm._project(s, project)
        ids = {r.key: r.id for r in s.scalars(select(Requirement).where(Requirement.project_id == p.id))}
        made = _parents_first([i for i in items if i.action == "create"])
        for i in made:
            v = dict(i.fields)
            fields = {f: v[f] for f in (*CHANGEABLE, "contract_id") if f in v and f != "title"}
            if v.get("parent"):
                fields["parent_id"] = ids[v["parent"]]
            r = cm._add_requirement(s, p, i.key, v["title"], v["text"], None, v.get("section"), v["source"], fields)
            ids[i.key] = r.id
        changed = [i for i in items if i.action == "change"] if update else []
        for i in changed:
            _change(cm, s, cm.get(s, Requirement, ids[i.key]), i, ids, source, f"{reason} ({where})")
        for i in changed:                      # when every parent is in its place
            cm._check_requirement(s, cm.get(s, Requirement, ids[i.key]))
        links = [RequirementLink(from_id=ids[key], to_id=ids[i.key], kind="DEPENDS_ON")
                 for i in (*made, *changed) for key in i.links]
        for link in links:
            cm._new(s, link)
        result = {"created": len(made), "changed": len(changed), "linked": len(links),
                  "new_versions": sum(1 for i in changed if "text" in i.changes),
                  "not_changed": 0 if update else sum(1 for i in items if i.action == "change"),
                  "same": sum(1 for i in items if i.action == "same"),
                  "left_out": sum(1 for i in items if i.action in ("skip", "error"))}
        audit_sql.append(s, models.AUDIT_LOG, "IMPORT", "project", p.id, {
            "file": sheet.filename, "sha256": sheet.sha256, "sheet": sheet.name, **result})
    return result


def _change(cm: ContractMesh, s: Session, r: Requirement, item: Item, ids: Dict[str, str], source: Optional[str],
            why: str) -> None:
    fields = {f: new for f, (_, new) in item.changes.items() if f not in ("text", "parent", "fulfils")}
    if "parent" in item.changes:
        fields["parent_id"] = ids[item.fields["parent"]]
    cm._apply(r, fields, cm.REQUIREMENT_FIELDS)
    if "text" in item.changes:
        cm._revise(s, r, item.fields["text"], why, None, item.fields.get("section"),
                   item.fields.get("source") or source)
    if "terms" in item.changes:                        # the sheet has them beside the wording as it now is
        r.terms_version = cm._current_version(s, r.id).number


def _parents_first(items: List[Item]) -> List[Item]:
    waiting = {i.key: i for i in items}
    out: List[Item] = []

    def place(i: Item) -> None:
        chain = [i]
        while (parent := chain[-1].fields.get("parent")) in waiting:
            chain.append(waiting[parent])
        for x in reversed(chain):
            if waiting.pop(x.key, None) is not None:
                out.append(x)
    for i in items:
        if i.key in waiting:
            place(i)
    return out
