# Local Runbook: Backend, Ngrok, and Twilio

This runbook explains how to run the backend locally, expose it with ngrok, and wire the Twilio phone number so the voice call flow reaches the local FastAPI app.

## Goal

Run the voice expense backend on your machine, expose it on the public internet through ngrok, and connect your Twilio number to the backend webhooks so you can place a call and save expenses from speech.

## Project Structure

- Backend source lives in [`backend/app`](./app)
- Backend tests live in [`backend/tests`](./tests)
- Startup entrypoint is [`backend/app/main.py`](./app/main.py)
- Voice routes are in [`backend/app/api/voice_expenses.py`](./app/api/voice_expenses.py)
- Parsing logic is in [`backend/app/voice/parser.py`](./app/voice/parser.py)
- Call/expense business logic is in [`backend/app/voice/services.py`](./app/voice/services.py)
- ORM models are in [`backend/app/voice/models.py`](./app/voice/models.py)

## What the Local Flow Looks Like

1. FastAPI starts on port `8000`.
2. ngrok forwards a public HTTPS URL to `http://localhost:8000`.
3. Twilio points the phone number webhook to the ngrok URL.
4. A call hits `/api/v1/voice/twilio/incoming`.
5. Twilio follows the TwiML response to `/api/v1/voice/twilio/speech`.
6. The backend parses the transcript and either:
   - asks for confirmation
   - saves a pending `add` when the caller wraps up
   - ends the call
7. For `update` and `delete`, the backend waits for explicit confirmation.

## Prerequisites

Install these first:

- Python 3.13 or compatible Python 3.12+
- `pip`
- ngrok
- A Twilio account with a phone number
- Docker Desktop if you want to run Postgres or supporting containers

## Ngrok Authtoken

If you use ngrok, set the authtoken once on your machine.

Use a placeholder in documentation and scripts:

```powershell
ngrok config add-authtoken <your-ngrok-authtoken>
```

Do not commit the token to the repository.

If a real token was shared anywhere, rotate it before continuing.

### How to get the ngrok token

1. Sign in to your ngrok account.
2. Open the ngrok dashboard.
3. Go to the authtoken or setup page.
4. Copy the authtoken shown there.
5. Run:

```powershell
ngrok config add-authtoken <your-ngrok-authtoken>
```

ngrok stores that token in your local config so you do not need to pass it every time.

## Environment Variables

The backend reads configuration from `.env` and the process environment.

Minimum local variables:

```env
OPENAI_API_KEY=your_openai_key
DATABASE_URL=sqlite:///./local_dev.db
```

Optional variables used by the wider project:

```env
OPENAI_MODEL=gpt-4o
REDIS_URL=redis://localhost:6379
DEV_BYPASS_AUTH=true
```

## Important Note About Secrets

Do not commit real API keys or Twilio credentials into source control.

If you already pasted real secrets into a local `.env`, rotate them before sharing the repository.

### How to get the Twilio tokens

You typically need two Twilio values for local testing:

- `Account SID`
- `Auth Token`

To get them:

1. Sign in to the Twilio Console.
2. Open the main dashboard.
3. Copy your `Account SID` and `Auth Token` from the account info panel.
4. Keep the `Auth Token` private. Do not commit it to source control.

If you later add Twilio API calls or programmatic setup, store those values in local environment variables or a secret manager.

## Local Mode Option 1: SQLite

This is the simplest way to run the backend locally.

### Step 1: Create a virtual environment

```powershell
python -m venv .venv
```

### Step 2: Activate it

```powershell
.venv\Scripts\Activate.ps1
```

### Step 3: Install dependencies

```powershell
pip install -r requirements.txt
```

### Step 4: Set the database URL for local SQLite

```powershell
$env:DATABASE_URL="sqlite:///./local_dev.db"
$env:OPENAI_API_KEY="your_openai_key"
```

### Step 5: Start FastAPI

```powershell
python -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

### Step 6: Verify the app

Open:

- `http://127.0.0.1:8000/health`
- `http://127.0.0.1:8000/docs`

## Local Mode Option 2: Postgres

Use this if you want the local backend to behave closer to production.

### Step 1: Start Postgres

If your project has a Docker Compose file at the repo root, start the stack from there.

### Step 2: Point `DATABASE_URL` to Postgres

Example:

