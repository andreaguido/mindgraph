"""
mindgraph.coder — code free-text answers into causal DAGs with an LLM.

Derived from narrative_gpt.py (Climate Change Narratives project). The domain
enters only through two files: a prompt template and a taxonomy. The template
may contain the placeholders {TAXONOMY_TEXT} and {OUTCOME};
they are filled with str.replace, never str.format, because the prompts contain
literal braces in their JSON examples.

An Instrument bundles everything that determines the coding: the filled prompt,
the model and the settings sent to it. Its `coding_version` is a fingerprint of
all of them (scheme v2): any change to the prompt, the taxonomy, the model, the
reasoning effort or the output format gives a new fingerprint, so results
produced under different instruments cannot be mixed silently.

The defaults reproduce the request of the validated runs (Climate Change Narratives:
terra benchmark of 2026-10-27 and full run of 2026-11-04): Chat Completions, system
prompt + user message, max_completion_tokens 10000, and no reasoning parameter, so
the model runs at its own default effort.

All requests go through the OpenAI Chat Completions API, one at a time or through
the Batch API, so both paths send the same request. The key is read from the
environment variable OPENAI_API_KEY.
The command-line interface is `mindgraph code` (see mindgraph.cli).
"""

import csv
import hashlib
import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, List, Optional

from . import __version__
from . import cache as _cache
from .dag import validate
from .taxonomy import OUTCOME_ID, taxonomy_ids

DEFAULT_MODEL = "gpt-6.1-terra"
DEFAULT_EFFORT = None  # send no reasoning parameter: the model's own default (the benchmarked setting)
OUTPUT_FORMATS = ("text", "json_schema")
MAX_OUTPUT_TOKENS = int(os.getenv("OPENAI_MAX_OUTPUT_TOKENS", "10000"))
RETRY_MAX_OUTPUT_TOKENS = 2 * MAX_OUTPUT_TOKENS  # one retry of a truncated output (sequential only)

# Bump REQUEST_FORMAT whenever the construction of the request changes in a way that
# could change the output; it enters the fingerprint.
REQUEST_FORMAT = "chat-completions-1"
# The user message of the validated runs. (The repository at v0.1-orgsci-stage1 said
# "the taxonomy" instead of "the factor taxonomy"; the v1 fingerprint did not cover it.)
USER_TEMPLATE = (
    "Analyze the following answer to the open-ended question according to the factor taxonomy:\n\n"
    '"""{ANSWER}"""\n\n'
)


# ── Instrument ─────────────────────────────────────────────────────────────────
def build_system_prompt(prompt_path: Path, taxonomy_path: Path, outcome: str | None) -> str:
    template = Path(prompt_path).read_text(encoding="utf-8")
    taxonomy = Path(taxonomy_path).read_text(encoding="utf-8")
    prompt = template.replace("{TAXONOMY_TEXT}", taxonomy)
    if "{OUTCOME}" in prompt:
        if not outcome:
            raise SystemExit("This prompt contains {OUTCOME}: pass --outcome.")
        prompt = prompt.replace("{OUTCOME}", outcome)
    return prompt


def coding_version_v1(system_prompt: str, model: str) -> str:
    """Fingerprint of the submitted version (v0.1-orgsci-stage1) and of the Narratives
    pipeline at default effort: filled prompt + model only. Kept to link old results."""
    return hashlib.sha256((system_prompt + model).encode("utf-8")).hexdigest()[:12]


def dag_schema(factor_ids) -> dict:
    """JSON schema for output_format="json_schema": node and edge IDs restricted to the taxonomy."""
    ids = sorted({int(i) for i in factor_ids} | {int(OUTCOME_ID)})
    node = {"type": "object", "additionalProperties": False, "required": ["id", "label"],
            "properties": {"id": {"type": "integer", "enum": ids}, "label": {"type": "string"}}}
    edge = {"type": "object", "additionalProperties": False, "required": ["source", "target"],
            "properties": {"source": {"type": "integer", "enum": ids}, "target": {"type": "integer", "enum": ids}}}
    return {"type": "object", "additionalProperties": False, "required": ["nodes", "edges"],
            "properties": {"nodes": {"type": "array", "items": node}, "edges": {"type": "array", "items": edge}}}


