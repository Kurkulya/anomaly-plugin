"""The repo layer's `byte_caps` command for this repository: python plugins/anomaly/tests/byte_caps.py,
run from the repository root. Prints one `<path> <cap> <size>` line per budgeted file: the path relative
to the repository root, the cap, the size in bytes on disk. The cap is derived (ADR-0050): the size plus
the smallest headroom, an actor's budget minus the summed size of its files, of the actors that load the
file. The actors and their files are SkillFileTest.ACTOR_BUDGETS in tests/test_cli.py (imported, never copied)."""
import sys
from pathlib import Path


def caps():
    """{path: cap} of every budgeted file, from the actor budgets of SkillFileTest."""
    from tests import test_cli as t
    rooms = {}
    for entry in t.SkillFileTest.ACTOR_BUDGETS.values():
        room = entry['budget'] - sum(path.stat().st_size for path in entry['files'])
        for path in entry['files']:
            path = path.resolve()
            rooms[path] = min(room, rooms.get(path, room))
    return {path: path.stat().st_size + room for path, room in rooms.items()}


def run():
    plugin = Path(__file__).resolve().parent.parent
    sys.path.insert(0, str(plugin))
    root = plugin.parent.parent
    lines = (f'{path.relative_to(root).as_posix()} {cap} {path.stat().st_size}' for path, cap in caps().items())
    print('\n'.join(sorted(lines)))
    return 0


if __name__ == '__main__':
    sys.exit(run())
