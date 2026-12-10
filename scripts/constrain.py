#!/usr/bin/env python3
"""P2a - keep the plan inside the corpus, and let the second pass be argued from evidence.

The failure this prevents is the expensive one: the question is rewritten into terms
the material never uses, the ranking quietly collapses, and the supplementary pass
invents a second round of the same guesses. Nothing here is a suggestion - every term
carries its document frequency, and every proposed addition carries the records it
came from.

Two things are produced:

  * `constraint.json` - each plan term graded against the corpus: `supported` (appears
    in two or more records), `rare` (one record), `absent` (nowhere). Facets are graded
    too, so "uncovered" is a measurement rather than an impression.
  * `plan.constrained.json` - the model's plan with evidence-backed terms *added* to
    the weak facets only. Nothing is deleted: a term the author chose is theirs, and
    the report says what it costs.

Usage:
  constrain.py --work /app/work [--max-add 6]
Exit codes: 0 ok, 3 upstream missing, 4 the plan matches nothing in the corpus, 2 bad args.
"""

from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _common as C  # noqa: E402

COMMON_CEILING = 0.6      # a term most of the corpus uses cannot separate anything
SUPPORTED_DF = 2
STOP = set("""
study studies paper papers article articles research result results method methods
using used use based show shows shown data analysis analyses approach approaches new
novel recent high low large small different between among within also however title
abstract figure table supplementary copyright license http https www org com cited
reference references jats xml html pii elsevier springer wiley mdpi doi crossref
supplementary_information author authors et al fig figs eq equation
""".split())


def bag_of(rec: dict) -> set:
    return C.content_terms(" ".join(filter(None, [
        rec.get("title", ""), rec.get("abstract", "")[:2000],
        " ".join(rec.get("keywords") or [])])))


def term_present(term: str, bag: set) -> bool:
    parts = C.tokenize(term)
    return bool(parts) and all(p in bag for p in parts)


