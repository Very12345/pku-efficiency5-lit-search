#!/usr/bin/env python3
"""P2 - facet coverage ranking plus one gap-driven supplementary pass.

The ranker answers a narrower question than "is this relevant?": for each
record it records which of the case's facets it covers - research object,
method, comparison condition - and then separates core papers from background
papers. When a whole facet is missing from the first pass, one supplementary
pass re-scans the same evidence using terms mined from the papers already found,
and the gain and the remaining omissions are written down separately.

Scores are deterministic: same records, same question -> same ranking.

Usage:
  rank.py --work /app/work [--top 40] [--table]
Exit codes: 0 ok, 3 upstream artefacts missing, 2 bad args.
"""

from __future__ import annotations

import argparse
import math
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _common as C  # noqa: E402

CLAUSE_SPLIT = re.compile(r"[,;，；。、]|\b(?:and|as well as|versus|vs\.?|compared (?:to|with))\b", re.I)

METHOD_CUES = (
    "method", "methods", "approach", "model", "models", "framework", "algorithm",
    "technique", "assay", "sequencing", "editing", "simulation", "prediction",
    "analysis", "基于", "方法", "模型", "算法", "技术", "预测", "编辑", "测序", "模拟",
    "构造", "合成", "检测", "建模", "评估",
)
CONDITION_CUES = (
    "under", "in the presence", "at high", "at low", "versus", "vs", "compared",
    "temperature", "pressure", "ph", "dose", "concentration", "condition",
    "conditions", "stability", "efficiency", "yield", "in vivo", "in vitro",
    "条件", "对比", "相比", "稳定性", "效率", "浓度", "温度", "剂量", "环境",
)
GENERIC_TERMS = set("""
study studies paper papers article articles research result results
review reviews report reports data analysis analyses show shows shown
using used use based new novel recent high low large small different
""".split())

FACET_WEIGHTS = {"object": 1.0, "method": 0.9, "condition": 0.8}
# share of a facet's term mass that counts as "this facet is addressed"
FACET_SATURATION = 0.55
# the facet's strongest terms that define whether the facet is addressed
FACET_CORE_TERMS = 3
# a facet counts as "hit" from this coverage upward
TIER_HIT = 0.30


def split_clauses(question: str) -> list:
    parts = [C.norm_text(p) for p in CLAUSE_SPLIT.split(question or "")]
    parts = [p for p in parts if len(C.tokenize(p)) >= 1]
    return parts or [C.norm_text(question or "")]


def classify(clause: str) -> str:
    low = C.norm_text(clause).lower()
    method_hits = sum(1 for cue in METHOD_CUES if cue in low)
    cond_hits = sum(1 for cue in CONDITION_CUES if cue in low)
    if method_hits > cond_hits and method_hits:
        return "method"
    if cond_hits > method_hits and cond_hits:
        return "condition"
    if cond_hits and method_hits:
        return "condition"
    return "object"


def build_facets(question: str) -> list:
    facets, seen_roles = [], {}
    for clause in split_clauses(question):
        terms = {t for t in C.tokenize(clause) if t not in GENERIC_TERMS and len(t) > 2}
        if not terms:
            continue
        role = classify(clause)
        seen_roles[role] = seen_roles.get(role, 0) + 1
        facets.append({
            "id": f"f{len(facets) + 1}",
            "role": role,
            "label": C.norm_text(clause)[:120],
            "terms": sorted(terms),
            "required": True,
        })
    if not facets:
        facets = [{"id": "f1", "role": "object", "label": C.norm_text(question or "")[:120],
                   "terms": sorted({t for t in C.tokenize(question or "") if len(t) > 2}),
                   "required": True}]
    return facets


def idf_table(records: list, terms: set) -> dict:
    n = max(len(records), 1)
    df = {t: 0 for t in terms}
    for rec in records:
        bag = C.content_terms(" ".join(filter(None, [rec.get("title", ""), rec.get("abstract", ""),
                                                     " ".join(rec.get("keywords") or [])])))
        for t in terms:
            if t in bag:
                df[t] += 1
    return {t: math.log(1 + n / (1 + df[t])) for t in terms}


