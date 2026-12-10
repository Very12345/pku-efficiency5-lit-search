#!/usr/bin/env python3
"""P0 - probe the official run directory and describe the case without guessing.

Reads /input (or --input), finds the case description, the declared output
contract, the constraints and every local material file. Prints a compact
summary to stdout and writes <work>/probe.json for later stages.

The probe never invents a field: anything it cannot find is reported as null
with the reason recorded in `notes`.

Usage:
  probe.py [--input /input] [--work /app/work] [--probe-out PATH]
Exit codes: 0 ok, 3 no case material found, 2 bad arguments.
"""

from __future__ import annotations

import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _common as C  # noqa: E402

QUESTION_KEYS = (
    "research_question", "researchQuestion", "question", "query", "topic",
    "objective", "goal", "task", "prompt", "user_query", "instruction",
    "research_topic", "title",
)
CONTRACT_KEYS = (
    "output_contract", "outputContract", "contract", "output_schema",
    "outputSchema", "result_schema", "expected_output", "expectedOutput",
    "required_fields", "result_contract",
)
CONSTRAINT_KEYS = (
    "constraints", "constraint", "scope", "limits", "requirements",
    "filters", "parameters", "config",
)
MATERIAL_KEYS = (
    "materials", "documents", "records", "seeds", "seed_papers", "papers",
    "references", "candidates", "corpus", "sources", "files",
)
YEAR_FROM = ("year_from", "start_year", "from_year", "min_year", "year_min", "date_from")
YEAR_TO = ("year_to", "end_year", "to_year", "max_year", "year_max", "date_to")
TOP_K = ("top_k", "topk", "k", "limit", "max_results", "maxResults", "n")

NATURAL_LEN = 40


def find_key(obj, keys, depth=0):
    """Return the first value whose key matches, searching breadth-first."""
    if depth > 6:
        return None
    if isinstance(obj, dict):
        lowered = {str(k).lower(): v for k, v in obj.items()}
        for k in keys:
            if k.lower() in lowered:
                v = lowered[k.lower()]
                if v not in (None, "", [], {}):
                    return v
        for v in obj.values():
            hit = find_key(v, keys, depth + 1)
            if hit is not None:
                return hit
    elif isinstance(obj, list):
        for v in obj[:20]:
            hit = find_key(v, keys, depth + 1)
            if hit is not None:
                return hit
    return None


def as_text(value):
    if value is None:
        return None
    if isinstance(value, str):
        return C.norm_text(value)
    if isinstance(value, list):
        parts = [as_text(v) for v in value[:8]]
        parts = [p for p in parts if p]
        return C.norm_text(" ".join(parts)) if parts else None
    if isinstance(value, dict):
        for key in ("text", "content", "value", "question", "description"):
            if key in value:
                return as_text(value[key])
        return None
    return C.norm_text(str(value))


def collect_natural_strings(node, sink, depth=0, path="$"):
    """Gather long human-language strings as a fallback question source."""
    if depth > 8 or len(sink) > 200:
        return
    if isinstance(node, dict):
        for k, v in node.items():
            key = str(k).lower()
            if key in ("abstract", "description", "notes", "readme", "summary", "task_md"):
                continue
            collect_natural_strings(v, sink, depth + 1, f"{path}.{k}")
    elif isinstance(node, list):
        for i, v in enumerate(node[:30]):
            collect_natural_strings(v, sink, depth + 1, f"{path}[{i}]")
    elif isinstance(node, str):
        s = C.norm_text(node)
        if len(s) >= NATURAL_LEN and " " in s:
            sink.append((path, s))


def parse_constraints(case, raw_constraints):
    found = {}
    src = raw_constraints if isinstance(raw_constraints, dict) else {}
    year_from = find_key(src, YEAR_FROM) or find_key(case, YEAR_FROM)
    year_to = find_key(src, YEAR_TO) or find_key(case, YEAR_TO)
    top_k = find_key(src, TOP_K) or find_key(case, TOP_K)
    if year_from is not None:
        found["year_from"] = C.norm_year(year_from)
    if year_to is not None:
        found["year_to"] = C.norm_year(year_to)
    if top_k is not None:
        try:
            found["top_k"] = int(top_k)
        except (TypeError, ValueError):
            pass
    for key in ("language", "lang", "document_type", "doc_type", "venue",
                "exclude", "must_include", "discipline", "field"):
        v = find_key(src, (key,))
        if v not in (None, "", [], {}):
            found[key] = v if isinstance(v, (list, dict, int, float)) else C.norm_text(v)
    return found


