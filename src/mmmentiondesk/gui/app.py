"""メイン画面"""
import csv
import os
import subprocess
import sys
import threading
import time
import tkinter as tk
import webbrowser
from datetime import date, datetime, timedelta
from datetime import time as dtime
from tkinter import filedialog, messagebox, ttk

from .. import crypto
from ..api import ApiError, MMClient, SessionExpired
from ..config import (APP_DIR, APP_NAME, APP_VERSION, AUTHOR, CA_BUNDLE, DATA_FILE,
                      GITHUB_URL, LICENSE, MIN_PASSWORD_LEN, PRIORITIES, SCRYPT_N,
                      SCRYPT_P, SCRYPT_R, STATUSES)
from ..store import Store
from .dialogs import PasswordDialog, SettingsDialog

NO_LOGIN = "（ログインすると表示）"
NOT_FOUND = "（取得できません）"
PRIORITY_ORDER = {"高": 0, "中": 1, "低": 2, "": 3}
HEADS = {"created": "日時", "channel": "チャンネル", "sender": "送信者", "priority": "優先度",
         "status": "ステータス", "memo": "メモ", "message": "本文"}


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

    return ask_unlock(root, store)


def ask_unlock(root: tk.Tk, store: Store, title: str = "ロック解除") -> bool:
    fails = 0
    while True:
        pw = PasswordDialog(
            root, title,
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
        self.sort_keys: list[tuple[str, bool]] = [("created", True)]  # (列, 降順か)
        self.locked = False
        self.last_active = time.monotonic()

        root.title(APP_NAME)
        root.geometry("1150x720")
        self._build()
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        for ev in ("<Any-KeyPress>", "<Any-ButtonPress>", "<Motion>", "<MouseWheel>"):
            root.bind_all(ev, self.touch, add="+")
        self.root.after(30_000, self.check_idle)
        self.refresh()

    # ---- 画面の組み立て ----
    def _build(self):
        r = self.root
        menu = tk.Menu(r)
        m = tk.Menu(menu, tearoff=False)
        m.add_command(label="設定…", command=self.open_settings)
        m.add_command(label="今すぐロック", command=lambda: self.idle_timeout(force_lock=True))
        m.add_separator()
        m.add_command(label="アプリ用パスワードの変更", command=self.change_password)
        m.add_command(label="CSVに書き出し", command=self.export_csv)
        m.add_separator()
        m.add_command(label="終了", command=self.on_close)
        menu.add_cascade(label="ファイル", menu=m)
        h = tk.Menu(menu, tearoff=False)
        h.add_command(label="このアプリについて", command=self.show_about)
        h.add_command(label="データの保存場所と暗号化", command=self.show_data_info)
        h.add_command(label="データフォルダを開く", command=self.open_data_dir)
        menu.add_cascade(label="ヘルプ", menu=h)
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
        self.v_msg = tk.StringVar(value="未ログイン")
        ttk.Label(f2, textvariable=self.v_msg).pack(side="left", padx=10)

        f3 = ttk.Frame(r, padding=4)
        f3.pack(fill="x")
        ttk.Label(f3, text="選択した行を").pack(side="left")
        ttk.Button(f3, text="非表示にする", command=lambda: self.set_hidden(True)).pack(side="left", padx=2)
        ttk.Button(f3, text="表示に戻す", command=lambda: self.set_hidden(False)).pack(side="left", padx=2)
        self.v_hidden = tk.BooleanVar()
        ttk.Checkbutton(f3, text="非表示も表示", variable=self.v_hidden,
                        command=self.refresh).pack(side="left", padx=10)
        ttk.Label(f3, text="ステータス").pack(side="left")
        self.v_filter = tk.StringVar(value="すべて")
        cb = ttk.Combobox(f3, textvariable=self.v_filter, values=["すべて"] + STATUSES,
                          width=8, state="readonly")
        cb.pack(side="left")
        cb.bind("<<ComboboxSelected>>", lambda e: self.refresh())
        ttk.Label(f3, foreground="gray",
                  text="※ 行: Ctrl/Shift+クリックで複数選択　優先度・ステータス・メモ列はダブルクリックで編集、他の列は投稿を開く"
                       "　見出し: クリックで並べ替え、Shift+クリックで並べ替え条件を追加"
                  ).pack(side="left", padx=10)

        cols = ("created", "channel", "sender", "priority", "status", "memo", "message")
        widths = [120, 140, 100, 60, 80, 200, 440]
        self.cols = cols
        self.tree = ttk.Treeview(r, columns=cols, show="headings", selectmode="extended")
        for c, w in zip(cols, widths):
            self.tree.column(c, width=w, stretch=(c == "message"))
        self.update_headings()
        self.tree.bind("<Button-1>", self.on_heading_click, add="+")
        self.tree.tag_configure("hidden", foreground="gray")
        self.tree.pack(fill="both", expand=True, padx=4)
        self.tree.bind("<<TreeviewSelect>>", self.on_select)
        self.tree.bind("<Double-1>", self.on_double)
        self.editor: tk.Widget | None = None

        self.txt = tk.Text(r, height=6, wrap="word")
        self.txt.pack(fill="x", padx=4, pady=4)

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
        self.close_editor()
        sel = [s for s in self.tree.selection()]
        self.tree.delete(*self.tree.get_children())
        ids = self.sorted_ids(ids)
        for pid in ids:
            it = self.store.items[pid]
            created = datetime.fromtimestamp(it["create_at"] / 1000).strftime("%Y-%m-%d %H:%M")
            self.tree.insert("", "end", iid=pid, tags=("hidden",) if it["hidden"] else (),
                             values=(created, self.channels.get(it["channel_id"], ""),
                                     self.sender(pid), it.get("priority", ""), it["status"], it["memo"],
                                     self.body(pid).replace("\n", " ")[:150]))
        self.shown = ids
        keep = [s for s in sel if self.tree.exists(s)]
        if keep:
            self.tree.selection_set(keep)

    def body(self, pid: str) -> str:
        if pid not in self.posts:
            return NO_LOGIN
        p = self.posts[pid]
        return p["message"] if p else NOT_FOUND

    def sender(self, pid: str) -> str:
        p = self.posts.get(pid)
        return self.users.get(p["user_id"], "") if p else ""

    def on_select(self, _=None):
        sel = self.tree.selection()
        self.txt.delete("1.0", "end")
        if len(sel) == 1:
            pid = sel[0]
            it = self.store.items[pid]
            self.txt.insert("end", f"[{self.channels.get(it['channel_id'], '')}] "
                                   f"{self.sender(pid)}\n\n{self.body(pid)}")
        elif sel:
            self.txt.insert("end", f"{len(sel)} 件を選択中")

    # ---- ダブルクリック: 編集 or ブラウザ ----
    def on_double(self, e):
        if self.tree.identify_region(e.x, e.y) != "cell":
            return
        pid = self.tree.identify_row(e.y)
        col_id = self.tree.identify_column(e.x)          # 例: "#4"
        col = self.cols[int(col_id[1:]) - 1]
        if col == "status":
            self.popup_choice(pid, col_id, STATUSES, "status")
        elif col == "priority":
            self.popup_choice(pid, col_id, PRIORITIES, "priority")
        elif col == "memo":
            self.edit_memo(pid, col_id)
        else:
            self.open_link(pid)

    def close_editor(self):
        if self.editor is not None:
            self.editor.destroy()
            self.editor = None

    def popup_choice(self, pid: str, col_id: str, choices: list[str], field: str):
        x, y, w, h = self.tree.bbox(pid, col_id)
        menu = tk.Menu(self.tree, tearoff=False)
        for v in choices:
            menu.add_command(label=v or "（なし）",
                             command=lambda v=v: self.commit(pid, **{field: v}))
        menu.tk_popup(self.tree.winfo_rootx() + x, self.tree.winfo_rooty() + y + h)

    # ---- 並べ替え ----
    def on_heading_click(self, e):
        if self.tree.identify_region(e.x, e.y) != "heading":
            return
        col = self.cols[int(self.tree.identify_column(e.x)[1:]) - 1]
        keys = dict(self.sort_keys)
        if e.state & 0x0001:                      # Shift: 条件を追加 / 向きを反転
            if col in keys:
                self.sort_keys = [(c, (not d) if c == col else d) for c, d in self.sort_keys]
            else:
                self.sort_keys.append((col, False))
        else:                                     # 通常: その列だけで並べ替え
            if len(self.sort_keys) == 1 and col in keys:
                self.sort_keys = [(col, not keys[col])]
            else:
                self.sort_keys = [(col, False)]
        self.update_headings()
        self.render(self.shown)
        return "break"

    def update_headings(self):
        marks = {c: (i, d) for i, (c, d) in enumerate(self.sort_keys, 1)}
        for c in self.cols:
            t = HEADS[c]
            if c in marks:
                i, d = marks[c]
                t += (" ▼" if d else " ▲") + (str(i) if len(self.sort_keys) > 1 else "")
            self.tree.heading(c, text=t)

    def sort_value(self, pid: str, col: str):
        it = self.store.items[pid]
        if col == "created":
            return it["create_at"]
        if col == "channel":
            return self.channels.get(it["channel_id"], "")
        if col == "sender":
            return self.sender(pid)
        if col == "priority":
            return PRIORITY_ORDER.get(it.get("priority", ""), 3)
        if col == "status":
            return STATUSES.index(it["status"])
        if col == "memo":
            return (it["memo"] == "", it["memo"])  # 空欄は後ろ
        return self.body(pid)

    def sorted_ids(self, ids: list[str]) -> list[str]:
        out = list(ids)
        for col, desc in reversed(self.sort_keys):  # 安定ソートを後ろの条件から重ねる
            out.sort(key=lambda p: self.sort_value(p, col), reverse=desc)
        return out

    def edit_memo(self, pid: str, col_id: str):
        self.close_editor()
        x, y, w, h = self.tree.bbox(pid, col_id)
        ent = ttk.Entry(self.tree)
        ent.insert(0, self.store.items[pid]["memo"])
        ent.select_range(0, "end")
        ent.place(x=x, y=y, width=max(w, 200), height=h)
        ent.focus_set()
        done = {"v": False}

        def save(_=None):
            if not done["v"]:
                done["v"] = True
                val = ent.get()
                self.close_editor()
                if val != self.store.items[pid]["memo"]:
                    self.commit(pid, memo=val)

        def cancel(_=None):
            done["v"] = True
            self.close_editor()

        ent.bind("<Return>", save)
        ent.bind("<FocusOut>", save)
        ent.bind("<Escape>", cancel)
        self.editor = ent

    def commit(self, pid: str, **chg):
        self.store.update(pid, **chg)
        self.store.save()
        self.refresh()

    # ---- ヘルプ ----
    def show_about(self):
        win = tk.Toplevel(self.root)
        win.title("このアプリについて")
        win.resizable(False, False)
        win.transient(self.root)
        f = ttk.Frame(win, padding=16)
        f.pack()
        ttk.Label(f, text=f"{APP_NAME}  ver {APP_VERSION}",
                  font=("", 12, "bold")).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 8))
        rows = [("作成者", AUTHOR), ("ライセンス", LICENSE), ("GitHub", GITHUB_URL)]
        for i, (k, v) in enumerate(rows, 1):
            ttk.Label(f, text=k).grid(row=i, column=0, sticky="nw", padx=(0, 12))
            lbl = ttk.Label(f, text=v, foreground="blue" if k == "GitHub" else "")
            lbl.grid(row=i, column=1, sticky="w")
            if k == "GitHub":
                lbl.configure(cursor="hand2")
                lbl.bind("<Button-1>", lambda e: webbrowser.open(GITHUB_URL))
        ttk.Button(f, text="閉じる", command=win.destroy).grid(
            row=len(rows) + 1, column=0, columnspan=2, pady=(12, 0))

    def show_data_info(self):
        win = tk.Toplevel(self.root)
        win.title("データの保存場所と暗号化")
        win.transient(self.root)
        txt = tk.Text(win, width=80, height=22, wrap="word")
        txt.pack(padx=8, pady=8)
        txt.insert("end", f"""■ 保存場所
  データフォルダ : {APP_DIR}
  データファイル : {DATA_FILE}
  サーバー証明書 : {CA_BUNDLE}{"" if CA_BUNDLE.exists() else "（未配置）"}

■ 保存している内容
  ・投稿ID、チーム、チャンネル、投稿日時
  ・優先度、ステータス、メモ、非表示フラグ、変更履歴
  ・接続先URL、ユーザー名
  ※ 投稿の本文・送信者名・チャンネル名は保存しません（表示のたびにサーバーから取得し、メモリにだけ置きます）
  ※ Mattermost のパスワードとセッション情報は保存しません

■ 暗号化の方式
  ・鍵の生成 : アプリ用パスワード + ランダムなソルト（16バイト）から scrypt（N={SCRYPT_N}, r={SCRYPT_R}, p={SCRYPT_P}）で256ビット鍵を生成
  ・暗号化   : AES-256-GCM（改ざんの検知を含む）。保存のたびに新しいノンスを使用
  ・鍵はメモリにだけ置き、アプリの終了時に破棄します
  ・管理者を含め、アプリ用パスワードを知らない人は復号できません

■ パスワードを忘れた場合
  復旧はできません。データファイルを削除して起動すると、初期設定からやり直せます。
  失われるのは優先度・ステータス・メモだけで、投稿はサーバーから再取得できます。

■ CSV書き出しについて
  書き出したCSVは暗号化されません。本文を含むため、取り扱いに注意してください。
""")
        txt.configure(state="disabled")
        b = ttk.Frame(win)
        b.pack(pady=(0, 8))
        ttk.Button(b, text="データフォルダを開く", command=self.open_data_dir).pack(side="left", padx=4)
        ttk.Button(b, text="閉じる", command=win.destroy).pack(side="left")

    def open_data_dir(self):
        APP_DIR.mkdir(parents=True, exist_ok=True)
        if sys.platform == "win32":
            os.startfile(APP_DIR)  # noqa: S606
        elif sys.platform == "darwin":
            subprocess.run(["open", str(APP_DIR)], check=False)
        else:
            subprocess.run(["xdg-open", str(APP_DIR)], check=False)

    # ---- 非表示（複数選択対応） ----
    def set_hidden(self, hidden: bool):
        sel = [p for p in self.tree.selection() if self.store.items[p]["hidden"] != hidden]
        if not sel:
            return
        for pid in sel:
            self.store.update(pid, hidden=hidden)
        self.store.save()
        self.v_msg.set(f"{len(sel)} 件を{'非表示に' if hidden else '表示に戻'}しました")
        self.refresh()

    def open_link(self, pid: str):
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
        url = f"{self.client.url}/{self.teams[tid]}/pl/{pid}"
        if self.store.settings.get("open_with") == "desktop":
            # デスクトップアプリのディープリンク（https:// を mattermost:// に置き換える）
            url = "mattermost://" + url.split("://", 1)[1]
            try:
                if sys.platform == "win32":
                    os.startfile(url)  # noqa: S606
                else:
                    webbrowser.open(url)
            except OSError:
                messagebox.showerror(
                    "デスクトップアプリで開く",
                    "Mattermost デスクトップアプリを起動できませんでした。\n"
                    "インストールされているか確認するか、設定でブラウザに切り替えてください。",
                    parent=self.root)
            return
        webbrowser.open(url)

    # ---- 無操作タイムアウト ----
    def touch(self, _=None):
        self.last_active = time.monotonic()

    def check_idle(self):
        mins = self.store.settings["idle_minutes"]
        if (not self.locked and mins > 0
                and time.monotonic() - self.last_active >= mins * 60):
            self.idle_timeout()
        self.root.after(30_000, self.check_idle)

    def logout_and_clear(self):
        if self.client:
            self.client.logout()
            self.client = None
        self.posts.clear()            # メモリ上の本文を消す
        self.txt.delete("1.0", "end")
        self.btn_fetch.config(state="disabled")
        self.v_msg.set("未ログイン")

    def idle_timeout(self, force_lock: bool = False):
        lock = force_lock or self.store.settings["idle_action"] == "lock"
        if not lock and not self.client:
            return                    # ログアウト済みなら何もしない
        self.logout_and_clear()
        if not lock:
            self.render(self.shown)
            self.v_msg.set("無操作のためログアウトしました")
            return
        self.locked = True
        self.render(self.shown)
        self.root.withdraw()
        ok = ask_unlock(self.root, self.store, "ロック中")
        if not ok:
            self.root.destroy()
            return
        self.locked = False
        self.touch()
        self.root.deiconify()
        self.refresh()

    def open_settings(self):
        res = SettingsDialog(self.root, self.store.settings).show()
        if res:
            self.store.settings.update(res)
            self.store.save()
            self.touch()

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
            w.writerow(["post_id", "日時", "チャンネル", "送信者", "優先度", "ステータス", "メモ", "本文"])
            for pid in self.shown:
                it = self.store.items[pid]
                w.writerow([pid,
                            datetime.fromtimestamp(it["create_at"] / 1000).strftime("%Y-%m-%d %H:%M"),
                            self.channels.get(it["channel_id"], ""), self.sender(pid),
                            it.get("priority", ""), it["status"], it["memo"], self.body(pid)])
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
