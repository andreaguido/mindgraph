"""Coder: instrument, fingerprints, requests, retries, batch, cache."""

import json

import pytest

from conftest import DAG, DAG_JSON, FakeBatchClient
from mindgraph import coder
from mindgraph.coder import Instrument


def _turnover(**settings):
    return Instrument.from_files("generic_cause_agent", "turnover_taxonomy_illustrative", "employee turnover",
                                 **settings)


def _climate(**settings):
    return Instrument.from_files("climate_cause_agent", "climate_factor_taxonomy", **settings)


# ── Fingerprints ───────────────────────────────────────────────────────────────
# v1 values were computed with src/dag_coder.py at tag v0.1-orgsci-stage1; a8f9d05d4ac0 is
# also the coding_version of the validated climate codes (Narratives project).
@pytest.mark.parametrize("model, expected", [
    ("gpt-6.1-terra", "a8f9d05d4ac0"),
    ("gpt-5.4", "01c818639848"),
    ("o4-mini", "f9c70ae3e50f"),
])
def test_coding_version_v1_climate(model, expected):
    assert _climate(model=model).coding_version_v1 == expected


def test_coding_version_v1_generic_turnover():
    # Since 0.2 the generic prompt's first line no longer names a field; with the v0.1 line
    # restored, v1 reproduces the fingerprint of the submitted turnover instrument.
    old = _turnover().system_prompt.replace(
        "You are an expert in causal reasoning.",
        "You are an expert in organizational behavior and causal reasoning.", 1)
    assert coder.coding_version_v1(old, "gpt-6.1-terra") == "daa5380a6c01"
    assert _turnover().coding_version_v1 == "d152e62e1274"


def test_validated_instrument_v2():
    # The validated climate instrument (terra, default effort, free-text JSON): v1 a8f9d05d4ac0.
    inst = _climate()
    assert inst.model == "gpt-6.1-terra" and inst.effort is None and inst.output_format == "text"
    assert inst.coding_version == "v2-9b98d5f97dd5"
    assert _turnover().coding_version == "v2-4b2e19a06b2d"


def test_v2_changes_with_every_setting():
    base = _climate().coding_version
    others = {_climate(effort="medium").coding_version, _climate(output_format="json_schema").coding_version,
              _climate(model="gpt-5.4").coding_version, _turnover().coding_version}
    assert base not in others and len(others) == 4


def test_v1_only_for_matching_instruments():
    assert _climate(effort="medium").coding_version_v1 is None
    assert _climate(output_format="json_schema").coding_version_v1 is None


def test_empty_effort_means_default():
    assert _climate(effort="").effort is None
    assert _climate(effort="  ").coding_version == _climate().coding_version


def test_system_prompt_is_filled():
    sp = _turnover().system_prompt
    assert "{TAXONOMY_TEXT}" not in sp and "{OUTCOME}" not in sp
    assert "#1 Pay & Benefits" in sp
    assert '{"nodes": [], "edges": []}' in sp  # literal braces survive (str.replace, not str.format)


def test_generic_prompt_requires_outcome():
    with pytest.raises(SystemExit):
        Instrument.from_files("generic_cause_agent", "turnover_taxonomy_illustrative")


def test_schema_needs_factor_ids():
    with pytest.raises(ValueError):
        Instrument("prompt", output_format="json_schema")


# ── Requests ───────────────────────────────────────────────────────────────────
def test_request_default_is_the_validated_request():
    # Body of the validated runs (Narratives _build_chat_request, terra, effort unset, 10000 tokens).
    assert Instrument("SYS").request("hello") == {
        "model": "gpt-6.1-terra",
        "messages": [{"role": "system", "content": "SYS"},
                     {"role": "user", "content": coder.make_user_prompt("hello")}],
        "max_completion_tokens": 10000,
    }


def test_request_with_effort_and_schema():
    req = _turnover(effort="high", output_format="json_schema").request("x")
    assert req["reasoning_effort"] == "high"
    fmt = req["response_format"]
    assert fmt["type"] == "json_schema" and fmt["json_schema"]["strict"] is True
    schema = fmt["json_schema"]["schema"]
    assert schema["properties"]["nodes"]["items"]["properties"]["id"]["enum"] == list(range(1, 12)) + [999]


