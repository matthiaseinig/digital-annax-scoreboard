"""Eisplan: the rink's ice schedule from a private Google Calendar ICS feed (issue #19, docs/EISPLAN-ANALYSE.md).

fetch.py downloads (https only, bounded), parse.py expands the feed into a window of plain events, classify.py turns a
title into a type, a suggested mode and the teams, aliases.py maps club spellings, cache.py persists the last good
window, service.py runs the refresh thread and answers day queries. The HTTP routes are in stadionuhr/api_eisplan.py.
"""
