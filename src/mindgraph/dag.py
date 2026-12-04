"""Checks on a coded DAG: {"nodes": [{"id": ..}, ..], "edges": [{"source": .., "target": ..}, ..]}.

validate() never changes the output; it lists problems so that they are visible in the
results instead of being dropped silently further down (the agreement metrics, for
example, read only the edges).
"""

from typing import Iterable, List, Optional, Set

from .taxonomy import OUTCOME_ID


def _id(value) -> str:
    return str(value).strip()


def _has_cycle(edges: Iterable[tuple]) -> bool:
    graph = {}
    for s, t in edges:
        graph.setdefault(s, set()).add(t)
    state = {}  # 1 = on the current path, 2 = done

    def visit(n) -> bool:
        state[n] = 1
        for m in graph.get(n, ()):
            if state.get(m) == 1 or (m not in state and visit(m)):
                return True
        state[n] = 2
        return False

    return any(n not in state and visit(n) for n in list(graph))


def validate(analysis, factor_ids: Optional[Set[str]] = None, outcome_id: str = OUTCOME_ID) -> List[str]:
    """Problems with a coded DAG; an empty list means it is well formed.

    factor_ids: the taxonomy's IDs; when given, any other ID (except the outcome) is a problem.
    An empty DAG ({"nodes": [], "edges": []}) is valid: the answer names no cause.
    """
    if not isinstance(analysis, dict):
        return ["output is not a JSON object"]
    problems: List[str] = []
    nodes_raw, edges_raw = analysis.get("nodes"), analysis.get("edges")
    if not isinstance(nodes_raw, list):
        problems.append("'nodes' missing or not a list")
        nodes_raw = []
    if not isinstance(edges_raw, list):
        problems.append("'edges' missing or not a list")
        edges_raw = []

    nodes: List[str] = []
    for n in nodes_raw:
        if not isinstance(n, dict) or "id" not in n:
            problems.append(f"node without id: {n!r}")
            continue
        nodes.append(_id(n["id"]))
    for n in sorted(set(x for x in nodes if nodes.count(x) > 1)):
        problems.append(f"duplicate node {n}")
    if factor_ids is not None:
        allowed = set(factor_ids) | {outcome_id}
        for n in sorted(set(nodes) - allowed):
            problems.append(f"node {n} is not in the taxonomy")

    edges: List[tuple] = []
    for e in edges_raw:
        if not isinstance(e, dict) or "source" not in e or "target" not in e:
            problems.append(f"edge without source/target: {e!r}")
            continue
        edges.append((_id(e["source"]), _id(e["target"])))
    node_set = set(nodes)
    for s, t in edges:
        if s == t:
            problems.append(f"self-loop {s}->{t}")
        if s == outcome_id:
            problems.append(f"edge leaves the outcome: {s}->{t}")
        for end in (s, t):
            if end not in node_set:
                problems.append(f"edge {s}->{t} uses node {end}, which is not listed in nodes")
    for e in sorted(set(x for x in edges if edges.count(x) > 1)):
        problems.append(f"duplicate edge {e[0]}->{e[1]}")
    if edges and outcome_id not in {t for _, t in edges}:
        problems.append(f"no edge reaches the outcome {outcome_id}")
    used = {n for e in edges for n in e}
    for n in sorted(node_set - used - {outcome_id}):
        problems.append(f"node {n} is in no edge (agreement metrics will not see it)")
    if edges and outcome_id in {t for _, t in edges}:
        reaches = {outcome_id}
        changed = True
        while changed:
            changed = False
            for s, t in edges:
                if t in reaches and s not in reaches:
                    reaches.add(s)
                    changed = True
        for n in sorted(used - reaches):
            problems.append(f"node {n} has no path to the outcome {outcome_id}")
    if _has_cycle(edges):
        problems.append("the graph has a cycle")
    return problems
