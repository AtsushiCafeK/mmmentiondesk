"""手動確認用: poetry run python tests/manual_api_check.py"""
from datetime import date, timedelta
from getpass import getpass

from mmmentiondesk.api import MMClient

c = MMClient(input("サーバURL: "))
c.login(input("ユーザー名: "), getpass("パスワード: "), input("MFA(なければ空Enter): "))
print("ログイン:", c.me["username"])
try:
    hits = c.search_mentions(date.today() - timedelta(days=7), date.today())
    print("ヒット件数:", len(hits))
    posts = c.get_posts([h["post_id"] for h in hits[:3]])
    for h in hits[:3]:
        p = posts.get(h["post_id"])
        print("-", c.channel_name(h["channel_id"]), "|", (p or {}).get("message", "")[:40])
finally:
    c.logout()
    print("ログアウトしました")