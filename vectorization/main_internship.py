"""Run:  python main_internship.py some_posting.normalized.json"""
import json
import sys
from pathlib import Path

import numpy as np

from resume_vectorizer import build_section_texts, internship_as_resume, vectorize_internship

HERE = Path(__file__).parent


def main():
    src = Path(sys.argv[1])
    posting = json.loads(src.read_text(encoding="utf-8-sig"))

    print("TEXT sent to MiniLM:")
    for section, texts in build_section_texts(internship_as_resume(posting)).items():
        print(f"  [{section}] {texts}")

    vecs = vectorize_internship(posting)
    for section, v in vecs.items():
        print(f"  {section:<11} length={len(v)} norm={np.linalg.norm(v):.3f}")

    out = HERE / "output" / f"{src.stem.replace('.normalized', '')}.vectors.npz"
    out.parent.mkdir(exist_ok=True)
    np.savez(out, **vecs)
    print(f"\nSaved to {out}")


if __name__ == "__main__":
    main()
    