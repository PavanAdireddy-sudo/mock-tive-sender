import copy
import json
from datetime import datetime, timezone

import pytest

from client import (
    TIVE_VALIDATOR,
    generate_valid_reading,
    load_samples,
    make_result_rows,
    parse_payload,
    validate_base_url,
)


def test_generated_reading_is_fresh_and_does_not_mutate_fixture():
    baseline = copy.deepcopy(load_samples()[0]["payload"])

    generated = generate_valid_reading()

    TIVE_VALIDATOR.validate(generated)
    assert baseline == load_samples()[0]["payload"]
    assert generated["EntryTimeEpoch"] >= int(
        datetime(2020, 1, 1, tzinfo=timezone.utc).timestamp() * 1000
    )
    assert generated["EntryTimeUtc"].endswith("Z")
    assert 2 <= generated["Temperature"]["Celsius"] <= 8
    assert generated["Temperature"]["Fahrenheit"] == round(
        generated["Temperature"]["Celsius"] * 9 / 5 + 32,
        2,
    )


def test_payload_source_and_url_validation():
    assert validate_base_url(" https://example.test/ ") == "https://example.test"
    with pytest.raises(ValueError):
        validate_base_url("file:///etc/passwd")
    with pytest.raises(ValueError):
        validate_base_url("https://user:secret@example.test")
    with pytest.raises(ValueError):
        validate_base_url("https://example.test/?token=secret")


def test_payload_parser_rejects_nonstandard_and_ambiguous_json():
    for text in ('{"value": NaN}', '{"value": 1e9999}', '{"value": 1, "value": 2}'):
        with pytest.raises(ValueError):
            parse_payload(text)


def test_results_match_acknowledgment_to_processed_event():
    submissions = [
        {
            "name": "Reading",
            "http_status": 200,
            "acknowledgement": {
                "event_id": 17,
                "status": "accepted",
            },
        }
    ]
    events = {
        17: {
            "id": 17,
            "status": "processed",
            "attempts": 1,
            "last_error": None,
            "sensor_output": {"temperature": 4.5},
            "location_output": {"latitude": 40},
        }
    }

    row = make_result_rows(submissions, events)[0]

    assert row["processing"] == "processed"
    assert row["sensor_output"] == {"temperature": 4.5}
    assert row["location_output"] == {"latitude": 40}
