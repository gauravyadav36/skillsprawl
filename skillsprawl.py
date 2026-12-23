#!/usr/bin/env python3
"""skillsprawl — how many tokens do your AI skills eat before you type hello?

Audits folders of SKILL.md files (Claude Code / agent skills):
  * always-on token tax (name + description, loaded for discovery)
  * on-invoke cost (skill body, loaded only when the skill triggers)
  * duplicate names and near-duplicate descriptions (TF-IDF cosine)
  * missing/overlong descriptions and broken relative file references
  * a 0-100 sprawl score (higher = more sprawl)

Stdlib only. No API key. Nothing leaves your machine. Report-only:
it never deletes, merges or edits your skills.

Token counts are estimates (chars / 4), labelled as such everywhere.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

__version__ = "0.4.0"

DEFAULT_DIRS = [
    Path.home() / ".claude" / "skills",
    Path.home() / ".claude" / "plugins",
    Path.home() / ".agents" / "skills",
    Path.cwd() / ".claude" / "skills",
    Path.cwd() / ".agents" / "skills",
]

NEAR_DUP_THRESHOLD = 0.50   # conservative: precision over recall
OVERLONG_DESCRIPTION = 500  # characters

STOPWORDS = {
    "a", "an", "the", "and", "or", "of", "to", "in", "for", "on", "with",
    "when", "use", "using", "used", "this", "that", "it", "is", "are",
    "be", "by", "as", "at", "from", "into", "your", "you", "skill",
}


def est_tokens(text: str) -> int:
    """Rough token estimate: ceil(chars / 4). An estimate, not a tokenizer."""
    return math.ceil(len(text) / 4) if text else 0


# ---------------------------------------------------------------- parsing

def parse_frontmatter(text: str) -> tuple[dict, str]:
    """Parse the small YAML subset SKILL.md frontmatter actually uses.

    Handles `key: value`, quoted values, and folded/literal block scalars
    (`>` / `|`) for long descriptions. Returns (fields, body).
    """
    if not text.startswith("---"):
        return {}, text
    end = text.find("\n---", 3)
    if end == -1:
        return {}, text
    raw = text[3:end]
    body = text[end + 4:].lstrip("\n")
    fields: dict[str, str] = {}
    lines = raw.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        i += 1
        m = re.match(r"^([A-Za-z0-9_-]+):\s*(.*)$", line)
        if not m:
            continue
        key, value = m.group(1).lower(), m.group(2).strip()
        if value in (">", "|", ">-", "|-"):
            block = []
            while i < len(lines) and (lines[i].startswith((" ", "\t")) or not lines[i].strip()):
                block.append(lines[i].strip())
                i += 1
            value = " ".join(b for b in block if b)
        else:
            # Plain or quoted scalar continued on indented lines (YAML folds
            # them into one value). Without this, a wrapped description is
            # truncated to its first line and the token tax is undercounted.
            parts = [value]
            while i < len(lines) and lines[i][:1] in (" ", "\t") and lines[i].strip():
                parts.append(lines[i].strip())
                i += 1
            value = " ".join(p for p in parts if p)
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1].strip()
        fields[key] = value
    return fields, body


class Skill:
    def __init__(self, path: Path):
        self.path = path
        self.dir = path.parent
        text = path.read_text(encoding="utf-8", errors="replace")
        fields, body = parse_frontmatter(text)
        self.name = fields.get("name", "").strip()
        self.description = fields.get("description", "").strip()
        self.body = body
        self.display_name = self.name or self.dir.name
        self.always_on_tokens = est_tokens(self.name + " " + self.description)
        self.body_tokens = est_tokens(body)

    def broken_refs(self) -> list[str]:
        """Relative markdown link/image targets that don't exist on disk.

        Fenced code blocks and inline code spans are stripped first:
        example links shown as code are documentation, not references.
        """
        body = re.sub(r"```.*?```|~~~.*?~~~", "", self.body, flags=re.S)
        body = re.sub(r"`[^`\n]*`", "", body)
        broken = []
        for target in re.findall(r"!?\[[^\]]*\]\(([^)\s]+)\)", body):
            if re.match(r"^(https?://|mailto:|#|data:)", target):
                continue
            target = target.split("#")[0]
            if target and not (self.dir / target).exists():
                broken.append(target)
        return broken


def discover(paths: list[Path]) -> list[Skill]:
    seen: set[Path] = set()
    plugin_copies: set[tuple[str, str]] = set()
    skills = []
    for base in paths:
        if not base.is_dir():
            continue
        for skill_md in sorted(base.rglob("SKILL.md")):
            resolved = skill_md.resolve()
            if resolved in seen:
                continue
            seen.add(resolved)
            # Plugin installs live under ~/.claude/plugins, but that tree
            # also holds marketplace checkouts (not installed) and cached
            # older versions of the same plugin. Skip marketplace copies,
            # and count identical name+description plugin copies once.
            parts = skill_md.parts
            in_plugins = ".claude" in parts and "plugins" in parts
            if in_plugins and "marketplaces" in parts:
                continue
            skill = Skill(skill_md)
            if in_plugins and skill.name:
                key = (skill.name.lower(), skill.description)
                if key in plugin_copies:
                    continue
                plugin_copies.add(key)
            skills.append(skill)
    return skills


# ---------------------------------------------------------------- analysis

def _terms(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9]+", text.lower())
            if t not in STOPWORDS and len(t) > 2]


def near_duplicates(skills: list[Skill], threshold: float = NEAR_DUP_THRESHOLD):
    """TF-IDF cosine over name+description. Returns [(a, b, similarity)]."""
    docs = [_terms(s.name + " " + s.description) for s in skills]
    n = len(docs)
    if n < 2:
        return []
    df = Counter()
    for doc in docs:
        df.update(set(doc))
    vectors = []
    for doc in docs:
        tf = Counter(doc)
        vec = {t: (1 + math.log(c)) * math.log(1 + n / df[t]) for t, c in tf.items()}
        norm = math.sqrt(sum(v * v for v in vec.values())) or 1.0
        vectors.append({t: v / norm for t, v in vec.items()})
    pairs = []
    for i in range(n):
        for j in range(i + 1, n):
            small, big = (vectors[i], vectors[j]) if len(vectors[i]) < len(vectors[j]) \
                else (vectors[j], vectors[i])
            sim = sum(v * big.get(t, 0.0) for t, v in small.items())
            if sim >= threshold:
                pairs.append((skills[i], skills[j], round(sim, 2)))
    return sorted(pairs, key=lambda p: -p[2])


def sprawl_score(skills, dup_names, near_dups, missing, overlong) -> int:
    """0-100, higher = more sprawl. Formula (also in README):
      always-on tax : min(40, always_on_tokens / 250)   (10k tokens = 40)
      duplicate names: 30 * (skills with a duplicated name / total)
      near-duplicates: min(15, 3 per pair)
      missing fields : min(10, 2 per skill)
      overlong desc. : min(5, 1 per skill)
    """
    if not skills:
        return 0
    always_on = sum(s.always_on_tokens for s in skills)
    dup_skills = sum(len(v) for v in dup_names.values())
    score = (
        min(40, always_on / 250)
        + 30 * (dup_skills / len(skills))
        + min(15, 3 * len(near_dups))
        + min(10, 2 * len(missing))
        + min(5, len(overlong))
    )
    return min(100, round(score))


def grade(score: int) -> str:
    return ("🟢 lean" if score < 25 else "🟡 growing" if score < 45
            else "🟠 sprawling" if score < 65 else "🔴 hoarding")


def suggestions(dup_names, near, overlong) -> list[dict]:
    """Report-only next steps with estimated always-on savings.

    Savings are per-action estimates and can overlap (a skill can be both
    a duplicate and overlong), so they are never summed into one promise.
    Nothing here edits or deletes anything.
    """
    out = []
    for name, group in sorted(dup_names.items()):
        extras = sorted(group, key=lambda s: -s.always_on_tokens)[1:]
        saves = sum(s.always_on_tokens for s in extras)
        out.append({
            "action": f"Remove {len(extras)} extra cop{'y' if len(extras) == 1 else 'ies'} of `{name}`",
            "skill": name, "saves_tokens_est": saves})
    seen_pairs = set()
    for a, b, sim in near:
        lighter = min((a, b), key=lambda s: s.always_on_tokens)
        if lighter.display_name in seen_pairs:
            continue
        seen_pairs.add(lighter.display_name)
        out.append({
            "action": f"Merge `{a.display_name}` + `{b.display_name}` "
                      f"({sim:.2f} similar) into one skill",
            "skill": lighter.display_name,
            "saves_tokens_est": lighter.always_on_tokens})
    for s in overlong:
        saves = est_tokens(s.description[OVERLONG_DESCRIPTION:])
        out.append({
            "action": f"Shorten `{s.display_name}` to ~{OVERLONG_DESCRIPTION} chars",
            "skill": s.display_name, "saves_tokens_est": saves})
    return sorted(out, key=lambda x: -x["saves_tokens_est"])


# ---------------------------------------------------------------- usage

def _usage_names(obj, found: list[str]) -> None:
    """Collect skill names from one transcript record, recursively.

    Claude Code transcripts record skill use as `attributionSkill` on
    messages and as Skill tool calls (`{"name": "Skill", "input":
    {"skill": ...}}`). Slash-command invocations appear as
    `<command-name>/name</command-name>` in user text.
    """
    if isinstance(obj, dict):
        attr = obj.get("attributionSkill")
        if isinstance(attr, str) and attr:
            found.append(attr)
        if obj.get("name") == "Skill" and isinstance(obj.get("input"), dict):
            skill = obj["input"].get("skill")
            if isinstance(skill, str) and skill:
                found.append(skill)
        for value in obj.values():
            _usage_names(value, found)
    elif isinstance(obj, list):
        for value in obj:
            _usage_names(value, found)
    elif isinstance(obj, str):
        found.extend(re.findall(r"<command-name>/([\w:-]+)</command-name>", obj))


def scan_usage(dirs: list[Path], days: int = 90) -> dict:
    """Count recorded skill invocations in local agent transcripts.

    Returns {skill_name_lower: {"count": n, "last": "YYYY-MM-DD"}} for
    invocations inside the window. Local files only; nothing is sent
    anywhere. A skill with no record may still be a once-a-month
    lifesaver, or used in another agent — absence is a prompt to check,
    not proof it is safe to delete.
    """
    import datetime
    cutoff = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=days)
    usage: dict[str, dict] = {}
    for base in dirs:
        if not base.is_dir():
            continue
        for path in base.rglob("*.jsonl"):
            try:
                lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                continue
            for line in lines:
                if "kill" not in line and "command-name" not in line:
                    continue
                try:
                    record = json.loads(line)
                except (ValueError, TypeError):
                    continue
                when = None
                stamp = record.get("timestamp") if isinstance(record, dict) else None
                if isinstance(stamp, str):
                    try:
                        when = datetime.datetime.fromisoformat(
                            stamp.replace("Z", "+00:00"))
                    except ValueError:
                        when = None
                if when is not None and when < cutoff:
                    continue
                found: list[str] = []
                _usage_names(record, found)
                for name in found:
                    key = name.split(":")[-1].lower()
                    entry = usage.setdefault(key, {"count": 0, "last": None})
                    entry["count"] += 1
                    day = when.date().isoformat() if when else None
                    if day and (entry["last"] is None or day > entry["last"]):
                        entry["last"] = day
    return usage


def audit(skills: list[Skill], usage: dict | None = None) -> dict:
    by_name: dict[str, list[Skill]] = defaultdict(list)
    for s in skills:
        if s.name:
            by_name[s.name.lower()].append(s)
    dup_names = {k: v for k, v in by_name.items() if len(v) > 1}
    near = near_duplicates(skills)
    missing = [s for s in skills if not s.name or not s.description]
    overlong = [s for s in skills if len(s.description) > OVERLONG_DESCRIPTION]
    broken = {s.display_name: s.broken_refs() for s in skills}
    broken = {k: v for k, v in broken.items() if v}
    score = sprawl_score(skills, dup_names, near, missing, overlong)
    never_used = []
    if usage is not None:
        never_used = [s for s in skills
                      if s.name and s.name.lower() not in usage]
    sugg = suggestions(dup_names, near, overlong)
    for s in sorted(never_used, key=lambda x: -x.always_on_tokens):
        sugg.append({
            "action": f"Check `{s.display_name}` — no recorded use in the "
                      f"usage window (may be monthly, or used elsewhere)",
            "skill": s.display_name, "saves_tokens_est": s.always_on_tokens})
    sugg.sort(key=lambda x: -x["saves_tokens_est"])
    return {
        "suggestions": sugg,
        "usage": usage,
        "never_used": never_used,
        "skills": skills,
        "count": len(skills),
        "always_on_tokens": sum(s.always_on_tokens for s in skills),
        "body_tokens": sum(s.body_tokens for s in skills),
        "dup_names": dup_names,
        "near_dups": near,
        "missing": missing,
        "overlong": overlong,
        "broken": broken,
        "score": score,
        "grade": grade(score),
        "heaviest": sorted(skills, key=lambda s: -s.always_on_tokens)[:10],
    }


# ---------------------------------------------------------------- output

def render_terminal(r: dict) -> str:
    lines = [
        "",
        f"  🧶 skillsprawl — {r['count']} skills audited",
        f"  Sprawl score: {r['score']}/100  {r['grade']}",
        "",
        f"  Always-on tax (est.): ~{r['always_on_tokens']:,} tokens every session",
        f"  On-invoke bodies (est.): ~{r['body_tokens']:,} tokens (only when triggered)",
        "",
    ]
    sources = Counter(str(s.dir.parent) for s in r["skills"])
    if len(sources) > 1:
        lines.append("  Skills by source folder:")
        for folder, n in sources.most_common():
            lines.append(f"    {n:>3}  {folder}")
        lines.append("")
    if r["dup_names"]:
        lines.append("  Duplicate names (same skill, multiple homes):")
        for name, group in sorted(r["dup_names"].items()):
            lines.append(f"    ✗ {name} ×{len(group)}")
            for s in group:
                lines.append(f"        {s.dir}")
        lines.append("")
    if r["near_dups"]:
        lines.append("  Near-duplicate descriptions — review these pairs:")
        for a, b, sim in r["near_dups"][:10]:
            lines.append(f"    ~ {a.display_name} ↔ {b.display_name}  ({sim:.2f} similar)")
        lines.append("")
    if r["missing"]:
        lines.append("  Missing name/description (agent can't discover these well):")
        for s in r["missing"]:
            lines.append(f"    ? {s.display_name}")
        lines.append("")
    if r["overlong"]:
        lines.append(f"  Overlong descriptions (>{OVERLONG_DESCRIPTION} chars, paid every session):")
        for s in r["overlong"]:
            lines.append(f"    ! {s.display_name} ({len(s.description)} chars)")
        lines.append("")
    if r["broken"]:
        lines.append("  Broken file references:")
        for name, refs in sorted(r["broken"].items()):
            lines.append(f"    ✗ {name}: {', '.join(refs)}")
        lines.append("")
    if r.get("usage") is not None:
        used = [s for s in r["skills"]
                if s.name and s.name.lower() in r["usage"]]
        lines.append(f"  Usage (local transcripts): {len(used)}/{r['count']} "
                     f"skills recorded as used")
        for s in sorted(used, key=lambda x: r["usage"][x.name.lower()]["count"])[:5]:
            u = r["usage"][s.name.lower()]
            lines.append(f"    · {s.display_name}: {u['count']}×"
                         + (f", last {u['last']}" if u["last"] else ""))
        if r["never_used"]:
            tax = sum(s.always_on_tokens for s in r["never_used"])
            lines.append(f"    ? {len(r['never_used'])} with no recorded use "
                         f"(~{tax} tokens/session) — check before removing; "
                         f"some skills fire once a month")
        lines.append("")
    if r["suggestions"]:
        lines.append("  What to do next (report-only, savings are estimates):")
        for sug in r["suggestions"][:8]:
            lines.append(f"    → {sug['action']}: saves ~{sug['saves_tokens_est']} tokens/session")
        lines.append("")
    lines.append("  Heaviest always-on descriptions (est. tokens):")
    for s in r["heaviest"][:5]:
        lines.append(f"    {s.always_on_tokens:>5}  {s.display_name}  ({s.dir})")
    lines += ["", "  Token counts are estimates (chars/4). Report-only — nothing was changed.", ""]
    return "\n".join(lines)


def render_markdown(r: dict) -> str:
    lines = [
        "## 🧶 skillsprawl report",
        "",
        f"**Sprawl score: {r['score']}/100** {r['grade']} · {r['count']} skills · "
        f"always-on tax **~{r['always_on_tokens']:,} tokens/session** (est.)",
        "",
    ]
    if r["dup_names"]:
        lines.append("**Duplicate names:** " +
                     ", ".join(f"`{k}` ×{len(v)}" for k, v in sorted(r["dup_names"].items())))
    if r["near_dups"]:
        lines.append("")
        lines.append("**Near-duplicate pairs to review:**")
        for a, b, sim in r["near_dups"][:10]:
            lines.append(f"- `{a.display_name}` ↔ `{b.display_name}` ({sim:.2f})")
    if r["missing"]:
        lines.append("")
        lines.append("**Missing name/description:** " +
                     ", ".join(f"`{s.display_name}`" for s in r["missing"]))
    if r["suggestions"]:
        lines.append("")
        lines.append("**What to do next (report-only):**")
        for sug in r["suggestions"][:8]:
            lines.append(f"- {sug['action']}: saves ~{sug['saves_tokens_est']} tokens/session (est.)")
    lines += ["", "_Generated by [skillsprawl](https://github.com/gauravyadav36/skillsprawl) — token counts are estimates (chars/4)._"]
    return "\n".join(lines)


def render_json(r: dict) -> str:
    return json.dumps({
        "score": r["score"], "grade": r["grade"], "skill_count": r["count"],
        "always_on_tokens_est": r["always_on_tokens"],
        "body_tokens_est": r["body_tokens"],
        "duplicate_names": {k: len(v) for k, v in r["dup_names"].items()},
        "near_duplicates": [
            {"a": a.display_name, "b": b.display_name, "similarity": sim}
            for a, b, sim in r["near_dups"]],
        "missing_fields": [s.display_name for s in r["missing"]],
        "overlong_descriptions": [s.display_name for s in r["overlong"]],
        "broken_refs": r["broken"],
        "heaviest": [{"name": s.display_name, "always_on_tokens_est": s.always_on_tokens}
                     for s in r["heaviest"]],
        "suggestions": r["suggestions"],
        "skills": [{"name": s.display_name, "source": str(s.dir),
                    "always_on_tokens_est": s.always_on_tokens}
                   for s in r["skills"]],
        "usage": r.get("usage"),
        "never_used": [s.display_name for s in r.get("never_used", [])],
    }, indent=2)


def render_compare(old: dict, r: dict) -> str:
    """Before/after delta against a saved JSON report (--save)."""
    def delta(a, b):
        return f"{a:,} → {b:,} ({b - a:+,})"
    old_names = {s["name"] for s in old.get("skills", [])}
    new_names = {s.display_name for s in r["skills"]}
    lines = [
        "",
        "  Before → after (vs saved report):",
        f"    always-on tax  ~{delta(old.get('always_on_tokens_est', 0), r['always_on_tokens'])} tokens/session",
        f"    sprawl score   {delta(old.get('score', 0), r['score'])}/100",
        f"    skills         {delta(old.get('skill_count', 0), r['count'])}",
    ]
    removed = sorted(old_names - new_names)
    added = sorted(new_names - old_names)
    if removed:
        lines.append(f"    removed: {', '.join(removed)}")
    if added:
        lines.append(f"    added:   {', '.join(added)}")
    lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------- demo data

DEMO_SKILLS = {
    "pdf-tools": ("Extract text, merge, split and convert PDF files. Use for any PDF document task.",
                  "# PDF tools\n\nSee [the guide](references/guide.md) for details.\n"),
    "pdf-helper": ("Extract text from PDF files, merge PDFs, split PDFs and convert PDF documents.",
                   "# PDF helper\n\nAnother way to do PDF things.\n"),
    "web-research": ("Research any topic on the web and summarize sources with citations.",
                     "# Web research\n"),
    "deep-research": ("Research any topic deeply on the web and summarize sources with citations.",
                      "# Deep research\n"),
    "code-review": ("Review code changes for bugs, security issues and style problems.",
                    "# Code review\n"),
    "pr-reviewer": ("Review pull request code for bugs, security problems and style issues.",
                    "# PR reviewer\n"),
    "tweet-writer": ("Write viral tweets and threads for X with strong hooks.",
                     "# Tweet writer\n"),
    "x-posts": ("Write tweets and threads for X that go viral with good hooks.",
                "# X posts\n"),
    "mega-skill": ("Do everything: " + "research writing coding design marketing finance legal " * 12,
                   "# Mega skill\n\n" + "Instructions. " * 400 + "\n"),
    "nameless": ("", "# I forgot my frontmatter description\n"),
    "spreadsheet": ("Create and edit spreadsheets, formulas, charts and CSV data.",
                    "# Spreadsheet\n"),
    "image-gen": ("Generate and edit images, illustrations and icons from text prompts.",
                  "# Image gen\n"),
}


def demo_dir() -> Path:
    base = Path(tempfile.mkdtemp(prefix="skillsprawl-demo-"))
    for slug, (desc, body) in DEMO_SKILLS.items():
        d = base / slug
        d.mkdir()
        front = f"---\nname: {slug}\ndescription: {desc}\n---\n" if desc else f"---\nname: {slug}\n---\n"
        (d / "SKILL.md").write_text(front + "\n" + body, encoding="utf-8")
    # a duplicate name in a second home
    dup = base / "backup" / "pdf-tools"
    dup.mkdir(parents=True)
    (dup / "SKILL.md").write_text(
        "---\nname: pdf-tools\ndescription: Old copy of the PDF skill.\n---\n\n# Old\n",
        encoding="utf-8")
    return base


# ---------------------------------------------------------------- main

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        prog="skillsprawl",
        description="How many tokens do your AI skills eat before you type hello?")
    ap.add_argument("--path", action="append", default=[],
                    help="folder of SKILL.md files to audit (repeatable). "
                         "Default: ~/.claude/skills, ~/.claude/plugins, ~/.agents/skills, ./.claude/skills, ./.agents/skills")
    ap.add_argument("--demo", action="store_true", help="audit bundled sample skills")
    ap.add_argument("--markdown", action="store_true", help="shareable markdown card")
    ap.add_argument("--json", action="store_true", help="machine-readable JSON")
    ap.add_argument("--fail-over", type=int, metavar="N",
                    help="exit 2 if sprawl score exceeds N (for CI)")
    ap.add_argument("--usage", action="store_true",
                    help="also scan local agent transcripts "
                         "(~/.claude/projects) for recorded skill use")
    ap.add_argument("--usage-days", type=int, default=90, metavar="N",
                    help="usage window in days (default 90)")
    ap.add_argument("--usage-path", action="append", default=[],
                    help="transcript folder to scan for usage (repeatable)")
    ap.add_argument("--save", metavar="FILE",
                    help="save this audit as a JSON report for later --compare")
    ap.add_argument("--compare", metavar="FILE",
                    help="compare against a saved JSON report (before → after)")
    ap.add_argument("--version", action="version", version=f"skillsprawl {__version__}")
    args = ap.parse_args(argv)

    if args.demo:
        paths = [demo_dir()]
    elif args.path:
        paths = [Path(p).expanduser() for p in args.path]
    else:
        paths = DEFAULT_DIRS

    skills = discover(paths)
    if not skills:
        print("No SKILL.md files found in:", file=sys.stderr)
        for p in paths:
            print(f"  {p}", file=sys.stderr)
        print("Try:  python3 skillsprawl.py --demo", file=sys.stderr)
        print("  or: python3 skillsprawl.py --path ~/my-skills", file=sys.stderr)
        return 1

    usage = None
    if args.usage or args.usage_path:
        usage_dirs = [Path(p).expanduser() for p in args.usage_path] or \
            [Path.home() / ".claude" / "projects"]
        usage = scan_usage(usage_dirs, days=args.usage_days)
    result = audit(skills, usage=usage)
    if args.save:
        Path(args.save).expanduser().write_text(
            render_json(result) + "\n", encoding="utf-8")
        print(f"Saved report to {args.save}", file=sys.stderr)
    if args.compare:
        try:
            old = json.loads(Path(args.compare).expanduser()
                             .read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            print(f"Cannot read saved report {args.compare}: {exc}",
                  file=sys.stderr)
            return 1
        print(render_compare(old, result))
    if args.json:
        print(render_json(result))
    elif args.markdown:
        print(render_markdown(result))
    else:
        print(render_terminal(result))

    if args.fail_over is not None and result["score"] > args.fail_over:
        print(f"Sprawl score {result['score']} exceeds --fail-over {args.fail_over}",
              file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
