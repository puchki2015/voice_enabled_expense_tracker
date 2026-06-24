"""Rule-based transcript parser for the voice expense MVP.

The parser converts free-form spoken text into a structured command object.
It is intentionally deterministic so the service layer can validate the result
and ask for confirmation before any database mutation happens.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal


@dataclass
class ParsedCommand:
    # Normalized command structure returned by parse_command and consumed by the
    # service layer. The fields are intentionally JSON-friendly so they can be
    # stored in call logs and reused across turns.
    intent: str
    amount: Decimal | None = None
    category: str | None = None
    expense_date: date | None = None
    target_expense_id: int | None = None
    description: str | None = None
    scope: str | None = None
    confidence: float = 1.0

    def to_dict(self) -> dict:
        return {
            "intent": self.intent,
            "amount": str(self.amount) if self.amount is not None else None,
            "category": self.category,
            "expense_date": self.expense_date.isoformat() if self.expense_date else None,
            "target_expense_id": self.target_expense_id,
            "description": self.description,
            "scope": self.scope,
            "confidence": self.confidence,
        }


def _normalize_text(text: str) -> str:
    # Normalize casing and whitespace so the rest of the parser can use simple
    # substring and regex checks.
    return re.sub(r"\s+", " ", text.strip().lower())


def _parse_month_day(text: str) -> date | None:
    # Support spoken month/day forms like "Jun21", "Jun 21", "June 21st".
    month_map = {
        "jan": 1,
        "feb": 2,
        "mar": 3,
        "apr": 4,
        "may": 5,
        "jun": 6,
        "jul": 7,
        "aug": 8,
        "sep": 9,
        "sept": 9,
        "oct": 10,
        "nov": 11,
        "dec": 12,
    }
    match = re.search(
        r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)(?:uary|ruary|ch|il|e|y|ust|tember|ober|ember)?\.?\s*(\d{1,2})(?:st|nd|rd|th)?\b",
        text,
    )
    if not match:
        return None
    month = month_map[match.group(1)]
    day = int(match.group(2))
    year = date.today().year
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _trim_trailing_connectors(text: str) -> str:
    # Remove connector words that can remain after stripping a date fragment.
    tail = text.strip()
    while True:
        next_tail = re.sub(r"\b(?:for|on|of|about|my|the|a|an)\b\s*$", "", tail).strip()
        if next_tail == tail:
            return tail
        tail = next_tail


def _clean_category(text: str) -> str | None:
    if text is None:
        return None
    cleaned = re.sub(r"[^\w\s&/-]+$", "", text.strip()).strip()
    cleaned = cleaned.rstrip(".,;:!?")
    return cleaned or None


def _parse_amount(text: str) -> Decimal | None:
    # Support common spoken or typed money formats such as:
    # 250, 250.50, Rs 250, INR 250, or $250.
    match = re.search(r"(?:rs\.?|inr|Ã¢â€šÂ¹|\$)?\s*(\d+(?:,\d{3})*(?:\.\d{1,2})?)", text)
    if not match:
        return None
    return Decimal(match.group(1).replace(",", ""))


def _parse_update_amount(text: str) -> Decimal | None:
    # Update requests often include both the old and new values, so bias toward
    # the amount that appears after words like "to" or "set to".
    for marker in (" to ", " amount ", " set to ", " make it ", " change it to "):
        if marker in text:
            tail = text.split(marker, 1)[1]
            match = re.search(r"(\d+(?:,\d{3})*(?:\.\d{1,2})?)", tail)
            if match:
                return Decimal(match.group(1).replace(",", ""))
    return _parse_amount(text)


def _parse_date(text: str) -> date:
    # Keep date handling simple and predictable for the MVP: common relative
    # terms plus ISO-formatted dates.
    today = date.today()
    if "day before yesterday" in text:
        return today - timedelta(days=2)
    if "yesterday" in text:
        return today - timedelta(days=1)
    if "tomorrow" in text:
        return today + timedelta(days=1)
    if "today" in text:
        return today
    match = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", text)
    if match:
        return datetime.strptime(match.group(1), "%Y-%m-%d").date()
    month_day = _parse_month_day(text)
    if month_day:
        return month_day
    return today


def _parse_category(text: str) -> str | None:
    # Pull a likely category or description fragment after simple connector
    # words like "for" or "on", then strip obvious noise.
    for marker in (" for ", " on ", " about ", " to "):
        if marker in text:
            tail = text.split(marker, 1)[1]
            tail = re.split(r"\b(yesterday|today|tomorrow|day before yesterday)\b", tail)[0]
            tail = re.split(r"\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)(?:uary|ruary|ch|il|e|y|ust|tember|ober|ember)?\.?\s*\d{1,2}(?:st|nd|rd|th)?\b", tail)[0]
            tail = re.sub(r"\b\d+(?:,\d{3})*(?:\.\d{1,2})?\b", "", tail).strip()
            tail = re.sub(r"^(the|a|an)\s+", "", tail)
            tail = _trim_trailing_connectors(tail)
            if tail:
                return _clean_category(tail.split(" expense")[0].strip())
    return None


def _category_from_amount_tail(text: str) -> str | None:
    # Follow-up turns often look like "250, INR entertainment" or
    # "250 groceries". Treat the text after the amount as a likely category.
    match = re.search(r"\b\d+(?:,\d{3})*(?:\.\d{1,2})?\b", text)
    if not match:
        return None

    tail = text[match.end() :]
    tail = re.sub(r"^[\s,:\-]+", "", tail)
    tail = re.sub(r"^(inr|rs\.?|rupees?|usd|eur|gbp|\$|₹)\s+", "", tail)
    tail = re.sub(r"^(for|on|of|about|my|the|a|an)\s+", "", tail)
    tail = re.split(r"\b(yesterday|today|tomorrow|day before yesterday)\b", tail)[0]
    tail = re.split(r"\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)(?:uary|ruary|ch|il|e|y|ust|tember|ober|ember)?\.?\s*\d{1,2}(?:st|nd|rd|th)?\b", tail)[0]
    tail = re.sub(r"\b\d+(?:,\d{3})*(?:\.\d{1,2})?\b", "", tail).strip(" .")
    tail = _trim_trailing_connectors(tail)
    return _clean_category(tail)


def parse_command(transcript: str) -> ParsedCommand:
    # Single entry point used by the service layer. It maps an utterance to one
    # of the supported intents and extracts the fields needed for confirmation
    # and persistence.
    normalized = _normalize_text(transcript)
    amount = _parse_amount(normalized)
    expense_date = _parse_date(normalized)

    if any(keyword in normalized for keyword in {"delete", "remove", "erase"}):
        # Delete commands may target a specific expense or the "last expense".
        target_id_match = re.search(r"expense\s+(\d+)", normalized)
        scope = "last" if "last expense" in normalized else None
        return ParsedCommand(
            intent="delete",
            target_expense_id=int(target_id_match.group(1)) if target_id_match else None,
            expense_date=expense_date,
            scope=scope,
            confidence=0.95,
        )

    if any(keyword in normalized for keyword in {"update", "change", "edit", "set"}):
        # Update commands often include a target row and one or more replacement
        # values, so parse those separately.
        target_id_match = re.search(r"expense\s+(\d+)", normalized)
        return ParsedCommand(
            intent="update",
            amount=_parse_update_amount(normalized),
            category=_parse_category(normalized),
            expense_date=expense_date,
            target_expense_id=int(target_id_match.group(1)) if target_id_match else None,
            confidence=0.9,
        )

    if any(keyword in normalized for keyword in {"summary", "total", "how much"}):
        # Read-only summary request.
        return ParsedCommand(intent="summary", expense_date=expense_date, confidence=0.9)

    if any(keyword in normalized for keyword in {"list", "show", "view"}):
        # Read-only list request.
        return ParsedCommand(intent="list", expense_date=expense_date, confidence=0.9)

    if any(
        phrase in normalized
        for phrase in {
            "that's all",
            "thats all",
            "that is all",
            "thank you",
            "thanks",
            "done",
            "bye",
            "goodbye",
            "no more",
            "nothing else",
            "all done",
            "finish",
            "that's it",
            "thats it",
        }
    ):
        # End commands are used to close the call cleanly once the caller is
        # finished speaking.
        return ParsedCommand(intent="end", expense_date=expense_date, confidence=0.95)

    if any(keyword in normalized for keyword in {"add", "spent", "spend", "paid", "bought", "buy", "purchase"}):
        # Add commands are the main happy path for the voice workflow.
        category = _parse_category(normalized)
        if not category:
            category = _category_from_amount_tail(normalized)
        if not category:
            after_amount = re.split(r"\b\d+(?:,\d{3})*(?:\.\d{1,2})?\b", normalized, maxsplit=1)
            if len(after_amount) > 1:
                tail = after_amount[1].strip()
                tail = re.sub(r"^(for|on|of)\s+", "", tail)
                category = _clean_category(tail.split(" yesterday")[0].split(" today")[0].strip())
        return ParsedCommand(
            intent="add",
            amount=amount,
            category=category,
            expense_date=expense_date,
            description=transcript.strip(),
            confidence=0.98 if amount and category else 0.75,
        )

    if amount is not None:
        # Fallback: if the user gives only a partial phrase like
        # "150 for groceries expense", treat it as an add command when the
        # surrounding words still look expense-related.
        category = _parse_category(normalized)
        if not category:
            category = _category_from_amount_tail(normalized)
        if category or "expense" in normalized or "payment" in normalized or "bill" in normalized:
            if not category:
                after_amount = re.split(r"\b\d+(?:,\d{3})*(?:\.\d{1,2})?\b", normalized, maxsplit=1)
                if len(after_amount) > 1:
                    tail = after_amount[1].strip()
                    tail = re.sub(r"^(for|on|of|about|my|the|a|an)\s+", "", tail)
                    tail = tail.split(" expense")[0].strip() or None
                    category = _clean_category(tail)
            return ParsedCommand(
                intent="add",
                amount=amount,
                category=category,
                expense_date=expense_date,
                description=transcript.strip(),
                confidence=0.7 if category else 0.6,
            )

    # Unknown is explicit so the service layer can ask for clarification rather
    # than guessing and risking a bad write.
    return ParsedCommand(
        intent="unknown",
        amount=amount,
        category=_parse_category(normalized),
        expense_date=expense_date,
        description=transcript.strip(),
        confidence=0.2,
    )
