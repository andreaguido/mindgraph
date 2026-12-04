"""mindgraph.raters: agreement among any number of raters."""

import csv
import json
import math

import pandas as pd
import pytest

from conftest import DEMO, EXPECTED
import mindgraph
from mindgraph import raters
from mindgraph.resources import builtin_path

TURNOVER = builtin_path("taxonomies", "turnover_taxonomy_illustrative")
DEMO_CODINGS = {"GPT": DEMO / "model.json", "A": DEMO / "coder_A.csv", "B": DEMO / "coder_B.csv"}


@pytest.fixture(scope="module")
def demo():
    return mindgraph.agree(DEMO_CODINGS, TURNOVER, bootstrap=500)


def _estimate(res, a, b, level, measure):
    df = res.pairwise
    row = df[(df.rater_a == a) & (df.rater_b == b) & (df.level == level) & (df.measure == measure)]
    assert len(row) == 1
    return row.iloc[0]


# ── Same numbers as the submitted version ──────────────────────────────────────
def test_pairwise_matches_submitted_version(demo):
    with open(EXPECTED / "cause_agreement.csv", encoding="utf-8", newline="") as f:
        expected = list(csv.DictReader(f, delimiter=";"))
    assert len(expected) == 6
    for row in expected:
        a, b = row["pair"].split(" vs ")
        level = {"edge": "links", "node": "factors"}[row["level"]]
        for m in raters.MEASURES:
            got = _estimate(demo, a, b, level, m)
            assert round(got.estimate, 4) == float(row[m]), (row["pair"], level, m)
            assert got.n_items == int(row["N"]) and got.n_answers == int(row["n_participants"])


def test_fleiss_matches_submitted_version(demo):
    with open(EXPECTED / "cause_fleiss.csv", encoding="utf-8", newline="") as f:
        expected = {r["level"]: r for r in csv.DictReader(f, delimiter=";")}
    for lvl, old in (("links", "edge"), ("factors", "node")):
        got = demo.fleiss[demo.fleiss.level == lvl].iloc[0]
        assert round(got.estimate, 4) == float(expected[old]["fleiss_kappa"])
        assert got.n_items == int(expected[old]["N_items"]) and got.n_raters == 3


# ── Definitions on a hand-computed example ─────────────────────────────────────
@pytest.fixture
def tax3(tmp_path):
    path = tmp_path / "tax.txt"
    path.write_text("#1 First\nDef.\n\n#2 Second\nDef.\n\n#3 Third\nDef.\n", encoding="utf-8")
    return path


HAND = {
    "a": {"p1": {("1", "999")}, "p2": {("1", "2"), ("2", "999")}, "p3": set()},
    "b": {"p1": {("1", "999")}, "p2": {("2", "999")}, "p3": set()},
}


def test_hand_computed(tax3):
    res = mindgraph.agree(HAND, tax3, bootstrap=0)
    # Factors: 3 answers x 3 factors; a codes 1 in p1, 1+2 in p2; b codes 1 in p1, 2 in p2.
    f = {m: _estimate(res, "a", "b", "factors", m).estimate for m in raters.MEASURES}
    assert _estimate(res, "a", "b", "factors", "PPA").n_items == 9
    assert f["PPA"] == pytest.approx(4 / 5) and f["Po"] == pytest.approx(8 / 9)
    # Links: p1 has 2 items (1,999), (999,1); p2 has 6 (nodes 1, 2, 999); p3 none.
    lk = _estimate(res, "a", "b", "links", "PPA")
    assert lk.n_items == 8 and lk.estimate == pytest.approx(4 / 5)
    assert _estimate(res, "a", "b", "links", "Po").estimate == pytest.approx(7 / 8)
    assert _estimate(res, "a", "b", "graph", "exact").estimate == pytest.approx(2 / 3)
    assert _estimate(res, "a", "b", "graph", "jaccard").estimate == pytest.approx((1 + 0.5 + 1) / 3)
    first = res.per_factor[res.per_factor.factor == "1"].iloc[0]
    assert (first.n11, first.n10, first.n01, first.n00) == (1, 1, 0, 1)
    assert first.label == "First" and first.PPA == pytest.approx(2 / 3)
    assert res.disputes[["source", "target", "n_either", "n_only_a", "n_only_b"]].values.tolist() == [
        ["1", "2", 1, 1, 0]]
    assert math.isnan(_estimate(res, "a", "b", "links", "PPA").ci_low)
    assert res.fleiss.empty


