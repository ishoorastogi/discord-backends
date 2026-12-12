"""Normalized resume JSON -> one unit-length vector per section (MiniLM)."""
import re
from threading import Lock
import numpy as np

MODEL_NAME = "all-MiniLM-L6-v2"
EMBEDDING_DIM = 384


class EmptyResumeError(Exception):
    """Resume has no usable text at all."""


def clean(text):
    return re.sub(r"\s+", " ", str(text or "")).strip()


def dedupe(items):
    seen, out = set(), []
    for i in items:
        if i and i.lower() not in seen:
            seen.add(i.lower())
            out.append(i)
    return out


def build_section_texts(resume):
    """Return input texts by Resume vector field, omitting empty sections."""
    exp = resume.get("experience") or []
    proj = resume.get("projects") or []

    # skills section = top-level skills + skills found inside each job/project
    all_skills = dedupe(list(resume.get("skills") or [])
                        + [s for e in exp + proj for s in (e.get("skills") or [])])
    skills_text = "Skills: " + ", ".join(all_skills) if all_skills else ""

    titles = [clean(e.get("title")) for e in exp if clean(e.get("title"))]
    titles_text = "; ".join(titles)

    def entry_text(label, entry):
        parts = [clean(label)]
        if entry.get("skills"):
            parts.append("Skills: " + ", ".join(entry["skills"]))
        return ". ".join(p for p in parts if p)

    experience_texts = [t for t in (entry_text(e.get("title"), e) for e in exp) if t]
    project_texts = [t for t in (entry_text(p.get("name"), p) for p in proj) if t]

    education_texts = []
    for ed in resume.get("education") or []:
        d, f = clean(ed.get("degree")), clean(ed.get("field"))
        text = clean(ed.get("text")) or (f"{d} in {f}" if d and f else (d or f))
        if text:
            education_texts.append(text)

    # overall: most important first, because models cut off the END of long text
    overall = " ".join(t for t in [skills_text, titles_text, " ".join(experience_texts),
                                   " ".join(project_texts), " ".join(education_texts)] if t)

    sections = {
        "skills_vector": [skills_text],
        "titles_vector": [titles_text],
        "experience_vector": experience_texts,
        "projects_vector": project_texts,
        "education_vector": education_texts,
        "overall_vector": [overall],
    }
    return {k: [t for t in v if t] for k, v in sections.items() if any(v)}


_model = None   # loaded once, reused
_model_lock = Lock()


def get_model():
    global _model
    with _model_lock:
        if _model is None:
            from sentence_transformers import SentenceTransformer
            _model = SentenceTransformer(MODEL_NAME)
        return _model


def to_unit_length(vec):
    """Scale a vector to length 1, so cosine similarity == dot product."""
    return (vec / np.linalg.norm(vec)).astype(np.float32)


def embed_texts(texts):
    """List of strings -> one unit-length vector per string (one batch call)."""
    return np.asarray(get_model().encode(texts, normalize_embeddings=True), dtype=np.float32)


def _compute_vectors(resume):
    """Return 384-number unit vectors keyed by Resume vector field."""
    section_texts = build_section_texts(resume)
    if not section_texts:
        raise EmptyResumeError("Resume has no usable text.")
    result = {}
    for name, texts in section_texts.items():
        vecs = embed_texts(texts)
        # several entries (e.g. 3 jobs) -> average into ONE vector, then re-normalize
        result[name] = vecs[0] if len(vecs) == 1 else to_unit_length(vecs.mean(axis=0))
    return result


def internship_as_resume(internship):
    """Use the same input shape and section text as resume embeddings."""
    skills = internship.get("skills") or []
    title = clean(internship.get("title"))
    experience = [{"title": title, "skills": skills}] if (title or skills) else []
    return {"skills": skills, "experience": experience, "education": internship.get("education") or []}


def _store_vectors(data, vectors):
    for vector in vectors.values():
        if (vector.dtype != np.float32 or vector.shape != (EMBEDDING_DIM,)
                or not np.isfinite(vector).all()
                or not np.isclose(np.linalg.norm(vector), 1.0, atol=1e-5)):
            raise ValueError("Expected a finite 384-dimensional float32 unit embedding")
    data["vectors"] = {
        "model": MODEL_NAME,
        "sections": {name.removesuffix("_vector"): vector.tolist() for name, vector in vectors.items()},
    }


def vectorize_resume(resume):
    """Add JSON-compatible vectors to a normalized resume in place."""
    _store_vectors(resume, _compute_vectors(resume))


def vectorize_internship(posting):
    """Add JSON-compatible vectors to a normalized internship in place."""
    _store_vectors(posting, _compute_vectors(internship_as_resume(posting)))
