"""アプリ全体で使う定数"""
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

APP_NAME = "MMMentionDesk"
try:
    APP_VERSION = version("mmmentiondesk")
except PackageNotFoundError:
    APP_VERSION = "dev"

# ヘルプに表示する情報（自分の環境に合わせて書き換える）
AUTHOR = "IT Libero"
GITHUB_URL = "https://github.com/AtsushiCafeK/mmmentiondesk"
LICENSE = "MIT License"

APP_DIR = Path.home() / "mm_mentions"
DATA_FILE = APP_DIR / "mentiondesk.dat"
CA_BUNDLE = APP_DIR / "server.pem"  # 置いてあれば、この証明書を信頼する

STATUSES = ["未対応", "対応中", "完了", "保留"]
PRIORITIES = ["", "高", "中", "低"]  # "" は未設定
MIN_PASSWORD_LEN = 12

# 無操作時の自動処理（設定画面で変更できる）
IDLE_ACTIONS = {"lock": "ログアウトしてロック", "logout": "ログアウトのみ"}
# 投稿を開くアプリ
OPEN_WITH = {"browser": "ブラウザ", "desktop": "各サービスのデスクトップアプリ"}
# サーバーからの取得（サーバー負荷を抑えるための設定）
FETCH_COOLDOWN_SEC = 60    # 取得のあと、次に取得できるまでの秒数
INITIAL_FETCH_DAYS = 7     # 初めての「新着を取得」で遡る日数

# 保存済みの一覧の表示期間（None = すべて、数値 = 直近の日数、"custom" = 期間を指定）
DISPLAY_RANGES = {"すべて": None, "直近7日": 7, "直近30日": 30, "期間を指定": "custom"}

DATA_VERSION = 2  # データファイルの形式（2 = 接続先アカウントごとに分ける）

DEFAULT_SETTINGS = {"idle_minutes": 15, "idle_action": "lock",  # 0分 = 無効
                    "open_with": "browser"}
TZ_OFFSET_SEC = 9 * 3600  # JST

# scrypt のパラメータ（設計書 §8.3）
SCRYPT_N = 2**15
SCRYPT_R = 8
SCRYPT_P = 1
