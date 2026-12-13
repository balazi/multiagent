import os
from pathlib import Path

from google.adk.agents import Agent
from toolbox_core import ToolboxSyncClient

from .loan import loan_workflow

script_dir = Path(__file__).resolve().parent
instruction = (script_dir / "agent-prompt.txt").read_text(encoding="utf-8")
toolbox_url = os.environ.get("TOOLBOX_URL", "http://127.0.0.1:5001")
customer_id = int(os.environ.get("CUSTOMER_ID", "1"))
db_client = ToolboxSyncClient(toolbox_url)

tools = [
    db_client.load_tool("get_customer_loans", bound_params={"customer_id": customer_id}),
    db_client.load_tool(
        "get_total_outstanding_balance", bound_params={"customer_id": customer_id}
    ),
]

root_agent = Agent(
    name="loan_agent",
    description="Answers loan account questions and coordinates loan application analysis.",
    model="gemini-3.8-flash",
    instruction=instruction,
    tools=tools,
    sub_agents=[loan_workflow],
)