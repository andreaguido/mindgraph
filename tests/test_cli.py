"""Command-line interface: same options and outputs as the submitted scripts."""

import datetime
import json

import pytest

from conftest import DAG_JSON, DEMO, EXPECTED
from mindgraph import cli, coder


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


def test_code_cli_single_text(tmp_path, monkeypatch, fake_client):
    client = fake_client([("completed", DAG_JSON), ("completed", DAG_JSON)])
    monkeypatch.setattr(coder, "get_client", lambda: client)
    out = tmp_path / "out.json"
    cli.main(["code", "--prompt", "generic_cause_agent", "--taxonomy", "turnover_taxonomy_illustrative",
              "--outcome", "employee turnover", "--text", "People leave because of workload.",
              "--repeats", "2", "--model", "gpt-6.1-terra", "--effort", "medium", "--output", str(out)])
    records = json.loads(out.read_text(encoding="utf-8"))
    assert [r["participant_code"] for r in records] == ["call_1", "call_2"]
    assert all(r["coding_version"] == "daa5380a6c01" and r["model"] == "gpt-6.1-terra"
               and r["reasoning_effort"] == "medium" for r in records)
    assert records[0]["analysis"] == json.loads(DAG_JSON)


def test_unknown_builtin_is_an_error():
    with pytest.raises(SystemExit):
        cli.main(["code", "--prompt", "no_such_prompt", "--taxonomy", "turnover_taxonomy_illustrative",
                  "--text", "x"])
