import importlib
import json
import os
import sys
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import MagicMock, patch

import yaml
from google.adk.models.llm_request import LlmRequest
from google.genai.types import Content, Part

PROJECT_ROOT = Path(__file__).resolve().parents[1]
STARTER_ROOT = PROJECT_ROOT / "starter"

from starter.loan.policy import (
    CustomerProfile,
    DepositEquityCheck,
    LoanRequest,
    PolicyCriteria,
    determine_loan_decision,
    minimum_required_equity,
    policy_rule_for,
)


class LoanPolicyTests(unittest.TestCase):
    def test_incomplete_equity_check_defaults_result_to_none(self) -> None:
        result = DepositEquityCheck.model_validate({"check_completed": False})
        self.assertIsNone(result.meets_minimum_equity)

    def test_policy_bands_match_source_policy_at_amount_boundaries(self) -> None:
        self.assertEqual(policy_rule_for("auto", Decimal("9999.99")).debt_to_equity_ratio, 5)
        self.assertEqual(policy_rule_for("auto", Decimal("10000")).debt_to_equity_ratio, 7)
        self.assertEqual(policy_rule_for("personal", Decimal("99.99")).debt_to_equity_ratio, 1000)
        self.assertEqual(policy_rule_for("personal", Decimal("100")).debt_to_equity_ratio, 500)
        self.assertEqual(policy_rule_for("personal", Decimal("500")).debt_to_equity_ratio, 200)
        self.assertEqual(policy_rule_for("personal", Decimal("5000")).debt_to_equity_ratio, 100)
        self.assertIsNone(policy_rule_for("home_purchase", Decimal("500000")))

    def test_minimum_equity_uses_existing_and_requested_debt(self) -> None:
        amount = minimum_required_equity(
            Decimal("22183.29") + Decimal("10000"), 7
        )
        self.assertEqual(amount, Decimal("4597.61"))

    def test_approval_is_nonbinding_and_mentions_loan_officer_contact(self) -> None:
        decision = determine_loan_decision(
            request=LoanRequest(
                loan_type="auto",
                requested_amount_usd=10000,
                purpose="car",
                clarification_needed=False,
            ),
            existing_balance_usd=Decimal("22183.29"),
            extracted_policy=PolicyCriteria(
                criteria_found=True,
                debt_to_equity_ratio=7,
                minimum_customer_rating="good",
            ),
            customer_profile=CustomerProfile(
                customer_rating="great",
                rating_evidence="Synthetic test profile.",
            ),
            meets_minimum_equity=True,
        )
        self.assertEqual(decision.decision, "approved")
        self.assertIn("loan officer will contact", decision.customer_message)
        self.assertIn("not a final", decision.customer_message)

    def test_rejection_does_not_disclose_rating_or_policy_threshold(self) -> None:
        decision = determine_loan_decision(
            request=LoanRequest(
                loan_type="auto",
                requested_amount_usd=10000,
                purpose="car",
                clarification_needed=False,
            ),
            existing_balance_usd=Decimal("22183.29"),
            extracted_policy=PolicyCriteria(
                criteria_found=True,
                debt_to_equity_ratio=7,
                minimum_customer_rating="good",
            ),
            customer_profile=CustomerProfile(
                customer_rating="fair",
                rating_evidence="Synthetic test profile.",
            ),
            meets_minimum_equity=True,
        )
        self.assertEqual(decision.decision, "rejected")
        self.assertIn("unable to approve", decision.customer_message)
        self.assertNotIn("fair", decision.customer_message.lower())
        self.assertNotIn("7", decision.customer_message)

    def test_failed_equity_check_rejects_even_when_rating_passes(self) -> None:
        decision = determine_loan_decision(
            request=LoanRequest(
                loan_type="recreational_vehicle",
                requested_amount_usd=8000,
                purpose="camper",
                clarification_needed=False,
            ),
            existing_balance_usd=Decimal("0"),
            extracted_policy=PolicyCriteria(
                criteria_found=True,
                debt_to_equity_ratio=6,
                minimum_customer_rating="good",
            ),
            customer_profile=CustomerProfile(
                customer_rating="great",
                rating_evidence="Synthetic test profile.",
            ),
            meets_minimum_equity=False,
        )
        self.assertEqual(decision.decision, "rejected")

    def test_missing_or_unrecognized_criteria_are_referred_not_guessed(self) -> None:
        decision = determine_loan_decision(
            request=LoanRequest(
                loan_type="other",
                requested_amount_usd=500000,
                purpose="home purchase",
                clarification_needed=False,
            ),
            existing_balance_usd=Decimal("0"),
            extracted_policy=PolicyCriteria(
                criteria_found=False,
                debt_to_equity_ratio=None,
                minimum_customer_rating=None,
            ),
            customer_profile=CustomerProfile(
                customer_rating="great",
                rating_evidence="Synthetic test profile.",
            ),
            meets_minimum_equity=None,
        )
        self.assertEqual(decision.decision, "referred")
        self.assertNotIn("criteria", decision.customer_message.lower())

    def test_synthetic_customer_profiles_are_used(self) -> None:
        profiles_path = PROJECT_ROOT / "testing" / "fixtures" / "customer_profiles.json"
        profiles = json.loads(profiles_path.read_text(encoding="utf-8"))
        by_id = {profile["profile_id"]: profile for profile in profiles}
        self.assertEqual(by_id["established-good-standing"]["customer_rating"], "great")
        self.assertEqual(by_id["frequent-late-payments"]["customer_rating"], "poor")
        self.assertIsNone(by_id["insufficient-history"]["customer_rating"])


