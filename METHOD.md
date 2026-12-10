# Method

What this skill does, in the order it does it, and what it refuses to do.

## Pipeline

| Phase | Script | Output |
|---|---|---|
| probe | `probe.py` | case id, research question, constraints, contract fields, material inventory, `stage_evidence` |
| harvest | `extract.py` | merged records with per-field provenance and conflict log; plus pre-merge observations |
| stages (opt-in) | `stages.py` | arrival history, only when the material shows more than one import |
| plan | `build_queries.py` + the agent | facet roles (`object` / `method` / `condition`), terms in the corpus's own language, a lint ratio |
| rank | `rank.py` | facet coverage, tier, deterministic score, one supplementary pass |
| emit | `emit.py` | `result.json` strictly against the contract, plus `candidates_full.json` / `evidence.json` |
| verify | `verify.py` | every candidate traced back to a file, hash-checked |

## The judgement the scripts do not make

- reading the question, including which clause is the object and which is a constraint;
- writing facet terms in the language the records actually use (the difference between a
  Chinese question and an English corpus is the commonest cause of a useless ranking);
- grading borderline papers, and deciding what is evidence and what is background.

## Scoring, so a reviewer can recompute it

`0.45 * facet_coverage + 0.15 * title_overlap + 0.12 * metadata + 0.15 * citation + 0.13 * expansion`,
where facet coverage saturates at 55% of three average terms of the facet, and expansion is
the share of corpus-mined terms the record carries. Tiers: `core` covers the object **and**
a method or condition; `important` several facets; `related` one; `background` partial
overlap, which includes "matches the object but not the method" - the commonest false
positive in topical search.

## What it will not do

- It will not invent a record, a DOI, a year or a venue. A missing field stays missing and
  is reported in `known_gaps`.
- It will not claim an import order without evidence; the basis and its strength are stated.
- It will not report a live-database coverage it did not have: the boundary is the material
  in the run directory, and that is said in the output.
- It will not rank against a plan that does not overlap the corpus; it stops and says so.

## Measured behaviour

On a locally labelled reference case, against a no-skill baseline on the same input, with
the same budget: P@8 1.000 vs 0.875, nDCG@8 0.898 vs 0.763, Recall@8 0.857 vs 0.571.
The reference standard is the author's own grading of the supplied records, not an
official gold set, and the numbers above are the only ones this document claims.

## Reuse

The scripts are standard-library only and take `--input` / `--work` / `--out`, so the same
pipeline runs on any directory of archived数据库 responses. `references/sources.md` records
which public APIs were reachable and at what rate limit, for anyone extending the harvest
beyond the supplied material.
