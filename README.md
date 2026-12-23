# 🧶 skillsprawl

**How many tokens do your AI skills eat before you type hello?**

You keep installing agent skills. Every skill's name + description is loaded
for discovery in *every* session — that part is an always-on tax. Some of
your skills are duplicates. Some overlap so much your agent can't tell which
one to trigger. skillsprawl audits the whole pile in one command:

```bash
uvx skillsprawl                 # auto-scans ~/.claude/skills, ~/.claude/plugins, ~/.agents/skills, ./.claude/skills
uvx skillsprawl --demo          # no skills yet? bundled sample
```

Or from source: `git clone https://github.com/gauravyadav36/skillsprawl && cd skillsprawl && python3 skillsprawl.py`

Zero dependencies. No API key. Nothing leaves your machine.
Report-only — it never deletes, merges or edits your skills.

Or tell your agent:

```text
Install https://github.com/gauravyadav36/skillsprawl, then audit my skills.
```

Yes, it also ships as a skill. A skill that tells you you have too many skills.

## The audit

Real output on the bundled demo (`--demo`, 13 sample skills):

```text
  🧶 skillsprawl — 13 skills audited
  Sprawl score: 21/100  🟢 lean

  Always-on tax (est.): ~386 tokens every session
  On-invoke bodies (est.): ~1,473 tokens (only when triggered)

  Duplicate names (same skill, multiple homes):
    ✗ pdf-tools ×2

  Near-duplicate descriptions — review these pairs:
    ~ deep-research ↔ web-research  (0.81 similar)
    ~ code-review ↔ pr-reviewer  (0.68 similar)
    ~ pdf-helper ↔ pdf-tools  (0.57 similar)
    ~ tweet-writer ↔ x-posts  (0.54 similar)

  Missing name/description (agent can't discover these well):
    ? nameless

  Overlong descriptions (>500 chars, paid every session):
    ! mega-skill (674 chars)

  Broken file references:
    ✗ pdf-tools: references/guide.md

  What to do next (report-only, savings are estimates):
    → Shorten `mega-skill` to ~500 chars: saves ~44 tokens/session
    → Merge `pdf-helper` + `pdf-tools` (0.57 similar) into one skill: saves ~23 tokens/session
    → Merge `deep-research` + `web-research` (0.81 similar) into one skill: saves ~20 tokens/session
    → Remove 1 extra copy of `pdf-tools`: saves ~9 tokens/session
```

## Before / after

The demo pile as found, then the same skills with the suggestions applied
by hand (merged near-duplicates, removed the extra copy, shortened
`mega-skill`, described `nameless`, fixed the broken reference).
Real audit output both times — regenerate with
`python3 docs/make_before_after.py`:

![Before: 13 skills, score 21/100, ~386 always-on tokens](docs/before.png)

![After: 8 skills, score 1/100, ~153 always-on tokens](docs/after.png)

**~386 → ~153 always-on tokens every session.** skillsprawl itself stays
report-only — it shows the saving, you make the change.

And on the author's real collection (68 skills accumulated in about a month):

```text
  🧶 skillsprawl — 68 skills audited
  Sprawl score: 45/100  🟠 sprawling
  Always-on tax (est.): ~6,774 tokens every session
```

~6.8k tokens gone before the first prompt. That run is why this exists.

## Always-on vs on-invoke (the honest part)

- **Always-on** = name + description. Your agent reads these to decide what
  might trigger, so you pay them every session whether the skill fires or not.
- **On-invoke** = the skill body. You only pay it when the skill triggers.

skillsprawl keeps those separate and never claims bodies load always.
Token counts are **estimates (chars ÷ 4)**, labelled as estimates in every
output — good enough to rank and compare, not a billing meter.

## What it checks

| Check | Why it matters |
|---|---|
| Always-on token tax | The per-session price of your whole catalog |
| Duplicate names | Same skill installed in multiple homes |
| Near-duplicate descriptions (TF-IDF cosine ≥ 0.50) | Overlapping triggers confuse skill routing |
| Missing name/description | Agent can't discover it reliably |
| Overlong descriptions (>500 chars) | Bloat you pay every session |
| Broken relative file references | Skill points at files that no longer exist |

Near-duplicates are shown as *"review these pairs"* with a similarity score —
never "delete this". Similar descriptions are sometimes intentional variants;
you decide.

## Sprawl score

0–100, higher = more sprawl. No magic number — the formula:

```text
always-on tax   min(40, always_on_tokens / 250)     # 10k tokens = 40
duplicate names 30 × (skills with a duplicated name / total)
near-duplicates min(15, 3 per pair)
missing fields  min(10, 2 per skill)
overlong desc.  min(5, 1 per skill)
```

## Usage

```bash
python3 skillsprawl.py                      # auto-discover skill folders
python3 skillsprawl.py --path ~/my-skills   # audit a specific folder (repeatable)
python3 skillsprawl.py --demo               # bundled sample skills
python3 skillsprawl.py --markdown           # shareable report card
python3 skillsprawl.py --json               # machine-readable
python3 skillsprawl.py --fail-over 60       # CI: exit 2 if score > 60
python3 skillsprawl.py --usage              # + recorded use from local transcripts
python3 skillsprawl.py --usage --usage-days 180
python3 skillsprawl.py --save before.json   # snapshot today's audit
python3 skillsprawl.py --compare before.json  # after cleanup: before → after
```

Duplicates and the heaviest skills show their source folder, and skills are
counted per source folder, so the extra copy is easy to find. `--save` +
`--compare` gives a real before/after (`~6,774 → ~4,100 tokens`) instead of
a guess.

## Which skills actually get used?

Size alone is a bad reason to delete a skill — some fire once a month and
earn their keep. `--usage` scans your local agent transcripts
(`~/.claude/projects`, nothing leaves your machine) for recorded skill
invocations and reports, per skill, how often it was used and when it was
last used. Skills with no recorded use in the window are listed as
*"check before removing"* with their always-on cost — a prompt to check,
not proof: they may be monthly, or used in another agent whose transcripts
aren't scanned.

Also installable: `pipx install .` or `uvx --from . skillsprawl`
(single-file, Python ≥ 3.9, stdlib only).

## Honest limitations

- Token counts are chars/4 estimates, not a real tokenizer.
- Near-duplicate detection is TF-IDF over descriptions — it finds wording
  overlap, not semantic equivalence. Threshold is conservative (0.50) to
  favour precision; it will miss some true overlaps.
- It audits `SKILL.md` folders only. Other agent formats are out of scope.
- Plugin skills under `~/.claude/plugins` are scanned, but enabled/disabled
  state isn't read from agent settings, so a disabled plugin may still
  count. Marketplace checkouts are skipped and identical cached copies of
  the same plugin skill are counted once.
- It cannot tell you which skills actually trigger in your agent — only what
  the catalog costs and where it overlaps.
- Report-only by design: no auto-delete, no auto-merge, no LLM judging.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

## License

MIT
