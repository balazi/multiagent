import json
import os
from decimal import Decimal
from pathlib import Path
from typing import Any, AsyncGenerator, TypeVar

from google.adk.agents import (
    BaseAgent,
    InvocationContext,
    LlmAgent,
    ParallelAgent,
    SequentialAgent,
)
from google.adk.agents.remote_a2a_agent import (
    AGENT_CARD_WELL_KNOWN_PATH,
    RemoteA2aAgent,
)
from google.adk.events import Event, EventActions
from google.genai.types import Content, FileData, Part
from pydantic import BaseModel
from toolbox_core import ToolboxSyncClient

from .policy import (
    CustomerProfile,
    DepositEquityCheck,
    LoanDecision,
    LoanRequest,
    OutstandingLoans,
    PolicyCriteria,
    determine_loan_decision,
    minimum_required_equity,
    policy_rule_for,
)

script_dir = Path(__file__).resolve().parent
toolbox_url = os.environ.get("TOOLBOX_URL", "http://127.0.0.1:5001")
customer_id = int(os.environ.get("CUSTOMER_ID", "1"))
db_client = ToolboxSyncClient(toolbox_url)
get_customer_loans = db_client.load_tool(
    "get_customer_loans", bound_params={"customer_id": customer_id}
)
get_total_outstanding_balance = db_client.load_tool(
    "get_total_outstanding_balance", bound_params={"customer_id": customer_id}
)
save_loan_application = db_client.load_tool(
    "save_loan_application", bound_params={"customer_id": customer_id}
)


def load_instructions(prompt_file: str) -> str:
    return (script_dir / prompt_file).read_text(encoding="utf-8")


def load_gcs_pdf(environment_variable: str) -> Part:
    uri = os.environ.get(environment_variable, "")
    if not uri.startswith("gs://") or "<" in uri:
        raise ValueError(
            f"{environment_variable} must be set to the uploaded PDF's gs:// URI."
        )
    return Part(file_data=FileData(file_uri=uri, mime_type="application/pdf"))


ModelT = TypeVar("ModelT", bound=BaseModel)


def load_state_model(
    context: InvocationContext, state_key: str, model_type: type[ModelT]
) -> ModelT:
    value: Any = context.session.state[state_key]
    if isinstance(value, model_type):
        return value
    if isinstance(value, str):
        return model_type.model_validate_json(value)
    if isinstance(value, dict):
        return model_type.model_validate(value)
    raise TypeError(f"Workflow state {state_key!r} is not structured model data.")


loan_request_agent = LlmAgent(
    name="loan_request_agent",
    model="gemini-3.8-flash",
    instruction=load_instructions("loan-request-prompt.txt"),
    output_schema=LoanRequest,
    output_key="loan_request",
)

class OutstandingBalanceAgent(BaseAgent):
    async def _run_async_impl(
        self, ctx: InvocationContext
    ) -> AsyncGenerator[Event, None]:
        result = json.loads(get_total_outstanding_balance())
        balances = OutstandingLoans(
            total_outstanding_balance_usd=result["total_outstanding_balance"],
            loans=[],
        )
        yield Event(
            author=self.name,
            content=Content(
                role="model",
                parts=[Part(text="The outstanding loan balance was retrieved.")],
            ),
            actions=EventActions(state_delta={"loan_balances": balances.model_dump_json()}),
        )


outstanding_balance_agent = OutstandingBalanceAgent(name="outstanding_balance_agent")

policy_pdf = load_gcs_pdf("LOAN_POLICY_GCS_URI")
customer_pdf = load_gcs_pdf("LOAN_CUSTOMER_INFO_GCS_URI")

policy_evaluator_agent = LlmAgent(
    name="policy_evaluator_agent",
    model="gemini-3.8-flash",
    instruction=load_instructions("approval-report-prompt.txt"),
    static_instruction=Content(parts=[policy_pdf]),
    output_schema=PolicyCriteria,
    output_key="policy_criteria",
)

