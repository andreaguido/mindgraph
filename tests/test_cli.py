"""Command-line interface."""

import datetime
import json

import pytest

from conftest import DAG, DAG_JSON, DEMO, EXPECTED
from mindgraph import cli, coder


@pytest.fixture(autouse=True)
def no_env_settings(monkeypatch):
    for var in ("OPENAI_MODEL", "OPENAI_REASONING_EFFORT"):
        monkeypatch.delenv(var, raising=False)


def test_list(capsys):
    cli.main(["list"])
    out = capsys.readouterr().out
    assert "climate_cause_agent" in out and "turnover_taxonomy_illustrative" in out


def test_agree_cli(tmp_path):
    cli.main(["agree", "--gpt-cause-json", str(DEMO / "model.json"),
              "--h1-cause", str(DEMO / "coder_A.csv"), "--h2-cause", str(DEMO / "coder_B.csv"),
              "--h1-label", "A", "--h2-label", "B", "--out-dir", str(tmp_path),
              "--taxonomy", "turnover_taxonomy_illustrative"])
    today = datetime.date.today().strftime("%Y-%m-%d")
    got = (tmp_path / today / "cause_fleiss.csv").read_text(encoding="utf-8").splitlines()
    assert got == (EXPECTED / "cause_fleiss.csv").read_text(encoding="utf-8").splitlines()


def test_agree_cli_raters(tmp_path, capsys):
    cli.main(["agree", "--taxonomy", "turnover_taxonomy_illustrative", "--bootstrap", "200",
              "--rater", f"model={DEMO / 'model.json'}", "--rater", f"A={DEMO / 'coder_A.csv'}",
              "--rater", f"B={DEMO / 'coder_B.csv'}", "--out-dir", str(tmp_path)])
    today = datetime.date.today().strftime("%Y-%m-%d")
    assert (tmp_path / today / "pairwise.csv").exists() and (tmp_path / today / "per_factor.csv").exists()
    out = capsys.readouterr().out
    assert "Fleiss' kappa, links: 0.739" in out and "95% bootstrap CI (200 resamples)" in out


@pytest.mark.parametrize("args", [
    ["--rater", "a=x.csv", "--rater", "b=y.csv"],                                   # no taxonomy
    ["--taxonomy", "turnover_taxonomy_illustrative", "--rater", "a"],                # not NAME=FILE
    ["--taxonomy", "turnover_taxonomy_illustrative", "--rater", f"a={DEMO / 'coder_A.csv'}"],  # one rater
    ["--taxonomy", "turnover_taxonomy_illustrative", "--rater", f"a={DEMO / 'coder_A.csv'}",
     "--rater", f"a={DEMO / 'coder_B.csv'}"],                                        # same name twice
    ["--rater", "a=x.csv", "--gpt-cause-json", "m.json"],                            # both modes
    ["--gpt-cause-json", "m.json"],                                                  # old mode incomplete
])
def test_agree_cli_usage_errors(args):
    with pytest.raises(SystemExit):
        cli.main(["agree", *args])


def _code(monkeypatch, client, *args):
    monkeypatch.setattr(coder, "get_client", lambda: client)
    cli.main(["code", "--prompt", "generic_cause_agent", "--taxonomy", "turnover_taxonomy_illustrative",
              "--outcome", "employee turnover", *args])


def test_code_cli_defaults_to_benchmarked_setting(tmp_path, monkeypatch, fake_client, capsys):
    client = fake_client([("stop", DAG_JSON), ("stop", DAG_JSON)])
    out = tmp_path / "out.json"
    _code(monkeypatch, client, "--text", "People leave because of workload.", "--repeats", "2",
          "--output", str(out))
    assert "coding_version=v2-4b2e19a06b2d (v1: d152e62e1274)" in capsys.readouterr().out
    assert all("reasoning_effort" not in r for r in client.requests)
    records = json.loads(out.read_text(encoding="utf-8"))
    assert [r["participant_code"] for r in records] == ["call_1", "call_2"]
    assert all(r["coding_version"] == "v2-4b2e19a06b2d" and r["reasoning_effort"] is None
               and r["output_format"] == "text" and r["problems"] == [] for r in records)
    assert records[0]["analysis"] == DAG


def test_code_cli_effort_is_sent_and_fingerprinted(tmp_path, monkeypatch, fake_client):
    client = fake_client([("stop", DAG_JSON)])
    out = tmp_path / "out.json"
    _code(monkeypatch, client, "--text", "x", "--effort", "medium", "--output", str(out))
    assert client.requests[0]["reasoning_effort"] == "medium"
    rec = json.loads(out.read_text(encoding="utf-8"))[0]
    assert rec["reasoning_effort"] == "medium" and rec["coding_version"] != "v2-4b2e19a06b2d"


def test_code_cli_csv_with_cache(tmp_path, monkeypatch, fake_client):
    csv_in = tmp_path / "in.csv"
    csv_in.write_text("participant_code,narrative\na,first\nb,second\n", encoding="utf-8")
    cache = tmp_path / "cache.jsonl"
    _code(monkeypatch, fake_client([("stop", DAG_JSON)] * 2), "--input", str(csv_in),
          "--cache", str(cache), "--output", str(tmp_path / "o1.json"))
    # Everything cached: no client is created, so no API key is needed.
    def no_client():
        raise AssertionError("client created although nothing needed coding")
    monkeypatch.setattr(coder, "get_client", no_client)
    cli.main(["code", "--prompt", "generic_cause_agent", "--taxonomy", "turnover_taxonomy_illustrative",
              "--outcome", "employee turnover", "--input", str(csv_in), "--cache", str(cache),
              "--output", str(tmp_path / "o2.json")])
    assert json.loads((tmp_path / "o2.json").read_text(encoding="utf-8"))[1]["analysis"] == DAG


@pytest.mark.parametrize("args", [
    ["--prompt", "no_such_prompt", "--taxonomy", "turnover_taxonomy_illustrative", "--text", "x"],
    ["--prompt", "generic_cause_agent", "--taxonomy", "turnover_taxonomy_illustrative", "--outcome", "o",
     "--text", "x", "--resume", "batch-1"],
    ["--prompt", "generic_cause_agent", "--taxonomy", "turnover_taxonomy_illustrative", "--outcome", "o",
     "--text", "x", "--cache", "c.jsonl"],
])
def test_code_cli_usage_errors(args):
    with pytest.raises(SystemExit):
        cli.main(["code", *args])
