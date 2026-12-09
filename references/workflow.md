# Workflow reference

Read this when a phase behaves unexpectedly. The SKILL.md pipeline is the
authority; this file explains the judgement behind it.

## Facet roles

| Role | Means | Typical cues |
|---|---|---|
| `object` | what is studied: the material, organism, system, artefact | domain nouns, "X 的 Y" |
| `method` | how it is studied: assay, model, algorithm, design strategy | method, approach, model, 方法, 检测, 预测 |
| `condition` | the setting that bounds the claim: comparison, environment, outcome | under, versus, 条件, 稳定性, 效率 |

A paper is `core` when it covers the object **and** at least one of
method/condition. A paper that repeats the object noun in its title but studies
a different method is `background` - that is the single most common false
positive in topical search.

## Why the plan step is manual

The bundled glossary is deliberately small. It covers general research
vocabulary, not your domain. Cross-language recall - a Chinese question against
an English corpus, or the reverse - cannot be solved by string matching, so the
agent writes the terms. Budget one edit pass, not five.

## Stopping conditions

- Stop harvesting when `unique_records` stops growing or the file list is
  exhausted. There is no paging to do: the corpus is whatever `/input` holds.
- Stop ranking after the automatic supplementary pass. It runs at most once by
  design; a second pass mostly reorders noise.
- Stop the run when the pipeline is at P4 and the result validates. A tidy
  narrative is not worth extra model turns against a 64-request budget.

## What "complete" means here

Complete means: every supplied file was either parsed or explicitly marked
unreadable, every candidate carries provenance, and every facet you could not
cover is named. It does not mean filling a fixed candidate count. If the
material supports six papers, return six and say so.

## Reproducibility

Scores are deterministic given the same records and plan. Two runs on the same
input therefore produce the same ranking; a difference means the plan changed.
Timestamps in provenance are the only intentionally varying field.
