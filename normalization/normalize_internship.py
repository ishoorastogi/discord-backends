"""Scraped internship posting -> normalized posting (ESCO skills only). Reuses the resume machinery."""
import re

from normalize_resume import clean, flatten_skills, make_normalizer, skills_from

# Passed through untouched: not embedded, but needed later for hard filters and the Discord message.
PASS_THROUGH = ("id", "company", "location", "role_type", "url")
# Sentences that talk about education requirements (a rough rule, not perfect)
EDU_WORDS = re.compile(r"\b(degree|bachelor|master|phd|ph\.d|pursuing|enrolled|undergraduate)\b|\bB\.?S\.?\b")

def split_sentences(text):
    """Postings are long paragraphs or bullet lists. Split them so ConTeXT sees one idea at a time."""
    if isinstance(text, list):
        parts = text
    else:
        parts = re.split(r"[\n•●▪◦]+|(?<=[.!?])\s+", str(text or ""))
    return [clean(p) for p in parts if clean(p)]


def normalize_internship(posting, normalizer):
    out = {k: posting[k] for k in PASS_THROUGH if posting.get(k) is not None}
    out["title"] = clean(posting.get("title"))
    sentences = split_sentences(posting.get("requirements")) + split_sentences(posting.get("description"))
    out["skills"] = skills_from(normalizer, flatten_skills(posting.get("skills")), sentences)
    out["education"] = [{"text": s} for s in sentences if EDU_WORDS.search(s)]
    return out