# MindGraph: making mental models scalable with AI (prototype)

Prototype repository for the Stage-1 proposal "Making Mental Models Scalable with AI: The MindGraph Method" (A. Guido, D. Secchi), *Organization Science* special issue "AI-Assisted Frontiers in Organizational Science".

The instrument reads a free-text answer, for example to "In your own words, what causes X, and how are the causes related?", and returns the respondent's causal mental model as a directed acyclic graph (DAG) over the factors of an *a priori* taxonomy. The model is validated as a coder: on a benchmark sample, its agreement with two trained human coders is compared with the agreement between the two humans.

> **Status: proof of concept.** The code, prompts and taxonomies are the ones used in the Climate Change Narratives project. Survey responses, human codings and model outputs from that project are **not** released. All example data in this repository are synthetic.
>
> **Versions.** The repository as submitted with the Stage-1 proposal is preserved at tag [`v0.1-orgsci-stage1`](https://github.com/andreaguido/mindgraph/tree/v0.1-orgsci-stage1) (scripts `src/dag_coder.py` and `src/agreement.py`). The `dev` branch turns it into the installable Python package `mindgraph-dag` (import name `mindgraph`); the instrument is unchanged.

## Workflow

```
text corpus ──> 1 taxonomy ──> 2 LLM coder ──> 3 validation ──> deployment
                     ^               ^              │ below target:
                     └───────────────┴──────────────┘ diagnose, revise, re-benchmark
```

1. **Taxonomy** (`src/mindgraph/taxonomies/`). The researcher fixes the factors a respondent may name as causes of the outcome, each with a definition, examples and boundary rules. This is the only domain-specific input.
2. **LLM coder** (`mindgraph code`; `src/mindgraph/coder.py`, `src/mindgraph/prompts/`). Each answer is coded independently, in its original language, in three ordered tasks: identify the factors named, link them, check coherence. The output is JSON: `{"nodes": [...], "edges": [{"source": i, "target": j}, ...]}`, where node 999 is the outcome. Parsimony rule: a link is coded only when the respondent states it; mechanisms are never inferred.
3. **Validation** (`annotation_app/`; `mindgraph agree`, `src/mindgraph/agreement.py`). Two humans code a benchmark sample in an R Shiny app that uses the same taxonomy and output format. Agreement is computed at the node level, over the fixed set of factors, and at the edge level, over directed pairs among the nodes any coder used. The script reports pairwise Cohen's κ with Po, PABAK, PPA and NPA, and three-way Fleiss' κ. The acceptance criterion is model–human agreement at least as high as human–human agreement.

## Contents

| Path | What |
|---|---|
| `src/mindgraph/coder.py` | LLM coder: `Instrument` (prompt, taxonomy, model, settings; `coding_version`), one answer or a CSV, one at a time or OpenAI Batch API, cache, batch resume |
| `src/mindgraph/dag.py` | Checks on a coded DAG (`validate`) |
| `src/mindgraph/cache.py`, `taxonomy.py`, `resources.py` | Cache of coded answers; taxonomy IDs; built-in prompts and taxonomies |
| `src/mindgraph/raters.py` | Agreement among any number of raters: pairwise and Fleiss' κ, PPA, whole graphs, per factor, disputes, bootstrap CIs (`mindgraph.agree`) |
| `src/mindgraph/agreement.py` | Three-way agreement of the submitted version (model and two coders; same definitions) |
| `src/mindgraph/cli.py` | Command line: `mindgraph code`, `mindgraph agree`, `mindgraph list` |
| `src/mindgraph/prompts/climate_cause_agent.md` | Live, validated cause prompt (climate application) |
| `src/mindgraph/prompts/generic_cause_agent.md` | Domain-neutral cause prompt: the climate rules are removed; `{OUTCOME}` is a parameter |
| `src/mindgraph/taxonomies/climate_factor_taxonomy.txt` | 25-factor taxonomy of the causes of climate change |
| `src/mindgraph/taxonomies/turnover_taxonomy_illustrative.txt` | Illustrative 11-factor taxonomy of employee turnover (**not validated**) |
| `tests/` | Tests (no API calls): the coder reproduces the submitted instrument, the agreement metrics reproduce the submitted output on the synthetic demo |
| `annotation_app/` | R Shiny app for human coding (configured for the climate taxonomy; its policy-coding task is not used by this repository) |
| `docs/technical_appendix.pdf` | Technical appendix to the Stage-1 proposal: pipeline, taxonomy, prompt, validation design, benchmark results, model comparison |
| `examples/turnover/` | Stylized manager's answer (Figure 2 of the proposal), five further invented answers, and a synthetic agreement demo |

## Install

Python 3.10 or later. The package is not on PyPI yet; install it from a clone of this repository:

```bash
git clone https://github.com/andreaguido/mindgraph.git
cd mindgraph
git switch dev
pip install -e .                 # add [dev] to also install pytest, then run: pytest
export OPENAI_API_KEY=...        # PowerShell: $env:OPENAI_API_KEY = "..."
```

The key is read only from the environment. Never commit it. `mindgraph list` shows the built-in prompts and taxonomies; `--prompt` and `--taxonomy` accept either their names or a path to your own file.

For the annotation app (R): `install.packages(c("shiny", "shinyjs", "visNetwork", "dplyr", "readr", "DT"))`, then `shiny::runApp("annotation_app")`.

## Quickstart

Code the stylized turnover answer three times, as in Figure 2 of the proposal (this makes 3 API calls):

```bash
mindgraph code --prompt generic_cause_agent \
    --taxonomy turnover_taxonomy_illustrative \
    --outcome "employee turnover" \
    --text-file examples/turnover/response.txt --repeats 3
```

The result reported in the proposal is in `examples/turnover/figure2_output.json` (coded with the submitted version, whose prompt differed slightly; see Reproducibility notes).

Code a CSV of answers (columns `participant_code` and `narrative`); add `--batch` for the asynchronous Batch API (about half the price) and `--cache` to code only what is not coded yet:

```bash
mindgraph code --prompt generic_cause_agent \
    --taxonomy turnover_taxonomy_illustrative \
    --outcome "employee turnover" \
    --input examples/turnover/responses.csv --output outputs/turnover_dags.json \
    --cache outputs/turnover_cache.jsonl
```

Each output record holds the answer, the coded DAG (`analysis`), the instrument (`coding_version`, `model`, `reasoning_effort`, `output_format`, `mindgraph_version`) and two diagnostics: `error` (the call failed or the output could not be parsed; `analysis` is then null) and `problems` (the DAG was coded but breaks a rule: a factor outside the taxonomy, an edge to a node that is not listed, a node in no edge, a node with no path to the outcome, a cycle; see `mindgraph.dag.validate`). Outputs with problems are kept and reported, not dropped; `--retry-invalid` asks again instead.

Further options of `mindgraph code`:

| Option | Default | What |
|---|---|---|
| `--model` | `gpt-6.1-terra` | Model |
| `--effort` | none sent | Reasoning effort; by default the model runs at its own default effort (the benchmarked setting) |
| `--output-format` | `text` | `json_schema` constrains the output to a JSON schema whose IDs are the taxonomy's (not benchmarked) |
| `--cache FILE.jsonl` | off | Reuse answers already coded under the same `coding_version`, participant and text; failed codings are never cached, so rerunning the command recodes only them |
| `--resume BATCH_ID` | off | With `--batch`: collect the results of a batch already submitted (if polling was interrupted) |
| `--max-attempts` | 2 | Calls per answer when the API fails or the output cannot be parsed (one at a time) |

The same from Python:

```python
import mindgraph

inst = mindgraph.Instrument.from_files("generic_cause_agent", "turnover_taxonomy_illustrative",
                                       outcome="employee turnover")
print(inst.coding_version)
items = mindgraph.load_csv("examples/turnover/responses.csv")
records = mindgraph.code_items(mindgraph.coder.get_client(), items, inst, cache_path="outputs/cache.jsonl")
```

Compute agreement on the synthetic demo (no API calls). Each `--rater` is a name and a coding: a model output of `mindgraph code` or a human CSV from `annotation_app/`. Give as many raters as you have (model runs, coders):

```bash
mindgraph agree --taxonomy turnover_taxonomy_illustrative \
    --rater model=examples/turnover/agreement_demo/model.json \
    --rater A=examples/turnover/agreement_demo/coder_A.csv \
    --rater B=examples/turnover/agreement_demo/coder_B.csv \
    --out-dir outputs/agreement_demo
```

The same from Python, with the tables as pandas DataFrames:

```python
import mindgraph

res = mindgraph.agree(
    {"model": "examples/turnover/agreement_demo/model.json",
     "A": "examples/turnover/agreement_demo/coder_A.csv",
     "B": "examples/turnover/agreement_demo/coder_B.csv"},
    taxonomy=mindgraph.builtin_path("taxonomies", "turnover_taxonomy_illustrative"),
)
res.pairwise      # every pair: Po, kappa, PABAK, PPA, NPA on factors and links; exact match and Jaccard of whole graphs
res.fleiss        # Fleiss' kappa for all raters together (three or more)
res.per_factor    # agreement on each factor
res.disputes      # links one rater coded and the other did not, most contested first
res.sample        # answers per rater, failed codings, answers used
```

What is compared:

- **Answers**: those coded by every rater. A failed model coding (`analysis` null) drops the answer for all raters; it does not count as "no causes".
- **Factors**: for each answer, every factor of the taxonomy is an item, coded or not by each rater. A factor counts as coded when it appears in one of the answer's links.
- **Links**: for each answer, every ordered pair of distinct nodes that either rater used (the outcome included) is an item. An answer in which no rater coded a link adds no link items.
- **Measures**: counts are pooled over answers. PPA = 2·n11 / (2·n11 + n10 + n01), the share of coded items on which the raters match (the "match share" of Andre et al.); NPA is the same for items neither rater coded; Cohen's κ and PABAK correct Po for chance. Whole graphs: share of answers with identical link sets, and mean Jaccard index of the link sets.
- **Confidence intervals**: percentile bootstrap over answers (default 2,000 resamples, seed 0; `--bootstrap`, `--seed`, `--level`).

These definitions are those of the submitted version: on the synthetic demo and on the climate benchmark, the estimates equal its numbers. The submitted command still works and writes its four CSVs (`mindgraph agree --gpt-cause-json ... --h1-cause ... --h2-cause ...`; `mindgraph.run_agreement`).

## Using your own taxonomy

1. Write a taxonomy file in the format of `src/mindgraph/taxonomies/turnover_taxonomy_illustrative.txt`: one `#ID Name` line per factor, followed by a definition and an example. IDs are integers; 999 is reserved for the outcome.
2. Start from a copy of `src/mindgraph/prompts/generic_cause_agent.md`. Add disambiguation rules as recurring disagreements appear in benchmark coding; the climate prompt shows what mature rules look like.
3. Have two people code a benchmark sample (in our application, 30 answers per language), blind to the model output. Run `mindgraph code` on the same answers and compare with `mindgraph agree --taxonomy <your taxonomy> --rater model=... --rater coder1=... --rater coder2=...`; `disputes` shows where coders and model part ways.
4. Deploy on the full corpus only once model–human agreement reaches the human–human level. Re-benchmark after any change to the prompt, the taxonomy or the model.

## Reproducibility notes

- **The default request is the validated one.** With the climate prompt and taxonomy, `mindgraph code` sends exactly the request of the validated runs of the Climate Change Narratives project (benchmark of 27 October 2026 and full run of 4 November 2026): Chat Completions, the same system prompt and user message, `max_completion_tokens` 10000, and no reasoning parameter, so `gpt-6.1-terra` runs at its default effort. One-at-a-time coding and the Batch API send the same request.
- **Versioned coding.** Every output record stores `coding_version`, a fingerprint of everything that can change the output: the filled system prompt (template + taxonomy), the user message, the request format, the model, the reasoning effort and the output format. Settings left at their default are not part of it, so a setting added in a later version does not change existing fingerprints. Results produced under different instruments cannot be mixed by accident, and `--cache` never reuses a coding made under another instrument.
- **Fingerprint versions.** Fingerprints now start with `v2-`. The submitted version used scheme v1 (12 hex characters, no prefix), which covered only the system prompt and the model. For the instruments below, the two identify the same request:

  | Instrument | v1 | v2 |
  |---|---|---|
  | Climate prompt + 25-factor taxonomy, `gpt-6.1-terra`, default effort (validated) | `a8f9d05d4ac0` | `v2-9b98d5f97dd5` |

  The v1 scheme did not cover the user message. The submitted version's message said "according to the taxonomy" instead of "according to the factor taxonomy" (the wording of the validated runs, used again now), so its outputs, including `examples/turnover/figure2_output.json`, came from a slightly different request than their v1 fingerprint suggests. `Instrument.coding_version_v1` still computes the old fingerprint. Since 0.2 the first line of `generic_cause_agent` no longer names a field ("You are an expert in causal reasoning." instead of "... in organizational behavior and causal reasoning."), so the turnover example has a new fingerprint as well.
- **Non-determinism.** Reasoning models do not return identical output across calls. Use `--repeats` to measure how stable the output is for a given answer.
- **Data.** The benchmark data (60 responses in English and French, two human codings and the model outputs) are not released. Every data file in this repository is synthetic; to validate the coder, annotate a benchmark sample of your own corpus with `annotation_app/` and run `mindgraph agree`.

## Origin

The pipeline was built for the Climate Change Narratives project (Guido, Fares, Dubois, Romaniuc, Sapone). This repository is a curated copy. The climate cause prompt, the factor taxonomy, the annotation app and the cause agreement metrics are unchanged; the coder is a domain-neutral version of the project's CLI that sends the same request, with a cache in place of the project's per-participant registry.

## License

MIT. See `LICENSE`.
