"""HTTP routes for expense CRUD, voice sessions, and Twilio webhooks.

This router keeps request/response handling in one place and delegates the
actual business decisions to the service layer.
"""

from datetime import date
from decimal import Decimal
import logging
import json
from html import escape
from urllib.parse import parse_qs

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.auth import get_current_user
from app.auth.accounts import resolve_user_for_phone
from app.auth.models import User
import app.database.session as db_session
from app.voice.services import expense_service, voice_flow_service, _is_confirmation_phrase, _parse_confidence
from app.voice.services import _normalize_confirmation_text


router = APIRouter(tags=["Voice Expenses"])
logger = logging.getLogger(__name__)


class ExpenseCreate(BaseModel):
    # Payload used by the portal or tests to create an expense directly.
    amount: str = Field(pattern=r"^\d+(\.\d{1,2})?$")
    category: str
    description: str | None = None
    expense_date: str
    currency: str = "INR"
    source: str = "portal"


class ExpenseUpdate(BaseModel):
    # Partial update payload for portal edit flows.
    amount: str | None = Field(default=None, pattern=r"^\d+(\.\d{1,2})?$")
    category: str | None = None
    description: str | None = None
    expense_date: str | None = None
    currency: str | None = None


class CallStartRequest(BaseModel):
    # Minimal request used to create a call session from the portal or tests.
    caller_number: str


class VoiceTextRequest(BaseModel):
    # Generic transcript container used by the conversational voice endpoint.
    transcript: str
    confirmed: bool = False


def get_db():
    # Route-local DB dependency so each request gets its own SQLAlchemy session.
    db = db_session.SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _expense_to_dict(expense) -> dict:
    # Convert ORM rows into JSON-safe response objects.
    return {
        "id": expense.id,
        "user_id": expense.user_id,
        "amount": str(expense.amount),
        "currency": expense.currency,
        "category": expense.category,
        "description": expense.description,
        "expense_date": expense.expense_date.isoformat(),
        "source": expense.source,
        "call_id": expense.call_id,
        "created_at": expense.created_at.isoformat() if expense.created_at else None,
        "updated_at": expense.updated_at.isoformat() if expense.updated_at else None,
    }


def _call_to_dict(call) -> dict:
    # Expose the current call state for debugging and future history views.
    return {
        "id": call.id,
        "user_id": call.user_id,
        "provider_call_id": call.provider_call_id,
        "caller_number": call.caller_number,
        "transcript": call.transcript,
        "parsed_intent": call.parsed_intent,
        "parser_source": call.parser_source,
        "parsed_payload": json.loads(call.parsed_payload) if call.parsed_payload else None,
        "status": call.status,
        "pending_action": call.pending_action,
        "pending_payload": json.loads(call.pending_payload) if call.pending_payload else None,
        "created_at": call.created_at.isoformat() if call.created_at else None,
        "updated_at": call.updated_at.isoformat() if call.updated_at else None,
    }


async def _read_twilio_form(request: Request) -> dict[str, str]:
    # Twilio sends x-www-form-urlencoded payloads, so this helper turns the raw
    # body plus query params into a single dictionary.
    raw_body = await request.body()
    parsed = parse_qs(raw_body.decode("utf-8"))
    data = {key: values[0] for key, values in parsed.items()}
    for key, value in request.query_params.items():
        data.setdefault(key, value)
    return data


def _twiml_response(
    message: str,
    action_url: str | None = None,
    gather_prompt: str | None = None,
    hangup: bool = False,
) -> Response:
    # Build a small TwiML document so Twilio can continue the call flow.
    lines = ['<?xml version="1.0" encoding="UTF-8"?>', "<Response>"]
    if message:
        lines.append(f"<Say>{escape(message)}</Say>")
    if action_url and gather_prompt:
        lines.append(
            "<Gather "
            'input="speech" '
            'method="POST" '
            f'action="{escape(action_url)}" '
            'speechTimeout="auto">'
        )
        lines.append(f"<Say>{escape(gather_prompt)}</Say>")
        lines.append("</Gather>")
    if hangup:
        lines.append("<Hangup/>")
    lines.append("</Response>")
    return Response(content="".join(lines), media_type="application/xml")