def coding_version(system_prompt: str, model: str, effort: Optional[str] = None,
                   output_format: str = "text", schema: Optional[dict] = None) -> str:
    """Fingerprint (scheme v2) of everything that can change the output.

    Settings that are None are left out, so a setting added in a later version does not
    change the fingerprint of instruments that do not use it. Token budgets are left out:
    they only decide whether an output is truncated, and truncated outputs are retried
    or reported, never kept.
    """
    payload = {
        "scheme": "v2",
        "request_format": REQUEST_FORMAT,
        "system_prompt": system_prompt,
        "user_template": USER_TEMPLATE,
        "model": model,
        "output_format": output_format,
        "reasoning_effort": effort,
        "schema": schema,
    }
    payload = {k: v for k, v in payload.items() if v is not None}
    blob = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return "v2-" + hashlib.sha256(blob.encode("utf-8")).hexdigest()[:12]


@dataclass
class Instrument:
    """Everything that determines how an answer is coded."""

    system_prompt: str
    model: str = DEFAULT_MODEL
    effort: Optional[str] = DEFAULT_EFFORT
    output_format: str = "text"
    factor_ids: Optional[set] = field(default=None, repr=False)

    def __post_init__(self):
        if self.output_format not in OUTPUT_FORMATS:
            raise ValueError(f"output_format must be one of {OUTPUT_FORMATS}")
        if self.output_format == "json_schema" and not self.factor_ids:
            raise ValueError("output_format='json_schema' needs the taxonomy's factor IDs")
        if self.effort is not None and not str(self.effort).strip():
            self.effort = None

    @classmethod
    def from_files(cls, prompt, taxonomy, outcome: str | None = None, **settings) -> "Instrument":
        """prompt, taxonomy: file paths, or names of built-in files (see `mindgraph list`)."""
        from .resources import resolve
        prompt_path, taxonomy_path = resolve("prompts", str(prompt)), resolve("taxonomies", str(taxonomy))
        return cls(build_system_prompt(prompt_path, taxonomy_path, outcome),
                   factor_ids=taxonomy_ids(taxonomy_path), **settings)

    @property
    def schema(self) -> Optional[dict]:
        return dag_schema(self.factor_ids) if self.output_format == "json_schema" else None

    @property
    def coding_version(self) -> str:
        return coding_version(self.system_prompt, self.model, self.effort, self.output_format, self.schema)

    @property
    def coding_version_v1(self) -> Optional[str]:
        """The old fingerprint, when this instrument matches what it described
        (default effort, free-text JSON); None otherwise."""
        if self.effort is None and self.output_format == "text":
            return coding_version_v1(self.system_prompt, self.model)
        return None

    def request(self, text: str, max_tokens: int = MAX_OUTPUT_TOKENS) -> dict:
        """Body of a Chat Completions request for one answer."""
        body = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": self.system_prompt},
                {"role": "user", "content": make_user_prompt(text)},
            ],
            "max_completion_tokens": max_tokens,
        }
        if self.effort is not None:
            body["reasoning_effort"] = self.effort
        if self.output_format == "json_schema":
            body["response_format"] = {"type": "json_schema",
                                       "json_schema": {"name": "dag", "schema": self.schema, "strict": True}}
        return body

    def stamp(self, record: dict) -> dict:
        """Add the instrument fields to an output record (in place); returns it."""
        record.update({"coding_version": self.coding_version, "model": self.model,
                       "reasoning_effort": self.effort, "output_format": self.output_format,
                       "mindgraph_version": __version__})
        return record


def make_user_prompt(text: str) -> str:
    return USER_TEMPLATE.replace("{ANSWER}", text)


def _prepare_json_text(output_text: str) -> str:
    text = output_text.strip()
    if text.startswith("```"):
        lines = text.splitlines()[1:]
        while lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end > start:
        text = text[start : end + 1]
    return text


def _result(analysis, problems, error) -> dict:
    return {"analysis": analysis, "problems": problems, "error": error}


def _check(text: str, inst: Instrument) -> dict:
    """Parse and validate a model output."""
    try:
        analysis = json.loads(_prepare_json_text(text))
    except json.JSONDecodeError:
        return _result(None, [], f"unparseable output: {text[:300]}")
    return _result(analysis, validate(analysis, inst.factor_ids), None)


def _from_choice(finish_reason, content, refusal, inst: Instrument, budget: int) -> dict:
    """Result from the first choice of a Chat Completions response."""
    if finish_reason == "length":
        return _result(None, [], f"output truncated at {budget} tokens")
    if refusal:
        return _result(None, [], f"refusal: {refusal}")
    return _check(content or "", inst)


