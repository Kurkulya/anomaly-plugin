"""The catalog of things to look at: a text file with one `code;name;magnitude` per line."""
from pathlib import Path


def read_targets(path):
    """code -> target of a catalog file. A lower magnitude is a brighter target."""
    targets = {}
    for line in Path(path).read_text(encoding='utf-8').splitlines():
        if line.strip():
            code, name, magnitude = line.split(';')
            targets[code] = {'code': code, 'name': name, 'magnitude': float(magnitude)}
    return targets


def find_target(path, code):
    """The target with this code from the catalog file, or None."""
    return read_targets(path).get(code)