```powershell
$env:DATABASE_URL="postgresql+psycopg://user:password@localhost:5432/voice_expense_tracker"
```

### Step 3: Start FastAPI

```powershell
python -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

### Step 4: Check the tables

You can inspect tables with psql or your preferred SQL client.

## How ngrok Fits In

Twilio cannot call `localhost` directly. ngrok exposes your local FastAPI server to the public internet over HTTPS.

The forwarding looks like this:

```text
https://stole-ajar-harmonica.ngrok-free.dev  ->  http://localhost:8000
```

If ngrok is running, all requests sent to the public HTTPS URL are tunnelled to your local app on port `8000`.

## Start ngrok

Run:

```powershell
ngrok http 8000
```

ngrok will print a forwarding URL. Use the HTTPS one.

If you have a reserved domain, it may look like:

```text
https://stole-ajar-harmonica.ngrok-free.dev
```

If you do not have a reserved domain, ngrok may give you a different URL each time you restart it. In that case, update Twilio every time the URL changes.

## Where To Put The ngrok URL

Use the ngrok HTTPS URL in Twilio, not `localhost`.

Base URL:

```text
https://stole-ajar-harmonica.ngrok-free.dev
```

Webhook URL:

```text
https://stole-ajar-harmonica.ngrok-free.dev/api/v1/voice/twilio/incoming
```

The backend itself generates the follow-up webhook URLs for `/speech` and `/confirm` in TwiML, so the primary Twilio portal setting normally only needs the `/incoming` endpoint.

## End-to-End Local Example

Use this exact sequence when testing the full voice flow locally.

### 1. Start the backend

```powershell
cd C:\Users\agniv\OneDrive\Desktop\Voice_Enabled_Expense_Tracker\backend
$env:OPENAI_API_KEY="test"
$env:DATABASE_URL="sqlite:///./local_dev.db"
python -m uvicorn app.main:app --reload
```

### 2. Start ngrok

```powershell
ngrok config add-authtoken <your-ngrok-authtoken>
ngrok http 8000
```

### 3. Copy the HTTPS forwarding URL

Example:

```text
https://stole-ajar-harmonica.ngrok-free.dev
```

This public URL forwards to:

```text
http://localhost:8000
```

### 4. Update Twilio

Set the Twilio phone number voice webhook to:

```text
https://stole-ajar-harmonica.ngrok-free.dev/api/v1/voice/twilio/incoming
```

### 5. Place a test call

Say:

```text
Add 250 for groceries yesterday
```

or the wrap-up version:

```text
Add 250 for groceries yesterday, that's all.
```

### 6. Confirm the result

Check the backend logs and the local database rows.

## Twilio Webhook Setup

Use the Twilio Console to point your phone number to the ngrok endpoint.

### Step 1: Open your Twilio phone number

In the Twilio Console:

- Go to **Phone Numbers**
- Go to **Manage**
- Open **Active numbers**
- Select the phone number you want to use

### Step 2: Configure Voice

Find the **Voice Configuration** section.

Set the webhook for incoming calls:

- **A call comes in**
- Choose **Webhook**
- Method: `POST`
- URL:

```text
https://stole-ajar-harmonica.ngrok-free.dev/api/v1/voice/twilio/incoming
```

### Step 3: Save the configuration

Click **Save**.

### Step 4: Test the number

Call the Twilio number from your phone and speak a command such as:

```text
Add 250 for groceries yesterday
```

The expected sequence is:

1. Twilio hits `/incoming`
2. Twilio follows the returned TwiML to `/speech`
3. The backend parses the transcript
4. The backend either:
   - asks for confirmation
   - auto-saves a pending add on a wrap-up phrase
   - ends the call
5. If needed, Twilio hits `/confirm`

## Backend Webhook Routes

These are the routes that matter for the voice flow:

- `POST /api/v1/voice/twilio/incoming`
- `GET|POST /api/v1/voice/twilio/speech`
- `GET|POST /api/v1/voice/twilio/confirm`

### `/incoming`

This is the call entrypoint.

What it does:
- creates or reuses a call session
- returns the first TwiML prompt
- asks the user to speak an expense command

### `/speech`

This receives the speech transcript from Twilio.

What it does:
- reads `SpeechResult`
- parses the transcript
- handles add/update/delete/list/summary/end intents
- decides whether to prompt for confirmation or end the call

### `/confirm`

This receives the confirmation reply.

What it does:
- accepts `yes`, `confirm`, `okay`, `1`, and similar variants
- applies the pending action if confirmation is positive
- sends the next TwiML response

## How Expense Saving Works

The backend saves an expense when all of the following are true:

1. The transcript is understood as an `add` command.
2. The command is stored as pending.
3. The caller confirms, or the caller ends the call and the pending action is `add`.
4. The service layer writes the row through SQLAlchemy.

### Auto-save behavior

If the caller says a wrap-up phrase like:

- `that's all`
- `thank you`
- `done`
- `bye`

