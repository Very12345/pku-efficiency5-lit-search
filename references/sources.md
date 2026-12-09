# Source reference

Read this when you must justify why a source was or was not used. The official
path is offline: this file exists so the run can say honestly what the supplied
evidence stands in for, and so a local-development run knows what is reachable.

## What the official run uses

Only files under `/input`. A Crossref or Europe PMC response saved into the run
directory is evidence; the live service is not queried. State that boundary in
the coverage section rather than implying live coverage.

## Verified reachability (checked 2026-12-10, dev machine)

| Source | Kind | Keyless | Observed | Notes |
|---|---|---|---|---|
| Crossref REST | general metadata | yes | 200, ~1s | richest bibliographic fields; `mailto` moves you to the polite pool |
| Europe PMC | biomedicine | yes | 200, ~3s | references and citations for PMC records |
| PubMed E-utilities | biomedicine | yes | 200, ~1s | esearch/esummary; no key under 3 req/s |
| arXiv API | physics/CS/math preprints | yes | 200, ~1s | https endpoint; http returns 301 |
| DOAJ | open-access journals | yes | 200 | article metadata only |
| ERIC | education | yes | 200 | JSON via api.ies.ed.gov |
| OpenAIRE | EU repositories | yes | 200 | XML by default |
| DataCite | datasets, software | yes | 200 | complements Crossref for non-articles |
| bioRxiv / medRxiv | life-science preprints | yes | 200 | per-DOI details endpoint |
| OpenAlex | general | **key now required** | 429 without key | budget-based; no-key callers share an IP budget |
| Semantic Scholar | general | key recommended | 429 without key | unauthenticated pool is heavily throttled |
| CORE | aggregator | key required | 429 | |
| DBLP | CS bibliography | no bot wall? | 202 bot check | HTML challenge from some IPs |
| INSPIRE-HEP | high-energy physics | yes | bot check | |
| BASE | aggregator | no | denied | IP allowlist |

Crossref list queries are limited to 3 req/s with 3 concurrent when using
`mailto` (public pool: 1 req/s), per Crossref's 2025-11-05 rate-limit
announcement.

## Discipline routing (for local development)

| Domain | First choice | Then |
|---|---|---|
| biomedicine | Europe PMC | PubMed, bioRxiv, Crossref |
| physics / astro | arXiv | INSPIRE-HEP, ADS (token) |
| CS / ML | arXiv, DBLP | Semantic Scholar, Crossref |
| chemistry / materials | Crossref | ChemRxiv, PubChem (compounds) |
| earth / environment | Crossref | OpenAIRE, DataCite |
| economics / social | RePEc/IDEAS | Crossref, ERIC (education) |
| humanities | DOAJ | OpenAIRE |
| datasets / software | DataCite | Zenodo, figshare |

When a domain is not in this table, say so and name the registry you would
check. Do not pretend a general index covers a specialised database: coverage
claims are part of the answer.

## Metadata quality, in practice

- Crossref: authoritative DOI, title, venue, year; abstracts usually absent.
- Europe PMC / PubMed: MeSH terms and abstracts; venue sometimes abbreviated.
- arXiv: preprint only; DOI frequently absent, journal version elsewhere.
- Aggregators: duplicate aggressively across versions - expect the same work as
  preprint, conference and journal entries with different years.
