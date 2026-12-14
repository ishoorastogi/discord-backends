"""Exercise internship event handlers and queue handoffs."""

from copy import deepcopy
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import queue
import sys
from unittest.mock import Mock

import numpy as np
import pytest


INTERNSHIPS_DIR = Path(__file__).resolve().parents[2]


def load_module(name, relative_path):
    path = INTERNSHIPS_DIR / relative_path
    spec = spec_from_file_location(name, path)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


sys.path.insert(0, str(INTERNSHIPS_DIR / "event-listener"))
intake = load_module("internship_intake_handler", "event-managers/handler/intake-handler.py")
processing = load_module("internship_processing_handler", "event-managers/handler/internship-handler.py")
router_module = load_module("internship_test_router", "event-managers/router/event_router.py")


@pytest.fixture
def event():
    return {
        "event": "INTERNSHIP_SUBMIT",
        "request_id": "request-123",
        "source": "test",
        "data": {
            "submitted_by": "user-123",
            "internship": {
                "id": "i1",
                "title": "Backend Intern",
                "company": "Example",
                "description": "PRIVATE_DESCRIPTION",
                "url": "https://example.com/jobs/123",
                "location": "Remote",
            },
        },
    }


@pytest.mark.parametrize("event_type", ["INTERNSHIP_UPLOAD", "INTERNSHIP_SUBMIT"])
def test_upload_routes_to_parse_and_preserves_metadata(event, event_type):
    event["event"] = event_type
    original = deepcopy(event)
    pending = queue.Queue()
    router = router_module.EventRouter()
    intake.register_handlers(router, resume_queue=queue.Queue(), internship_queue=pending)

    router.route(event)

    result = pending.get_nowait()
    assert result == {**original, "event": "INTERNSHIP_PARSE"}
    assert result is not event
    assert result["data"] is event["data"]
    assert event == original
    assert pending.empty()


@pytest.mark.parametrize("value", [None, [], "private", 123])
@pytest.mark.parametrize("key", ["data", "internship"])
def test_invalid_payload_does_not_advance(event, key, value):
    if key == "data":
        event[key] = value
    else:
        event["data"][key] = value
    pending = queue.Queue()
    intake.handle_internship_upload(event, internship_queue=pending)
    assert pending.empty()


@pytest.mark.parametrize("field", ["id", "title", "company", "description"])
@pytest.mark.parametrize("value", [None, "", " \n ", 123, [], {}])
def test_required_fields_are_nonempty_strings(event, field, value):
    event["data"]["internship"][field] = value
    pending = queue.Queue()
    intake.handle_internship_upload(event, internship_queue=pending)
    assert pending.empty()


@pytest.mark.parametrize("field", ["id", "title", "company", "description"])
def test_missing_required_field_does_not_advance(event, field):
    del event["data"]["internship"][field]
    pending = queue.Queue()
    intake.handle_internship_upload(event, internship_queue=pending)
    assert pending.empty()


@pytest.mark.parametrize("url", [
    None, "", 123, "relative/path", "ftp://example.com", "https://", "https://[",
    "https://example.com:99999", "https://example.com/a b", "https://user:secret@example.com",
])
def test_invalid_optional_url_does_not_advance(event, url):
    event["data"]["internship"]["url"] = url
    pending = queue.Queue()
    intake.handle_internship_upload(event, internship_queue=pending)
    assert pending.empty()


def test_url_is_optional_and_discord_id_not_required(event):
    del event["data"]["internship"]["url"]
    pending = queue.Queue()
    intake.handle_internship_upload(event, internship_queue=pending)
    assert pending.get_nowait()["event"] == "INTERNSHIP_PARSE"


def test_full_queue_does_not_report_success_or_log_payload(event, monkeypatch):
    pending = queue.Queue(maxsize=1)
    existing = {"event": "EXISTING"}
    pending.put_nowait(existing)
    logger = Mock()
    monkeypatch.setattr(intake, "logger", logger)
    intake.handle_internship_upload(event, internship_queue=pending)
    assert pending.get_nowait() is existing
    assert pending.empty()
    logger.info.assert_not_called()
    assert "PRIVATE_DESCRIPTION" not in str(logger.mock_calls)


