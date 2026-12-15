from datetime import datetime, timedelta, timezone
from pathlib import Path
import json
import random
from tempfile import TemporaryDirectory
import threading
import unittest

from ml.classification.models.categories import CATEGORIES
from ml.learning.config import LearningConfig
from ml.learning.consensus import resolve_consensus
from ml.learning.service import LearningError, LearningService
from ml.learning.storage import AtomicJSONStore, StateCorruptionError, fingerprint
from ml.learning.uncertainty import boundary_uncertainty, category_uncertainties, maximum_uncertainty


SOURCE = Path(__file__).parents[1] / "learning" / "data"


class MutableClock:
    def __init__(self):
        self.value = datetime(2026, 12, 13, tzinfo=timezone.utc)
    def __call__(self):
        return self.value


def candidate(identifier="candidate", title="Novel Quantum Banana Systems Internship", uncertainty=.9, zero=False):
    mapping = {category: .5 for category in CATEGORIES}
    value = {
        "id": identifier, "company": "Example", "role": title,
        "applicationUrl": f"https://example.invalid/{identifier}",
        "status": "zero_feature_abstention" if zero else "classified",
        "categories": [], "modelVersion": "model-v1",
    }
    if not zero:
        value.update(probabilities=mapping, uncertainty=mapping, overallUncertainty=uncertainty)
    return value


