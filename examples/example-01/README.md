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

Three rows, because this case asks for `top_k: 3` and an explicit k is honoured
in rank order. What matters is the grading, not the count:

| rank | tier | what the tier says |
|---|---|---|
| 1 | `core` | covers the research object **and** the method |
| 2 | `core` | a survey: object and condition covered, and the method-mismatch rule is waived for reviews |
| 3 | `background` | *"matches the research object but not the method; topical look-alike"* |

Row 3 is the trap: its title repeats "link prediction" and "relation", its
abstract even contains the words "machine learning" - inside the sentence *"no
machine learning and no knowledge graph"*. The negation check is what keeps it
out of the core list. Keyword relevance would put it in the list
without comment; this skill keeps it and labels why it does not belong.

`result.json` is trimmed to the declared contract:

```json
{
  "case_id": "example-01-synthetic",
  "status": "success",
  "research_question": "How is machine learning used to predict link directions in knowledge graphs?",
  "ranked_papers": [
    {"rank_position": 1, "relevance_tier": "core"},
    {"rank_position": 2, "relevance_tier": "core"},
    {"rank_position": 3, "relevance_tier": "background",
     "why_relevant": "matches the research object but not the method; topical look-alike: ..."}
  ],
  "known_gaps": []
}
```

If the case had declared **no** `top_k`, the same run would return rows 1-2 in
`result.json` and leave row 3 in `candidates_full.json`. That difference is the
one behaviour to remember from this example.
