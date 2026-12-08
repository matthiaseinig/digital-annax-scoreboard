"""hockey-online remote timekeeper relay, the Pi side (slice P2a).

Modules: ``protocol`` (shapes), ``ulid`` (entry ids), ``timesync`` (server offset), ``outbox`` (durable entries),
``clockfeed`` (period start and end, clock anchor from the scoreboard), ``session`` (one WebSocket session),
``service`` (HoRelay: pair, unpair, status, enqueue), ``api`` (HTTP routes), ``device`` and ``device_api`` (the one-time
enrollment as a hockey-online device and "Gerät abmelden", issue #194), ``offer_client``, ``offer`` and ``offer_api``
(the offers to the matched game, collected into the link, issue #196), ``fields`` and ``fields_api`` (multi-field mode:
up to three links, one per field, issue #217).
"""

from .fields import HoFields
from .service import HoRelay, RelayError

__all__ = ["HoFields", "HoRelay", "RelayError"]
