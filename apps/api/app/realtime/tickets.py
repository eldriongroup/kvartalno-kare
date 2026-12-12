"""Local-only opaque, short-lived, single-use gameplay tickets."""

import asyncio
import secrets
from dataclasses import dataclass
from time import monotonic

from app.table_actor import CallerContext


@dataclass(frozen=True, slots=True)
class TicketGrant:
    table_id: str
    caller: CallerContext
    expires_at: float
    session_id: str | None = None


class LocalTicketResolver:
    """Fixture/demo issuer; Feature 005 replaces this with real authentication."""

    def __init__(self) -> None:
        self._tickets: dict[str, TicketGrant] = {}
        self._lock = asyncio.Lock()

    async def issue(
        self,
        table_id: str,
        caller: CallerContext,
        *,
        ttl_seconds: float = 30.0,
        session_id: str | None = None,
    ) -> str:
        token = secrets.token_urlsafe(32)
        async with self._lock:
            self._tickets[token] = TicketGrant(
                table_id, caller, monotonic() + ttl_seconds, session_id
            )
        return token

    async def consume(self, token: str, table_id: str) -> CallerContext | None:
        grant = await self.consume_grant(token, table_id)
        return None if grant is None else grant.caller

    async def consume_grant(self, token: str, table_id: str) -> TicketGrant | None:
        async with self._lock:
            grant = self._tickets.pop(token, None)
        if grant is None or grant.table_id != table_id or grant.expires_at <= monotonic():
            return None
        return grant