def test_success_and_validation_logs_do_not_expose_posting(event, monkeypatch):
    logger = Mock()
    monkeypatch.setattr(intake, "logger", logger)
    intake.handle_internship_upload(event, internship_queue=queue.Queue())
    logger.info.assert_called_once()
    event["data"]["internship"]["url"] = "https://user:PRIVATE_SECRET@example.com"
    intake.handle_internship_upload(event, internship_queue=queue.Queue())
    logger.warning.assert_called_once()
    assert "PRIVATE_DESCRIPTION" not in str(logger.mock_calls)
    assert "PRIVATE_SECRET" not in str(logger.mock_calls)


def test_parse_prepares_posting_and_preserves_input(event):
    original = deepcopy(event)
    pending = queue.Queue()
    processing.handle_parse(event, internship_queue=pending)
    result = pending.get_nowait()
    assert result == {**original, "event": "INTERNSHIP_POPULATE"}
    assert result["data"] is not event["data"]
    assert result["data"]["internship"] is not event["data"]["internship"]
    assert event == original
    assert pending.empty()


def test_processing_routes_reach_normalization(event):
    router = router_module.EventRouter()
    pending = queue.Queue()
    intake.register_handlers(router, resume_queue=queue.Queue(), internship_queue=pending)
    processing.register_handlers(router, internship_queue=pending, result_queue=queue.Queue())
    router.route(event)
    parse_event = pending.get_nowait()
    assert parse_event["event"] == "INTERNSHIP_PARSE"
    router.route(parse_event)
    populate_event = pending.get_nowait()
    assert populate_event["event"] == "INTERNSHIP_POPULATE"
    router.route(populate_event)
    extraction_event = pending.get_nowait()
    assert extraction_event["event"] == "INTERNSHIP_EXTRACTION"
    router.route(extraction_event)
    normalization_event = pending.get_nowait()
    assert normalization_event["event"] == "INTERNSHIP_NORMALIZATION"
    assert pending.empty()


def test_resume_only_registration_remains_compatible():
    router = router_module.EventRouter()
    pending = queue.Queue()
    intake.register_handlers(router, resume_queue=pending, internship_queue=queue.Queue())
    router.route({"event": "RESUME_UPLOAD", "data": {"discord_id": "123"}})
    assert pending.get_nowait()["event"] == "PARSE"


@pytest.mark.parametrize("data", [None, {}, {"internship": []}, {"internship": {"id": "i1"}}])
def test_parse_invalid_payload_does_not_advance(data):
    pending = queue.Queue()
    processing.handle_parse({"event": "INTERNSHIP_PARSE", "data": data}, internship_queue=pending)
    assert pending.empty()


def test_parse_full_queue_does_not_report_success(event, monkeypatch):
    pending = queue.Queue(maxsize=1)
    pending.put_nowait({"event": "EXISTING"})
    logger = Mock()
    monkeypatch.setattr(processing, "logger", logger)
    processing.handle_parse(event, internship_queue=pending)
    logger.info.assert_not_called()
    assert pending.get_nowait() == {"event": "EXISTING"}
    assert pending.empty()


def test_populate_builds_shared_object_without_logging_payload(event, monkeypatch):
    pending = queue.Queue()
    logger = Mock()
    monkeypatch.setattr(processing, "logger", logger)
    router = router_module.EventRouter()
    processing.register_handlers(router, internship_queue=pending, result_queue=queue.Queue())
    original = deepcopy(event)
    router.route({**event, "event": "INTERNSHIP_POPULATE"})
    logger.info.assert_any_call("Internship populate function activated")
    result = pending.get_nowait()
    assert result["event"] == "INTERNSHIP_EXTRACTION"
    assert isinstance(result["data"]["internship"], processing.Internship)
    assert result["data"]["internship"].raw_string == "PRIVATE_DESCRIPTION"
    assert result["data"]["internship_posting"] == event["data"]["internship"]
    assert pending.empty()
    assert event == original
    assert "PRIVATE_DESCRIPTION" not in str(logger.mock_calls)


