import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import skillsprawl as ss


def make_skill(base: Path, slug: str, name: str, description: str, body: str = "# Hi\n"):
    d = base / slug
    d.mkdir(parents=True)
    front = f"---\nname: {name}\ndescription: {description}\n---\n" if description \
        else f"---\nname: {name}\n---\n"
    (d / "SKILL.md").write_text(front + "\n" + body, encoding="utf-8")
    return d


class FrontmatterTests(unittest.TestCase):
    def test_basic_and_quoted(self):
        fields, body = ss.parse_frontmatter(
            '---\nname: demo\ndescription: "Does things"\n---\n\n# Body\n')
        self.assertEqual(fields["name"], "demo")
        self.assertEqual(fields["description"], "Does things")
        self.assertIn("# Body", body)

    def test_folded_block_scalar(self):
        fields, _ = ss.parse_frontmatter(
            "---\nname: demo\ndescription: >\n  Long description\n  over two lines\n---\nBody\n")
        self.assertEqual(fields["description"], "Long description over two lines")

    def test_plain_scalar_continuation_lines(self):
        # Wrapped plain description: indented lines fold into the value,
        # otherwise the always-on token tax is undercounted.
        fields, _ = ss.parse_frontmatter(
            "---\nname: demo\ndescription: Extract text from PDF files\n"
            "  and merge, split or convert documents\n  when asked.\n"
            "version: 1\n---\nBody\n")
        self.assertEqual(
            fields["description"],
            "Extract text from PDF files and merge, split or convert "
            "documents when asked.")
        self.assertEqual(fields["version"], "1")

    def test_quoted_scalar_continuation_lines(self):
        fields, _ = ss.parse_frontmatter(
            '---\nname: demo\ndescription: "Extract text\n  from PDF files"\n---\nBody\n')
        self.assertEqual(fields["description"], "Extract text from PDF files")

    def test_no_frontmatter(self):
        fields, body = ss.parse_frontmatter("# Just a heading\n")
        self.assertEqual(fields, {})
        self.assertIn("heading", body)


class AuditTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_duplicate_names_and_missing(self):
        make_skill(self.base, "a", "pdf", "Extract text from PDF files.")
        make_skill(self.base, "b", "pdf", "Old copy.")
        make_skill(self.base, "c", "nodesc", "")
        result = ss.audit(ss.discover([self.base]))
        self.assertEqual(result["count"], 3)
        self.assertEqual(len(result["dup_names"]["pdf"]), 2)
        self.assertEqual([s.display_name for s in result["missing"]], ["nodesc"])

    def test_near_duplicates_detected_unrelated_not(self):
        make_skill(self.base, "a", "pdf-tools",
                   "Extract text, merge, split and convert PDF files and documents.")
        make_skill(self.base, "b", "pdf-helper",
                   "Extract text from PDF files, merge PDFs, split and convert documents.")
        make_skill(self.base, "c", "cooking",
                   "Plan weekly meals, shopping lists and vegetarian recipes.")
        pairs = ss.near_duplicates(ss.discover([self.base]))
        names = {frozenset((a.display_name, b.display_name)) for a, b, _ in pairs}
        self.assertIn(frozenset(("pdf-tools", "pdf-helper")), names)
        self.assertNotIn(frozenset(("pdf-tools", "cooking")), names)

    def test_broken_refs(self):
        make_skill(self.base, "a", "demo", "Demo skill.",
                   "# Demo\n[guide](references/guide.md) [ok](https://example.com)\n")
        skills = ss.discover([self.base])
        self.assertEqual(skills[0].broken_refs(), ["references/guide.md"])

    def test_score_bounds_and_formula_direction(self):
        make_skill(self.base, "a", "one", "A lean skill.")
        lean = ss.audit(ss.discover([self.base]))
        self.assertGreaterEqual(lean["score"], 0)
        self.assertLessEqual(lean["score"], 100)
        # Adding duplicates + bloat must not lower the sprawl score.
        make_skill(self.base, "b", "one", "x" * 900)
        sprawled = ss.audit(ss.discover([self.base]))
        self.assertGreater(sprawled["score"], lean["score"])

    def test_always_on_excludes_body(self):
        make_skill(self.base, "a", "one", "Short.", body="word " * 4000)
        skill = ss.discover([self.base])[0]
        self.assertLess(skill.always_on_tokens, 20)
        self.assertGreater(skill.body_tokens, 1000)


class BrokenRefTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_code_examples_are_not_refs(self):
        body = ("# Hi\n\nExample: `[guide](examples/missing.md)`\n\n"
                "```markdown\n[also example](nope.md)\n```\n\n"
                "Real: [gone](references/gone.md)\n")
        make_skill(self.base, "a", "one", "Does things.", body=body)
        skill = ss.discover([self.base])[0]
        self.assertEqual(skill.broken_refs(), ["references/gone.md"])


