"""The repo layer's `byte_caps` command for this repository: python plugins/anomaly/tests/byte_caps.py,
run from the repository root. Prints one `<path> <cap> <size>` line per file a size check of
tests/test_cli.py caps: the path relative to the repository root, the cap from the constant that
check uses (imported, never copied), the size in bytes on disk. A file two checks cap prints the
lower cap. BytePlanTest in tests/test_cli.py fails when a cap constant has no line here."""
import sys
from pathlib import Path


def caps():
    """{path: cap} of every capped file, from the constants and paths of the test classes."""
    from anomaly_loop.constants import LOOP_SKILLS
    from tests import test_cli as t
    files = t.SkillFileTest()
    own = {'build': files.BUILD_SKILL_MAX_BYTES, 'conduct': files.CONDUCT_SKILL_MAX_BYTES,
           'review': files.REVIEW_SKILL_MAX_BYTES, 'specify': files.SPECIFY_SKILL_MAX_BYTES}
    pairs = [(path, own.get(path.parent.name, files.SKILL_MAX_BYTES))
             for path in files.skills() if path.parent.name not in LOOP_SKILLS]
    pairs += [(path, files.AGENT_MAX_BYTES) for path in files.agents()]
    pairs += [(files.RULES_DOC, files.RULES_DOC_MAX_BYTES), (files.REVIEW_BRIEF, files.REVIEW_BRIEF_MAX_BYTES)]
    pairs += [(files.BUILD_SKILL.parent / name, cap) for name, cap in files.BUILD_DOCS.items()]
    pairs += [(t.PlanningDocsTest.DOCS_DIR / name, cap) for name, cap in t.PlanningDocsTest.DOC_BUDGETS.items()]
    plan, ship, conduct = t.PlanReviewerTest, t.ShipSkillTest, t.ConductSkillTest
    pairs += [(plan.SPEC, plan.MODE_DOC_MAX_BYTES), (plan.TICKETS, plan.MODE_DOC_MAX_BYTES),
              (t.SliceSkillTest.SKILL, t.SliceSkillTest.SKILL_MAX_BYTES), (t.SliceSkillTest.KINDS, t.SliceSkillTest.KINDS_MAX_BYTES),
              (t.DiagnoseSkillTest.SKILL, t.DiagnoseSkillTest.SKILL_MAX_BYTES),
              (ship.SKILL, ship.SKILL_MAX_BYTES), (ship.GATE, ship.GATE_MAX_BYTES),
              (conduct.SKILL, conduct.SKILL_MAX_BYTES), (conduct.KICKOFF, conduct.KICKOFF_MAX_BYTES),
              (conduct.PARALLEL, conduct.PARALLEL_MAX_BYTES),
              (t.DocsAtFinishTest.DOCS_PASS, t.DocsAtFinishTest.DOCS_PASS_MAX_BYTES),
              (t.LookWavesTest.WAVES, t.LookWavesTest.WAVES_MAX_BYTES),
              (t.BuildRunnerTest.RUNNER_DOC, t.BuildRunnerTest.RUNNER_MAX_BYTES)]
    found = {}
    for path, cap in pairs:
        path = path.resolve()
        found[path] = min(cap, found.get(path, cap))
    return found


def run():
    plugin = Path(__file__).resolve().parent.parent
    sys.path.insert(0, str(plugin))
    root = plugin.parent.parent
    lines = (f'{path.relative_to(root).as_posix()} {cap} {path.stat().st_size}' for path, cap in caps().items())
    print('\n'.join(sorted(lines)))
    return 0


if __name__ == '__main__':
    sys.exit(run())
