For "log this: ..." or "note: ...".

1. Run `list`.
2. Take the user's line and what this session shows. Infer every field yourself, do not analyse
   further and do not ask anything. Match against the list by root cause as in capture.
3. Write a batch with that one sighting and run `apply`. A match needs `signature`, `text`,
   `session`, `repo` (and `impact` if this one is worse); for a problem, `effort` is optional and
   fills a blank stored one. A new anomaly needs all of: `signature`,
   `kind`, `category`, `scope`, `impact`, `summary`, `text`, `session`, `repo`, and `fix` and
   `effort` for a problem; `target` may stay empty.
4. Reply in one line: `Logged: <signature> (new)` or `Logged: <signature> (seen n times, score s)`,
   adding `; it was fixed, so it is reopened` or `; it was stale, so it is reopened` when the script's
   `reopened:` line says `was fixed` or `was stale`, or `; it is wontfix, so it keeps that status` when
   it printed `wontfix:`. If it printed `skipped:`, say that this session
   already counted.

When you work around an environment problem on your own during a session, offer a note in one
line with a draft signature. Write it only after the user says yes.
