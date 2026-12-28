import json
import os
from typing import Any

import streamlit as st

from client import (
    IntegrationApiError,
    generate_valid_reading,
    load_samples,
    make_result_rows,
    parse_payload,
    send_payload,
    validate_base_url,
    wait_for_events,
)

st.set_page_config(page_title="Mock Tive Sender", page_icon="📡", layout="wide")
st.title("Mock Tive Sender")
st.caption("Generate Tive readings or replay supplied fixtures against the Integration API.")

default_base_url = os.getenv(
    "INTEGRATION_API_URL",
    "https://paxafe-integration-api-xqge.onrender.com",
).rstrip("/")
base_url = st.text_input(
    "Integration API URL",
    value=default_base_url,
    help="Enter the API base URL only, without /api/webhook/tive. Your API key will be sent to this URL.",
)

api_key = st.text_input(
    "Integration API key",
    type="password",
    help="Used only for requests from this session; it is not written to disk or shown in results.",
)

samples = load_samples()
sample_names = [sample["name"] for sample in samples]
selected_name = st.selectbox("Sample fixture", sample_names)
selected_sample = next(sample for sample in samples if sample["name"] == selected_name)

if "payload_json" not in st.session_state:
    st.session_state["payload_json"] = json.dumps(selected_sample["payload"], indent=2)

load_column, generate_column = st.columns(2)
if load_column.button("Load selected fixture", use_container_width=True):
    st.session_state["payload_json"] = json.dumps(selected_sample["payload"], indent=2)
if generate_column.button("Generate fresh valid reading", use_container_width=True):
    st.session_state["payload_json"] = json.dumps(generate_valid_reading(), indent=2)

payload_text = st.text_area(
    "Editable JSON payload",
    key="payload_json",
    height=420,
    help="You can edit the JSON to exercise validation and DLQ scenarios.",
)

send_column, send_all_column = st.columns(2)
send_current = send_column.button("Send current payload", type="primary", use_container_width=True)
send_all = send_all_column.button("Send all fixtures", use_container_width=True)


def show_results(rows: list[dict[str, Any]]) -> None:
    st.subheader("Send results")
    st.dataframe(
        [
            {key: value for key, value in row.items() if key not in {"sensor_output", "location_output"}}
            for row in rows
        ],
        use_container_width=True,
        hide_index=True,
    )
    for row in rows:
        with st.expander(f"{row['sample']} — event {row['event_id']}"):
            st.json(
                {
                    "intake": {
                        "http_status": row["http_status"],
                        "status": row["intake"],
                        "event_id": row["event_id"],
                    },
                    "processing": {
                        "status": row["processing"],
                        "attempts": row["attempts"],
                        "error": row["error"],
                    },
                    "sensor_output": row["sensor_output"],
                    "location_output": row["location_output"],
                }
            )


if send_current or send_all:
    if not api_key:
        st.error("Enter the Integration API key before sending.")
    else:
        try:
            if send_current:
                payloads = [(selected_name, parse_payload(payload_text))]
            else:
                payloads = [(sample["name"], sample["payload"]) for sample in samples]
        except (json.JSONDecodeError, ValueError, RecursionError) as error:
            st.error(f"Payload is not valid JSON: {error}")
            payloads = []

        if payloads:
            submissions = []
            with st.spinner("Sending payloads and waiting for background processing..."):
                try:
                    base_url = validate_base_url(base_url)
                    for name, payload in payloads:
                        response = send_payload(base_url, api_key, payload)
                        body = response["body"]
                        acknowledgement = body if isinstance(body, dict) else {"response": body}
                        submissions.append(
                            {
                                "name": name,
                                "http_status": response["http_status"],
                                "acknowledgement": acknowledgement,
                            }
                        )
                    event_ids = {
                        submission["acknowledgement"]["event_id"]
                        for submission in submissions
                        if isinstance(submission["acknowledgement"].get("event_id"), int)
                    }
                    events = wait_for_events(base_url, api_key, event_ids) if event_ids else {}
                    rows = make_result_rows(submissions, events)
                    st.session_state["last_results"] = rows
                except IntegrationApiError as error:
                    st.error(str(error))
                except ValueError as error:
                    st.error(f"Invalid Integration API URL or payload: {error}")

if "last_results" in st.session_state:
    show_results(st.session_state["last_results"])

st.caption(
    "A successful HTTP 200 confirms durable intake. Processing can finish later; "
    "schema-invalid fixtures are expected to appear in the dead-letter queue."
)
