---
name: skillsprawl
description: Audit installed AI agent skills for sprawl — always-on token tax, duplicate names, near-duplicate descriptions, missing/overlong descriptions. Use when the user asks how many tokens their skills cost, whether skills overlap, or to clean up their skill collection.
---

# skillsprawl

Yes, this is a skill that tells you you have too many skills.

Run the auditor (stdlib Python, no API key, report-only — never deletes anything):

```bash
python3 skillsprawl.py            # auto-scan ~/.claude/skills, ~/.claude/plugins, ~/.agents/skills, ./.claude/skills
python3 skillsprawl.py --path ~/my-skills
python3 skillsprawl.py --demo     # bundled sample
```

Report back: sprawl score, always-on token tax (label it an estimate),
duplicate names, and near-duplicate pairs to review. Never delete or merge
skills without the user explicitly choosing which ones.
