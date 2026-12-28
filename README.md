# Mock Tive Sender

Use this Streamlit app to demonstrate the Tive webhook flow end to end: submit a Tive payload, receive the API's durable-intake acknowledgment, then view the background worker's status and PAXAFE outputs.

## Quick demo

You need a running Integration API URL and its API key. The **Integration API URL** field is editable and defaults to the deployed API:

`https://paxafe-integration-api-xqge.onrender.com`

1. Change **Integration API URL** if using a different API. Enter the base URL only, without `/api/webhook/tive`.
2. Enter the API key for that API.
3. For a new valid event, click **Generate fresh valid reading**, then **Send current payload**.
4. For fixture coverage, click **Send all fixtures**. Each fixture is sent as an individual request.
5. Review the result table and expand an event to inspect its acknowledgment, processing status, error, and sensor/location output.

Expected results:

- A successful `HTTP 200` means the raw payload was durably accepted; it does **not** mean processing is complete.
- The background worker should move valid payloads to `processed` and show PAXAFE sensor and location outputs.
- Schema-invalid fixtures are accepted at intake, then move to `dead_letter`. Use the displayed error to identify the validation failure.
- Sending the same fixture again may return `duplicate` with the original event ID. This is expected idempotency behavior, not a new event.
- The sender polls for processing for up to 20 seconds. If an event is still pending, inspect it with `GET /api/events/{event_id}` on the Integration API.

The bundled fixture file is a wrapper: the sender submits each `payloads[].payload` object, not the entire JSON file as one webhook. To submit a new event instead of replaying an identical fixture, use **Generate fresh valid reading**; its timestamp and measurements change the payload.

## Run locally

Start the Integration API in one terminal (requires Docker and Docker Compose):

```sh
cd paxafe-integration-api
docker-compose up --build -d
```

In a second terminal, start the sender from the workspace root:

```sh
cd mock-tive-sender
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
INTEGRATION_API_URL=http://localhost:8000 streamlit run app.py
```

Open `http://localhost:8501`, set the Integration API URL to `http://localhost:8000`, and enter the local API key (`local-dev-key`). This key is for local development only.

Stop the Integration API with `docker-compose down` from `paxafe-integration-api`. This preserves the database volume.

## Deploy the sender on Render

Create a separate **Docker Web Service** for this project. If the sender is in a monorepo, set its Root Directory to `mock-tive-sender`. Set:

| Variable | Value |
|---|---|
| `INTEGRATION_API_URL` | Integration API base URL, e.g. `https://paxafe-integration-api-xqge.onrender.com` |

Set `INTEGRATION_API_URL` to choose the URL prefilled in the app; it defaults to the deployed API URL shown above. Render supplies `PORT`. Open the deployed sender URL and enter the base URL and Integration API key. The key is used for requests in the active session and is not configured as a sender environment variable.

## Troubleshooting

- **HTTP 401:** Check that the key belongs to the target Integration API.
- **Connection error:** Confirm the API URL is reachable and that `/health` responds.
- **`duplicate`:** The exact payload was already accepted. Generate a fresh reading to create a new event.
- **`dead_letter`:** Intake succeeded, but the payload failed processing validation. Correct the payload and submit it as a new event.
- **Still pending:** Background processing may take longer than the sender's 20-second polling window. Inspect the event by ID through the Integration API.

The sender posts to `POST /api/webhook/tive` and uses the API key for the URL currently entered in the UI. Only use a trusted Integration API destination: the entered URL receives the API key and payloads.

## Tests

From this directory:

```sh
python3 -m pip install -r requirements-dev.txt
python3 -m pytest -q
```
