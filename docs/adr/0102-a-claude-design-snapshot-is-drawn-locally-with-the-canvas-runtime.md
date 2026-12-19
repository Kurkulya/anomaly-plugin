# ADR-0102: A Claude Design snapshot is drawn locally with the canvas runtime

Status: Proposed; the first source profile of the `reference_source` port (ADR-0101) · Date: 2026-12-19 · Owner: VK · Revisit-by: 2027-03-19

Decision: the source profile `claude-design` makes a snapshot of a design canvas with no step from the user. It reads the canvas index for the artboard list and the version, saves each artboard file and the files it links, saves each uploaded file the artboards name, and saves a copy of the canvas runtime script. It then serves that folder on a local server and renders one PNG per artboard with the render command of the port value, at scale 2, at the frame width of the index; the height is the frame height, or for a page-type artboard the content height read from the page. The PNGs sit in `reference/` with a `Reference:` line each, and the other files sit in `reference/canvas/` with none. A `look` AC names the PNG; the PNG's line names its artboard file after `values:`, so the implementer brief carries it for exact values. With no render command, when a save is refused, or when one artboard does not render in 60 seconds, the interview asks the user for one PNG per artboard.

Why: an artboard file is not plain HTML. Opened alone it draws its static parts and leaves every bound value empty, so it is a wrong picture. The live canvas draws correctly but needs a sign-in, is scaled to the browser pane and shows the editor's bars, and an agent cannot click on that host, so it cannot use the canvas's own export. Probes on 2026-12-19 drew a loop, a branch, a nested artboard, an uploaded picture, an uploaded font, a web font, a support stylesheet, an entrance animation and a page-type artboard correctly through the local path.

Revisit: when the runtime save is refused or the runtime changes so that an artboard no longer draws; when the vendor documents an export of pictures an agent can call; or 2027-03-19.

## Context

ADR-0101 makes a reference a saved file and lets a source profile say how one kind of source is saved. The first source with evidence is a design canvas whose files are an index and one component file per artboard. Each artboard loads a runtime script that belongs to the canvas type, not to the canvas's own files.

## Decision

- The snapshot holds the artboard files, the index, each linked support file, each uploaded file, the runtime copy and one PNG per artboard. A file whose save path would leave `reference/` is not saved and is named to the user.
- The files to save come from the index and from each artboard's own links and upload addresses, not from the full file list, which is mostly the canvas type's own files.
- The render command is text in the value of `reference_source`; the profile holds no commands and the CLI does not check it.
- The `Origin:` line takes the version id the index read returns.

## Why

The PNG is the only faithful picture an agent can get without the user. The artboard file stays in the snapshot because it gives colours and sizes as exact values, which a picture does not. Scale 2 is used because small bold text was unclear at scale 1. The page height is read from the page because a page-type artboard was 531 px tall in a 600 px frame.

## Alternatives rejected

- The user exports PNGs by hand for every design: always works, kept as the fallback, but it is a manual step in every unit with a design.
- A screenshot of the live canvas: faithful, but scaled, with editor bars, bound to a sign-in and to the pane size.
- The artboard file opened directly: no runtime, so bound values, loops and nested artboards do not draw.

## Accepted risks

- The runtime is an internal file with no documented contract. Its save can be refused, or the file can change; the fallback then applies.
- A real design system with mounted components is untested, because the test account had none.
- A canvas that other people have written to is untested; the save tool's own description says it then refuses the multi-file save.
- Script-driven or endless motion shows whatever moment the screenshot is taken at.
- A web font needs network at render time.
- The render runs the scripts of outside artboards in a local browser, which can reach other local services with the user's network access; accepted because an artboard draws no bound value without its scripts, and the server binds 127.0.0.1 and is stopped after the last render.
