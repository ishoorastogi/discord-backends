"""Scraped internship posting -> normalized posting (ESCO skills only). Reuses the resume machinery."""
from contextlib import nullcontext
import re

from model_resources import use_normalizer

from .normalize_resume import clean, flatten_skills, skills_from

# Sentences that talk about education requirements (a rough rule, not perfect)
EDU_WORDS = re.compile(r"\b(degree|bachelor|master|phd|ph\.d|pursuing|enrolled|undergraduate)\b|\bB\.?S\.?\b")

def split_sentences(text):
    """Postings are long paragraphs or bullet lists. Split them so ConTeXT sees one idea at a time."""
    if isinstance(text, list):
        parts = text
    else:
        parts = re.split(r"[\n•●▪◦]+|(?<=[.!?])\s+", str(text or ""))
    return [clean(p) for p in parts if clean(p)]


def normalize_internship(posting, normalizer=None):
    """Normalize an internship dictionary in place, preserving posting metadata."""
    if posting.get("normalized"):
        return
    sentences = split_sentences(posting.get("requirements")) + split_sentences(posting.get("description"))
    with use_normalizer() if normalizer is None else nullcontext(normalizer) as active:
        skills = skills_from(active, flatten_skills(posting.get("skills")), sentences)

    posting["title"] = clean(posting.get("title"))
    posting["skills"] = skills
    posting["education"] = [{"text": sentence} for sentence in sentences if EDU_WORDS.search(sentence)]
    posting["normalized"] = True
