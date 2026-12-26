import pytest

from mmmentiondesk import crypto


def test_slot_roundtrip():
    dek = crypto.new_data_key()
    slot = crypto.make_slot("password", "correct horse battery", dek)
    assert crypto.open_slot("password", "correct horse battery", slot, crypto.kdf_params()) == dek


def test_slot_wrong_secret():
    slot = crypto.make_slot("password", "password-AAAA", crypto.new_data_key())
    with pytest.raises(crypto.DecryptError):
        crypto.open_slot("password", "password-BBBB", slot, crypto.kdf_params())


def test_slot_name_is_bound():
    """パスワード用のスロットを、バックアップコード用として使えない"""
    slot = crypto.make_slot("password", "same-secret-1234", crypto.new_data_key())
    with pytest.raises(crypto.DecryptError):
        crypto.open_slot("recovery", "same-secret-1234", slot, crypto.kdf_params())


def test_pack_roundtrip_and_tamper():
    dek = crypto.new_data_key()
    blob = crypto.pack({"kdf": crypto.kdf_params(), "slots": {}}, dek, "こんにちは".encode())
    assert crypto.unpack(dek, blob).decode() == "こんにちは"
    bad = bytearray(blob)
    bad[-1] ^= 1
    with pytest.raises(crypto.DecryptError):
        crypto.unpack(dek, bytes(bad))
    bad = bytearray(blob)
    bad[10] ^= 1                                   # ヘッダの書き換えも検知する
    with pytest.raises(crypto.DecryptError):
        crypto.unpack(dek, bytes(bad))


def test_nonce_changes_each_time():
    dek = crypto.new_data_key()
    h = {"kdf": crypto.kdf_params(), "slots": {}}
    assert crypto.pack(h, dek, b"x") != crypto.pack(h, dek, b"x")


def test_recovery_code_format():
    code = crypto.new_recovery_code()
    groups = code.split("-")
    assert len(groups) == 5 and all(len(g) == 5 for g in groups)
    assert all(c in crypto.CODE_ALPHABET for c in code.replace("-", ""))
    assert crypto.new_recovery_code() != code


def test_normalize_code():
    assert crypto.normalize_code(" abcde fghjk-mnpqr stvwx yz012 ") == "ABCDE-FGHJK-MNPQR-STVWX-YZ012"
    assert crypto.normalize_code("o0iL1-xxxxx") == "00111-XXXXX"
