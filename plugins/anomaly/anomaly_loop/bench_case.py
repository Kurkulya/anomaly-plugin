"""A skill eval case of `bench skill`: read its folder, find the files a run added or changed in the scratch
repository, and score the final answer and those files against the case's checks.

A case folder holds `case.json`, `repo/`, the scratch repository a run starts from, and `samples/`, which the
loader does not read. `case.json` is
`{"skill": <name>, "prompt": <text>, "checks": [{"name": <text>, "pattern": <regex>, "where": <place>}, ...]}`,
the place being one of BENCH_SKILL_WHERE; a folder that does not fit raises RecordError (load_case). A pattern is
searched without regard to case and over several lines, in the answer and in each changed file by itself. Of a new
file the whole text is searched, of a file that was there before only the lines the run added or changed, each block
of them by itself. A new file with the bytes of one from before the run is not searched. A change that changed_files
skips, such as a link, a file over the size limit or one past BENCH_SKILL_MAX_FILES, is counted and not searched.
The score of a run is the percent of its checks that pass."""
import json
import os
import re
import stat
from collections import Counter
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path, PurePosixPath

from . import files
from .constants import (BENCH_SKILL_MAX_DIFF_LINES, BENCH_SKILL_MAX_FILE_BYTES, BENCH_SKILL_MAX_FILES,
                        BENCH_SKILL_MIN_CHECKS, BENCH_SKILL_WHERE)
from .files import RecordError

CASE_FILE = 'case.json'
CASE_REPO = 'repo'
CASES_FOLDER = 'skill'                       # in BENCH_FOLDER: one folder per case
ANSWER, FILES, BOTH = BENCH_SKILL_WHERE
PATTERN_FLAGS = re.IGNORECASE | re.MULTILINE | re.DOTALL


@dataclass(frozen=True)
class Check:
    name: str
    pattern: str
    where: str


@dataclass(frozen=True)
class Case:
    name: str
    skill: str
    prompt: str
    repo: Path
    checks: tuple


@dataclass(frozen=True)
class Entry:
    """One path of a snapshot."""
    data: bytes | None      # None: not read (over the size limit, a link, not a plain file, not readable)
    mark: tuple | None = None   # without data, what tells a change: size and time, a link's target, or `unlisted`


@dataclass(frozen=True)
class Changes:
    texts: dict     # relative path with forward slashes -> the texts the checks search, each by itself; in path order
    skipped: int    # changed files, links and unlisted folders whose text is not in `texts`


@dataclass(frozen=True)
class Score:
    passed: dict    # check name -> whether it passed
    score: float    # the percent of the checks that passed


def text_field(source, where, data, key):
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise RecordError(f'{source}: {where}{key} is missing, blank or not text')
    return value


def parse_check(source, number, raw):
    where = f'checks[{number}]: '
    if not isinstance(raw, dict):
        raise RecordError(f'{source}: {where}a check is an object')
    check = Check(*(text_field(source, where, raw, key) for key in ('name', 'pattern', 'where')))
    if check.where not in BENCH_SKILL_WHERE:
        raise RecordError(f'{source}: {where}where is one of {", ".join(BENCH_SKILL_WHERE)}, not {check.where!r}')
    try:
        re.compile(check.pattern, PATTERN_FLAGS)
    except (re.error, ValueError, OverflowError, RecursionError) as error:   # ValueError: flags that do not fit
        raise RecordError(f'{source}: {where}the pattern {check.pattern!r} does not compile ({error})') from None
    return check


def load_case(folder):
    """The Case in `folder`, named after the folder; a case file that is missing or does not fit raises
    RecordError."""
    folder = Path(folder)
    source = folder / CASE_FILE
    try:
        data = json.loads(files.read_input(source))
    except OSError as error:
        raise RecordError(f'{source}: cannot be read ({error.strerror})') from None
    except RecordError:
        raise
    except (ValueError, RecursionError) as error:
        raise RecordError(f'{source}: not JSON ({error})') from None
    if not isinstance(data, dict):
        raise RecordError(f'{source}: a case is a JSON object')
    skill, prompt = (text_field(source, '', data, key) for key in ('skill', 'prompt'))
    checks = data.get('checks')
    if not isinstance(checks, list):
        raise RecordError(f'{source}: checks is missing or not a list')
    if len(checks) < BENCH_SKILL_MIN_CHECKS:
        raise RecordError(f'{source}: checks has {len(checks)}, at least {BENCH_SKILL_MIN_CHECKS} are needed')
    checks = tuple(parse_check(source, number, raw) for number, raw in enumerate(checks))
    names = [check.name for check in checks]
    repeated = next((name for name in names if names.count(name) > 1), None)
    if repeated is not None:   # the results of a run are keyed by the check name
        raise RecordError(f'{source}: the check name {repeated!r} is used twice')
    if not (folder / CASE_REPO).is_dir():
        raise RecordError(f'{source}: the case folder has no {CASE_REPO}/ folder beside this file')
    return Case(folder.name, skill, prompt, folder / CASE_REPO, checks)