def term_potential(term: str, idf: dict) -> float:
    """How much a facet term can contribute: the mean idf of its words."""
    parts = C.tokenize(term)
    if not parts:
        return 0.0
    return sum(idf.get(part, 1.0) for part in parts) / len(parts)


NEGATORS = ("no", "not", "without", "neither", "nor", "non", "absence of", "lack of",
            "非", "不", "无", "未")


def is_negated(text: str, term: str) -> bool:
    """'no machine learning' is not a machine-learning paper.

    A negated mention still puts the words in the text, so a purely lexical matcher
    counts it. This checks a short window before the term for a negator.
    """
    if not text or not term:
        return False
    low = text.lower()
    ascii_neg = [n for n in NEGATORS if n.isascii()]
    cjk_neg = [n for n in NEGATORS if not n.isascii()]
    alternation = "|".join(re.escape(n) for n in ascii_neg + cjk_neg)
    window = r"(?:\s+\w+[\s,]+){0,3}?\s*"
    pattern = r"(?<![a-z])(?:" + alternation + r")" + window + re.escape(term.lower())
    return re.search(pattern, low) is not None


def term_matched(term: str, bag: set) -> bool:
    """A facet term may be a phrase; it counts when every word of it is present."""
    parts = C.tokenize(term)
    return bool(parts) and all(part in bag for part in parts)


def coverage_for(rec: dict, facets: list, idf: dict) -> tuple:
    text = " ".join(filter(None, [rec.get("title", ""), rec.get("abstract", ""),
                                  " ".join(rec.get("keywords") or [])]))
    bag = C.content_terms(text)
    per_facet, total_w, hit_w = {}, 0.0, 0.0
    for facet in facets:
        # Coverage is measured on the facet's *strongest* terms, not on its whole list:
        # a long list of rare words must not dilute a paper that matches the core term.
        ordered = sorted(facet["terms"], key=lambda t: -term_potential(t, idf))
        # Denominator: three *average* terms of the facet, not the whole list and not
        # the three rarest. The whole list lets a long tail dilute a strong match; the
        # rarest three make a paper that matches the common core term score zero.
        potentials = [term_potential(t, idf) for t in ordered]
        mean_mass = (sum(potentials) / len(potentials)) if potentials else 1.0
        wsum = FACET_CORE_TERMS * mean_mass or 1.0
        hits = [t for t in ordered if term_matched(t, bag) and not is_negated(text, t)]
        hit = sum(term_potential(t, idf) for t in hits)
        # a facet counts as addressed once a paper carries a fair share of its mass
        sat = min(1.0, hit / (FACET_SATURATION * wsum)) if wsum else 0.0
        total_w += FACET_WEIGHTS.get(facet["role"], 0.8) * wsum
        hit_w += FACET_WEIGHTS.get(facet["role"], 0.8) * sat * wsum
        per_facet[facet["id"]] = {
            "role": facet["role"],
            "coverage": round(sat, 3),
            "raw_share": round(hit / wsum, 3) if wsum else 0.0,
            "matched": hits[:8],
        }
    return per_facet, (hit_w / total_w if total_w else 0.0)


def title_bonus(rec: dict, question_terms: set) -> float:
    terms = C.content_terms(rec.get("title") or "")
    if not question_terms:
        return 0.0
    return len(terms & question_terms) / len(question_terms)


def metadata_score(rec: dict) -> float:
    return sum(bool(rec.get(k)) for k in ("doi", "title", "authors", "year", "venue")) / 5.0


REVIEW_WORDS = ("review", "survey", "overview", "perspective", "tutorial", "primer",
                "综述", "述评", "进展")


def looks_like_review(rec: dict) -> bool:
    """A review has no methods facet of its own; the mismatch rule must not fire."""
    kind = (rec.get("type") or "").lower()
    if "review" in kind:
        return True
    title = (rec.get("title") or "").lower()
    return any(word in title for word in REVIEW_WORDS)


