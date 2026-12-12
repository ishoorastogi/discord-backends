"""normalize_internship(posting): void, edits the posting dict in place (ESCO-only skills)."""
import re

from normalize_resume import clean, flatten_skills, get_normalizer, skills_from

# Sentences that talk about education requirements (a rough rule, not perfect)
EDU_WORDS = re.compile(r"\b(degree|bachelor|master|phd|ph\.d|pursuing|enrolled|undergraduate)\b|\bB\.?S\.?\b")


def split_sentences(text):
    """Postings are long paragraphs or bullet lists. Split them so ConTeXT sees one idea at a time."""
    if isinstance(text, list):
        parts = text
    else:
        parts = re.split(r"[\n•●▪◦]+|(?<=[.!?])\s+", str(text or ""))
    return [clean(p) for p in parts if clean(p)]


def normalize_internship(posting):
    if posting.get("normalized"):
        return
    sentences = split_sentences(posting.get("requirements")) + split_sentences(posting.get("description"))
    skills = skills_from(get_normalizer(), flatten_skills(posting.get("skills")), sentences)

    posting["title"] = clean(posting.get("title"))
    posting["skills"] = skills
    posting["education"] = [{"text": s} for s in sentences if EDU_WORDS.search(s)]
    posting["normalized"] = True                 # id, company, location, url, etc. stay as they were