"""Offline soundboard: server-side playback on the Pi (see docs/SOUND.md).

The server imports only ``sound.client`` (and through it ``proto``, ``errors`` and the stdlib-only ``stadionuhr.durable``);
the service itself is imported in the sound process. ``SoundService`` is therefore loaded lazily here.
"""

__all__ = ["SoundService"]


def __getattr__(name: str):
    if name == "SoundService":
        from .service import SoundService
        return SoundService
    raise AttributeError(name)
