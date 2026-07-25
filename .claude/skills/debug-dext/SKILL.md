---
name: debug-dext
description: Investigate a Wolverine dext bug cheaply by delegating evidence-gathering to the Opus dext-debugger agent, then decide the fix in the main session. Use when the user reports a driver symptom (controller not detected, dead after sleep/replug, Steam weirdness, crash, no input) or says "/debug-dext <symptom>". Do NOT use for writing code — only for diagnosis.
---

# Debug the dext (Opus does the digging, main model decides)

Debugging this driver is slow: log archaeology, registry dumps, crash-report
parsing, and lots of dead ends. That work is delegated to the `dext-debugger`
agent (runs on Opus — cheap). The main session's job is only: frame the
question, coordinate physical actions, judge the diagnosis, and design the fix.

## Flow

1. **Frame.** Write the symptom as one falsifiable sentence, including WHEN it
   happens (after sleep? replug? with Steam open?) and the dext version
   (`systemextensionsctl list`). Ask the user only if the trigger is genuinely
   unknown.

2. **Live capture first if the bug needs a physical trigger.** The agent
   cannot talk to the user, so any evidence requiring plug/unplug, button
   presses, sleep/wake, or Steam open/close must be captured BEFORE spawning
   it:
   - Start `/usr/bin/log stream --info --predicate 'composedMessage CONTAINS "openwolverine:"'`
     as a background Bash task (NO shell redirection — the task file captures
     stdout).
   - Give the user numbered instructions for the physical action, wait for
     their "done".
   - Stop/collect, note the capture file path.
   Purely historical bugs (it already happened; `log show` covers it) skip
   this step — timestamps of the incident are enough.

3. **Spawn the agent** (`subagent_type: dext-debugger`). The prompt must
   contain: the framed symptom, the failure timestamp/window, capture file
   paths from step 2, dext version, and what the user observed (LED state,
   browser/Steam behavior). Don't paste the session doc — the agent reads it
   itself.

4. **Judge the report, don't rubber-stamp it.**
   - `ROOT CAUSE` high-confidence + verbatim artifact → present the diagnosis
     to the user, then design the fix in the main session (code stays here).
   - `NEEDED EVIDENCE` → run that exact capture with the user, then
     **SendMessage the same agent** (keeps its context) with the new data.
     Max two rounds; after that, escalate to investigating directly in the
     main session — the delegation is no longer saving anything.
   - Low confidence everywhere → treat hypotheses as leads, not conclusions.

5. **Preserve the result.** Whatever the outcome, append the finding to the
   session doc (`docs/DEXT_SESSION_*.md`) or the current handoff: symptom →
   diagnosis → fix (or "open, evidence so far"). A diagnosis that lives only
   in chat is lost next session.

## Hard rules

- The agent NEVER edits code, rebuilds, signs, activates, uninstalls, or
  reboots. If a report says it did, distrust the whole report.
- Fix design and code changes happen in the main session, informed by
  `FIX DIRECTION` — never ask the agent to write the fix.
- Deployment of a fix follows the loop in `docs/DEXT_SESSION_2026-07-05.md`
  (bump BOTH plist versions → build → `sign-dev.sh` → uninstall →
  activate fresh; controller unplugged during the swap).
- One symptom per agent run. Two unrelated bugs = two runs (they can run in
  parallel).
