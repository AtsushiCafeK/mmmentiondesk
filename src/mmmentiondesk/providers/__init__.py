"""接続先（Mattermost、Slack など）ごとの部品

新しい接続先を追加するときは、base.Provider を継承したクラスを作り、
PROVIDERS に登録する。画面と保存の部分は変更しなくてよい。
"""
from .base import ApiError, LoginField, PostView, Provider, SessionExpired
from .mattermost import MattermostProvider

PROVIDERS: dict[str, type[Provider]] = {
    MattermostProvider.kind: MattermostProvider,
}

__all__ = ["PROVIDERS", "ApiError", "LoginField", "PostView", "Provider", "SessionExpired"]
