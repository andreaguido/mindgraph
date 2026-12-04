"""
mindgraph.raters — agreement among any number of raters (model runs, human coders).

Each rater's coding gives, for every answer, the set of cause links (source, target).
agree() compares the raters on the answers that all of them coded and returns pandas
tables:

- pairwise: Po, Cohen's kappa, PABAK, PPA and NPA on factors and on links, and the
  whole-graph exact match and Jaccard index, for every pair of raters, each with a
  bootstrap confidence interval (answers resampled with replacement);
- fleiss: Fleiss' kappa for all raters together (three raters or more);
- per_factor: agreement on each factor of the taxonomy, for every pair;
- disputes: for every pair, the links that one rater coded and the other did not, in at
  least one answer (n_either = answers where either rater coded the link);
- sample: answers per rater, failed codings, answers used.

Definitions are those of mindgraph.agreement (the submitted version), so a pair of raters
gets the same pooled numbers as `mindgraph agree` with three files:

- factors: the items are the taxonomy's factors (the outcome excluded); a factor counts as
  coded in an answer when it appears in one of the answer's links;
- links: the items of an answer are all ordered pairs of distinct nodes that either rater
  (for Fleiss: any rater) used in that answer, the outcome included; an answer in which no
  rater coded a link contributes no link items;
- counts are pooled over answers; PPA = 2·n11 / (2·n11 + n10 + n01) is the match share of
  Andre et al.

Unlike mindgraph.agreement, a failed coding (analysis null in a model output) is not
treated as "no causes": the answer is dropped for all raters and counted in `sample`.
Undefined rates (e.g. PPA when neither rater coded anything) are NaN, not 0.
"""

import csv
import datetime
import json
from dataclasses import dataclass, field
from itertools import combinations
from pathlib import Path
from typing import Dict, List, Mapping, Set, Tuple, Union

import numpy as np
import pandas as pd

from .taxonomy import OUTCOME_ID, taxonomy_ids, taxonomy_labels

Edge = Tuple[str, str]
EdgeMap = Dict[str, Set[Edge]]
Coding = Union[str, Path, pd.DataFrame, Mapping[str, Set[Edge]]]

MEASURES = ("Po", "kappa", "PABAK", "PPA", "NPA")


# ── Loading ────────────────────────────────────────────────────────────────────
def _from_rows(rows) -> EdgeMap:
    """Rows with participant_code, source, target; an empty source/target marks an empty DAG."""
    edges: EdgeMap = {}
    for row in rows:
        pid = str(row.get("participant_code") or "").strip()
        if not pid:
            continue
        links = edges.setdefault(pid, set())
        src, tgt = (str(row.get(k) or "").strip() for k in ("source", "target"))
        if src and tgt and src.lower() != "nan" and tgt.lower() != "nan":
            links.add((src, tgt))
    return edges


def load_coding(source: Coding) -> Tuple[EdgeMap, Set[str]]:
    """One rater's coding → ({participant: set of (source, target)}, failed participants).

    source: the JSON output of `mindgraph code`; a CSV in the format of the annotation app
    (`;`-separated participant_code, source, target, one row per link and one row with empty
    source and target for an answer with no causes); a DataFrame with those three columns;
    or a dict {participant: set of (source, target)}.
    """
    if isinstance(source, pd.DataFrame):
        return _from_rows(source.to_dict("records")), set()
    if isinstance(source, Mapping):
        return {str(p): {(str(s), str(t)) for s, t in links} for p, links in source.items()}, set()
    path = Path(source)
    if path.suffix.lower() == ".json":
        data = json.loads(path.read_text(encoding="utf-8"))
        records = data if isinstance(data, list) else data.get("results", list(data.values()))
        edges: EdgeMap = {}
        failed: Set[str] = set()
        for rec in records:
            pid = str(rec.get("participant_code") or "").strip()
            if not pid:
                continue
            analysis = rec.get("analysis")
            if analysis is None:
                failed.add(pid)
                continue
            links = edges.setdefault(pid, set())
            for e in analysis.get("edges") or []:
                if isinstance(e, dict):
                    src, tgt = str(e.get("source", "")).strip(), str(e.get("target", "")).strip()
                    if src and tgt:
                        links.add((src, tgt))
        return edges, failed - set(edges)
    with path.open(encoding="utf-8", newline="") as f:
        return _from_rows(csv.DictReader(f, delimiter=";")), set()


