import pytest

from mmmentiondesk import crypto
from mmmentiondesk.store import Store

PW = "test-password-123"


def test_priority_update(tmp_path):
    f = tmp_path / "d.dat"
    s = Store(f)
    s.create(PW)
    s.add_post("p1", "t", "c", 1)
    assert s.items["p1"]["priority"] == ""
    s.update("p1", priority="高")
    s.save()
    s2 = Store(f)
    s2.open(PW)
    assert s2.items["p1"]["priority"] == "高"
    assert s2.items["p1"]["history"][-1]["priority"] == "高"


def test_priority_invalid(tmp_path):
    s = Store(tmp_path / "d.dat")
    s.create(PW)
    s.add_post("p1", "t", "c", 1)
    with pytest.raises(ValueError):
        s.update("p1", priority="最優先")


def test_old_data_without_priority(tmp_path):
    """優先度の項目がない旧データも開ける"""
    f = tmp_path / "d.dat"
    s = Store(f)
    s.create(PW)
    s.add_post("p1", "t", "c", 1)
    del s.items["p1"]["priority"]
    s.save()
    s2 = Store(f)
    s2.open(PW)
    assert s2.items["p1"]["priority"] == ""


def test_settings_default_and_save(tmp_path):
    f = tmp_path / "d.dat"
    s = Store(f)
    s.create(PW)
    assert s.settings["idle_minutes"] == 15
    s.settings["idle_minutes"] = 30
    s.save()
    s2 = Store(f)
    s2.open(PW)
    assert s2.settings == {"idle_minutes": 30, "idle_action": "lock", "open_with": "browser"}


def test_old_data_without_settings(tmp_path):
    f = tmp_path / "d.dat"
    s = Store(f)
    s.create(PW)
    del s.data["settings"]
    s.save()
    s2 = Store(f)
    s2.open(PW)
    assert s2.settings["idle_action"] == "lock"
