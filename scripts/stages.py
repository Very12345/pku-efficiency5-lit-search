#!/usr/bin/env python3
"""P1b - reconstruct the local incremental import state.

The organiser's material can arrive in more than one import: an earlier snapshot
and a later one that repeats some records, adds others and updates a few. Merging
everything into one corpus throws that history away, and the reader can no longer
tell what arrived when, what was a duplicate, or which gap a later import closed.

This stage rebuilds that history **from the raw per-file observations** written by
`extract.py`, so every claim can be recomputed from the before/after records.

Ordering is only asserted when there is evidence for it. The evidence, and its
strength, is reported:
  declared   - the case file names its own imports/stages/rounds
  filename   - dates or sequence numbers in the file names
  embedded   - a retrieval timestamp inside the snapshot metadata
  mtime      - only with --allow-mtime; weak, and reported as weak
  none       - no ordering evidence; the run says so instead of guessing

Usage:
  stages.py --work /app/work [--input /input]
Exit codes: 0 ok, 3 extract.py has not run yet, 2 bad arguments.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _common as C  # noqa: E402

DECLARED_KEYS = (
    "imports", "incremental_imports", "incremental_import_state", "import_state",
    "stages", "batches", "rounds", "snapshots", "waves", "ingestions",
)
# key bibliographic fields: a difference here is a real metadata change
KEY_FIELDS = ("doi", "title", "year", "venue", "type")
# everything else we track can differ between sources without being a correction
OTHER_FIELDS = ("abstract_chars", "citations", "authors")

DATE_IN_NAME = re.compile(r"(20\d{2})[-_.]?(\d{2})[-_.]?(\d{2})")
SEQ_IN_NAME = re.compile(r"(?:round|batch|import|stage|snapshot|wave|part|v)[-_.]?(\d{1,3})", re.I)
EMBEDDED_KEYS = ("retrieved", "retrieved_at", "retrieval_date", "snapshot_date",
                 "import_date", "imported_at", "as_of", "date")


def declared_stages(case: dict) -> tuple:
    """Stages the case file names explicitly."""
    if not isinstance(case, dict):
        return [], None
    for key in DECLARED_KEYS:
        value = case.get(key)
        if isinstance(value, list) and value:
            stages = []
            for index, entry in enumerate(value, 1):
                if isinstance(entry, dict):
                    files = entry.get("files") or entry.get("paths") or entry.get("sources") or []
                    stages.append({
                        "id": str(entry.get("id") or entry.get("name") or f"s{index}"),
                        "label": str(entry.get("label") or entry.get("name") or f"import {index}"),
                        "files": [str(f) for f in files] if isinstance(files, list) else [],
                        "declared_date": str(entry.get("date") or entry.get("retrieved")
                                             or entry.get("at") or "") or None,
                    })
                elif isinstance(entry, str):
                    stages.append({"id": f"s{index}", "label": entry, "files": [], "declared_date": None})
            if stages:
                return stages, key
        if isinstance(value, dict) and value:
            stages = [{"id": str(k), "label": str(k),
                       "files": [str(f) for f in (v if isinstance(v, list) else [v])],
                       "declared_date": None}
                      for k, v in value.items()]
            return stages, key
    return [], None


def stage_from_name(name: str) -> tuple:
    date = DATE_IN_NAME.search(name)
    if date:
        return f"{date.group(1)}-{date.group(2)}-{date.group(3)}", "filename"
    seq = SEQ_IN_NAME.search(name)
    if seq:
        return f"{int(seq.group(1)):04d}", "filename"
    return None, None


def embedded_date(path: str) -> str | None:
    """A retrieval timestamp that belongs to the snapshot, not to a single record."""
    try:
        doc = C.read_json(path)
    except Exception:  # noqa: BLE001 - unreadable snapshots are reported elsewhere
        return None
    candidates = []
    if isinstance(doc, dict):
        for holder in (doc, doc.get("provenance"), doc.get("meta"), doc.get("retrieval")):
            if not isinstance(holder, dict):
                continue
            for key in EMBEDDED_KEYS:
                value = holder.get(key)
                if isinstance(value, str) and re.search(r"20\d{2}", value):
                    candidates.append(value)
    return sorted(candidates)[-1] if candidates else None


def build_stages(input_dir: str, files: list, case: dict, allow_mtime: bool = False) -> tuple:
    """Return (stages, basis, confidence, notes)."""
    stages, declared_key = declared_stages(case)
    if stages:
        files_by_stage = {s["id"]: set(s["files"]) for s in stages}
        for rel in files:
            for sid, owned in files_by_stage.items():
                if rel in owned or any(rel.startswith(o.rstrip("/") + "/") for o in owned):
                    break
            else:
                for s in stages:
                    if not s["files"]:
                        s["files"].append(rel)
                        break
        return stages, f"declared:{declared_key}", "high", \
            ["stage order and membership come from the case file" if declared_key else ""]

    named = {}
    for rel in files:
        token, how = stage_from_name(os.path.basename(rel))
        if token:
            named.setdefault(token, []).append(rel)

    if len(named) >= 2:
        ordered = sorted(named.items(), key=lambda kv: kv[0])
        stages = [{"id": f"s{i}", "label": tok, "files": sorted(rels), "declared_date": None}
                  for i, (tok, rels) in enumerate(ordered, 1)]
        return stages, "filename", "medium", []

    embedded = {}
    for rel in files:
        value = embedded_date(os.path.join(input_dir, rel.replace("/", os.sep)))
        if value:
            embedded.setdefault(value[:19], []).append(rel)
    if len(embedded) >= 2:
        ordered = sorted(embedded.items())
        stages = [{"id": f"s{i}", "label": tok, "files": sorted(rels), "declared_date": tok}
                  for i, (tok, rels) in enumerate(ordered, 1)]
        return stages, "embedded-date", "medium", []
    if embedded and len(files) > len(next(iter(embedded.values()))):
        return ([{"id": "s1", "label": "all material", "files": sorted(files), "declared_date": None}],
                "none", "none",
                ["one file carries a retrieval timestamp but the others do not, so the imports cannot be ordered"])

    if allow_mtime and len(files) >= 2:
        stamped = []
        for rel in files:
            full = os.path.join(input_dir, rel.replace("/", os.sep))
            try:
                stamped.append((os.path.getmtime(full), rel))
            except OSError:
                continue
        if len(stamped) == len(files):
            stamped.sort()
            stages = [{"id": f"s{i}", "label": rel, "files": [rel], "declared_date": None}
                      for i, (_, rel) in enumerate(stamped, 1)]
            return stages, "mtime", "low", \
                ["file modification times are a weak proxy for import order; treat the order as unconfirmed"]

    note = ("no declared imports, no stage-like file names and no snapshot timestamps: "
            "the material is treated as a single import and no arrival order is claimed")
    if not allow_mtime:
        note += ("; file modification times were deliberately not used, because a copy or a "
                 "checkout reorders them (pass --allow-mtime to use them anyway)")
    return ([{"id": "s1", "label": "all material", "files": sorted(files), "declared_date": None}],
            "none", "none", [note])


def _norm_value(value):
    """Compare values by meaning, not by spacing or capitalisation."""
    if isinstance(value, str):
        return re.sub(r"[^0-9a-z一-鿿]+", "", value.lower())
    if isinstance(value, list):
        return [_norm_value(v) for v in value]
    return value


def classify_change(field: str, first_value, last_value) -> dict | None:
    """Describe a change, or return None when it is only formatting."""
    if _norm_value(first_value) == _norm_value(last_value):
        if first_value != last_value:
            return {"field": field, "kind": "cosmetic",
                    "from": first_value, "to": last_value}
        return None
    if first_value in (None, "", [], 0) and last_value not in (None, "", [], 0):
        return {"field": field, "kind": "enriched", "from": first_value, "to": last_value}
    if last_value in (None, "", [], 0) and first_value not in (None, "", [], 0):
        return {"field": field, "kind": "dropped", "from": first_value, "to": last_value}
    return {"field": field, "kind": "changed", "from": first_value, "to": last_value}


def record_status(observations: list, stage_order: list, initial_stage: str) -> dict:
    """Per record: first seen, last seen, and what changed between stages."""
    ordered = sorted(observations, key=lambda o: stage_order.index(o["stage"]))
    first, last = ordered[0], ordered[-1]
    changes, cosmetic = [], []
    for field in KEY_FIELDS + OTHER_FIELDS:
        if field == "authors":
            first_value = first["fields"].get("authors") or []
            last_value = last["fields"].get("authors") or []
        else:
            first_value = first["fields"].get(field)
            last_value = last["fields"].get(field)
        change = classify_change(field, first_value, last_value)
        if change is None:
            continue
        change["key_field"] = field in KEY_FIELDS
        change["stage"] = last["stage"]
        (cosmetic if change["kind"] == "cosmetic" else changes).append(change)

    substantive = [c for c in changes]
    key_changes = [c for c in substantive if c["key_field"]]
    if len(ordered) == 1:
        status = "initial" if first["stage"] == initial_stage else "added"
        subtype = None
    elif not substantive:
        status, subtype = "duplicate", ("cosmetic_difference" if cosmetic else None)
    else:
        status = "updated"
        if key_changes:
            subtype = "key_change"
        elif all(c["kind"] == "enriched" for c in substantive):
            subtype = "enrichment"
        else:
            subtype = "source_variance"
    return {
        "key": first["key"],
        "doi": last["fields"].get("doi") or first["fields"].get("doi") or "",
        "title": last["fields"].get("title") or first["fields"].get("title") or "",
        "first_seen": first["stage"],
        "last_seen": last["stage"],
        "observations": len(ordered),
        "files": sorted({o["file"] for o in ordered}),
        "status": status,
        "update_subtype": subtype,
        "changes": substantive,
        "formatting_only": [c["field"] for c in cosmetic],
    }


def main() -> None:
    ap = argparse.ArgumentParser(
        description="Reconstruct the local incremental import state from raw observations.",
        epilog="Example: python3 scripts/stages.py --work /app/work",
    )
    ap.add_argument("--input", default="/input")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out", default=None, help="default <work>/incremental.json")
    ap.add_argument("--allow-mtime", action="store_true",
                    help="permit file modification time as a last-resort ordering signal "
                         "(weak: a copy or a checkout reorders it)")
    args = ap.parse_args()

    work = C.ensure_dir(args.work)
    obs_path = os.path.join(work, "observations.jsonl")
    if not os.path.isfile(obs_path):
        C.fail(C.EXIT_NODATA, "observations.jsonl missing",
               "run scripts/extract.py first (it writes the pre-merge observations)")
    observations = C.read_jsonl(obs_path)
    probe = C.read_json(os.path.join(work, "probe.json")) if os.path.isfile(os.path.join(work, "probe.json")) else {}

    case = {}
    case_path = probe.get("case_path")
    if case_path:
        full = os.path.join(probe.get("input_dir", args.input), str(case_path).replace("/", os.sep))
        if os.path.isfile(full):
            try:
                case = C.read_json(full)
            except Exception:  # noqa: BLE001
                case = {}

    evidence = (probe.get("stage_evidence") or {})
    if not evidence.get("present"):
        # no declared imports, no dated file names, no snapshot timestamps: there is no
        # import history to rebuild, so the stage does nothing and leaves no artefact
        C.banner("stages", "OK", {"loaded": "no"}, "single snapshot; incremental stage skipped")
        C.emit({"ok": True, "loaded": False, "reason": "no stage evidence in the input",
                "note": "the incremental stage is only loaded when the material shows imports"})
        return

    files = sorted({o["file"] for o in observations}) or list(probe.get("readable_files") or [])
    stages, basis, confidence, notes = build_stages(
        probe.get("input_dir", args.input), files, case, allow_mtime=args.allow_mtime)
    notes = [n for n in notes if n]

    stage_of_file = {}
    for stage in stages:
        for rel in stage["files"]:
            stage_of_file[rel] = stage["id"]
    for rel in files:
        stage_of_file.setdefault(rel, stages[0]["id"] if stages else "s1")

    stage_order = [s["id"] for s in stages]
    for obs in observations:
        obs["stage"] = stage_of_file.get(obs["file"], stage_order[0] if stage_order else "s1")

    grouped: dict = {}
    for obs in observations:
        grouped.setdefault(obs["key"], []).append(obs)
    initial_stage = stage_order[0] if stage_order else "s1"
    records = [record_status(g, stage_order, initial_stage) for g in grouped.values() if g]

    deltas = []
    for stage in stages:
        sid = stage["id"]
        added = [r for r in records if r["status"] == "added" and r["first_seen"] == sid]
        revisited = [r for r in records if r["observations"] > 1 and r["last_seen"] == sid]
        deltas.append({
            "stage": sid,
            "label": stage["label"],
            "files": stage["files"],
            "added": [{"doi": r["doi"], "title": r["title"][:90]} for r in added],
            "duplicated": [{"doi": r["doi"], "title": r["title"][:90]}
                           for r in revisited if r["status"] == "duplicate"],
            "updated": [{"doi": r["doi"], "title": r["title"][:90],
                         "subtype": r["update_subtype"], "changes": r["changes"]}
                        for r in revisited if r["status"] == "updated"],
        })

    counts = {}
    for rec in records:
        counts[rec["status"]] = counts.get(rec["status"], 0) + 1

    incremental = {
        "skill_version": C.SKILL_VERSION,
        "computed_at": C.now_iso(),
        "ordering_basis": basis,
        "ordering_confidence": confidence,
        "ordering_notes": notes,
        "no_ordering_evidence": basis == "none",
        "stage_count": len(stages),
        "stages": stages,
        "stage_deltas": deltas,
        "record_status_counts": counts,
        "records": sorted(records, key=lambda r: (stage_order.index(r["first_seen"]), r["doi"] or r["title"])),
        "recomputable_from": "work/observations.jsonl (one row per record per source file, pre-merge)",
    }

    out = args.out or os.path.join(work, "incremental.json")
    C.write_json(out, incremental)

    summary = {
        "ordering_basis": basis,
        "ordering_confidence": confidence,
        "stages": len(stages),
        "added_later": sum(len(d["added"]) for d in deltas[1:]),
        "duplicated": counts.get("duplicate", 0),
        "updated": counts.get("updated", 0),
        "initial": counts.get("initial", 0),
    }
    C.banner("stages", "OK", summary)
    if basis == "none":
        C.eprint("  note: no ordering evidence in the material; the run reports a single import and claims no arrival order")
    C.emit({"ok": True, "incremental": out, **summary,
            "stage_deltas": [{"stage": d["stage"], "label": d["label"],
                              "added": len(d["added"]), "duplicated": len(d["duplicated"]),
                              "updated": len(d["updated"])} for d in deltas],
            "notes": notes})


if __name__ == "__main__":
    main()
