"""Business logic for expense management and voice call state.

The API layer stays thin by delegating mutation rules, call lifecycle handling,
and parser orchestration to this module.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config.settings import get_settings
from app.voice.models import CallLog, Expense
from app.voice.llm_parser import parse_command_with_llm
from app.voice.parser import ParsedCommand, parse_command


logger = logging.getLogger(__name__)
settings = get_settings()


def _load_payload(payload: str | None) -> dict | None:
    # Stored call payloads live in text columns, so rehydrate them before use.
    if not payload:
        return None
    return json.loads(payload)


def _dump_payload(payload: dict | None) -> str | None:
    # Serialize parser output and pending confirmation state into JSON text.
    return json.dumps(payload, default=str) if payload is not None else None


def _transcript_preview(transcript: str, limit: int = 160) -> str:
    preview = transcript.strip().replace("\n", " ")
    return preview[:limit]


def _normalize_confirmation_text(transcript: str) -> str:
    # Strip punctuation so Twilio variants like "Yes." or "okay!" still match.
    normalized = re.sub(r"^[^\w]+|[^\w]+$", "", transcript.strip().lower())
    return re.sub(r"\s+", " ", normalized)


def _normalize_category_text(value: str | None) -> str | None:
    if not value:
        return None
    cleaned = re.sub(r"[^\w\s&/-]+$", "", value.strip())
    cleaned = cleaned.rstrip(".,;:!?").strip()
    return cleaned or None


def _is_confirmation_phrase(transcript: str) -> bool:
    normalized = _normalize_confirmation_text(transcript)
    return re.match(r"^(yes|yeah|yep|confirm|sure|ok|okay)\b", normalized) is not None


def _merge_rule_and_llm_command(rule_parsed: ParsedCommand, llm_parsed: ParsedCommand, transcript: str) -> ParsedCommand:
    # Prefer explicit fields from the deterministic parser when the transcript
    # actually contains them, and let the LLM fill only the gaps.
    explicit_date = _has_explicit_date_reference(transcript)
    return ParsedCommand(
        intent=llm_parsed.intent if llm_parsed.intent != "unknown" else rule_parsed.intent,
        amount=rule_parsed.amount if rule_parsed.amount is not None else llm_parsed.amount,
        category=_normalize_category_text(rule_parsed.category) or _normalize_category_text(llm_parsed.category),
        expense_date=(
            rule_parsed.expense_date
            if explicit_date and rule_parsed.expense_date is not None
            else llm_parsed.expense_date or rule_parsed.expense_date
        ),
        target_expense_id=rule_parsed.target_expense_id or llm_parsed.target_expense_id,
        description=rule_parsed.description or llm_parsed.description,
        scope=rule_parsed.scope or llm_parsed.scope,
        confidence=max(rule_parsed.confidence, llm_parsed.confidence),
    )


def _parse_confidence(raw_value: str | None) -> float | None:
    if raw_value is None:
        return None
    try:
        return float(raw_value)
    except (TypeError, ValueError):
        return None


def _command_to_state(parsed: ParsedCommand, *, parser_source: str, extra: dict | None = None) -> dict:
    state = {
        "intent": parsed.intent,
        "amount": str(parsed.amount) if parsed.amount is not None else None,
        "category": parsed.category,
        "expense_date": parsed.expense_date.isoformat() if parsed.expense_date else None,
        "target_expense_id": parsed.target_expense_id,
        "description": parsed.description,
        "scope": parsed.scope,
        "confidence": parsed.confidence,
        "parser_source": parser_source,
    }
    if extra:
        state.update(extra)
    return state


def _state_to_command(state: dict) -> ParsedCommand:
    return ParsedCommand(
        intent=state.get("intent", "unknown"),
        amount=Decimal(state["amount"]) if state.get("amount") not in {None, ""} else None,
        category=state.get("category"),
        expense_date=datetime.strptime(state["expense_date"], "%Y-%m-%d").date() if state.get("expense_date") else None,
        target_expense_id=state.get("target_expense_id"),
        description=state.get("description"),
        scope=state.get("scope"),
        confidence=float(state.get("confidence") or 0.0),
    )


def _question_for_missing_fields(intent: str, missing_fields: list[str], context: dict | None = None) -> str:
    context = context or {}
    category = context.get("category")
    amount = context.get("amount")
    expense_date = context.get("expense_date")
    target_expense_id = context.get("target_expense_id")
    scope = context.get("scope")

    if intent == "add":
        if "amount" in missing_fields and category:
            return f"How much did you spend on {category}?"
        if "amount" in missing_fields:
            return "How much did you spend?"
        if "category" in missing_fields and amount:
            return f"What was the {amount} expense for?"
        if "category" in missing_fields:
            return "What was this expense for?"
        if "expense_date" in missing_fields:
            return "What date should I record for this expense?"
        return "What details should I add for this expense?"

    if intent == "update":
        if target_expense_id is not None:
            if "amount" in missing_fields and context.get("category"):
                return f"What should I change about expense {target_expense_id} for {context['category']}?"
            if "amount" in missing_fields:
                return f"What new amount should I use for expense {target_expense_id}?"
        if scope == "last":
            if "amount" in missing_fields:
                return "What should I change on your last expense?"
            if "category" in missing_fields:
                return "What category should I update on your last expense?"
        if "target_expense_id" in missing_fields:
            return "Which expense would you like to update?"
        return "What would you like to change?"

    if intent == "delete":
        if scope == "last":
            return "Do you want me to delete your last expense?"
        if target_expense_id is not None:
            return f"Do you want me to delete expense {target_expense_id}?"
        if "target_expense_id" in missing_fields:
            return "Which expense would you like to delete?"
        return "Which expense should I delete?"

    if "amount" in missing_fields:
        return "How much did you spend?"
    if "category" in missing_fields:
        return "What category was this expense?"
    if "expense_date" in missing_fields:
        return "What date should I use?"
    if "target_expense_id" in missing_fields or "scope" in missing_fields:
        return "Which expense should I change or delete?"
    if intent == "summary":
        return "What time period should I summarize?"
    if intent == "list":
        return "What would you like me to list?"
    return "Please give me a little more detail."


def _required_fields_for_intent(intent: str) -> list[str]:
    if intent == "add":
        return ["amount", "category", "expense_date"]
    if intent == "update":
        return ["target_expense_id"]
    if intent == "delete":
        return ["target_expense_id"]
    return []


def _infer_follow_up_intent(context: dict, local_parsed: ParsedCommand) -> str:
    if local_parsed.intent != "unknown":
        return local_parsed.intent

    context_intent = str(context.get("intent") or "unknown")
    if context_intent != "unknown":
        return context_intent

    missing_fields = set(context.get("missing_fields") or [])
    if missing_fields.intersection({"amount", "category", "expense_date", "description"}) and not missing_fields.intersection(
        {"target_expense_id", "scope"}
    ):
        return "add"

    return "unknown"


def _build_follow_up_command(context: dict, local_parsed: ParsedCommand, transcript: str | None = None) -> ParsedCommand:
    inferred_intent = _infer_follow_up_intent(context, local_parsed)
    explicit_date = _has_explicit_date_reference(transcript or "")
    return ParsedCommand(
        intent=inferred_intent,
        amount=local_parsed.amount or (Decimal(context["amount"]) if context.get("amount") not in {None, ""} else None),
        category=_normalize_category_text(local_parsed.category) or _normalize_category_text(context.get("category")),
        expense_date=local_parsed.expense_date if explicit_date and local_parsed.expense_date else (
            datetime.strptime(context["expense_date"], "%Y-%m-%d").date() if context.get("expense_date") else None
        ),
        target_expense_id=local_parsed.target_expense_id or context.get("target_expense_id"),
        description=local_parsed.description or context.get("description"),
        scope=local_parsed.scope or context.get("scope"),
        confidence=max(local_parsed.confidence, float(context.get("confidence") or 0.0)),
    )


def _remaining_required_fields(command: ParsedCommand) -> list[str]:
    missing = []
    if command.intent == "add":
        if command.amount is None:
            missing.append("amount")
        if not command.category:
            missing.append("category")
        if command.expense_date is None:
            missing.append("expense_date")
    elif command.intent in {"update", "delete"}:
        if command.target_expense_id is None and command.scope != "last":
            missing.append("target_expense_id")
    return missing


def _has_explicit_date_reference(transcript: str) -> bool:
    normalized = transcript.lower()
    if re.search(r"\b\d{4}-\d{2}-\d{2}\b", normalized):
        return True
    if re.search(
        r"\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)(?:uary|ruary|ch|il|e|y|ust|tember|ober|ember)?\.?\s*\d{1,2}(?:st|nd|rd|th)?\b",
        normalized,
    ):
        return True
    return any(keyword in normalized for keyword in {"today", "tomorrow", "yesterday", "day before yesterday"})


class ExpenseService:
    # This service owns direct CRUD operations over the expense table.
    def create_expense(
        self,
        db: Session,
        *,
        user_id: int,
        amount: Decimal,
        category: str,
        expense_date,
        description: str | None = None,
        currency: str = "INR",
        source: str = "portal",
        call_id: int | None = None,
    ) -> Expense:
        # Normalize lightweight text fields before persisting the row.
        logger.info(
            "Creating expense record "
            f"user_id={user_id} amount={amount} category={category} expense_date={expense_date} "
            f"source={source} call_id={call_id}",
        )
        expense = Expense(
            user_id=user_id,
            amount=amount,
            category=category.strip(),
            expense_date=expense_date,
            description=description,
            currency=currency.upper(),
            source=source,
            call_id=call_id,
        )
        db.add(expense)
        db.commit()
        db.refresh(expense)
        logger.info(
            "Expense record saved "
            f"expense_id={expense.id} user_id={expense.user_id} amount={expense.amount} "
            f"category={expense.category} source={expense.source} call_id={expense.call_id}",
        )
        return expense

    def list_expenses(self, db: Session, *, user_id: int) -> list[Expense]:
        # Soft-deleted rows are hidden from normal reads.
        stmt = (
            select(Expense)
            .where(Expense.deleted_at.is_(None), Expense.user_id == user_id)
            .order_by(Expense.expense_date.desc(), Expense.id.desc())
        )
        return list(db.execute(stmt).scalars().all())

    def get_expense(self, db: Session, expense_id: int, *, user_id: int) -> Expense | None:
        stmt = select(Expense).where(Expense.id == expense_id, Expense.user_id == user_id, Expense.deleted_at.is_(None))
        return db.execute(stmt).scalars().first()

    def update_expense(self, db: Session, expense_id: int, *, user_id: int, **changes) -> Expense | None:
        # Only mutate fields that exist on the ORM object and normalize text.
        expense = self.get_expense(db, expense_id, user_id=user_id)
        if not expense:
            return None
        logger.info(f"Updating expense record expense_id={expense_id} user_id={user_id} changes={list(changes.keys())}")
        for key, value in changes.items():
            if value is None or not hasattr(expense, key):
                continue
            if key == "category":
                value = value.strip()
            if key == "currency":
                value = value.upper()
            setattr(expense, key, value)
        db.commit()
        db.refresh(expense)
        logger.info(
            f"Expense record updated expense_id={expense.id} category={expense.category} amount={expense.amount}",
        )
        return expense

    def delete_expense(self, db: Session, expense_id: int, *, user_id: int) -> bool:
        # Soft delete preserves auditability and avoids accidental hard deletes.
        expense = self.get_expense(db, expense_id, user_id=user_id)
        if not expense:
            return False
        logger.info(f"Soft deleting expense record expense_id={expense_id} user_id={user_id}")
        expense.deleted_at = datetime.now(UTC).replace(tzinfo=None)
        db.commit()
        logger.info(f"Expense record soft deleted expense_id={expense_id}")
        return True

    def summary(self, db: Session, *, user_id: int) -> dict:
        # Build a simple summary in application code for the MVP.
        expenses = self.list_expenses(db, user_id=user_id)
        total_amount = sum((Decimal(str(exp.amount)) for exp in expenses), Decimal("0"))
        by_category: dict[str, Decimal] = {}
        by_day: dict[str, Decimal] = {}
        for exp in expenses:
            by_category[exp.category] = by_category.get(exp.category, Decimal("0")) + Decimal(str(exp.amount))
            by_day[exp.expense_date.isoformat()] = by_day.get(exp.expense_date.isoformat(), Decimal("0")) + Decimal(str(exp.amount))
        currency = expenses[0].currency if expenses else "INR"
        return {
            "total_amount": total_amount,
            "currency": currency,
            "by_category": by_category,
            "by_day": by_day,
        }


class VoiceFlowService:
    # Orchestrates call sessions, parser state, confirmation, and execution.
    def __init__(self, expense_service: ExpenseService | None = None):
        self.expense_service = expense_service or ExpenseService()

    def _store_clarification_state(
        self,
        db: Session,
        call: CallLog,
        *,
        parsed: ParsedCommand,
        parser_source: str,
        twilio_confidence: float | None,
        next_question: str,
        missing_fields: list[str],
        turn_count: int,
        raw_state: dict | None = None,
    ) -> None:
        state = _command_to_state(
            parsed,
            parser_source=parser_source,
            extra={
                "mode": "clarification",
                "missing_fields": missing_fields,
                "next_question": next_question,
                "requires_follow_up": True,
                "twilio_confidence": twilio_confidence,
                "turn_count": turn_count,
            },
        )
        if raw_state:
            state["raw_state"] = raw_state
        call.parsed_intent = parsed.intent
        call.parser_source = parser_source
        call.pending_action = "clarify"
        call.pending_payload = _dump_payload(state)
        call.status = "NEEDS_CLARIFICATION"
        db.commit()
        db.refresh(call)
        logger.info(
            "Clarification state stored call_id=%s parser_source=%s intent=%s missing_fields=%s next_question=%s turn_count=%s twilio_confidence=%s",
            call.id,
            parser_source,
            parsed.intent,
            missing_fields,
            next_question,
            turn_count,
            twilio_confidence,
        )

    def _build_follow_up_context(self, call: CallLog) -> dict | None:
        state = _load_payload(call.pending_payload)
        if not state:
            return None
        return state

    def _process_follow_up_answer(
        self,
        db: Session,
        call: CallLog,
        transcript: str,
        *,
        twilio_confidence: float | None,
    ) -> dict:
        context = self._build_follow_up_context(call) or {}
        turn_count = int(context.get("turn_count") or 0) + 1
        preview = _transcript_preview(transcript)
        logger.info(
            "Clarification turn received call_id=%s turn_count=%s previous_missing_fields=%s transcript_preview=%s twilio_confidence=%s",
            call.id,
            turn_count,
            context.get("missing_fields"),
            preview,
            twilio_confidence,
        )

        local_parsed = parse_command(transcript)
        logger.info(
            "Clarification local parse evaluated call_id=%s intent=%s confidence=%.3f amount=%s category=%s expense_date=%s target_expense_id=%s scope=%s",
            call.id,
            local_parsed.intent,
            local_parsed.confidence,
            local_parsed.amount,
            local_parsed.category,
            local_parsed.expense_date,
            local_parsed.target_expense_id,
            local_parsed.scope,
        )

        command = _build_follow_up_command(context, local_parsed, transcript)
        parser_source = "rules"
        local_helpful = any(
            [
                local_parsed.amount is not None,
                local_parsed.category is not None,
                local_parsed.target_expense_id is not None,
                local_parsed.scope is not None,
                local_parsed.intent != "unknown",
            ]
        )

        if not local_helpful and settings.OPENAI_API_KEY and settings.LLM_PARSER_ENABLED:
            llm_result = parse_command_with_llm(
                transcript,
                api_key=settings.OPENAI_API_KEY,
                model=settings.LLM_PARSER_MODEL,
                logger=logger,
                context=context,
            )
            if llm_result:
                logger.info(
                    "Clarification LLM result call_id=%s intent=%s confidence=%.3f missing_fields=%s requires_follow_up=%s next_question=%s",
                    call.id,
                    llm_result.command.intent,
                    llm_result.command.confidence,
                    llm_result.missing_fields,
                    llm_result.requires_follow_up,
                    llm_result.next_question,
                )
                command = _build_follow_up_command(
                    {**context, **llm_result.raw_response},
                    llm_result.command,
                    transcript,
                )
                parser_source = "llm"
            else:
                logger.warning(
                    "Clarification LLM failed call_id=%s turn_count=%s transcript_preview=%s",
                    call.id,
                    turn_count,
                    preview,
                )

        required_missing = _remaining_required_fields(command)
        logger.info(
            "Clarification merged state call_id=%s intent=%s parser_source=%s remaining_required_fields=%s",
            call.id,
            command.intent,
            parser_source,
            required_missing,
        )

        if required_missing:
            if turn_count >= settings.TWILIO_CLARIFICATION_MAX_TURNS:
                logger.info(
                    "Clarification turn limit reached call_id=%s turn_count=%s max_turns=%s",
                    call.id,
                    turn_count,
                    settings.TWILIO_CLARIFICATION_MAX_TURNS,
                )
                call.status = "NEEDS_CLARIFICATION"
                db.commit()
                db.refresh(call)
                return {
                    "call_id": call.id,
                    "status": call.status,
                    "message": "I still need a bit more detail before I can save this. Please try again.",
                    "parsed_intent": command.intent,
                    "parsed_payload": _command_to_state(command, parser_source=parser_source, extra={"missing_fields": required_missing}),
                    "parser_source": parser_source,
                    "twilio_confidence": twilio_confidence,
                }

            next_question = context.get("next_question") or _question_for_missing_fields(
                command.intent,
                required_missing,
                _command_to_state(command, parser_source=parser_source),
            )
            self._store_clarification_state(
                db,
                call,
                parsed=command,
                parser_source=parser_source,
                twilio_confidence=twilio_confidence,
                next_question=next_question,
                missing_fields=required_missing,
                turn_count=turn_count,
                raw_state={
                    "transcript": transcript,
                    "previous_state": context,
                },
            )
            return {
                "call_id": call.id,
                "status": call.status,
                "message": next_question,
                "parsed_intent": command.intent,
                "parsed_payload": _command_to_state(command, parser_source=parser_source, extra={"missing_fields": required_missing}),
                "parser_source": parser_source,
                "twilio_confidence": twilio_confidence,
            }

        # Enough information is available to move into the normal confirmation flow.
        logger.info(
            "Clarification resolved; moving to confirmation call_id=%s intent=%s confidence=%.3f parser_source=%s",
            call.id,
            command.intent,
            command.confidence,
            parser_source,
        )
        self._store_pending(db, call, command, parser_source)
        confirmation_message = "Confirm this command."
        if command.intent == "add":
            confirmation_message = f"Confirm adding {command.amount} {command.category} on {command.expense_date}?"
        elif command.intent == "update":
            confirmation_message = "Confirm updating this expense?"
        elif command.intent == "delete":
            confirmation_message = "Confirm deleting this expense?"

        return {
            "call_id": call.id,
            "status": call.status,
            "message": confirmation_message,
            "parsed_intent": command.intent,
            "parsed_payload": _command_to_state(command, parser_source=parser_source),
            "parser_source": parser_source,
            "twilio_confidence": twilio_confidence,
            "requires_confirmation": True,
        }

    def process_twilio_transcript(
        self,
        db: Session,
        *,
        call_id: int,
        transcript: str,
        twilio_confidence: float | None = None,
    ) -> dict:
        call = db.get(CallLog, call_id)
        if not call:
            logger.warning(f"Twilio transcript received for missing call call_id={call_id}")
            return {"status": "FAILED", "message": "Call not found."}

        if call.pending_action == "clarify" or call.status == "NEEDS_CLARIFICATION":
            logger.info(
                "Twilio transcript continuing clarification flow call_id=%s transcript_preview=%s twilio_confidence=%s",
                call.id,
                _transcript_preview(transcript),
                twilio_confidence,
            )
            return self._process_follow_up_answer(db, call, transcript, twilio_confidence=twilio_confidence)

        if twilio_confidence is not None and twilio_confidence < settings.TWILIO_SPEECH_CONFIDENCE_THRESHOLD:
            logger.info(
                "Twilio confidence below threshold; using normal parsing because no clarification state is active "
                "call_id=%s twilio_confidence=%.3f threshold=%.3f transcript_preview=%s",
                call.id,
                twilio_confidence,
                settings.TWILIO_SPEECH_CONFIDENCE_THRESHOLD,
                _transcript_preview(transcript),
            )
            result = self.process_transcript(db, call_id=call_id, transcript=transcript, confirmed=False)
            result["twilio_confidence"] = twilio_confidence
            return result

        logger.info(
            "Twilio confidence high enough for normal transcript processing call_id=%s twilio_confidence=%s threshold=%.3f transcript_preview=%s",
            call.id,
            twilio_confidence,
            settings.TWILIO_SPEECH_CONFIDENCE_THRESHOLD,
            _transcript_preview(transcript),
        )
        result = self.process_transcript(db, call_id=call_id, transcript=transcript, confirmed=False)
        result["twilio_confidence"] = twilio_confidence
        return result

    def _should_use_llm(self, parsed: ParsedCommand) -> bool:
        if not settings.LLM_PARSER_ENABLED:
            return False
        return parsed.confidence < settings.LLM_PARSER_CONFIDENCE_THRESHOLD or parsed.intent == "unknown"

    def _parse_transcript(self, transcript: str) -> tuple[ParsedCommand, str]:
        rule_parsed = parse_command(transcript)
        preview = _transcript_preview(transcript)
        if _is_confirmation_phrase(transcript):
            logger.info(
                "Confirmation phrase bypassed LLM fallback transcript preview=%s intent=%s confidence=%.3f",
                preview,
                rule_parsed.intent,
                rule_parsed.confidence,
            )
            return rule_parsed, "rules"
        logger.info(
            "Rule parser evaluated transcript preview=%s intent=%s confidence=%.3f amount=%s category=%s expense_date=%s target_expense_id=%s scope=%s",
            preview,
            rule_parsed.intent,
            rule_parsed.confidence,
            rule_parsed.amount,
            rule_parsed.category,
            rule_parsed.expense_date,
            rule_parsed.target_expense_id,
            rule_parsed.scope,
        )

        if not self._should_use_llm(rule_parsed):
            logger.info(
                "Rule parser accepted without LLM fallback transcript preview=%s intent=%s confidence=%.3f",
                preview,
                rule_parsed.intent,
                rule_parsed.confidence,
            )
            return rule_parsed, "rules"

        if not settings.OPENAI_API_KEY or not settings.LLM_PARSER_ENABLED:
            logger.info(
                "LLM parser skipped transcript preview=%s enabled=%s api_key_present=%s",
                preview,
                settings.LLM_PARSER_ENABLED,
                bool(settings.OPENAI_API_KEY),
            )
            return rule_parsed, "rules"

        logger.info(
            "Rule parser confidence below threshold; invoking LLM fallback transcript preview=%s rule_intent=%s rule_confidence=%.3f threshold=%.3f model=%s",
            preview,
            rule_parsed.intent,
            rule_parsed.confidence,
            settings.LLM_PARSER_CONFIDENCE_THRESHOLD,
            settings.LLM_PARSER_MODEL,
        )
        llm_result = parse_command_with_llm(
            transcript,
            api_key=settings.OPENAI_API_KEY,
            model=settings.LLM_PARSER_MODEL,
            logger=logger,
        )
        if not llm_result:
            logger.warning(
                "LLM fallback failed; using rule parser result transcript preview=%s rule_intent=%s rule_confidence=%.3f",
                preview,
                rule_parsed.intent,
                rule_parsed.confidence,
            )
            return rule_parsed, "rules"

        command = llm_result.command
        command = _merge_rule_and_llm_command(rule_parsed, command, transcript)
        logger.info(
            "LLM fallback completed transcript preview=%s llm_intent=%s llm_confidence=%.3f amount=%s category=%s expense_date=%s target_expense_id=%s scope=%s",
            preview,
            command.intent,
            command.confidence,
            command.amount,
            command.category,
            command.expense_date,
            command.target_expense_id,
            command.scope,
        )
        return command, "llm"

    def start_call(
        self,
        db: Session,
        caller_number: str,
        user_id: int,
        provider_call_id: str | None = None,
    ) -> CallLog:
        # If the voice provider retries with the same CallSid, reuse the call row.
        if provider_call_id:
            existing = self.get_call_by_provider_id(db, provider_call_id)
            if existing:
                logger.info(
                    "Reusing existing call session "
                    f"call_id={existing.id} provider_call_id={provider_call_id} "
                    f"caller_number={caller_number} user_id={existing.user_id}",
                )
                existing.caller_number = caller_number
                existing.user_id = existing.user_id or user_id
                if existing.status not in {"NEEDS_CONFIRMATION", "NEEDS_CLARIFICATION"}:
                    existing.status = "STARTED"
                db.commit()
                db.refresh(existing)
                return existing

        logger.info(
            "Creating new call session "
            f"provider_call_id={provider_call_id} caller_number={caller_number} user_id={user_id}",
        )
        call = CallLog(
            user_id=user_id,
            provider_call_id=provider_call_id,
            caller_number=caller_number,
            status="STARTED",
        )
        db.add(call)
        db.commit()
        db.refresh(call)
        logger.info(
            "Call session created "
            f"call_id={call.id} provider_call_id={call.provider_call_id} status={call.status} user_id={call.user_id}",
        )
        return call

    def get_call(self, db: Session, call_id: int, *, user_id: int) -> CallLog | None:
        stmt = select(CallLog).where(CallLog.id == call_id, CallLog.user_id == user_id)
        return db.execute(stmt).scalars().first()

    def get_call_by_provider_id(self, db: Session, provider_call_id: str) -> CallLog | None:
        stmt = select(CallLog).where(CallLog.provider_call_id == provider_call_id)
        return db.execute(stmt).scalars().first()

    def list_calls(self, db: Session, *, user_id: int) -> list[CallLog]:
        stmt = select(CallLog).where(CallLog.user_id == user_id).order_by(CallLog.id.desc())
        return list(db.execute(stmt).scalars().all())

    def _store_pending(self, db: Session, call: CallLog, parsed: ParsedCommand, parser_source: str) -> None:
        # Persist the parsed command so the next confirmation turn can execute the
        # exact same action without reparsing the original transcript.
        logger.info(
            "Storing pending voice command "
            f"call_id={call.id} intent={parsed.intent} confidence={parsed.confidence} parser_source={parser_source}",
        )
        call.parsed_intent = parsed.intent
        call.parser_source = parser_source
        call.parsed_payload = _dump_payload(parsed.to_dict())
        call.pending_action = parsed.intent
        call.pending_payload = _dump_payload(parsed.to_dict())
        call.status = "NEEDS_CONFIRMATION"
        db.commit()
        db.refresh(call)
        logger.info(
            "Pending voice command stored "
            f"call_id={call.id} status={call.status} intent={parsed.intent} parser_source={parser_source}",
        )

    def _needs_clarification(self, parsed: ParsedCommand) -> bool:
        if parsed.intent == "unknown":
            return True
        if parsed.intent == "add":
            return parsed.amount is None or not parsed.category
        if parsed.intent == "update":
            return parsed.target_expense_id is None and parsed.scope != "last"
        if parsed.intent == "delete":
            return parsed.target_expense_id is None and parsed.scope != "last"
        return False

    def _confirm_and_execute(self, db: Session, call: CallLog) -> dict:
        # Confirmation is the write gate. Only a stored pending payload can move
        # forward into database mutation.
        payload = _load_payload(call.pending_payload)
        if not payload:
            call.status = "FAILED"
            db.commit()
            logger.warning(f"No pending payload found during confirmation call_id={call.id}")
            return {"message": "No pending command found.", "status": call.status}

        intent = payload["intent"]
        logger.info(
            "Executing confirmed voice command "
            f"call_id={call.id} intent={intent} payload_keys={list(payload.keys())}",
        )
        if intent == "add":
            # Add is the most common flow: create the expense and close the call.
            expense = self.expense_service.create_expense(
                db,
                user_id=call.user_id,
                amount=Decimal(payload["amount"]),
                category=payload["category"] or "misc",
                expense_date=datetime.strptime(payload["expense_date"], "%Y-%m-%d").date(),
                description=payload.get("description"),
                currency="INR",
                source="call",
                call_id=call.id,
            )
            call.status = "COMPLETED"
            call.pending_action = None
            call.pending_payload = None
            db.commit()
            db.refresh(call)
            logger.info(
                "Confirmed add command persisted "
                f"call_id={call.id} expense_id={expense.id} amount={expense.amount} "
                f"category={expense.category}",
            )
            return {"message": "Expense saved.", "status": call.status, "expense": expense}

        if intent == "update":
            # Updates must point to a concrete row so we never guess the target.
            target_id = payload.get("target_expense_id")
            if target_id is None:
                call.status = "FAILED"
                db.commit()
                return {"message": "Update requires an expense id.", "status": call.status}
            expense = self.expense_service.update_expense(
                db,
                target_id,
                user_id=call.user_id,
                amount=Decimal(payload["amount"]) if payload.get("amount") else None,
                category=payload.get("category"),
                expense_date=datetime.strptime(payload["expense_date"], "%Y-%m-%d").date() if payload.get("expense_date") else None,
                description=payload.get("description"),
                currency="INR",
            )
            if not expense:
                call.status = "FAILED"
                db.commit()
                logger.warning(
                    f"Confirmed update command could not find target expense call_id={call.id} "
                    f"target_expense_id={target_id}",
                )
                return {"message": "Expense not found.", "status": call.status}
            call.status = "COMPLETED"
            call.pending_action = None
            call.pending_payload = None
            db.commit()
            db.refresh(call)
            logger.info(
                "Confirmed update command persisted "
                f"call_id={call.id} expense_id={expense.id} amount={expense.amount} "
                f"category={expense.category}",
            )
            return {"message": "Expense updated.", "status": call.status, "expense": expense}

        if intent == "delete":
            # Delete supports either an explicit expense ID or the "last" row.
            if payload.get("target_expense_id") is not None:
                deleted = self.expense_service.delete_expense(db, payload["target_expense_id"], user_id=call.user_id)
            elif payload.get("scope") == "last":
                last_expense = db.execute(
                    select(Expense)
                    .where(Expense.deleted_at.is_(None), Expense.user_id == call.user_id)
                    .order_by(Expense.id.desc())
                ).scalars().first()
                deleted = bool(last_expense and self.expense_service.delete_expense(db, last_expense.id, user_id=call.user_id))
            else:
                deleted = False
            call.status = "COMPLETED" if deleted else "FAILED"
            call.pending_action = None
            call.pending_payload = None
            db.commit()
            db.refresh(call)
            logger.info(
                f"Confirmed delete command finished call_id={call.id} deleted={deleted} intent={intent}",
            )
            return {"message": "Expense deleted." if deleted else "Expense not found.", "status": call.status}

        if intent in {"list", "summary"}:
            # Read-only intents can finish immediately without touching expenses.
            call.status = "COMPLETED"
            call.pending_action = None
            call.pending_payload = None
            db.commit()
            db.refresh(call)
            logger.info(
                f"Confirmed read-only command finished call_id={call.id} intent={intent}",
            )
            if intent == "list":
                return {"message": "Here are your expenses.", "status": call.status}
            return {"message": "Here is your summary.", "status": call.status, "summary": self.expense_service.summary(db, user_id=call.user_id)}

        call.status = "FAILED"
        db.commit()
        db.refresh(call)
        logger.warning(f"Unsupported voice command execution attempted call_id={call.id} intent={intent}")
        return {"message": "Unsupported command.", "status": call.status}

    def process_transcript(self, db: Session, call_id: int, transcript: str, confirmed: bool = False) -> dict:
        # Main conversational entry point:
        # 1. store the transcript
        # 2. parse it into a structured command
        # 3. either ask for confirmation or execute the pending action
        call = db.get(CallLog, call_id)
        if not call:
            logger.warning(f"Voice transcript received for missing call call_id={call_id}")
            return {"status": "FAILED", "message": "Call not found."}
        if call.user_id is None:
            logger.warning(f"Voice transcript received for unowned call call_id={call_id}")
            return {"status": "FAILED", "message": "Call is missing an owner."}

        call.transcript = transcript
        parsed, parser_source = self._parse_transcript(transcript)
        call.parsed_intent = parsed.intent
        call.parser_source = parser_source
        call.parsed_payload = _dump_payload(parsed.to_dict())
        logger.info(
            "Transcript parsed "
            f"call_id={call.id} intent={parsed.intent} confidence={parsed.confidence} "
            f"parser_source={parser_source} confirmed={confirmed} transcript_preview={_transcript_preview(transcript)}",
        )

        if not (confirmed or _is_confirmation_phrase(transcript)) and self._needs_clarification(parsed):
            call.status = "NEEDS_CLARIFICATION"
            missing_fields = _remaining_required_fields(parsed)
            next_question = _question_for_missing_fields(
                parsed.intent,
                missing_fields,
                _command_to_state(parsed, parser_source=parser_source),
            )
            self._store_clarification_state(
                db,
                call,
                parsed=parsed,
                parser_source=parser_source,
                twilio_confidence=None,
                next_question=next_question,
                missing_fields=missing_fields,
                turn_count=1,
                raw_state={
                    "transcript": transcript,
                    "source": "initial_clarification",
                },
            )
            logger.info(
                "Transcript requires clarification "
                f"call_id={call.id} parser_source={parser_source} intent={parsed.intent} "
                f"confidence={parsed.confidence} transcript_preview={_transcript_preview(transcript)}",
            )
            return {
                "call_id": call.id,
                "status": call.status,
                "message": next_question,
                "parsed_intent": parsed.intent,
                "parsed_payload": parsed.to_dict(),
                "parser_source": parser_source,
            }

        if confirmed or _is_confirmation_phrase(transcript):
            # Confirmation turns either execute the pending action or, if this is
            # the first turn, store the current command as pending first.
            if not call.pending_payload:
                self._store_pending(db, call, parsed, parser_source)
                return {
                    "call_id": call.id,
                    "status": call.status,
                    "message": "I need a command to confirm first.",
                    "parsed_intent": parsed.intent,
                    "parsed_payload": parsed.to_dict(),
                    "parser_source": parser_source,
                }
            result = self._confirm_and_execute(db, call)
            result.update(
                {
                    "call_id": call.id,
                    "parsed_intent": parsed.intent,
                    "parsed_payload": parsed.to_dict(),
                    "parser_source": parser_source,
                }
            )
            logger.info(
                f"Confirmation turn processed call_id={call.id} status={result.get('status')} intent={parsed.intent} parser_source={parser_source}",
            )
            return result

        if parsed.intent in {"add", "update", "delete"}:
            # Mutating actions always pause for confirmation.
            self._store_pending(db, call, parsed, parser_source)
            prompt = "Please confirm this command."
            if parsed.intent == "add":
                prompt = f"Confirm adding {parsed.amount} {parsed.category} on {parsed.expense_date}?"
            elif parsed.intent == "update":
                prompt = "Confirm updating this expense?"
            elif parsed.intent == "delete":
                prompt = "Confirm deleting this expense?"
            return {
                "call_id": call.id,
                "status": call.status,
                "message": prompt,
                "parsed_intent": parsed.intent,
                "parsed_payload": parsed.to_dict(),
                "parser_source": parser_source,
            }

        if parsed.intent == "summary":
            # Read-only summary requests do not need confirmation.
            call.status = "COMPLETED"
            db.commit()
            db.refresh(call)
            logger.info(f"Read-only summary completed call_id={call.id}")
            return {
                "call_id": call.id,
                "status": call.status,
                "message": "Here is your summary.",
                "parsed_intent": parsed.intent,
                "parsed_payload": parsed.to_dict(),
                "parser_source": parser_source,
                "summary": self.expense_service.summary(db, user_id=call.user_id),
            }

        if parsed.intent == "list":
            # Listing is also safe to return immediately.
            call.status = "COMPLETED"
            db.commit()
            db.refresh(call)
            logger.info(f"Read-only list completed call_id={call.id}")
            return {
                "call_id": call.id,
                "status": call.status,
                "message": "Here are your expenses.",
                "parsed_intent": parsed.intent,
                "parsed_payload": parsed.to_dict(),
                "parser_source": parser_source,
                "expenses": [
                    {
                        "id": exp.id,
                        "amount": str(exp.amount),
                        "currency": exp.currency,
                        "category": exp.category,
                        "description": exp.description,
                        "expense_date": exp.expense_date.isoformat(),
                        "source": exp.source,
                    }
                    for exp in self.expense_service.list_expenses(db, user_id=call.user_id)
                ],
            }

        if parsed.intent == "end":
            # End-of-call phrases can finalize a pending add automatically, but
            # update/delete still require explicit confirmation before any write.
            if call.pending_action == "add" and call.pending_payload:
                logger.info(
                    f"End-of-call phrase received with pending add call_id={call.id}; auto-saving expense"
                )
                result = self._confirm_and_execute(db, call)
                result.update(
                    {
                        "call_id": call.id,
                        "parsed_intent": parsed.intent,
                        "parsed_payload": parsed.to_dict(),
                        "parser_source": parser_source,
                        "auto_saved": True,
                    }
                )
                return result

            if call.pending_action in {"update", "delete"} and call.pending_payload:
                call.status = "NEEDS_CONFIRMATION"
                db.commit()
                db.refresh(call)
                logger.info(
                    f"End-of-call phrase received with pending {call.pending_action} call_id={call.id}; confirmation still required"
                )
                return {
                    "call_id": call.id,
                    "status": call.status,
                    "message": f"Please confirm the pending {call.pending_action} before ending the call.",
                    "parsed_intent": parsed.intent,
                    "parsed_payload": parsed.to_dict(),
                }

            # No pending write action exists, so end the interaction cleanly.
            call.status = "COMPLETED"
            db.commit()
            db.refresh(call)
            logger.info(f"End-of-call command completed call_id={call.id}")
            return {
                "call_id": call.id,
                "status": call.status,
                "message": "Okay, ending the call. Goodbye.",
                "parsed_intent": parsed.intent,
                "parsed_payload": parsed.to_dict(),
                "parser_source": parser_source,
            }

        # Unknown transcripts should ask for clarification rather than guessing.
        call.status = "NEEDS_CLARIFICATION"
        db.commit()
        db.refresh(call)
        logger.info(f"Transcript requires clarification call_id={call.id} intent={parsed.intent}")
        return {
            "call_id": call.id,
            "status": call.status,
            "message": "I could not understand that command. Please try again.",
            "parsed_intent": parsed.intent,
            "parsed_payload": parsed.to_dict(),
            "parser_source": parser_source,
        }


expense_service = ExpenseService()
voice_flow_service = VoiceFlowService(expense_service=expense_service)
