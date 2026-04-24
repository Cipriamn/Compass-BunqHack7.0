"""bunq Trip Planner backend.

A hackathon-scale FastAPI app that:
    * manages trips with budget buckets persisted in SQLite,
    * runs a conversational planner agent with a live checklist,
    * ingests multimodal uploads (receipts, bookings, itineraries),
    * pulls transactions from bunq Sandbox when credentials exist,
    * falls back to a deterministic mock when they don't.

Design pillars:
    * safe-by-default — no payment execution, ever
    * provider-pluggable — rule-based agent always works; optional LLM
    * agent-callable tools — small, typed, JSON-friendly functions
"""

__version__ = "0.1.0"
