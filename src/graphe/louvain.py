"""Louvain's communities, on nodes numbered from 0 (T-0182).

networkx's `louvain_communities(seed=0)` (3.6.1), its partition node for node on the 26 sample hosts, 4 times faster
(guava 3.6 -> 0.9 s): a node's links summed by community are kept from one pass to the next, until a neighbour moves.
The first level takes about 15 passes, and few nodes move after the first ones. The order of the nodes, of the links
and of the operations on floats is networkx's: it decides between equal gains. One difference: networkx also stops
after a level that gains 1e-7 of modularity or less, this one goes on until no node moves.
"""
from __future__ import annotations

import random
from collections.abc import Sequence


def louvain(links: list[dict[int, int]]) -> list[int]:
    """The community of each node. `links`: node -> neighbour -> weight, both ways; a node's own weight once."""
    rng = random.Random(0)
    found = step = list(range(len(links)))
    while True:
        links = _merged(links, step)
        step = _moved(links, rng)
        if step == list(range(len(links))):
            return found
        found = [step[c] for c in found]


def _merged(links: list[dict[int, int]], community: Sequence[int]) -> list[dict[int, int]]:
    """The graph of the communities, the links inside one its own weight."""
    merged: list[dict[int, int]] = [{} for _ in range(max(community, default=-1) + 1)]
    for u, near in enumerate(links):
        for v, weight in near.items():
            if v >= u:  # each link once
                a, b = community[u], community[v]
                merged[a][b] = merged[b][a] = merged[a].get(b, 0) + weight
    return merged


def _moved(links: list[dict[int, int]], rng: random.Random) -> list[int]:
    """One level: each node moved to the neighbouring community of the best gain in modularity, until none moves. The
    communities left are numbered from 0."""
    nodes = range(len(links))
    degree = [sum(near.values()) + near.get(u, 0) for u, near in enumerate(links)]
    size = sum(degree) / 2 or 1.0  # 1: no link at all, and no gain to divide
    square = 2 * size**2
    community, total = list(nodes), degree[:]
    known: list[dict[int, int] | None] = [None] * len(links)  # node -> community -> weight, None once a neighbour moved
    order = list(nodes)
    rng.shuffle(order)
    moving = True
    while moving:
        moving = False
        for u in order:
            own, d, weights = community[u], degree[u], known[u]
            if weights is None:
                weights = known[u] = {}
                for v, weight in links[u].items():
                    if v != u:
                        c = community[v]
                        weights[c] = weights.get(c, 0) + weight
                weights.setdefault(own, 0)
            if len(weights) == 1:  # T-0217: every neighbour in its community, most nodes after the first passes
                continue
            total[own] -= d
            leaving = -weights[own] / size + total[own] * d / square
            best, best_gain = own, 0
            for c, weight in weights.items():
                gain = leaving + weight / size - total[c] * d / square
                if gain > best_gain:
                    best, best_gain = c, gain
            total[best] += d
            if best != own:
                community[u], known[u], moving = best, None, True
                for v in links[u]:
                    known[v] = None
    number = {c: i for i, c in enumerate(sorted(set(community)))}
    return [number[c] for c in community]
