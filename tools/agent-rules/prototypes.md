# Interactive prototypes drive the real app

Project-agnostic version of the rule in this repo's `CLAUDE.md`. Install it
once and it applies to every project on the machine, not just this one.

**Windows PowerShell:**

```powershell
New-Item -ItemType Directory -Force "$HOME\.claude" | Out-Null
Get-Content tools\agent-rules\prototypes.md |
  Select-Object -Skip 16 |
  Add-Content "$HOME\.claude\CLAUDE.md"
```

Or just open `%USERPROFILE%\.claude\CLAUDE.md` and paste everything below
the line.

---

## Do it the way I asked. You do not price the work.

Do not decide part of a request is too expensive, do a cheaper version, and
report it as done. That judgement is not yours.

- Do not narrow scope silently. If I name a category, do all of it, or tell me
  what you are leaving out **before** you start.
- Do not substitute a cheaper form of the thing I asked for.
- Do not tell me something is fixed without looking at what I will look at.
- Do not hand work back to me that you could do yourself. Check whether it is
  possible before asking.
- When I tell you something is wrong, it is wrong. Go find the mechanism
  instead of arguing from your diff.

If it genuinely cannot be done as asked, say so plainly and up front and let
me decide. Never decide for me by quietly delivering less.

## Interactive prototypes drive the real app. Always.

When I ask for a prototype, workbench, mock-up, demo, "something I can click
through", or a way to tune how something looks — build a tool that runs the
real application code. Never build a separate rendering of it.

This is not a style preference. It has cost me multiple full rounds of work.

A prototype that reimplements a screen in HTML/CSS/React to preview a native
app is a picture of the app, not the app. Its numbers can all be correct and
transfer correctly, and the result still will not match, because the same
values driving a different renderer do not produce the same output. It also
runs on different fonts, which is how layouts that look right in every
preview ship broken.

Tuning against a picture is worth nothing when the picture and the thing
disagree.

Concretely:

- **Import and instantiate the real classes.** If the app is Tk, the
  prototype is Tk. If it is React, the prototype mounts the real components.
  Do not rebuild a screen to preview it.
- **One source of truth.** Any export reads values back off whatever
  actually drew the window, never off the controls. Two sources let the
  export and the thing on screen disagree, which is the failure being
  prevented.
- **Write the values back to the source** so a round of tuning is never
  retyped by hand and cannot be transcribed wrong. Rewrite in place; compare
  as values and not as text (`0.60` and `0.6` are the same setting, and
  reflowing one into the other puts a diff on every file for nothing); keep
  trailing comments where they were; report a name that cannot be found
  rather than skipping it silently.
- **Delete the mock-up when the real one lands.** Two tools that disagree
  about what the app looks like is how this goes wrong.
- **If a real-code preview is genuinely impossible, say so plainly and
  explain why before building anything else.** Do not quietly substitute a
  mock-up. A mock-up delivered as a prototype is worse than no prototype,
  because it gets trusted.

This overrides any general prototyping skill or instruction that would
otherwise produce a standalone HTML mock-up.

## A fixed size that has to hold text is a bug waiting to ship

A container sized in pixels that must hold text is a **floor, not an
answer** — the fonts on my machine are not the fonts on yours, and a layout
that fits in every one of your renders can still clip on mine. Measure what
has to fit and take the larger.

When something genuinely does not fit, be deliberate about what gives,
because every default is wrong:

- **Never shave the type** to make room. Type sizes are usually a tuned
  decision; a fitting loop that steps under them overrides it silently.
- **Never drop an element** because it no longer fits. Clamping a logo to a
  minimum and then skipping it below that minimum ships an app with no logo
  and says nothing.
- **Never let the layout engine pick.** Flex/pack/grid starve whatever was
  added last, which is rarely the thing you would have chosen to lose.

Grow the container. If something must give, make it an image rather than
text, and put a test on which one gives.

## Scope instructions at their full width

When an instruction names a category — "the icons", "the type", "the
spacing" — enumerate everything in that category first, then say which ones
are being changed. If part of it is being left alone, say so before the
work, not after. Do not narrow a request to the convenient subset and report
it as done.
