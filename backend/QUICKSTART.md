# Quickstart

One-page startup for the voice expense backend with Docker Compose, ngrok, and Twilio.

## 1. Start the stack

```powershell
cd C:\Users\agniv\voice_enabled_expense_tracker
docker compose up --build
```

This starts:

- FastAPI backend on `http://127.0.0.1:8000`
- React frontend on `http://127.0.0.1:5173`
- Postgres on `127.0.0.1:5432`
- Redis on `127.0.0.1:6379`

## 2. Set ngrok authtoken

```powershell
ngrok config add-authtoken <your-ngrok-authtoken>
```

Get it from your ngrok dashboard, then keep it local only.

## 3. Start ngrok

```powershell
ngrok http 8000
```

Use the HTTPS forwarding URL shown by ngrok.

Example:

```text
https://stole-ajar-harmonica.ngrok-free.dev
```

This forwards to:

```text
http://localhost:8000
```

## 4. Set the Twilio webhook

In the Twilio Console, set your phone number voice webhook to:

```text
https://stole-ajar-harmonica.ngrok-free.dev/api/v1/voice/twilio/incoming
```

## 5. Make a test call

Say:

```text
Add 250 for groceries yesterday
```

Wrap-up phrases like:

```text
That's all, thank you.
```

will auto-save a pending add and end the call.

## 6. Check data

```powershell
docker compose exec postgres psql -U user -d voice_expense_tracker
```

Then run:

```sql
\dt
SELECT * FROM voice_call_logs ORDER BY id DESC LIMIT 10;
SELECT * FROM voice_expenses ORDER BY id DESC LIMIT 10;
```

Or look at:

- Postgres data in the `postgres_data` Docker volume
- backend logs with:

```powershell
docker compose logs -f backend
```

LLM parsing is controlled from `docker-compose.yml` with:

- `LLM_PARSER_ENABLED`
- `LLM_PARSER_MODEL`
- `LLM_PARSER_CONFIDENCE_THRESHOLD`
- `LLM_PARSER_MIN_CONFIDENCE`

## Webhook Routes

- `POST /api/v1/voice/twilio/incoming`
- `GET|POST /api/v1/voice/twilio/speech`
- `GET|POST /api/v1/voice/twilio/confirm`

## Notes

- `add` can auto-save at end-of-call
- `update` and `delete` still require explicit confirmation
- never commit ngrok or Twilio secrets into the repo
