"""#315: STADIONUHR_HO_BASE moves every hockey-online request of the device; the relay host check follows only an
explicit setting. No network: transports are fakes."""
from urllib.parse import urlsplit

import pytest

from stadionuhr import hdindex
from stadionuhr.ho.client import HoClient, HoResp
from stadionuhr.horelay import service
from stadionuhr.horelay.device import HoDevice
from stadionuhr.horelay.service import HoRelay

STAGING = "https://my.hockeyonline.dev"


class Cfg:
    def get(self, *_a, **_k):
        return None

    def set(self, *_a, **_k):
        pass


def _host(url: str) -> str:
    return urlsplit(url).hostname


def _traffic():
    """Base of every kind of hockey-online traffic a device makes, built the way server.py builds them."""
    seen = []

    def http(url, headers=None, max_bytes=0):
        seen.append(url)
        return HoResp(404, None, None, b"")

    client = HoClient(http=http)
    client.get_json("schedule", "/api/x")
    index = hdindex.HdIndex(None)
    return {"read": seen[0], "hdindex": index.ho_base, "relay": HoRelay(Cfg()).base, "device": HoDevice(Cfg()).base}


def test_ac1_set_moves_reads_unset_keeps_production(monkeypatch):
    monkeypatch.setenv("STADIONUHR_HO_BASE", STAGING)
    t = _traffic()
    assert t["read"].startswith(STAGING + "/")
    assert t["hdindex"] == STAGING
    monkeypatch.delenv("STADIONUHR_HO_BASE")
    t = _traffic()
    assert t["read"].startswith(hdindex.DEFAULT_HO_BASE + "/")
    assert t["hdindex"] == hdindex.DEFAULT_HO_BASE


@pytest.mark.parametrize("value", [STAGING, None])
def test_ac2_one_host_for_reads_hdindex_relay_enrollment(monkeypatch, value):
    if value:
        monkeypatch.setenv("STADIONUHR_HO_BASE", value)
    else:
        monkeypatch.delenv("STADIONUHR_HO_BASE", raising=False)
    t = _traffic()
    assert len({_host(v) for v in t.values()}) == 1
    assert _host(t["read"]) == _host(value or hdindex.DEFAULT_HO_BASE)


def test_ac3_allow_list_follows_only_the_explicit_setting(monkeypatch):
    monkeypatch.delenv("STADIONUHR_HO_BASE", raising=False)
    assert service.allowed_base(STAGING) is None
    assert service.allowed_base("https://evil.example") is None
    assert service.allowed_base(hdindex.DEFAULT_HO_BASE) == hdindex.DEFAULT_HO_BASE
    monkeypatch.setenv("STADIONUHR_HO_BASE", STAGING)
    assert service.allowed_base(STAGING) == STAGING
    assert service.allowed_base("https://evil.example") is None
    assert service.allowed_base(hdindex.DEFAULT_HO_BASE) == hdindex.DEFAULT_HO_BASE
