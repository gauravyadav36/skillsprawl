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
