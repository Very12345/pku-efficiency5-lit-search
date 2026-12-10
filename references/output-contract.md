# Output contract reference

Read this when a `result.json` field does not map, or when you need to explain
what the evidence files contain.

## The rule

`result.json` holds **only the keys the case allows**. The case declares them in
`output_contract` (a JSON-Schema-like object, a `{fields: ...}` map, or a list).
`emit.py` maps each declared field to a canonical value by name and writes
nothing else.

If a declared field has no canonical value it is written as `null` and listed in
`work/contract_resolution.json`. Report that; do not fill it with prose.

## Name mapping

| Contract field name contains | Canonical value |
|---|---|
| `case_id`, `case`, `instance` | case identifier |
| `status`, `state`, `outcome` | `success` \| `partial` \| `failed` |
| `question`, `topic`, `objective` | research question as understood |
| `candidates`, `papers`, `results`, `records`, `literature`, `references` | ranked candidate list |
| `queries`, `search_log`, `strategy` | query plan actually used |
| `coverage`, `summary`, `stats` | coverage and counts |
| `omissions`, `gaps`, `missing`, `limitations` | known gaps |
| `uncertainty`, `caveats`, `confidence` | unsupported statements |

Per-item names map the same way: `paper_title`→title, `publication_year`→year,
`journal`→venue, `relevance_tier`→tier, `why_relevant`→rationale,
`source_evidence`→evidence, `rank_position`→rank.

When the contract declares item properties (JSON Schema `items.properties`), each
candidate carries **exactly** those keys - no extras.

A contract field named like `incremental`, `import_history`, `changes`, `deltas`
or `audit` receives the compact arrival summary. Every other contract gets the
same information in `incremental.json` instead - the allowed keys win, the audit
trail does not get forced into them.

## When no contract is declared

`emit.py` falls back to a documented default:
`case_id`, `status`, `question`, `candidates`, `queries`, `coverage`,
`omissions`, `uncertainty`. The fallback is recorded with
`default_contract_used: true` in `work/contract_resolution.json`, so a reviewer
can see the schema was inferred rather than given.

## Evidence files (never inside `result.json`)

| File | Holds |
|---|---|
| `candidates_full.json` | every candidate field, including abstract and per-facet coverages |
| `evidence.json` | contract resolution, coverage, omissions, uncertainty, ranking formula, query plan |
| `work/records.jsonl` | harvested records after merge, with conflicts |
| `work/coverage_extract.json` | per-file record counts and unreadable reasons |
| `work/plan.json` | the facet plan, including the agent's own edits |
| `work/facets.json` | facets, supplement pass, promoted papers |
| `work/emit_check.json` | pass/fail of the emit self-checks |
| `incremental.json` | per-record arrival history: `initial` / `added` / `duplicate` / `updated`, the fields that changed, the import each change came from, and the evidence used to order the imports |
| `work/observations.jsonl` | the raw pre-merge rows every incremental claim is recomputed from |

## Honesty requirements

- `status: partial` must be paired with a non-empty `omissions`.
- A missing DOI is `missing_but_sourced` when a file still backs the record, and
  `missing` otherwise. Do not upgrade one to the other.
- `unknown` beats a plausible guess for any field the material does not contain.
