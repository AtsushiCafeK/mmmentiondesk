"""Mattermost（REST API v4、ユーザーセッションのみ使用）"""
import re
from datetime import date, timedelta

import requests

from ..config import APP_VERSION, CA_BUNDLE, GITHUB_URL, TZ_OFFSET_SEC
from .base import ApiError, LoginField, PostView, Provider, SessionExpired


class MattermostProvider(Provider):
    kind = "mattermost"
    display_name = "Mattermost"
    login_fields = [
        LoginField("server_url", "サーバURL", width=32, remember=True),
        LoginField("username", "ユーザー", remember=True),
        LoginField("password", "パスワード", secret=True),
        LoginField("mfa", "MFA", width=8),
    ]

    def __init__(self):
        self.url = ""
        self.s = requests.Session()
        self.s.headers["User-Agent"] = f"MMMentionDesk/{APP_VERSION} (+{GITHUB_URL})"
        if CA_BUNDLE.exists():
            self.s.verify = str(CA_BUNDLE)  # 自己署名証明書などを信頼する
        self.me: dict | None = None
        self._channels: dict[str, str] = {}
        self._users: dict[str, str] = {}
        self._teams: dict[str, str] = {}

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
    def login(self, values: dict[str, str]) -> None:
        url = values.get("server_url", "").strip().rstrip("/")
        if not url.startswith("https://"):
            raise ApiError("サーバURLは https:// で始めてください")
        self.url = url
        body = {"login_id": values.get("username", ""), "password": values.get("password", "")}
        if values.get("mfa"):
            body["token"] = values["mfa"]
        r = self._req("POST", "/users/login", json=body)
        self.s.headers["Authorization"] = "Bearer " + r.headers["Token"]
        self.me = r.json()

    def logout(self) -> None:
        if not self.me:
            return
        try:
            self._req("POST", "/users/logout")
        except ApiError:
            pass
        self.s.headers.pop("Authorization", None)
        self.me = None

    @property
    def account_key(self) -> str:
        return f"{self.url}|{self.me['username']}"

    @property
    def account_label(self) -> str:
        host = self.url.split("://", 1)[-1]
        return f"{self.me['username']} @ {host}"

    # ---- メンション ----
    def search_mentions(self, d_from: date, d_to: date) -> list[dict]:
        uname = self.me["username"]
        after = (d_from - timedelta(days=1)).isoformat()   # after: は当日を含まない
        before = (d_to + timedelta(days=1)).isoformat()    # before: も同様
        pat = re.compile(r"@" + re.escape(uname) + r"(?![\w.\-])", re.I)
        found: dict[str, dict] = {}
        for team in self._req("GET", "/users/me/teams").json():
            self._teams[team["id"]] = team["name"]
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
                    if pat.search(p.get("message", "")):  # @user2 などの誤ヒットを除外
                        found[pid] = {
                            "post_id": pid, "team_id": team["id"],
                            "channel_id": p["channel_id"], "create_at": p["create_at"],
                        }
                if len(order) < 100:
                    break
                page += 1
        return list(found.values())

    def fetch_posts(self, items: dict[str, dict]) -> dict[str, PostView | None]:
        ids = list(items)
        posts: dict[str, dict] = {}
        for i in range(0, len(ids), 200):
            for p in self._req("POST", "/posts/ids", json=ids[i:i + 200]).json():
                posts[p["id"]] = p
        need = [u for u in {p["user_id"] for p in posts.values()} if u not in self._users]
        if need:
            for u in self._req("POST", "/users/ids", json=need).json():
                self._users[u["id"]] = u["username"]
        out: dict[str, PostView | None] = {}
        for pid, it in items.items():
            p = posts.get(pid)
            out[pid] = None if p is None else PostView(
                message=p.get("message", ""),
                sender=self._users.get(p["user_id"], ""),
                channel=self._channel_name(it["channel_id"]))
        return out

    def _channel_name(self, channel_id: str) -> str:
        if channel_id not in self._channels:
            try:
                c = self._req("GET", f"/channels/{channel_id}").json()
                self._channels[channel_id] = c.get("display_name") or c.get("name", "")
            except SessionExpired:
                raise
            except ApiError:
                self._channels[channel_id] = "（不明）"
        return self._channels[channel_id]

    # ---- 投稿を開く ----
    def permalink(self, post_id: str, item: dict) -> str:
        tid = item["team_id"]
        if tid not in self._teams:
            self._teams[tid] = self._req("GET", f"/teams/{tid}").json()["name"]
        return f"{self.url}/{self._teams[tid]}/pl/{post_id}"

    def app_link(self, post_id: str, item: dict) -> str | None:
        # デスクトップアプリのディープリンク（https:// を mattermost:// に置き換える）
        return "mattermost://" + self.permalink(post_id, item).split("://", 1)[1]
