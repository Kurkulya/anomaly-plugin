# ADR-0125: Each module has a domain, and a domain may import only named domains

Status: Accepted · Date: 2026-12-28 · Owner: VK

Decision: every module of `anomaly_loop/` belongs to one of eight domains, and each domain may import only the domains named below. A test reads the imports from the source and fails on a new one in a wrong direction. The imports that were wrong when the rule was made are on a known list, which only gets shorter.
Why: any module could import any other, so a small helper such as `privacy` pulled in the whole metrics module, and most of the package became one import circle. Nothing warned about it.
Revisit: when the known list is empty, or when a new module fits none of the eight domains.

## Context

ADR-0055 keeps `anomaly_loop/` one flat folder, so a folder cannot show which module belongs together. At commit `30158a92` the package has 77 files, 76 of them with a domain, and 457 imports between them, and 39 modules are in one import circle when imports inside functions count.

## Decision

| Domain | Its job | May import |
|---|---|---|
| `base` | constants, files, paths, records, privacy | nothing |
| `tools` | the fact checks of `research` | `base` |
| `hosts` | the AI runtimes | `base` |
| `environment` | profile, ports, git and the MR tools | `base`, `hosts` |
| `pipeline` | tickets, gates, conduct, merge requests and the shell guard of subagents | `base`, `hosts`, `environment` |
| `loop` | measuring finished work and improving the plugin | `base`, `hosts`, `environment`, `pipeline` |
| `bench` | the evals | `base`, `hosts`, `environment`, `pipeline`, `loop` |
| `entry` | the command line and the session start | every domain |

- No other domain imports `entry`.
- A module goes where its job is, not where its folder is.
- An import inside a function counts like one at the top of the file.
- Four modules may load others by name: `cli`, `digest`, `mr` and `profile_set`. The test does not check the names they load.
- `anomaly_loop/__init__.py` must stay empty and has no domain.
- The module list and the known list live only in [test_module_map.py](../../plugins/anomaly/tests/test_module_map.py).
- [ADR-0126](0126-modules-have-no-import-circle-a-length-limit-and-listed-direct-calls.md) extends this record with three more rules for the modules.

## Why

- The loop measures the pipeline, so it may know it. The pipeline must work without the loop.
- A known list lets the rule start now, before the old imports are removed.
- One copy of the list, beside the check, cannot differ from what is checked.

## Alternatives rejected

- **Four coarse layers.** They put pipeline and loop together, so a wrong import between those two would pass.
- **No imports between pipeline and loop.** The cleanest border, but it puts more of today's imports on the known list for little gain.
- **The module list in this ADR.** Each new module would change a decision record.
- **Folders for the domains.** ADR-0055 rejected moving the modules.

## Accepted risks

- [ ] A writer can add a new wrong import to the known list; only a review catches it. Owner: VK.
- [ ] A wrong name in a list that `digest` loads by name passes the test. Owner: VK.
- [ ] Import circles inside one domain are not checked. Owner: roadmap row P1-12.

## Sources

Commit `30158a92` (the counts); ADR-0055.
