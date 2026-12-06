"""暗号化データファイルの読み書き（設計書 §7.2）"""
import json
import os
from datetime import datetime
from pathlib import Path

from . import crypto
from .config import DEFAULT_SETTINGS, MIN_PASSWORD_LEN, PRIORITIES, STATUSES


class Store:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._key: bytes | None = None
        self._salt: bytes | None = None
        self.data: dict = {"server_url": "", "username": "", "items": {},
                           "settings": dict(DEFAULT_SETTINGS)}

    # ---- 開く・作る・保存 ----
    def exists(self) -> bool:
        return self.path.exists()

    def create(self, password: str) -> None:
        if len(password) < MIN_PASSWORD_LEN:
            raise ValueError(f"パスワードは{MIN_PASSWORD_LEN}文字以上にしてください")
        self._salt = crypto.new_salt()
        self._key = crypto.derive_key(password, self._salt)
        self.save()

    def open(self, password: str) -> None:
        blob = self.path.read_bytes()
        salt = crypto.read_salt(blob)
        key = crypto.derive_key(password, salt)
        self.data = json.loads(crypto.decrypt(key, blob))  # 違えば DecryptError
        self._key, self._salt = key, salt
        for it in self.items.values():          # 旧データ（優先度なし）への対応
            it.setdefault("priority", "")
        st = self.data.setdefault("settings", {})  # 旧データ（設定なし）への対応
        for k, v in DEFAULT_SETTINGS.items():
            st.setdefault(k, v)

    @property
    def settings(self) -> dict:
        return self.data["settings"]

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

    # ---- データ操作 ----
    @property
    def items(self) -> dict:
        return self.data["items"]

    def add_post(self, post_id: str, team_id: str, channel_id: str, create_at: int) -> bool:
        """新しい投稿なら追加して True を返す"""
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
