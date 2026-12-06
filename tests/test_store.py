import pytest

from mmmentiondesk import crypto
from mmmentiondesk.store import Store

PW = "test-password-123"


def test_create_and_reopen(tmp_path):
    f = tmp_path / "d.dat"
    s = Store(f)
    s.create(PW)
    s.add_post("p1", "t1", "c1", 1000)
    s.update("p1", status="対応中", memo="確認する")
    s.save()

    s2 = Store(f)
    s2.open(PW)
    assert s2.items["p1"]["status"] == "対応中"
    assert s2.items["p1"]["memo"] == "確認する"
    assert len(s2.items["p1"]["history"]) == 1


def test_wrong_password(tmp_path):
    f = tmp_path / "d.dat"
    Store(f).create(PW)
    with pytest.raises(crypto.DecryptError):
        Store(f).open("wrong-password-xx")


def test_short_password(tmp_path):
    with pytest.raises(ValueError):
        Store(tmp_path / "d.dat").create("short")


def test_no_duplicate(tmp_path):
    s = Store(tmp_path / "d.dat")
    s.create(PW)
    assert s.add_post("p1", "t", "c", 1) is True
    assert s.add_post("p1", "t", "c", 1) is False


def test_query(tmp_path):
    s = Store(tmp_path / "d.dat")
    s.create(PW)
    s.add_post("old", "t", "c", 100)
    s.add_post("new", "t", "c", 300)
    s.add_post("hide", "t", "c", 200)
    s.update("hide", hidden=True)
    assert s.query(0, 1000) == ["new", "old"]
    assert s.query(0, 1000, include_hidden=True) == ["new", "hide", "old"]
    assert s.query(150, 1000) == ["new"]


def test_change_password(tmp_path):
    f = tmp_path / "d.dat"
    s = Store(f)
    s.create(PW)
    s.add_post("p1", "t", "c", 1)
    s.change_password("new-password-456")
    with pytest.raises(crypto.DecryptError):
        Store(f).open(PW)
    s2 = Store(f)
    s2.open("new-password-456")
    assert "p1" in s2.items


def test_file_is_not_plaintext(tmp_path):
    f = tmp_path / "d.dat"
    s = Store(f)
    s.create(PW)
    s.add_post("p1", "t", "c", 1)
    s.update("p1", memo="ひみつのメモ")
    s.save()
    assert "ひみつのメモ".encode() not in f.read_bytes()