"""Sample resume and internship data with tests for comparison."""

import unittest

from compare import best_match, cosine_similarity, rank_resumes


SAMPLE_RESUMES = [
    {
        "resume_id": "resume-embedded",
        "raw_text": (
            "Computer engineering student experienced with Python, C++, embedded "
            "systems, microcontrollers, and control software."
        ),
        "education": [
            {
                "school": "Example University",
                "degree": "Bachelor of Science in Computer Engineering",
                "year": "2027",
            }
        ],
        "projects": [
            {
                "name": "Autonomous Robot",
                "skills": ["Python", "C++", "embedded systems", "control"],
            }
        ],
        "skills": {
            "languages": ["Python", "C++"],
            "libraries": ["NumPy"],
            "tools": ["Git", "Linux"],
            "other": ["microcontrollers", "firmware"],
        },
    },
    {
        "resume_id": "resume-marketing",
        "raw_text": (
            "Marketing student experienced with social media, communications, "
            "editorial content, campaign planning, and audience analytics."
        ),
        "education": [
            {
                "school": "Example College",
                "degree": "Bachelor of Arts in Communications",
                "year": "2027",
            }
        ],
        "skills": {
            "content": ["writing", "social media", "campaign planning"],
            "analytics": ["audience engagement", "marketing analytics"],
        },
    },
]

SAMPLE_INTERNSHIP = {
        "application_url": "https://example.com/embedded-intern",
        "job_id": "internship-embedded",
        "raw_string": None,
        "title": "Embedded Controls Intern",
        "company": "Example Robotics",
        "location": "Louisville, CO",
        "employment_type": "Internship",
        "workplace_type": "On-site",
        "job_description": (
            "Develop embedded control software for robotics using C++, "
            "Python, and microcontrollers."
        ),
        "required_skills": ["C++", "embedded systems", "control software"],
        "preferred_skills": ["Python", "robotics"],
        "qualifications": "Studying computer or electrical engineering.",
        "responsibilities": "Build and test firmware for control systems.",
        "education_requirements": "Bachelor's degree in engineering in progress.",
        "experience_requirements": "Experience with microcontrollers is preferred.",
        "benefits": None,
        "compensation": None,
        "date_posted": "2026-01-15",
        "scrape_error": None,
}


class CompareTests(unittest.TestCase):
    def test_related_resume_and_internship_have_positive_similarity(self):
        score = cosine_similarity(SAMPLE_INTERNSHIP, SAMPLE_RESUMES[0])

        self.assertGreater(score, 0.0)
        self.assertLessEqual(score, 1.0)

    def test_best_match_returns_most_relevant_resume(self):
        resume, score = best_match(SAMPLE_INTERNSHIP, SAMPLE_RESUMES)

        self.assertIs(resume, SAMPLE_RESUMES[0])
        self.assertGreater(
            score,
            cosine_similarity(SAMPLE_INTERNSHIP, SAMPLE_RESUMES[1]),
        )

    def test_rank_resumes_returns_all_resumes_in_relevance_order(self):
        ranked = rank_resumes(SAMPLE_INTERNSHIP, SAMPLE_RESUMES)

        self.assertEqual(ranked[0][0], SAMPLE_RESUMES[0])
        self.assertGreater(ranked[0][1], ranked[1][1])

    def test_empty_or_metadata_only_objects_have_zero_similarity(self):
        self.assertEqual(cosine_similarity(SAMPLE_INTERNSHIP, {}), 0.0)
        self.assertEqual(
            cosine_similarity({"id": "internship-1"}, {"resume_id": "resume-1"}),
            0.0,
        )

    def test_best_match_requires_at_least_one_resume(self):
        with self.assertRaises(ValueError):
            best_match(SAMPLE_INTERNSHIP, [])


if __name__ == "__main__":
    resume, score = best_match(SAMPLE_INTERNSHIP, SAMPLE_RESUMES)
    print(f"Best resume: {resume['resume_id']}")
    print(f"Similarity score: {score:.4f}")
    unittest.main()
