# Standing rules, installed globally

Three files, installed once per machine, applying to every project and every
session afterwards.

| File | Goes to | What it does |
|---|---|---|
| `global/CLAUDE.md` | `~/.claude/CLAUDE.md` | the rules; loaded at the start of every session, in every directory |
| `global/verify.py` | `~/.claude/verify.py` | blocks the end of a turn while that project's tests are red |
| `global/settings.json` | `~/.claude/settings.json` | wires the hook up |

## What this does not do

Read this first, because it decides whether the rest is worth installing.

**The rules file carries the rules; it does not enforce them.** Rules written
as prose get broken. The hook is the part that binds, because it fails without
anyone's cooperation.

**The hook only covers projects it can recognise.** It looks for pytest, a
`test_*.py` layout, an npm `test` script, `Cargo.toml`, then `go.mod`, in that
order. A project matching none of those is left alone — a hook that blocks
work in repos it does not understand is worse than no hook. If a project needs
a different command, give it one (below) rather than assuming it is covered.

**It checks that the tests pass. It cannot check that the right thing was
built**, or that anyone looked at the result. Those are still rules.

**If you already have `~/.claude/settings.json`**, the copy below overwrites
it. Merge the `hooks` block by hand instead.

## Install

**Windows**

```powershell
$dst = "$HOME\.claude"; New-Item -ItemType Directory -Force $dst | Out-Null
Copy-Item tools\agent-rules\global\CLAUDE.md     "$dst\CLAUDE.md"
Copy-Item tools\agent-rules\global\verify.py     "$dst\verify.py"
Copy-Item tools\agent-rules\global\settings.json "$dst\settings.json"
```

**macOS / Linux**

```
mkdir -p ~/.claude && cp tools/agent-rules/global/{CLAUDE.md,verify.py,settings.json} ~/.claude/
```

Re-run after pulling changes to these files.

### Without a clone

The raw URLs, pinned to `main` rather than to a branch — a branch ref stops
resolving the moment the branch is deleted, which would silently break the
install for anyone who saved the command:

```
https://raw.githubusercontent.com/Kariimc/Flow-State/main/tools/agent-rules/global/CLAUDE.md
https://raw.githubusercontent.com/Kariimc/Flow-State/main/tools/agent-rules/global/verify.py
https://raw.githubusercontent.com/Kariimc/Flow-State/main/tools/agent-rules/global/settings.json
```

## Per-project override

Drop `.claude/verify.json` in any repo that needs something else:

```json
{"command": ["make", "test"], "allow": ["test_needs_a_real_printer"], "timeout": 900}
```

```json
{"skip": true}
```

`allow` names failures by name, never by count — "one failure is fine" waves
through the next real one. This repo uses that for
`test_native_standard_edit_snapshot_and_password_exclusion`, which needs a
real Windows clipboard and so fails everywhere else.