def test_supplied_feed_scrapes_and_extracts_without_changing_postings(monkeypatch):
    path = INTERNSHIPS_DIR / "test-scripts/test-data/internships.json"
    postings = json.loads(path.read_text(encoding="utf-8"))
    assert len(postings) == 5
    scrape = Mock(return_value="Required Skills: Python, SQL")
    monkeypatch.setattr(processing, "scrape_job_page", scrape)
    logger = Mock()
    monkeypatch.setattr(processing, "logger", logger)
    router = router_module.EventRouter()
    pending = queue.Queue()
    intake.register_handlers(router, resume_queue=queue.Queue(), internship_queue=pending)
    processing.register_handlers(router, internship_queue=pending, result_queue=queue.Queue())
    original = deepcopy(postings)
    for posting in postings:
        event = {"event": "INTERNSHIP_SUBMIT", "request_id": posting["id"], "data": {"internship": posting}}
        router.route(event)
        router.route(pending.get_nowait())
        populate_event = pending.get_nowait()
        assert populate_event["event"] == "INTERNSHIP_POPULATE"
        assert populate_event["request_id"] == posting["id"]
        assert populate_event["data"]["internship"] == posting
        router.route(populate_event)
        scrape_event = pending.get_nowait()
        assert scrape_event["event"] == "INTERNSHIP_SCRAPE"
        router.route(scrape_event)
        extraction_event = pending.get_nowait()
        assert extraction_event["event"] == "INTERNSHIP_EXTRACTION"
        router.route(extraction_event)
        normalized = pending.get_nowait()
        assert normalized["event"] == "INTERNSHIP_NORMALIZATION"
        assert normalized["data"]["internship"].required_skills == ["Python", "SQL"]
        assert normalized["data"]["internship_posting"] == posting
        assert pending.empty()
    assert postings == original
    assert scrape.call_count == 5
    assert sum(call.args[0].startswith("Internship populate function activated") for call in logger.info.call_args_list) == 5


@pytest.mark.parametrize("field", ["id", "company", "role", "applicationUrl"])
def test_feed_missing_fields_are_rejected(field):
    posting = {"id": "i1", "company": "Example", "role": "Intern", "applicationUrl": "https://example.com/job"}
    del posting[field]
    pending = queue.Queue()
    intake.handle_internship_upload({"data": {"internship": posting}}, internship_queue=pending)
    assert pending.empty()


def test_upload_script_accepts_worker_logs_before_acceptance(monkeypatch):
    monkeypatch.syspath_prepend(str(INTERNSHIPS_DIR / "test-scripts"))
    script = load_module("internship_upload_script_test", "test-scripts/internship_upload.py")
    output = queue.Queue()
    for message in (
        "Internship posting prepared for populate",
        "Internship populate function activated",
        "Internship submission queued for processing",
        "Handling INTERNSHIP_EXTRACTION event",
        "Handling INTERNSHIP_NORMALIZATION event",
    ):
        output.put(message)
    script.wait_for_stages(Mock(), output, 0.5)
    assert output.empty()


def test_extraction_enriches_same_object_preserves_metadata_and_text(event, monkeypatch):
    pending = queue.Queue()
    posting = event["data"]["internship"]
    posting["description"] = "Required Skills: Python, SQL, python\nCompensation: $25/hour"
    original = deepcopy(event)
    processing.handle_populate(event, internship_queue=pending)
    extraction_event = pending.get_nowait()
    internship = extraction_event["data"]["internship"]
    logger = Mock()
    monkeypatch.setattr(processing, "logger", logger)
    processing.handle_extraction(extraction_event, internship_queue=pending)
    result = pending.get_nowait()
    assert result["event"] == "INTERNSHIP_NORMALIZATION"
    assert result["data"] is extraction_event["data"]
    assert result["data"]["internship"] is internship
    assert internship.required_skills == ["Python", "SQL"]
    assert internship.compensation == "$25/hour"
    assert internship.title == posting["title"]
    assert internship.raw_string == posting["description"]
    assert result["request_id"] == event["request_id"]
    assert result["data"]["internship_posting"] == posting
    assert event == original
    assert "$25/hour" not in str(logger.mock_calls)