class PluginDiscoveryTests(unittest.TestCase):
    def test_plugin_cache_deduped_marketplace_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            plugins = base / ".claude" / "plugins"
            make_skill(plugins / "cache" / "mkt" / "plug" / "1.0" / "skills",
                       "s", "plug-skill", "Does plugin things.")
            make_skill(plugins / "cache" / "mkt" / "plug" / "0.9" / "skills",
                       "s", "plug-skill", "Does plugin things.")
            make_skill(plugins / "marketplaces" / "mkt" / "plug" / "skills",
                       "s", "plug-skill", "Does plugin things.")
            skills = ss.discover([plugins])
            self.assertEqual([s.name for s in skills], ["plug-skill"])


class SuggestionTests(unittest.TestCase):
    def test_suggestions_with_savings(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            make_skill(base, "a", "pdf", "Extract text from PDF files and documents.")
            make_skill(base, "b", "pdf", "Old copy of the PDF skill here.")
            make_skill(base, "c", "mega", "x" * 900)
            result = ss.audit(ss.discover([base]))
            actions = [s["action"] for s in result["suggestions"]]
            self.assertTrue(any("extra copy" in a for a in actions))
            self.assertTrue(any("Shorten `mega`" in a for a in actions))
            self.assertTrue(all(s["saves_tokens_est"] > 0
                                for s in result["suggestions"]))
            self.assertIn("What to do next", ss.render_terminal(result))
            data = json.loads(ss.render_json(result))
            self.assertEqual(len(data["suggestions"]),
                             len(result["suggestions"]))


class UsageTests(unittest.TestCase):
    def test_scan_usage_and_never_used(self):
        import datetime
        now = datetime.datetime.now(datetime.timezone.utc)
        recent = now.isoformat().replace("+00:00", "Z")
        old = (now - datetime.timedelta(days=200)).isoformat().replace("+00:00", "Z")
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            make_skill(base / "skills", "a", "pdf-tools", "Extract PDF text.")
            make_skill(base / "skills", "b", "rare-skill", "Fires once a month.")
            make_skill(base / "skills", "c", "dead-skill", "Never used at all.")
            proj = base / "projects" / "p1"
            proj.mkdir(parents=True)
            records = [
                {"timestamp": recent, "attributionSkill": "pdf-tools"},
                {"timestamp": recent, "message": {"content": [
                    {"type": "tool_use", "name": "Skill",
                     "input": {"skill": "pdf-tools"}}]}},
                {"timestamp": old, "attributionSkill": "rare-skill"},
                {"timestamp": recent, "message": {"content":
                    "<command-name>/rare-skill</command-name>"}},
            ]
            (proj / "s.jsonl").write_text(
                "\n".join(json.dumps(r) for r in records), encoding="utf-8")
            usage = ss.scan_usage([base / "projects"], days=90)
            self.assertEqual(usage["pdf-tools"]["count"], 2)
            self.assertEqual(usage["rare-skill"]["count"], 1)  # old one excluded
            result = ss.audit(ss.discover([base / "skills"]), usage=usage)
            self.assertEqual([s.display_name for s in result["never_used"]],
                             ["dead-skill"])
            self.assertIn("no recorded use", ss.render_terminal(result))


class CompareTests(unittest.TestCase):
    def test_save_compare_and_sources(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            make_skill(base / "home1", "a", "pdf", "Extract PDF text.")
            make_skill(base / "home2", "b", "pdf", "Old copy.")
            report = base / "before.json"
            self.assertEqual(ss.main(
                ["--path", str(base), "--save", str(report)]), 0)
            data = json.loads(report.read_text())
            self.assertEqual(len(data["skills"]), 2)
            self.assertTrue(all("source" in s for s in data["skills"]))
            # remove the duplicate, compare
            import shutil
            shutil.rmtree(base / "home2")
            result = ss.audit(ss.discover([base]))
            out = ss.render_compare(data, result)
            self.assertIn("Before → after", out)
            self.assertIn("skills         2 → 1 (-1)", out)
            self.assertEqual(ss.main(
                ["--path", str(base), "--compare", str(report)]), 0)


class CliTests(unittest.TestCase):
    def test_demo_runs_and_json_parses(self):
        self.assertEqual(ss.main(["--demo"]), 0)
        result = ss.audit(ss.discover([ss.demo_dir()]))
        data = json.loads(ss.render_json(result))
        self.assertEqual(data["skill_count"], 13)
        self.assertIn("pdf-tools", data["duplicate_names"])

    def test_fail_over_exit_code(self):
        self.assertEqual(ss.main(["--demo", "--fail-over", "0"]), 2)
        self.assertEqual(ss.main(["--demo", "--fail-over", "100"]), 0)

    def test_no_skills_found(self):
        with tempfile.TemporaryDirectory() as empty:
            self.assertEqual(ss.main(["--path", empty]), 1)


if __name__ == "__main__":
    unittest.main()
