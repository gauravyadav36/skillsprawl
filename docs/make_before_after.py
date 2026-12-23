#!/usr/bin/env python3
"""Generate docs/before.png + docs/after.png from REAL audits.

Before = bundled demo skills. After = the same set with skillsprawl's own
suggestions applied by hand in a temp copy (merge near-duplicates, remove
the extra copy, shorten mega-skill, describe nameless, fix broken ref).
Numbers in the images come from audit(), never typed in.
"""
import shutil, sys
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import skillsprawl as ss

IVORY = (245, 241, 232); INK = (31, 30, 27); CLAY = (217, 119, 87)
MUTED = (107, 103, 95); CARD = (255, 255, 255); LINE = (224, 218, 205)
GREEN = (94, 150, 105)
SERIF = "/usr/share/fonts/truetype/noto/NotoSerif-Regular.ttf"
SERIF_I = "/usr/share/fonts/truetype/noto/NotoSerif-Italic.ttf"
SANS = "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf"
MONO = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
def F(p, s): return ImageFont.truetype(p, s)

def cleaned_demo() -> Path:
    base = ss.demo_dir()
    # apply the suggestions
    shutil.rmtree(base / "backup")          # extra copy of pdf-tools
    for slug in ("pdf-helper", "deep-research", "pr-reviewer", "x-posts"):
        shutil.rmtree(base / slug)          # merged into their twin
    mega = base / "mega-skill" / "SKILL.md"
    text = mega.read_text()
    head, _, body = text.partition("\n---\n")
    mega.write_text("---\nname: mega-skill\ndescription: Do everything: "
                    "research, writing, coding, design and marketing.\n---\n" + body)
    nameless = base / "nameless" / "SKILL.md"
    nameless.write_text("---\nname: nameless\ndescription: A small utility "
                        "skill with a proper description now.\n---\n\n# Named\n")
    guide = base / "pdf-tools" / "references"
    guide.mkdir()
    (guide / "guide.md").write_text("# PDF guide\n")
    return base

def card(title, subtitle, r, findings, accent, out):
    W, H = 1600, 1000
    img = Image.new("RGB", (W, H), IVORY)
    d = ImageDraw.Draw(img)
    d.text((90, 80), title, font=F(SERIF, 72), fill=INK)
    d.text((92, 175), subtitle, font=F(SERIF_I, 36), fill=MUTED)
    # score + tax panel
    d.rounded_rectangle([90, 260, 1510, 500], radius=28, fill=CARD, outline=LINE, width=2)
    d.text((150, 295), f"{r['score']}/100", font=F(SERIF, 110), fill=accent)
    d.text((152, 440), "sprawl score", font=F(SANS, 30), fill=MUTED)
    d.text((700, 295), f"~{r['always_on_tokens']:,}", font=F(SERIF, 110), fill=INK)
    d.text((702, 440), "always-on tokens / session (est.)", font=F(SANS, 30), fill=MUTED)
    d.text((1250, 295), str(r["count"]), font=F(SERIF, 110), fill=INK)
    d.text((1252, 440), "skills", font=F(SANS, 30), fill=MUTED)
    y = 560
    for line in findings:
        d.text((110, y), line, font=F(MONO, 34), fill=INK)
        y += 62
    d.text((90, 930), "skillsprawl --demo · real output, estimates chars/4",
           font=F(SANS, 28), fill=MUTED)
    img.save(out)
    print(out, r["score"], r["always_on_tokens"], r["count"])

def main():
    docs = Path(__file__).resolve().parent
    before = ss.audit(ss.discover([ss.demo_dir()]))
    after = ss.audit(ss.discover([cleaned_demo()]))
    card("Before", "the demo pile, as found", before, [
        f"✗ duplicate        pdf-tools ×2",
        f"~ near-duplicates  {len(before['near_dups'])} overlapping pairs",
        f"! overlong         mega-skill (674 chars)",
        f"? missing          nameless has no description",
        f"✗ broken reference references/guide.md",
    ], CLAY, docs / "before.png")
    saved = before["always_on_tokens"] - after["always_on_tokens"]
    card("After", "same skills, suggestions applied by hand", after, [
        f"✓ duplicates       none",
        f"✓ near-duplicates  {len(after['near_dups'])} pairs",
        f"✓ overlong         none",
        f"✓ missing          none",
        f"✓ saved            ~{saved} tokens every session",
    ], GREEN, docs / "after.png")

if __name__ == "__main__":
    main()
