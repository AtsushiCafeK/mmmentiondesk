"""アプリ全体で使う定数"""
from pathlib import Path

APP_NAME = "MMMentionDesk"
APP_DIR = Path.home() / "mm_mentions"
DATA_FILE = APP_DIR / "mentiondesk.dat"
CA_BUNDLE = APP_DIR / "server.pem"  # 置いてあれば、この証明書を信頼する

STATUSES = ["未対応", "対応中", "完了", "保留"]
MIN_PASSWORD_LEN = 12
TZ_OFFSET_SEC = 9 * 3600  # JST

# scrypt のパラメータ（設計書 §8.3）
SCRYPT_N = 2**15
SCRYPT_R = 8
SCRYPT_P = 1