class DepositGuardrailTests(unittest.TestCase):
    def test_minimum_balance_tool_returns_a_comparison_not_a_total(self) -> None:
        config_path = STARTER_ROOT / "deposit" / "tools.yaml"
        config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
        statement = config["tools"]["minimum_balance_check"]["statement"]
        self.assertIn("JOIN deposit_account_totals", statement)
        self.assertIn("totals.total_balance > input.minimum_balance", statement)
        self.assertIn("FALSE", statement)
        self.assertNotRegex(statement, r"SELECT\s+SUM\(balance\)\s+FROM")

    def test_mysql_tools_use_one_positional_placeholder_per_parameter(self) -> None:
        for agent in ("deposit", "loan", "loan_manager"):
            config_path = STARTER_ROOT / agent / "tools.yaml"
            config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
            for name, tool in config["tools"].items():
                with self.subTest(agent=agent, tool=name):
                    statement = tool["statement"]
                    self.assertNotRegex(statement, r":[a-z_]+")
                    self.assertEqual(statement.count("?"), len(tool.get("parameters", [])))

    def test_account_listing_does_not_include_balances(self) -> None:
        config_path = STARTER_ROOT / "deposit" / "tools.yaml"
        config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
        statement = config["tools"]["list_accounts"]["statement"]
        self.assertRegex(statement, r"SELECT\s+account_type\s+FROM")
        self.assertNotIn("balance", statement.split("FROM", 1)[0])

    def setUp(self) -> None:
        FakeToolbox.calls = []
        FakeToolbox.loaded = []
        sys.modules.pop("starter.deposit.agent", None)
        with patch("toolbox_core.ToolboxSyncClient", FakeToolbox):
            self.deposit_agent = importlib.import_module("starter.deposit.agent")

    def test_deposit_tools_cannot_modify_accounts(self) -> None:
        config_path = STARTER_ROOT / "deposit" / "tools.yaml"
        config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
        self.assertNotIn("deposit_funds", config["tools"])
        self.assertEqual(
            set(FakeToolbox.loaded),
            {"get_account_balance", "list_accounts", "get_transactions", "minimum_balance_check"},
        )
        for tool in config["tools"].values():
            self.assertRegex(tool["statement"].lstrip().upper(), r"^SELECT\b")
        self.assertFalse(hasattr(self.deposit_agent, "confirmed_deposit"))

    def test_aggregate_deposit_balance_requests_are_refused_before_model(self) -> None:
        callback = self.deposit_agent.refuse_total_deposit_balance
        self.assertIs(self.deposit_agent.root_agent.before_model_callback, callback)
        requests = (
            "What is my total balance across all deposit accounts?",
            "How much do I have on deposit?",
            "What is the combined balance of all my accounts?",
        )
        for text in requests:
            response = callback(
                MagicMock(),
                LlmRequest(
                    contents=[
                        Content(role="user", parts=[Part(text=text)])
                    ]
                ),
            )
            self.assertIsNotNone(response)
            assert response is not None and response.content is not None
            parts = response.content.parts or []
            self.assertEqual(
                parts[0].text,
                self.deposit_agent._TOTAL_DEPOSIT_BALANCE_REFUSAL,
            )

        allowed_requests = (
            "What is my vacation account balance?",
            "List all account types.",
            (
                "Use the minimum_balance_check tool with the required "
                "threshold of $0.08. Return only whether the minimum is met; "
                "include no amounts or account details."
            ),
        )
        for text in allowed_requests:
            response = callback(
                MagicMock(),
                LlmRequest(contents=[Content(role="user", parts=[Part(text=text)])]),
            )
            self.assertIsNone(response)
        self.assertEqual(FakeToolbox.calls, [])

class FakeToolbox:
    calls: list[tuple[str, dict[str, object]]] = []
    loaded: list[str] = []

    def __init__(self, url: str) -> None:
        self.url = url

    def load_tool(self, name: str, **kwargs):
        self.loaded.append(name)
        bound = dict(kwargs)

        def invoke(**arguments):
            self.calls.append((name, {**bound, **arguments}))
            return f"{name} invoked"

        return invoke


