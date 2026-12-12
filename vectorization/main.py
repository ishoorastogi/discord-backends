"""Run:  python main.py resume [file]        (default: sample_input/backend1.normalized.json)
        python main.py internship [file]    (default: ../normalization/output/internship1.normalized.json)"""
import json
import sys
from pathlib import Path

import numpy as np

from resume_vectorizer import build_section_texts, internship_as_resume, vectorize_internship, vectorize_resume

HERE = Path(__file__).parent
KINDS = {       # kind -> (turn the input into resume shape for printing, vectorize function, default file)
    "resume": (lambda d: d, vectorize_resume,
               HERE / "sample_input" / "backend1.normalized.json"),
    "internship": (internship_as_resume, vectorize_internship,
                   HERE.parent / "normalization" / "output" / "internship1.normalized.json"),
}


def main():
    kind = sys.argv[1] if len(sys.argv) > 1 else "resume"
    if kind not in KINDS:
        raise SystemExit("First argument must be 'resume' or 'internship'.")
    to_resume_shape, vectorize, default_file = KINDS[kind]
    src = Path(sys.argv[2]) if len(sys.argv) > 2 else default_file
    data = json.loads(src.read_text(encoding="utf-8-sig"))

    print("TEXT sent to MiniLM:")
    for section, texts in build_section_texts(to_resume_shape(data)).items():
        print(f"  [{section}] {texts}")

    vectorize(data)              # void: adds data["vectors"]
    vecs = {k: np.array(v, dtype=np.float32) for k, v in data["vectors"]["sections"].items()}    print("\nVECTORS:")
    for section, v in vecs.items():
        print(f"  {section:<11} length={len(v)} norm={np.linalg.norm(v):.3f}")

    out = HERE / "output" / f"{src.stem.replace('.normalized', '')}.vectors.npz"
    out.parent.mkdir(exist_ok=True)
    np.savez(out, **vecs)
    print(f"\nSaved to {out}")


if __name__ == "__main__":
    main()