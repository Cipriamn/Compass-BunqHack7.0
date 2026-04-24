"""Agent-callable tools. JSON-compatible, small, typed.

Each tool is a plain function that accepts simple kwargs and returns a
``dict`` shaped as:

    * ``{"ok": True, "data": {...}}`` on success
    * ``{"ok": False, "error_code": "...", "message": "..."}`` on failure
"""