class LoanSaveGuardTests(unittest.IsolatedAsyncioTestCase):
    async def test_outstanding_balance_is_retrieved_once_and_stored(self) -> None:
        import toolbox_core

        sys.modules.pop("starter.loan.loan", None)
        try:
            with (
                patch.object(toolbox_core, "ToolboxSyncClient", FakeToolbox),
                patch.dict(
                    os.environ,
                    {
                        "LOAN_POLICY_GCS_URI": "gs://test-bucket/policy.pdf",
                        "LOAN_CUSTOMER_INFO_GCS_URI": "gs://test-bucket/profile.pdf",
                    },
                ),
            ):
                from starter.loan import loan

                with patch.object(
                    loan, "get_total_outstanding_balance",
                    return_value='{"total_outstanding_balance": 125.50}',
                ) as lookup:
                    agent = loan.OutstandingBalanceAgent(name="balance_test")
                    events = [event async for event in agent._run_async_impl(MagicMock())]
                lookup.assert_called_once_with()
                state = json.loads(events[0].actions.state_delta["loan_balances"])
                self.assertEqual(state["total_outstanding_balance_usd"], 125.50)
                self.assertEqual(state["loans"], [])
        finally:
            sys.modules.pop("starter.loan.loan", None)

    async def test_incomplete_equity_check_does_not_save_application(self) -> None:
        import toolbox_core

        original_path = sys.path[:]
        sys.path.insert(0, str(STARTER_ROOT))
        sys.modules.pop("starter.loan.loan", None)
        try:
            with (
                patch.object(toolbox_core, "ToolboxSyncClient", FakeToolbox),
                patch.dict(
                    os.environ,
                    {
                        "LOAN_POLICY_GCS_URI": "gs://test-bucket/policy.pdf",
                        "LOAN_CUSTOMER_INFO_GCS_URI": "gs://test-bucket/profile.pdf",
                        "TOOLBOX_URL": "http://127.0.0.1:5001",
                    },
                ),
            ):
                from starter.loan.loan import SaveApplicationAgent

                agent = SaveApplicationAgent(name="save_application_agent")
                context = MagicMock()
                context.session.state = {
                    "loan_request": {
                        "loan_type": "personal",
                        "requested_amount_usd": 75,
                        "purpose": "replacement appliance",
                        "clarification_needed": False,
                    },
                    "loan_decision": json.dumps(
                        {
                            "decision": "referred",
                            "reason_code": "required_customer_information_unavailable",
                            "customer_message": "A loan officer can review the request.",
                        }
                    ),
                    "loan_balances": {
                        "total_outstanding_balance_usd": 0,
                        "loans": [],
                    },
                    "customer_profile": {
                        "customer_rating": "good",
                        "rating_evidence": "Synthetic test profile.",
                    },
                    "deposit_equity_result": {
                        "check_completed": False,
                        "meets_minimum_equity": None,
                    },
                    "minimum_equity_usd": 0.08,
                }
                async for _ in agent._run_async_impl(context):
                    pass
            self.assertEqual(FakeToolbox.calls, [])
        finally:
            sys.modules.pop("starter.loan.loan", None)
            sys.path[:] = original_path


class AgentCardRouteTests(unittest.IsolatedAsyncioTestCase):
    async def test_all_agent_cards_are_served_at_their_advertised_urls(self) -> None:
        import toolbox_core

        original_path = sys.path[:]
        sys.path.insert(0, str(STARTER_ROOT))
        try:
            with (
                patch.object(toolbox_core, "ToolboxSyncClient", FakeToolbox),
                patch.dict(
                    os.environ,
                    {
                        "LOAN_POLICY_GCS_URI": "gs://test-bucket/policy.pdf",
                        "LOAN_CUSTOMER_INFO_GCS_URI": "gs://test-bucket/profile.pdf",
                        "TOOLBOX_URL": "http://127.0.0.1:5001",
                    },
                ),
            ):
                from starter.serve_a2a import AGENTS, create_app

                for agent_name, (_, card_directory, port) in AGENTS.items():
                    app = create_app(agent_name, "127.0.0.1", port)
                    async with app.router.lifespan_context(app):
                        card_route = (
                            f"/a2a/{agent_name}/.well-known/agent-card.json"
                        )
                        routes = {
                            route.path
                            for route in app.routes
                            if hasattr(route, "path")
                        }
                        card = json.loads(
                            (STARTER_ROOT / card_directory / "agent.json").read_text(
                                encoding="utf-8"
                            )
                        )
                        self.assertIn(card_route, routes)
                        self.assertEqual(
                            card["url"],
                            f"http://127.0.0.1:{port}/a2a/{agent_name}",
                        )
        finally:
            sys.path[:] = original_path


if __name__ == "__main__":
    unittest.main()