and there is a pending `add`, the backend auto-saves it and ends the call.

### Confirmation behavior

If the pending action is:

- `update`
- `delete`

then wrap-up phrases do **not** auto-apply the change.
The caller must still say `yes`.

## Where To Replace The ngrok URL

If your ngrok domain changes, update it here:

### In Twilio Console

Replace the webhook URL under the Twilio phone number voice configuration:

```text
https://old-domain.ngrok-free.dev/api/v1/voice/twilio/incoming
```

with:

```text
https://new-domain.ngrok-free.dev/api/v1/voice/twilio/incoming
```

### In your local notes or docs

Search for the old ngrok domain in:

- markdown docs
- setup notes
- deployment notes
- any manual test scripts

### In code

The current backend uses `request.base_url` to build the follow-up TwiML URLs, so the app does not need a hardcoded ngrok URL for `/speech` and `/confirm`.

That means most of the time you only update Twilio, not the backend code.

## How To Validate It Is Working

After starting the app and ngrok:

### Check the backend health

```text
http://127.0.0.1:8000/health
```

### Check the public ngrok URL

```text
https://stole-ajar-harmonica.ngrok-free.dev
```

### Call the Twilio number and say

```text
Add 250 for groceries yesterday
```

Expected log flow:

1. Twilio incoming webhook received
2. Call session created
3. Transcript parsed
4. Pending add stored
5. Confirmation received or add auto-saved on wrap-up
6. Expense saved to the database

## Inspecting Data

### SQLite

If you are using `local_dev.db`, inspect it with:

```powershell
python inspect_db.py
```

Or query it directly:

```powershell
python -c "import sqlite3; conn=sqlite3.connect('local_dev.db'); print(conn.execute('select id, amount, category, expense_date, source, call_id from voice_expenses order by id desc limit 10').fetchall())"
```

### Postgres

If you are using Postgres:

```sql
select * from voice_call_logs order by id desc limit 10;
select * from voice_expenses order by id desc limit 10;
```

## Troubleshooting

### 404 on `/incoming`

Likely causes:
- Twilio webhook URL is wrong
- ngrok is pointing to the wrong port
- the backend is not running

### 405 on `/speech`

Likely causes:
- Twilio is calling the wrong HTTP method
- the TwiML points to a stale webhook
- the backend is returning old cached behavior

### Call does not end

Likely causes:
- the running container is old
- the Twilio number is still using an outdated webhook
- the TwiML response is not the latest version

### Expense does not save

Likely causes:
- the transcript did not parse as `add`
- the caller did not confirm
- the caller ended the call with pending `update` or `delete`

## Recommended Local Start Order

1. Start the backend on `localhost:8000`
2. Verify `/health`
3. Start ngrok on port `8000`
4. Copy the ngrok HTTPS URL
5. Update the Twilio phone number webhook to `/api/v1/voice/twilio/incoming`
6. Call the Twilio number
7. Check logs and database rows

## Minimal Example Test Phrase

Use this phrase to test the common expense flow:

```text
Add 250 for groceries yesterday
```

Use this phrase to test auto-save on end:

```text
That's all, thank you.
```

Use this phrase to test that update/delete still require confirmation:

```text
Update expense 1 to 300 for groceries
```

## Final Notes

- Use the ngrok HTTPS URL in Twilio.
- Keep Twilio’s main voice webhook pointed at `/api/v1/voice/twilio/incoming`.
- Let the backend generate `/speech` and `/confirm` via TwiML.
- Auto-save only applies to pending `add`.
- `update` and `delete` stay explicit for safety.


##############################IMPORTANT#################################

![alt text](image-1.png)