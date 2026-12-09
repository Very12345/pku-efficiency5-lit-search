#!/usr/bin/env python3
"""P2a - draft a facet/query plan, then let the agent refine it.

The script does the mechanical part: split the question into clauses, tag each
clause as research object / method / comparison condition, translate the terms
it knows from the bundled bilingual lexicon, and emit plan.json.

The agent then edits plan.json to add domain synonyms, abbreviations and the
English wording that the local literature actually uses - that cross-language
step is judgement, not mechanics, so it is not faked here.

Usage:
  build_queries.py --work /app/work [--max-queries 12]
Exit codes: 0 ok, 3 probe.json missing, 2 bad args.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _common as C  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_ROOT = os.path.dirname(HERE)
LEXICON_PATH = os.path.join(SKILL_ROOT, "assets", "lexicon.json")

CLAUSE_SPLIT = re.compile(r"[,;，；。、]|\b(?:and|as well as|versus|vs\.?)\b", re.I)
CJK = re.compile(r"[\u4e00-\u9fff]+")
LATIN = re.compile(r"[A-Za-z][A-Za-z0-9\-]{1,}")

METHOD_CUES = ("方法", "模型", "算法", "技术", "基于", "预测", "检测", "建模", "评估",
               "method", "approach", "model", "algorithm", "technique", "assay", "prediction")
CONDITION_CUES = ("条件", "对比", "相比", "稳定性", "效率", "浓度", "温度", "剂量", "环境",
                  "under", "versus", "compared", "condition", "stability", "efficiency",
                  "temperature", "concentration", "dose")


def load_lexicon() -> dict:
    if os.path.isfile(LEXICON_PATH):
        try:
            return C.read_json(LEXICON_PATH)
        except Exception as exc:  # noqa: BLE001
            C.eprint(f"WARN lexicon unreadable ({LEXICON_PATH}): {exc}")
    return {"terms": {}, "stopwords": []}


def build_reverse(lexicon: dict) -> dict:
    rev = {}
    for zh, targets in (lexicon.get("terms") or {}).items():
        for t in ([targets] if isinstance(targets, str) else targets):
            rev.setdefault(C.norm_text(t).lower(), set()).add(C.norm_text(zh))
    return rev


def expand_clause(clause: str, lexicon: dict) -> tuple:
    """Return (terms, translated_hits) for one clause."""
    terms, hits = set(), []
    low = C.norm_text(clause).lower()
    for zh, targets in (lexicon.get("terms") or {}).items():
        if zh and zh in clause:
            hits.append(zh)
            for t in ([targets] if isinstance(targets, str) else targets):
                terms.update(C.tokenize(t))
    terms.update(t for t in C.tokenize(clause) if LATIN.fullmatch(t) or len(t) >= 3)
    for t in list(terms):
        if t in (lexicon.get("stopwords") or []):
            terms.discard(t)
    return terms, hits


def classify(clause: str) -> str:
    low = C.norm_text(clause).lower()
    m = sum(1 for c in METHOD_CUES if c in low)
    k = sum(1 for c in CONDITION_CUES if c in low)
    if m > k and m:
        return "method"
    if k:
        return "condition"
    return "object"


def main() -> None:
    ap = argparse.ArgumentParser(
        description="Draft the facet/query plan from the probed research question.",
        epilog="Example: python3 scripts/build_queries.py --work /app/work",
    )
    ap.add_argument("--input", default="/input",
                    help="accepted for a uniform command shape; this phase reads probe.json")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--max-queries", type=int, default=12)
    ap.add_argument("--out", default=None, help="plan path (default <work>/plan.json)")
    args = ap.parse_args()

    work = C.ensure_dir(args.work)
    probe_path = os.path.join(work, "probe.json")
    if not os.path.isfile(probe_path):
        C.fail(C.EXIT_NODATA, "probe.json missing", "run scripts/probe.py first")
    probe = C.read_json(probe_path)
    question = probe.get("question") or ""
    if not question:
        C.fail(C.EXIT_NODATA, "no research question detected",
               "the case file has no question field; do not invent one - report this instead")

    lexicon = load_lexicon()
    clauses = [c for c in (C.norm_text(x) for x in CLAUSE_SPLIT.split(question)) if c] or [question]

    facets, queries = [], []
    for clause in clauses:
        terms, hits = expand_clause(clause, lexicon)
        if not terms:
            continue
        role = classify(clause)
        fid = f"f{len(facets) + 1}"
        facets.append({
            "id": fid,
            "role": role,
            "label": clause[:120],
            "terms": sorted(terms)[:24],
            "lexicon_hits": hits,
            "required": True,
            "agent_note": "",
        })
    if not facets:
        facets = [{"id": "f1", "role": "object", "label": question[:120],
                   "terms": sorted(C.tokenize(question))[:24], "lexicon_hits": [],
                   "required": True, "agent_note": ""}]

    for i, facet in enumerate(facets, 1):
        queries.append({
            "id": f"q{i}",
            "facet": facet["id"],
            "text": " ".join(facet["terms"][:8]),
            "terms": facet["terms"],
            "target": "local-corpus",
            "executed": False,
            "note": "draft: refine wording for the actual literature language before running rank.py",
        })
    queries = queries[:args.max_queries]

    plan = {
        "skill_version": C.SKILL_VERSION,
        "question": question,
        "language_of_question": "zh" if CJK.search(question) else "en",
        "facets": facets,
        "queries": queries,
        "draft": True,
        "model_refinement_required": True,
        "refinement_guidance": (
            "Add domain synonyms, abbreviations and the English wording the sources actually use. "
            "Move terms between facets when the draft mis-tags a role. Keep f* ids stable."
        ),
    }
    # ---- lint: do the draft's terms actually occur in the harvested corpus? ----
    lint = {"checked": False}
    records_path = os.path.join(work, "records.jsonl")
    if os.path.isfile(records_path):
        corpus = set()
        for rec in C.read_jsonl(records_path):
            corpus |= C.content_terms(" ".join(filter(None, [
                rec.get("title", ""),
                " ".join(rec.get("keywords") or []),
                (rec.get("abstract") or "")[:2000],
            ])))
        if corpus:
            in_corpus, missing = [], []
            for facet in facets:
                for term in facet["terms"]:
                    (in_corpus if term.lower() in corpus else missing).append(term)
            ratio = len(in_corpus) / max(len(in_corpus) + len(missing), 1)
            lint = {
                "checked": True,
                "terms_matched": len(in_corpus),
                "terms_missing": len(missing),
                "match_ratio": round(ratio, 3),
                "missing_sample": missing[:15],
            }
            if ratio < 0.34:
                lint["verdict"] = (
                    "the draft barely overlaps the corpus - almost always a language or "
                    "wording mismatch. Rewrite the facet terms in the language the records use "
                    "before ranking, or the ranking will be meaningless"
                )
                C.eprint("WARN plan nearly disjoint from the corpus: rewrite the terms (see plan.json lint)")
            else:
                lint["verdict"] = "the draft overlaps the corpus; refine wording, then rank"
    plan["lint"] = lint

    out = args.out or os.path.join(work, "plan.json")
    C.write_json(out, plan)

    C.banner("queries", "OK", {"facets": len(facets), "queries": len(queries),
                               "draft": "yes"})
    C.eprint("  next: refine plan.json (synonyms/abbreviations/cross-language), then run rank.py")
    C.emit({
        "ok": True, "plan": out, "draft": True,
        "facets": [{"id": f["id"], "role": f["role"], "n_terms": len(f["terms"]),
                    "label": f["label"][:60]} for f in facets],
        "untranslated": [f["id"] for f in facets if not f["lexicon_hits"]],
        "lint": plan.get("lint"),
        "note": "this is a draft; the agent owns cross-language wording",
    })


if __name__ == "__main__":
    main()
