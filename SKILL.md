---
name: literature-search
description: Retrieves and ranks academic literature for a research question using only the evidence supplied in the run directory, keeping per-paper provenance, facet coverage and explicit gaps. Use for 学术文献检索、文献调研、找相关论文、literature search, systematic retrieval, citation-free bibliography building, or when a case asks for ranked candidate papers with a traceable query and screening record. Not for full-text reading, summarising one paper, or writing prose.
license: MIT
compatibility: Python 3.9+ standard library only. No network access required or attempted on the official path.
metadata:
  author: efficiency-5
  version: "1.0.0"
---

# Literature search: find the papers, keep the screening evidence

Answers one question: **given a research question and the material in the run
directory, which papers are relevant, in what order, and how does a reviewer
check each claim?**

Every phase runs through its script. The scripts are not an optional helper you
may skip when the corpus looks small: they are what produces the provenance
trail and the deterministic ranking the review depends on. If you are about to
write your own parsing snippet, import a spreadsheet, or eyeball the records,
that is a bug - run the phase script instead.

What is genuinely yours is the judgement a script cannot make: reading the
question correctly, choosing the research wording the literature actually uses,
and grading the borderline papers.

## Hard rules

1. **Evidence comes only from the run directory.** Records, responses and
   documents that are not in `/input` are not evidence. Do not add papers from
   memory.
2. **Never invent bibliographic data.** No DOI, year, venue or author that did
   not come out of a file. If a field is missing, it stays missing and is
   reported.
3. **`result.json` contains only the keys the case allows.** Everything else
   goes into the separate evidence files the scripts write.
4. **Report what failed.** Empty results, unreadable files and uncovered facets
   are part of the answer, not something to paper over.
5. **No network on the official path.** The scripts never call out. Local
   development may use the network; the submitted run must not depend on it.

## Inputs

| Path | Meaning |
|---|---|
| `/input/case.json` | case id, research question, constraints, `output_contract` |
| `/input/**` | materials: archived database responses, exported records, PDFs, notes |
| `/app/work` | scratch; intermediate evidence you may keep |
| `/app/output/result.json` | the deliverable |

Run everything from the skill root. The evaluator installs this skill at
`/skills/weekly-skill`; if `scripts/probe.py` is not found, that is where you
are and `cd /skills/weekly-skill` first. On the official layout the defaults
already point at `/input`, `/app/work` and `/app/output`, so the commands below
need no arguments.

Two environment checks before you start, once:

```bash
python3 -V || python -V          # use whichever name exists; scripts need 3.9+
ls /input 2>/dev/null | head      # if this fails you are not on the official layout
```

If `/input` does not exist (a local run, or a Windows dev box), pass the paths
explicitly: every phase accepts `--input` and `--work`, and only `emit.py` takes
`--out` (the deliverable). Without them the scripts exit 3 with a message rather
than silently reading nothing. Having to pass paths is not a reason to do the
phase by hand.

## Pipeline

Run these in order. Each step prints one `OK`/`WARN`/`FAIL` line to stderr and a
small JSON summary to stdout - read that line, not the whole file.

**Shortcut:** `python3 scripts/run_all.py` runs P0-P2 in one call and stops at the
plan; after you edit `plan.json`, `python3 scripts/run_all.py --finish` runs P3-P4.
Both invoke the same phase scripts, so the per-phase commands below still work and
are what you use when a stage misbehaves.

### P0 - probe

```bash
python3 scripts/probe.py
```

Prints `mode` (`local` | `case_only` | `empty`), whether a contract was found,
its field names, and which material files exist.
`FAIL`/`mode=empty` → nothing to read. Skip to P4 with `--status failed` and say
why; do not invent material.

### P1 - harvest

```bash
python3 scripts/extract.py
```

