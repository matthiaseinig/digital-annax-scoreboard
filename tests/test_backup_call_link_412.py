"""#412: a backup with the link of an accepted offer restores, whatever way the offer came about (``ho_offer.link.via``). A
link made from a HockeyOnline call (``call``) was refused by the backup's model of config.json, and with it the whole
restore. The link is made as in test_ho_calls_382: the local fakes of hockey-online, no network."""
import io
import json
import zipfile

import pytest
from ho_relay_fakes import wait_for
from test_ho_calls_382 import rig, tick  # noqa: F401 - rig is the fixture
from test_ho_offer import U1

from stadionuhr import backup
from stadionuhr.horelay import offer as offer_mod

SECRETS = {"secrets": 1, "confirm": "export-secrets"}
ZIP = {"Content-Type": "application/zip"}


def call_link(rig):  # noqa: F811
    """One call, offered by itself, accepted, the link online: the stored link record."""
    rig.offers.set_calls(U1)
    assert tick(rig)["offer"]["via"] == "call"
    rig.offers.accept()
    rig.wait_phase("linked")
    wait_for(lambda: (rig.app.state.ho_relay.config.get("ho_offer") or {}).get("link"), what="the link record")
    return rig.app.state.ho_relay.config.get("ho_offer")["link"]


def test_412_ac1_a_backup_with_a_call_made_link_restores_and_keeps_via(rig):  # noqa: F811
    link = call_link(rig)
    assert link["via"] == "call" and link["uuid"] == U1
    admin = rig.client()
    assert admin.post("/api/admin/unlock", json={"pin": "0000"}).status_code == 200
    bundle = admin.get("/api/backup", params=SECRETS).content
    with zipfile.ZipFile(io.BytesIO(bundle)) as z:
        assert json.loads(z.read("config.json"))["ho_offer"]["link"] == link
    config = rig.app.state.ho_relay.config
    config.set("ho_offer", {"closed": {}})                            # what the restore has to bring back
    r = admin.post("/api/restore", params=SECRETS, content=bundle, headers=ZIP)
    assert r.status_code == 200, r.text
    assert config.get("ho_offer")["link"] == link


# every way an offer is posted (HoOffer._post ``via``); None: a link record without one
@pytest.mark.parametrize("via,stored", [("auto", "auto"), ("venue", "auto"), ("pick", "pick"), ("call", "call"),
                                        (None, "auto")])
def test_412_ac2_every_via_the_offers_write_passes_the_backup(rig, via, stored):  # noqa: F811
    call_link(rig)
    a = rig.ho_offers.a
    with a._mu:
        a._offer_link = {**a._offer_link, "via": via}
    a._save()
    cfg = {"ho_offer": rig.app.state.ho_relay.config.get("ho_offer")}
    assert cfg["ho_offer"]["link"]["via"] == stored
    assert backup._config_model().model_validate(cfg).ho_offer.link.via == stored


def test_412_ac2_the_backup_takes_exactly_the_values_the_offers_write():
    """One list for both (offer.py ``LINK_VIAS``): a way added to the offers is never refused by a restore again."""
    link = {"link_id": "A" * 22, "uuid": U1, "words": {}, "teams": [], "at": 1.0}

    def takes(via):
        try:
            backup._config_model().model_validate({"ho_offer": {"link": {**link, "via": via}}})
        except ValueError:
            return False
        return True
    assert {v for v in ("auto", "pick", "call", "venue", "", "Call") if takes(v)} == set(offer_mod.LINK_VIAS) == {
        "auto", "pick", "call"}
