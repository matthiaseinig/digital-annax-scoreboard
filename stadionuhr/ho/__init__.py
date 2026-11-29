"""hockey-online on the StadionUhr, P1: read only, no change in hockey-online.

* ``client``: the one place that sends requests (allowlisted host, https, no redirects, body caps, ETag, back-off).
* ``parse``: game references and the strict reading of hockey-online's answers (untrusted input).
* ``libsync``: hockey-online as the second writer of the team library.
* ``service``: the link of the current game, its game copy on disk and the read cadence.
"""
