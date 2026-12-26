"""手動確認用: poetry run python tests/manual_api_check.py"""
from datetime import date, timedelta
from getpass import getpass

from mmmentiondesk.providers import PROVIDERS

kind = input(f"接続先 {list(PROVIDERS)}: ").strip() or "mattermost"
p = PROVIDERS[kind]()
values = {}
for f in p.login_fields:
    values[f.key] = getpass(f"{f.label}: ") if f.secret else input(f"{f.label}: ")
p.login(values)
print("ログイン:", p.account_label, "/ key =", p.account_key)
try:
    hits = p.search_mentions(date.today() - timedelta(days=7), date.today())
    print("ヒット件数:", len(hits))
    views = p.fetch_posts({h["post_id"]: h for h in hits[:3]})
    for pid, v in views.items():
        print("-", v.channel if v else "?", "|", v.sender if v else "?", "|",
              (v.message if v else "（取得できません）")[:40])
        print("  ", p.permalink(pid, next(h for h in hits if h["post_id"] == pid)))
finally:
    p.logout()
    print("ログアウトしました")
