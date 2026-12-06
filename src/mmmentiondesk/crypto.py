"""アプリ用パスワードによる暗号化（scrypt + AES-256-GCM）

ファイル形式: MAGIC(4) | salt(16) | nonce(12) | 暗号文+認証タグ
"""
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from .config import SCRYPT_N, SCRYPT_P, SCRYPT_R

MAGIC = b"MMD1"
SALT_LEN = 16
NONCE_LEN = 12
HEADER_LEN = len(MAGIC) + SALT_LEN


class DecryptError(Exception):
    """パスワード違い、またはファイルの改ざんや破損"""


def new_salt() -> bytes:
    return os.urandom(SALT_LEN)


def derive_key(password: str, salt: bytes) -> bytes:
    kdf = Scrypt(salt=salt, length=32, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P)
    return kdf.derive(password.encode("utf-8"))


def read_salt(blob: bytes) -> bytes:
    if len(blob) < HEADER_LEN + NONCE_LEN or not blob.startswith(MAGIC):
        raise DecryptError("データファイルの形式が正しくありません")
    return blob[len(MAGIC):HEADER_LEN]


def encrypt(key: bytes, salt: bytes, plaintext: bytes) -> bytes:
    header = MAGIC + salt
    nonce = os.urandom(NONCE_LEN)  # 保存のたびに新しくする
    # ヘッダも認証対象(AAD)に含め、書き換えを検知できるようにする
    return header + nonce + AESGCM(key).encrypt(nonce, plaintext, header)


def decrypt(key: bytes, blob: bytes) -> bytes:
    read_salt(blob)  # 形式チェック
    header = blob[:HEADER_LEN]
    nonce = blob[HEADER_LEN:HEADER_LEN + NONCE_LEN]
    try:
        return AESGCM(key).decrypt(nonce, blob[HEADER_LEN + NONCE_LEN:], header)
    except InvalidTag:
        raise DecryptError("パスワードが違うか、ファイルが壊れています") from None