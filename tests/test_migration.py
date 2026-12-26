"""古い形式のデータが、開いたときに自動で最新の形式に変わること"""
import json
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from mmmentiondesk import crypto
from mmmentiondesk.store import Store

PW = "test-password-123"


def write_mmd1(path, data):
    """旧版（形式1: パスワードの鍵で直接暗号化）のファイルを作る"""
    salt = crypto.new_salt()
    key = crypto.derive_key(PW, salt)
    header = crypto.MAGIC1 + salt
    nonce = os.urandom(crypto.NONCE_LEN)
    raw = json.dumps(data, ensure_ascii=False).encode()
    path.write_bytes(header + nonce + AESGCM(key).encrypt(nonce, raw, header))


V1_DATA = {
    "server_url": "https://192.168.229.133:8065", "username": "test",
    "items": {"p1": {"team_id": "t", "channel_id": "c", "create_at": 1,
                     "status": "対応中", "hidden": False, "memo": "m", "history": []}},
    "settings": {"idle_minutes": 5, "idle_action": "lock"},
}


def test_v1_data_and_mmd1_file(tmp_path):
    f = tmp_path / "d.dat"
    write_mmd1(f, V1_DATA)
    s = Store(f)
    s.open(PW)
    acc_id = "mattermost:https://192.168.229.133:8065|test"
    assert s.upgraded
    assert s.data["version"] == 2 and s.current == acc_id
    assert s.account["conn"] == {"server_url": "https://192.168.229.133:8065", "username": "test"}
    assert s.items["p1"]["status"] == "対応中" and s.items["p1"]["priority"] == ""
    assert s.settings["idle_minutes"] == 5 and s.settings["open_with"] == "browser"
    assert f.read_bytes().startswith(crypto.MAGIC2)              # ファイル形式も変換済み
    assert (tmp_path / "d.dat.v1.bak").exists()                   # 変換前の控え
    s2 = Store(f)
    s2.open(PW)                                                   # 変換後も同じパスワードで開ける
    assert not s2.upgraded and "p1" in s2.items


def test_v2_data_in_mmd1_file(tmp_path):
    """Step16 の版（データは版2、ファイルは形式1）からの変換"""
    f = tmp_path / "d.dat"
    write_mmd1(f, {"version": 2, "settings": {}, "current": "mattermost:x|y",
                   "accounts": {"mattermost:x|y": {"provider": "mattermost", "label": "y @ x",
                                                   "conn": {}, "items": {}}}})
    s = Store(f)
    s.open(PW)
    assert s.current == "mattermost:x|y" and s.upgraded


def test_v1_without_login_info(tmp_path):
    f = tmp_path / "d.dat"
    write_mmd1(f, {"server_url": "", "username": "", "items": {}})
    s = Store(f)
    s.open(PW)
    assert s.current == "mattermost:legacy"
