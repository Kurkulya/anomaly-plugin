# ADR-0126: Modules have no import circle, a length limit and listed direct calls

Status: Accepted; extends ADR-0125 · Date: 2026-12-28 · Owner: VK

Decision: three rules hold for every module of `anomaly_loop/`, and a test checks each one. No modules import each other in a circle, also not through an import inside a function. No module has more than 600 lines. A program, the network or a file is used only through its platform module, or by a call on a named list that gives the reason.
Why: 39 of 76 modules were in one import circle and 13 had more than 600 lines, so no part could be changed or tested alone. The domains of ADR-0125 do not catch a circle inside one domain. Direct calls copied error handling, and some of them hold a safety check that a shared function must not replace.
Revisit: when the limit forces a split that makes the code harder to read, or when the named list grows past 20 calls.

## Context

At commit `f1b03e6c` the import circle counted imports inside functions. Without the 14 known wrong imports of ADR-0125, four circles were left, with 9, 6, 3 and 2 modules. 31 calls used a program, the network or a file outside a platform module.

## Decision

- **Circles.** The test prints one line per group of modules that reach each other. The fix is to move the shared code down, never to hide the import in a function.
- **Length.** The limit is 600 lines and there is no list of exceptions. A split follows the jobs of the module, and the new module has the old name first, as `check_merge`.
- **Platform modules.** `files.py` reads and writes files. `programs.py`, `gitrepo.py`, `gh.py` and `glab.py` run programs. The network has no shared module. Folders, temporary folders, deletes and archives do not count as a call.
- **The named list.** One entry stands for one call. It holds the module, the call and the reason, and lives only in [test_module_map.py](../../plugins/anomaly/tests/test_module_map.py).
- **Changes to ADR-0125.** The domain `base` also holds `programs.py` and the shell-line reader `shell.py`, because `hosts` needs both and may import only `base`. The check that denies a shell write to a subagent stays in `hosts` and `pipeline`. The known list is empty, which was the revisit trigger of ADR-0125: its domains and directions stay as they are, and the empty list stays in the test. Its accepted risk about circles inside one domain is closed.
- **One pull request.** The change that brought these rules is one pull request above the size limit, with each move in its own commit.

## Alternatives rejected

- **One shared module for the network.** `terms_grep` connects only to public addresses and `trace_send` only to this computer (ADR-0124). One function with both rules could turn a check off by mistake.
- **A list of long modules that may stay long.** It would keep the problem that the limit is for.
- **Every direct call moves.** It would rewrite code that holds safety checks for no gain.
- **Three pull requests.** Each would be easier to review; the owner chose one merge.

## Accepted risks

- [ ] A small fix in a module near 600 lines can force a split. Owner: VK.
- [ ] A writer can add a new direct call to the named list with a weak reason; only a review catches it. Owner: VK.
- [ ] A file call in a form that the test does not know passes. Owner: VK.

## Sources

Commit `f1b03e6c` (the counts); ADR-0055; ADR-0124; ADR-0125.
