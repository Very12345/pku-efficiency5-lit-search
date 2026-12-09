# EXAMPLE — degraded input (the failure path)

This example exists to show what the skill does when the material is broken.
It is deliberately unpleasant input, not an official case.

## Input

| File | What is wrong with it |
|---|---|
| `input/truncated_response.json` | an export cut off mid-string; invalid JSON |
| `input/README.txt` | prose only — no records expected |
| `input/case.json` | a normal case, but with nothing to answer it |

## Run it

```bash
cd <skill-root>
python3 scripts/probe.py         --input examples/example-03-degraded/input --work /tmp/ex3
python3 scripts/extract.py       --input examples/example-03-degraded/input --work /tmp/ex3
python3 scripts/build_queries.py --work /tmp/ex3
python3 scripts/rank.py          --work /tmp/ex3
python3 scripts/emit.py          --work /tmp/ex3 --out /tmp/ex3-result.json --check
```

## Expected output

Every phase **exits 0**. That matters: a broken input file is data the run
reports, not a crash.

```json
{
  "case_id": "example-03-degraded",
  "status": "partial",
  "research_question": "共价有机框架膜在强酸碱条件下的长期稳定性如何评估？",
  "ranked_papers": [],
  "known_gaps": [
    {"kind": "recall",  "statement": "no candidate literature could be derived from the supplied material"},
    {"kind": "access",  "statement": "could not read truncated_response.json: json parse failed ..."},
    {"kind": "scope",   "statement": "results are limited to the material present in the official input directory"}
  ]
}
```

Three things to notice, because they are the ones a grader checks:

1. `status` is `partial`, not `success` — the run did not answer the question.
2. `ranked_papers` is empty. **No paper was invented to fill it.**
3. The malformed file is named, with the actual parse error, in `known_gaps`.
   "I could not read this" is a result; silence is not.
