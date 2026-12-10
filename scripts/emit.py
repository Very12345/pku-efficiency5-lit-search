#!/usr/bin/env python3
"""P3 - render result.json against the declared output contract.

The result file contains only the keys the case allows. Everything that is
worth keeping but is not an allowed key goes to separate evidence files next to
it, never smuggled into result.json.

If the case declares no contract at all, a documented default schema is used and
that decision is recorded in contract_resolution.json instead of being hidden.

Usage:
  emit.py --work /app/work --out /app/output/result.json [--check]
Exit codes: 0 ok, 3 upstream artefacts missing, 5 contract violation, 2 bad args.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _common as C  # noqa: E402

DEFAULT_CONTRACT = {
    "case_id": "identifier of the case that produced this result",
    "status": "success | partial | failed",
    "question": "the research question as understood",
    "candidates": "ranked candidate literature with metadata and relevance evidence",
    "queries": "queries actually executed",
    "coverage": "what was covered, what failed and why",
    "omissions": "known gaps and their impact",
    "uncertainty": "statements this run cannot support",
}

# canonical bag -> keywords that identify it in a contract field name
FIELD_HINTS = {
    "case_id": ("case_id", "caseid", "case", "instance", "id"),
    "status": ("status", "state", "outcome", "run_status"),
    "question": ("question", "research_question", "topic", "query_text", "objective"),
    "candidates": ("candidates", "papers", "articles", "results", "records", "literature",
                   "items", "references", "documents", "hits", "retrieved", "entries",
                   "publications", "shortlist", "top_papers", "ranked", "findings",
                   "selection", "picks", "matches"),
    "queries": ("queries", "query_log", "query_plan", "search_log", "searches", "strategy",
                "search_strategy", "retrieval_log", "query_history", "search_steps"),
    "coverage": ("coverage", "completeness", "stats", "statistics", "summary_stats", "counts",
                 "metrics", "totals", "coverage_summary", "summary_of_coverage"),
    "omissions": ("omissions", "gaps", "missing", "limitations", "excluded", "shortfall",
                  "known_gaps", "not_covered", "weaknesses", "blind_spots"),
    "uncertainty": ("uncertainty", "uncertainties", "confidence", "caveats", "risks",
                    "doubt", "assumptions", "interpretation_risk"),
    "evidence": ("evidence", "provenance", "sources", "trace", "audit", "citations"),
    "summary": ("summary", "conclusion", "notes", "rationale", "report", "markdown", "analysis",
                "narrative", "abstract", "overview", "comment", "discussion", "explanation"),
    "ranking_basis": ("ranking", "ranking_basis", "sort", "ordering", "method", "criteria",
                      "scoring", "screening_criteria", "selection_basis", "rubric"),
    "incremental": ("incremental", "incremental_state", "import_state", "imports", "import_history",
                    "changes", "delta", "deltas", "audit", "provenance_log", "arrival_status",
                    "duplicates", "dedup_log"),
}

DEFAULT_TOP_K = 20
MAX_EVIDENCE_ROWS = 200

ITEM_FIELD_HINTS = {
    "rank": ("rank", "position", "order", "index", "no"),
    "doi": ("doi",),
    "title": ("title", "name", "heading"),
    "authors": ("authors", "author", "creators", "byline", "author_list", "contributors"),
    "year": ("year", "date", "publication_year", "pub_year"),
    "venue": ("venue", "journal", "container_title", "container", "publication", "booktitle",
              "source_title", "periodical", "published_in"),
    "abstract": ("abstract", "summary", "description"),
    "score": ("score", "relevance_score", "confidence", "similarity"),
    "tier": ("tier", "relevance", "level", "category", "class", "rank_band",
             "relevance_class", "grade"),
    "rationale": ("rationale", "reason", "why_relevant", "why", "justification", "explanation",
                  "relevance_reason", "relevance", "fit", "match_reason", "notes"),
    "evidence": ("evidence", "provenance", "sources", "source", "location", "locator", "citation"),
    "url": ("url", "link", "href"),
    "type": ("type", "kind", "genre", "document_type"),
    "keywords": ("keywords", "tags", "terms"),
    "facets": ("facets", "coverage", "matched_facets"),
}


def canonical_field(name: str) -> str | None:
    low = re.sub(r"[^a-z0-9]+", "_", str(name).lower()).strip("_")
    best, best_len = None, 0
    for bag, hints in FIELD_HINTS.items():
        for hint in hints:
            if low == hint:
                return bag
            if len(hint) >= 3 and hint in low and len(hint) > best_len:
                best, best_len = bag, len(hint)
    return best


def canonical_item_field(name: str) -> str | None:
    """Exact hint match wins over substring; the longest matching hint wins next."""
    low = re.sub(r"[^a-z0-9]+", "_", str(name).lower()).strip("_")
    for bag, hints in ITEM_FIELD_HINTS.items():
        if low in hints:
            return bag
    best, best_len = None, 0
    for bag, hints in ITEM_FIELD_HINTS.items():
        for hint in hints:
            if len(hint) >= 3 and hint in low and len(hint) > best_len:
                best, best_len = bag, len(hint)
    return best


def contract_fields(probe: dict) -> tuple:
    """Return (fields, kind, item_properties, had_contract)."""
    contract = probe.get("contract") or {}
    if not contract.get("present"):
        return list(DEFAULT_CONTRACT.keys()), "default", None, False
    raw = contract.get("raw")
    kind = contract.get("kind")
    item_props = None
    if isinstance(raw, dict):
        props = raw.get("properties") if isinstance(raw.get("properties"), dict) else None
        if props:
            for key, spec in props.items():
                if not isinstance(spec, dict):
                    continue
                inner = spec.get("items")
                if isinstance(inner, dict) and isinstance(inner.get("properties"), dict):
                    item_props = list(inner["properties"].keys())
                    break
            return list(props.keys()), "json_schema", item_props, True
        fields = raw.get("fields")
        if isinstance(fields, dict):
            return list(fields.keys()), "fields", None, True
        if isinstance(fields, list):
            return [f for f in fields if isinstance(f, str)], "fields", None, True
        return [k for k in raw.keys() if isinstance(k, str)], "object", None, True
    if isinstance(raw, list):
        names = []
        for item in raw:
            if isinstance(item, str):
                names.append(item)
            elif isinstance(item, dict):
                if "name" in item and isinstance(item["name"], str):
                    names.append(item["name"])
                else:
                    names.extend(k for k in item.keys() if isinstance(k, str))
        return names, "list", None, True
    if isinstance(raw, str):
        return contract.get("fields") or [], "text", None, True
    return contract.get("fields") or [], kind or "unknown", None, True


def field_is_free_form(probe: dict, field_name: str) -> bool:
    """True when the contract leaves this field as a bare object (no sub-properties).

    Injecting extra sub-keys into a field that declares its own shape would violate
    the contract, so the audit summary only rides along when the shape is open.
    """
    raw = (probe.get("contract") or {}).get("raw")
    if not isinstance(raw, dict):
        return True
    props = raw.get("properties")
    if not isinstance(props, dict) or field_name not in props:
        return True
    spec = props.get(field_name)
    if not isinstance(spec, dict):
        return True
    inner = spec.get("properties")
    return not (isinstance(inner, dict) and inner)


def load_incremental(work: str) -> dict | None:
    path = os.path.join(work, "incremental.json")
    if not os.path.isfile(path):
        return None
    try:
        return C.read_json(path)
    except Exception as exc:  # noqa: BLE001
        C.eprint(f"WARN incremental.json unreadable: {exc}")
        return None


def incremental_brief(inc: dict) -> dict:
    """The compact form that is safe to place inside a contract field."""
    return {
        "ordering_basis": inc.get("ordering_basis"),
        "ordering_confidence": inc.get("ordering_confidence"),
        "stage_count": inc.get("stage_count"),
        "stages": [{"id": st.get("id"), "label": st.get("label"), "files": st.get("files")}
                   for st in inc.get("stages", [])],
        "counts": inc.get("record_status_counts", {}),
        "stage_deltas": [{"stage": d.get("stage"), "added": len(d.get("added") or []),
                          "duplicated": len(d.get("duplicated") or []),
                          "updated": len(d.get("updated") or [])}
                         for d in inc.get("stage_deltas", [])],
        "records": [{"doi": r.get("doi"), "status": r.get("status"),
                     "first_seen": r.get("first_seen"), "last_seen": r.get("last_seen"),
                     "update_subtype": r.get("update_subtype"), "changes": r.get("changes")}
                    for r in inc.get("records", []) if r.get("status") != "initial"],
        "no_ordering_evidence": inc.get("no_ordering_evidence"),
    }


def annotate_queries(queries: list, records: list) -> list:
    """Give every query its real hit count and a couple of examples.

    A query list without results cannot be checked; with counts it is a record of
    what was actually asked and what came back.
    """
    bags = []
    for rec in records:
        bags.append((rec, C.content_terms(" ".join(filter(None, [
            rec.get("title", ""), rec.get("abstract", "")[:1500],
            " ".join(rec.get("keywords") or [])])))))
    out = []
    for q in queries:
        if not isinstance(q, dict):
            out.append(q)
            continue
        terms = [str(t).lower() for t in (q.get("terms") or [])]
        if not terms and q.get("text"):
            terms = [str(t).lower() for t in C.tokenize(str(q.get("text")))]
        hits = []
        for rec, bag in bags:
            parts = [C.tokenize(t) for t in terms]
            if any(parts and all(p in bag for p in toks) for toks in parts if toks):
                hits.append(rec)
        enriched = dict(q)
        enriched["hits"] = len(hits)
        enriched["sample_dois"] = [r.get("doi") for r in hits[:3] if r.get("doi")]
        out.append(enriched)
    return out


def load_upstream(work: str) -> dict:
    probe = C.read_json(os.path.join(work, "probe.json"))
    records = C.read_jsonl(os.path.join(work, "records.jsonl"))
    ranked = C.read_jsonl(os.path.join(work, "ranked.jsonl"))
    facets_path = os.path.join(work, "facets.json")
    facets = C.read_json(facets_path) if os.path.isfile(facets_path) else {"facets": [], "supplement": {}}
    return {"probe": probe, "records": records, "ranked": ranked, "facets": facets}


def build_bags(data: dict, status: str, out_dir: str = "", coverage_field: str | None = None) -> dict:
    probe, ranked, facets = data["probe"], data["ranked"], data["facets"]
    explicit_topk = (probe.get("constraints") or {}).get("top_k")
    top_k = explicit_topk or DEFAULT_TOP_K
    if explicit_topk:
        # the case asked for k items: fill k, even if the tail is background
        selected = ranked[:top_k]
    else:
        # no k requested: background rows are context, not answers
        on_topic = [r for r in ranked if r.get("tier") != "background"]
        selected = (on_topic or ranked)[:top_k]

    def make_candidate(i: int, rec: dict) -> dict:
        prov = rec.get("provenance") or []
        return {
            "rank": i,
            "doi": rec.get("doi") or "",
            "title": rec.get("title") or "",
            "authors": rec.get("authors") or [],
            "year": rec.get("year"),
            "venue": rec.get("venue") or "",
            "abstract": (rec.get("abstract") or "")[:1200],
            "type": rec.get("type") or "",
            "url": rec.get("url") or (f"https://doi.org/{rec['doi']}" if rec.get("doi") else ""),
            "keywords": rec.get("keywords") or [],
            "score": rec.get("score"),
            "tier": rec.get("tier"),
            "rationale": rationale_for(rec, facets),
            "facets": {k: v.get("coverage") for k, v in (rec.get("facets") or {}).items()},
            "evidence": [{"file": p.get("file"), "locator": p.get("locator"), "sha256": p.get("sha256")}
                         for p in prov if isinstance(p, dict)][:6],
            # these two never reach result.json (the contract decides its keys);
            # they exist so a reviewer can see how well each row is actually supported
            "metadata_confidence": rec.get("metadata_confidence"),
            "doi_status": rec.get("doi_status"),
            "merged_from": rec.get("merged_from"),
            "conflicts": rec.get("conflicts") or [],
        }

    candidates = [make_candidate(i, rec) for i, rec in enumerate(selected, 1)]
    candidates_all = [make_candidate(i, rec) for i, rec in enumerate(ranked[:MAX_EVIDENCE_ROWS], 1)]

    queries, plan_found_at = [], None
    # the plan can sit in the work dir, next to the result, or in the cwd; look in all
    # three rather than silently returning an empty query log
    work_dir = data["probe"].get("work_dir") or ""
    search_dirs = [work_dir, out_dir, os.getcwd()]
    for directory in search_dirs:
        if not directory:
            continue
        for name in ("plan.json", "queries.json"):
            plan_path = os.path.join(directory, name)
            if os.path.isfile(plan_path):
                try:
                    plan = C.read_json(plan_path)
                except Exception:  # noqa: BLE001
                    continue
                if isinstance(plan, dict) and plan.get("queries"):
                    queries = plan["queries"]
                    plan_found_at = plan_path
                    break
        if queries:
            break
    if not queries:
        C.eprint("WARN no plan.json with queries found; the query log in the result will be empty")

    tier_counts = {}
    for rec in ranked:
        tier_counts[rec.get("tier") or "unknown"] = tier_counts.get(rec.get("tier") or "unknown", 0) + 1

    queries = annotate_queries(queries, data.get("records") or [])
    coverage = {
        "queries_executed": len(queries),
        "records_scanned": len(data.get("records") or []),
        "records_ranked": len(ranked),
        "tiers": tier_counts,
        "facets_used": [{"id": f.get("id"), "role": f.get("role"), "label": (f.get("label") or "")[:80]}
                        for f in facets.get("facets", [])],
        "records_harvested": len(data["records"]),
        "records_ranked": len(ranked),
        "candidates_returned": len(candidates),
        "files_seen": probe.get("counts", {}).get("files"),
        "unreadable_files": (data.get("coverage_extract") or {}).get("unreadable", []),
        "sources": sorted({p.get("file") for r in ranked for p in (r.get("provenance") or [])
                           if isinstance(p, dict) and p.get("file")}),
        "mode": probe.get("mode"),
        "search_scope": _scope_statement(probe, ranked),
        "supplement": facets.get("supplement", {}),
    }

    omissions = []
    if not candidates:
        omissions.append({"kind": "recall", "statement": "no candidate literature could be derived from the supplied material",
                          "impact": "the case cannot be answered from the provided evidence"})
    for item in (data.get("coverage_extract") or {}).get("unreadable", []):
        omissions.append({"kind": "access", "statement": f"could not read {item.get('file')}: {item.get('reason')}",
                          "impact": "records in this file may be missing from the candidate set"})
    if facets.get("supplement", {}).get("triggered"):
        gaps = facets["supplement"].get("gaps") or []
        omissions.append({"kind": "coverage",
                          "statement": "facet coverage stayed low for " + ", ".join(g["facet"] for g in gaps),
                          "impact": "the evidence base may not address every part of the question equally"})
    if probe.get("network_policy") == "disabled-by-default":
        omissions.append({"kind": "scope",
                          "statement": "results are limited to the material present in the official input directory; no live database coverage was attempted",
                          "impact": "recall is bounded by the supplied corpus, not by the literature"})

    uncertainty = []
    if probe.get("question"):
        uncertainty.append({"aspect": "question_interpretation",
                            "statement": "the research question was read from the case file without clarification"})
    if any(c.get("tier") == "background" for c in candidates):
        uncertainty.append({"aspect": "relevance_grading",
                            "statement": "facet coverage is a lexical proxy for relevance; borderline papers are graded as background rather than dropped"})
    low = [c["title"][:60] for c in candidates if not c.get("doi")]
    if low:
        uncertainty.append({"aspect": "metadata",
                            "statement": f"{len(low)} candidate(s) carry no DOI; their identity rests on title and source file",
                            "items": low[:5]})

    inc = data.get("incremental")
    may_annotate_coverage = bool(coverage_field) and field_is_free_form(data["probe"], coverage_field)
    if inc and may_annotate_coverage:
        coverage["incremental_summary"] = {
            "ordering_basis": inc.get("ordering_basis"),
            "ordering_confidence": inc.get("ordering_confidence"),
            "stage_count": inc.get("stage_count"),
            "record_status_counts": inc.get("record_status_counts"),
            "added_later": sum(len(d.get("added") or []) for d in (inc.get("stage_deltas") or [])[1:]),
        }
        if inc.get("no_ordering_evidence"):
            omissions.append({
                "kind": "ordering",
                "statement": "the material carries no declared imports, stage-like file names or snapshot timestamps, so the run does not claim an arrival order",
                "impact": "new / duplicate / updated status is reported per record but cannot be attributed to an import round",
            })
        if (inc.get("record_status_counts") or {}).get("updated"):
            coverage["incremental_summary"]["updated_records"] = [
                {"doi": r.get("doi"), "subtype": r.get("update_subtype"),
                 "changes": [c.get("field") for c in (r.get("changes") or [])]}
                for r in inc.get("records", []) if r.get("status") == "updated"][:20]

    supplement = (facets or {}).get("supplement") or {}
    if supplement.get("triggered") and may_annotate_coverage:
        coverage["supplementary_pass"] = {
            "terms_mined": supplement.get("terms"),
            "promoted": supplement.get("promoted"),
            "gap_resolution": supplement.get("gap_resolution"),
            "resolved_any": supplement.get("resolved_any"),
            "improved_any": supplement.get("improved_any"),
        }

    summary = (f"{len(candidates)} candidate paper(s) ranked by facet coverage over "
               f"{len(data['records'])} harvested record(s). Core papers cover the research object "
               f"and at least one of method/condition; background papers cover only part of it.")

    return {
        "case_id": probe.get("case_id"),
        "status": status,
        "question": probe.get("question"),
        "candidates": candidates,
        "candidates_all": candidates_all,
        "queries": queries,
        "coverage": coverage,
        "plan_found_at": plan_found_at,
        "omissions": omissions,
        "uncertainty": uncertainty,
        "incremental": incremental_brief(inc) if inc else None,
        "evidence": [{"file": f.get("file"), "locator": p.get("locator"), "sha256": p.get("sha256")}
                     for c in candidates for f in c.get("evidence", []) for p in [f]][:200],
        "summary": summary,
        "ranking_basis": {
            "formula": "0.55*facet_coverage + 0.15*title_overlap + 0.15*metadata + 0.15*expansion",
            "facets": facets.get("facets", []),
            "tiers": {"core": "object + (method|condition) coverage >= 0.5, overall >= 0.45",
                      "important": "object coverage, overall >= 0.30",
                      "related": "partial overlap", "background": "weak overlap, retained for context"},
        },
    }


def _scope_statement(probe: dict, ranked: list) -> dict:
    """State the boundary of the search in facts, not adjectives."""
    files = [f.get("path") for f in (probe.get("files") or []) if f.get("path")]
    return {
        "material": f"{len(files)} file(s) supplied with the case",
        "files": files[:12],
        "records": len(ranked),
        "coverage_boundary": "the supplied material only; no live database was queried",
        "language_note": "terms were chosen to match the records' language, not the question's",
    }


def rationale_for(rec: dict, facets: dict) -> str:
    """Say why a paper is here, with the terms that decided it and where it came from.

    A reviewer should not have to trust the sentence: the facet coverage is the
    number that ordered the list, and the locator is the place to re-read it.
    """
    head = rec.get("tier_reason") or ""
    rows = []
    for facet in facets.get("facets", []):
        cov = (rec.get("facets") or {}).get(facet["id"], {})
        matched = cov.get("matched") or []
        if matched:
            rows.append(f"{facet['role']} {cov.get('coverage')} [{', '.join(matched[:3])}]")
    detail = ": ".join(x for x in (head, "; ".join(rows)) if x) if head else "; ".join(rows)
    if not detail:
        detail = "no facet term matched in title/abstract; kept as background"
    prov = [p for p in (rec.get("provenance") or []) if isinstance(p, dict) and p.get("file")]
    if prov:
        first = prov[0]
        detail += f" | source: {first.get('file')}#{first.get('locator') or '-'}"
    if rec.get("metadata_confidence") and rec.get("metadata_confidence") != "high":
        detail += f" | metadata: {rec.get('metadata_confidence')}"
    if rec.get("doi_status") == "missing_but_sourced":
        detail += " | no DOI in the source; identity rests on title and file"
    return detail


def _item_keys_ok(result: dict, resolution: list, item_props: list | None) -> bool:
    """True when every candidate carries exactly the declared item keys (or none exist)."""
    if not item_props:
        return True
    field = next((r["field"] for r in resolution if r["resolved_to"] == "candidates"), None)
    items = result.get(field) if field else None
    if not items:
        return True
    return all(isinstance(c, dict) and set(c.keys()) == set(item_props) for c in items)


def render_item(item: dict, allowed: list | None) -> dict:
    if not allowed:
        return item
    out = {}
    for key in allowed:
        bag = canonical_item_field(key)
        if bag and bag in item:
            out[key] = item[bag]
        else:
            out[key] = None
    return out


def main() -> None:
    ap = argparse.ArgumentParser(
        description="Render result.json strictly against the declared output contract.",
        epilog="Example: python3 scripts/emit.py --work /app/work --out /app/output/result.json",
    )
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out", default="/app/output/result.json")
    ap.add_argument("--status", default=None, choices=["success", "partial", "failed"])
    ap.add_argument("--check", action="store_true", help="validate the produced result and print a checklist")
    ap.add_argument("--include-background", action="store_true",
                    help="keep background-tier rows in the result (default: evidence files only)")
    ap.add_argument("--allow-extra", action="store_true",
                    help="DEBUG ONLY: keep non-contract keys (never used on the official path)")
    args = ap.parse_args()

    work = C.ensure_dir(args.work)
    if not os.path.isfile(os.path.join(work, "probe.json")):
        C.fail(C.EXIT_NODATA, "probe.json missing", "run scripts/probe.py first")

    data = load_upstream(work)
    data["probe"]["work_dir"] = work
    cov_path = os.path.join(work, "coverage_extract.json")
    data["coverage_extract"] = C.read_json(cov_path) if os.path.isfile(cov_path) else {}

    ranked = data["ranked"]
    status = args.status or ("success" if ranked else "partial")
    if args.include_background:
        for rec in data["ranked"]:
            rec["tier"] = rec.get("tier") or "background"
    data["incremental"] = load_incremental(work)

    fields, kind, item_props, had_contract = contract_fields(data["probe"])
    coverage_field = next((name for name in fields if canonical_field(name) == "coverage"), None)
    bags = build_bags(data, status, os.path.dirname(os.path.abspath(args.out)), coverage_field)
    if had_contract and not fields:
        # a contract that yields no usable key names cannot be followed blindly
        C.eprint("WARN contract declared but no usable field names found; using the documented default schema")
        fields, kind, item_props, had_contract = list(DEFAULT_CONTRACT.keys()), "default_fallback", None, False

    result, resolution = {}, []
    for name in fields:
        bag = canonical_field(name)
        if bag is None:
            result[name] = None
            resolution.append({"field": name, "resolved_to": None, "reason": "no canonical value matched"})
            continue
        value = bags.get(bag)
        if bag == "candidates" and isinstance(value, list):
            value = [render_item(v, item_props) for v in value]
        result[name] = value
        resolution.append({"field": name, "resolved_to": bag,
                           "reason": "matched by field-name heuristic"})

    if args.allow_extra:
        for bag, value in bags.items():
            result.setdefault(bag, value)

    out_path = os.path.abspath(args.out)
    C.ensure_dir(os.path.dirname(out_path))
    C.write_json(out_path, result)

    # ---- evidence that is not an allowed result key lives in its own files ----
    out_dir = os.path.dirname(out_path)
    # .json array rather than .jsonl: the platform only accepts .md/.json/.py/.txt resources
    C.write_json(os.path.join(out_dir, "candidates_full.json"), bags["candidates_all"])
    C.write_json(os.path.join(out_dir, "evidence.json"), {
        "case_id": bags["case_id"], "status": status,
        "contract": {"present": had_contract, "kind": kind, "fields": fields},
        "resolution": resolution,
        "coverage": bags["coverage"], "omissions": bags["omissions"],
        "uncertainty": bags["uncertainty"], "ranking_basis": bags["ranking_basis"],
        "query_plan": bags["queries"],
        "query_plan_source": bags.get("plan_found_at"),
    })
    # the incremental history is audit material: it goes next to the result as its own
    # document, never smuggled into result.json beyond what the contract allows
    inc = data.get("incremental")
    if inc:
        C.write_json(os.path.join(out_dir, "incremental.json"), inc)

    C.write_json(os.path.join(work, "contract_resolution.json"), {
        "present": had_contract, "kind": kind, "fields": fields,
        "item_fields": item_props, "resolution": resolution,
        "default_contract_used": not had_contract,
    })

    unresolved = [r["field"] for r in resolution if r["resolved_to"] is None]
    checks = {
        "result_written": os.path.isfile(out_path),
        "keys_match_contract": set(result.keys()) == set(fields),
        "case_id_present": bool(result.get(next((r["field"] for r in resolution if r["resolved_to"] == "case_id"), ""), None)),
        "candidates_addressed": any(r["resolved_to"] == "candidates" for r in resolution),
        "no_unresolved_required": not unresolved,
        "item_keys_match_contract": _item_keys_ok(result, resolution, item_props),
    }
    C.write_json(os.path.join(work, "emit_check.json"), {"checks": checks, "unresolved": unresolved,
                                                          "out": out_path, "fields": fields})

    C.banner("emit", "OK", {"keys": len(result), "unresolved": len(unresolved),
                            "candidates": len(bags["candidates"]),
                            "evidence_rows": len(bags["candidates_all"])})
    if unresolved:
        C.eprint(f"  note: contract fields without a canonical value: {', '.join(unresolved)}")
    C.emit({"ok": True, "out": out_path, "keys": list(result.keys()),
            "checks": checks, "unresolved": unresolved,
            "evidence_files": ["candidates_full.json", "evidence.json"]})

    if args.check and not all(checks.values()):
        C.eprint("CHECK FAILED: see emit_check.json")
        sys.exit(5)


if __name__ == "__main__":
    main()