# ── API ────────────────────────────────────────────────────────────────────────
def get_client():
    if not os.getenv("OPENAI_API_KEY"):
        raise SystemExit("Set the environment variable OPENAI_API_KEY first.")
    import openai
    return openai.OpenAI()


def code_one(client, inst: Instrument, text: str, max_attempts: int = 2, retry_invalid: bool = False) -> dict:
    """Code one answer. Returns {"analysis", "problems", "error"}.

    A truncated output is re-requested once with twice the token budget. An API error or
    an unparseable output is retried up to max_attempts calls in all. An output with
    problems (see mindgraph.dag.validate) is kept and reported, or retried if
    retry_invalid is set; if every attempt has problems, the last output is kept.
    """
    res = _result(None, [], "no attempt made")
    for attempt in range(max_attempts):
        try:
            for budget in (MAX_OUTPUT_TOKENS, RETRY_MAX_OUTPUT_TOKENS):
                choice = client.chat.completions.create(**inst.request(text, budget)).choices[0]
                if choice.finish_reason != "length":
                    break
            msg = choice.message
            res = _from_choice(choice.finish_reason, msg.content, getattr(msg, "refusal", None), inst, budget)
        except Exception as e:  # network or API error
            res = _result(None, [], f"{type(e).__name__}: {e}")
        if res["error"] is None and not (retry_invalid and res["problems"]):
            break
    return res


def load_csv(path: Path, delimiter: str = ",") -> list:
    csv.field_size_limit(10**9)
    items = []
    with Path(path).open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f, delimiter=delimiter):
            text = (row.get("narrative") or "").strip()
            pid = ((row.get("participant.label") or "") or (row.get("participant_code") or "")).strip()
            if text:
                items.append({"participant_code": pid, "narrative": text})
    return items


def run_sequential(client, items, inst: Instrument, pause: float = 0.2, max_attempts: int = 2,
                   retry_invalid: bool = False, on_result: Optional[Callable[[dict], None]] = None) -> list:
    """Code items one at a time; on_result(record) is called after each one (e.g. to cache it)."""
    results = []
    for i, item in enumerate(items):
        print(f"Coding {item['participant_code'] or i}...")
        rec = {**item, **code_one(client, inst, item["narrative"], max_attempts, retry_invalid)}
        if rec["error"]:
            print(f"  error: {rec['error']}")
        elif rec["problems"]:
            print(f"  problems: {'; '.join(rec['problems'])}")
        inst.stamp(rec)
        if on_result:
            on_result(rec)
        results.append(rec)
        time.sleep(pause)
    return results


def _custom_id(index: int, text: str) -> str:
    return f"{index}-{_cache.text_hash(text)[:12]}"


def _transient(e: Exception) -> bool:
    """Connection problems and server-side errors; not authentication or request errors (4xx)."""
    status = getattr(e, "status_code", None)
    return status is None or status >= 500


def _retrieve(client, batch_id: str, poll_seconds: float, max_failures: int = 10):
    """batches.retrieve, tolerating up to max_failures transient errors in a row."""
    failures = 0
    while True:
        try:
            return client.batches.retrieve(batch_id)
        except Exception as e:
            failures += 1
            if not _transient(e) or failures >= max_failures:
                raise RuntimeError(f"Polling batch {batch_id} failed ({type(e).__name__}: {e}). The batch keeps "
                                   f"running at OpenAI: collect it later with --resume {batch_id}") from e
            print(f"  polling failed ({type(e).__name__}), retry {failures}/{max_failures - 1} "
                  f"in {poll_seconds:g}s")
            time.sleep(poll_seconds)