def read_entry(path):
    """The Entry of one file or link; a file over the size limit is not read."""
    try:
        if files.is_link(path):
            return Entry(None, ('link', os.readlink(path)))
        found = os.lstat(path)
    except OSError:
        return Entry(None)
    mark = (found.st_size, found.st_mtime_ns)
    if not stat.S_ISREG(found.st_mode) or found.st_size > BENCH_SKILL_MAX_FILE_BYTES:
        return Entry(None, mark)
    try:
        with open(path, 'rb') as f:
            data = f.read(BENCH_SKILL_MAX_FILE_BYTES + 1)   # it may have grown since the size was read
    except OSError:
        return Entry(None, mark)
    return Entry(data) if len(data) <= BENCH_SKILL_MAX_FILE_BYTES else Entry(None, mark)


def list_paths(root):
    """The paths of the scratch repository `root`, without its `.git/`, none of them opened: relative path with
    forward slashes -> path. A link is listed by itself and is not followed. A folder that cannot be listed is
    listed as its path plus `/` -> None."""
    root = Path(root)
    listed = {}

    def unlisted(error):
        listed[Path(error.filename).relative_to(root).as_posix() + '/'] = None

    for folder, folders, names in os.walk(root, onerror=unlisted):
        folder = Path(folder)
        if folder == root and '.git' in folders:
            folders.remove('.git')
        links = [name for name in folders if files.is_link(folder / name)]
        folders[:] = [name for name in folders if name not in links]   # os.walk would follow a junction
        for path in (folder / name for name in names + links):
            listed[path.relative_to(root).as_posix()] = path
    return listed


def listed_entry(path):
    """The Entry of one value of list_paths."""
    return Entry(None, ('unlisted',)) if path is None else read_entry(path)


def take_snapshot(root):
    """The scratch repository `root` as it is now: relative path -> Entry, over every path of list_paths."""
    return {relative: listed_entry(path) for relative, path in list_paths(root).items()}


def decoded(data):
    return data.decode('utf-8-sig', errors='replace')


def added_lines(before, after):
    """The lines of the text `after` that `before` does not hold as often, without their line endings, as one text
    for each block of them that stand together in `after`."""
    old, new = before.splitlines(), after.splitlines()
    kept = set()   # the lines of `after` that stand in place: such a line never breaks a block of new ones
    if max(len(old), len(new)) <= BENCH_SKILL_MAX_DIFF_LINES:
        kept = {number for _, start, size in SequenceMatcher(None, old, new).get_matching_blocks()
                for number in range(start, start + size)}
    moved = Counter(old) - Counter(new[number] for number in kept)
    blocks, block = [], []
    for number, line in enumerate(new):
        if number not in kept and not moved[line]:
            block.append(line)
            continue
        if number not in kept:
            moved[line] -= 1
        if block:
            blocks.append('\n'.join(block))
            block = []
    if block:
        blocks.append('\n'.join(block))
    return tuple(blocks)


def changed_files(before, root):
    """The Changes of the scratch repository `root` since the snapshot `before`. A deleted file is neither added
    nor changed, and a new file with the bytes of a file in `before` (a rename or a copy) has no new text. A change
    is skipped and counted when its bytes are not read now (see Entry), when its bytes before the run are not
    known, or past BENCH_SKILL_MAX_FILES. Once that many texts are held, a path that `before` does not hold is
    counted without being opened."""
    texts, skipped = {}, 0
    held = {entry.data for entry in before.values() if entry.data is not None}
    for relative, path in sorted(list_paths(root).items()):
        old = before.get(relative)
        if old is None and len(texts) == BENCH_SKILL_MAX_FILES:
            skipped += 1
            continue
        entry = listed_entry(path)
        if old == entry or (old is None and entry.data in held):
            continue
        was_hidden = any(f'{parent.as_posix()}/' in before for parent in PurePosixPath(relative).parents)
        unknown_before = was_hidden or (old is not None and old.data is None)
        if entry.data is None or unknown_before or len(texts) == BENCH_SKILL_MAX_FILES:
            skipped += 1
        elif old is not None:
            texts[relative] = added_lines(decoded(old.data), decoded(entry.data))
        else:
            texts[relative] = (decoded(entry.data),)
    return Changes(texts, skipped)


def score_run(case, answer, changes):
    """The Score of one run: its final answer and its Changes against the checks of the case."""
    passed = {}
    for check in case.checks:
        pattern = re.compile(check.pattern, PATTERN_FLAGS)
        in_answer = check.where in (ANSWER, BOTH) and pattern.search(answer) is not None
        in_files = check.where in (FILES, BOTH) and any(pattern.search(text)
                                                       for texts in changes.texts.values() for text in texts)
        passed[check.name] = in_answer or in_files
    return Score(passed, 100 * sum(passed.values()) / len(passed))
