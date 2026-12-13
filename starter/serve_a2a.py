import argparse
import importlib
from pathlib import Path

from starlette.applications import Starlette
import uvicorn
from dotenv import load_dotenv
from google.adk.a2a.utils.agent_to_a2a import to_a2a

STARTER_ROOT = Path(__file__).resolve().parent
AGENTS = {
    "manager": ("manager.agent", "manager", 8010),
    "deposit": ("deposit.agent", "deposit", 8001),
    "loan": ("loan.agent", "loan", 8002),
    "loan_manager": ("loan_manager.agent", "loan_manager", 8004),
}


def create_app(agent_name: str, host: str, port: int) -> Starlette:
    module_name, card_directory, _ = AGENTS[agent_name]
    agent_module = importlib.import_module(module_name)
    card_path = STARTER_ROOT / card_directory / "agent.json"
    return to_a2a(
        agent_module.root_agent,
        host=host,
        port=port,
        rpc_path=f"a2a/{agent_name}",
        agent_card=str(card_path),
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Run one banking agent over A2A.")
    parser.add_argument("--agent", choices=AGENTS, required=True)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int)
    args = parser.parse_args()

    load_dotenv(STARTER_ROOT / ".env")
    default_port = AGENTS[args.agent][2]
    port = args.port if args.port is not None else default_port
    app = create_app(args.agent, args.host, port)
    uvicorn.run(app, host=args.host, port=port)


if __name__ == "__main__":
    main()