def main() -> None:
    ap = argparse.ArgumentParser(
        description="Grade a plan against the corpus and propose evidence-backed additions.",
        epilog="Example: python3 scripts/constrain.py --work /app/work",
    )
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--max-add", type=int, default=4, help="cap on terms proposed per weak facet")
    ap.add_argument("--propose", action="store_true",
                    help="also propose additions for weak facets (measured: it can displace better "
                         "papers, so it is opt-in and never applied silently)")
    ap.add_argument("--apply-proposals", action="store_true",
                    help="with --propose, write plan.constrained.json containing those additions")
    args = ap.parse_args()

    work = C.ensure_dir(args.work)
    for name in ("records.jsonl", "plan.json"):
        if not os.path.isfile(os.path.join(work, name)):
            C.fail(C.EXIT_NODATA, f"{name} missing", "run extract.py and build_queries.py first")
    records = C.read_jsonl(os.path.join(work, "records.jsonl"))
    plan = C.read_json(os.path.join(work, "plan.json"))
    facets = [f for f in plan.get("facets", []) if f.get("terms")]
    if not records or not facets:
        C.fail(C.EXIT_NODATA, "no records or no facets", "nothing to constrain")

    bags = [(r, bag_of(r)) for r in records]
    n = len(bags)

    def df(term: str) -> int:
        return sum(1 for _, bag in bags if term_present(term, bag))

    # ---- grade every term the author wrote --------------------------------
    graded, absent_total = [], 0
    for facet in facets:
        rows = []
        for term in facet["terms"]:
            count = df(term)
            state = ("supported" if count >= SUPPORTED_DF
                     else "rare" if count == 1 else "absent")
            if state == "absent":
                absent_total += 1
            rows.append({"term": term, "df": count, "state": state})
        graded.append({"facet": facet.get("id"), "role": facet.get("role"), "terms": rows})

    supported_terms = {r["term"].lower() for g in graded for r in g["terms"] if r["state"] != "absent"}
    if not supported_terms:
        C.fail(C.EXIT_NOINPUT, "no plan term occurs anywhere in the corpus",
               "rewrite plan.json from the records' own wording before ranking")

    # ---- grade the facets: which halves of the question are not reachable --
    facet_state = []
    for facet in facets:
        terms = [t for t in facet["terms"] if df(t) > 0]
        covered = sum(1 for _, bag in bags if any(term_present(t, bag) for t in terms))
        facet_state.append({
            "facet": facet.get("id"),
            "role": facet.get("role"),
            "label": (facet.get("label") or "")[:100],
            "usable_terms": terms,
            "absent_terms": [t for t in facet["terms"] if df(t) == 0],
            "records_touched": covered,
            "rate": round(covered / n, 3),
            "state": "uncovered" if covered == 0 else "weak" if covered / n < 0.34 else "covered",
        })

    weak = [f for f in facet_state if f["state"] in ("uncovered", "weak")]
    strong_ids = {f["facet"] for f in facet_state if f["state"] == "covered"}

    # ---- propose additions, taken from records, never from imagination ----
    # A candidate term must (a) appear in at least two records, (b) not swamp the
    # corpus, (c) not already be in the plan, and (d) come from records that already
    # match a *covered* facet - i.e. papers we have reason to believe are on topic.
    on_topic = [r for r, bag in bags
                if any(term_present(t, bag) for facet in facets
                       if facet.get("id") in strong_ids for t in facet["terms"])]
    if not on_topic:
        on_topic = [r for r, _ in bags]

    proposals = []
    for facet in (weak if args.propose else []):
        seen, candidates = set(), []
        for rec in on_topic:
            for token in bag_of(rec):
                if token in STOP or len(token) < 4 or token in seen:
                    continue
                if token in supported_terms or term_present(token, bag_of(rec)) is False:
                    continue
                count = df(token)
                if SUPPORTED_DF <= count <= max(SUPPORTED_DF, int(COMMON_CEILING * n)):
                    seen.add(token)
                    candidates.append({
                        "term": token, "df": count,
                        "from": {"doi": rec.get("doi") or "", "title": (rec.get("title") or "")[:90],
                                 "file": (rec.get("provenance") or [{}])[0].get("file")},
                    })
        candidates.sort(key=lambda c: (-c["df"], c["term"]))
        proposals.append({"facet": facet["facet"], "role": facet["role"],
                          "why": f"facet is {facet['state']}: {facet['records_touched']}/{n} records touched",
                          "candidates": candidates[:args.max_add]})

    # ---- write the constrained plan: additions only ------------------------
    # A term that occurs nowhere cannot select anything, so the honest move is to say so
    # rather than to swap in synonyms the material has never seen. Additions stay opt-in:
    # measured on a real case they raised the weak facet's coverage from 0.27 to 0.85 while
    # dropping P@8 from 0.75 to 0.50 and losing a key paper - widening a facet is not the
    # same as answering the question.
    constrained = {k: v for k, v in plan.items()}
    constrained_facets, additions = [], 0
    for facet in plan.get("facets", []):
        copy = dict(facet)
        if args.apply_proposals:
            proposal = next((p for p in proposals if p["facet"] == facet.get("id")), None)
            if proposal and proposal["candidates"]:
                add = [c["term"] for c in proposal["candidates"]]
                copy["terms"] = list(dict.fromkeys(list(facet.get("terms") or []) + add))
                copy["terms_added_by_constrain"] = add
                additions += len(add)
        constrained_facets.append(copy)
    constrained["facets"] = constrained_facets
    constrained["constrained_from"] = "plan.json"
    constrained["constraint_note"] = (
        "no term was added: the plan keeps the author's wording, and the unusable terms are "
        "reported instead" if not args.apply_proposals else
        "additions come only from records that are already on topic; nothing was removed")

    out = {
        "skill_version": C.SKILL_VERSION,
        "computed_at": C.now_iso(),
        "corpus_records": n,
        "terms": {"supported": sum(1 for g in graded for r in g["terms"] if r["state"] == "supported"),
                  "rare": sum(1 for g in graded for r in g["terms"] if r["state"] == "rare"),
                  "absent": absent_total},
        "facets": facet_state,
        "weak_facets": [f["facet"] for f in weak],
        "proposals": proposals,
        "additions": additions,
        "rule": "a proposed term must occur in >=2 records, in <=60% of the corpus, and in a record that already matches a covered facet",
    }
    out["unusable_terms"] = [{"facet": g["facet"], "terms": [t["term"] for t in g["terms"] if t["state"] == "absent"]}
                             for g in graded if any(t["state"] == "absent" for t in g["terms"])]
    out["unreachable_facets"] = [{"facet": f["facet"], "role": f["role"], "label": f["label"],
                                  "records_touched": f["records_touched"]}
                                 for f in facet_state if f["state"] == "uncovered"]
    out["honest_output"] = ("a facet no record touches is a property of the material, not a prompt to "
                            "invent vocabulary: report it in known_gaps instead")
    C.write_json(os.path.join(work, "constraint.json"), out)
    C.write_json(os.path.join(work, "plan.constrained.json"), constrained)

    C.banner("constrain", "OK" if absent_total == 0 else "WARN", {
        "terms_supported": out["terms"]["supported"],
        "terms_absent": absent_total,
        "weak_facets": len(weak),
        "unreachable": len(out["unreachable_facets"]),
        "additions": additions,
    })
    if absent_total:
        C.eprint(f"  note: {absent_total} plan term(s) do not occur in the corpus; they cannot select anything")
    for p in proposals:
        if p["candidates"]:
            C.eprint(f"  {p['facet']}: {p['why']} -> " +
                     ", ".join(f"{c['term']}({c['df']})" for c in p["candidates"][:4]))
    C.emit({"ok": True, "constraint": os.path.join(work, "constraint.json"),
            "constrained_plan": os.path.join(work, "plan.constrained.json"),
            "terms": out["terms"], "weak_facets": out["weak_facets"], "additions": additions,
            "proposals": [{"facet": p["facet"], "terms": [c["term"] for c in p["candidates"]]}
                          for p in proposals]})


if __name__ == "__main__":
    main()
