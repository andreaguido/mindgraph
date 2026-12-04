"""The coder reproduces the instrument of the submitted version (tag v0.1-orgsci-stage1)."""

import json

import pytest

from conftest import DAG_JSON, FakeBatchClient
from mindgraph import coder
from mindgraph.resources import builtin_path


def _prompt(prompt, taxonomy, outcome=None):
    return coder.build_system_prompt(builtin_path("prompts", prompt), builtin_path("taxonomies", taxonomy), outcome)


# Fingerprints computed with src/dag_coder.py at v0.1-orgsci-stage1.
# a8f9d05d4ac0 is also the coding_version of the validated climate codes (Narratives project).
@pytest.mark.parametrize("model, expected", [
    ("gpt-6.1-terra", "a8f9d05d4ac0"),
    ("gpt-5.4", "01c818639848"),
    ("o4-mini", "f9c70ae3e50f"),
])
def test_coding_version_climate(model, expected):
    assert coder.coding_version(_prompt("climate_cause_agent", "climate_factor_taxonomy"), model) == expected


def test_coding_version_generic_turnover():
    sp = _prompt("generic_cause_agent", "turnover_taxonomy_illustrative", "employee turnover")
    assert coder.coding_version(sp, "gpt-6.1-terra") == "daa5380a6c01"


def test_system_prompt_is_filled():
    sp = _prompt("generic_cause_agent", "turnover_taxonomy_illustrative", "employee turnover")
    assert "{TAXONOMY_TEXT}" not in sp and "{OUTCOME}" not in sp
    assert "#1 Pay & Benefits" in sp
    assert '{"nodes": [], "edges": []}' in sp  # literal braces survive (str.replace, not str.format)


def test_generic_prompt_requires_outcome():
    with pytest.raises(SystemExit):
        _prompt("generic_cause_agent", "turnover_taxonomy_illustrative")


def test_request_bodies():
    assert coder._responses_request("SYS", "USR", "gpt-6.1-terra", "medium", 4000) == {
        "model": "gpt-6.1-terra",
        "input": [{"role": "system", "content": "SYS"}, {"role": "user", "content": "USR"}],
        "max_output_tokens": 4000,
        "reasoning": {"effort": "medium"},
    }
    assert coder._chat_request("SYS", "USR", "gpt-4.1", "medium", 10000) == {
        "model": "gpt-4.1",
        "messages": [{"role": "system", "content": "SYS"}, {"role": "user", "content": "USR"}],
        "max_completion_tokens": 10000,
    }
    assert coder._make_user_prompt("hello") == (
        'Analyze the following answer to the open-ended question according to the taxonomy:\n\n"""hello"""\n\n'
    )


@pytest.mark.parametrize("raw", [
    DAG_JSON,
    "```json\n" + DAG_JSON + "\n```",
    "Here is the result: " + DAG_JSON + " Done.",
])
def test_prepare_json_text(raw):
    assert json.loads(coder._prepare_json_text(raw)) == json.loads(DAG_JSON)


def test_code_one_parses(fake_client):
    client = fake_client([("completed", DAG_JSON)])
    assert coder.code_one(client, "SYS", "text", "gpt-6.1-terra", "medium") == json.loads(DAG_JSON)
    assert client.responses.requests[0]["max_output_tokens"] == coder.MAX_OUTPUT_TOKENS


def test_code_one_retries_when_truncated(fake_client):
    client = fake_client([("incomplete", ""), ("completed", DAG_JSON)])
    coder.code_one(client, "SYS", "text", "gpt-6.1-terra", "medium")
    assert [r["max_output_tokens"] for r in client.responses.requests] == [
        coder.MAX_OUTPUT_TOKENS, coder.RETRY_MAX_OUTPUT_TOKENS]


def test_code_one_bad_json(fake_client):
    with pytest.raises(ValueError):
        coder.code_one(fake_client([("completed", "no json here")]), "SYS", "text", "gpt-6.1-terra", "medium")


def test_run_sequential_keeps_failures(fake_client):
    client = fake_client([("completed", DAG_JSON), ("completed", "garbage")])
    items = [{"participant_code": "a", "narrative": "x"}, {"participant_code": "b", "narrative": "y"}]
    out = coder.run_sequential(client, items, "SYS", "gpt-6.1-terra", "medium", pause=0)
    assert out[0]["analysis"] == json.loads(DAG_JSON)
    assert out[1]["analysis"] is None


def test_run_batch():
    client = FakeBatchClient(fail_ids={"1"})
    items = [{"participant_code": "a", "narrative": "x"}, {"participant_code": "b", "narrative": "y"}]
    out = coder.run_batch(client, items, "SYS", "gpt-6.1-terra", "medium", poll_seconds=0)
    line = json.loads(client.uploaded.splitlines()[0])
    assert line["url"] == "/v1/chat/completions"
    assert line["body"] == coder._chat_request("SYS", coder._make_user_prompt("x"), "gpt-6.1-terra", "medium",
                                               coder.RETRY_MAX_OUTPUT_TOKENS)
    assert out[0]["analysis"] == json.loads(DAG_JSON)
    assert out[1]["analysis"] is None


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


def test_stamp():
    out = coder.stamp([{"participant_code": "a"}], "abc", "m", "e")
    assert out == [{"participant_code": "a", "coding_version": "abc", "model": "m", "reasoning_effort": "e"}]