def test_undefined_rates_are_nan(tax3):
    res = mindgraph.agree({"a": {"p": set()}, "b": {"p": set()}}, tax3, bootstrap=0)
    assert math.isnan(_estimate(res, "a", "b", "links", "PPA").estimate)
    assert math.isnan(_estimate(res, "a", "b", "factors", "PPA").estimate)
    assert _estimate(res, "a", "b", "graph", "exact").estimate == 1.0


# ── Inputs and sample ──────────────────────────────────────────────────────────
def test_failed_codings_are_dropped_not_empty(tmp_path, tax3):
    model = tmp_path / "model.json"
    model.write_text(json.dumps([
        {"participant_code": "p1", "analysis": {"nodes": [], "edges": [{"source": 1, "target": 999}]}},
        {"participant_code": "p2", "analysis": None, "error": "APIError"},
        {"participant_code": "p3", "analysis": {"nodes": [], "edges": []}},
    ]), encoding="utf-8")
    res = mindgraph.agree({"model": model, "b": HAND["b"]}, tax3, bootstrap=0)
    assert res.sample.set_index("rater").loc["model", ["n_answers", "n_failed", "n_used"]].tolist() == [3, 1, 2]
    assert _estimate(res, "model", "b", "graph", "exact").n_answers == 2


def test_dataframe_and_dict_inputs_equal_files(demo):
    frames = {}
    for name in ("A", "B"):
        frames[name] = pd.read_csv(DEMO_CODINGS[name], sep=";", dtype=str)
    edges, _ = raters.load_coding(DEMO_CODINGS["GPT"])
    res = mindgraph.agree({"GPT": edges, **frames}, TURNOVER, bootstrap=500)
    pd.testing.assert_frame_equal(res.pairwise, demo.pairwise)


def test_bootstrap_reproducible_and_brackets_estimate():
    one = mindgraph.agree(DEMO_CODINGS, TURNOVER, bootstrap=300, seed=7)
    two = mindgraph.agree(DEMO_CODINGS, TURNOVER, bootstrap=300, seed=7)
    pd.testing.assert_frame_equal(one.pairwise, two.pairwise)
    pw = one.pairwise
    assert ((pw.ci_low <= pw.estimate + 1e-12) & (pw.estimate <= pw.ci_high + 1e-12)).all()
    assert (one.fleiss.ci_low <= one.fleiss.estimate).all()


def test_four_raters(tax3):
    codings = {**HAND, "c": HAND["a"], "d": HAND["b"]}
    res = mindgraph.agree(codings, tax3, bootstrap=0)
    assert len(res.pairwise[["rater_a", "rater_b"]].drop_duplicates()) == 6
    assert res.fleiss.n_raters.tolist() == [4, 4]


@pytest.mark.parametrize("codings", [{"a": HAND["a"]}, {"a": {"x": set()}, "b": {"y": set()}}])
def test_errors(codings, tax3):
    with pytest.raises(ValueError):
        mindgraph.agree(codings, tax3)


def test_taxonomy_without_ids(tmp_path):
    bad = tmp_path / "bad.txt"
    bad.write_text("no ids\n", encoding="utf-8")
    with pytest.raises(ValueError):
        mindgraph.agree(HAND, bad)


def test_taxonomy_labels():
    labels = mindgraph.taxonomy_labels(TURNOVER)
    assert labels["1"] == "Pay & Benefits" and len(labels) == 11


def test_to_csv(demo, tmp_path):
    out = demo.to_csv(tmp_path / "agree")
    assert sorted(p.name for p in out.iterdir()) == [
        "disputes.csv", "fleiss.csv", "pairwise.csv", "per_factor.csv", "sample.csv", "settings.json"]
    assert json.loads((out / "settings.json").read_text(encoding="utf-8"))["raters"] == ["GPT", "A", "B"]
