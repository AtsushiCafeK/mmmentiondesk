"""メイン画面"""
import csv
import threading
import time
import tkinter as tk
import webbrowser
from datetime import date, datetime, timedelta
from datetime import time as dtime
from tkinter import filedialog, messagebox, ttk

from .. import crypto
from ..api import ApiError, MMClient, SessionExpired
from ..config import APP_NAME, CA_BUNDLE, DATA_FILE, MIN_PASSWORD_LEN, STATUSES
from ..store import Store
from .dialogs import PasswordDialog

NO_LOGIN = "（ログインすると表示）"
NOT_FOUND = "（取得できません）"


# ---------- 起動時のロック解除 ----------
def unlock(root: tk.Tk, store: Store) -> bool:
    if not store.exists():
        pw = PasswordDialog(
            root, "初回設定",
            f"アプリ用パスワードを設定してください（{MIN_PASSWORD_LEN}文字以上）。\n"
            "Mattermostのパスワードとは別のものにしてください。\n"
            "忘れると復旧できません（データを作り直すことになります）。",
            confirm=True).show()
        if pw is None:
            return False
        store.create(pw)
        return True

    fails = 0
    while True:
        pw = PasswordDialog(
            root, "ロック解除",
            "アプリ用パスワードを入力してください。\n"
            f"忘れた場合は {DATA_FILE} を削除すると作り直せます。").show()
        if pw is None:
            return False
        try:
            store.open(pw)
            return True
        except crypto.DecryptError:
            fails += 1
            wait = 0 if fails < 3 else min(30, 5 * (fails - 2))
            msg = "パスワードが違います。"
            if wait:
                msg += f"\n{wait}秒後に再入力できます。"
            messagebox.showerror("ロック解除", msg, parent=root)
            if wait:
                time.sleep(wait)


