"""LLM fallback for low-confidence voice transcript parsing."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
import json
import logging
from typing import Any, Literal

from openai import OpenAI
from pydantic import BaseModel, Field, ValidationError

from app.voice.parser import ParsedCommand


class LLMParsedCommand(BaseModel):
    intent: Literal["add", "update", "delete", "list", "summary", "end", "unknown"]
    amount: Decimal | None = None
    category: str | None = None
    expense_date: date | None = None
    target_expense_id: int | None = None
    description: str | None = None
    scope: str | None = None
    confidence: float = Field(ge=0.0, le=1.0)
    missing_fields: list[str] = Field(default_factory=list)
    next_question: str | None = None
    requires_follow_up: bool = False
    turn_state: str | None = None

    def to_parsed_command(self) -> ParsedCommand:
        return ParsedCommand(
            intent=self.intent,
            amount=self.amount,
            category=self.category,
            expense_date=self.expense_date,
            target_expense_id=self.target_expense_id,
            description=self.description,
            scope=self.scope,
            confidence=self.confidence,
        )


@dataclass(slots=True)
class LLMParseResult:
    command: ParsedCommand
    raw_response: dict[str, Any]
    missing_fields: list[str]
    next_question: str | None
    requires_follow_up: bool
    turn_state: str | None


def _build_prompt(transcript: str, context: dict[str, Any] | None = None) -> list[dict[str, str]]:
    system_prompt = (
        "You convert spoken expense transcripts into strict JSON for a voice expense tracker. "
        "Return only valid JSON. Use this schema: "
        '{"intent":"add|update|delete|list|summary|end|unknown",'
        '"amount":"number|null","category":"string|null","expense_date":"YYYY-MM-DD|null",'
        '"target_expense_id":"integer|null","description":"string|null","scope":"string|null",'
        '"confidence":"number from 0 to 1","missing_fields":["string"],"next_question":"string|null",'
        '"requires_follow_up":"boolean","turn_state":"string|null"} '
        "If the user intent is unclear, set intent to unknown and confidence low. "
        "When some fields are missing but the intent is clear, set requires_follow_up true, "
        "list missing_fields, and ask exactly one concise next_question. "
        "Normalize obvious category names and keep description concise."
    )
    user_prompt = f"Transcript: {transcript}"
    if context:
        user_prompt += f"\nCurrent context: {json.dumps(context, default=str)}"
    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]


def parse_command_with_llm(
    transcript: str,
    *,
    api_key: str,
    model: str,
    logger: logging.Logger,
    context: dict[str, Any] | None = None,
) -> LLMParseResult | None:
    logger.info(
        "LLM parser request started transcript_preview=%s model=%s",
        transcript[:160],
        model,
    )

    client = OpenAI(api_key=api_key)
    try:
        response = client.chat.completions.create(
            model=model,
            messages=_build_prompt(transcript, context=context),
            response_format={"type": "json_object"},
            temperature=0,
        )
    except Exception:
        logger.exception("LLM parser request failed")
        return None

    content = response.choices[0].message.content if response.choices else None
    if not content:
        logger.warning("LLM parser returned no content")
        return None

    try:
        raw_payload = json.loads(content)
    except json.JSONDecodeError:
        logger.warning("LLM parser returned invalid JSON content=%s", content[:500])
        return None

    try:
        parsed = LLMParsedCommand.model_validate(raw_payload)
    except ValidationError:
        logger.exception("LLM parser payload validation failed raw_payload=%s", raw_payload)
        return None

    logger.info(
        "LLM parser response accepted intent=%s confidence=%.3f amount=%s category=%s expense_date=%s target_expense_id=%s scope=%s missing_fields=%s requires_follow_up=%s next_question=%s turn_state=%s",
        parsed.intent,
        parsed.confidence,
        parsed.amount,
        parsed.category,
        parsed.expense_date,
        parsed.target_expense_id,
        parsed.scope,
        parsed.missing_fields,
        parsed.requires_follow_up,
        parsed.next_question,
        parsed.turn_state,
    )

    return LLMParseResult(
        command=parsed.to_parsed_command(),
        raw_response=parsed.model_dump(mode="json"),
        missing_fields=parsed.missing_fields,
        next_question=parsed.next_question,
        requires_follow_up=parsed.requires_follow_up,
        turn_state=parsed.turn_state,
    )