def tier_for(per_facet: dict, facets: list, overall: float, is_review: bool = False) -> tuple:
    """Grade a record, and say why. Method mismatch is a first-class outcome."""
    hit = {f["id"]: per_facet.get(f["id"], {}).get("coverage", 0.0) for f in facets}
    roles_hit = {f["role"] for f in facets if hit.get(f["id"], 0.0) >= TIER_HIT}
    object_facets = [f for f in facets if f["role"] == "object"]
    method_facets = [f for f in facets if f["role"] == "method" and f.get("required", True)]
    object_hit = any(hit.get(f["id"], 0.0) >= TIER_HIT for f in object_facets)
    method_absent = bool(method_facets) and all(hit.get(f["id"], 0.0) <= 0.05 for f in method_facets)

    if object_hit and method_absent and not is_review:
        return "background", "matches the research object but not the method; topical look-alike"
    if object_hit and ({"method", "condition"} & roles_hit) and overall >= 0.40:
        return "core", "covers the research object and at least one of method/condition"
    n_hit = sum(1 for v in hit.values() if v >= TIER_HIT)
    if n_hit >= 2 and overall >= 0.28:
        return "important", "covers several facets but not object+method together"
    if n_hit >= 1:
        return "related", "partial overlap on one facet"
    return "background", "weak overlap; kept only for context"


def mine_terms(records: list, question_terms: set, top_n: int = 6) -> list:
    """Terms that recur in the strongest papers but are absent from the question."""
    freq: dict = {}
    for rec in records[:60]:
        for t in C.tokenize(" ".join(filter(None, [rec.get("title", ""), rec.get("abstract", "")]))):
            if t in question_terms or t in GENERIC_TERMS or len(t) < 4:
                continue
            freq[t] = freq.get(t, 0) + 1
    ranked = sorted(freq.items(), key=lambda kv: (-kv[1], kv[0]))
    return [t for t, c in ranked if c >= 3][:top_n]


