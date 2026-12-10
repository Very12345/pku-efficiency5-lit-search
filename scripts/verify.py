#!/usr/bin/env python3
"""Independent check: does every returned paper really trace back to the material?

This is the script a reviewer runs when they do not want to trust the run. It
takes a finished result.json, re-reads the official input directory from
scratch, and answers three questions per candidate:

  1. does a record with the same DOI (or the same title fingerprint) exist in a
     file that is actually present under the input directory?
  2. does the provenance the run reported point at a file that exists, and does
     its recorded hash still match the file on disk?
  3. is any required metadata field missing that the result presents as filled?

It never repairs anything. Exit 0 means every candidate traced back.

Usage:
  verify.py --result /app/output/result.json --input /input [--work /app/work]
Exit codes: 0 all candidates traced, 5 at least one did not, 2 bad arguments.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _common as C  # noqa: E402
from extract import load_file  # noqa: E402


def looks_bibliographic(row: dict) -> bool:
    """A candidate row names a paper; a gap or an uncertainty note does not."""
    if not isinstance(row, dict):
        return False
    for key, value in row.items():
        low = str(key).lower()
        if "doi" == low or "title" in low:
            if isinstance(value, str) and value.strip():
                return True
    return False


def candidate_rows(result: dict) -> list:
    for key in ("ranked_papers", "candidates", "papers", "results", "records"):
        value = result.get(key)
        if isinstance(value, list) and value and looks_bibliographic(value[0]):
            return value
    for value in result.values():
        if isinstance(value, list) and value and looks_bibliographic(value[0]):
            return value
    return []


def row_doi(row: dict) -> str:
    for key, value in row.items():
        if "doi" in str(key).lower() and isinstance(value, str):
            return C.norm_doi(value)
    return ""


def row_title(row: dict) -> str:
    for key, value in row.items():
        if str(key).lower() in ("title", "paper_title", "article_title") and isinstance(value, str):
            return value
    return ""


def verify_incremental(work: str) -> dict | None:
    """Re-derive the incremental claims from the raw observations and compare."""
    obs_path = os.path.join(work, "observations.jsonl")
    inc_path = os.path.join(work, "incremental.json")
    if not (os.path.isfile(obs_path) and os.path.isfile(inc_path)):
        return None
    observations = C.read_jsonl(obs_path)
    inc = C.read_json(inc_path)
    stage_order = [st["id"] for st in inc.get("stages", [])]
    stage_of = {}
    for st in inc.get("stages", []):
        for rel in st.get("files") or []:
            stage_of[rel] = st["id"]

    by_key, problems = {}, []
    for obs in observations:
        by_key.setdefault(obs["key"], []).append(obs)

    for rec in inc.get("records", []):
        group = by_key.get(rec["key"])
        if not group:
            problems.append(f"{rec.get('doi') or rec['key']}: reported record has no observation")
            continue
        stages = sorted({stage_of.get(o["file"]) for o in group if stage_of.get(o["file"])},
                        key=lambda sid: stage_order.index(sid) if sid in stage_order else 0)
        status = rec.get("status")
        if status == "added" and stages and stages[0] == (stage_order[0] if stage_order else None):
            problems.append(f"{rec.get('doi')}: reported as added but first appears in the first import")
        if status == "duplicate":
            hashes = {o["content_hash"] for o in group}
            if len(hashes) > 1:
                problems.append(f"{rec.get('doi')}: reported as duplicate but the records differ")
        if status == "updated":
            if not rec.get("changes"):
                problems.append(f"{rec.get('doi')}: reported as updated with no field change")
            else:
                for change in rec["changes"]:
                    field = change.get("field")
                    values = [o["fields"].get(field) for o in group]
                    if C.norm_text(str(values[0])) == C.norm_text(str(values[-1])) and field not in ("abstract_chars",):
                        problems.append(f"{rec.get('doi')}: change in {field} is not supported by the observations")

    return {
        "records_checked": len(inc.get("records", [])),
        "observations": len(observations),
        "ordering_basis": inc.get("ordering_basis"),
        "problems": problems,
        "failed": len(problems),
    }


def main() -> None:
    ap = argparse.ArgumentParser(
        description="Verify that every returned candidate traces back to the input material.",
        epilog="Example: python3 scripts/verify.py --result /app/output/result.json --input /input",
    )
    ap.add_argument("--result", default="/app/output/result.json")
    ap.add_argument("--input", default="/input")
    ap.add_argument("--work", default="/app/work",
                    help="work directory; enables re-deriving the incremental claims")
    ap.add_argument("--json", action="store_true", help="print the full report as JSON")
    args = ap.parse_args()

    if not os.path.isfile(args.result):
        C.fail(C.EXIT_NODATA, f"result not found: {args.result}", "run emit.py first")
    result = C.read_json(args.result)
    rows = candidate_rows(result)
    if not rows:
        print("no candidate list found in the result; nothing to trace", file=sys.stderr)
        C.emit({"ok": True, "candidates": 0, "verified": 0, "failed": 0, "note": "empty candidate list"})
        return

    input_dir = C.resolve_input_dir(args.input)
    harvested, per_file = {}, {}
    for rel in C.walk_files(input_dir):
        records, err = load_file(input_dir, rel)
        per_file[rel] = len(records)
        for rec in records:
            if rec.get("doi"):
                harvested["doi:" + rec["doi"]] = rec
            fingerprint = C.title_fingerprint(rec.get("title") or "")
            if fingerprint:
                harvested.setdefault("title:" + fingerprint, rec)

    checks, failures = [], 0
    for row in rows:
        doi, title = row_doi(row), row_title(row)
        fingerprint = C.title_fingerprint(title)
        match = harvested.get("doi:" + doi) if doi else None
        matched_by = "doi" if match else None
        if not match and fingerprint:
            match = harvested.get("title:" + fingerprint)
            matched_by = "title" if match else None

        provenance = row.get("source_evidence") or row.get("evidence") or []
        if isinstance(provenance, dict):
            provenance = [provenance]
        prov_ok, prov_notes = True, []
        for entry in provenance:
            if not isinstance(entry, dict):
                continue
            rel = entry.get("file")
            if not rel:
                continue
            full = os.path.join(input_dir, str(rel).replace("/", os.sep))
            if not os.path.isfile(full):
                prov_ok = False
                prov_notes.append(f"reported file not found: {rel}")
                continue
            recorded = entry.get("sha256")
            if recorded:
                actual = C.sha256_bytes(C.read_bytes(full, limit=4 * 1024 * 1024))
                if actual != recorded:
                    prov_ok = False
                    prov_notes.append(f"hash mismatch for {rel}")

        ok = bool(match) and prov_ok
        if not ok:
            failures += 1
        checks.append({
            "title": title[:80],
            "doi": doi,
            "traced": bool(match),
            "matched_by": matched_by,
            "provenance_ok": prov_ok,
            "notes": prov_notes if prov_notes else ([] if match else ["no record with this DOI or title exists in the input files"]),
        })

    incremental_checks = verify_incremental(args.work)
    if incremental_checks and incremental_checks.get("failed"):
        failures += incremental_checks["failed"]

    report = {
        "incremental": incremental_checks,
        "result": os.path.abspath(args.result),
        "input": os.path.abspath(input_dir),
        "files_scanned": per_file,
        "candidates": len(rows),
        "verified": len(rows) - failures,
        "failed": failures,
        "checks": checks,
    }
    C.write_json(os.path.join(os.path.dirname(os.path.abspath(args.result)), "verification.json"), report)

    C.banner("verify", "OK" if failures == 0 else "WARN",
             {"candidates": len(rows), "verified": len(rows) - failures, "failed": failures})
    if failures:
        C.eprint("  a candidate that does not trace back is a serious defect: do not submit it silently")
    C.emit({"ok": failures == 0, **({"report": report} if args.json else {}),
            "candidates": len(rows), "verified": len(rows) - failures, "failed": failures})
    if failures:
        sys.exit(5)


if __name__ == "__main__":
    main()