def run_batch(client, items, inst: Instrument, poll_seconds: float = 60, resume: Optional[str] = None) -> list:
    """OpenAI Batch API on /v1/chat/completions (asynchronous, about half the price). Polls until done.

    Each request's custom_id is "<position in items>-<hash of the text>". With resume=<batch id>
    nothing is submitted: the results of that batch are collected and matched to items, which
    must be the same list as at submission (checked through the text hash).
    """
    if resume:
        batch = _retrieve(client, resume, poll_seconds)
        print(f"Resuming batch {resume} (status={batch.status})")
    else:
        lines = [
            json.dumps({"custom_id": _custom_id(i, it["narrative"]), "method": "POST",
                        "url": "/v1/chat/completions", "body": inst.request(it["narrative"], MAX_OUTPUT_TOKENS)})
            for i, it in enumerate(items)
        ]
        f = client.files.create(file=("batch.jsonl", "\n".join(lines).encode("utf-8"), "application/jsonl"),
                                purpose="batch")
        batch = client.batches.create(input_file_id=f.id, endpoint="/v1/chat/completions", completion_window="24h")
        print(f"Batch submitted: {batch.id}  (if polling stops, rerun the same command with --resume {batch.id})")
    while batch.status not in ("completed", "failed", "expired", "cancelled"):
        time.sleep(poll_seconds)
        batch = _retrieve(client, batch.id, poll_seconds)
        c = batch.request_counts
        print(f"  status={batch.status} completed={c.completed} failed={c.failed} total={c.total}")
    if batch.status != "completed":
        raise RuntimeError(f"Batch ended with status {batch.status}")

    by_id = {}
    for file_id in (batch.output_file_id, getattr(batch, "error_file_id", None)):
        if file_id:
            for line in client.files.content(file_id).text.splitlines():
                if line.strip():
                    row = json.loads(line)
                    by_id[row["custom_id"]] = row
    expected = {_custom_id(i, it["narrative"]) for i, it in enumerate(items)}
    unknown = set(by_id) - expected
    if unknown:
        raise RuntimeError(f"{len(unknown)} batch results do not match the input (e.g. {sorted(unknown)[0]}): "
                           "the input file or its order changed since submission.")
    results = []
    for i, it in enumerate(items):
        row = by_id.get(_custom_id(i, it["narrative"]))
        if row is None:
            res = _result(None, [], "missing from batch output")
        elif row.get("error") or (row.get("response") or {}).get("status_code", 200) != 200:
            res = _result(None, [], f"batch error: {row.get('error') or row['response'].get('body')}")
        else:
            choice = row["response"]["body"]["choices"][0]
            msg = choice.get("message") or {}
            res = _from_choice(choice.get("finish_reason"), msg.get("content"), msg.get("refusal"), inst,
                               MAX_OUTPUT_TOKENS)
        results.append(inst.stamp({**it, **res}))
    return results


def code_items(client, items, inst: Instrument, batch: bool = False, cache_path=None,
               resume: Optional[str] = None, max_attempts: int = 2, retry_invalid: bool = False,
               pause: float = 0.2, poll_seconds: float = 60) -> list:
    """Code a list of {"participant_code", "narrative"}; returns records in input order.

    client: an OpenAI client, or None to create one (from OPENAI_API_KEY) only if some
    answer actually needs coding. With cache_path, answers already coded under the same instrument are reused and new
    successful codings are appended to the cache; failed ones are coded again next time.
    The Batch API makes one attempt per answer (max_attempts and retry_invalid apply to
    sequential coding only): rerun with the same cache to recode the failures.
    """
    cached = _cache.load(cache_path) if cache_path else {}
    version = inst.coding_version
    records: List[Optional[dict]] = []
    todo, todo_pos = [], []
    for pos, it in enumerate(items):
        hit = cached.get(_cache.key(version, it["participant_code"], it["narrative"]))
        if hit:
            rec = {**it, **{k: v for k, v in hit.items() if k != "text_sha256"}}
            records.append(rec)
        else:
            records.append(None)
            todo.append(it)
            todo_pos.append(pos)
    if cache_path:
        print(f"Cache: {len(items) - len(todo)} of {len(items)} answers already coded under {version}")
    if todo:
        client = client or get_client()
        if batch:
            new = run_batch(client, todo, inst, poll_seconds=poll_seconds, resume=resume)
            if cache_path:
                _cache.append(cache_path, new)
        else:
            on_result = (lambda r: _cache.append(cache_path, [r])) if cache_path else None
            new = run_sequential(client, todo, inst, pause=pause, max_attempts=max_attempts,
                                 retry_invalid=retry_invalid, on_result=on_result)
        for pos, rec in zip(todo_pos, new):
            records[pos] = rec
    n_err = sum(1 for r in records if r["error"])
    n_prob = sum(1 for r in records if not r["error"] and r["problems"])
    print(f"Coded {len(records)}: {n_err} failed, {n_prob} with problems")
    return records