# ── Per-answer items ───────────────────────────────────────────────────────────
def _nodes(links: Set[Edge]) -> Set[str]:
    return {n for e in links for n in e}


def _link_items(link_sets: List[Set[Edge]]) -> Set[Edge]:
    nodes = set().union(*(_nodes(s) for s in link_sets))
    return {(s, t) for s in nodes for t in nodes if s != t}


def _cells(items, a: Set, b: Set) -> Tuple[int, int, int, int]:
    n11 = n10 = n01 = n00 = 0
    for item in items:
        in_a, in_b = item in a, item in b
        if in_a and in_b:
            n11 += 1
        elif in_a:
            n10 += 1
        elif in_b:
            n01 += 1
        else:
            n00 += 1
    return n11, n10, n01, n00


def _rates(n11, n10, n01, n00) -> Dict[str, np.ndarray]:
    """Agreement measures from (pooled) cell counts; works on arrays of bootstrap totals."""
    n11, n10, n01, n00 = (np.asarray(x, dtype=float) for x in (n11, n10, n01, n00))
    n = n11 + n10 + n01 + n00
    with np.errstate(divide="ignore", invalid="ignore"):
        po = (n11 + n00) / n
        pa, pb = (n11 + n10) / n, (n11 + n01) / n
        pe = pa * pb + (1 - pa) * (1 - pb)
        return {"Po": po, "kappa": (po - pe) / (1 - pe), "PABAK": 2 * po - 1,
                "PPA": 2 * n11 / (2 * n11 + n10 + n01), "NPA": 2 * n00 / (2 * n00 + n10 + n01)}


def _fleiss(p_sum, n1_sum, n_items, k: int) -> np.ndarray:
    p_sum, n1_sum, n_items = (np.asarray(x, dtype=float) for x in (p_sum, n1_sum, n_items))
    with np.errstate(divide="ignore", invalid="ignore"):
        p_bar = p_sum / n_items
        p1 = n1_sum / (n_items * k)
        pe = p1 ** 2 + (1 - p1) ** 2
        return (p_bar - pe) / (1 - pe)


def _sort_key(value: str):
    return (0, int(value), "") if value.isdigit() else (1, 0, value)


# ── Result ─────────────────────────────────────────────────────────────────────
@dataclass
class Agreement:
    """Tables returned by agree(); see the module docstring for the definitions."""
    sample: pd.DataFrame
    pairwise: pd.DataFrame
    fleiss: pd.DataFrame
    per_factor: pd.DataFrame
    disputes: pd.DataFrame
    settings: dict = field(default_factory=dict)

    def to_csv(self, out_dir: Union[str, Path]) -> Path:
        """Write the five tables as `;`-separated CSVs (plus settings.json) to out_dir."""
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        for name in ("sample", "pairwise", "fleiss", "per_factor", "disputes"):
            getattr(self, name).to_csv(out / f"{name}.csv", sep=";", index=False)
        (out / "settings.json").write_text(json.dumps(self.settings, indent=2), encoding="utf-8")
        return out