def _twiml_gather_command(message: str = "Please tell me your expense command.") -> Response:
    # Initial prompt shown after the call is connected.
    return _twiml_response(
        message="",
        action_url="",
        gather_prompt=message,
    )


def _twiml_gather_confirmation(message: str) -> Response:
    # Confirmation prompt used when the backend needs a yes/no answer.
    return _twiml_response(
        message=message,
        action_url="",
        gather_prompt="Say yes to confirm or no to cancel.",
    )


@router.post("/expenses")
def create_expense(
    payload: ExpenseCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    # Direct portal/API route for creating an expense row.
    logger.info(
        "Portal expense create request received "
        f"category={payload.category} amount={payload.amount} "
        f"expense_date={payload.expense_date} source={payload.source}",
    )
    expense = expense_service.create_expense(
        db,
        user_id=current_user.id,
        amount=Decimal(payload.amount),
        category=payload.category,
        expense_date=date.fromisoformat(payload.expense_date),
        description=payload.description,
        currency=payload.currency,
        source=payload.source,
    )
    logger.info(
        "Expense saved to database "
        f"expense_id={expense.id} category={expense.category} "
        f"amount={expense.amount} source={expense.source}",
    )
    return _expense_to_dict(expense)


@router.get("/expenses")
def list_expenses(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    # Return all active expenses newest-first.
    return [_expense_to_dict(expense) for expense in expense_service.list_expenses(db, user_id=current_user.id)]


@router.get("/expenses/{expense_id}")
def get_expense(expense_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    # Fetch one expense by primary key.
    expense = expense_service.get_expense(db, expense_id, user_id=current_user.id)
    if not expense:
        raise HTTPException(status_code=404, detail="Expense not found")
    return _expense_to_dict(expense)


@router.patch("/expenses/{expense_id}")
def update_expense(
    expense_id: int,
    payload: ExpenseUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    # Normalize partial updates before handing them to the service layer.
    changes = payload.model_dump(exclude_unset=True)
    if "amount" in changes and changes["amount"] is not None:
        changes["amount"] = Decimal(changes["amount"])
    if "expense_date" in changes and changes["expense_date"] is not None:
        changes["expense_date"] = date.fromisoformat(changes["expense_date"])
    expense = expense_service.update_expense(db, expense_id, user_id=current_user.id, **changes)
    if not expense:
        raise HTTPException(status_code=404, detail="Expense not found")
    return _expense_to_dict(expense)


@router.delete("/expenses/{expense_id}")
def delete_expense(expense_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    # Soft delete removes the row from normal queries while preserving history.
    if not expense_service.delete_expense(db, expense_id, user_id=current_user.id):
        raise HTTPException(status_code=404, detail="Expense not found")
    return {"status": "deleted", "expense_id": expense_id}


@router.get("/summary/monthly")
def monthly_summary(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    # Frontend-friendly monthly summary with total, category, and day buckets.
    summary = expense_service.summary(db, user_id=current_user.id)
    return {
        "total_amount": f"{summary['total_amount']:.2f}",
        "currency": summary["currency"],
        "by_category": {key: f"{value:.2f}" for key, value in summary["by_category"].items()},
        "by_day": {key: f"{value:.2f}" for key, value in summary["by_day"].items()},
    }


@router.post("/voice/calls")
def start_call(
    payload: CallStartRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    # Create a backend call session before transcript processing starts.
    logger.info(f"Voice call session requested caller_number={payload.caller_number}")
    call = voice_flow_service.start_call(db, payload.caller_number, user_id=current_user.id)
    logger.info(
        f"Voice call session created call_id={call.id} status={call.status} "
        f"caller_number={call.caller_number}",
    )
    return {
        "call_id": call.id,
        "status": call.status,
        "message": "Welcome. Tell me your expense command.",
    }


@router.post("/voice/calls/{call_id}/utterances")
def process_utterance(
    call_id: int,
    payload: VoiceTextRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    # Conversational API used by the portal or voice workflow to feed the
    # transcript into parsing and confirmation logic.
    call = voice_flow_service.get_call(db, call_id, user_id=current_user.id)
    if not call:
        raise HTTPException(status_code=404, detail="Call not found")
    return voice_flow_service.process_transcript(
        db=db,
        call_id=call_id,
        transcript=payload.transcript,
        confirmed=payload.confirmed,
    )


@router.get("/calls")
def list_calls(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    # Useful for debugging and future call history screens.
    return [_call_to_dict(call) for call in voice_flow_service.list_calls(db, user_id=current_user.id)]


@router.get("/calls/{call_id}")
def get_call(call_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    # Inspect a single call session.
    call = voice_flow_service.get_call(db, call_id, user_id=current_user.id)
    if not call:
        raise HTTPException(status_code=404, detail="Call not found")
    return _call_to_dict(call)


@router.post("/voice/twilio/incoming")
async def twilio_incoming(request: Request, db: Session = Depends(get_db)):
    # Twilio webhook entrypoint when a phone call first reaches the backend.
    form = await _read_twilio_form(request)
    caller_number = form.get("From", "unknown")
    provider_call_id = form.get("CallSid")
    logger.info(
        f"Twilio incoming webhook received caller_number={caller_number} "
        f"provider_call_id={provider_call_id}",
    )
    user = resolve_user_for_phone(db, caller_number)
    voice_flow_service.start_call(
        db,
        caller_number=caller_number,
        user_id=user.id,
        provider_call_id=provider_call_id,
    )
    base_url = str(request.base_url).rstrip("/")
    return _twiml_response(
        message="",
        action_url=f"{base_url}/api/v1/voice/twilio/speech",
        gather_prompt="Please tell me your expense command.",
    )


@router.get("/voice/twilio/speech")
@router.post("/voice/twilio/speech")
async def twilio_speech(request: Request, db: Session = Depends(get_db)):
    # Twilio sends the recognized speech here. The backend parses the command
    # and either asks for confirmation or prompts for more detail.
    form = await _read_twilio_form(request)
    provider_call_id = form.get("CallSid")
    caller_number = form.get("From", "unknown")
    transcript = form.get("SpeechResult", "").strip()
    twilio_confidence = _parse_confidence(form.get("Confidence"))
    logger.info(
        f"Twilio speech webhook received caller_number={caller_number} "
        f"provider_call_id={provider_call_id} transcript_preview={transcript[:120]} "
        f"twilio_confidence={twilio_confidence}",
    )
    if not provider_call_id:
        base_url = str(request.base_url).rstrip("/")
        return _twiml_response(
            message="",
            action_url=f"{base_url}/api/v1/voice/twilio/speech",
            gather_prompt="I did not receive a call id. Please try again.",
        )

    user = resolve_user_for_phone(db, caller_number)
    call = voice_flow_service.start_call(
        db,
        caller_number=caller_number,
        user_id=user.id,
        provider_call_id=provider_call_id,
    )

    confirmation_text = _normalize_confirmation_text(transcript)
    if (
        _is_confirmation_phrase(transcript)
        and call.pending_payload
        and call.status in {"NEEDS_CONFIRMATION", "NEEDS_CLARIFICATION"}
    ):
        logger.info(
            "Twilio speech webhook treating confirmation phrase as confirmation "
            f"call_id={call.id} provider_call_id={provider_call_id} status={call.status} "
            f"pending_action={call.pending_action} transcript_preview={transcript[:120]}",
        )
        result = voice_flow_service.process_transcript(
            db=db,
            call_id=call.id,
            transcript=transcript or "yes",
            confirmed=True,
        )
        logger.info(
            f"Twilio speech confirmation path processed call_id={call.id} "
            f"provider_call_id={provider_call_id} status={result.get('status')} "
            f"parsed_intent={result.get('parsed_intent')} parser_source={result.get('parser_source')}",
        )
        if result.get("parsed_intent") == "end":
            return _twiml_response(message="Okay, ending the call. Goodbye.", hangup=True)
        if result.get("status") == "NEEDS_CONFIRMATION":
            base_url = str(request.base_url).rstrip("/")
            return _twiml_response(
                message=result.get("message", "Confirm this command."),
                action_url=f"{base_url}/api/v1/voice/twilio/confirm",
                gather_prompt="Say yes to confirm or no to cancel.",
            )
        if result.get("status") == "NEEDS_CLARIFICATION":
            base_url = str(request.base_url).rstrip("/")
            return _twiml_response(
                message="",
                action_url=f"{base_url}/api/v1/voice/twilio/speech",
                gather_prompt=result.get("message", "Please provide more detail."),
            )
        base_url = str(request.base_url).rstrip("/")
        return _twiml_response(
            message="",
            action_url=f"{base_url}/api/v1/voice/twilio/speech",
            gather_prompt=result.get("message", "Done."),
        )

    result = voice_flow_service.process_twilio_transcript(
        db=db,
        call_id=call.id,
        transcript=transcript or "",
        twilio_confidence=twilio_confidence,
    )
    logger.info(
        f"Twilio speech webhook processed call_id={call.id} "
        f"provider_call_id={provider_call_id} status={result.get('status')} "
        f"parsed_intent={result.get('parsed_intent')} parser_source={result.get('parser_source')} "
        f"twilio_confidence={twilio_confidence}",
    )

    message = result.get("message", "I could not understand that.")
    if result.get("parsed_intent") == "end":
        logger.info(f"Twilio speech requested call end call_id={call.id} provider_call_id={provider_call_id}")
        return _twiml_response(message="Okay, ending the call. Goodbye.", hangup=True)

    if result.get("status") == "NEEDS_CONFIRMATION":
        base_url = str(request.base_url).rstrip("/")
        return _twiml_response(
            message=message,
            action_url=f"{base_url}/api/v1/voice/twilio/confirm",
            gather_prompt="Say yes to confirm or no to cancel.",
        )

    if result.get("status") == "NEEDS_CLARIFICATION":
        base_url = str(request.base_url).rstrip("/")
        return _twiml_response(
            message="",
            action_url=f"{base_url}/api/v1/voice/twilio/speech",
            gather_prompt=message,
        )

    base_url = str(request.base_url).rstrip("/")
    return _twiml_response(
        message="",
        action_url=f"{base_url}/api/v1/voice/twilio/speech",
        gather_prompt=message,
    )


@router.get("/voice/twilio/confirm")
@router.post("/voice/twilio/confirm")
async def twilio_confirm(request: Request, db: Session = Depends(get_db)):
    # Confirmation webhook: a yes/no turn decides whether the pending command
    # should be written to the database or abandoned/replaced.
    form = await _read_twilio_form(request)
    provider_call_id = form.get("CallSid")
    caller_number = form.get("From", "unknown")
    transcript = _normalize_confirmation_text(form.get("SpeechResult") or form.get("Digits") or "")
    logger.info(
        f"Twilio confirmation webhook received caller_number={caller_number} "
        f"provider_call_id={provider_call_id} confirmation_text={transcript}",
    )
    if not provider_call_id:
        base_url = str(request.base_url).rstrip("/")
        return _twiml_response(
            message="",
            action_url=f"{base_url}/api/v1/voice/twilio/speech",
            gather_prompt="I did not receive a call id. Please try again.",
        )

    user = resolve_user_for_phone(db, caller_number)
    call = voice_flow_service.start_call(
        db,
        caller_number=caller_number,
        user_id=user.id,
        provider_call_id=provider_call_id,
    )

    is_yes = _is_confirmation_phrase(transcript) or transcript == "1"
    if not is_yes:
        call.status = "NEEDS_CONFIRMATION"
        db.commit()
        base_url = str(request.base_url).rstrip("/")
        return _twiml_response(
            message="",
            action_url=f"{base_url}/api/v1/voice/twilio/speech",
            gather_prompt="Okay. Tell me the new expense command.",
        )

    result = voice_flow_service.process_transcript(
        db=db,
        call_id=call.id,
        transcript="yes",
        confirmed=True,
    )
    logger.info(
        f"Twilio confirmation webhook processed call_id={call.id} "
        f"provider_call_id={provider_call_id} status={result.get('status')} "
        f"parsed_intent={result.get('parsed_intent')}",
    )

    message = result.get("message", "Done.")
    base_url = str(request.base_url).rstrip("/")
    return _twiml_response(
        message="",
        action_url=f"{base_url}/api/v1/voice/twilio/speech",
        gather_prompt=message,
    )
