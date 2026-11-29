"""Remote control over a WebRTC data channel (prototype).

``mount_remote(app, engine)`` adds POST /api/remote/offer (LAN signaling). aiortc is an optional dependency
(``pip install stadionuhr[remote]``); importing this package does not require it.
"""

__all__ = ["mount_remote"]


def mount_remote(*args, **kwargs):
    from .mount import mount_remote as mount  # lazy: aiortc is optional

    return mount(*args, **kwargs)
