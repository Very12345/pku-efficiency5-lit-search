"""Shared helpers for the literature-search skill.

Design constraints:
  * Standard library only (no third-party imports), so the skill runs in a
    bare evaluation container.
  * Never fabricate a bibliographic record. Anything that cannot be read is
    reported as unreadable evidence instead of being guessed.
  * All diagnostics go to stderr; stdout carries structured data only.
"""

from __future__ import annotations

import csv
import datetime as _dt
import html
import hashlib
import io
import json
import os
import re
import sys
import unicodedata

EXIT_OK = 0
EXIT_FAIL = 1
EXIT_USAGE = 2
EXIT_NODATA = 3
EXIT_OFFLINE = 4

SKILL_VERSION = "1.0.0"
TEXT_EXT = {".json", ".jsonl", ".ndjson", ".csv", ".tsv", ".xml", ".txt", ".md",
            ".yaml", ".yml", ".ris", ".enw", ".nbib", ".bib", ".bibtex"}
MAX_READ_BYTES = 8 * 1024 * 1024


def eprint(*args) -> None:
    print(*args, file=sys.stderr, flush=True)


def emit(obj) -> None:
    """Write one JSON document to stdout."""
    json.dump(obj, sys.stdout, ensure_ascii=False, indent=None, separators=(",", ":"))
    sys.stdout.write("\n")
    sys.stdout.flush()


def banner(stage: str, state: str, counts: dict | None = None, note: str = "") -> None:
    """Single-line machine-readable status line (goes to stderr)."""
    parts = [f"{state} {stage}"]
    for k, v in (counts or {}).items():
        parts.append(f"{k}={v}")
    if note:
        parts.append(note)
    eprint(" | ".join(parts))


def fail(code: int, msg: str, hint: str = "") -> "NoReturn":  # type: ignore[name-defined]
    eprint(f"FAIL {msg}")
    if hint:
        eprint(f"  next: {hint}")
    sys.exit(code)


def now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).astimezone().isoformat(timespec="seconds")


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


# --------------------------------------------------------------------------
# filesystem
# --------------------------------------------------------------------------

def ensure_dir(p: str) -> str:
    os.makedirs(p, exist_ok=True)
    return p


def read_bytes(path: str, limit: int = MAX_READ_BYTES) -> bytes:
    with open(path, "rb") as fh:
        return fh.read(limit)


def read_text(path: str) -> str:
    raw = read_bytes(path)
    for enc in ("utf-8", "utf-8-sig", "gb18030", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def write_json(path: str, obj) -> str:
    ensure_dir(os.path.dirname(os.path.abspath(path)))
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=2)
    return path


def write_jsonl(path: str, rows) -> str:
    ensure_dir(os.path.dirname(os.path.abspath(path)))
    with open(path, "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    return path


def read_json(path: str):
    return json.loads(read_text(path))


def read_jsonl(path: str):
    out = []
    for line in read_text(path).splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            out.append(value)
    return out


def resolve_input_dir(given: str) -> str:
    """Use the given directory when it exists, else look for an obvious local one.

    The official layout always has the directory, so this only helps local runs;
    it never guesses across unrelated locations.
    """
    def looks_like_case(directory: str) -> bool:
        return (os.path.isfile(os.path.join(directory, "case.json"))
                or os.path.isfile(os.path.join(directory, "task.md")))

    if os.path.isdir(given) and looks_like_case(given):
        return given
    for candidate in ("input", os.path.join("..", "input"), "."):
        if os.path.isdir(candidate) and looks_like_case(candidate):
            return os.path.abspath(candidate)
    # Accept the given directory even without markers, but say so upstream.
    return given


def walk_files(root: str, max_files: int = 400) -> list:
    """Relative POSIX-style paths of readable-looking files under root."""
    found = []
    if not os.path.isdir(root):
        return found
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if not d.startswith((".", "__"))]
        for name in sorted(filenames):
            if name.startswith("."):
                continue
            full = os.path.join(dirpath, name)
            try:
                if not os.path.isfile(full):
                    continue
            except OSError:
                continue
            rel = os.path.relpath(full, root).replace(os.sep, "/")
            found.append(rel)
            if len(found) >= max_files:
                return found
    return sorted(found)


