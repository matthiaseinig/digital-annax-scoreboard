"""Config.set and Config.delete never leave memory and config.json apart: a failed write undoes the change in memory
(review of #194: a token that failed to save stayed in force and a later write of another section stored it)."""
import json

import pytest

import stadionuhr.config as config_mod
from stadionuhr.config import Config


def broken(*a, **k):
    raise OSError("card")


def test_a_failed_set_is_undone_in_memory(tmp_path, monkeypatch):
    c = Config(tmp_path)
    c.set("a", 1)
    monkeypatch.setattr(config_mod, "atomic_write_json", broken)
    with pytest.raises(OSError):
        c.set("secret", {"token": "x"})
    with pytest.raises(OSError):
        c.set("a", 2)
    assert c.get("secret") is None and c.get("a") == 1
    monkeypatch.undo()
    c.set("b", 3)
    on_disk = json.loads((tmp_path / "config.json").read_text("utf-8"))
    assert on_disk["a"] == 1 and on_disk["b"] == 3 and "secret" not in on_disk


def test_a_failed_delete_is_undone_in_memory(tmp_path, monkeypatch):
    c = Config(tmp_path)
    c.set("keep", {"token": "y"})
    monkeypatch.setattr(config_mod, "atomic_write_json", broken)
    with pytest.raises(OSError):
        c.delete("keep")
    assert c.get("keep") == {"token": "y"}
    monkeypatch.undo()
    c.delete("keep")
    assert c.get("keep") is None
    assert "keep" not in json.loads((tmp_path / "config.json").read_text("utf-8"))


def test_set_keeps_the_order_and_a_copy(tmp_path):
    c = Config(tmp_path)
    v = {"n": [1]}
    c.set("x", v)
    v["n"].append(2)
    assert c.get("x") == {"n": [1]}
    c.set("x", {"n": [3]})
    assert list(c.snapshot())[-1] == "x"
