"""End-to-end tests for the voice expense backend.

These tests exercise the real FastAPI app entrypoint, the expense CRUD routes,
the parser behavior, and the Twilio-style voice flow using a temporary SQLite DB.
"""

import os
import sys
import tempfile
from pathlib import Path
import unittest
from datetime import date
from decimal import Decimal
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker


BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    # Make the backend importable when the tests are run from the repo root.
    sys.path.insert(0, str(BACKEND_ROOT))


class VoiceBackendTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Use a disposable SQLite database so the suite is isolated and safe to
        # run without touching local development data.
        cls.tmpdir = tempfile.TemporaryDirectory()
        db_path = Path(cls.tmpdir.name) / "voice_expenses.db"
        os.environ["OPENAI_API_KEY"] = "test"
        os.environ["DATABASE_URL"] = f"sqlite:///{db_path}"

        import app.database.session as db_session
        from app.database.base import Base
        from app.voice.models import CallLog, Expense
        from app.main import app

        # Swap the global engine/session factory to the test database before the
        # FastAPI app is exercised.
        db_session.engine = create_engine(
            os.environ["DATABASE_URL"],
            connect_args={"check_same_thread": False},
        )
        db_session.SessionLocal = sessionmaker(
            autocommit=False,
            autoflush=False,
            bind=db_session.engine,
        )

        Base.metadata.drop_all(bind=db_session.engine)
        Base.metadata.create_all(bind=db_session.engine)

        cls.client = TestClient(app)
        cls.db_session = db_session
        cls.Base = Base
        cls.CallLog = CallLog
        cls.Expense = Expense
        from app.auth.models import User

        cls.User = User

    @classmethod
    def tearDownClass(cls):
        cls.client.close()
        cls.db_session.engine.dispose()
        try:
            cls.tmpdir.cleanup()
        except PermissionError:
            # Windows can hold the SQLite file open briefly after TestClient shutdown.
            pass

    def setUp(self):
        # Reset the database between tests so every case starts from a known state.
        with self.db_session.SessionLocal() as db:
            db.query(self.CallLog).delete()
            db.query(self.Expense).delete()
            db.query(self.User).delete()
            db.commit()

        signup = self.client.post(
            "/api/v1/auth/signup",
            json={
                "email": "alice@example.com",
                "password": "password123",
                "phone_number": "+15551234567",
            },
        )
        self.assertEqual(signup.status_code, 200)
        self.user = signup.json()["user"]
        self.auth_headers = {"Authorization": f"Bearer {signup.json()['access_token']}"}
        self.caller_number = self.user["phone_number"]

    def test_health(self):
        # Health check verifies that the app booted successfully.
        response = self.client.get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "healthy"})

    def test_openapi_includes_voice_routes(self):
        # The OpenAPI schema should expose the public voice and expense routes.
        schema = self.client.get("/openapi.json").json()
        self.assertIn("/api/v1/expenses", schema["paths"])
        self.assertIn("/api/v1/voice/calls", schema["paths"])
        self.assertIn("/api/v1/summary/monthly", schema["paths"])

    def test_crud_lifecycle(self):
        # Validate the core portal-style CRUD flow end to end.
        create_response = self.client.post(
            "/api/v1/expenses",
            headers=self.auth_headers,
            json={
                "amount": "250.00",
                "category": "groceries",
                "description": "weekly shopping",
                "expense_date": "2026-06-20",
                "currency": "INR",
                "source": "portal",
            },
        )
        self.assertEqual(create_response.status_code, 200)
        created = create_response.json()
        self.assertEqual(created["category"], "groceries")
        self.assertEqual(created["amount"], "250.00")

        list_response = self.client.get("/api/v1/expenses", headers=self.auth_headers)
        self.assertEqual(list_response.status_code, 200)
        self.assertEqual(len(list_response.json()), 1)

        patch_response = self.client.patch(
            f"/api/v1/expenses/{created['id']}",
            headers=self.auth_headers,
            json={"amount": "320.00", "category": "food"},
        )
        self.assertEqual(patch_response.status_code, 200)
        updated = patch_response.json()
        self.assertEqual(updated["amount"], "320.00")
        self.assertEqual(updated["category"], "food")

        delete_response = self.client.delete(f"/api/v1/expenses/{created['id']}", headers=self.auth_headers)
        self.assertEqual(delete_response.status_code, 200)

        get_response = self.client.get(f"/api/v1/expenses/{created['id']}", headers=self.auth_headers)
        self.assertEqual(get_response.status_code, 404)

    def test_voice_add_flow_requires_confirmation_and_commits_on_yes(self):
        # Add flow should collect a command, ask for confirmation, and write only
        # after the user confirms.
        start_response = self.client.post(
            "/api/v1/voice/calls",
            headers=self.auth_headers,
            json={"caller_number": self.caller_number},
        )
        self.assertEqual(start_response.status_code, 200)
        call_id = start_response.json()["call_id"]

        first_turn = self.client.post(
            f"/api/v1/voice/calls/{call_id}/utterances",
            headers=self.auth_headers,
            json={"transcript": "Add 250 for groceries yesterday", "confirmed": False},
        )
        self.assertEqual(first_turn.status_code, 200)
        self.assertEqual(first_turn.json()["status"], "NEEDS_CONFIRMATION")
        self.assertEqual(first_turn.json()["parsed_intent"], "add")

        second_turn = self.client.post(
            f"/api/v1/voice/calls/{call_id}/utterances",
            headers=self.auth_headers,
            json={"transcript": "yes", "confirmed": True},
        )
        self.assertEqual(second_turn.status_code, 200)
        self.assertEqual(second_turn.json()["status"], "COMPLETED")
        self.assertIn("saved", second_turn.json()["message"].lower())

        expenses = self.client.get("/api/v1/expenses", headers=self.auth_headers).json()
        self.assertEqual(len(expenses), 1)
        self.assertEqual(expenses[0]["category"], "groceries")
        self.assertEqual(expenses[0]["amount"], "250.00")

    def test_low_confidence_transcript_uses_llm_fallback(self):
        # Low-confidence rule output should fall back to the LLM, persist the
        # normalized JSON payload, and still follow the normal confirmation flow.
        from app.voice.llm_parser import LLMParseResult
        from app.voice.parser import ParsedCommand

        with patch("app.voice.services.parse_command") as mock_rule_parser, patch(
            "app.voice.services.parse_command_with_llm"
        ) as mock_llm_parser:
            mock_rule_parser.return_value = ParsedCommand(
                intent="unknown",
                amount=None,
                category=None,
                expense_date=date(2026, 6, 23),
                description="buy books",
                confidence=0.2,
            )
            mock_llm_parser.return_value = LLMParseResult(
                command=ParsedCommand(
                    intent="add",
                    amount=Decimal("321.50"),
                    category="books",
                    expense_date=date(2026, 6, 22),
                    description="buy books",
                    confidence=0.91,
                ),
                raw_response={
                    "intent": "add",
                    "amount": "321.50",
                    "category": "books",
                    "expense_date": "2026-06-22",
                    "target_expense_id": None,
                    "description": "buy books",
                    "scope": None,
                    "confidence": 0.91,
                    "missing_fields": [],
                    "next_question": None,
                    "requires_follow_up": False,
                    "turn_state": "ready_for_confirmation",
                },
                missing_fields=[],
                next_question=None,
                requires_follow_up=False,
                turn_state="ready_for_confirmation",
            )

            start_response = self.client.post(
                "/api/v1/voice/calls",
                headers=self.auth_headers,
                json={"caller_number": self.caller_number},
            )
            self.assertEqual(start_response.status_code, 200)
            call_id = start_response.json()["call_id"]

            first_turn = self.client.post(
                f"/api/v1/voice/calls/{call_id}/utterances",
                headers=self.auth_headers,
                json={"transcript": "uh maybe buy some books", "confirmed": False},
            )
            self.assertEqual(first_turn.status_code, 200)
            self.assertEqual(first_turn.json()["status"], "NEEDS_CONFIRMATION")
            self.assertEqual(first_turn.json()["parsed_intent"], "add")
            self.assertEqual(first_turn.json()["parser_source"], "llm")

            confirm_turn = self.client.post(
                f"/api/v1/voice/calls/{call_id}/utterances",
                headers=self.auth_headers,
                json={"transcript": "yes", "confirmed": True},
            )
            self.assertEqual(confirm_turn.status_code, 200)
            self.assertEqual(confirm_turn.json()["status"], "COMPLETED")

            expenses = self.client.get("/api/v1/expenses", headers=self.auth_headers).json()
            self.assertEqual(len(expenses), 1)
            self.assertEqual(expenses[0]["category"], "books")
            self.assertEqual(expenses[0]["amount"], "321.50")

    def test_twilio_low_confidence_triggers_follow_up_loop(self):
        # Low Twilio speech confidence should push the transcript through the
        # LLM, store partial state, and ask successive questions until the
        # command is ready for confirmation.
        from app.voice.llm_parser import LLMParseResult
        from app.voice.parser import ParsedCommand

        first_llm = LLMParseResult(
            command=ParsedCommand(
                intent="add",
                amount=None,
                category="groceries",
                expense_date=date(2026, 6, 22),
                description="maybe something new",
                confidence=0.42,
            ),
            raw_response={
                "intent": "add",
                "amount": None,
                "category": "groceries",
                "expense_date": "2026-06-22",
                "target_expense_id": None,
                "description": "maybe something new",
                "scope": None,
                "confidence": 0.42,
                "missing_fields": ["amount"],
                "next_question": "How much did you spend on groceries?",
                "requires_follow_up": True,
                "turn_state": "collect_amount",
            },
            missing_fields=["amount"],
            next_question="How much did you spend on groceries?",
            requires_follow_up=True,
            turn_state="collect_amount",
        )
        second_llm = LLMParseResult(
            command=ParsedCommand(
                intent="add",
                amount=Decimal("250"),
                category="groceries",
                expense_date=date(2026, 6, 22),
                description="maybe something new",
                confidence=0.92,
            ),
            raw_response={
                "intent": "add",
                "amount": "250",
                "category": "groceries",
                "expense_date": "2026-06-22",
                "target_expense_id": None,
                "description": "maybe something new",
                "scope": None,
                "confidence": 0.92,
                "missing_fields": [],
                "next_question": None,
                "requires_follow_up": False,
                "turn_state": "ready_for_confirmation",
            },
            missing_fields=[],
            next_question=None,
            requires_follow_up=False,
            turn_state="ready_for_confirmation",
        )

        with patch("app.voice.services.parse_command_with_llm", side_effect=[first_llm, second_llm]) as mock_llm_parser:
            incoming = self.client.post(
                "/api/v1/voice/twilio/incoming",
                data={
                    "CallSid": "CA-low-confidence-1",
                    "From": self.caller_number,
                },
            )
            self.assertEqual(incoming.status_code, 200)

            first_turn = self.client.post(
                "/api/v1/voice/twilio/speech",
                data={
                    "CallSid": "CA-low-confidence-1",
                    "From": self.caller_number,
                    "SpeechResult": "Maybe something new.",
                    "Confidence": "0.12",
                },
            )
            self.assertEqual(first_turn.status_code, 200)
            self.assertIn("application/xml", first_turn.headers["content-type"])
            self.assertIn("How much did you spend on groceries?", first_turn.text)

            second_turn = self.client.post(
                "/api/v1/voice/twilio/speech",
                data={
                    "CallSid": "CA-low-confidence-1",
                    "From": self.caller_number,
                    "SpeechResult": "250",
                    "Confidence": "0.96",
                },
            )
            self.assertEqual(second_turn.status_code, 200)
            self.assertIn("application/xml", second_turn.headers["content-type"])
            self.assertIn("Confirm adding 250 groceries on 2026-06-22?", second_turn.text)

            confirm_turn = self.client.post(
                "/api/v1/voice/twilio/confirm",
                data={
                    "CallSid": "CA-low-confidence-1",
                    "From": self.caller_number,
                    "SpeechResult": "yes",
                },
            )
            self.assertEqual(confirm_turn.status_code, 200)
            self.assertIn("application/xml", confirm_turn.headers["content-type"])
            self.assertIn("Expense saved.", confirm_turn.text)

            expenses = self.client.get("/api/v1/expenses", headers=self.auth_headers).json()
            self.assertEqual(len(expenses), 1)
            self.assertEqual(expenses[0]["category"], "groceries")
            self.assertEqual(expenses[0]["amount"], "250.00")
            self.assertEqual(mock_llm_parser.call_count, 1)

    def test_twilio_low_confidence_without_clarification_state_uses_normal_parsing(self):
        # A low-confidence first turn should not jump into follow-up-answer mode
        # unless clarification state already exists for that call.
        from app.voice.llm_parser import LLMParseResult
        from app.voice.parser import ParsedCommand
        from app.voice import services as voice_services

        first_llm = LLMParseResult(
            command=ParsedCommand(
                intent="add",
                amount=Decimal("15"),
                category=None,
                expense_date=None,
                description="At $15.",
                confidence=0.42,
            ),
            raw_response={
                "intent": "add",
                "amount": "15",
                "category": None,
                "expense_date": None,
                "target_expense_id": None,
                "description": "At $15.",
                "scope": None,
                "confidence": 0.42,
                "missing_fields": ["category", "expense_date"],
                "next_question": "What category does this expense belong to?",
                "requires_follow_up": True,
                "turn_state": "collect_category",
            },
            missing_fields=["category", "expense_date"],
            next_question="What category does this expense belong to?",
            requires_follow_up=True,
            turn_state="collect_category",
        )

        with patch("app.voice.services.parse_command") as mock_rule_parser, patch(
            "app.voice.services.parse_command_with_llm", return_value=first_llm
        ) as mock_llm_parser, patch.object(
            voice_services.voice_flow_service,
            "_process_follow_up_answer",
            side_effect=AssertionError("follow-up answer flow should not be used without clarification state"),
        ) as mock_follow_up:
            mock_rule_parser.return_value = ParsedCommand(
                intent="unknown",
                amount=Decimal("15"),
                category=None,
                expense_date=None,
                description="At $15.",
                confidence=0.2,
            )

            incoming = self.client.post(
                "/api/v1/voice/twilio/incoming",
                data={
                    "CallSid": "CA-low-confidence-no-clarify",
                    "From": self.caller_number,
                },
            )
            self.assertEqual(incoming.status_code, 200)

            first_turn = self.client.post(
                "/api/v1/voice/twilio/speech",
                data={
                    "CallSid": "CA-low-confidence-no-clarify",
                    "From": self.caller_number,
                    "SpeechResult": "At $15.",
                    "Confidence": "0.67",
                },
            )
            self.assertEqual(first_turn.status_code, 200)
            self.assertIn("application/xml", first_turn.headers["content-type"])
            self.assertIn("What was the 15 expense for?", first_turn.text)
            self.assertEqual(mock_llm_parser.call_count, 1)
            mock_follow_up.assert_not_called()

    def test_twilio_speech_yes_can_confirm_pending_command(self):
        # Some Twilio setups send the confirmation phrase back to the speech
        # webhook. That should still save the pending command.
        from app.voice.parser import ParsedCommand

        with patch("app.voice.services.parse_command") as mock_rule_parser:
            mock_rule_parser.return_value = ParsedCommand(
                intent="add",
                amount=Decimal("52"),
                category="walmart",
                expense_date=date(2026, 6, 21),
                description="Add 52 for walmart on Jun21",
                confidence=0.98,
            )

            start_response = self.client.post(
                "/api/v1/voice/twilio/incoming",
                data={
                    "CallSid": "CA-confirm-on-speech",
                    "From": self.caller_number,
                },
            )
            self.assertEqual(start_response.status_code, 200)

            first_turn = self.client.post(
                "/api/v1/voice/twilio/speech",
                data={
                    "CallSid": "CA-confirm-on-speech",
                    "From": self.caller_number,
                    "SpeechResult": "Add 52 for walmart on Jun21",
                    "Confidence": "0.95",
                },
            )
            self.assertEqual(first_turn.status_code, 200)
            self.assertIn("Confirm adding 52 walmart on 2026-06-21?", first_turn.text)

            yes_turn = self.client.post(
                "/api/v1/voice/twilio/speech",
                data={
                    "CallSid": "CA-confirm-on-speech",
                    "From": self.caller_number,
                    "SpeechResult": "yes",
                    "Confidence": "0.99",
                },
            )
            self.assertEqual(yes_turn.status_code, 200)
            self.assertIn("application/xml", yes_turn.headers["content-type"])

            expenses = self.client.get("/api/v1/expenses", headers=self.auth_headers).json()
            self.assertEqual(len(expenses), 1)
            self.assertEqual(expenses[0]["category"], "walmart")
            self.assertEqual(expenses[0]["amount"], "52.00")

    def test_twilio_confirm_accepts_punctuation(self):
        # Twilio confirmation payloads can include punctuation like "Yes.".
        from app.voice.parser import ParsedCommand

        with patch("app.voice.services.parse_command") as mock_rule_parser:
            mock_rule_parser.return_value = ParsedCommand(
                intent="add",
                amount=Decimal("18"),
                category="coffee",
                expense_date=date(2026, 6, 21),
                description="Add 18 for coffee",
                confidence=0.98,
            )

            start_response = self.client.post(
                "/api/v1/voice/twilio/incoming",
                data={
                    "CallSid": "CA-confirm-punct",
                    "From": self.caller_number,
                },
            )
            self.assertEqual(start_response.status_code, 200)

            first_turn = self.client.post(
                "/api/v1/voice/twilio/speech",
                data={
                    "CallSid": "CA-confirm-punct",
                    "From": self.caller_number,
                    "SpeechResult": "Add 18 for coffee",
                    "Confidence": "0.95",
                },
            )
            self.assertEqual(first_turn.status_code, 200)
            self.assertIn("Confirm adding 18 coffee on 2026-06-21?", first_turn.text)

            confirm_turn = self.client.post(
                "/api/v1/voice/twilio/confirm",
                data={
                    "CallSid": "CA-confirm-punct",
                    "From": self.caller_number,
                    "SpeechResult": "Yes, to confirm.",
                },
            )
            self.assertEqual(confirm_turn.status_code, 200)
            self.assertIn("application/xml", confirm_turn.headers["content-type"])

            expenses = self.client.get("/api/v1/expenses", headers=self.auth_headers).json()
            self.assertEqual(len(expenses), 1)
            self.assertEqual(expenses[0]["category"], "coffee")
            self.assertEqual(expenses[0]["amount"], "18.00")

    def test_llm_fallback_preserves_explicit_date_and_category_from_rule_parser(self):
        # The LLM can hallucinate a different date or category; explicit values
        # extracted from the transcript should win when the transcript states them.
        from app.voice.llm_parser import LLMParseResult
        from app.voice.parser import ParsedCommand

        llm_result = LLMParseResult(
            command=ParsedCommand(
                intent="add",
                amount=Decimal("22"),
                category="Retail",
                expense_date=date(2023, 6, 21),
                description="Add $22 for Walmart on June 21st.",
                confidence=0.9,
            ),
            raw_response={
                "intent": "add",
                "amount": "22",
                "category": "Retail",
                "expense_date": "2023-06-21",
                "target_expense_id": None,
                "description": "Add $22 for Walmart on June 21st.",
                "scope": None,
                "confidence": 0.9,
                "missing_fields": [],
                "next_question": None,
                "requires_follow_up": False,
                "turn_state": "ready_for_confirmation",
            },
            missing_fields=[],
            next_question=None,
            requires_follow_up=False,
            turn_state="ready_for_confirmation",
        )

        with patch("app.voice.services.parse_command") as mock_rule_parser, patch(
            "app.voice.services.parse_command_with_llm", return_value=llm_result
        ):
            mock_rule_parser.return_value = ParsedCommand(
                intent="add",
                amount=Decimal("22"),
                category="walmart.",
                expense_date=date(2026, 6, 21),
                description="Add $22 for Walmart on June 21st.",
                confidence=0.2,
            )

            start_response = self.client.post(
                "/api/v1/voice/twilio/incoming",
                data={
                    "CallSid": "CA-date-preserve",
                    "From": self.caller_number,
                },
            )
            self.assertEqual(start_response.status_code, 200)

            first_turn = self.client.post(
                "/api/v1/voice/twilio/speech",
                data={
                    "CallSid": "CA-date-preserve",
                    "From": self.caller_number,
                    "SpeechResult": "Add $22 for Walmart on June 21st.",
                    "Confidence": "0.816345",
                },
            )
            self.assertEqual(first_turn.status_code, 200)
            self.assertIn("application/xml", first_turn.headers["content-type"])
            self.assertIn("Confirm adding 22 walmart on 2026-06-21?", first_turn.text)

    def test_high_confidence_partial_add_keeps_clarification_context(self):
        # A partial add from the normal transcript path must store clarification
        # state so the next answer can merge back into the original add intent.
        from app.voice.llm_parser import LLMParseResult
        from app.voice.parser import ParsedCommand

        partial_llm = LLMParseResult(
            command=ParsedCommand(
                intent="add",
                amount=Decimal("15"),
                category=None,
                expense_date=None,
                description="Add $15.",
                confidence=0.8,
            ),
            raw_response={
                "intent": "add",
                "amount": "15",
                "category": None,
                "expense_date": None,
                "target_expense_id": None,
                "description": "Add $15.",
                "scope": None,
                "confidence": 0.8,
                "missing_fields": ["category", "expense_date", "description"],
                "next_question": "What category does this expense belong to?",
                "requires_follow_up": True,
                "turn_state": "collect_category",
            },
            missing_fields=["category", "expense_date", "description"],
            next_question="What category does this expense belong to?",
            requires_follow_up=True,
            turn_state="collect_category",
        )

        with patch("app.voice.services.parse_command") as mock_rule_parser, patch(
            "app.voice.services.parse_command_with_llm", return_value=partial_llm
        ):
            mock_rule_parser.return_value = ParsedCommand(
                intent="add",
                amount=Decimal("15"),
                category=None,
                expense_date=None,
                description="Add $15.",
                confidence=0.2,
            )
            start_response = self.client.post(
                "/api/v1/voice/twilio/incoming",
                data={
                    "CallSid": "CA-partial-add",
                    "From": self.caller_number,
                },
            )
            self.assertEqual(start_response.status_code, 200)

            first_turn = self.client.post(
                "/api/v1/voice/twilio/speech",
                data={
                    "CallSid": "CA-partial-add",
                    "From": self.caller_number,
                    "SpeechResult": "Add $15.",
                    "Confidence": "0.96",
                },
            )
            self.assertEqual(first_turn.status_code, 200)
            self.assertIn("expense for", first_turn.text.lower())

        second_turn = self.client.post(
            "/api/v1/voice/twilio/speech",
            data={
                "CallSid": "CA-partial-add",
                "From": self.caller_number,
                "SpeechResult": "$22 for June 21st.",
                "Confidence": "0.89",
            },
        )
        self.assertEqual(second_turn.status_code, 200)
        self.assertIn("expense for", second_turn.text.lower())

        third_turn = self.client.post(
            "/api/v1/voice/twilio/speech",
            data={
                "CallSid": "CA-partial-add",
                "From": self.caller_number,
                "SpeechResult": "spent on groceries",
                "Confidence": "0.93",
            },
        )
        self.assertEqual(third_turn.status_code, 200)
        self.assertIn("Confirm adding 22 groceries on 2026-06-21?", third_turn.text)

        confirm_turn = self.client.post(
            "/api/v1/voice/twilio/confirm",
            data={
                "CallSid": "CA-partial-add",
                "From": self.caller_number,
                "SpeechResult": "Yes.",
            },
        )
        self.assertEqual(confirm_turn.status_code, 200)
        expenses = self.client.get("/api/v1/expenses", headers=self.auth_headers).json()
        self.assertEqual(len(expenses), 1)
        self.assertEqual(expenses[0]["amount"], "22.00")
        self.assertEqual(expenses[0]["category"], "groceries")

    def test_voice_delete_last_expense_flow(self):
        # Deleting the last expense is a useful voice shortcut and should still
        # require confirmation before it mutates data.
        self.client.post(
            "/api/v1/expenses",
            headers=self.auth_headers,
            json={
                "amount": "99.99",
                "category": "coffee",
                "description": "latte",
                "expense_date": "2026-06-20",
                "currency": "INR",
                "source": "portal",
            },
        )

        start_response = self.client.post(
            "/api/v1/voice/calls",
            headers=self.auth_headers,
            json={"caller_number": self.caller_number},
        )
        call_id = start_response.json()["call_id"]

        prompt = self.client.post(
            f"/api/v1/voice/calls/{call_id}/utterances",
            headers=self.auth_headers,
            json={"transcript": "delete last expense", "confirmed": False},
        ).json()
        self.assertEqual(prompt["parsed_intent"], "delete")
        self.assertEqual(prompt["status"], "NEEDS_CONFIRMATION")

        final = self.client.post(
            f"/api/v1/voice/calls/{call_id}/utterances",
            headers=self.auth_headers,
            json={"transcript": "confirm", "confirmed": True},
        ).json()
        self.assertEqual(final["status"], "COMPLETED")

        list_response = self.client.get("/api/v1/expenses", headers=self.auth_headers)
        self.assertEqual(list_response.status_code, 200)
        self.assertEqual(list_response.json(), [])

    def test_twilio_webhook_incoming_and_confirm_flow(self):
        # Twilio webhooks are form encoded and should return TwiML XML.
        incoming = self.client.post(
            "/api/v1/voice/twilio/incoming",
            data={
                "CallSid": "CA123456789",
                "From": self.caller_number,
            },
        )
        self.assertEqual(incoming.status_code, 200)
        self.assertIn("application/xml", incoming.headers["content-type"])
        self.assertIn("<Gather", incoming.text)

        speech = self.client.post(
            "/api/v1/voice/twilio/speech",
            data={
                "CallSid": "CA123456789",
                "From": self.caller_number,
                "SpeechResult": "Add 180 for coffee yesterday",
            },
        )
        self.assertEqual(speech.status_code, 200)
        self.assertIn("<Gather", speech.text)
        self.assertIn("confirm", speech.text.lower())

        speech_get = self.client.get(
            "/api/v1/voice/twilio/speech",
            params={
                "CallSid": "CA123456789",
                "From": self.caller_number,
                "SpeechResult": "Add 180 for coffee yesterday",
            },
        )
        self.assertEqual(speech_get.status_code, 200)
        self.assertIn("<Gather", speech_get.text)

        confirm = self.client.post(
            "/api/v1/voice/twilio/confirm",
            data={
                "CallSid": "CA123456789",
                "From": self.caller_number,
                "SpeechResult": "yes",
            },
        )
        self.assertEqual(confirm.status_code, 200)
        self.assertIn("<Gather", confirm.text)

        expenses = self.client.get("/api/v1/expenses", headers=self.auth_headers).json()
        self.assertEqual(len(expenses), 1)
        self.assertEqual(expenses[0]["category"], "coffee")

    def test_summary_returns_totals(self):
        # Monthly summary should aggregate active expenses by category.
        self.client.post(
            "/api/v1/expenses",
            headers=self.auth_headers,
            json={
                "amount": "100.00",
                "category": "food",
                "description": "lunch",
                "expense_date": "2026-06-20",
                "currency": "INR",
                "source": "portal",
            },
        )
        self.client.post(
            "/api/v1/expenses",
            headers=self.auth_headers,
            json={
                "amount": "200.00",
                "category": "travel",
                "description": "cab",
                "expense_date": "2026-06-20",
                "currency": "INR",
                "source": "portal",
            },
        )
        response = self.client.get("/api/v1/summary/monthly", headers=self.auth_headers)
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["total_amount"], "300.00")
        self.assertEqual(payload["by_category"]["food"], "100.00")
        self.assertEqual(payload["by_category"]["travel"], "200.00")

    def test_expenses_are_isolated_per_account(self):
        # Two accounts should only see their own saved expenses.
        second_signup = self.client.post(
            "/api/v1/auth/signup",
            json={
                "email": "bob@example.com",
                "password": "password123",
                "phone_number": "+15557654321",
            },
        )
        self.assertEqual(second_signup.status_code, 200)
        second_headers = {"Authorization": f"Bearer {second_signup.json()['access_token']}"}

        self.client.post(
            "/api/v1/expenses",
            headers=self.auth_headers,
            json={
                "amount": "10.00",
                "category": "coffee",
                "description": "latte",
                "expense_date": "2026-06-20",
                "currency": "INR",
                "source": "portal",
            },
        )
        self.client.post(
            "/api/v1/expenses",
            headers=second_headers,
            json={
                "amount": "20.00",
                "category": "snacks",
                "description": "chips",
                "expense_date": "2026-06-20",
                "currency": "INR",
                "source": "portal",
            },
        )

        mine = self.client.get("/api/v1/expenses", headers=self.auth_headers).json()
        theirs = self.client.get("/api/v1/expenses", headers=second_headers).json()
        self.assertEqual(len(mine), 1)
        self.assertEqual(mine[0]["category"], "coffee")
        self.assertEqual(len(theirs), 1)
        self.assertEqual(theirs[0]["category"], "snacks")

    def test_update_phone_number_links_existing_account(self):
        # An existing account should be able to attach a phone number later.
        response = self.client.patch(
            "/api/v1/auth/me/phone",
            headers=self.auth_headers,
            json={"phone_number": "+12367889883"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["phone_number"], "+12367889883")

        me = self.client.get("/api/v1/auth/me", headers=self.auth_headers).json()
        self.assertEqual(me["phone_number"], "+12367889883")

    def test_signup_rejects_duplicate_phone_number(self):
        # A new account cannot reuse a phone number that already exists.
        duplicate = self.client.post(
            "/api/v1/auth/signup",
            json={
                "email": "second@example.com",
                "password": "password123",
                "phone_number": self.caller_number,
            },
        )
        self.assertEqual(duplicate.status_code, 409)
        self.assertIn("phone number", duplicate.json()["detail"].lower())

    def test_update_phone_rejects_duplicate_phone_number(self):
        # Updating a profile phone number should also enforce uniqueness.
        other = self.client.post(
            "/api/v1/auth/signup",
            json={
                "email": "bob@example.com",
                "password": "password123",
                "phone_number": "+15557654321",
            },
        )
        self.assertEqual(other.status_code, 200)

        response = self.client.patch(
            "/api/v1/auth/me/phone",
            headers=self.auth_headers,
            json={"phone_number": "+15557654321"},
        )
        self.assertEqual(response.status_code, 409)
        self.assertIn("phone number", response.json()["detail"].lower())

    def test_parser_covers_common_voice_phrases(self):
        # Regression coverage for the current rule-based parser.
        from app.voice.parser import parse_command

        parsed = parse_command("Add 250 for groceries yesterday")
        self.assertEqual(parsed.intent, "add")
        self.assertEqual(str(parsed.amount), "250")
        self.assertEqual(parsed.category, "groceries")

        parsed_end = parse_command("That's all. Thank you.")
        self.assertEqual(parsed_end.intent, "end")

        parsed_update = parse_command("update expense 2 to 320 for food")
        self.assertEqual(parsed_update.intent, "update")
        self.assertEqual(parsed_update.target_expense_id, 2)
        self.assertEqual(str(parsed_update.amount), "320")

        parsed_delete = parse_command("delete last expense")
        self.assertEqual(parsed_delete.intent, "delete")
        self.assertEqual(parsed_delete.scope, "last")

        parsed_fallback_add = parse_command("150 for Walmart expense")
        self.assertEqual(parsed_fallback_add.intent, "add")
        self.assertEqual(str(parsed_fallback_add.amount), "150")
        self.assertEqual(parsed_fallback_add.category, "walmart")

        parsed_follow_up = parse_command("250, INR entertainment.")
        self.assertEqual(parsed_follow_up.intent, "add")
        self.assertEqual(str(parsed_follow_up.amount), "250")
        self.assertEqual(parsed_follow_up.category, "entertainment")

        parsed_jun = parse_command("Add 52 for walmart on Jun21")
        self.assertEqual(parsed_jun.intent, "add")
        self.assertEqual(str(parsed_jun.amount), "52")
        self.assertEqual(parsed_jun.category, "walmart")
        self.assertEqual(parsed_jun.expense_date, date(2026, 6, 21))

    def test_twilio_end_of_call_phrase_returns_final_twiml(self):
        # Ending phrases should stop the gather loop and close the call cleanly.
        start_response = self.client.post(
            "/api/v1/voice/calls",
            headers=self.auth_headers,
            json={"caller_number": self.caller_number},
        )
        self.assertEqual(start_response.status_code, 200)
        call_id = start_response.json()["call_id"]

        end_response = self.client.post(
            f"/api/v1/voice/calls/{call_id}/utterances",
            headers=self.auth_headers,
            json={"transcript": "That's all. Thank you.", "confirmed": False},
        )
        self.assertEqual(end_response.status_code, 200)
        self.assertEqual(end_response.json()["status"], "COMPLETED")

        twilio_end = self.client.post(
            "/api/v1/voice/twilio/speech",
            data={
                "CallSid": "CAEND0001",
                "From": self.caller_number,
                "SpeechResult": "That's all. Thank you.",
            },
        )
        self.assertEqual(twilio_end.status_code, 200)
        self.assertIn("application/xml", twilio_end.headers["content-type"])
        self.assertNotIn("<Gather", twilio_end.text)
        self.assertIn("<Hangup/>", twilio_end.text)
        self.assertIn("Goodbye", twilio_end.text)

    def test_end_phrase_auto_saves_pending_add(self):
        # A wrap-up phrase after a pending add should auto-save the expense and
        # end the call without requiring a second yes/no confirmation.
        start_response = self.client.post(
            "/api/v1/voice/calls",
            headers=self.auth_headers,
            json={"caller_number": self.caller_number},
        )
        call_id = start_response.json()["call_id"]

        first_turn = self.client.post(
            f"/api/v1/voice/calls/{call_id}/utterances",
            headers=self.auth_headers,
            json={"transcript": "Add 480 for utilities yesterday", "confirmed": False},
        )
        self.assertEqual(first_turn.json()["status"], "NEEDS_CONFIRMATION")

        final_turn = self.client.post(
            f"/api/v1/voice/calls/{call_id}/utterances",
            headers=self.auth_headers,
            json={"transcript": "That's all, thank you.", "confirmed": False},
        )
        self.assertEqual(final_turn.status_code, 200)
        self.assertEqual(final_turn.json()["status"], "COMPLETED")

        expenses = self.client.get("/api/v1/expenses", headers=self.auth_headers).json()
        self.assertEqual(len(expenses), 1)
        self.assertEqual(expenses[0]["category"], "utilities")
        self.assertEqual(expenses[0]["amount"], "480.00")

    def test_end_phrase_does_not_auto_approve_pending_update_or_delete(self):
        # Update/delete still require explicit confirmation even if the caller
        # tries to end the call.
        self.client.post(
            "/api/v1/expenses",
            headers=self.auth_headers,
            json={
                "amount": "75.00",
                "category": "transport",
                "description": "bus",
                "expense_date": "2026-06-20",
                "currency": "INR",
                "source": "portal",
            },
        )

        start_response = self.client.post(
            "/api/v1/voice/calls",
            headers=self.auth_headers,
            json={"caller_number": self.caller_number},
        )
        call_id = start_response.json()["call_id"]

        prompt = self.client.post(
            f"/api/v1/voice/calls/{call_id}/utterances",
            headers=self.auth_headers,
            json={"transcript": "update expense 1 to 90 for transport", "confirmed": False},
        ).json()
        self.assertEqual(prompt["status"], "NEEDS_CONFIRMATION")
        self.assertEqual(prompt["parsed_intent"], "update")

        end_attempt = self.client.post(
            f"/api/v1/voice/calls/{call_id}/utterances",
            headers=self.auth_headers,
            json={"transcript": "That's all, thank you.", "confirmed": False},
        ).json()
        self.assertEqual(end_attempt["status"], "NEEDS_CONFIRMATION")
        self.assertIn("confirm the pending update", end_attempt["message"].lower())


if __name__ == "__main__":
    unittest.main()