customer_profile_agent = LlmAgent(
    name="customer_profile_agent",
    model="gemini-3.8-flash",
    instruction=(
        load_instructions("user-profile-base-prompt.txt")
        + "\n\n"
        + "Extract the customer's internal rating from the attached profile. "
        "Return the rating and concise supporting evidence using the required "
        "output schema. If the record is insufficient, use a null rating."
    ),
    static_instruction=Content(parts=[customer_pdf, policy_pdf]),
    output_schema=CustomerProfile,
    output_key="customer_profile",
)


class MinimumEquityAgent(BaseAgent):
    async def _run_async_impl(
        self, ctx: InvocationContext
    ) -> AsyncGenerator[Event, None]:
        request = load_state_model(ctx, "loan_request", LoanRequest)
        balances = load_state_model(ctx, "loan_balances", OutstandingLoans)
        criteria = load_state_model(ctx, "policy_criteria", PolicyCriteria)
        required_equity: Decimal | None = None
        total_debt: Decimal | None = None
        criteria_valid = False

        if request.requested_amount_usd is not None and not request.clarification_needed:
            amount = Decimal(str(request.requested_amount_usd))
            expected_rule = policy_rule_for(request.loan_type, amount)
            criteria_valid = (
                expected_rule is not None
                and criteria.criteria_found
                and criteria.debt_to_equity_ratio
                == expected_rule.debt_to_equity_ratio
                and criteria.minimum_customer_rating
                == expected_rule.minimum_customer_rating
            )
            if criteria_valid and expected_rule is not None:
                total_debt = (
                    Decimal(str(balances.total_outstanding_balance_usd)) + amount
                )
                required_equity = minimum_required_equity(
                    total_debt, expected_rule.debt_to_equity_ratio
                )

        state_delta = {
            "minimum_equity_usd": (
                float(required_equity) if required_equity is not None else None
            ),
            "total_debt_after_request_usd": (
                float(total_debt) if total_debt is not None else None
            ),
            "policy_criteria_verified": criteria_valid,
        }
        yield Event(
            author=self.name,
            content=Content(
                role="model",
                parts=[Part(text="The preliminary equity requirement was evaluated.")],
            ),
            actions=EventActions(state_delta=state_delta),
        )


class EquityCheckRequestAgent(BaseAgent):
    async def _run_async_impl(
        self, ctx: InvocationContext
    ) -> AsyncGenerator[Event, None]:
        threshold = ctx.session.state.get("minimum_equity_usd")
        criteria_verified = ctx.session.state.get("policy_criteria_verified", False)
        request_check = threshold is not None and criteria_verified is True
        if request_check:
            text = (
                "Use the minimum_balance_check tool with the required "
                f"threshold of ${float(threshold):,.2f}. "
                "Return only whether the minimum is met; include no amounts "
                "or account details."
            )
        else:
            text = (
                "No verified minimum deposit threshold is available. Do not "
                "call the minimum_balance_check tool. State that the check "
                "could not be completed."
            )
        yield Event(
            author=self.name,
            content=Content(role="model", parts=[Part(text=text)]),
            actions=EventActions(
                state_delta={"equity_check_requested": request_check}
            ),
        )


deposit_agent_url = os.environ.get(
    "DEPOSIT_AGENT_URL", "http://127.0.0.1:8001/a2a/deposit"
).rstrip("/")
deposit_equity_agent = RemoteA2aAgent(
    name="deposit_equity_agent",
    description=(
        "Checks whether the customer's total deposits exceed a required "
        "minimum without disclosing the total."
    ),
    agent_card=f"{deposit_agent_url}{AGENT_CARD_WELL_KNOWN_PATH}",
)

equity_result_agent = LlmAgent(
    name="equity_result_agent",
    model="gemini-3.8-flash",
    instruction=load_instructions("check-equity-prompt.txt"),
    output_schema=DepositEquityCheck,
    output_key="deposit_equity_result",
)


