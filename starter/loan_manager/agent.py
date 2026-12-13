import os
from pathlib import Path

from google.adk.agents import Agent
from google.adk.tools import FunctionTool
from toolbox_core import ToolboxSyncClient

script_dir = Path(__file__).resolve().parent
instruction = (script_dir / "agent-prompt.txt").read_text(encoding="utf-8")
toolbox_url = os.environ.get("TOOLBOX_URL", "http://127.0.0.1:5001")
db_client = ToolboxSyncClient(toolbox_url)
update_application = db_client.load_tool("review_loan_application")


def confirmed_application_review(
    application_id: int, decision: str, notes: str
) -> str:
    """Record an authorized human review of a pending loan application."""
    if decision not in {"approved", "rejected"}:
        raise ValueError("Review decision must be approved or rejected.")
    if not notes.strip():
        raise ValueError("Review notes are required.")
    reviewer_id = os.environ.get("LOAN_MANAGER_REVIEWER_ID", "").strip()
    if not reviewer_id or "<" in reviewer_id:
        raise ValueError(
            "Set LOAN_MANAGER_REVIEWER_ID to the authenticated reviewer's identifier."
        )
    return update_application(
        application_id=application_id,
        review_status=decision,
        review_notes=notes,
        reviewer_id=reviewer_id,
    )


root_agent = Agent(
    name="loan_manager_agent",
    description="Reviews saved loan applications for authorized loan managers.",
    model="gemini-3.8-flash",
    instruction=instruction,
    tools=[
        db_client.load_tool("list_pending_loan_applications"),
        FunctionTool(confirmed_application_review, require_confirmation=True),
    ],
)
