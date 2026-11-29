"""hockey-online remote timekeeper relay, the Pi side (slice P2a).

Modules: ``protocol`` (shapes), ``ulid`` (entry ids), ``timesync`` (server offset), ``outbox`` (durable entries),
``clockfeed`` (period start and end, clock anchor from the scoreboard), ``session`` (one WebSocket session),
``service`` (HoRelay: pair, unpair, status, enqueue), ``api`` (HTTP routes).
"""

from .service import HoRelay, RelayError

__all__ = ["HoRelay", "RelayError"]
