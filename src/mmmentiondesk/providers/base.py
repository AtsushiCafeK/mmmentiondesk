"""接続先の共通インターフェース"""
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import date


class ApiError(Exception):
    """通信や API のエラー"""


class SessionExpired(ApiError):
    """セッション切れ。ログインし直しが必要"""


@dataclass(frozen=True)
class LoginField:
    """ログイン画面の入力欄。画面はこの定義から自動で作られる"""
    key: str
    label: str
    width: int = 14
    secret: bool = False    # 伏せ字にする
    remember: bool = False  # アカウント情報として（暗号化して）保存し、次回の初期値にする


@dataclass(frozen=True)
class PostView:
    """表示用の投稿情報。メモリにだけ置き、保存しない"""
    message: str
    sender: str
    channel: str


class Provider(ABC):
    kind: str = ""          # 保存用の識別子（例: "mattermost"）
    display_name: str = ""  # 画面の表示名
    login_fields: list[LoginField] = []

    # ---- 認証 ----
    @abstractmethod
    def login(self, values: dict[str, str]) -> None:
        """login_fields の値でログインする。失敗したら ApiError"""

    @abstractmethod
    def logout(self) -> None: ...

    @property
    @abstractmethod
    def account_key(self) -> str:
        """アカウントを一意に表す文字列（例: サーバーURL|ユーザー名）。ログイン後に有効"""

    @property
    @abstractmethod
    def account_label(self) -> str:
        """画面に出すアカウント名"""

    def remembered(self, values: dict[str, str]) -> dict[str, str]:
        """保存してよい入力値だけを取り出す"""
        return {f.key: values.get(f.key, "") for f in self.login_fields if f.remember}

    # ---- メンション ----
    @abstractmethod
    def search_mentions(self, d_from: date, d_to: date) -> list[dict]:
        """期間内（両端含む）の自分宛てメンション。本文は含めない。
        各要素: {"post_id", "channel_id", "team_id", "create_at"(ミリ秒)}"""

    @abstractmethod
    def fetch_posts(self, items: dict[str, dict]) -> dict[str, PostView | None]:
        """表示用の情報を取得する。見られない投稿は None"""

    # ---- 投稿を開く ----
    @abstractmethod
    def permalink(self, post_id: str, item: dict) -> str:
        """ブラウザで開く URL"""

    def app_link(self, post_id: str, item: dict) -> str | None:
        """デスクトップアプリで開くリンク。対応していなければ None"""
        return None
