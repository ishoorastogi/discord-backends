"""End-to-end check of both pipelines, using the same calls the bot will make.
Run from the repo root:  python test_pipeline.py
Needs: ESCO csv in place, both models downloaded, and sentence_transformers importing without errors."""
import copy
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT / "normalization"))
sys.path.insert(0, str(ROOT / "vectorization"))

from normalize_internship import normalize_internship
from normalize_resume import normalize_resume
from resume_vectorizer import EmptyResumeError, vectorize_internship, vectorize_resume

SAMPLES = ROOT / "normalization" / "sample_input"

PASTRY_INTERNSHIP = {
    "id": "sweet-corner-pastry-intern", "company": "Sweet Corner", "title": "Pastry Kitchen Intern",
    "location": "Austin, TX", "role_type": "internship", "url": "https://example.com/jobs/456",
    "description": "Prepare and bake pastries, croissants and breads. Decorate desserts and follow food safety rules.",
    "requirements": ["Interest in baking and pastry arts"],
}

_cache = {}   # models are slow, so each sample is processed once and reused


def load(name):
    return json.loads((SAMPLES / name).read_text(encoding="utf-8-sig"))


def resume(name):
    if name not in _cache:
        obj = load(name)
        normalize_resume(obj)
        vectorize_resume(obj)
        _cache[name] = obj
    return _cache[name]


def internship(key, posting):
    if key not in _cache:
        obj = copy.deepcopy(posting)
        normalize_internship(obj)
        vectorize_internship(obj)
        _cache[key] = obj
    return _cache[key]


def backend_internship():
    return internship("backend_internship", load("internship1.json"))


def pastry_internship():
    return internship("pastry_internship", PASTRY_INTERNSHIP)


def vec(obj, section="overall"):
    return np.array(obj["vectors"]["sections"][section], dtype=np.float32)


def score(a, b, section="overall"):
    return float(vec(a, section) @ vec(b, section))      # unit vectors: dot product = cosine similarity


# ---------------------------------------------------------------- normalization
def test_resume_is_normalized():
    r = load("backend1.json")
    normalize_resume(r)
    assert r["normalized"] is True and r["skills"], r


def test_resume_normalization_is_idempotent():
    r = load("backend1.json")
    normalize_resume(r)
    snapshot = copy.deepcopy(r)
    normalize_resume(r)                                   # second call must change nothing
    assert r == snapshot


def test_internship_is_normalized_and_keeps_its_fields():
    p = load("internship1.json")
    normalize_internship(p)
    assert p["normalized"] is True and p["skills"], p
    assert p["id"] == "acme-backend-intern-2027" and p["company"] == "Acme"


# ---------------------------------------------------------------- vectors
def test_vectors_have_right_shape_and_unit_length():
    for obj in (resume("backend1.json"), backend_internship()):
        sections = obj["vectors"]["sections"]
        assert "overall" in sections
        for name, v in sections.items():
            assert len(v) == 384, name
            assert abs(np.linalg.norm(v) - 1.0) < 1e-4, name


def test_objects_with_vectors_are_json_serializable():
    json.dumps(resume("backend1.json"))
    json.dumps(backend_internship())


def test_empty_object_raises():
    try:
        vectorize_resume({})
    except EmptyResumeError:
        return
    raise AssertionError("expected EmptyResumeError")


# ---------------------------------------------------------------- meaning (smoke tests)
def test_similar_resumes_closer_than_different_ones():
    b1, b2, chef = resume("backend1.json"), resume("backend2.json"), resume("chef.json")
    assert score(b1, b2) > score(b1, chef), (score(b1, b2), score(b1, chef))
    assert score(b1, b2) > score(b2, chef)


def test_resumes_match_the_right_internship():
    b1, chef = resume("backend1.json"), resume("chef.json")
    tech, pastry = backend_internship(), pastry_internship()
    assert score(b1, tech) > score(b1, pastry), (score(b1, tech), score(b1, pastry))
    assert score(chef, pastry) > score(chef, tech), (score(chef, pastry), score(chef, tech))


# ---------------------------------------------------------------- runner
def main():
    tests = [fn for name, fn in globals().items() if name.startswith("test_")]
    failed = 0
    for fn in tests:
        try:
            fn()
            print(f"PASS  {fn.__name__}")
        except Exception as err:
            failed += 1
            print(f"FAIL  {fn.__name__}  ->  {err!r}")
    print(f"\n{len(tests) - failed}/{len(tests)} passed")


if __name__ == "__main__":
    main()