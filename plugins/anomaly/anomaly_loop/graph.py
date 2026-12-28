"""Search links between items: a circle through an item and the longest chain behind each item."""


def blocker_cycle(graph, start):
    """The path [start, ..., start] of a blocker cycle through `start`, or None. `graph` maps an item
    to the items that block it."""
    stack, seen = [(start, [start])], set()
    while stack:
        node, path = stack.pop()
        for blocker in graph.get(node, ()):
            if blocker == start:
                return path + [start]
            if blocker not in seen:
                seen.add(blocker)
                stack.append((blocker, path + [blocker]))
    return None


def chain_lengths(blockers):
    """{number: the length of the longest chain of items behind it}; `blockers` maps the number of each
    item to its blockers. The rounds are bounded by the number of items, so a blocker cycle ends."""
    lengths = dict.fromkeys(blockers, 0)
    for _ in blockers:
        for number, waits_on in blockers.items():
            for blocker in waits_on:
                if blocker in lengths:
                    lengths[blocker] = max(lengths[blocker], lengths[number] + 1)
    return lengths
