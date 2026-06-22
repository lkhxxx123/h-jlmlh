# app/agents/factory.py
"""Prompt + agent helpers.

Note: the chat backend is built on LangGraph's create_react_agent
(see app.services.chat_service). This module just hosts the prompt loader."""
from pathlib import Path

PROMPTS_DIR = Path(__file__).parent / "prompts"


def load_prompt(name: str = "chat_default") -> str:
    return (PROMPTS_DIR / f"{name}.txt").read_text(encoding="utf-8")