@pytest.mark.parametrize("value", [None, "", " \n", 123, [], {}])
def test_extraction_rejects_invalid_raw_text(value, monkeypatch):
    pending = queue.Queue()
    internship = processing.Internship(application_url="https://example.com", raw_string=value)
    extract = Mock()
    monkeypatch.setattr(processing, "extract_internship_data", extract)
    processing.handle_extraction({"data": {"internship": internship}}, internship_queue=pending)
    assert pending.empty()
    extract.assert_not_called()


@pytest.mark.parametrize("data", [None, [], {}, {"internship": {}}, {"internship": "private"}])
def test_extraction_rejects_invalid_payload(data):
    pending = queue.Queue()
    processing.handle_extraction({"data": data}, internship_queue=pending)
    assert pending.empty()


def test_extraction_full_queue_does_not_report_handoff(monkeypatch):
    pending = queue.Queue(maxsize=1)
    pending.put_nowait({"event": "EXISTING"})
    internship = processing.Internship(application_url="https://example.com", raw_string="Required Skills: Python")
    logger = Mock()
    monkeypatch.setattr(processing, "logger", logger)
    processing.handle_extraction({"data": {"internship": internship}}, internship_queue=pending)
    assert pending.get_nowait() == {"event": "EXISTING"}
    logger.info.assert_called_once_with("Handling INTERNSHIP_EXTRACTION event")


def test_populate_full_queue_does_not_report_handoff(event, monkeypatch):
    pending = queue.Queue(maxsize=1)
    pending.put_nowait({"event": "EXISTING"})
    logger = Mock()
    monkeypatch.setattr(processing, "logger", logger)
    processing.handle_populate(event, internship_queue=pending)
    logger.info.assert_called_once_with("Internship populate function activated")
    assert pending.get_nowait() == {"event": "EXISTING"}


@pytest.mark.parametrize("failure", [processing.RequestException("PRIVATE_ERROR"), ValueError("PRIVATE_ERROR"), OSError("PRIVATE_ERROR")])
def test_scrape_failure_does_not_advance_or_leak_error(failure, monkeypatch):
    pending = queue.Queue()
    internship = processing.Internship(application_url="https://example.com/job")
    monkeypatch.setattr(processing, "scrape_job_page", Mock(side_effect=failure))
    logger = Mock()
    monkeypatch.setattr(processing, "logger", logger)
    processing.handle_scrape({"data": {"internship": internship}}, internship_queue=pending)
    assert pending.empty()
    assert internship.scrape_error == type(failure).__name__
    assert "PRIVATE_ERROR" not in str(logger.mock_calls)


@pytest.mark.parametrize("text", [None, "", " \n", 123])
def test_scrape_empty_or_invalid_text_stops(text, monkeypatch):
    pending = queue.Queue()
    internship = processing.Internship(application_url="https://example.com/job")
    monkeypatch.setattr(processing, "scrape_job_page", Mock(return_value=text))
    processing.handle_scrape({"data": {"internship": internship}}, internship_queue=pending)
    assert pending.empty()
    assert internship.scrape_error == "EmptyPostingText"


def test_scrape_full_queue_keeps_object_without_claiming_handoff(monkeypatch):
    pending = queue.Queue(maxsize=1)
    pending.put_nowait({"event": "EXISTING"})
    internship = processing.Internship(application_url="https://example.com/job")
    monkeypatch.setattr(processing, "scrape_job_page", Mock(return_value="Description: text"))
    logger = Mock()
    monkeypatch.setattr(processing, "logger", logger)
    processing.handle_scrape({"data": {"internship": internship}}, internship_queue=pending)
    assert internship.raw_string == "Description: text"
    assert pending.get_nowait() == {"event": "EXISTING"}
    logger.info.assert_called_once_with("Handling INTERNSHIP_SCRAPE event")