def test_user_prompt_is_the_validated_one():
    assert coder.make_user_prompt("hello {ANSWER} {x}") == (
        'Analyze the following answer to the open-ended question according to the factor taxonomy:\n\n'
        '"""hello {ANSWER} {x}"""\n\n'
    )


@pytest.mark.parametrize("raw", [DAG_JSON, "```json\n" + DAG_JSON + "\n```", "Result: " + DAG_JSON + " Done."])
def test_prepare_json_text(raw):
    assert json.loads(coder._prepare_json_text(raw)) == DAG


# ── code_one ───────────────────────────────────────────────────────────────────
def test_code_one_ok(fake_client):
    client = fake_client([("stop", DAG_JSON)])
    assert coder.code_one(client, _turnover(), "text") == {"analysis": DAG, "problems": [], "error": None}
    assert client.requests[0]["max_completion_tokens"] == coder.MAX_OUTPUT_TOKENS


def test_code_one_truncated_gets_larger_budget(fake_client):
    client = fake_client([("length", ""), ("stop", DAG_JSON)])
    assert coder.code_one(client, _turnover(), "text")["analysis"] == DAG
    assert [r["max_completion_tokens"] for r in client.requests] == [
        coder.MAX_OUTPUT_TOKENS, coder.RETRY_MAX_OUTPUT_TOKENS]


def test_code_one_retries_unparseable_then_succeeds(fake_client):
    client = fake_client([("stop", "no json"), ("stop", DAG_JSON)])
    assert coder.code_one(client, _turnover(), "text")["analysis"] == DAG


def test_code_one_retries_api_error(fake_client):
    client = fake_client([RuntimeError("503"), ("stop", DAG_JSON)])
    assert coder.code_one(client, _turnover(), "text")["error"] is None


def test_code_one_gives_up(fake_client):
    client = fake_client([("stop", "no json"), ("stop", "still no json")])
    res = coder.code_one(client, _turnover(), "text")
    assert res["analysis"] is None and res["error"].startswith("unparseable output")


def test_code_one_keeps_invalid_output_by_default(fake_client):
    bad = json.dumps({"nodes": [{"id": 42}, {"id": 999}], "edges": [{"source": 42, "target": 999}]})
    client = fake_client([("stop", bad)])
    res = coder.code_one(client, _turnover(), "text")
    assert res["analysis"]["nodes"][0]["id"] == 42
    assert res["problems"] == ["node 42 is not in the taxonomy"]
    assert len(client.requests) == 1


def test_code_one_retry_invalid(fake_client):
    bad = json.dumps({"nodes": [{"id": 42}, {"id": 999}], "edges": [{"source": 42, "target": 999}]})
    client = fake_client([("stop", bad), ("stop", DAG_JSON)])
    res = coder.code_one(client, _turnover(), "text", retry_invalid=True)
    assert res == {"analysis": DAG, "problems": [], "error": None}


# ── Sequential, batch, cache ───────────────────────────────────────────────────
ITEMS = [{"participant_code": "a", "narrative": "x"}, {"participant_code": "b", "narrative": "y"}]


def test_run_sequential_stamps_and_reports(fake_client):
    client = fake_client([("stop", DAG_JSON), ("stop", "garbage"), ("stop", "garbage")])
    inst = _turnover()
    out = coder.run_sequential(client, ITEMS, inst, pause=0)
    assert out[0]["analysis"] == DAG and out[0]["coding_version"] == inst.coding_version
    assert out[0]["reasoning_effort"] is None and out[0]["mindgraph_version"]
    assert out[1]["analysis"] is None and out[1]["error"]


def test_run_batch_uses_chat_endpoint():
    client = FakeBatchClient(fail={1})
    inst = _turnover()
    out = coder.run_batch(client, ITEMS, inst, poll_seconds=0)
    line = json.loads(client.uploaded.splitlines()[0])
    assert line["url"] == "/v1/chat/completions" and client.batch_kwargs["endpoint"] == "/v1/chat/completions"
    assert line["body"] == inst.request("x")
    assert out[0]["analysis"] == DAG and out[0]["problems"] == []
    assert out[1]["analysis"] is None and out[1]["error"].startswith("batch error")


def test_run_batch_truncated():
    out = coder.run_batch(FakeBatchClient(truncated={0}), ITEMS, _turnover(), poll_seconds=0)
    assert out[0]["error"].startswith("output truncated")