class LoanDecisionAgent(BaseAgent):
    async def _run_async_impl(
        self, ctx: InvocationContext
    ) -> AsyncGenerator[Event, None]:
        request = load_state_model(ctx, "loan_request", LoanRequest)
        balances = load_state_model(ctx, "loan_balances", OutstandingLoans)
        criteria = load_state_model(ctx, "policy_criteria", PolicyCriteria)
        profile = load_state_model(ctx, "customer_profile", CustomerProfile)
        equity_check = load_state_model(
            ctx, "deposit_equity_result", DepositEquityCheck
        )
        meets_equity = (
            equity_check.meets_minimum_equity
            if equity_check.check_completed
            else None
        )
        decision = determine_loan_decision(
            request=request,
            existing_balance_usd=Decimal(
                str(balances.total_outstanding_balance_usd)
            ),
            extracted_policy=criteria,
            customer_profile=profile,
            meets_minimum_equity=meets_equity,
        )
        yield Event(
            author=self.name,
            content=Content(role="model", parts=[Part(text="The preliminary decision is ready.")]),
            actions=EventActions(
                state_delta={"loan_decision": decision.model_dump_json()}
            ),
        )


class SaveApplicationAgent(BaseAgent):
    async def _run_async_impl(
        self, ctx: InvocationContext
    ) -> AsyncGenerator[Event, None]:
        request = load_state_model(ctx, "loan_request", LoanRequest)
        decision = LoanDecision.model_validate_json(
            ctx.session.state["loan_decision"]
        )
        balances = load_state_model(ctx, "loan_balances", OutstandingLoans)
        profile = load_state_model(ctx, "customer_profile", CustomerProfile)
        equity_check = load_state_model(
            ctx, "deposit_equity_result", DepositEquityCheck
        )
        threshold = ctx.session.state.get("minimum_equity_usd")

        if (
            request.requested_amount_usd is None
            or request.clarification_needed
            or not equity_check.check_completed
            or equity_check.meets_minimum_equity is None
        ):
            persistence = "not_saved_incomplete_application"
        else:
            save_loan_application(
                loan_type=request.loan_type,
                requested_amount_usd=request.requested_amount_usd,
                purpose=request.purpose,
                existing_outstanding_balance_usd=(
                    balances.total_outstanding_balance_usd
                ),
                minimum_required_equity_usd=threshold,
                meets_minimum_equity=equity_check.meets_minimum_equity,
                customer_rating=profile.customer_rating,
                decision=decision.decision,
                decision_reason_code=decision.reason_code,
            )
            persistence = "saved"

        yield Event(
            author=self.name,
            content=Content(role="model", parts=[Part(text="Application record step completed.")]),
            actions=EventActions(
                state_delta={"application_persistence_status": persistence}
            ),
        )


class CustomerResponseAgent(BaseAgent):
    async def _run_async_impl(
        self, ctx: InvocationContext
    ) -> AsyncGenerator[Event, None]:
        decision = LoanDecision.model_validate_json(
            ctx.session.state["loan_decision"]
        )
        yield Event(
            author=self.name,
            content=Content(
                role="model", parts=[Part(text=decision.customer_message)]
            ),
        )


minimum_equity_agent = MinimumEquityAgent(name="minimum_equity_agent")
equity_check_request_agent = EquityCheckRequestAgent(
    name="equity_check_request_agent"
)
loan_decision_agent = LoanDecisionAgent(name="loan_decision_agent")
save_application_agent = SaveApplicationAgent(name="save_application_agent")
customer_response_agent = CustomerResponseAgent(name="customer_response_agent")

loan_analysis = ParallelAgent(
    name="loan_analysis",
    description=(
        "Extracts the request and retrieves the outstanding loan balance in parallel."
    ),
    sub_agents=[
        loan_request_agent,
        outstanding_balance_agent,
    ],
)

loan_document_review = SequentialAgent(
    name="loan_document_review",
    description=(
        "Evaluates the loan policy and customer profile from their source PDFs."
    ),
    sub_agents=[policy_evaluator_agent, customer_profile_agent],
)

loan_workflow = SequentialAgent(
    name="loan_analysis_workflow",
    description=(
        "Computes required deposit equity, checks it through the deposit "
        "agent over A2A, makes a preliminary decision, and saves applications."
    ),
    sub_agents=[
        loan_analysis,
        loan_document_review,
        minimum_equity_agent,
        equity_check_request_agent,
        deposit_equity_agent,
        equity_result_agent,
        loan_decision_agent,
        save_application_agent,
        customer_response_agent,
    ],
)
