"""暗号化（エンベロープ暗号化: データ用の鍵を、パスワードとバックアップコードで包む）

形式2（MMD2）:
    MAGIC2(4) | ヘッダ長(4, big endian) | ヘッダ(JSON) | nonce(12) | 暗号文+認証タグ
    ヘッダ = {"kdf": {...scrypt のパラメータ}, "slots": {"password": {...}, "recovery": {...}}}
    slot  = {"salt", "nonce", "wrapped"}（base64）… データ用の鍵を、その秘密から作った鍵で包んだもの
    本文の暗号化では、ヘッダ全体を認証対象(AAD)に含める

形式1（MMD1、旧版）:
    MAGIC1(4) | salt(16) | nonce(12) | 暗号文+認証タグ  … パスワードの鍵で直接暗号化
    読み込みだけに対応し、開いたら形式2に変換する
"""
import base64
import json
import os
import secrets

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from .config import SCRYPT_N, SCRYPT_P, SCRYPT_R

MAGIC1 = b"MMD1"
MAGIC2 = b"MMD2"
SALT_LEN = 16
NONCE_LEN = 12
KEY_LEN = 32

# バックアップコード: 紛らわしい文字（I, L, O, U）を除いた32文字 × 25桁 = 125ビット
CODE_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
CODE_GROUPS, CODE_GROUP_LEN = 5, 5


class DecryptError(Exception):
    """パスワード（コード）違い、またはファイルの改ざんや破損"""


def _b64(b: bytes) -> str:
    return base64.b64encode(b).decode("ascii")


def _unb64(s: str) -> bytes:
    return base64.b64decode(s)


# ---------- 鍵 ----------
def new_salt() -> bytes:
    return os.urandom(SALT_LEN)


def new_data_key() -> bytes:
    return os.urandom(KEY_LEN)


def derive_key(secret: str, salt: bytes, n: int = SCRYPT_N, r: int = SCRYPT_R, p: int = SCRYPT_P) -> bytes:
    return Scrypt(salt=salt, length=KEY_LEN, n=n, r=r, p=p).derive(secret.encode("utf-8"))


def kdf_params() -> dict:
    return {"name": "scrypt", "n": SCRYPT_N, "r": SCRYPT_R, "p": SCRYPT_P}


# ---------- スロット（データ用の鍵を包む） ----------
def make_slot(name: str, secret: str, data_key: bytes) -> dict:
    salt, nonce = new_salt(), os.urandom(NONCE_LEN)
    kek = derive_key(secret, salt)
    wrapped = AESGCM(kek).encrypt(nonce, data_key, f"slot:{name}".encode())
    return {"salt": _b64(salt), "nonce": _b64(nonce), "wrapped": _b64(wrapped)}


def open_slot(name: str, secret: str, slot: dict, kdf: dict) -> bytes:
    kek = derive_key(secret, _unb64(slot["salt"]), kdf["n"], kdf["r"], kdf["p"])
    try:
        return AESGCM(kek).decrypt(_unb64(slot["nonce"]), _unb64(slot["wrapped"]), f"slot:{name}".encode())
    except InvalidTag:
        raise DecryptError("パスワードが違うか、ファイルが壊れています") from None


# ---------- ファイル形式 ----------
def is_legacy(blob: bytes) -> bool:
    return blob.startswith(MAGIC1)


def read_header(blob: bytes) -> dict:
    """形式2のヘッダを読む（復号はしない）"""
    if not blob.startswith(MAGIC2) or len(blob) < 8:
        raise DecryptError("データファイルの形式が正しくありません")
    n = int.from_bytes(blob[4:8], "big")
    try:
        return json.loads(blob[8:8 + n])
    except ValueError:
        raise DecryptError("データファイルが壊れています") from None


def pack(header: dict, data_key: bytes, plaintext: bytes) -> bytes:
    h = json.dumps(header, separators=(",", ":")).encode("utf-8")
    head = MAGIC2 + len(h).to_bytes(4, "big") + h
    nonce = os.urandom(NONCE_LEN)  # 保存のたびに新しくする
    return head + nonce + AESGCM(data_key).encrypt(nonce, plaintext, head)


def unpack(data_key: bytes, blob: bytes) -> bytes:
    n = int.from_bytes(blob[4:8], "big")
    head, rest = blob[:8 + n], blob[8 + n:]
    try:
        return AESGCM(data_key).decrypt(rest[:NONCE_LEN], rest[NONCE_LEN:], head)
    except InvalidTag:
        raise DecryptError("データファイルが壊れているか、改ざんされています") from None


def decrypt_legacy(password: str, blob: bytes) -> bytes:
    """形式1を復号する（変換用）"""
    head_len = len(MAGIC1) + SALT_LEN
    if len(blob) < head_len + NONCE_LEN:
        raise DecryptError("データファイルの形式が正しくありません")
    key = derive_key(password, blob[len(MAGIC1):head_len])
    nonce = blob[head_len:head_len + NONCE_LEN]
    try:
        return AESGCM(key).decrypt(nonce, blob[head_len + NONCE_LEN:], blob[:head_len])
    except InvalidTag:
        raise DecryptError("パスワードが違うか、ファイルが壊れています") from None


# ---------- バックアップコード ----------
def new_recovery_code() -> str:
    chars = "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_GROUPS * CODE_GROUP_LEN))
    return "-".join(chars[i:i + CODE_GROUP_LEN] for i in range(0, len(chars), CODE_GROUP_LEN))


def normalize_code(code: str) -> str:
    """入力の揺れを吸収する（小文字、空白・ハイフンの有無、O/I/L の打ち間違い）"""
    s = code.upper().replace("-", "").replace(" ", "")
    s = s.replace("O", "0").replace("I", "1").replace("L", "1")
    return "-".join(s[i:i + CODE_GROUP_LEN] for i in range(0, len(s), CODE_GROUP_LEN))