STAGE_KEYS = ("imports", "incremental_imports", "incremental_import_state", "import_state",
              "stages", "batches", "rounds", "snapshots", "waves", "ingestions")
STAGE_NAME = re.compile(r"(20\d{2})[-_.]?\d{2}[-_.]?\d{2}|(?:round|batch|import|stage|snapshot|wave|part)[-_.]?\d{1,3}", re.I)


def stage_evidence(case, files, input_dir):
    """Decide, cheaply, whether this input has any real import history to rebuild.

    The incremental stage must not run - and must not cost a tool call - on a case
    that arrived as a single snapshot.
    """
    found = []
    if isinstance(case, dict):
        for key in STAGE_KEYS:
            value = case.get(key)
            # a declaration only describes stages when it actually lists more than one
            count = len(value) if isinstance(value, (list, dict)) else 0
            if count >= 2:
                found.append(f"declared:{key}")
                break
    named = [f["path"] for f in files if STAGE_NAME.search(os.path.basename(f["path"]))]
    if len(named) >= 2:
        found.append(f"filename:{len(named)} files")
    embedded = 0
    for entry in files:
        if entry["ext"] != ".json":
            continue
        try:
            doc = C.read_json(os.path.join(input_dir, entry["path"].replace("/", os.sep)))
        except Exception:  # noqa: BLE001
            continue
        for holder in (doc, doc.get("provenance") if isinstance(doc, dict) else None,
                       doc.get("meta") if isinstance(doc, dict) else None):
            if isinstance(holder, dict) and any(
                    isinstance(holder.get(k), str) and re.search(r"20\d{2}", str(holder.get(k)))
                    for k in ("retrieved", "retrieved_at", "snapshot_date", "import_date", "as_of")):
                embedded += 1
                break
    # one file carrying a retrieval date is a single snapshot, not an import history
    if embedded >= 2:
        found.append(f"embedded-date:{embedded} files")
    return {"present": bool(found), "evidence": found}


def contract_shape(contract):
    """Describe the declared contract without interpreting its semantics."""
    if contract is None:
        return {"present": False, "kind": None, "fields": [], "raw": None}
    fields = []
    kind = None
    if isinstance(contract, list):
        kind = "list"
        for item in contract:
            if isinstance(item, str):
                fields.append(item)
            elif isinstance(item, dict):
                fields.extend(k for k in item.keys() if isinstance(k, str))
    elif isinstance(contract, dict):
        props = contract.get("properties") if isinstance(contract.get("properties"), dict) else None
        if props:
            kind = "json_schema"
            fields = list(props.keys())
        elif isinstance(contract.get("fields"), (list, dict)):
            kind = "fields"
            inner = contract["fields"]
            fields = list(inner.keys()) if isinstance(inner, dict) else [f for f in inner if isinstance(f, str)]
        else:
            kind = "object"
            fields = [k for k in contract.keys() if isinstance(k, str)]
    elif isinstance(contract, str):
        kind = "text"
        # a prose contract: only snake_case or camelCase tokens are field names,
        # otherwise ordinary English words would be mistaken for keys
        snake = re.findall(r"[a-z][a-z0-9]*(?:_[a-z0-9]+)+", contract)
        camel = re.findall(r"[a-z]+[A-Z][A-Za-z0-9]*", contract)
        fields = list(dict.fromkeys(snake + camel))[:60]
    return {"present": True, "kind": kind, "fields": fields, "raw": contract}


