---
name: handoff
description: Maintain a project-local handoff document that survives across chats, accounts and clients. Use when starting work in a project that contains 交接.md / HANDOFF.md, when the user asks "where did we leave off" / "read the handoff doc", when finishing a substantial turn that changed files or decisions, or when setting this up in a new project.
---

# handoff

A project-local memory protocol. The script does the mechanical part; you are
responsible for the two things a script cannot do — reading it at the start and
recording conclusions at the end.

## When to use

- **Start of a session in an unfamiliar or resumed project** → read the doc first,
  before asking the user anything or touching code.
- **End of a turn that produced substance** (files changed, a decision made, a
  hypothesis confirmed or killed) → make sure the state section reflects it.
- **Setting up a new project** → `init` and wire the hook.

Skip it for: pure Q&A, small talk, or a turn where nothing about the project
changed. Writing noise is worse than writing nothing.

## Read first

```bash
python scripts/handoff.py status --cwd .
```

Then open the doc (default `交接.md`, fallback `HANDOFF.md`) and read:

1. **当前状态 / Current state** — where the project actually is.
2. **待办 / Next** — what was queued up.
3. **关键决策与坑 / Decisions & traps** — things that were tried and failed.
4. The **last ~5 lines** of the rolling log — the recent trajectory.

Do not reconstruct progress from chat history when this file exists. The chat is
a transcript; this file is the conclusion.

## Write at the end

The Stop hook appends a one-line summary automatically — do not duplicate it.
What you own is the **human-maintained section**: update the bullet that changed
instead of appending a new paragraph. A 4 KB doc that is current beats a 100 KB
doc nobody reads.

Manual entries when the automatic summary missed the point:

```bash
python scripts/handoff.py note --cwd . --text "one factual sentence"
```

Rules for the text:

- Record **facts**, not intentions. "Moved X to Y" beats "will look into X".
- Mark uncertainty explicitly ("待核" / "unverified") instead of asserting it.
- One line, under ~120 characters. Details belong in the state section, not the log.

## Setup in a new project

```bash
python scripts/install.py --dry-run     # inspect what would change
python scripts/install.py               # register the Stop hook (backs up settings.json)
python scripts/handoff.py init --cwd /path/to/project
python scripts/handoff.py doctor --cwd /path/to/project
```

`doctor` prints the config, whether the doc exists, and whether each client's
`settings.json` actually has the hook registered. Run it whenever entries stop
appearing.

## Hygiene

- **One doc per project, and never a second one.** No `HANDOFF.md` alongside
  `交接.md`, no `交接-2026.md` "just for this month".
- **The archive folder is append-only.** Never edit files under `交接归档/`;
  they are the record of what the main file used to say.
- **Do not paste whole answers into the doc.** Compress to the decision.
- **Never write secrets** — tokens, keys, credentials — into the doc. It is
  designed to be committed to git.

## Exit codes

The hook always exits 0 by design. A non-zero exit in an agent Stop hook can block
or alter the turn, and a logging utility must never break the thing it observes.
If entries stop appearing, diagnose with `doctor`, not by removing the `try/except`.
