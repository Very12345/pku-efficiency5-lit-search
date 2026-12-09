# EXAMPLE — real bibliographic data, not an official case

Two things make this example different from `example-01`: the records are **real**
(real DOIs, real titles, real venues, as published by Crossref) and the question
is in one language while the literature is in another.

It is still an example. The five records are a trimmed export, not one of the
platform's fixed cases, and `result.json` here is not a submitted answer.

## Input

`input/crossref_response.json` is a trimmed Crossref REST response: five records
from the query *"CRISPR adenine base editor RNA off-target"*, retrieved
2026-12-10. Crossref publishes this metadata openly; it is reproduced only to
demonstrate the parse. Each record keeps `DOI`, `title`, `author`, `issued`,
`container-title`, `type`, optional `abstract`, and `is-referenced-by-count`.

`input/case.json` asks an English question and declares `top_k: 5` plus a
contract of six fields.

## Run it

```bash
cd <skill-root>
python3 scripts/probe.py         --input examples/example-02-real/input --work /tmp/ex2
python3 scripts/extract.py       --input examples/example-02-real/input --work /tmp/ex2
python3 scripts/build_queries.py --work /tmp/ex2
#   edit /tmp/ex2/plan.json (see plan.json here for the refined version)
python3 scripts/rank.py          --work /tmp/ex2 --top 5 --table
python3 scripts/emit.py          --work /tmp/ex2 --out /tmp/ex2-result.json --check
```

## What the run shows

- `extract` finds 5 records, 5 with a resolvable DOI, none needing a merge.
- `rank` grades 3 `core`, 1 `related`, 1 `background`.
- The `background` row is the mouse-embryo CBE4 study: it measures off-target
  mutations, but the question asks about *engineering or delivery that reduces
  RNA off-target*, and that facet is empty for it.

That is the intended behaviour of the facet rule, and it is worth checking that
you agree with it before trusting a run on your own topic. If you disagree, the
fix is in `plan.json` (the facet roles), not in the ranking code.
