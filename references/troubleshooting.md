# Troubleshooting

Read this on an unexpected exit code, a `FAIL` line, or a question about
rate limits and access.

## Exit codes

| Code | Meaning | Do |
|---|---|---|
| 0 | ok, including "zero records" | continue |
| 2 | bad arguments | fix the command |
| 3 | upstream artefact missing | run the previous phase |
| 4 | nothing readable under the input directory | emit `status: failed` with the reason |
| 5 | contract self-check failed | read `work/emit_check.json` |

## Symptom → cause

**`probe` reports `mode=empty`**
No readable or binary material at all. Do not synthesise a corpus. Emit a failed
result naming the missing material.

**`extract` reports `unique_records=0` but files exist**
The files are prose, images, or a record shape the harvester does not recognise.
Check `work/coverage_extract.json` for per-file errors. If a file is genuinely a
record export with unusual field names, say so in the omissions - do not
hand-write records from a screenshot or from memory.

**Record counts look far too high**
Nested reference lists were probably harvested as papers. The harvester skips
`reference`, `relation`, `assertion` and similar subtrees; if a new nesting shows
up, the fix belongs in `_common.SKIP_SUBTREES`, not in a manual filter.

**Two rows for the same paper**
Different DOIs usually means two genuinely different records (preprint vs
journal). Same DOI with different years means a version conflict, which is kept
in `conflicts` on purpose. Merging by title alone is forbidden: near-identical
titles across different DOIs are common and often different work.

**`core` count is zero**
Either the corpus really holds nothing core, or the facet roles are wrong. Check
that `object` terms are what is studied and `method` terms are how it is studied;
a corpus of method papers with an object-only plan scores uniformly low.

**Ranking looks lexically driven**
It is. Without a network call there is no semantic model; coverage is a lexical
proxy, which is why the agent's grading pass and the `why_relevant` rationale
matter. Say so instead of implying semantic understanding.

## Network, limits and access (local development only)

The official path never calls out. If you are developing against live services:

- **429** - back off exponentially with jitter; after three consecutive failures
  for one source, drop that source and record it as unavailable. Do not retry in
  a tight loop.
- **Crossref** - add `mailto`; without it you share the 1 req/s public pool.
  List queries are 3 req/s and 3 concurrent in the polite pool.
- **OpenAlex** - the no-key budget is now shared per IP and is easily exhausted;
  treat a 429 as "source unavailable", not as "no results".
- **Paywalls and permissions** - record as an `access` omission. Never infer a
  paper's content from a paywalled landing page.

## Submission preflight (learned the hard way)

The platform validates the Skill's resource files **before** any sandbox run. A
rejected package never reaches the grader and does not consume a submission, so
fix and resubmit rather than assuming a zero.

Observed rejections (attempt 152888, 152890, both "not counted"):

| Rejected | Because |
|---|---|
| `outputs/.gitignore` | dotfiles are not a supported Skill resource |
| `outputs/**/candidates_full.jsonl` | `.jsonl` is not a supported Skill resource |

Accepted and used here: `.md`, `.json`, `.py`, `.txt`. Keep the submission tree
free of dotfiles, `.jsonl`, `.zip`, notebooks and anything else that is not a
document or a script.

`scripts/preflight_check.py --dir .` applies exactly this rule locally, so the
rejection is found before submitting rather than afterwards. Runtime evidence therefore goes out as a **JSON array**
(`candidates_full.json`), not JSONL.

## Recovering a broken run

The phases are independent and re-runnable. `extract` re-reads the input,
`rank` re-reads `records.jsonl` and `plan.json`, `emit` re-reads everything.
Re-run from the failing phase; there is no state to repair by hand.

If `result.json` was already written and a later step fails, **keep the
result.json that validates** and report the failure in the narrative. A valid
partial result beats no result.
