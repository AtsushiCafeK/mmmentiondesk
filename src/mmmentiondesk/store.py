"""暗号化データファイルの読み書き

形式（復号後の JSON、DATA_VERSION = 2）:
{
  "version": 2,
  "settings": {...},                       # アプリ全体の設定
  "current": "<アカウントID>",              # 最後に使ったアカウント
  "accounts": {
    "<アカウントID>": {                     # 例: "mattermost:https://host:8065|taro"
      "provider": "mattermost",
      "label": "taro @ host:8065",
      "conn": {"server_url": "...", "username": "..."},   # 保存してよい接続情報だけ
      "items": {"<post_id>": {...}}
    }
  }
}
"""
import json
import os
from datetime import datetime
from pathlib import Path

from . import crypto
from .config import DATA_VERSION, DEFAULT_SETTINGS, MIN_PASSWORD_LEN, PRIORITIES, STATUSES


def _empty() -> dict:
    return {"version": DATA_VERSION, "settings": dict(DEFAULT_SETTINGS),
            "current": None, "accounts": {}}


class Store:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._key: bytes | None = None
        self._salt: bytes | None = None
        self.data: dict = _empty()

    # ---- 開く・作る・保存 ----
    def exists(self) -> bool:
        return self.path.exists()

    def create(self, password: str) -> None:
        if len(password) < MIN_PASSWORD_LEN:
            raise ValueError(f"パスワードは{MIN_PASSWORD_LEN}文字以上にしてください")
        self._salt = crypto.new_salt()
        self._key = crypto.derive_key(password, self._salt)
        self.data = _empty()
        self.save()

    def open(self, password: str) -> None:
        blob = self.path.read_bytes()
        salt = crypto.read_salt(blob)
        key = crypto.derive_key(password, salt)
        data = json.loads(crypto.decrypt(key, blob))  # 違えば DecryptError
        self._key, self._salt = key, salt
        self.data = self._migrate(data)

    @staticmethod
    def _migrate(d: dict) -> dict:
        """古い形式のデータを最新の形式に変換する"""
        if "accounts" not in d:  # 版1（Mattermost のみ、アカウント1つ）
            url, user = d.get("server_url", ""), d.get("username", "")
            acc_id = f"mattermost:{url}|{user}" if url and user else "mattermost:legacy"
            label = f"{user} @ {url.split('://', 1)[-1]}" if url and user else "Mattermost（移行データ）"
            d = {"version": DATA_VERSION, "settings": d.get("settings", {}),
                 "current": acc_id,
                 "accounts": {acc_id: {"provider": "mattermost", "label": label,
                                       "conn": {"server_url": url, "username": user},
                                       "items": d.get("items", {})}}}
        st = d.setdefault("settings", {})
        for k, v in DEFAULT_SETTINGS.items():
            st.setdefault(k, v)
        for acc in d["accounts"].values():
            for it in acc["items"].values():
                it.setdefault("priority", "")
        d["version"] = DATA_VERSION
        return d

    def save(self) -> None:
        raw = json.dumps(self.data, ensure_ascii=False).encode("utf-8")
        blob = crypto.encrypt(self._key, self._salt, raw)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_bytes(blob)
        os.replace(tmp, self.path)  # 書き込み途中で落ちても元のファイルは壊れない

    def change_password(self, new_password: str) -> None:
        if len(new_password) < MIN_PASSWORD_LEN:
            raise ValueError(f"パスワードは{MIN_PASSWORD_LEN}文字以上にしてください")
        self._salt = crypto.new_salt()
        self._key = crypto.derive_key(new_password, self._salt)
        self.save()

    # ---- 設定 ----
    @property
    def settings(self) -> dict:
        return self.data["settings"]

    # ---- アカウント ----
    @property
    def accounts(self) -> dict:
        return self.data["accounts"]

    @property
    def current(self) -> str | None:
        return self.data.get("current")

    @property
    def account(self) -> dict | None:
        return self.accounts.get(self.current) if self.current else None

    def use_account(self, provider: str, key: str, label: str, conn: dict) -> str:
        """アカウントを選ぶ（なければ作る）。アカウントIDを返す"""
        acc_id = f"{provider}:{key}"
        acc = self.accounts.setdefault(
            acc_id, {"provider": provider, "label": label, "conn": {}, "items": {}})
        acc["label"] = label
        acc["conn"] = dict(conn)
        self.data["current"] = acc_id
        return acc_id

    def switch(self, acc_id: str) -> None:
        if acc_id not in self.accounts:
            raise KeyError(acc_id)
        self.data["current"] = acc_id

    # ---- データ操作（今のアカウントが対象） ----
    @property
    def items(self) -> dict:
        acc = self.account
        return acc["items"] if acc else {}

    def add_post(self, post_id: str, team_id: str, channel_id: str, create_at: int) -> bool:
        """新しい投稿なら追加して True を返す"""
        if self.account is None:
            raise RuntimeError("アカウントが選ばれていません")
        if post_id in self.items:
            return False
        self.items[post_id] = {
            "team_id": team_id, "channel_id": channel_id, "create_at": create_at,
            "status": STATUSES[0], "priority": "", "hidden": False, "memo": "", "history": [],
        }
        return True

    def update(self, post_id: str, *, status=None, priority=None, memo=None, hidden=None) -> None:
        it = self.items[post_id]
        if status is not None:
            if status not in STATUSES:
                raise ValueError(f"不明なステータス: {status}")
            it["status"] = status
        if priority is not None:
            if priority not in PRIORITIES:
                raise ValueError(f"不明な優先度: {priority}")
            it["priority"] = priority
        if memo is not None:
            it["memo"] = memo
        if hidden is not None:
            it["hidden"] = bool(hidden)
        it["history"].append({
            "at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "status": it["status"], "priority": it["priority"],
            "memo": it["memo"], "hidden": it["hidden"],
        })

    def query(self, from_ms: int, to_ms: int, *, include_hidden=False, status=None) -> list[str]:
        """条件に合う post_id を新しい順に返す"""
        ids = [
            pid for pid, it in self.items.items()
            if from_ms <= it["create_at"] <= to_ms
            and (include_hidden or not it["hidden"])
            and (status is None or it["status"] == status)
        ]
        return sorted(ids, key=lambda p: self.items[p]["create_at"], reverse=True)
