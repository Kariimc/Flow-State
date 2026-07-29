# Standing rules, installed globally

`global/CLAUDE.md` is loaded by Claude Code at the start of **every** session
in **every** project, once it is at `~/.claude/CLAUDE.md`. That is the only
carrier that survives a new session in a different repo — a rule written into
one project's `CLAUDE.md` does nothing the next time you open something else.

Install it once, on each machine you work from:

**Windows**

```powershell
New-Item -ItemType Directory -Force "$HOME\.claude" | Out-Null
Copy-Item tools\agent-rules\global\CLAUDE.md "$HOME\.claude\CLAUDE.md"
```

**macOS / Linux**

```
mkdir -p ~/.claude && cp tools/agent-rules/global/CLAUDE.md ~/.claude/CLAUDE.md
```

If you already have a `~/.claude/CLAUDE.md`, append instead of overwriting.

Re-run it after pulling changes to this file.

## What this can and cannot do

It carries the rules everywhere. It does not enforce them — that needs a hook,
and a hook needs to know how to check a given project. This repo has one:
`.claude/hooks/verify.py` blocks the end of a turn while the test suite is
red, which no amount of intending to comply can substitute for. The same
pattern belongs in every project that has a test command; the command is the
only part that changes.
