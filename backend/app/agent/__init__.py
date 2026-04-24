"""Conversational trip-planner agent.

Default provider is ``rules`` — a deterministic regex/keyword extractor
that requires zero API keys and always works. Set ``AGENT_PROVIDER`` to
``anthropic`` or ``openai`` to plug an LLM in; the protocol is the same.
"""

from .planner_agent import PlannerAgent, get_planner_agent

__all__ = ["PlannerAgent", "get_planner_agent"]
