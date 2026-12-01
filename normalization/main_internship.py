"""Run:  python main_internship.py                      (uses sample_input/internship1.json)
        python main_internship.py some_posting.json"""
import json
import sys
from pathlib import Path

from normalize_internship import normalize_internship
from normalize_resume import make_normalizer

HERE = Path(__file__).parent


def main():
    src = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "sample_input" / "internship1.json"
    posting = json.loads(src.read_text(encoding="utf-8-sig"))

    normalizer = make_normalizer()
    result = normalize_internship(posting, normalizer)

    out = HERE / "output" / f"{src.stem}.normalized.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))
    print(f"\nSaved to {out}\n\nREPORT\n{normalizer.report()}")


if __name__ == "__main__":
    main()