@pytest.fixture
def extracted_event(event):
    posting = event["data"]["internship"]
    internship = processing.Internship(
        application_url=posting["url"],
        job_id=posting["id"],
        company=posting["company"],
        title="  Backend   Intern  ",
        location=posting["location"],
        employment_type="Internship",
        raw_string="Build APIs using SQL.",
        required_skills=["JS", "javascript"],
        preferred_skills=["Postgres"],
        education_requirements="Pursuing a bachelor degree",
    )
    return {
        **event,
        "event": "INTERNSHIP_NORMALIZATION",
        "data": {**event["data"], "internship": internship, "internship_posting": posting},
    }


def test_normalization_and_vectorization_preserve_posting_and_handoff(extracted_event, monkeypatch):
    from vectorization import resume_vectorizer

    original = deepcopy(extracted_event)
    pending = queue.Queue()
    completed = queue.Queue()
    router = router_module.EventRouter()
    processing.register_handlers(router, internship_queue=pending, result_queue=completed)
    router.route(extracted_event)
    result = pending.get_nowait()

    assert result["event"] == "INTERNSHIP_VECTORIZATION"
    assert result["request_id"] == extracted_event["request_id"]
    assert result["source"] == extracted_event["source"]
    for key in ("internship", "internship_posting"):
        assert result["data"][key] is extracted_event["data"][key]
    assert result["data"]["submitted_by"] == extracted_event["data"]["submitted_by"]
    normalized = result["data"]["normalized_internship"]
    assert normalized == {
        "id": "i1", "company": "Example", "title": "Backend Intern",
        "location": "Remote", "role_type": "Internship",
        "url": "https://example.com/jobs/123",
        "skills": ["javascript", "postgresql", "sql"],
        "education": [{"text": "Pursuing a bachelor degree"}],
    }
    assert extracted_event == original
    assert pending.empty()

    # Distinct vectors make the assertion fail if a section other than overall is delivered.
    vectors = np.eye(5, 384, dtype=np.float32)
    encode = Mock(side_effect=[vector[None, :] for vector in vectors])
    monkeypatch.setattr(resume_vectorizer, "embed_texts", encode)
    router.route(result)
    delivery = completed.get_nowait()
    assert delivery == {
        **result,
        "event": "INTERNSHIP_COMPLETED",
        "data": {**result["data"], "embedding": vectors[-1].tolist()},
    }
    assert delivery["data"]["normalized_internship"] is normalized
    assert "embedding" not in result["data"]
    assert completed.empty()


@pytest.mark.parametrize("data", [None, [], {}, {"internship": {}}, {"internship": "private"}])
def test_ml_stages_reject_unprocessed_postings(data):
    pending = queue.Queue()
    processing.handle_normalization({"data": data}, internship_queue=pending)
    assert pending.empty()
    completed = queue.Queue()
    processing.handle_vectorization({"data": data}, result_queue=completed)
    assert completed.empty()


def test_vectorization_requires_normalization(extracted_event):
    completed = queue.Queue()
    processing.handle_vectorization(extracted_event, result_queue=completed)
    assert completed.empty()


def test_normalization_full_queue_keeps_existing_event(extracted_event):
    pending = queue.Queue(maxsize=1)
    pending.put_nowait("existing")
    processing.handle_normalization(extracted_event, internship_queue=pending)
    assert pending.get_nowait() == "existing"
    assert pending.empty()
    assert "normalized_internship" not in extracted_event["data"]


def test_normalization_configured_esco_failure_is_not_fallback(extracted_event, tmp_path):
    pending = queue.Queue()
    with pytest.raises(OSError):
        processing.handle_normalization(
            extracted_event, internship_queue=pending, esco_csv=tmp_path / "missing.csv",
        )
    assert pending.empty()
    assert "normalized_internship" not in extracted_event["data"]


