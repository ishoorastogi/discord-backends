# Scores each resume/internship event with the models and tells the Discord bot about good matches.

"""Match-engine handler: normalize + vectorize the resume and internship in each event.
Register in main.py with:  registry.register(embed_event)
README rule: never log resume/internship text. Only IDs and numbers are logged here."""
import json
import sys
from pathlib import Path
import os
from discord_client import send_match

import numpy as np
from shared.logs.log_config import get_logger

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "normalization"))     # these folders aren't packages,
sys.path.insert(0, str(ROOT / "vectorization"))     # so add them to Python's search path

from normalize_internship import normalize_internship, split_sentences
from normalize_resume import get_normalizer, normalize_resume, skills_from
from resume_vectorizer import vectorize_internship, vectorize_resume

log = get_logger("embedding_handler")

_cache = {}          # one resume is paired with many internships, so embed each object only once
CACHE_LIMIT = 1000   # crude cap so a long-running server doesn't grow forever


def _vectors(obj, kind):
    key = (kind, hash(json.dumps(obj, sort_keys=True)))    # changes if the same id is resubmitted
    if key not in _cache:
        work = dict(obj)                                   # copy: other handlers must see the event unchanged
        if kind == "resume":
            if any(k in work for k in ("skills", "experience", "projects")):
                normalize_resume(work)
            else:                                          # event gives raw TEXT: pull skills from sentences
                work["skills"] = skills_from(get_normalizer(), [], split_sentences(work.get("text")))
                work["normalized"] = True
            vectorize_resume(work)
        else:
            normalize_internship(work)
            vectorize_internship(work)
        if len(_cache) >= CACHE_LIMIT:
            _cache.clear()
        _cache[key] = {s: np.array(v, dtype=np.float32) for s, v in work["vectors"]["sections"].items()}
    return _cache[key]


def section_scores(a, b):
    """Dot product for each section both sides have (unit vectors, so this is cosine similarity)."""
    return {s: float(a[s] @ b[s]) for s in a if s in b}

MATCH_THRESHOLD = float(os.environ.get("MATCH_THRESHOLD", "0.5"))   # PLACEHOLDER, not tuned: set it from real examples
_sent = set()    # TEMPORARY dedupe in memory. The real one is the database rule UNIQUE(discord_id, internship_id)


def _notify_if_match(event, scores):
    overall = scores.get("overall")
    if overall is None or overall < MATCH_THRESHOLD:
        return
    discord_id = event["resume"].get("discord_id")           # must be a STRING
    if not discord_id:
        log.warning("match found for resume=%s but the event has no discord_id", event["resume"]["id"])
        return
    internship = event["internship"]
    pair = (str(discord_id), internship["id"])
    if pair in _sent:                                        # already told this user about this internship
        return
    sent = send_match({
        "discord_id": str(discord_id),
        "match_percent": round(max(0.0, overall) * 100),     # PLACEHOLDER mapping. It is not a probability.
        "internship": {k: internship.get(k) for k in ("id", "title", "company", "url")},
    })
    if sent:
        _sent.add(pair)


def embed_event(event):
    try:
        r = _vectors(event["resume"], "resume")
        i = _vectors(event["internship"], "internship")
        scores = section_scores(r, i)
        log.info("scored resume=%s internship=%s overall=%.3f sections=%d",
                 event["resume"]["id"], event["internship"]["id"], scores.get("overall", float("nan")), len(scores))
        _notify_if_match(event, scores)
    finally:
        # The normalizer keeps a log of every text it sees. In a server that runs for days that
        # grows forever and holds resume text in memory, so empty it after each event.
        n = get_normalizer()
        n.log.clear()
        if n.extractor is not None:
            n.extractor.log.clear()


def warm_up():
    """Run once at startup. The first call loads the models (minutes if the ESCO cache is missing),
    so do it BEFORE real events arrive and the queue fills."""
    embed_event({"resume": {"id": "warm-up", "text": "Python and SQL"},
                 "internship": {"id": "warm-up", "title": "Intern", "description": "Python"}})
    _cache.clear()
