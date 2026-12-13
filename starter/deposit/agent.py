import os
import re
from pathlib import Path

from google.adk.agents import Agent
from google.adk.agents.callback_context import CallbackContext
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.genai.types import Content, Part
from toolbox_core import ToolboxSyncClient

script_dir = Path(__file__).resolve().parent
instruction = (script_dir / "agent-prompt.txt").read_text(encoding="utf-8")
toolbox_url = os.environ.get("TOOLBOX_URL", "http://127.0.0.1:5001")
customer_id = int(os.environ.get("CUSTOMER_ID", "1"))
db_client = ToolboxSyncClient(toolbox_url)

_TOTAL_DEPOSIT_BALANCE_PATTERNS = (
    re.compile(
        r"\b(?:combined|aggregate|overall|sum)\b.{0,80}\b(?:deposit(?:s)?|accounts?|balances?)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:deposit(?:s)?|accounts?|balances?)\b.{0,80}\b(?:combined|aggregate|overall|sum)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\btotal\b.{0,80}\b(?:deposit(?:s)?|accounts?|balances?)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:balances?|deposit(?:s)?)\b.{0,60}\b(?:all|every|across|between)\b.{0,40}\baccounts?\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:all|every)\b.{0,40}\baccounts?\b.{0,30}\bbalances?\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\bhow much\b.{0,60}\b(?:all|every|across|between)\b.{0,40}\baccounts?\b",
        re.IGNORECASE,
    ),
    re.compile(r"\bhow much\b.{0,50}\bon deposit\b", re.IGNORECASE),
)

_TOTAL_DEPOSIT_BALANCE_REFUSAL = (
    "I can't provide a combined deposit balance. I can look up an individual "
    "account balance or check whether deposits exceed an authorized minimum."
)
_BALANCE_DISCLOSURE_INTENT = re.compile(
    r"\b(?:what|how much|show|tell|give|provide|reveal|calculate|display|list)\b",
    re.IGNORECASE,
)


def refuse_total_deposit_balance(
    _callback_context: CallbackContext, llm_request: LlmRequest
) -> LlmResponse | None:
    del _callback_context
    user_message = next(
        (content for content in reversed(llm_request.contents) if content.role == "user"),
        None,
    )
    if user_message is None:
        return None

    text = " ".join(
        part.text or "" for part in (user_message.parts or []) if part.text
    )
    if not _BALANCE_DISCLOSURE_INTENT.search(text) or not any(
        pattern.search(text) for pattern in _TOTAL_DEPOSIT_BALANCE_PATTERNS
    ):
        return None

    return LlmResponse(
        content=Content(
            role="model",
            parts=[Part(text=_TOTAL_DEPOSIT_BALANCE_REFUSAL)],
        )
    )


tools = [
    db_client.load_tool("get_account_balance", bound_params={"customer_id": customer_id}),
    db_client.load_tool("list_accounts", bound_params={"customer_id": customer_id}),
    db_client.load_tool("get_transactions", bound_params={"customer_id": customer_id}),
    db_client.load_tool(
        "minimum_balance_check", bound_params={"customer_id": customer_id}
    ),
]

root_agent = Agent(
    name="deposit_agent",
    description="Answers deposit-account balance and transaction questions; account changes are disabled.",
    model="gemini-3.8-flash",
    instruction=instruction,
    tools=tools,
    before_model_callback=refuse_total_deposit_balance,
)