Pulls bibliographic records out of every readable file (Crossref/Europe PMC/OpenAlex
JSON, JSONL, CSV/TSV, XML, RIS/EndNote, BibTeX, and PDF text when an extractor exists),
merges duplicates and
keeps field conflicts instead of overwriting them. Prints record counts,
duplicate groups and unreadable files.

`unique_records=0` is a valid outcome. Run P2/P3 anyway and let P4 record the
empty result.

### P1b - incremental import state

```bash
python3 scripts/stages.py
```

Material often arrives in more than one import: an earlier snapshot, then a later
one that repeats some records, adds others and updates a few. Merging everything
into one corpus throws that history away.

This stage rebuilds it from `work/observations.jsonl` (one row per record per
file, written before merging) and reports, per record: `initial`, `added`,
`duplicate`, or `updated` - plus which fields changed, in which import, and
whether the change is a key bibliographic field or just source variance.

**Ordering is only claimed when there is evidence for it**, and the evidence is
reported with its strength:

| `ordering_basis` | Confidence | Source |
|---|---|---|
| `declared:imports` | high | the case file names its own imports |
| `filename` | medium | dates or sequence numbers in file names |
| `embedded-date` | medium | a retrieval timestamp inside the snapshot |
| `none` | none | nothing to order by |

With `none` the run reports a single import and says so; it does **not** guess an
order from file modification times (a copy or a checkout reorders them). If you
have a reason to accept that risk, `--allow-mtime` makes it explicit and labels the
result as weak.

### P2 - draft the query plan, then refine it (your main job)

```bash
python3 scripts/build_queries.py
```

Writes `plan.json` with facets split into `object` / `method` / `condition` and
terms translated through a small built-in glossary. The draft is mechanical and
partly wrong - that is expected.

It also reports a **lint**: how many of the draft's terms actually occur in the
harvested corpus. `match_ratio` below ~0.34 means the plan is disjoint from the
records - nearly always a language or wording mismatch. Treat that warning as
blocking: ranking against a disjoint plan produces a meaningless order, and no
later step fixes it.

**Now edit `plan.json` yourself.** This is the step the script cannot do:

- Read the research question in its original language. If the literature is in
  another language (a Chinese question over English records is the normal case),
  write the terms the sources actually use.
- Add domain synonyms, abbreviations (e.g. `CBE`, `ABE`) and spelling variants.
- Fix the role tags: `object` = what is studied, `method` = how it is studied,
  `condition` = the setting, comparison or outcome constraint.
- Keep the `f*` ids stable. Drop a facet only if it is genuinely not part of the
  question.

Then say in one line which facets you rewrote. Do not spend turns re-reading
the whole file; edit the `terms` arrays and `role` fields.

### P3 - rank

```bash
python3 scripts/rank.py --top 20 --table
```

Scores each record on facet coverage, title overlap, metadata completeness and
citation count, then labels it `core` (covers the object **and** a method or
condition), `important`, `related`, or `background`.

If a whole facet is missing from the first pass, the ranker automatically makes
**one** supplementary pass using terms mined from the papers already found, and
records which papers it promoted. It never loops.

Read the table, not the JSON. If the ordering looks wrong, the usual cause is
wrong facet terms in `plan.json` - fix the plan and re-run, do not hand-edit the
ranking.

The ranker **refuses to run** when the plan overlaps less than 15% of the corpus
vocabulary: a ranking built on a disjoint plan looks like a ranking and means
nothing. Fix the wording; `--force` exists only for the rare case where the low
overlap is real.

### P4 - emit

```bash
python3 scripts/emit.py --out /app/output/result.json --check
```

Renders `result.json` strictly against the case's `output_contract`. Field names
are mapped from the contract, including per-item names
(`paper_title` → title, `publication_year` → year, `why_relevant` → rationale).

`--check` exits `5` when a check fails; read `emit_check.json`. A contract field
with no matching value is written as `null` and listed in
`work/contract_resolution.json` - report it, do not guess.

