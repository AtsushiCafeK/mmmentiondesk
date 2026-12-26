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
      "sync": {"last_at": "2026-12-26 10:15:00", "until": "2026-12-26"},  # 前回の「新着を取得」
      "items": {"<post_id>": {...}}
    }
  }
}

暗号化は crypto.py（データ用の鍵を、アプリ用パスワードとバックアップコードで包む）。
"""
import json
import os
import shutil
from datetime import date, datetime
from pathlib import Path

from . import crypto
from .config import DATA_VERSION, DEFAULT_SETTINGS, MIN_PASSWORD_LEN, PRIORITIES, STATUSES


def _empty() -> dict:
    return {"version": DATA_VERSION, "settings": dict(DEFAULT_SETTINGS),
            "current": None, "accounts": {}}


class Store:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._dek: bytes | None = None        # データ用の鍵（メモリのみ）
        self._slots: dict = {}                 # 包んだ鍵（password / recovery）
        self.data: dict = _empty()
        self.upgraded = False                  # 旧形式から変換したとき True

    # ---- 開く・作る・保存 ----
    def exists(self) -> bool:
        return self.path.exists()

    @staticmethod
    def _check_password(password: str) -> None:
        if len(password) < MIN_PASSWORD_LEN:
            raise ValueError(f"パスワードは{MIN_PASSWORD_LEN}文字以上にしてください")

    def create(self, password: str) -> None:
        self._check_password(password)
        self._dek = crypto.new_data_key()
        self._slots = {"password": crypto.make_slot("password", password, self._dek)}
        self.data = _empty()
        self.save()

    def open(self, password: str) -> None:
        blob = self.path.read_bytes()
        if crypto.is_legacy(blob):                     # 形式1 → 形式2に変換
            data = json.loads(crypto.decrypt_legacy(password, blob))
            shutil.copy2(self.path, self.path.with_name(self.path.name + ".v1.bak"))
            self._dek = crypto.new_data_key()
            self._slots = {"password": crypto.make_slot("password", password, self._dek)}
            self.data = self._migrate(data)
            self.save()
            self.upgraded = True
            return
        header = crypto.read_header(blob)
        dek = crypto.open_slot("password", password, header["slots"]["password"], header["kdf"])
        self._load(dek, header, blob)

    def open_with_recovery(self, code: str) -> None:
        """バックアップコードで開く。このあと必ず reset_password で新しいパスワードを設定する"""
        blob = self.path.read_bytes()
        if crypto.is_legacy(blob):
            raise crypto.DecryptError("このデータにはバックアップコードがありません")
        header = crypto.read_header(blob)
        slot = header["slots"].get("recovery")
        if not slot:
            raise crypto.DecryptError("このデータにはバックアップコードがありません")
        dek = crypto.open_slot("recovery", crypto.normalize_code(code), slot, header["kdf"])
        self._load(dek, header, blob)

    def _load(self, dek: bytes, header: dict, blob: bytes) -> None:
        data = json.loads(crypto.unpack(dek, blob))
        self._dek, self._slots = dek, dict(header["slots"])
        self.data = self._migrate(data)

    def has_recovery_file(self) -> bool:
        """ファイルにバックアップコードがあるか（復号せずに調べる）"""
        if not self.exists():
            return False
        blob = self.path.read_bytes()
        if crypto.is_legacy(blob):
            return False
        try:
            return "recovery" in crypto.read_header(blob)["slots"]
        except crypto.DecryptError:
            return False

    @property
    def has_recovery(self) -> bool:
        return "recovery" in self._slots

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
        header = {"kdf": crypto.kdf_params(), "slots": self._slots}
        raw = json.dumps(self.data, ensure_ascii=False).encode("utf-8")
        blob = crypto.pack(header, self._dek, raw)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_bytes(blob)
        os.replace(tmp, self.path)  # 書き込み途中で落ちても元のファイルは壊れない

    # ---- パスワードとバックアップコード ----
    def change_password(self, new_password: str) -> None:
        """パスワードを変える（データ用の鍵は同じ。バックアップコードもそのまま使える）"""
        self._check_password(new_password)
        self._slots["password"] = crypto.make_slot("password", new_password, self._dek)
        self.save()

    reset_password = change_password  # バックアップコードで開いた後の再設定

    def create_recovery_code(self) -> str:
        """バックアップコードを作る（作り直すと古いコードは使えなくなる）。コードを返す"""
        code = crypto.new_recovery_code()
        self._slots["recovery"] = crypto.make_slot("recovery", crypto.normalize_code(code), self._dek)
        self.save()
        return code

    def remove_recovery_code(self) -> None:
        self._slots.pop("recovery", None)
        self.save()

    def reset_file(self) -> Path | None:
        """初期化。今のファイルは削除せず、日時付きの名前に変えて残す。残したパスを返す"""
        self._dek, self._slots, self.data = None, {}, _empty()
        if not self.exists():
            return None
        old = self.path.with_name(f"{self.path.stem}.{datetime.now():%Y%m%d-%H%M%S}.old")
        os.replace(self.path, old)
        return old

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

    # ---- 取得の記録（今のアカウント） ----
    @property
    def sync(self) -> dict:
        acc = self.account
        return acc.get("sync", {}) if acc else {}

    def mark_synced(self, until: date) -> None:
        if self.account is None:
            return
        self.account["sync"] = {"last_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                                "until": until.isoformat()}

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
