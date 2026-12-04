"""Agreement metrics reproduce the submitted version (tag v0.1-orgsci-stage1) on the synthetic demo."""

import csv
import datetime
import json

import pytest

from conftest import DEMO, EXPECTED
from mindgraph import agreement
from mindgraph.resources import builtin_path


def _rows(path):
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.reader(f, delimiter=";"))


@pytest.fixture
def demo_run(tmp_path):
    result = agreement.run_agreement(
        str(DEMO / "model.json"), str(DEMO / "coder_A.csv"), str(DEMO / "coder_B.csv"),
        "A", "B", str(tmp_path), str(builtin_path("taxonomies", "turnover_taxonomy_illustrative")),
    )
    return tmp_path, result


@pytest.mark.parametrize("name", ["cause_agreement.csv", "cause_by_response.csv", "cause_fleiss.csv"])
def test_demo_outputs_identical(demo_run, name):
    out, _ = demo_run
    today = datetime.date.today().strftime("%Y-%m-%d")
    assert _rows(out / today / name) == _rows(EXPECTED / name)


def test_demo_top_disputes(demo_run):
    # The reference file was written before ties were ordered (0.2), so compare the header,
    # the row count and the (rate, n_disagree) keys; then check the new order is total.
    out, _ = demo_run
    today = datetime.date.today().strftime("%Y-%m-%d")
    got, exp = _rows(out / today / "cause_top_disputes.csv"), _rows(EXPECTED / "cause_top_disputes.csv")
    assert got[0] == exp[0] and len(got) == len(exp)
    key = lambda rows: [(r[4], r[3]) for r in rows[1:]]
    assert key(got) == key(exp)
    full = [(-float(r[4]), -int(r[3]), agreement._id_key(r[0]), agreement._id_key(r[1])) for r in got[1:]]
    assert full == sorted(full) and len(set(full)) == len(full)


def test_failed_codings_left_out(tmp_path):
    records = json.loads((DEMO / "model.json").read_text(encoding="utf-8"))
    records[0]["analysis"] = None
    model = tmp_path / "model.json"
    model.write_text(json.dumps(records), encoding="utf-8")
    result = agreement.run_agreement(str(model), str(DEMO / "coder_A.csv"), str(DEMO / "coder_B.csv"),
                                     "A", "B", str(tmp_path / "out"),
                                     str(builtin_path("taxonomies", "turnover_taxonomy_illustrative")))
    n = {r["pair"]: r["n_participants"] for r in result["summary"]}
    assert n == {"GPT vs A": 5, "GPT vs B": 5, "A vs B": 6}


def test_demo_return_value_and_log(demo_run):
    out, result = demo_run
    assert [r["fleiss_kappa"] for r in result["fleiss"]] == [0.7391, 0.9645]
    assert (out / "run_log.md").read_text(encoding="utf-8").count("benchmark_agreement") == 1


def test_metrics_known_counts():
    m = agreement._metrics(n11=11, n10=0, n01=1, n00=34)
    assert m == {"N": 46, "n11": 11, "n10": 0, "n01": 1, "n00": 34,
                 "Po": 0.9783, "PABAK": 0.9565, "kappa": 0.9421, "PPA": 0.9565, "NPA": 0.9855}


def test_climate_taxonomy_matches_default_universe():
    assert agreement.taxonomy_ids(builtin_path("taxonomies", "climate_factor_taxonomy")) == agreement.CAUSE_NODE_UNIVERSE


def test_turnover_taxonomy_ids():
    assert agreement.taxonomy_ids(builtin_path("taxonomies", "turnover_taxonomy_illustrative")) == {
        str(i) for i in range(1, 12)}


def test_empty_taxonomy_rejected(tmp_path):
    bad = tmp_path / "bad.txt"
    bad.write_text("no ids here\n", encoding="utf-8")
    with pytest.raises(ValueError):
        agreement.run_agreement(str(DEMO / "model.json"), str(DEMO / "coder_A.csv"), str(DEMO / "coder_B.csv"),
                                out_dir=str(tmp_path), taxonomy=str(bad))
