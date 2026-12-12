"""Check that every quoted sentence and every number in the literature notes occurs in the saved full text.

    python code/analysis/verify_notes.py [key ...]

A quote passes if its words (case and spacing ignored, curly quotes and dashes normalised)
occur in literature/sources/<key>.txt or <key>-<version>.txt. A number passes if it occurs in the text. Notes marked
[abstract only] or without a saved text are listed for a web check. Writes
literature/verification-auto.csv.
"""
import csv
from pathlib import Path
import re
import sys
import unicodedata

STUDY = Path(__file__).resolve().parents[2]
NOTES = STUDY / "literature" / "notes"
SOURCES = STUDY / "literature" / "sources"


def norm(text):
    text = unicodedata.normalize("NFKC", text)
    for a, b in (("“", '"'), ("”", '"'), ("‘", "'"), ("’", "'"), ("–", "-"), ("—", "-"), ("ﬁ", "fi"), ("ﬂ", "fl")):
        text = text.replace(a, b)
    text = re.sub(r"-\s*\n\s*", "", text)          # words split across lines
    return re.sub(r"\s+", " ", text).lower().strip()


def main():
    keys = sys.argv[1:] or sorted(p.stem for p in NOTES.glob("*.md"))
    rows = []
    for key in keys:
        note = (NOTES / f"{key}.md").read_text(encoding="utf-8")
        sources = [p for p in (SOURCES / f"{key}.txt", *sorted(SOURCES.glob(f"{key}-*.txt"))) if p.exists()]
        if "[abstract only]" in note or not sources:
            rows.append({"key": key, "kind": "note", "item": "", "found": "web-check"})
            continue
        # a key may have several saved versions (e.g. arXiv and published); a match in any counts
        text = " ".join(norm(s.read_text(encoding="utf-8", errors="replace")) for s in sources)
        quotes_part = note.split("- Quotes:")[1].split("- What it means")[0] if "- Quotes:" in note else ""
        for quote in re.findall(r"[“\"]([^”\"]{12,})[”\"]", quotes_part):
            q = norm(quote).rstrip(".")
            found = q in text or q.replace("...", "") in text
            if not found and "..." in q:                     # elided quote: every part must occur
                found = all(part.strip() in text for part in q.split("...") if part.strip())
            rows.append({"key": key, "kind": "quote", "item": quote[:160], "found": "yes" if found else "NO"})
        numbers_part = note.split("- Main numbers:")[1].split("- Quotes:")[0] if "- Main numbers:" in note else ""
        for number in sorted(set(re.findall(r"(?<![\w.])\d+(?:\.\d+)?(?![\w])", numbers_part))):
            if len(number.replace(".", "")) < 2:
                continue
            rows.append({"key": key, "kind": "number", "item": number,
                         "found": "yes" if re.search(rf"(?<![\d.]){re.escape(number)}(?![\d])", text) else "NO"})
    out = STUDY / "literature" / "verification-auto.csv"
    with out.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=("key", "kind", "item", "found"))
        writer.writeheader()
        writer.writerows(rows)
    for kind in ("quote", "number"):
        part = [r for r in rows if r["kind"] == kind]
        print(f"{kind}: {sum(r['found'] == 'yes' for r in part)} of {len(part)} found")
    for r in rows:
        if r["found"] != "yes":
            print(f"  {r['found']:9} {r['key']:22} {r['kind']:6} {r['item'][:110]}")


if __name__ == "__main__":
    main()
