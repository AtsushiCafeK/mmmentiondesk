import pytest

from mmmentiondesk import crypto


def test_roundtrip():
    salt = crypto.new_salt()
    key = crypto.derive_key("correct horse battery", salt)
    blob = crypto.encrypt(key, salt, "こんにちは".encode())
    assert crypto.read_salt(blob) == salt
    assert crypto.decrypt(key, blob).decode() == "こんにちは"


def test_wrong_password():
    salt = crypto.new_salt()
    blob = crypto.encrypt(crypto.derive_key("password-AAAA", salt), salt, b"data")
    with pytest.raises(crypto.DecryptError):
        crypto.decrypt(crypto.derive_key("password-BBBB", salt), blob)


def test_tampered():
    salt = crypto.new_salt()
    key = crypto.derive_key("password-AAAA", salt)
    blob = bytearray(crypto.encrypt(key, salt, b"data"))
    blob[-1] ^= 0x01  # 1ビットだけ書き換える
    with pytest.raises(crypto.DecryptError):
        crypto.decrypt(key, bytes(blob))


def test_nonce_changes_each_time():
    salt = crypto.new_salt()
    key = crypto.derive_key("password-AAAA", salt)
    assert crypto.encrypt(key, salt, b"x") != crypto.encrypt(key, salt, b"x")