def test_inplace_internship_interfaces_preserve_posting_metadata(monkeypatch):
    from normalization.normalize_internship import normalize_internship
    from vectorization import resume_vectorizer

    posting = {"title": " Intern ", "skills": ["JS"], "url": "https://example.com"}
    assert normalize_internship(posting) is None
    assert posting["title"] == "Intern"
    assert posting["skills"] == ["javascript"]
    assert posting["url"] == "https://example.com"
    assert posting["normalized"] is True
    with monkeypatch.context() as patch:
        from normalization import normalize_internship as normalizer
        patch.setattr(normalizer, "use_normalizer", Mock(side_effect=AssertionError("already normalized")))
        assert normalize_internship(posting) is None

    vector = np.eye(1, 384, dtype=np.float32)
    monkeypatch.setattr(resume_vectorizer, "embed_texts", lambda texts: np.repeat(vector, len(texts), axis=0))
    assert resume_vectorizer.vectorize_internship(posting) is None
    assert posting["vectors"]["sections"]["overall"] == vector[0].tolist()
    assert json.loads(json.dumps(posting)) == posting



@pytest.mark.parametrize("vector", [
    np.ones(383, dtype=np.float32),
    np.ones(385, dtype=np.float32),
    np.eye(1, 384, dtype=np.float64)[0],
    np.full(384, np.nan, dtype=np.float32),
    np.full(384, np.inf, dtype=np.float32),
    np.zeros(384, dtype=np.float32),
    np.ones(384, dtype=np.float32),
], ids=["short", "long", "float64", "nan", "infinite", "zero", "non-unit"])
def test_invalid_embedding_is_not_delivered(extracted_event, monkeypatch, vector):
    from vectorization import resume_vectorizer

    pending = queue.Queue()
    processing.handle_normalization(extracted_event, internship_queue=pending)
    completed = queue.Queue()
    monkeypatch.setattr(resume_vectorizer, "embed_texts", lambda texts: np.tile(vector, (len(texts), 1)))
    logger = Mock()
    monkeypatch.setattr(processing, "logger", logger)

    processing.handle_vectorization(pending.get_nowait(), result_queue=completed)

    assert completed.empty()
    assert logger.warning.call_args.args[1:] == (extracted_event["request_id"], "ValueError")
    logger.info.assert_called_once_with("Handling INTERNSHIP_VECTORIZATION event")


def test_model_failure_does_not_deliver(extracted_event, monkeypatch):
    from vectorization import resume_vectorizer

    pending = queue.Queue()
    processing.handle_normalization(extracted_event, internship_queue=pending)
    completed = queue.Queue()
    monkeypatch.setattr(resume_vectorizer, "embed_texts", Mock(side_effect=RuntimeError("private")))
    logger = Mock()
    monkeypatch.setattr(processing, "logger", logger)

    processing.handle_vectorization(pending.get_nowait(), result_queue=completed)

    assert completed.empty()
    assert logger.warning.call_args.args[1:] == (extracted_event["request_id"], "RuntimeError")
    logger.info.assert_called_once_with("Handling INTERNSHIP_VECTORIZATION event")


def test_completion_queue_retains_first_result_when_no_consumer_drains_it(extracted_event, monkeypatch):
    from vectorization import resume_vectorizer

    pending = queue.Queue()
    processing.handle_normalization(extracted_event, internship_queue=pending)
    result = pending.get_nowait()
    completed = queue.Queue(maxsize=1)
    vector = np.eye(1, 384, dtype=np.float32)
    monkeypatch.setattr(resume_vectorizer, "embed_texts", lambda texts: np.repeat(vector, len(texts), axis=0))
    logger = Mock()
    monkeypatch.setattr(processing, "logger", logger)

    processing.handle_vectorization(result, result_queue=completed)
    logger.reset_mock()
    processing.handle_vectorization({**result, "request_id": "overflow"}, result_queue=completed)

    assert completed.get_nowait()["request_id"] == result["request_id"]
    assert completed.empty()
    logger.info.assert_called_once_with("Handling INTERNSHIP_VECTORIZATION event")
    logger.warning.assert_called_once_with("Internship completion queue full: request_id=%s", "overflow")
