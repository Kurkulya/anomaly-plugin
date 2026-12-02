# Worktree commits

Loaded only inside a worktree, but step 3 is in every fix brief, in a worktree or not (BRIEFS.md). Pass this recipe to the implementer too; the message-file, `--no-verify` and hook pre-run rules are in BRIEFS.md. [P13, P15, N4]

1. Commit with the worktree's own hooks: `git -c core.hooksPath=<worktree>/<hook_path> commit -F <msg file>`, `<hook_path>` from the `command hook_path` line. An empty or foreign hooks path skips the hooks, the same as `--no-verify`. Before the first commit, when the worktree has no `<hook_path>` folder and the main checkout has it, copy that folder from the main checkout into the worktree; when neither has it, and the repo has hooks and the line is empty, stop and ask. [P13]
2. Check each commit before the next `git add`: `git log -1 --format=%s`. A hook rejection leaves its files staged: run `git reset -q`, fix the cause, stage again. [P15]
3. To stage part of a file, write the hunks to a patch file with the Write tool, run `git apply --cached <patch file>`, then check `git diff --cached`. [N4]
4. `.anomaly` lives in the main checkout: pass the CLI absolute paths. [O8]
5. The shell's folder can reset to the main checkout: run repo scripts as `env -C <worktree> <command>` and git as `git -C <worktree>`; not the package tool's own `--cwd` flag, which can start a different tool version.