class LearningFixture(unittest.TestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory(dir=Path(__file__).parent)
        self.clock = MutableClock()
        self.config = LearningConfig(
            state_directory=Path(self.temporary.name), source_data_directory=SOURCE,
            random_exploration_probability=0, management_token="secret",
        )
        self.service = LearningService(self.config, rng=random.Random(7), clock=self.clock)

    def tearDown(self):
        self.temporary.cleanup()

    def reserve(self, value=None, poll="poll-1"):
        self.service.set_enabled(True)
        reservation = self.service.select_candidate([value or candidate()])
        self.service.confirm_candidate(reservation["reservationId"], poll)
        return reservation

    def feedback(self, reservation, **changes):
        votes = {category: 0 for category in CATEGORIES}
        votes[CATEGORIES[0]] = 3
        value = {
            "submissionId": "submission-1", "pollId": reservation["pollId"] or "poll-1",
            "reservationId": reservation["reservationId"], "internshipId": reservation["internshipId"],
            "company": "Example", "title": reservation["title"], "applicationUrl": "https://example.invalid/job",
            "modelVersion": reservation["modelVersion"], "originalClassifications": [],
            "selectionMethod": reservation["selectionMethod"],
            "pollOpenedAt": "2026-12-12T00:00:00Z", "pollClosedAt": "2026-12-13T00:00:00Z",
            "validVoters": 3, "categoryVotes": votes, "noneOfAboveVotes": 0, "invalidBallots": 0,
        }
        value.update(changes)
        return value


class UncertaintyTests(unittest.TestCase):
    def test_formula_below_above_and_at_threshold(self):
        self.assertEqual(boundary_uncertainty(.25, .5), .5)
        self.assertEqual(boundary_uncertainty(.75, .5), .5)
        self.assertEqual(boundary_uncertainty(.5, .5), 1)

    def test_numerical_boundaries_and_validation(self):
        self.assertEqual(boundary_uncertainty(0, 0), 1)
        self.assertEqual(boundary_uncertainty(1, 1), 1)
        for invalid in (-.1, 1.1, float("nan"), float("inf")):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                boundary_uncertainty(invalid, .5)
        with self.assertRaises(ValueError):
            boundary_uncertainty(.5, -1)

    def test_aggregation(self):
        values = category_uncertainties((.25, .5, .75), (.5, .5, .5))
        self.assertEqual(values, (.5, 1, .5))
        self.assertEqual(maximum_uncertainty(values), 1)


class ConfigAndStorageTests(unittest.TestCase):
    def test_configuration_rejects_invalid_combinations(self):
        for values in (
            {"negative_consensus": .8, "positive_consensus": .7},
            {"feedback_training_allocation": .7, "feedback_evaluation_allocation": .2},
            {"max_concurrent_training_jobs": 2}, {"minimum_valid_voters": 0},
        ):
            with self.subTest(values=values), self.assertRaises(ValueError):
                LearningConfig(**values)

    def test_store_restart_backup_fingerprint_and_corruption(self):
        with TemporaryDirectory(dir=Path(__file__).parent) as directory:
            store = AtomicJSONStore(Path(directory))
            with store.transaction() as state:
                state["enabled"] = True
            self.assertTrue(AtomicJSONStore(Path(directory)).snapshot()["enabled"])
            first = fingerprint(store.snapshot())
            with store.transaction() as state:
                state["enabled"] = False
            self.assertNotEqual(first, fingerprint(store.snapshot()))
            store.recover_backup()
            self.assertTrue(store.snapshot()["enabled"])
            store.path.write_text("not json")
            with self.assertRaises(StateCorruptionError):
                AtomicJSONStore(Path(directory))

    def test_concurrent_transactions_do_not_lose_events(self):
        with TemporaryDirectory(dir=Path(__file__).parent) as directory:
            store = AtomicJSONStore(Path(directory))
            def update(index):
                with store.transaction() as state:
                    state["events"].append({"id": str(index)})
            threads = [threading.Thread(target=update, args=(index,)) for index in range(20)]
            for thread in threads: thread.start()
            for thread in threads: thread.join()
            self.assertEqual(len(store.snapshot()["events"]), 20)


class ConsensusTests(unittest.TestCase):
    def test_thresholds_are_inclusive_and_uncertain_is_masked(self):
        config = LearningConfig(source_data_directory=SOURCE)
        votes = {category: 1 for category in CATEGORIES}
        votes[CATEGORIES[0]], votes[CATEGORIES[1]], votes[CATEGORIES[2]] = 7, 3, 5
        result = resolve_consensus(valid_voters=10, category_votes=votes, none_votes=0, config=config)
        self.assertEqual(result.labels[CATEGORIES[0]], 1)
        self.assertEqual(result.labels[CATEGORIES[1]], 0)
        self.assertIsNone(result.labels[CATEGORIES[2]])

    def test_insufficient_participation_and_all_negative_safeguard(self):
        config = LearningConfig(source_data_directory=SOURCE)
        votes = {category: 0 for category in CATEGORIES}
        self.assertEqual(resolve_consensus(valid_voters=2, category_votes=votes, none_votes=2, config=config).state, "rejected")
        self.assertEqual(resolve_consensus(valid_voters=3, category_votes=votes, none_votes=0, config=config).state, "pending_review")
        self.assertEqual(resolve_consensus(valid_voters=3, category_votes=votes, none_votes=3, config=config).state, "accepted")


class CandidateTests(LearningFixture):
    def test_disabled_highest_uncertainty_tie_break_and_reservation_conflict(self):
        with self.assertRaisesRegex(LearningError, "disabled"):
            self.service.select_candidate([candidate()])
        self.service.set_enabled(True)
        selected = self.service.select_candidate([
            candidate("low", "Novel Low Entropy Internship", .8),
            candidate("high", "Novel High Entropy Internship", .95),
        ])
        self.assertEqual(selected["internshipId"], "high")
        with self.assertRaises(LearningError) as context:
            self.service.select_candidate([candidate("other", "Novel High Entropy Internship", .99)])
        self.assertEqual(context.exception.code, "NO_ELIGIBLE_CANDIDATE")

    def test_minimum_random_zero_feature_cancel_and_expiration(self):
        self.service.set_enabled(True)
        with self.assertRaises(LearningError):
            self.service.select_candidate([candidate(uncertainty=.2)])
        zero = self.service.select_candidate([candidate("zero", "Unknown Vocab Zyzzyva Internship", zero=True)])
        self.assertEqual(zero["selectionMethod"], "zero_feature")
        self.assertEqual(self.service.cancel_candidate(zero["reservationId"])["status"], "cancelled")
        exploring = LearningService(
            LearningConfig(state_directory=Path(self.temporary.name) / "random", source_data_directory=SOURCE, random_exploration_probability=1),
            rng=random.Random(1), clock=self.clock,
        )
        exploring.set_enabled(True)
        self.assertEqual(exploring.select_candidate([candidate("random", "Random Novel Internship", .1)])["selectionMethod"], "random_exploration")
        expiring = self.service.select_candidate([candidate("expire", "Ephemeral Novel Internship")])
        self.clock.value += timedelta(minutes=31)
        self.assertEqual(self.service.status()["activeCandidateReservationCount"], 0)
        self.assertEqual(self.service.store.snapshot()["reservations"][expiring["reservationId"]]["status"], "expired")

    def test_original_title_and_duplicate_candidates_are_excluded(self):
        self.service.set_enabled(True)
        selected = self.service.select_candidate([
            candidate("old", "software engineer intern", .99),
            candidate("a", "Unique Feedback Systems Internship", .8),
            candidate("b", "Unique Feedback Systems Internship", .9),
        ])
        self.assertNotEqual(selected["internshipId"], "old")
        self.assertIn(selected["internshipId"], {"a", "b"})


class FeedbackTests(LearningFixture):
    def test_valid_multiselect_idempotency_and_conflict(self):
        reservation = self.reserve()
        payload = self.feedback(reservation)
        payload["categoryVotes"][CATEGORIES[1]] = 3
        result = self.service.submit_feedback(payload)
        self.assertTrue(result["state"].startswith("accepted_"))
        self.assertEqual(self.service.submit_feedback(payload), result)
        conflict = dict(payload); conflict["invalidBallots"] = 1
        with self.assertRaises(LearningError) as context:
            self.service.submit_feedback(conflict)
        self.assertEqual(context.exception.code, "CONFLICTING_SUBMISSION")

    def test_invalid_votes_timestamp_and_reservation_mismatch(self):
        reservation = self.reserve()
        for change, code in (
            ({"noneOfAboveVotes": 4}, "INVALID_VOTE_COUNT"),
            ({"pollClosedAt": "2026-12-11T00:00:00Z"}, "INVALID_TIMESTAMP"),
            ({"internshipId": "wrong"}, "RESERVATION_MISMATCH"),
        ):
            with self.subTest(change=change), self.assertRaises(LearningError) as context:
                self.service.submit_feedback(self.feedback(reservation, **change))
            self.assertEqual(context.exception.code, code)

    def test_rejected_pending_manual_review_and_restart(self):
        reservation = self.reserve()
        rejected = self.service.submit_feedback(self.feedback(reservation, validVoters=2, noneOfAboveVotes=2, categoryVotes={category: 0 for category in CATEGORIES}))
        self.assertEqual(rejected["state"], "rejected")
        second = self.reserve(candidate("pending", "Pending Novel Internship"), "poll-2")
        pending = self.feedback(second, submissionId="submission-2", pollId="poll-2", categoryVotes={category: 0 for category in CATEGORIES})
        result = self.service.submit_feedback(pending)
        self.assertEqual(result["state"], "pending_review")
        reviewed = self.service.review_feedback("submission-2", "approve", {category: 0 for category in CATEGORIES}, "verified")
        self.assertEqual(reviewed["state"], "accepted")
        restarted = LearningService(self.config, clock=self.clock)
        self.assertEqual(restarted.status()["acceptedFeedbackCount"], 1)

    def test_evaluation_assignments_do_not_increment_counter(self):
        with self.service.store.transaction() as state:
            state["acceptedEvaluation"]["e"] = {"titleGroup": "g"}
        self.assertEqual(self.service.status()["newTrainingEligibleExamples"], 0)


if __name__ == "__main__":
    unittest.main()

