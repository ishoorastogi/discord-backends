"""Run:  python main.py resume [file]        (default: sample_input/backend1.json)
        python main.py internship [file]    (default: sample_input/internship1.json)"""
import json
import sys
from pathlib import Path

from normalize_internship import normalize_internship
from normalize_resume import get_normalizer, normalize_resume

HERE = Path(__file__).parent
KINDS = {                       # kind -> (function to run, default sample file)
    "resume": (normalize_resume, "backend1.json"),
    "internship": (normalize_internship, "internship1.json"),
}


def main():
    kind = sys.argv[1] if len(sys.argv) > 1 else "resume"
    if kind not in KINDS:
        raise SystemExit("First argument must be 'resume' or 'internship'.")
    normalize, default_file = KINDS[kind]
    src = Path(sys.argv[2]) if len(sys.argv) > 2 else HERE / "sample_input" / default_file

    data = json.loads(src.read_text(encoding="utf-8-sig"))
    normalizer = get_normalizer()
    print("ESCO layer:", "ON" if normalizer.extractor else "OFF (set ESCO_CSV_PATH in esco_skills.py)")
    normalize(data)              # void: edits `data` in place
    result = data
    out = HERE / "output" / f"{src.stem}.normalized.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(result, indent=2), encoding="utf-8")

    print(json.dumps(result, indent=2))
    print(f"\nSaved to {out}\n\nREPORT\n{normalizer.report()}")


if __name__ == "__main__":
    main()