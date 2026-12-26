"""版1（アカウント分けなし）のデータが、版2に自動で移行されること"""
import json

from mmmentiondesk import crypto
from mmmentiondesk.store import Store

PW = "test-password-123"


def write_v1(path, data):
    salt = crypto.new_salt()
    key = crypto.derive_key(PW, salt)
    path.write_bytes(crypto.encrypt(key, salt, json.dumps(data, ensure_ascii=False).encode()))


def test_v1_to_v2(tmp_path):
    f = tmp_path / "d.dat"
    write_v1(f, {
        "server_url": "https://192.168.229.133:8065", "username": "test",
        "items": {"p1": {"team_id": "t", "channel_id": "c", "create_at": 1,
                         "status": "対応中", "hidden": False, "memo": "m", "history": []}},
        "settings": {"idle_minutes": 5, "idle_action": "lock"},
    })
    s = Store(f)
    s.open(PW)
    acc_id = "mattermost:https://192.168.229.133:8065|test"
    assert s.data["version"] == 2
    assert s.current == acc_id
    assert s.account["conn"] == {"server_url": "https://192.168.229.133:8065", "username": "test"}
    assert s.items["p1"]["status"] == "対応中"
    assert s.items["p1"]["priority"] == ""          # 項目の補完
    assert s.settings["idle_minutes"] == 5           # 設定は引き継ぐ
    assert s.settings["open_with"] == "browser"      # 足りない設定は初期値


def test_v1_without_login_info(tmp_path):
    f = tmp_path / "d.dat"
    write_v1(f, {"server_url": "", "username": "", "items": {}})
    s = Store(f)
    s.open(PW)
    assert s.current == "mattermost:legacy"