def main() -> None:
    ap = argparse.ArgumentParser(
        description="Probe the official input directory and describe the case.",
        epilog="Example: python3 scripts/probe.py --input /input --work /app/work",
    )
    ap.add_argument("--input", default="/input", help="official input directory (default /input)")
    ap.add_argument("--work", default="/app/work", help="scratch directory for intermediate evidence")
    ap.add_argument("--probe-out", default=None,
                    help="where to write probe.json (default <work>/probe.json); "
                         "--out is reserved for the deliverable that emit.py writes")
    args = ap.parse_args()

    work = C.ensure_dir(args.work)
    input_dir = C.resolve_input_dir(args.input)
    if input_dir != args.input:
        C.eprint(f"  note: {args.input} not found; using {input_dir}")
    if not os.path.isdir(input_dir):
        C.fail(C.EXIT_NODATA, f"input directory not found: {input_dir}",
               "pass --input pointing at the directory that holds case.json")

    files = []
    for rel in C.walk_files(input_dir):
        full = os.path.join(input_dir, rel.replace("/", os.sep))
        try:
            size = os.path.getsize(full)
        except OSError:
            continue
        files.append({"path": rel, "size": size, "ext": os.path.splitext(rel)[1].lower()})

    case = None
    case_path = None
    preferred = ["case.json", "input.json", "task.json", "case.yaml", "case.yml"]
    by_name = {os.path.basename(f["path"]).lower(): f["path"] for f in files}
    for name in preferred:
        if name in by_name:
            case_path = by_name[name]
            break
    if case_path is None:
        candidates = [f for f in files if f["ext"] in (".json", ".jsonl")]
        if candidates:
            case_path = candidates[0]["path"]

    if case_path:
        full = os.path.join(input_dir, case_path.replace("/", os.sep))
        try:
            case = C.read_json(full)
        except Exception as exc:  # noqa: BLE001 - a broken case must be reported, not crash
            C.eprint(f"WARN case json unreadable ({case_path}): {exc}")

    notes = []
    question = as_text(find_key(case, QUESTION_KEYS)) if case is not None else None
    if not question:
        sink = []
        if case is not None:
            collect_natural_strings(case, sink)
        if sink:
            sink.sort(key=lambda kv: len(kv[1]), reverse=True)
            question = sink[0][1]
            notes.append(f"question recovered from unstructured field {sink[0][0]}")
    if not question:
        notes.append("no research question detected; the skill must ask or abort rather than invent one")

    raw_constraints = find_key(case, CONSTRAINT_KEYS) if case is not None else None
    constraints = parse_constraints(case, raw_constraints) if case is not None else {}
    contract = contract_shape(find_key(case, CONTRACT_KEYS) if case is not None else None)
    materials = find_key(case, MATERIAL_KEYS) if case is not None else None
    material_count = len(materials) if isinstance(materials, (list, dict)) else 0

    readable = [f for f in files if f["ext"] in C.TEXT_EXT]
    binary = [f for f in files if f["ext"] in (".pdf", ".docx", ".xlsx", ".pptx", ".png", ".jpg", ".tif")]
    record_like = [f["path"] for f in files
                   if re.search(r"(crossref|europepmc|pubmed|openalex|arxiv|wos|scopus|response|cache|record|literature|bibli)",
                                f["path"], re.I)]

    if readable or binary:
        mode = "local"
    elif case is not None:
        mode = "case_only"
    else:
        mode = "empty"

    probe = {
        "skill_version": C.SKILL_VERSION,
        "probed_at": C.now_iso(),
        "input_dir": os.path.abspath(input_dir),
        "case_path": case_path,
        "case_id": (case.get("case_id") or case.get("id") or case.get("caseId")) if isinstance(case, dict) else None,
        "question": question,
        "constraints": constraints,
        "contract": contract,
        "files": files,
        "counts": {
            "files": len(files),
            "readable": len(readable),
            "binary": len(binary),
            "record_like_paths": len(record_like),
            "declared_materials": material_count,
        },
        "record_like_paths": record_like,
        "stage_evidence": stage_evidence(case, files, input_dir),
        "mode": mode,
        "network_policy": "disabled-by-default",
        "notes": notes,
    }
    out = args.probe_out or os.path.join(work, "probe.json")
    C.write_json(out, probe)

    C.banner("probe", "OK", {
        "mode": mode, "files": len(files), "readable": len(readable),
        "contract": "yes" if contract["present"] else "no",
        "question": "yes" if question else "no",
    })
    if not contract["present"]:
        C.eprint("  note: no output_contract declared; emit.py will use the documented default schema")
    if mode == "empty":
        C.eprint("  next: nothing to read - run emit.py with status=failed and record the reason")
    C.emit({
        "ok": True,
        "probe": out,
        "mode": mode,
        "case_id": probe["case_id"],
        "question_chars": len(question or ""),
        "contract_present": contract["present"],
        "stage_evidence": probe["stage_evidence"],
        "contract_fields": contract["fields"][:40],
        "counts": probe["counts"],
        "readable_files": [f["path"] for f in readable][:40],
        "binary_files": [f["path"] for f in binary][:20],
        "notes": notes,
    })


if __name__ == "__main__":
    main()
