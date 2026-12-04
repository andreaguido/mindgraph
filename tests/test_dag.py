"""Output validation."""

import pytest

from mindgraph.dag import validate

IDS = {str(i) for i in range(1, 12)}


def g(nodes, edges):
    return {"nodes": [{"id": n} for n in nodes], "edges": [{"source": s, "target": t} for s, t in edges]}


def test_valid_dag():
    assert validate(g([3, 2, 4, 999], [(3, 2), (2, 4), (4, 999)]), IDS) == []


def test_empty_dag_is_valid():
    assert validate({"nodes": [], "edges": []}, IDS) == []


def test_string_ids_are_accepted():
    assert validate(g(["2", "999"], [("2", "999")]), IDS) == []


@pytest.mark.parametrize("analysis, problem", [
    ([], "output is not a JSON object"),
    ({"edges": []}, "'nodes' missing or not a list"),
    (g([42, 999], [(42, 999)]), "node 42 is not in the taxonomy"),
    (g([2, 999], [(2, 999), (3, 999)]), "edge 3->999 uses node 3, which is not listed in nodes"),
    (g([2, 999], [(2, 2), (2, 999)]), "self-loop 2->2"),
    (g([2, 999], [(999, 2), (2, 999)]), "edge leaves the outcome: 999->2"),
    (g([2, 999], [(2, 999), (2, 999)]), "duplicate edge 2->999"),
    (g([2, 3], [(2, 3)]), "no edge reaches the outcome 999"),
    (g([2, 5, 999], [(2, 999)]), "node 5 is in no edge (agreement metrics will not see it)"),
    (g([2, 3, 999], [(2, 999), (3, 2), (2, 3)]), "the graph has a cycle"),
    (g([2, 3, 4, 999], [(2, 999), (3, 4)]), "node 3 has no path to the outcome 999"),
])
def test_problems(analysis, problem):
    assert problem in validate(analysis, IDS)


def test_without_taxonomy_ids_are_not_checked():
    assert validate(g([42, 999], [(42, 999)])) == []
