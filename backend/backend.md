# Backend Plan: Voice-Call Expense Tracker

## Goal
Build a Python FastAPI backend that can receive voice-call webhooks, understand expense commands, and store, update, or delete expense data in Postgres. The backend should run locally first and later deploy cleanly to Railway.

## Core Responsibilities
- Receive inbound call webhooks from the telephony provider
- Handle speech-to-text results and parse expense commands
- Confirm ambiguous actions before writing to the database
- Store, update, delete, and query expenses
- Expose REST APIs for the React portal
- Track call logs, transcripts, parsing results, and errors
- Support local development and production deployment with the same codebase

## MVP Scope
Start with these actions only:
- Add expense
- Update expense
- Delete expense
- List recent expenses
- Show monthly summary

Keep the first version single-user if possible. Multi-user support can be added later if needed.

## Suggested Tech Stack
- FastAPI
- Uvicorn
- SQLAlchemy or SQLModel
- Alembic for migrations
- Postgres
- Pydantic settings for config
- Pytest for testing
- Twilio or a similar telephony provider
- Ngrok for local webhook testing

## High-Level Flow
1. User calls the dedicated number.
2. Telephony provider hits the backend webhook.
3. Backend greets the caller and asks for the expense command.
4. Speech is transcribed to text.
5. Backend parses the text into an intent.
6. Backend asks for confirmation when needed.
7. On confirmation, backend writes to Postgres.
8. Backend responds with success or a follow-up prompt.

## Main Backend Components

### API Layer
Expose REST endpoints for the portal:
- `GET /health`
- `GET /expenses`
- `POST /expenses`
- `GET /expenses/{id}`
- `PATCH /expenses/{id}`
- `DELETE /expenses/{id}`
- `GET /summary/monthly`
- `GET /calls`
- `GET /calls/{id}`

Voice provider endpoints:
- `POST /api/v1/voice/twilio/incoming`
- `GET|POST /api/v1/voice/twilio/speech`
- `GET|POST /api/v1/voice/twilio/confirm`
- `POST /api/v1/voice/calls`
- `POST /api/v1/voice/calls/{call_id}/utterances`

### Service Layer
Keep business logic out of the route handlers:
- Expense service
- Call flow service
- Parser service
- Summary logic in the voice service

### Parser Layer
Convert natural language into structured data.

Examples:
- "Add 250 for groceries yesterday"
- "Delete my last expense"
- "Update the coffee expense to 180"

Parser output should include:
- intent: `add` | `update` | `delete` | `list` | `summary`
- amount
- category
- date
- note
- target expense id if applicable
- confidence

### Database Layer
Use Postgres with migrations from the start.

## Suggested Data Model

### `users`
- `id`
- `phone_number`
- `name`
- `created_at`
- `updated_at`

### `expenses`
- `id`
- `user_id`
- `amount`
- `currency`
- `category`
- `description`
- `expense_date`
- `source` (`call`, `portal`, `manual`)
- `created_at`
- `updated_at`

### `calls`
- `id`
- `user_id`
- `phone_number`
- `provider_call_id`
- `transcript`
- `parsed_intent`
- `status`
- `error_message`
- `created_at`

### `expense_events`
- `id`
- `expense_id`
- `action` (`create`, `update`, `delete`)
- `payload_before`
- `payload_after`
- `created_at`

## Folder Structure Suggestion
```text
backend/
  app/
    main.py
    config/
      settings.py
    database/
      base.py
      session.py
    api/
      voice_expenses.py
    voice/
      __init__.py
      models.py
      parser.py
      services.py
  tests/
```

## Voice Call Design

### Incoming Call
- Greeting
- Ask what the user wants to do
- Prompt the caller to speak naturally

### Speech Input
- Transcribe the audio
- Extract intent and fields
- If fields are missing, ask a follow-up question

### Confirmation
- Repeat the interpreted command back to the caller
- Example: "You want to add 250 rupees for groceries dated yesterday. Is that correct?"
- If yes, commit to DB
- If no, ask for correction

### Error Handling
- If transcription is unclear, ask the user to repeat
- If the parser confidence is low, ask a clarifying question
- If DB write fails, log it and notify the user politely

## Parsing Rules for MVP
Start simple and deterministic.

Supported patterns:
- "add [amount] for [category]"
- "spent [amount] on [category]"
- "delete last expense"
- "update expense [id]"
- "change [category] expense to [amount]"

Useful helpers:
- amount extraction
- relative date parsing
- category normalization
- keyword-based action detection

## API Behavior

### Expense Creation
- Validate amount greater than zero
- Normalize category
- Convert natural language date to actual date
- Store source as `call` or `portal`
- Return created record

### Expense Update
- Accept partial updates
- Store previous and updated values in `expense_events`
- Reject invalid IDs

### Expense Delete
- Prefer soft delete if you want auditability
- Otherwise delete only after confirmation

### Summary
Return totals by:
- day
- week
- month
- category

## Authentication and Security
- If the portal is single-user for now, you can defer full auth briefly
- If multi-user, add login and phone-number association early
- Verify telephony provider webhook signatures
- Store secrets in environment variables only
- Add rate limiting to public endpoints
- Validate all user input with Pydantic

## Environment Variables
- `DATABASE_URL`
- `APP_ENV`
- `SECRET_KEY`
- `TWILIO_ACCOUNT_SID`
- `TWILIO_AUTH_TOKEN`
- `TWILIO_PHONE_NUMBER`
- `OPENAI_API_KEY` if you use an LLM for parsing
- `CORS_ORIGINS`

## Local Development Setup
1. Run Postgres locally or via Docker.
2. Start FastAPI with reload.
3. Run migrations.
4. Expose local webhook URLs using ngrok.
5. Point the telephony provider to the ngrok URL.
6. Make a real test call.
7. Verify DB writes and portal updates.

## Testing Checklist

### Unit Tests
- Parser extraction
- Date parsing
- Amount normalization
- Summary calculations

### API Tests
- Create expense
- Update expense
- Delete expense
- List expenses
- Summary endpoint

### Integration Tests
- Incoming call webhook
- Speech callback
- Confirmation flow
- Failure recovery

## Deployment to Railway
- Deploy FastAPI app as a web service
- Deploy Postgres as a managed service
- Use Railway environment variables for secrets
- Run Alembic migrations on deploy
- Set the production webhook URLs in the telephony provider dashboard
- Enable CORS for the frontend domain

## Logging and Observability
- Log every call session
- Log parsed intent and confidence
- Log DB failures and webhook errors
- Record timestamps for every state transition

## MVP Build Order
1. Create FastAPI project and Postgres connection
2. Add expense CRUD endpoints
3. Add call log schema
4. Implement parser service
5. Add voice webhook flow
6. Add confirmation logic
7. Add tests
8. Deploy to Railway

## Future Enhancements
- Multi-user support
- Budget alerts
- Category auto-suggestions
- Expense charts
- CSV export
- Recurring expenses
- Natural conversation mode
