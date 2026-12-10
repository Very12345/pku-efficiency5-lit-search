---
name: literature-search
description: Retrieves, screens and ranks academic literature for a research question using only the evidence supplied in the run directory, keeping per-paper provenance, facet coverage and explicit gaps. Use for 学术文献检索、文献调研、找相关论文、literature search, systematic retrieval, or when a case asks for ranked candidate papers with a traceable query and screening record. Not for full-text reading, summarising one paper, or writing prose.
license: MIT
compatibility: Python 3.9+ standard library only. No network access required or attempted on the official path.
metadata:
  author: efficiency-5
  version: "2.0.0"
---

# Literature search: find the papers, keep the screening evidence

Given a research question and the material in the run directory: which papers are
relevant, in what order, and how does a reviewer check each claim?

Every phase runs through its script. The scripts are not an optional helper: they
produce the provenance trail, the deterministic ranking and the artefact a
reviewer re-runs. If you are about to write your own parser, an import, or to
eyeball the records, that is a bug - run the phase script instead.

What is genuinely yours: reading the question correctly, choosing the wording the
literature actually uses, and grading the borderline papers.

## Hard rules

1. **Evidence comes only from the run directory.** Records not in `/input` are
   not evidence. Do not add papers from memory.
2. **Never invent bibliographic data.** Missing stays missing and is reported.
3. **`result.json` holds only the keys the case allows.** Everything else goes to
   the separate evidence files the scripts write.
4. **Report what failed.** Empty results, unreadable files and uncovered facets
   are part of the answer.
5. **No network on the official path.** Local development may use it; the
   submitted run must not depend on it.

## Environment check (once)

```bash
python3 -V || python -V          # use whichever exists; 3.9+
ls /input 2>/dev/null | head     # if this fails you are not on the official layout
cd /skills/weekly-skill          # the install root, if scripts are not found
```

Off-layout, every phase accepts `--input` and `--work`; only `emit.py` takes
`--out`. Having to pass paths is not a reason to do a phase by hand.

## Default pipeline

Shortcut: `python3 scripts/run_all.py` runs P0-P2 and stops at the plan; after you
edit `plan.json`, `python3 scripts/run_all.py --finish` runs the rest.

| Phase | Command | What you read from it |
|---|---|---|
| P0 probe | `probe.py` | `mode`, contract field names, `stage_evidence` |
| P1 harvest | `extract.py` | record counts, duplicate groups, unreadable files |
| P1b stages | `stages.py` - **only if `stage_evidence.present`** | arrival history; skipped otherwise, and it says so |
| P2 plan | `build_queries.py`, then you edit `plan.json` | facet roles and a lint ratio against the corpus |
| P2a constrain | `constrain.py` | which of your terms the corpus actually contains, and evidence-backed additions for the weak facets |
| P3 rank | `rank.py --top 20 --table` | tiers and per-facet coverage |
| P4 emit | `emit.py --check` | contract checks; exit 5 on failure |
| P5 verify | `verify.py` | every candidate traced back to a file, hashes intact |

Each phase prints one `OK`/`WARN`/`FAIL` line to stderr and a small JSON summary to
stdout - read that line, not the whole file.

### P2 is your main job

`build_queries.py` splits the question into `object` / `method` / `condition` and
translates what a small glossary knows. The draft is mechanical and partly wrong.
Before ranking, `constrain.py` grades every term against the corpus. A term the records
never use selects nothing: replace it with wording they do use, or drop it - do not keep
it because it sounds right. A facet no record touches is a property of the material, so
it belongs in `known_gaps`, not in a padded term list. The script can propose
evidence-backed additions for a weak facet (`--propose --apply-proposals`); it is off by
default because widening a facet is not the same as answering the question.
Rewrite the terms in the language the records actually use, fix the roles, keep the
`f*` ids. Its **lint** reports how much of the draft occurs in the corpus: below
~0.34 the plan is disjoint, and `rank.py` will refuse to run rather than produce a
meaningless order.

### Tiers

`core` covers the object **and** a method or condition; `important` several facets;
`related` one; `background` partial overlap - including the paper that matches the
object but not the method, which is the commonest false positive in topical search.

## Output

`result.json` against the contract, plus `candidates_full.json`, `evidence.json`,
and `incremental.json` only when the material had imports. `emit.py` maps field
names, including per-item ones (`paper_title`, `publication_year`, `why_relevant`),
and writes `null` plus a note for anything it cannot resolve.

## Going deeper

Read on demand, never all at once:

| When | Read |
|---|---|
| A phase misbehaves, or you need the stopping rules | `references/workflow.md` |
| You must justify using or skipping a source | `references/sources.md` |
| A contract field does not map | `references/output-contract.md` |
| An exit code, a rejection, or an access problem | `references/troubleshooting.md` |

Extended modes are documented beside this file and are **opt-in**: run the default
pipeline unless the case actually needs them.

## Context discipline

- Never print a whole `records.jsonl` or `ranked.jsonl` into the conversation.
- Prefer `--table`, `--top`, or a one-line summary.
- Subagents are optional. Delegate only when more than ~40 candidates need
  per-paper reading, or when a case has independent sub-questions. Never delegate
  the P2 plan and never let a subagent write `result.json`.

## Exit codes

`0` ok · `2` bad arguments · `3` upstream artefact missing · `4` nothing readable
· `5` contract or traceability check failed.

## Example

`examples/example-01/` is a complete synthetic run: input, refined plan, result and
a topical look-alike that must be graded `background`. **It is an example, not an
official case result.**
