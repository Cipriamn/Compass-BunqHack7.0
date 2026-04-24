"""bunq integration layer.

Exactly one module talks to ``bunq.sdk.*`` — ``bunq_client.py``. Everything
else goes through the :class:`BunqClientProtocol` abstraction so we can
swap between the real SDK and :class:`BunqMockClient` without touching
the rest of the codebase.
"""

from .bunq_client import BunqClientProtocol, get_bunq_client

__all__ = ["BunqClientProtocol", "get_bunq_client"]
