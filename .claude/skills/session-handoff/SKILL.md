---
name: session-handoff
description: Wrap up a coding session by writing a dated handoff document in claude/handoffs/ recording what was done, what works, what doesn't, and next steps — so the next session (or the user) can resume with zero context loss. Use this skill whenever the user says they're done for now, wants to "wrap up", "close the session", "document what we did", "write a handoff", "save progress", asks "where did we leave off" at the start of a session, or is about to end work with unfinished tasks — even if they don't say "handoff" explicitly.
---

# Session Handoff

Capture the true state of a work session in `claude/handoffs/` so the next session resumes instead of rediscovering. The reader is a future session (or the user days later) with **zero memory of this conversation**.

This skill has two directions:

- **Ending a session** → write a new handoff (the main flow, below).
- **Starting a session** ("where did we leave off?") → read the most recent file in `claude/handoffs/`, summarize it in chat, and confirm the next step before doing anything.

## File location and naming

- Directory: `claude/handoffs/` at the repo root. Create it if missing.
- Filename: `YYYY-MM-DD-<short-slug>.md` (e.g., `2026-07-09-auth-refactor.md`). If a second handoff happens the same day, append `-2`.
- Never overwrite a previous handoff — the directory is a history.

## The honesty rule (most important part)

The single biggest failure of session handoffs is claiming things work that were never verified. Every item you report must go in exactly one of these buckets, and you must say *how you know*:

- **VERIFIED** — you ran it and observed the result (state the command and what you saw)
- **WRITTEN, UNTESTED** — code exists, compiles/typechecks at most, never executed
- **BROKEN** — known not to work (state the error)
- **ATTEMPTED, ABANDONED** — tried and reverted/dropped (state why — this saves the next session from repeating the dead end)

"It should work" is not a status. If you didn't run it, it's WRITTEN, UNTESTED.

Before writing the handoff, spend a moment gathering ground truth rather than relying on memory of the conversation:

```bash
git status && git diff --stat && git log --oneline -10
```

Run the test/typecheck command if it's cheap, so the "current state" section reflects reality at the moment of handoff, not an earlier point in the session.

## Handoff template

```markdown
# Session: <short title>
> <date> · branch: <branch> · last commit: <hash: message>

## Goal of this session
One or two sentences: what we set out to do.

## What was done
Concise list of changes, each with file references:
- <change> (`src/foo.ts`, `src/bar.ts:40-88`) — [VERIFIED: `npm test` passes / WRITTEN, UNTESTED / BROKEN: <error>]

## Current state
- Repo state: clean / uncommitted changes in <files> / stashed <what>
- Tests: <command> → <result, run at handoff time>
- Typecheck/build: <command> → <result>

## What doesn't work
Known issues, failing tests, bugs discovered but not fixed. Include exact error messages — future-you will grep for them.

## Dead ends (don't repeat these)
Approaches tried and abandoned, and why. Empty section is fine, but think before skipping it.

## Next steps
Numbered, in priority order. First item should be specific enough to start immediately:
1. <exact next action, with file references and the command to verify it>
2. ...

## Resume command
The exact command(s) to get back into flow, e.g.:
`git checkout feat/auth && npm install && npm test -- --watch auth`

## Open questions / decisions pending
Anything that needs the user's input before proceeding.
```

## Quality bar

Reread as the next session:

- Could I start step 1 of "Next steps" within 2 minutes, without re-reading the code to figure out context?
- Is every "done" claim backed by a verification method or honestly labeled untested?
- Are exact error messages preserved verbatim (not paraphrased)?
- Did I capture *why* decisions were made, not just *what* changed?

Then tell the user in chat, briefly: file path written, the one-line state of the session, and the top next step.