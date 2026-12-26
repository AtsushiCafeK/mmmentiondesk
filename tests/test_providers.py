"""接続先の部品が共通の約束ごとを満たしていること（通信はしない）"""
import pytest

from mmmentiondesk.providers import PROVIDERS, ApiError, Provider


@pytest.mark.parametrize("kind,cls", list(PROVIDERS.items()))
def test_provider_contract(kind, cls):
    assert issubclass(cls, Provider)
    assert cls.kind == kind and cls.display_name
    keys = [f.key for f in cls.login_fields]
    assert len(keys) == len(set(keys))                    # 入力欄のキーが重複しない
    assert not any(f.secret and f.remember for f in cls.login_fields)  # 伏せ字の値は保存しない
    cls()                                                 # 抽象メソッドの実装漏れがない


def test_mattermost_rejects_http():
    with pytest.raises(ApiError):
        PROVIDERS["mattermost"]().login({"server_url": "http://example.com", "username": "u", "password": "p"})


def test_remembered_drops_password():
    p = PROVIDERS["mattermost"]()
    vals = {"server_url": "https://mm", "username": "u", "password": "secret", "mfa": "123456"}
    assert p.remembered(vals) == {"server_url": "https://mm", "username": "u"}