# --------------------------------------------------------------------------
# normalization
# --------------------------------------------------------------------------

_WS = re.compile(r"\s+")
_NONWORD = re.compile(r"[^\w\u4e00-\u9fff]+", re.UNICODE)
_TRIM = re.compile(r"^[\s\"'\(\[\{<]+|[\s\"'\)\]\}>.,;:]+$")


def norm_text(s) -> str:
    if s is None:
        return ""
    if not isinstance(s, str):
        s = str(s)
    s = unicodedata.normalize("NFKC", s)
    s = s.replace("\u00ad", "")
    return _WS.sub(" ", s).strip()


def title_fingerprint(title: str) -> str:
    """Aggressive key for duplicate detection: no punctuation, no subtitle."""
    t = norm_text(title).lower()
    if not t:
        return ""
    t = t.split(":")[0] if len(t.split(":")[0]) >= 12 else t
    t = _NONWORD.sub(" ", t)
    return _WS.sub(" ", t).strip()


def norm_doi(doi: str) -> str:
    if not doi:
        return ""
    d = norm_text(doi).lower()
    d = re.sub(r"^(https?://(dx\.)?doi\.org/|doi:\s*)", "", d)
    d = d.strip().rstrip(".")
    # supplementary / component DOIs are not standalone papers
    if re.search(r"\.s\d{3}$", d) or re.search(r"\.(full|abstract|suppl?|smi|si|toc)$", d):
        return ""
    return d


_YEAR = re.compile(r"(1[6-9]\d{2}|20\d{2})")


