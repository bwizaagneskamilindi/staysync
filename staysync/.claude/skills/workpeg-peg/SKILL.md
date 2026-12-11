---
name: workpeg-peg
description: Use when building or changing a Workpeg peg, the Python app in this project that workpeg ui build compiles. Points to AGENTS.md, the one guide for it.
---

# Building a Workpeg peg

Read `AGENTS.md` before you change anything, and follow it. It sits in the
folder that holds this project's `.claude/` folder, and it is the one guide
for this peg: this skill only points to it, so where the two seem to
differ, `AGENTS.md` wins.

Before you say you are done, work through the whole checklist in its
section 15. These lines from it are the ones most often missed:

- [ ] `workpeg ui build <ui>` ends with "Built to", and you read that line. Run it last: a plain `workpeg ui serve` rebuilds `dist/` with the bundled chrome.
- [ ] No JavaScript, HTML, CSS or SVG added anywhere; nothing edited in `dist/`; no `--chrome bundled`, and `WORKPEG_CHROME` unset.
- [ ] No sidebar, top bar, login or business picker of your own.
- [ ] Every data view has loading, empty, error and no-access states, drawn with the Components in `components.py`.
- [ ] You tell the person what you could not verify, such as anything that needs `--fake-cloud` and a signed-in browser.