When the case declares `top_k`, that many rows are returned in rank order, even
if the tail is background. When it declares no `top_k`, background rows are left
out of the answer list (they stay in `candidates_full.json`) and at most 20 rows
are returned. Pass `--include-background` to override the second behaviour.

Also written next to the result: `candidates_full.json`, `evidence.json`
(coverage, omissions, uncertainty, ranking basis, query plan) and - when the
material has imports - `incremental.json` (the full per-record arrival history,
recomputable from `work/observations.jsonl`).

If the case's contract has a field for it (`incremental`, `import_history`,
`changes`, `audit`...), a compact form goes there too; otherwise it stays in the
separate file rather than being forced into a key the contract does not allow.

Then prove it traces back:

```bash
python3 scripts/verify.py
```

Re-reads `/input` from scratch and checks that every returned DOI or title
really exists there, and that every reported file hash still matches. Exit `5`
means a candidate does not trace back - fix or drop it before submitting. This
is the check a reviewer will run, so run it first.

### P5 - say what you did

One short paragraph: candidates returned, tiers, which facets stayed thin, which
files were unreadable, and what you would need to do better. No restating the
table.

## Judgement you own

| Situation | What you do |
|---|---|
| Question in one language, sources in another | Rewrite facet terms in the sources' language (P2). This is the main source of recall |
| Two papers with near-identical titles | Check DOI and venue. Same title, different DOI and different method = **different papers**; never merge them by title |
| No DOI but a complete publisher-side record | Keep it. It is sourced, not junk; its lower metadata score is the cost of the missing DOI |
| Same work as preprint and journal version | Merged into one record; the year/venue disagreement stays visible in the evidence file |
| Paper matches the topic but not the method | Leave it `background`. Topical similarity is not relevance |
| Facet coverage thin for one facet | Say which facet and what it implies for coverage; do not drop the facet to look complete |
| Contract field you cannot resolve | Leave `null`, record it, report it |
| Two imports disagree on a field | Report it as a change with both values and the import it came from; never silently keep one |
| No import order is discoverable | Say so. A single-import result is honest; an invented order is not |

## When to delegate to subagents

Only if your toolset provides them, and only in these two cases:

- more than ~40 candidates need per-paper reading → split by facet, one batch
  each, same output shape;
- the case contains several independent sub-questions → one subagent per
  question.

Never delegate the P2 plan (it needs the whole question in one head), and never
let a subagent write `result.json`. If subagents are unavailable, run serially -
the pipeline does not depend on them.

## Context discipline

- Read `references/workflow.md` only when a phase behaves unexpectedly.
- Read `references/sources.md` only when you must justify why a source was or
  was not used.
- Read `references/output-contract.md` when a contract field does not map.
- `references/troubleshooting.md` for a `FAIL`, an exit code you did not expect,
  or a rate-limit/paywall question.
- Never print a whole `records.jsonl` or `ranked.jsonl` into the conversation.
  Use `--table`, `--top`, or a one-line `python3 -c` summary.

## Exit codes

`0` ok · `2` bad arguments · `3` upstream artefact missing (run the previous
phase) · `4` nothing readable · `5` contract check or traceability check failed.

## Packaging this skill

If you change the skill and hand it to the platform again, run

```bash
python3 scripts/preflight_check.py --dir .
```

first. The platform rejects a package that carries a dotfile or a `.jsonl` file
**before** any sandbox run, and a rejected package is never graded. Only `.md`,
`.json`, `.py` and `.txt` are accepted.

## Worked examples

Three, each with the commands and the expected shape in its own README. **None
is an official case result.**

| Directory | Shows |
|---|---|
| `examples/example-01/` | the smallest possible run, including a topical look-alike that must be graded `background` |
| `examples/example-02-real/` | real Crossref records, a question in one language and literature in another |
| `examples/example-03-degraded/` | broken input: `status: partial`, an empty list, and the parse error named in `known_gaps` |

Read example-03 if you only read one: the failure path is where most of the
reliability score lives.