def main() -> None:
    ap = argparse.ArgumentParser(
        description="Rank harvested records by facet coverage and run one supplementary pass.",
        epilog="Example: python3 scripts/rank.py --work /app/work --top 40 --table",
    )
    ap.add_argument("--input", default="/input",
                    help="accepted for a uniform command shape; this phase reads probe.json")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--top", type=int, default=40, help="rows shown in --table mode")
    ap.add_argument("--table", action="store_true", help="print a compact agent-readable table")
    ap.add_argument("--plan", default=None,
                    help="facet plan from build_queries.py (default <work>/plan.json when present)")
    ap.add_argument("--force", action="store_true",
                    help="rank even when the plan barely overlaps the corpus (do not use casually)")
    ap.add_argument("--supplement-threshold", type=float, default=0.34,
                    help="facet coverage below this in the top-N triggers one supplementary pass")
    args = ap.parse_args()

    work = C.ensure_dir(args.work)
    for name in ("probe.json", "records.jsonl"):
        if not os.path.isfile(os.path.join(work, name)):
            C.fail(C.EXIT_NODATA, f"{name} missing", "run probe.py then extract.py first")

    probe = C.read_json(os.path.join(work, "probe.json"))
    records = C.read_jsonl(os.path.join(work, "records.jsonl"))
    question = probe.get("question") or ""
    plan_path = args.plan or os.path.join(work, "plan.json")
    plan, facets = None, None
    if os.path.isfile(plan_path):
        try:
            plan = C.read_json(plan_path)
            if isinstance(plan.get("facets"), list) and plan["facets"]:
                facets = []
                for i, f in enumerate(plan["facets"], 1):
                    terms = [C.norm_text(t).lower() for t in (f.get("terms") or []) if C.norm_text(t)]
                    if not terms:
                        continue
                    facets.append({
                        "id": f.get("id") or f"f{i}",
                        "role": f.get("role") if f.get("role") in ("object", "method", "condition") else "object",
                        "label": C.norm_text(f.get("label") or "")[:120],
                        "terms": sorted(set(terms)),
                        "required": bool(f.get("required", True)),
                    })
        except Exception as exc:  # noqa: BLE001
            C.eprint(f"WARN plan unreadable ({plan_path}): {exc}")
    if not facets:
        facets = build_facets(question)
        plan = None
    if not records:
        C.write_jsonl(os.path.join(work, "ranked.jsonl"), [])
        C.write_json(os.path.join(work, "facets.json"), {"facets": facets, "empty": True})
        C.banner("rank", "OK", {"records": 0}, "no records to rank")
        C.emit({"ok": True, "ranked": 0, "facets": len(facets), "note": "no records harvested"})
        return

    # ---- refuse to rank against a plan that cannot possibly match ----
    corpus_terms = set()
    for rec in records:
        corpus_terms |= C.content_terms(" ".join(filter(None, [
            rec.get("title", ""), " ".join(rec.get("keywords") or []),
            (rec.get("abstract") or "")[:2000]])))
    all_terms = set().union(*[set(f["terms"]) for f in facets]) if facets else set()
    if corpus_terms and all_terms:
        overlap = len({t.lower() for t in all_terms} & corpus_terms) / max(len(all_terms), 1)
        if overlap < 0.15 and not args.force:
            C.eprint(f"FAIL plan overlaps only {overlap:.0%} of the corpus vocabulary; ranking would be meaningless")
            C.eprint("  next: rewrite the facet terms in the language the records use (edit plan.json),")
            C.eprint("        or pass --force if you are certain the low overlap is real")
            sys.exit(C.EXIT_NODATA)
        if overlap < 0.34:
            C.eprint(f"  note: plan overlaps {overlap:.0%} of the corpus vocabulary - check the wording")
    max_cites = max([r.get("citations") or 0 for r in records] + [1])
    idf = idf_table(records, all_terms)
    question_terms = C.content_terms(question)

    scored = []
    for rec in records:
        per_facet, overall = coverage_for(rec, facets, idf)
        signals = {
            "facet_coverage": round(overall, 3),
            "title_overlap": round(title_bonus(rec, question_terms), 3),
            "metadata": round(metadata_score(rec), 3),
            "citation": round(math.log1p(rec.get("citations") or 0) / math.log1p(max_cites), 3),
            "expansion": 0.0,
        }
        score = (0.45 * signals["facet_coverage"]
                 + 0.15 * signals["title_overlap"]
                 + 0.12 * signals["metadata"]
                 + 0.15 * signals["citation"]
                 + 0.13 * signals["expansion"])
        tier, tier_reason = tier_for(per_facet, facets, overall, looks_like_review(rec))
        scored.append({
            **rec,
            "facets": per_facet,
            "tier": tier,
            "tier_reason": tier_reason,
            "signals": signals,
            "score": round(score, 4),
        })

    scored.sort(key=lambda r: (-r["score"], r.get("title") or ""))

    # ---- one gap-driven supplementary pass -----------------------------------
    # the window never exceeds the corpus: with 12 records a 20-row window would make
    # "promoted" structurally impossible and hide whether the pass did anything
    window_size = min(len(scored), max(args.top, 10))
    window = scored[:window_size]
    facet_gap = []
    for facet in facets:
        cov = [r["facets"].get(facet["id"], {}).get("coverage", 0.0) for r in window]
        rate = sum(1 for c in cov if c >= TIER_HIT) / max(len(cov), 1)
        if rate < args.supplement_threshold:
            # keep the raw rate: rounding it here made "improved" fire on 0.0003 of noise
            facet_gap.append({"facet": facet["id"], "role": facet["role"], "rate": rate})

    supplement = {"triggered": bool(facet_gap), "gaps": facet_gap, "terms": [],
                  "promoted": 0, "notes": []}
    if facet_gap and facet_gap[0]["role"] in ("object", "method", "condition"):
        terms = mine_terms(window, question_terms)
        supplement["terms"] = terms
        if terms:
            before_top = [r.get("doi") or C.title_fingerprint(r.get("title") or "") for r in scored[:window_size]]
            for rec in scored:
                bag = C.content_terms(" ".join(filter(None, [rec.get("title", ""), rec.get("abstract", "")])))
                extra = len(set(terms) & bag) / len(terms)
                rec["signals"]["expansion"] = round(extra, 3)
                rec["score"] = round(
                    0.42 * rec["signals"]["facet_coverage"]
                    + 0.13 * rec["signals"]["title_overlap"]
                    + 0.10 * rec["signals"]["metadata"]
                    + 0.15 * rec["signals"]["citation"]
                    + 0.20 * extra, 4)
            scored.sort(key=lambda r: (-r["score"], r.get("title") or ""))
            after_top = [r.get("doi") or C.title_fingerprint(r.get("title") or "") for r in scored[:window_size]]
            promoted = [k for k in after_top if k and k not in before_top]
            supplement["promoted"] = len(promoted)
            supplement["promoted_keys"] = promoted[:10]
            promoted_records = [r for r in scored
                                if (r.get("doi") or C.title_fingerprint(r.get("title") or "")) in promoted]
            # did the second pass actually close the gap it was triggered by?
            after_window = scored[:window_size]
            resolved = []
            for gap in facet_gap:
                fid = gap["facet"]
                before_rate = gap["rate"]
                after_cov = [r["facets"].get(fid, {}).get("coverage", 0.0) for r in after_window]
                after_rate = sum(1 for c in after_cov if c >= TIER_HIT) / max(len(after_cov), 1)
                # what the second pass actually did about this gap: the papers it
                # promoted, and how many of those really cover the missing facet
                covering = [r for r in promoted_records
                            if r["facets"].get(fid, {}).get("coverage", 0.0) >= TIER_HIT]
                resolved.append({
                    "facet": fid,
                    "role": gap["role"],
                    "rate_before": round(before_rate, 3),
                    "rate_after": round(after_rate, 3),
                    "promoted_total": len(promoted_records),
                    "promoted_covering_gap": len(covering),
                    "promoted_gap_titles": [{"doi": r.get("doi") or "",
                                             "title": (r.get("title") or "")[:90]}
                                            for r in covering][:5],
                    "improved": after_rate > before_rate + 1e-9,
                    # "closed" means the gap no longer qualifies as one, not merely that
                    # the number moved: the same threshold that opened it must now fail
                    "closed": after_rate >= args.supplement_threshold,
                })
            supplement["gap_resolution"] = resolved
            supplement["resolved_any"] = any(r["closed"] for r in resolved)
            supplement["improved_any"] = any(r["improved"] for r in resolved)
            supplement["notes"].append(
                "one supplementary pass only; mined terms come from the corpus itself and are not treated as user intent")
        else:
            supplement["notes"].append("no expansion term recurred often enough to justify a second pass")
            supplement["gap_resolution"] = [
                {"facet": g["facet"], "role": g["role"], "rate_before": round(g["rate"], 3),
                 "rate_after": None, "improved": False, "closed": False}
                for g in facet_gap
            ]
            supplement["resolved_any"] = False

    ranked_path = os.path.join(work, "ranked.jsonl")
    C.write_jsonl(ranked_path, scored)
    C.write_json(os.path.join(work, "facets.json"), {
        "question": question, "facets": facets, "supplement": supplement,
        "plan_used": os.path.basename(plan_path) if plan else None,
        "facet_source": "plan" if plan else "auto",
    })

    tier_counts = {}
    for rec in scored:
        tier_counts[rec["tier"]] = tier_counts.get(rec["tier"], 0) + 1

    C.banner("rank", "OK", {"records": len(scored), "core": tier_counts.get("core", 0),
                            "cited_max": max_cites,
                            "supplement": "yes" if supplement["triggered"] else "no"})

    if args.table:
        rows = []
        for i, rec in enumerate(scored[:args.top], 1):
            rows.append({
                "r": i,
                "score": rec["score"],
                "tier": rec["tier"],
                "year": rec.get("year"),
                "doi": rec.get("doi") or "-",
                "venue": (rec.get("venue") or "-")[:40],
                "title": (rec.get("title") or "")[:90],
            })
        for row in rows:
            print(f"{row['r']:>3} {row['score']:.3f} {row['tier'][:9]:<9} "
                  f"{str(row['year'] or '-'):<5} {row['doi'][:34]:<34} {row['title']}")
        C.eprint(f"table rows: {len(rows)} (use --top to widen)")
        return

    C.emit({
        "ok": True,
        "ranked": ranked_path,
        "records": len(scored),
        "facet_source": "plan" if plan else "auto",
        "facets": [{"id": f["id"], "role": f["role"], "label": f["label"][:70]} for f in facets],
        "tiers": tier_counts,
        "supplement": supplement,
        "top": [{"rank": i, "score": r["score"], "tier": r["tier"],
                 "title": (r.get("title") or "")[:80], "doi": r.get("doi") or ""}
                for i, r in enumerate(scored[:5], 1)],
    })


if __name__ == "__main__":
    main()
