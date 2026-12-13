import os

from google.adk.agents import Agent
from google.adk.agents.remote_a2a_agent import RemoteA2aAgent, AGENT_CARD_WELL_KNOWN_PATH
from pathlib import Path

script_dir = Path(__file__).resolve().parent
instruction = (script_dir / "agent-prompt.txt").read_text(encoding="utf-8")

def agent_card_url(environment_variable: str, default_url: str) -> str:
    base_url = os.environ.get(environment_variable, default_url).rstrip("/")
    return f"{base_url}{AGENT_CARD_WELL_KNOWN_PATH}"


sub_agents = [
    RemoteA2aAgent(
        name="deposit_agent",
        description="Handles deposit account balances and transactions; account changes are disabled.",
        agent_card=agent_card_url(
            "DEPOSIT_AGENT_URL", "http://127.0.0.1:8001/a2a/deposit"
        ),
    ),
    RemoteA2aAgent(
        name="loan_agent",
        description="Handles loan account information and preliminary loan application analysis.",
        agent_card=agent_card_url("LOAN_AGENT_URL", "http://127.0.0.1:8002/a2a/loan"),
    ),
]

root_agent = Agent(
    name="manager_agent",
    description="Routes banking questions to the deposit or loan specialist.",
    model="gemini-3.8-flash",
    instruction=instruction,
    sub_agents=sub_agents,
)
