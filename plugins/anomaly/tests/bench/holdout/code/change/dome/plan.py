"""The plan of one night at the telescope."""
from dome import catalog


def observing_plan(path, codes):
    """The targets with these codes from the catalog file, brightest first. Raises ValueError for an unknown
    code."""
    targets = []
    for code in codes:
        target = catalog.find_target(path, code)
        if target is None:
            raise ValueError(f'unknown target: {code}')
        targets.append(target)
    return sorted(targets, key=lambda target: target['magnitude'])
