# EXAMPLE — not an official case result

This directory demonstrates one complete run of the skill. Everything here is
**synthetic or illustrative**. It is not one of the platform's fixed cases, and
its `result.json` is not a submitted answer.

The DOIs here use the reserved `10.5555/` example prefix and are **placeholders**,
not real records.

Three records appear in the toy corpus, and the third is deliberately a
**topical look-alike**: its title matches "link prediction" and "relation", but
it studies gel electrophoresis. The skill grades it `background` and says why.

## Run it

```bash
cd <skill-root>

python3 scripts/probe.py        --input examples/example-01/input --work /tmp/ex-work
python3 scripts/extract.py      --input examples/example-01/input --work /tmp/ex-work
python3 scripts/build_queries.py --work /tmp/ex-work
#  ... agent edits /tmp/ex-work/plan.json (see plan.json in this folder)
python3 scripts/rank.py         --work /tmp/ex-work --top 5 --table
python3 scripts/emit.py         --work /tmp/ex-work --out /tmp/ex-result.json --check
```

`plan.json` here is the **refined** plan, i.e. what the agent writes after P2.
The draft that `build_queries.py` produces by itself has weaker terms; that
difference is the point of the step.

## Expected output

`result.json`, strictly limited to the case's declared contract:

```json
{
  "case_id": "example-01-synthetic",
  "status": "success",
  "research_question": "How is machine learning used to predict link directions in knowledge graphs?",
  "ranked_papers": [
    {"rank_position": 1, "paper_title": "...", "relevance_tier": "core", "why_relevant": "covers the research object and at least one of method/condition: ..."},
    {"rank_position": 2, "relevance_tier": "related"},
    {"rank_position": 3, "relevance_tier": "background",
     "why_relevant": "matches the research object but not the method; topical look-alike: ..."}
  ],
  "known_gaps": []
}
```

Note what changed between rank order and grading: rank 3 is the
highest-scoring *look-alike* only if you sort lexically; the tier rule demotes it
because the method facet is empty.

Two evidence files are written next to the result, and are where the detail
lives: `candidates_full.jsonl` and `evidence.json`.
