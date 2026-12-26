import pytest

from mmmentiondesk import crypto
from mmmentiondesk.store import Store

PW = "test-password-123"


def new_store(tmp_path):
    s = Store(tmp_path / "d.dat")
    s.create(PW)
    s.use_account("mattermost", "https://mm|taro", "taro @ mm", {"server_url": "https://mm"})
    return s


def reopen(s):
    s2 = Store(s.path)
    s2.open(PW)
    return s2


def test_create_and_reopen(tmp_path):
    s = new_store(tmp_path)
    s.add_post("p1", "t1", "c1", 1000)
    s.update("p1", status="対応中", memo="確認する", priority="高")
    s.save()
    s2 = reopen(s)
    it = s2.items["p1"]
    assert (it["status"], it["memo"], it["priority"]) == ("対応中", "確認する", "高")
    assert len(it["history"]) == 1


def test_wrong_password(tmp_path):
    s = new_store(tmp_path)
    with pytest.raises(crypto.DecryptError):
        Store(s.path).open("wrong-password-xx")


def test_short_password(tmp_path):
    with pytest.raises(ValueError):
        Store(tmp_path / "d.dat").create("short")


def test_no_duplicate(tmp_path):
    s = new_store(tmp_path)
    assert s.add_post("p1", "t", "c", 1) is True
    assert s.add_post("p1", "t", "c", 1) is False


def test_invalid_values(tmp_path):
    s = new_store(tmp_path)
    s.add_post("p1", "t", "c", 1)
    with pytest.raises(ValueError):
        s.update("p1", status="不明")
    with pytest.raises(ValueError):
        s.update("p1", priority="最優先")


def test_query(tmp_path):
    s = new_store(tmp_path)
    s.add_post("old", "t", "c", 100)
    s.add_post("new", "t", "c", 300)
    s.add_post("hide", "t", "c", 200)
    s.update("hide", hidden=True)
    assert s.query(0, 1000) == ["new", "old"]
    assert s.query(0, 1000, include_hidden=True) == ["new", "hide", "old"]
    assert s.query(150, 1000) == ["new"]


def test_change_password(tmp_path):
    s = new_store(tmp_path)
    s.add_post("p1", "t", "c", 1)
    s.change_password("new-password-456")
    with pytest.raises(crypto.DecryptError):
        Store(s.path).open(PW)
    s2 = Store(s.path)
    s2.open("new-password-456")
    assert "p1" in s2.items


def test_file_is_not_plaintext(tmp_path):
    s = new_store(tmp_path)
    s.add_post("p1", "t", "c", 1)
    s.update("p1", memo="ひみつのメモ")
    s.save()
    assert "ひみつのメモ".encode() not in s.path.read_bytes()


def test_settings_default_and_save(tmp_path):
    s = new_store(tmp_path)
    assert s.settings["idle_minutes"] == 15
    s.settings["idle_minutes"] = 30
    s.save()
    assert reopen(s).settings["idle_minutes"] == 30


# ---- アカウント ----
def test_accounts_are_separated(tmp_path):
    s = new_store(tmp_path)
    s.add_post("p1", "t", "c", 1)
    s.use_account("mattermost", "https://other|hanako", "hanako @ other", {})
    assert s.items == {}
    s.add_post("p2", "t", "c", 2)
    s.save()
    s2 = reopen(s)
    assert len(s2.accounts) == 2
    assert s2.current == "mattermost:https://other|hanako"
    assert list(s2.items) == ["p2"]
    s2.switch("mattermost:https://mm|taro")
    assert list(s2.items) == ["p1"]


def test_use_account_keeps_items(tmp_path):
    s = new_store(tmp_path)
    s.add_post("p1", "t", "c", 1)
    s.use_account("mattermost", "https://mm|taro", "taro @ mm", {"server_url": "https://mm"})
    assert "p1" in s.items


def test_add_post_without_account(tmp_path):
    s = Store(tmp_path / "d.dat")
    s.create(PW)
    assert s.items == {}
    with pytest.raises(RuntimeError):
        s.add_post("p1", "t", "c", 1)


# ---- バックアップコードと初期化 ----
def test_recovery_code_reset_password(tmp_path):
    s = new_store(tmp_path)
    s.add_post("p1", "t", "c", 1)
    code = s.create_recovery_code()
    assert Store(s.path).has_recovery_file()

    s2 = Store(s.path)
    s2.open_with_recovery(code.lower().replace("-", " "))   # 入力の揺れも受け付ける
    assert "p1" in s2.items
    s2.reset_password("brand-new-password")
    s3 = Store(s.path)
    s3.open("brand-new-password")
    assert "p1" in s3.items
    with pytest.raises(crypto.DecryptError):
        Store(s.path).open(PW)                                 # 古いパスワードは使えない


def test_wrong_recovery_code(tmp_path):
    s = new_store(tmp_path)
    s.create_recovery_code()
    with pytest.raises(crypto.DecryptError):
        Store(s.path).open_with_recovery(crypto.new_recovery_code())


def test_regenerated_code_invalidates_old(tmp_path):
    s = new_store(tmp_path)
    old = s.create_recovery_code()
    new = s.create_recovery_code()
    with pytest.raises(crypto.DecryptError):
        Store(s.path).open_with_recovery(old)
    Store(s.path).open_with_recovery(new)


def test_change_password_keeps_recovery(tmp_path):
    s = new_store(tmp_path)
    code = s.create_recovery_code()
    s.change_password("another-password-1")
    Store(s.path).open_with_recovery(code)


def test_no_recovery_code(tmp_path):
    s = new_store(tmp_path)
    assert not Store(s.path).has_recovery_file()
    with pytest.raises(crypto.DecryptError):
        Store(s.path).open_with_recovery(crypto.new_recovery_code())
    s.create_recovery_code()
    s.remove_recovery_code()
    assert not Store(s.path).has_recovery_file()


def test_reset_file_keeps_old(tmp_path):
    s = new_store(tmp_path)
    s.add_post("p1", "t", "c", 1)
    s.save()
    old = Store(s.path).reset_file()
    assert old.exists() and not s.path.exists()
    assert old.name.startswith("d.") and old.suffix == ".old"
    s2 = Store(s.path)
    s2.create("new-start-password")
    assert s2.items == {} and s2.accounts == {}


# ---- 取得の記録 ----
def test_mark_synced(tmp_path):
    from datetime import date
    s = new_store(tmp_path)
    assert s.sync == {}
    s.mark_synced(date(2026, 12, 26))
    s.save()
    assert reopen(s).sync["until"] == "2026-12-26"