def test_run_batch_resume_does_not_resubmit():
    first = FakeBatchClient()
    coder.run_batch(first, ITEMS, _turnover(), poll_seconds=0)
    again = FakeBatchClient(uploaded=first.uploaded)
    out = coder.run_batch(again, ITEMS, _turnover(), poll_seconds=0, resume="batch-1")
    assert again.submitted == 0 and [r["analysis"] for r in out] == [DAG, DAG]


class _HTTPError(Exception):
    def __init__(self, status_code):
        super().__init__(f"HTTP {status_code}")
        self.status_code = status_code


def test_run_batch_polling_survives_network_errors():
    client = FakeBatchClient(retrieve_errors=[ConnectionError("getaddrinfo failed"), _HTTPError(503)])
    out = coder.run_batch(client, ITEMS, _turnover(), poll_seconds=0)
    assert [r["analysis"] for r in out] == [DAG, DAG]


def test_run_batch_polling_gives_up_with_resume_hint():
    client = FakeBatchClient(retrieve_errors=[ConnectionError("down")] * 10)
    with pytest.raises(RuntimeError, match="--resume batch-1"):
        coder.run_batch(client, ITEMS, _turnover(), poll_seconds=0)


def test_run_batch_polling_stops_on_request_errors():
    client = FakeBatchClient(retrieve_errors=[_HTTPError(401), ConnectionError("never reached")])
    with pytest.raises(RuntimeError, match="HTTP 401"):
        coder.run_batch(client, ITEMS, _turnover(), poll_seconds=0)
    assert len(client.retrieve_errors) == 1


def test_run_batch_resume_detects_changed_input():
    first = FakeBatchClient()
    coder.run_batch(first, ITEMS, _turnover(), poll_seconds=0)
    changed = [ITEMS[0], {"participant_code": "b", "narrative": "edited"}]
    with pytest.raises(RuntimeError, match="input file or its order changed"):
        coder.run_batch(FakeBatchClient(uploaded=first.uploaded), changed, _turnover(), poll_seconds=0,
                        resume="batch-1")


def test_cache_reuses_and_recodes_failures(fake_client, tmp_path):
    cache = tmp_path / "cache.jsonl"
    inst = _turnover()
    first = fake_client([("stop", DAG_JSON), ("stop", "garbage"), ("stop", "garbage")])
    out1 = coder.code_items(first, ITEMS, inst, cache_path=cache, pause=0)
    assert out1[1]["analysis"] is None
    assert len(cache.read_text(encoding="utf-8").splitlines()) == 1  # failures are not cached

    second = fake_client([("stop", DAG_JSON)])
    out2 = coder.code_items(second, ITEMS, inst, cache_path=cache, pause=0)
    assert len(second.requests) == 1  # only the failed answer is recoded
    assert [r["analysis"] for r in out2] == [DAG, DAG]
    assert [r["participant_code"] for r in out2] == ["a", "b"] and out2[0]["narrative"] == "x"


def test_cache_ignores_other_instruments_and_edited_text(fake_client, tmp_path):
    cache = tmp_path / "cache.jsonl"
    coder.code_items(fake_client([("stop", DAG_JSON)] * 2), ITEMS, _turnover(), cache_path=cache, pause=0)
    other = fake_client([("stop", DAG_JSON)] * 2)
    coder.code_items(other, ITEMS, _turnover(effort="low"), cache_path=cache, pause=0)
    assert len(other.requests) == 2
    edited = fake_client([("stop", DAG_JSON)])
    coder.code_items(edited, [ITEMS[0], {"participant_code": "b", "narrative": "y!"}], _turnover(),
                     cache_path=cache, pause=0)
    assert len(edited.requests) == 1


def test_batch_with_cache(tmp_path):
    cache = tmp_path / "cache.jsonl"
    out = coder.code_items(FakeBatchClient(fail={1}), ITEMS, _turnover(), batch=True, cache_path=cache,
                           poll_seconds=0)
    assert out[1]["error"] and len(cache.read_text(encoding="utf-8").splitlines()) == 1


def test_load_csv(tmp_path):
    f = tmp_path / "in.csv"
    f.write_text("﻿participant_code,participant.label,narrative\n"
                 "c1,L1,first answer\n"
                 "c2,,second answer\n"
                 "c3,,   \n", encoding="utf-8")
    assert coder.load_csv(f) == [
        {"participant_code": "L1", "narrative": "first answer"},
        {"participant_code": "c2", "narrative": "second answer"},
    ]