# ── Agreement ──────────────────────────────────────────────────────────────────
def agree(codings: Mapping[str, Coding], taxonomy: Union[str, Path], bootstrap: int = 2000,
          seed: int = 0, level: float = 0.95) -> Agreement:
    """Agreement among two or more raters on the answers that all of them coded.

    codings: {rater name: coding}, in the order the pairs should be listed; a coding is
    anything load_coding() accepts. taxonomy: the taxonomy file (factor IDs and labels).
    bootstrap: number of resamples of answers for the confidence intervals (0: none).
    """
    if len(codings) < 2:
        raise ValueError("agree() needs at least two raters")
    factors = sorted(taxonomy_ids(taxonomy) - {OUTCOME_ID}, key=_sort_key)
    if not factors:
        raise ValueError(f"No factor IDs (#N) found in {taxonomy}")
    labels = {**taxonomy_labels(taxonomy), OUTCOME_ID: "(outcome)"}

    raters = list(codings)
    loaded = {r: load_coding(codings[r]) for r in raters}
    failed = set().union(*(f for _, f in loaded.values()))
    answers = sorted(set.intersection(*(set(e) for e, _ in loaded.values())) - failed)
    if not answers:
        raise ValueError("No answer was coded by every rater")
    sample = pd.DataFrame([{"rater": r, "n_answers": len(set(e) | f), "n_failed": len(f),
                            "n_used": len(answers)} for r, (e, f) in loaded.items()])
    links = {r: [loaded[r][0][p] for p in answers] for r in raters}
    nodes = {r: [_nodes(s) for s in links[r]] for r in raters}
    pairs = list(combinations(raters, 2))
    n = len(answers)

    # Per-answer statistics, one column each; bootstrap totals are weighted column sums.
    cols: Dict[tuple, List[float]] = {}
    for a, b in pairs:
        for i in range(n):
            link_items = _link_items([links[a][i], links[b][i]])
            for lvl, cells in (("factors", _cells(factors, nodes[a][i], nodes[b][i])),
                               ("links", _cells(link_items, links[a][i], links[b][i]))):
                for name, value in zip(("n11", "n10", "n01", "n00"), cells):
                    cols.setdefault((a, b, lvl, name), []).append(value)
            la, lb = links[a][i], links[b][i]
            cols.setdefault((a, b, "graph", "exact"), []).append(float(la == lb))
            cols.setdefault((a, b, "graph", "jaccard"), []).append(
                len(la & lb) / len(la | lb) if la | lb else 1.0)
    k = len(raters)
    if k >= 3:
        for i in range(n):
            for lvl, items, sets in (("factors", factors, [nodes[r][i] for r in raters]),
                                     ("links", _link_items([links[r][i] for r in raters]),
                                      [links[r][i] for r in raters])):
                n1s = [sum(item in s for s in sets) for item in items]
                p = sum((x * (x - 1) + (k - x) * (k - x - 1)) / (k * (k - 1)) for x in n1s)
                for name, value in (("p", p), ("n1", sum(n1s)), ("items", len(n1s))):
                    cols.setdefault(("fleiss", lvl, name), []).append(value)
    keys = list(cols)
    per_answer = np.array([cols[c] for c in keys], dtype=float).T          # n × statistics
    totals = dict(zip(keys, per_answer.sum(axis=0)))

    boot = None
    if bootstrap:
        rng = np.random.default_rng(seed)
        chunks = []
        for start in range(0, bootstrap, 250):
            w = rng.multinomial(n, np.full(n, 1 / n), size=min(250, bootstrap - start))
            chunks.append(w @ per_answer)
        boot = dict(zip(keys, np.vstack(chunks).T))
    q = (100 * (1 - level) / 2, 100 * (1 + level) / 2)

    def ci(values):
        if boot is None or np.all(np.isnan(values)):
            return np.nan, np.nan
        return tuple(float(x) for x in np.nanpercentile(values, q))

    rows = []
    for a, b in pairs:
        for lvl in ("factors", "links"):
            cells = [totals[(a, b, lvl, c)] for c in ("n11", "n10", "n01", "n00")]
            est = _rates(*cells)
            dist = _rates(*[boot[(a, b, lvl, c)] for c in ("n11", "n10", "n01", "n00")]) if boot else None
            for m in MEASURES:
                lo, hi = ci(dist[m]) if dist else (np.nan, np.nan)
                rows.append({"rater_a": a, "rater_b": b, "level": lvl, "measure": m,
                             "estimate": float(est[m]), "ci_low": lo, "ci_high": hi,
                             "n_answers": n, "n_items": int(sum(cells))})
        for m in ("exact", "jaccard"):
            lo, hi = ci(boot[(a, b, "graph", m)] / n) if boot else (np.nan, np.nan)
            rows.append({"rater_a": a, "rater_b": b, "level": "graph", "measure": m,
                         "estimate": totals[(a, b, "graph", m)] / n, "ci_low": lo, "ci_high": hi,
                         "n_answers": n, "n_items": n})
    pairwise = pd.DataFrame(rows)

    fleiss_rows = []
    if k >= 3:
        for lvl in ("factors", "links"):
            parts = [("fleiss", lvl, c) for c in ("p", "n1", "items")]
            lo, hi = ci(_fleiss(*[boot[c] for c in parts], k)) if boot else (np.nan, np.nan)
            fleiss_rows.append({"level": lvl, "n_raters": k, "n_answers": n,
                                "n_items": int(totals[parts[2]]),
                                "estimate": float(_fleiss(*[totals[c] for c in parts], k)),
                                "ci_low": lo, "ci_high": hi})
    fleiss = pd.DataFrame(fleiss_rows, columns=["level", "n_raters", "n_answers", "n_items",
                                                "estimate", "ci_low", "ci_high"])

    factor_rows, dispute_rows = [], []
    for a, b in pairs:
        for f in factors:
            ca = [f in s for s in nodes[a]]
            cb = [f in s for s in nodes[b]]
            cells = (sum(x and y for x, y in zip(ca, cb)), sum(x and not y for x, y in zip(ca, cb)),
                     sum(y and not x for x, y in zip(ca, cb)), sum(not x and not y for x, y in zip(ca, cb)))
            est = _rates(*cells)
            factor_rows.append({"rater_a": a, "rater_b": b, "factor": f, "label": labels.get(f, ""),
                                "share_a": sum(ca) / n, "share_b": sum(cb) / n,
                                "n11": cells[0], "n10": cells[1], "n01": cells[2], "n00": cells[3],
                                **{m: float(est[m]) for m in ("kappa", "PPA")}})
        counts: Dict[Edge, List[int]] = {}
        for la, lb in zip(links[a], links[b]):
            for e in la | lb:
                c = counts.setdefault(e, [0, 0, 0])
                c[0] += 1
                c[1] += e in la and e not in lb
                c[2] += e in lb and e not in la
        for (s, t), (either, only_a, only_b) in counts.items():
            if not only_a + only_b:
                continue
            dispute_rows.append({"rater_a": a, "rater_b": b, "source": s, "target": t,
                                 "source_label": labels.get(s, ""), "target_label": labels.get(t, ""),
                                 "n_either": either, "n_only_a": only_a, "n_only_b": only_b,
                                 "disagree_rate": (only_a + only_b) / either})
    per_factor = pd.DataFrame(factor_rows)
    disputes = pd.DataFrame(dispute_rows, columns=[
        "rater_a", "rater_b", "source", "target", "source_label", "target_label",
        "n_either", "n_only_a", "n_only_b", "disagree_rate"])
    if len(disputes):
        disputes["_n"] = disputes["n_only_a"] + disputes["n_only_b"]
        disputes["_s"] = disputes["source"].map(_sort_key)
        disputes["_t"] = disputes["target"].map(_sort_key)
        order = {p: i for i, p in enumerate(pairs)}
        disputes["_p"] = [order[(x, y)] for x, y in zip(disputes["rater_a"], disputes["rater_b"])]
        disputes = (disputes.sort_values(["_p", "disagree_rate", "_n", "_s", "_t"],
                                         ascending=[True, False, False, True, True])
                    .drop(columns=["_n", "_s", "_t", "_p"]).reset_index(drop=True))

    settings = {"raters": raters, "taxonomy": str(taxonomy), "n_factors": len(factors),
                "bootstrap": bootstrap, "seed": seed, "level": level,
                "created": datetime.datetime.now().isoformat(timespec="seconds")}
    return Agreement(sample, pairwise, fleiss, per_factor, disputes, settings)
