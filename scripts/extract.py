#!/usr/bin/env python3
"""P1 - harvest bibliographic records from the official materials, then merge.

Only the files that the official run directory really provides are used as
evidence. Every record keeps the file, locator, file hash and extraction time
it came from, so a reviewer can reopen the source and check it.

Duplicate handling keeps conflicts instead of silently overwriting them.

Usage:
  extract.py --input /input --work /app/work
Exit codes: 0 ok (including zero records), 3 probe.json missing, 2 bad args.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _common as C  # noqa: E402

PDF_TEXT_LIMIT = 40_000
_DOI_SHAPE = re.compile(r"^10\.\d{4,9}/[^\s]+$")


def provenance_for(input_dir: str, rel: str) -> dict:
    full = os.path.join(input_dir, rel.replace("/", os.sep))
    try:
        digest = C.sha256_bytes(C.read_bytes(full, limit=4 * 1024 * 1024))
    except OSError:
        digest = ""
    return {"file": rel, "sha256": digest, "extracted_at": C.now_iso()}


def _pdf_text_via_binary(path: str) -> tuple:
    exe = shutil.which("pdftotext")
    if not exe:
        return None, "pdftotext not on PATH"
    try:
        proc = subprocess.run([exe, "-q", "-l", "8", path, "-"],
                              capture_output=True, timeout=90)
    except (OSError, subprocess.SubprocessError) as exc:
        return None, f"pdftotext failed: {exc}"
    if proc.returncode != 0:
        return None, f"pdftotext exit {proc.returncode}"
    return proc.stdout.decode("utf-8", errors="replace")[:PDF_TEXT_LIMIT], None


def _pdf_text_via_python(path: str) -> tuple:
    """Fall back to whichever PDF reader the image happens to ship."""
    for module_name in ("pypdf", "PyPDF2", "fitz", "pdfminer.high_level"):
        try:
            module = __import__(module_name, fromlist=["_"])
        except Exception:  # noqa: BLE001 - absent readers are normal
            continue
        try:
            if module_name == "fitz":
                doc = module.open(path)
                text = "\n".join(page.get_text() for page in doc[:8])
                doc.close()
            elif module_name == "pdfminer.high_level":
                text = module.extract_text(path, maxpages=8)
            else:
                reader = module.PdfReader(path)
                text = "\n".join((page.extract_text() or "") for page in reader.pages[:8])
            if text and text.strip():
                return text[:PDF_TEXT_LIMIT], None
        except Exception as exc:  # noqa: BLE001
            return None, f"{module_name} failed: {exc}"
    return None, "no PDF text extractor available"


def records_from_pdf(path: str) -> tuple:
    """Extract PDF text with whatever real extractor exists; never guess content."""
    reasons = []
    for backend in (_pdf_text_via_binary, _pdf_text_via_python):
        text, reason = backend(path)
        if text:
            return text, None
        reasons.append(reason)
    return None, " | ".join(reasons)


def records_from_pdf_text(text: str, prov: dict) -> list:
    """Pull DOI + title candidates out of raw PDF text, flagged as low confidence."""
    out = []
    seen = set()
    for m in re.finditer(r"(10\.\d{4,9}/[^\s,;\)\]\"']{4,})", text):
        doi = C.norm_doi(m.group(1))
        if not doi or doi in seen:
            continue
        seen.add(doi)
        window = text[max(0, m.start() - 400):m.start()]
        lines = [C.norm_text(x) for x in window.splitlines()[-6:]]
        title = ""
        for line in reversed(lines):
            if 25 <= len(line) <= 300 and not re.search(r"(https?://|©|copyright|licen[cs]e)", line, re.I):
                title = line
                break
        out.append({
            "doi": doi, "title": title, "authors": [], "year": None,
            "venue": "", "abstract": "", "keywords": [], "type": "pdf-mention", "url": "",
            "provenance": dict(prov, locator=f"pdf:{m.start()}", confidence="low"),
        })
    return out


def load_file(input_dir: str, rel: str) -> tuple:
    """Return (records, unreadable_reason)."""
    full = os.path.join(input_dir, rel.replace("/", os.sep))
    ext = os.path.splitext(rel)[1].lower()
    prov = provenance_for(input_dir, rel)

    if ext == ".pdf":
        text, err = records_from_pdf(full)
        if text is None:
            return [], err
        return records_from_pdf_text(text, dict(prov, confidence="low")), None

    try:
        raw = C.read_text(full)
    except OSError as exc:
        return [], f"read failed: {exc}"

    if ext in (".json",):
        try:
            doc = C.read_json(full)
        except Exception as exc:  # noqa: BLE001
            return [], f"json parse failed: {exc}"
        return C.iter_records_in_json(doc, prov), None

    if ext in (".jsonl", ".ndjson"):
        out = []
        for i, line in enumerate(raw.splitlines()):
            line = line.strip()
            if not line:
                continue
            try:
                doc = json.loads(line)
            except Exception:  # noqa: BLE001
                continue
            out.extend(C.iter_records_in_json(doc, dict(prov, locator=f"line[{i}]")))
        return out, None

    if ext in (".csv", ".tsv"):
        return C.iter_records_in_csv(raw, prov), None

    if ext in (".xml",):
        return C.iter_records_in_xml(raw, prov), None

    if ext in (".ris", ".enw", ".nbib"):
        return C.iter_records_in_ris(raw, prov), None

    if ext in (".bib", ".bibtex"):
        return C.iter_records_in_bibtex(raw, prov), None

    if ext in (".md", ".txt", ".yaml", ".yml"):
        return [], None  # prose/yaml: evidence only, no records expected
    return [], "unsupported text type (kept as evidence only)"


def record_key(rec: dict) -> str:
    if rec.get("doi"):
        return "doi:" + rec["doi"]
    fp = C.title_fingerprint(rec.get("title") or "")
    return "title:" + fp if fp else ""


def observation_of(rec: dict, rel: str) -> dict:
    """Freeze the metadata of one record as it appeared in one file."""
    fields = {
        "doi": rec.get("doi") or "",
        "title": rec.get("title") or "",
        "year": rec.get("year"),
        "venue": rec.get("venue") or "",
        "authors": rec.get("authors") or [],
        "type": rec.get("type") or "",
        "citations": rec.get("citations"),
        "abstract_chars": len(rec.get("abstract") or ""),
        "keywords": rec.get("keywords") or [],
    }
    canonical = json.dumps({k: fields[k] for k in sorted(fields)}, ensure_ascii=False, sort_keys=True)
    prov = rec.get("provenance") or {}
    return {
        "key": record_key(rec),
        "fingerprint": C.title_fingerprint(fields["title"]),
        "file": rel,
        "locator": prov.get("locator"),
        "file_sha256": prov.get("sha256"),
        "fields": fields,
        "content_hash": C.sha256_bytes(canonical.encode("utf-8"))[:16],
    }


def completeness(rec: dict) -> int:
    return sum(bool(rec.get(k)) for k in ("doi", "title", "authors", "year", "venue", "abstract"))


def merge_group(group: list) -> dict:
    """Merge duplicates, preferring the most complete record, keeping conflicts."""
    # most complete first; on a tie prefer a record that is not low-confidence
    group = sorted(
        group,
        key=lambda r: (completeness(r), 0 if r.get("provenance", {}).get("confidence") == "low" else 1),
        reverse=True,
    )
    best = dict(group[0])
    provenance = []
    conflicts = []
    for rec in group:
        provenance.append(rec.get("provenance"))
    for field in ("title", "year", "venue", "doi"):
        values = []
        for rec in group:
            v = rec.get(field)
            if v in (None, "", []):
                continue
            key = C.title_fingerprint(v) if field == "title" else C.norm_text(str(v)).lower()
            if key not in [C.title_fingerprint(x) if field == "title" else C.norm_text(str(x)).lower() for x in values]:
                values.append(v)
        if len(values) > 1:
            conflicts.append({"field": field, "values": values, "kept": best.get(field)})
    merged = dict(best)
    merged["provenance"] = [p for p in provenance if p]
    merged["sources"] = sorted({p.get("file") for p in provenance if p and p.get("file")})
    merged["merged_from"] = len(group)
    merged["conflicts"] = conflicts
    matched = [k for k in ("doi", "title", "authors", "year", "venue", "abstract") if merged.get(k)]
    merged["metadata_confidence"] = (
        "high" if {"doi", "title", "year", "venue"} <= set(matched)
        else "medium" if {"title", "year"} <= set(matched)
        else "low"
    )
    if not merged.get("doi"):
        merged["doi_status"] = "missing_but_sourced" if merged.get("sources") else "missing"
    elif _DOI_SHAPE.match(merged.get("doi", "")):
        merged["doi_status"] = "well_formed"
    else:
        merged["doi_status"] = "malformed"
    return merged


def main() -> None:
    ap = argparse.ArgumentParser(
        description="Harvest and merge bibliographic records from the official materials.",
        epilog="Example: python3 scripts/extract.py --input /input --work /app/work",
    )
    ap.add_argument("--input", default="/input")
    ap.add_argument("--work", default="/app/work")
    args = ap.parse_args()

    work = C.ensure_dir(args.work)
    probe_path = os.path.join(work, "probe.json")
    if not os.path.isfile(probe_path):
        C.fail(C.EXIT_NODATA, "probe.json missing", "run scripts/probe.py first")
    probe = C.read_json(probe_path)
    input_dir = args.input if os.path.isdir(args.input) else probe.get("input_dir", args.input)
    if input_dir != args.input:
        C.eprint(f"  note: {args.input} not found; using {input_dir} from probe.json")

    all_records, unreadable, per_file, observations = [], [], {}, []
    for entry in probe["files"]:
        rel = entry["path"]
        recs, err = load_file(input_dir, rel)
        per_file[rel] = {"records": len(recs), "error": err}
        if err:
            unreadable.append({"file": rel, "reason": err})
        for rec in recs:
            observations.append(observation_of(rec, rel))
        all_records.extend(recs)

    groups: dict = {}
    for rec in all_records:
        k = record_key(rec)
        if not k:
            continue
        groups.setdefault(k, []).append(rec)

    merged = [merge_group(g) for g in groups.values()]
    merged.sort(key=lambda r: (completeness(r), bool(r.get("doi"))), reverse=True)

    records_path = os.path.join(work, "records.jsonl")
    C.write_jsonl(records_path, merged)

    # One row per (record, source file) BEFORE merging. The incremental-state stage
    # recomputes what was added, duplicated or updated from these raw observations,
    # so its claims can be checked against the files rather than trusted.
    observations_path = os.path.join(work, "observations.jsonl")
    C.write_jsonl(observations_path, observations)

    evidence_path = os.path.join(work, "evidence.jsonl")
    C.write_jsonl(evidence_path, [
        {"kind": "source_file", "path": f["path"], "size": f["size"],
         "records": per_file[f["path"]]["records"], "error": per_file[f["path"]]["error"]}
        for f in probe["files"]
    ])

    stats = {
        "raw_records": len(all_records),
        "unique_records": len(merged),
        "duplicate_groups": sum(1 for g in groups.values() if len(g) > 1),
        "conflicts": sum(1 for r in merged if r.get("conflicts")),
        "with_doi": sum(1 for r in merged if r.get("doi")),
        "doi_missing_but_sourced": sum(1 for r in merged if r.get("doi_status") == "missing_but_sourced"),
        "high_confidence": sum(1 for r in merged if r.get("metadata_confidence") == "high"),
        "unreadable_files": len(unreadable),
        "observations": len(observations),
    }
    coverage = {
        "stage": "extract",
        "files_seen": len(probe["files"]),
        "files_with_records": sum(1 for v in per_file.values() if v["records"]),
        "unreadable": unreadable,
        "stats": stats,
        "policy": "records originate only from files present in the official input directory",
    }
    C.write_json(os.path.join(work, "coverage_extract.json"), coverage)

    C.banner("extract", "OK", stats)
    if unreadable:
        C.eprint(f"  note: {len(unreadable)} file(s) unreadable - listed in coverage_extract.json")
    C.emit({"ok": True, "records": records_path, "stats": stats,
            "unreadable": unreadable[:10],
            "sample_titles": [r["title"][:80] for r in merged[:5]]})


if __name__ == "__main__":
    main()
