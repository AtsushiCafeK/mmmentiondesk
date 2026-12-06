"""Mattermost REST API v4 クライアント（ユーザーセッションのみ使用）"""
import re
from datetime import date, timedelta

import requests

from .config import TZ_OFFSET_SEC


class ApiError(Exception):
    pass


class SessionExpired(ApiError):
    pass


class MMClient:
    def __init__(self, server_url: str, ca_bundle: str | None = None):
        self.url = server_url.rstrip("/")
        if not self.url.startswith("https://"):
            raise ApiError("サーバURLは https:// で始めてください")
        self.s = requests.Session()
        if ca_bundle:
            self.s.verify = str(ca_bundle)  # 自己署名証明書などを信頼する
        self.me: dict | None = None
        self._channels: dict[str, str] = {}
        self._users: dict[str, str] = {}

    # ---- 共通 ----
    def _req(self, method: str, path: str, **kw):
        try:
            r = self.s.request(method, f"{self.url}/api/v4{path}", timeout=30, **kw)
        except requests.RequestException as e:
            raise ApiError(f"通信エラー: {e}") from e
        if r.status_code == 401:
            raise SessionExpired("セッションが切れました。ログインし直してください")
        if not r.ok:
            raise ApiError(f"APIエラー {r.status_code}: {r.text[:200]}")
        return r

    # ---- 認証 ----
    def login(self, login_id: str, password: str, mfa: str = "") -> None:
        body = {"login_id": login_id, "password": password}
        if mfa:
            body["token"] = mfa
        r = self._req("POST", "/users/login", json=body)
        self.s.headers["Authorization"] = "Bearer " + r.headers["Token"]
        self.me = r.json()

    def logout(self) -> None:
        try:
            self._req("POST", "/users/logout")
        except ApiError:
            pass
        self.s.headers.pop("Authorization", None)
        self.me = None

    # ---- 検索 ----
    def search_mentions(self, d_from: date, d_to: date) -> list[dict]:
        """期間内（両端含む）の自分宛てメンションのメタ情報を返す。本文は返さない"""
        uname = self.me["username"]
        after = (d_from - timedelta(days=1)).isoformat()
        before = (d_to + timedelta(days=1)).isoformat()
        pat = re.compile(r"@" + re.escape(uname) + r"(?![\w.\-])", re.I)
        found: dict[str, dict] = {}
        for team in self._req("GET", "/users/me/teams").json():
            page = 0
            while True:
                res = self._req("POST", f"/teams/{team['id']}/posts/search", json={
                    "terms": f'"@{uname}" after:{after} before:{before}',
                    "is_or_search": False,
                    "time_zone_offset": TZ_OFFSET_SEC,
                    "include_deleted_channels": False,
                    "page": page, "per_page": 100,
                }).json()
                order, posts = res.get("order", []), res.get("posts", {})
                for pid in order:
                    p = posts[pid]
                    if pat.search(p.get("message", "")):  # 誤ヒットを除外
                        found[pid] = {
                            "post_id": pid, "team_id": team["id"],
                            "channel_id": p["channel_id"], "create_at": p["create_at"],
                        }
                if len(order) < 100:
                    break
                page += 1
        return list(found.values())

    # ---- 表示用（メモリにだけ置く） ----
    def get_posts(self, post_ids: list[str]) -> dict[str, dict]:
        """本文などをまとめて取得する。見られない投稿は結果に含まれない"""
        out: dict[str, dict] = {}
        for i in range(0, len(post_ids), 200):
            for p in self._req("POST", "/posts/ids", json=post_ids[i:i + 200]).json():
                out[p["id"]] = p
        return out

    def channel_name(self, channel_id: str) -> str:
        if channel_id not in self._channels:
            try:
                c = self._req("GET", f"/channels/{channel_id}").json()
                self._channels[channel_id] = c.get("display_name") or c.get("name", "")
            except SessionExpired:
                raise
            except ApiError:
                self._channels[channel_id] = "（不明）"
        return self._channels[channel_id]

    def usernames(self, user_ids: set[str]) -> dict[str, str]:
        need = [u for u in user_ids if u not in self._users]
        if need:
            for u in self._req("POST", "/users/ids", json=need).json():
                self._users[u["id"]] = u["username"]
        return self._users

    def team_name(self, team_id: str) -> str:
        """パーマリンク用（URL に使う name）"""
        return self._req("GET", f"/teams/{team_id}").json()["name"]