def to_int(value) -> int | None:
    """Plain integer coercion for counts (citation numbers are not years)."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    if isinstance(value, (list, tuple)):
        return to_int(value[0]) if value else None
    m = re.search(r"-?\d+", str(value))
    return int(m.group(0)) if m else None


def norm_year(value) -> int | None:
    if value is None:
        return None
    if isinstance(value, int):
        return value if 1500 < value < 2200 else None
    if isinstance(value, (list, tuple)) and value:
        return norm_year(value[0])
    if isinstance(value, dict):
        for key in ("date-parts", "year", "value"):
            if key in value:
                y = norm_year(value[key])
                if y:
                    return y
        return None
    m = _YEAR.search(str(value))
    return int(m.group(1)) if m else None


def as_list(value) -> list:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, tuple):
        return list(value)
    return [value]


def norm_authors(value) -> list:
    out = []
    for a in as_list(value):
        if isinstance(a, str):
            name = norm_text(a)
        elif isinstance(a, dict):
            given = norm_text(a.get("given") or a.get("firstName") or "")
            family = norm_text(a.get("family") or a.get("lastName") or a.get("name") or "")
            name = norm_text(f"{given} {family}") if (given or family) else norm_text(a.get("fullName") or "")
        else:
            name = norm_text(str(a))
        if name and name.lower() not in {x.lower() for x in out}:
            out.append(name)
    return out


# --------------------------------------------------------------------------
# record detection (schema-agnostic)
# --------------------------------------------------------------------------

TITLE_KEYS = ("title", "titles", "display_name", "article-title", "dc:title", "name",
              "article_title", "document_title", "title_primary", "paper_title")
DOI_KEYS = ("doi", "DOI", "Doi", "identifier_doi")
YEAR_KEYS = ("year", "issued", "published", "publication_year", "pub_year", "pubYear",
             "publicationyear", "yearOfPublication", "date", "published-print",
             "published-online", "created")
AUTH_KEYS = ("author", "authors", "authorString", "creator", "creators", "contributors")
# NOTE: "source" is not here on purpose - Crossref puts its own metadata source
# ("Crossref") in that field, and publishers put the deposition channel there.
VENUE_KEYS = ("container-title", "journal", "venue", "journal_title", "journalTitle",
              "container_title", "journal_name", "booktitle", "periodical")
ABS_KEYS = ("abstract", "description", "summary", "abstractText")
KW_KEYS = ("keyword", "keywords", "subject", "subjects", "concepts")


def _pick(d: dict, keys) -> object:
    for k in keys:
        if k in d and d[k] not in (None, "", [], {}):
            return d[k]
    lower = {str(k).lower(): v for k, v in d.items()}
    for k in keys:
        v = lower.get(k.lower())
        if v not in (None, "", [], {}):
            return v
    return None


def _first_title(value) -> str:
    if isinstance(value, list) and value:
        first = value[0]
        if isinstance(first, dict):
            return norm_text(first.get("title") or first.get("value") or "")
        return norm_text(first)
    if isinstance(value, dict):
        return norm_text(value.get("title") or value.get("value") or "")
    return norm_text(value)


def looks_like_record(obj) -> bool:
    if not isinstance(obj, dict):
        return False
    has_title = bool(_first_title(_pick(obj, TITLE_KEYS)))
    has_id = bool(norm_doi(norm_text(_pick(obj, DOI_KEYS) or "")))
    has_auth_year = bool(_pick(obj, AUTH_KEYS)) and bool(norm_year(_pick(obj, YEAR_KEYS)))
    if has_title and (has_id or has_auth_year or _pick(obj, VENUE_KEYS)):
        return True
    return has_id and (has_title or _pick(obj, ABS_KEYS))


def to_record(obj: dict, provenance: dict) -> dict | None:
    """Convert an arbitrary bibliographic dict into the canonical record."""
    title = _first_title(_pick(obj, TITLE_KEYS))
    raw_doi = norm_text(_pick(obj, DOI_KEYS) or "")
    doi = norm_doi(raw_doi)
    if raw_doi and not doi:
        return None  # supplementary / component DOI: not a standalone paper
    if not title and not doi:
        return None
    venue_raw = _pick(obj, VENUE_KEYS)
    if isinstance(venue_raw, list):
        venue = _first_title(venue_raw)
    elif isinstance(venue_raw, dict):
        venue = norm_text(venue_raw.get("title") or venue_raw.get("name") or "")
    else:
        venue = norm_text(venue_raw or "")
    if not venue:
        # preprints carry their server in institution[] rather than a container title
        inst = obj.get("institution")
        if isinstance(inst, list) and inst and isinstance(inst[0], dict):
            venue = norm_text(inst[0].get("name") or "")
    if not venue:
        # Europe PMC keeps the journal one level down
        info = obj.get("journalInfo") or {}
        inner = info.get("journal") if isinstance(info, dict) else None
        if isinstance(inner, dict):
            venue = norm_text(inner.get("title") or inner.get("medlineAbbreviation") or "")
        elif isinstance(info, dict):
            venue = norm_text(info.get("journalIssueId") if isinstance(info.get("journalIssueId"), str) else "")
    abstract = norm_text(_pick(obj, ABS_KEYS) or "")
    if abstract.lower().startswith(("abstract", "summary")):
        abstract = abstract.split(":", 1)[-1].strip() if ":" in abstract[:20] else abstract
    rec = {
        "doi": doi,
        "title": title,
        "authors": norm_authors(_pick(obj, AUTH_KEYS)),
        "year": norm_year(_pick(obj, YEAR_KEYS)),
        "venue": venue,
        "abstract": abstract[:4000],
        "keywords": [norm_text(k.get("display_name") if isinstance(k, dict) else k)
                     for k in as_list(_pick(obj, KW_KEYS))][:20],
        "type": norm_text(_pick(obj, ("type", "pubType", "publication_type", "genre")) or ""),
        "url": norm_text(_pick(obj, ("url", "link", "URL", "id")) or ""),
        "citations": to_int(_pick(obj, ("is-referenced-by-count", "citation_count",
                                        "cited_by_count", "citedby-count", "times_cited",
                                        "citedByCount"))),
        "provenance": provenance,
    }
    rec["keywords"] = [k for k in rec["keywords"] if k]
    return rec


SKIP_SUBTREES = {
    "reference", "references", "relation", "relations", "assertion", "assertions",
    "link", "links", "license", "licenses", "update-to", "editor", "editors",
    "funder", "funders", "institution", "institutions", "affiliation",
    "affiliations", "project", "grant", "grants", "issn", "isbn", "award",
    "review", "reviews", "rating", "event", "context", "domain", "prefix",
    "depositor", "owner", "content-domain", "journal-issue", "published-print",
    "published-online", "created", "deposited", "indexed", "issued",
}


def iter_records_in_json(node, provenance: dict, jsonpath: str = "$", depth: int = 0, sink=None):
    """Depth-first walk collecting any dict that looks like a bibliographic record."""
    if sink is None:
        sink = []
    if depth > 12:
        return sink
    if isinstance(node, dict):
        if looks_like_record(node):
            rec = to_record(node, dict(provenance, locator=jsonpath))
            corroborated = bool(rec and (rec.get("doi") or rec.get("authors") or rec.get("year") or rec.get("venue")))
            if rec and corroborated:
                sink.append(rec)
            # still descend: nested reference lists can hold more records
        for k, v in node.items():
            if str(k).lower() in SKIP_SUBTREES:
                continue
            iter_records_in_json(v, provenance, f"{jsonpath}.{k}", depth + 1, sink)
    elif isinstance(node, list):
        for i, v in enumerate(node[:5000]):
            iter_records_in_json(v, provenance, f"{jsonpath}[{i}]", depth + 1, sink)
    return sink


_ATOM_ENTRY = re.compile(r"<(entry|article|record)\b.*?</\1>", re.S | re.I)
_XML_TITLE = re.compile(r"<((?:\w+:)?title)\b[^>]*>(.*?)</\1>", re.S | re.I)
_XML_DOI = re.compile(r"<((?:\w+:)?doi|article-id[^>]*pub-id-type=\"doi\")\b[^>]*>(.*?)</\1>", re.S | re.I)
_TAGSTRIP = re.compile(r"<[^>]+>")


def iter_records_in_xml(text: str, provenance: dict) -> list:
    out = []
    blocks = _ATOM_ENTRY.findall(text)
    if blocks:
        for i, m in enumerate(_ATOM_ENTRY.finditer(text)):
            block = m.group(0)
            t = _XML_TITLE.search(block)
            d = _XML_DOI.search(block)
            rec = to_record(
                {"title": _TAGSTRIP.sub("", t.group(2)) if t else "",
                 "doi": _TAGSTRIP.sub("", d.group(2)) if d else "",
                 "issued": (re.search(r"<published>\s*<[^>]*>([^<]+)", block) or [None, None])[1]},
                dict(provenance, locator=f"entry[{i}]"),
            )
            if rec:
                out.append(rec)
    else:
        titles = [_TAGSTRIP.sub("", m.group(2)) for m in _XML_TITLE.finditer(text)]
        dois = [_TAGSTRIP.sub("", m.group(2)) for m in _XML_DOI.finditer(text)]
        for i in range(min(len(titles), max(len(dois), 1))):
            if i > 800:
                break
            rec = to_record(
                {"title": titles[i], "doi": dois[i] if i < len(dois) else ""},
                dict(provenance, locator=f"title[{i}]"),
            )
            if rec:
                out.append(rec)
    return out


def iter_records_in_csv(text: str, provenance: dict) -> list:
    out = []
    try:
        reader = csv.DictReader(io.StringIO(text))
        header = [h.strip().lower() for h in (reader.fieldnames or [])]
        if not {"title", "doi", "year", "authors"} & set(header):
            return out
        for i, row in enumerate(reader):
            if i > 5000:
                break
            rec = to_record(row, dict(provenance, locator=f"row[{i}]"))
            if rec:
                out.append(rec)
    except Exception as exc:  # noqa: BLE001 - malformed CSV must not abort a run
        eprint(f"WARN csv parse skipped ({provenance.get('file')}): {exc}")
    return out


# --------------------------------------------------------------------------
# ranking primitives
# --------------------------------------------------------------------------

STOPWORDS = set("""
a an the and or of in on for to with from by at as is are was were be been being
this that these those we our it its their they them than then which who whom whose
not no nor but if while about into over under between among during before after
can could may might must shall should will would do does did done has have had
""".split())

_CJK = re.compile(r"[\u4e00-\u9fff]")
_TOKEN = re.compile(r"[a-z0-9][a-z0-9\-]{1,}", re.I)


def tokenize(text: str) -> list:
    text = norm_text(text).lower()
    toks = _TOKEN.findall(text)
    # keep CJK character bigrams: cheap and dependency-free
    cjk = _CJK.findall(text)
    if cjk:
        run = "".join(cjk)
        toks.extend(run[i:i + 2] for i in range(len(run) - 1))
    return [t for t in toks if t not in STOPWORDS and len(t) > 1]


def content_terms(text: str) -> set:
    return set(tokenize(text))


def jaccard(a: set, b: set) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def similarity(a: str, b: str) -> float:
    """Cheap normalized similarity for duplicate review (difflib-free)."""
    ta, tb = tokenize(a), tokenize(b)
    if not ta or not tb:
        return 0.0
    return jaccard(set(ta), set(tb))


# --------------------------------------------------------------------------
# RIS / EndNote / BibTeX exports
# --------------------------------------------------------------------------

_RIS_TAGS = {
    "TI": "title", "T1": "title", "CT": "title", "BT": "title",
    "AU": "author", "A1": "author", "A2": "author",
    "PY": "year", "Y1": "year", "DA": "year",
    "JO": "venue", "JF": "venue", "T2": "venue", "JA": "venue", "J2": "venue",
    "DO": "doi", "AB": "abstract", "N2": "abstract",
    "KW": "keywords", "UR": "url", "M3": "type", "TY": "type",
}

_RIS_LINE = re.compile(r"^([A-Z][A-Z0-9])\s{1,2}-\s?(.*)$")


def iter_records_in_ris(text: str, provenance: dict) -> list:
    """RIS / EndNote tagged format: 'TY  - JOUR' ... 'ER  - '."""
    out, current, last_tag = [], {}, None
    for raw in text.splitlines():
        line = raw.rstrip()
        if not line:
            continue
        match = _RIS_LINE.match(line)
        if match:
            last_tag, value = match.group(1), match.group(2).strip()
            if last_tag == "TY":
                current = {}
            elif last_tag == "ER":
                rec = to_record(current, dict(provenance, locator="ris[%d]" % len(out)))
                if rec:
                    out.append(rec)
                current = {}
            elif last_tag in _RIS_TAGS and value:
                key = _RIS_TAGS[last_tag]
                if key in ("keywords", "author"):
                    current.setdefault(key, []).append(value)
                elif key not in current:
                    current[key] = value
        elif last_tag:
            key = _RIS_TAGS.get(last_tag)
            if key and key not in ("author", "keywords"):
                current[key] = (str(current.get(key, "")) + " " + line.strip()).strip()
    if current:
        rec = to_record(current, dict(provenance, locator="ris[%d]" % len(out)))
        if rec:
            out.append(rec)
    return out


_BIB_ENTRY = re.compile(r"@(\w+)\s*\{\s*([^,]*),([\s\S]*?)\n\s*\}", re.S)
_BIB_FIELD = re.compile(r"(\w+)\s*=\s*\{((?:[^{}]|\{[^{}]*\})*)\}", re.S)


def iter_records_in_bibtex(text: str, provenance: dict) -> list:
    """BibTeX: @article{key, field = {value}, ...}."""
    out = []
    for index, entry in enumerate(_BIB_ENTRY.finditer(text)):
        fields = {}
        for field in _BIB_FIELD.finditer(entry.group(3)):
            fields[field.group(1).lower()] = re.sub(r"[{}]", "", field.group(2)).strip()
        record = {
            "title": fields.get("title"),
            "doi": fields.get("doi"),
            "year": fields.get("year") or fields.get("date"),
            "venue": fields.get("journal") or fields.get("booktitle") or fields.get("publisher"),
            "author": [a.strip() for a in re.split(r"\band\b", fields.get("author") or "") if a.strip()],
            "abstract": fields.get("abstract"),
            "keywords": [k.strip() for k in re.split(r"[,;]", fields.get("keywords") or "") if k.strip()],
            "type": entry.group(1),
        }
        rec = to_record(record, dict(provenance, locator="bibtex[%d]" % index))
        if rec:
            out.append(rec)
    return out