# ---------- メイン画面 ----------
class App:
    def __init__(self, root: tk.Tk, store: Store):
        self.root, self.store = root, store
        self.client: MMClient | None = None
        self.posts: dict[str, dict | None] = {}   # 本文（メモリのみ）
        self.channels: dict[str, str] = {}
        self.users: dict[str, str] = {}
        self.teams: dict[str, str] = {}
        self.shown: list[str] = []

        root.title(APP_NAME)
        root.geometry("1150x720")
        self._build()
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.refresh()

    # ---- 画面の組み立て ----
    def _build(self):
        r = self.root
        menu = tk.Menu(r)
        m = tk.Menu(menu, tearoff=False)
        m.add_command(label="アプリ用パスワードの変更", command=self.change_password)
        m.add_command(label="CSVに書き出し", command=self.export_csv)
        m.add_separator()
        m.add_command(label="終了", command=self.on_close)
        menu.add_cascade(label="ファイル", menu=m)
        r.config(menu=menu)

        f1 = ttk.Frame(r, padding=4)
        f1.pack(fill="x")
        self.v_url = tk.StringVar(value=self.store.data.get("server_url", ""))
        self.v_user = tk.StringVar(value=self.store.data.get("username", ""))
        self.v_pw, self.v_mfa = tk.StringVar(), tk.StringVar()
        for lbl, var, w, show in [("サーバURL", self.v_url, 32, ""), ("ユーザー", self.v_user, 14, ""),
                                  ("パスワード", self.v_pw, 14, "*"), ("MFA", self.v_mfa, 8, "")]:
            ttk.Label(f1, text=lbl).pack(side="left")
            ttk.Entry(f1, textvariable=var, width=w, show=show).pack(side="left", padx=(0, 6))
        self.btn_login = ttk.Button(f1, text="ログイン", command=self.login)
        self.btn_login.pack(side="left")

        f2 = ttk.Frame(r, padding=4)
        f2.pack(fill="x")
        today = date.today()
        self.v_from = tk.StringVar(value=str(today - timedelta(days=7)))
        self.v_to = tk.StringVar(value=str(today))
        ttk.Label(f2, text="期間").pack(side="left")
        ttk.Entry(f2, textvariable=self.v_from, width=11).pack(side="left")
        ttk.Label(f2, text="〜").pack(side="left")
        ttk.Entry(f2, textvariable=self.v_to, width=11).pack(side="left", padx=(0, 6))
        self.btn_fetch = ttk.Button(f2, text="サーバーから取得", command=self.fetch, state="disabled")
        self.btn_fetch.pack(side="left")
        ttk.Button(f2, text="表示更新", command=self.refresh).pack(side="left", padx=4)
        self.v_hidden = tk.BooleanVar()
        ttk.Checkbutton(f2, text="非表示も表示", variable=self.v_hidden,
                        command=self.refresh).pack(side="left", padx=10)
        ttk.Label(f2, text="状態").pack(side="left")
        self.v_filter = tk.StringVar(value="すべて")
        cb = ttk.Combobox(f2, textvariable=self.v_filter, values=["すべて"] + STATUSES,
                          width=8, state="readonly")
        cb.pack(side="left")
        cb.bind("<<ComboboxSelected>>", lambda e: self.refresh())
        self.v_msg = tk.StringVar(value="未ログイン")
        ttk.Label(f2, textvariable=self.v_msg).pack(side="left", padx=10)

        cols = ("created", "channel", "sender", "status", "message")
        heads = ["日時", "チャンネル", "送信者", "状態", "本文"]
        widths = [120, 150, 100, 70, 600]
        self.tree = ttk.Treeview(r, columns=cols, show="headings", selectmode="browse")
        for c, t, w in zip(cols, heads, widths):
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w, stretch=(c == "message"))
        self.tree.tag_configure("hidden", foreground="gray")
        self.tree.pack(fill="both", expand=True, padx=4)
        self.tree.bind("<<TreeviewSelect>>", self.on_select)
        self.tree.bind("<Double-1>", lambda e: self.open_link())

        self.txt = tk.Text(r, height=6, wrap="word")
        self.txt.pack(fill="x", padx=4, pady=4)

        f4 = ttk.Frame(r, padding=4)
        f4.pack(fill="x")
        self.v_status, self.v_memo = tk.StringVar(value=STATUSES[0]), tk.StringVar()
        ttk.Label(f4, text="状態").pack(side="left")
        ttk.Combobox(f4, textvariable=self.v_status, values=STATUSES, width=8,
                     state="readonly").pack(side="left")
        ttk.Label(f4, text="メモ").pack(side="left", padx=(6, 0))
        ttk.Entry(f4, textvariable=self.v_memo, width=50).pack(side="left")
        ttk.Button(f4, text="保存", command=self.save_status).pack(side="left", padx=4)
        self.btn_hide = ttk.Button(f4, text="非表示にする", command=self.toggle_hidden)
        self.btn_hide.pack(side="left")
        ttk.Button(f4, text="ブラウザで開く", command=self.open_link).pack(side="left", padx=4)

    # ---- 共通 ----
    def run_bg(self, fn, done):
        """通信は別スレッドで行い、結果を画面スレッドに戻す"""
        def work():
            try:
                res = fn()
                self.root.after(0, lambda: done(res, None))
            except Exception as e:  # noqa: BLE001
                self.root.after(0, lambda e=e: done(None, e))
        threading.Thread(target=work, daemon=True).start()

    def handle_error(self, title: str, err: Exception):
        if isinstance(err, SessionExpired):
            self.client = None
            self.btn_fetch.config(state="disabled")
            self.v_msg.set("未ログイン")
        messagebox.showerror(title, str(err), parent=self.root)

    def period(self):
        try:
            d1 = datetime.strptime(self.v_from.get(), "%Y-%m-%d").date()
            d2 = datetime.strptime(self.v_to.get(), "%Y-%m-%d").date()
        except ValueError:
            messagebox.showerror("期間", "YYYY-MM-DD で入力してください", parent=self.root)
            return None
        return d1, d2

    # ---- ログイン ----
    def login(self):
        try:
            client = MMClient(self.v_url.get(), CA_BUNDLE if CA_BUNDLE.exists() else None)
        except ApiError as e:
            messagebox.showerror("ログイン", str(e), parent=self.root)
            return
        user, pw, mfa = self.v_user.get(), self.v_pw.get(), self.v_mfa.get()
        self.v_pw.set("")
        self.v_mfa.set("")  # パスワードは保持しない
        self.btn_login.config(state="disabled")
        self.v_msg.set("ログイン中…")

        def done(_, err):
            self.btn_login.config(state="normal")
            if err:
                self.v_msg.set("未ログイン")
                self.handle_error("ログイン失敗", err)
                return
            if self.client:
                self.client.logout()
            self.client = client
            self.store.data["server_url"] = client.url
            self.store.data["username"] = user
            self.store.save()
            self.btn_fetch.config(state="normal")
            self.v_msg.set(f"ログイン中: {client.me['username']}")
            self.refresh()
        self.run_bg(lambda: client.login(user, pw, mfa), done)

    # ---- 取得 ----
    def fetch(self):
        p = self.period()
        if not p or not self.client:
            return
        self.btn_fetch.config(state="disabled")
        self.v_msg.set("取得中…")

        def done(hits, err):
            self.btn_fetch.config(state="normal" if self.client else "disabled")
            if err:
                self.handle_error("取得失敗", err)
                return
            new = sum(self.store.add_post(h["post_id"], h["team_id"], h["channel_id"],
                                          h["create_at"]) for h in hits)
            self.store.save()
            self.v_msg.set(f"ヒット {len(hits)} 件 / 新規 {new} 件")
            self.refresh()
        self.run_bg(lambda: self.client.search_mentions(*p), done)

    # ---- 表示 ----
    def refresh(self):
        p = self.period()
        if not p:
            return
        ms1 = int(datetime.combine(p[0], dtime.min).timestamp() * 1000)
        ms2 = int(datetime.combine(p[1], dtime.max).timestamp() * 1000)
        flt = self.v_filter.get()
        ids = self.store.query(ms1, ms2, include_hidden=self.v_hidden.get(),
                               status=None if flt == "すべて" else flt)
        missing = [i for i in ids if i not in self.posts]
        if not (missing and self.client):
            self.render(ids)
            return
        client = self.client

        def load():
            posts = client.get_posts(missing)
            names = client.usernames({x["user_id"] for x in posts.values()})
            chans = {self.store.items[i]["channel_id"] for i in missing}
            return posts, dict(names), {c: client.channel_name(c) for c in chans}

        def done(res, err):
            if err:
                self.render(ids)
                self.handle_error("本文の取得失敗", err)
                return
            posts, names, chans = res
            for i in missing:
                self.posts[i] = posts.get(i)  # 見られない投稿は None
            self.users.update(names)
            self.channels.update(chans)
            self.render(ids)
        self.run_bg(load, done)

    def render(self, ids: list[str]):
        sel = self.selected()
        self.tree.delete(*self.tree.get_children())
        for pid in ids:
            it = self.store.items[pid]
            created = datetime.fromtimestamp(it["create_at"] / 1000).strftime("%Y-%m-%d %H:%M")
            self.tree.insert("", "end", iid=pid, tags=("hidden",) if it["hidden"] else (),
                             values=(created, self.channels.get(it["channel_id"], ""),
                                     self.sender(pid), it["status"],
                                     self.body(pid).replace("\n", " ")[:150]))
        self.shown = ids
        if sel and self.tree.exists(sel):
            self.tree.selection_set(sel)

    def body(self, pid: str) -> str:
        if pid not in self.posts:
            return NO_LOGIN
        p = self.posts[pid]
        return p["message"] if p else NOT_FOUND

    def sender(self, pid: str) -> str:
        p = self.posts.get(pid)
        return self.users.get(p["user_id"], "") if p else ""

    def selected(self) -> str | None:
        s = self.tree.selection()
        return s[0] if s else None

    def on_select(self, _=None):
        pid = self.selected()
        if not pid:
            return
        it = self.store.items[pid]
        self.txt.delete("1.0", "end")
        self.txt.insert("end", f"[{self.channels.get(it['channel_id'], '')}] {self.sender(pid)}\n\n"
                               f"{self.body(pid)}")
        self.v_status.set(it["status"])
        self.v_memo.set(it["memo"])
        self.btn_hide.config(text="表示に戻す" if it["hidden"] else "非表示にする")

    # ---- ステータス ----
    def save_status(self):
        if pid := self.selected():
            self.store.update(pid, status=self.v_status.get(), memo=self.v_memo.get())
            self.store.save()
            self.refresh()

    def toggle_hidden(self):
        if pid := self.selected():
            self.store.update(pid, hidden=not self.store.items[pid]["hidden"])
            self.store.save()
            self.refresh()

    def open_link(self):
        pid = self.selected()
        if not pid:
            return
        if not self.client:
            messagebox.showinfo("ブラウザで開く", "ログインしてください", parent=self.root)
            return
        tid = self.store.items[pid]["team_id"]
        try:
            if tid not in self.teams:
                self.teams[tid] = self.client.team_name(tid)
        except ApiError as e:
            self.handle_error("ブラウザで開く", e)
            return
        webbrowser.open(f"{self.client.url}/{self.teams[tid]}/pl/{pid}")

    # ---- メニュー ----
    def change_password(self):
        pw = PasswordDialog(self.root, "パスワードの変更",
                            f"新しいアプリ用パスワード（{MIN_PASSWORD_LEN}文字以上）", confirm=True).show()
        if pw:
            self.store.change_password(pw)
            messagebox.showinfo("パスワードの変更", "変更しました", parent=self.root)

    def export_csv(self):
        if not self.shown:
            messagebox.showinfo("CSV書き出し", "表示中の投稿がありません", parent=self.root)
            return
        if not messagebox.askyesno(
                "CSV書き出し",
                "書き出したファイルは暗号化されず、本文が平文で保存されます。\n"
                "取り扱いに注意してください。続けますか？", parent=self.root):
            return
        path = filedialog.asksaveasfilename(parent=self.root, defaultextension=".csv",
                                            filetypes=[("CSV", "*.csv")])
        if not path:
            return
        with open(path, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f)
            w.writerow(["post_id", "日時", "チャンネル", "送信者", "状態", "メモ", "本文"])
            for pid in self.shown:
                it = self.store.items[pid]
                w.writerow([pid,
                            datetime.fromtimestamp(it["create_at"] / 1000).strftime("%Y-%m-%d %H:%M"),
                            self.channels.get(it["channel_id"], ""), self.sender(pid),
                            it["status"], it["memo"], self.body(pid)])
        messagebox.showinfo("CSV書き出し", f"{len(self.shown)} 件を書き出しました", parent=self.root)

    def on_close(self):
        if self.client:
            self.client.logout()
        self.root.destroy()


def main():
    root = tk.Tk()
    root.withdraw()
    store = Store(DATA_FILE)
    if not unlock(root, store):
        root.destroy()
        return
    App(root, store)
    root.deiconify()
    root.mainloop()
