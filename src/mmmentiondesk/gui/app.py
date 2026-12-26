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
from ..config import (APP_DIR, APP_NAME, APP_VERSION, AUTHOR, CA_BUNDLE, DATA_FILE,
                      DISPLAY_RANGES, FETCH_COOLDOWN_SEC, GITHUB_URL, INITIAL_FETCH_DAYS,
                      LICENSE, MIN_PASSWORD_LEN, PRIORITIES, SCRYPT_N, SCRYPT_P, SCRYPT_R,
                      STATUSES)
from ..providers import PROVIDERS, ApiError, PostView, Provider, SessionExpired
from ..store import Store
from .dialogs import (FORGOT, ChoiceDialog, PasswordDialog, RecoveryCodeDialog,
                      SettingsDialog, TextInputDialog)

NO_LOGIN = "（ログインすると表示）"
NOT_FOUND = "（取得できません）"
PRIORITY_ORDER = {"高": 0, "中": 1, "低": 2, "": 3}
HEADS = {"created": "日時", "channel": "チャンネル", "sender": "送信者", "priority": "優先度",
         "status": "ステータス", "memo": "メモ", "message": "本文"}


# ---------- 起動時のロック解除・パスワードを忘れた場合 ----------
def unlock(root: tk.Tk, store: Store) -> bool:
    if not store.exists():
        return first_setup(root, store)
    return ask_unlock(root, store)


def first_setup(root: tk.Tk, store: Store, title: str = "初回設定") -> bool:
    pw = PasswordDialog(
        root, title,
        f"アプリ用パスワードを設定してください（{MIN_PASSWORD_LEN}文字以上）。\n"
        "接続先サービスのパスワードとは別のものにしてください。",
        confirm=True).show()
    if pw is None:
        return False
    store.create(pw)
    offer_recovery_code(root, store)
    return True


def offer_recovery_code(root: tk.Tk, store: Store, message: str | None = None) -> None:
    ans = ChoiceDialog(
        root, "バックアップコード",
        message or ("バックアップコードを作りますか？\n"
                    "アプリ用パスワードを忘れたとき、コードがあればデータを残したまま"
                    "新しいパスワードを設定できます。\n"
                    "作らない場合、パスワードを忘れたら初期化するしかありません"
                    "（あとから「ファイル」メニューで作れます）。"),
        [("yes", "作る（おすすめ）"), ("no", "作らない")]).show()
    if ans == "yes":
        RecoveryCodeDialog(root, store.create_recovery_code()).show()


def _wait_after_fail(root: tk.Tk, fails: int, msg: str) -> None:
    wait = 0 if fails < 3 else min(30, 5 * (fails - 2))
    if wait:
        msg += f"\n{wait}秒後に再入力できます。"
    messagebox.showerror("確認できません", msg, parent=root)
    if wait:
        time.sleep(wait)


def ask_unlock(root: tk.Tk, store: Store, title: str = "ロック解除") -> bool:
    fails = 0
    while True:
        pw = PasswordDialog(root, title, "アプリ用パスワードを入力してください。",
                            forgot=True).show()
        if pw is None:
            return False
        if pw == FORGOT:
            res = forgot_password(root, store)
            if res is None:
                continue          # パスワードの入力に戻る
            return res
        try:
            store.open(pw)
        except crypto.DecryptError:
            fails += 1
            _wait_after_fail(root, fails, "パスワードが違います。")
            continue
        if store.upgraded:        # 旧形式から変換したとき
            store.upgraded = False
            if not store.has_recovery:
                offer_recovery_code(root, store, (
                    "データファイルを新しい形式に変換しました"
                    "（変換前のファイルは .v1.bak として残しています）。\n"
                    "新しい形式では、パスワードを忘れたときのためのバックアップコードを作れます。"
                    "作りますか？"))
        return True


def forgot_password(root: tk.Tk, store: Store) -> bool | None:
    """True = 開けた、False = 終了、None = パスワードの入力に戻る"""
    if store.has_recovery_file():
        choice = ChoiceDialog(
            root, "パスワードを忘れた場合",
            "バックアップコードがあれば、データを残したまま新しいパスワードを設定できます。\n"
            "コードもない場合は初期化します（優先度・ステータス・メモが失われます）。",
            [("code", "バックアップコードで再設定"), ("reset", "初期化"), ("back", "戻る")]).show()
    else:
        choice = ChoiceDialog(
            root, "パスワードを忘れた場合",
            "バックアップコードが作られていないため、データを開く方法はありません。\n"
            "初期化すると、優先度・ステータス・メモが失われます。"
            "投稿はサーバーからもう一度取得できます。",
            [("reset", "初期化"), ("back", "戻る")]).show()
    if choice in (None, "back"):
        return None
    if choice == "code":
        return recover_with_code(root, store)
    return reset_data(root, store)


def recover_with_code(root: tk.Tk, store: Store) -> bool | None:
    fails = 0
    while True:
        code = TextInputDialog(root, "バックアップコードで再設定",
                               "控えておいたバックアップコードを入力してください。\n"
                               "ハイフンや空白、大文字・小文字の違いは気にしなくて構いません。",
                               "コード").show()
        if code is None:
            return None
        try:
            store.open_with_recovery(code)
            break
        except crypto.DecryptError:
            fails += 1
            _wait_after_fail(root, fails, "バックアップコードが違います。")
    pw = PasswordDialog(root, "新しいパスワード",
                        f"新しいアプリ用パスワードを設定してください（{MIN_PASSWORD_LEN}文字以上）。",
                        confirm=True).show()
    if pw is None:
        return None
    store.reset_password(pw)
    offer_recovery_code(root, store, (
        "新しいパスワードを設定しました。\n"
        "使ったバックアップコードは、入力したことで人目に触れた可能性があります。"
        "新しいコードに作り直しますか？（作り直すと、今のコードは使えなくなります）"))
    return True


def reset_data(root: tk.Tk, store: Store) -> bool | None:
    ok = TextInputDialog(
        root, "初期化の確認",
        "初期化すると、優先度・ステータス・メモ・設定・保存したアカウントが使えなくなります。\n"
        f"今のデータファイルは削除せず、{DATA_FILE.stem}.日時.old という名前で残します"
        "（パスワードを思い出したら、名前を戻せば使えます）。\n\n"
        "続ける場合は「初期化」と入力してください。",
        "入力", expect="初期化", width=12).show()
    if ok is None:
        return None
    old = store.reset_file()
    if old:
        messagebox.showinfo("初期化", f"今までのデータは次の名前で残しました。\n{old}", parent=root)
    return first_setup(root, store, "初期化後の設定")


# ---------- メイン画面 ----------
class App:
    def __init__(self, root: tk.Tk, store: Store):
        self.root, self.store = root, store
        self.provider: Provider | None = None     # ログイン中の接続先
        self.posts: dict[str, PostView | None] = {}  # 本文など（メモリのみ）
        self.shown: list[str] = []
        self.sort_keys: list[tuple[str, bool]] = [("created", True)]  # (列, 降順か)
        self.locked = False
        self.last_active = time.monotonic()
        self.login_vars: dict[str, tk.StringVar] = {}
        self.editor: tk.Widget | None = None
        self.fetching = False
        self.cooldown_until = 0.0
        self._tick = False

        root.geometry("1200x720")
        self._build()
        self.update_title()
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
        m.add_command(label="バックアップコードの作成・作り直し", command=self.make_recovery_code)
        m.add_command(label="バックアップコードの削除", command=self.delete_recovery_code)
        m.add_command(label="CSVに書き出し", command=self.export_csv)
        m.add_separator()
        m.add_command(label="終了", command=self.on_close)
        menu.add_cascade(label="ファイル", menu=m)
        self.acc_menu = tk.Menu(menu, tearoff=False, postcommand=self.fill_account_menu)
        menu.add_cascade(label="アカウント", menu=self.acc_menu)
        h = tk.Menu(menu, tearoff=False)
        h.add_command(label="このアプリについて", command=self.show_about)
        h.add_command(label="データの保存場所と暗号化", command=self.show_data_info)
        h.add_command(label="データフォルダを開く", command=self.open_data_dir)
        menu.add_cascade(label="ヘルプ", menu=h)
        r.config(menu=menu)

        # 1段目: 接続先の選択 + ログイン欄（接続先の定義から自動で作る）
        f1 = ttk.Frame(r, padding=4)
        f1.pack(fill="x")
        ttk.Label(f1, text="接続先").pack(side="left")
        names = {cls.display_name: kind for kind, cls in PROVIDERS.items()}
        self.kind_by_name = names
        acc = self.store.account
        cur_kind = acc["provider"] if acc else next(iter(PROVIDERS))
        self.v_kind = tk.StringVar(value=PROVIDERS[cur_kind].display_name)
        cb = ttk.Combobox(f1, textvariable=self.v_kind, values=list(names), width=12,
                          state="readonly")
        cb.pack(side="left", padx=(2, 8))
        cb.bind("<<ComboboxSelected>>", lambda e: self.build_login_fields())
        self.f_login = ttk.Frame(f1)
        self.f_login.pack(side="left")
        self.btn_login = ttk.Button(f1, text="ログイン", command=self.login)
        self.btn_login.pack(side="left", padx=4)
        self.btn_logout = ttk.Button(f1, text="ログアウト", command=self.logout, state="disabled")
        self.btn_logout.pack(side="left")
        self.build_login_fields()

        # ---- サーバーから取得 ----
        lf_fetch = ttk.LabelFrame(r, text="サーバーから取得", padding=6)
        lf_fetch.pack(fill="x", padx=4, pady=(2, 4))
        row = ttk.Frame(lf_fetch)
        row.pack(fill="x")
        self.btn_fetch = ttk.Button(row, text="新着を取得", command=self.fetch_new, state="disabled")
        self.btn_fetch.pack(side="left")
        self.v_sync = tk.StringVar()
        ttk.Label(row, textvariable=self.v_sync).pack(side="left", padx=8)
        self.v_msg = tk.StringVar(value="未ログイン")
        ttk.Label(row, textvariable=self.v_msg, foreground="#555").pack(side="right")
        self.lk_range = ttk.Label(lf_fetch, text="▸ 期間を指定して取得（過去の分を取り直すとき）",
                                  foreground="blue", cursor="hand2")
        self.lk_range.pack(anchor="w", pady=(4, 0))
        self.lk_range.bind("<Button-1>", lambda e: self.toggle_range())
        self.f_range = ttk.Frame(lf_fetch)
        today = date.today()
        self.v_fetch_from = tk.StringVar(value=str(today - timedelta(days=30)))
        self.v_fetch_to = tk.StringVar(value=str(today))
        ttk.Entry(self.f_range, textvariable=self.v_fetch_from, width=11).pack(side="left")
        ttk.Label(self.f_range, text="〜").pack(side="left")
        ttk.Entry(self.f_range, textvariable=self.v_fetch_to, width=11).pack(side="left", padx=(0, 6))
        self.btn_fetch_range = ttk.Button(self.f_range, text="この期間を取得",
                                          command=self.fetch_custom, state="disabled")
        self.btn_fetch_range.pack(side="left")
        ttk.Label(self.f_range, foreground="gray",
                  text="※ 期間が長いほどサーバーの負荷が増えます").pack(side="left", padx=8)

        # ---- 保存済みの一覧（ローカル） ----
        self.lf_list = ttk.LabelFrame(r, padding=6)
        self.lf_list.pack(fill="both", expand=True, padx=4, pady=(0, 4))
        f3 = ttk.Frame(self.lf_list)
        f3.pack(fill="x")
        ttk.Label(f3, text="表示期間").pack(side="left")
        self.v_range = tk.StringVar(value="すべて")
        rc = ttk.Combobox(f3, textvariable=self.v_range, values=list(DISPLAY_RANGES),
                          width=10, state="readonly")
        rc.pack(side="left", padx=(2, 4))
        rc.bind("<<ComboboxSelected>>", lambda e: self.on_range_change())
        self.v_from = tk.StringVar(value=str(today - timedelta(days=30)))
        self.v_to = tk.StringVar(value=str(today))
        self.ent_from = ttk.Entry(f3, textvariable=self.v_from, width=11, state="disabled")
        self.ent_from.pack(side="left")
        ttk.Label(f3, text="〜").pack(side="left")
        self.ent_to = ttk.Entry(f3, textvariable=self.v_to, width=11, state="disabled")
        self.ent_to.pack(side="left")
        for e in (self.ent_from, self.ent_to):
            e.bind("<Return>", lambda ev: self.refresh())
        ttk.Label(f3, text="ステータス").pack(side="left", padx=(12, 2))
        self.v_filter = tk.StringVar(value="すべて")
        fc = ttk.Combobox(f3, textvariable=self.v_filter, values=["すべて"] + STATUSES,
                          width=8, state="readonly")
        fc.pack(side="left")
        fc.bind("<<ComboboxSelected>>", lambda e: self.refresh())
        self.v_hidden = tk.BooleanVar()
        ttk.Checkbutton(f3, text="非表示も表示", variable=self.v_hidden,
                        command=self.refresh).pack(side="left", padx=10)
        ttk.Label(f3, text="選択した行を").pack(side="left", padx=(10, 2))
        ttk.Button(f3, text="非表示にする", command=lambda: self.set_hidden(True)).pack(side="left", padx=2)
        ttk.Button(f3, text="表示に戻す", command=lambda: self.set_hidden(False)).pack(side="left", padx=2)
        ttk.Label(self.lf_list, foreground="gray",
                  text="行: Ctrl/Shift+クリックで複数選択。優先度・ステータス・メモ列はダブルクリックで編集、"
                       "他の列は投稿を開く。見出し: クリックで並べ替え、Shift+クリックで条件を追加。"
                       "絞り込みはこのPCのデータだけで行い、サーバーには問い合わせません。"
                  ).pack(anchor="w", pady=(4, 2))

        cols = ("created", "channel", "sender", "priority", "status", "memo", "message")
        widths = [120, 140, 100, 60, 80, 200, 440]
        self.cols = cols
        self.tree = ttk.Treeview(self.lf_list, columns=cols, show="headings", selectmode="extended")
        for c, w in zip(cols, widths):
            self.tree.column(c, width=w, stretch=(c == "message"))
        self.update_headings()
        self.tree.tag_configure("hidden", foreground="gray")
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<Button-1>", self.on_heading_click, add="+")
        self.tree.bind("<<TreeviewSelect>>", self.on_select)
        self.tree.bind("<Double-1>", self.on_double)

        self.txt = tk.Text(self.lf_list, height=6, wrap="word")
        self.txt.pack(fill="x", pady=(4, 0))
        self.update_sync_label()

    def selected_kind(self) -> str:
        return self.kind_by_name[self.v_kind.get()]

    def build_login_fields(self):
        """選んだ接続先の定義に合わせて、ログイン欄を作り直す"""
        for w in self.f_login.winfo_children():
            w.destroy()
        kind = self.selected_kind()
        acc = self.store.account
        saved = acc["conn"] if acc and acc["provider"] == kind else {}
        self.login_vars = {}
        for f in PROVIDERS[kind].login_fields:
            ttk.Label(self.f_login, text=f.label).pack(side="left")
            v = tk.StringVar(value=saved.get(f.key, "") if f.remember else "")
            ttk.Entry(self.f_login, textvariable=v, width=f.width,
                      show="*" if f.secret else "").pack(side="left", padx=(0, 6))
            self.login_vars[f.key] = v

    def update_title(self):
        acc = self.store.account
        label = acc["label"] if acc else "アカウント未選択"
        state = "ログイン中" if self.provider else "未ログイン"
        self.root.title(f"{APP_NAME} - {label}（{state}）")

    def toggle_range(self):
        if self.f_range.winfo_ismapped():
            self.f_range.pack_forget()
            self.lk_range.config(text="▸ 期間を指定して取得（過去の分を取り直すとき）")
        else:
            self.f_range.pack(anchor="w", pady=(4, 0))
            self.lk_range.config(text="▾ 期間を指定して取得（過去の分を取り直すとき）")

    def update_sync_label(self):
        sync = self.store.sync
        if sync.get("until"):
            self.v_sync.set(f"前回の取得: {sync['last_at'][:16]}（{sync['until']} まで取得済み。"
                            f"次は {sync['until']} 以降だけを取得します）")
        elif self.store.account:
            self.v_sync.set(f"まだ取得していません（初回は直近{INITIAL_FETCH_DAYS}日分を取得します）")
        else:
            self.v_sync.set("ログインすると取得できます")

    def update_fetch_buttons(self):
        left = int(self.cooldown_until - time.monotonic())
        ok = self.provider is not None and not self.fetching and left <= 0
        st = "normal" if ok else "disabled"
        self.btn_fetch.config(state=st,
                              text=f"新着を取得（あと{left}秒）" if left > 0 else "新着を取得")
        self.btn_fetch_range.config(state=st)
        if left > 0 and not self._tick:   # 残り秒数の表示を1秒ごとに更新（1本だけ）
            self._tick = True

            def tick():
                self._tick = False
                self.update_fetch_buttons()
            self.root.after(1000, tick)

    def on_range_change(self):
        custom = DISPLAY_RANGES[self.v_range.get()] == "custom"
        for e in (self.ent_from, self.ent_to):
            e.config(state="normal" if custom else "disabled")
        self.refresh()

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
            self.provider = None
            self.after_logout("未ログイン")
        messagebox.showerror(title, str(err), parent=self.root)

    def parse_period(self, v_from: tk.StringVar, v_to: tk.StringVar):
        try:
            d1 = datetime.strptime(v_from.get(), "%Y-%m-%d").date()
            d2 = datetime.strptime(v_to.get(), "%Y-%m-%d").date()
        except ValueError:
            messagebox.showerror("期間", "YYYY-MM-DD で入力してください", parent=self.root)
            return None
        if d1 > d2:
            messagebox.showerror("期間", "開始日が終了日より後になっています", parent=self.root)
            return None
        return d1, d2

    # ---- ログイン・アカウント ----
    def login(self):
        kind = self.selected_kind()
        prov = PROVIDERS[kind]()
        values = {k: v.get() for k, v in self.login_vars.items()}
        for f in prov.login_fields:   # 保存しない値（パスワードなど）はすぐ消す
            if not f.remember:
                self.login_vars[f.key].set("")
        self.btn_login.config(state="disabled")
        self.v_msg.set("ログイン中…")

        def done(_, err):
            self.btn_login.config(state="normal")
            if err:
                self.v_msg.set("未ログイン")
                self.handle_error("ログイン失敗", err)
                return
            if self.provider:
                self.provider.logout()
            self.provider = prov
            before = self.store.current
            self.store.use_account(kind, prov.account_key, prov.account_label, prov.remembered(values))
            self.store.save()
            if before != self.store.current:
                self.posts.clear()
            self.btn_logout.config(state="normal")
            self.v_msg.set(f"ログイン中: {prov.account_label}")
            self.update_title()
            self.update_sync_label()
            self.update_fetch_buttons()
            self.refresh()
        self.run_bg(lambda: prov.login(values), done)

    def logout(self):
        if self.provider:
            self.provider.logout()
            self.provider = None
        self.after_logout("ログアウトしました")

    def after_logout(self, msg: str):
        self.posts.clear()            # メモリ上の本文を消す
        self.txt.delete("1.0", "end")
        self.btn_logout.config(state="disabled")
        self.v_msg.set(msg)
        self.update_title()
        self.update_fetch_buttons()
        self.render(self.shown)

    def fill_account_menu(self):
        self.acc_menu.delete(0, "end")
        if not self.store.accounts:
            self.acc_menu.add_command(label="（まだアカウントがありません）", state="disabled")
            return
        for acc_id, acc in self.store.accounts.items():
            name = PROVIDERS[acc["provider"]].display_name if acc["provider"] in PROVIDERS else acc["provider"]
            mark = "● " if acc_id == self.store.current else "　 "
            self.acc_menu.add_command(label=f"{mark}{name}: {acc['label']}",
                                      command=lambda a=acc_id: self.switch_account(a))

    def switch_account(self, acc_id: str):
        if acc_id == self.store.current:
            return
        if self.provider:
            self.logout()
        self.store.switch(acc_id)
        self.store.save()
        acc = self.store.account
        self.v_kind.set(PROVIDERS[acc["provider"]].display_name)
        self.build_login_fields()
        self.posts.clear()
        self.update_title()
        self.update_sync_label()
        self.v_msg.set("アカウントを切り替えました。ログインすると本文を表示します")
        self.refresh()

    # ---- 取得（サーバーへの問い合わせは、ここと本文の表示だけ） ----
    def fetch_new(self):
        """前回取得した日（その日も含む）から今日までだけを取得する"""
        today = date.today()
        until = self.store.sync.get("until")
        d1 = date.fromisoformat(until) if until else today - timedelta(days=INITIAL_FETCH_DAYS - 1)
        self.fetch_range(min(d1, today), today, mark=True)

    def fetch_custom(self):
        p = self.parse_period(self.v_fetch_from, self.v_fetch_to)
        if p:
            self.fetch_range(*p, mark=False)

    def fetch_range(self, d1: date, d2: date, mark: bool):
        if not self.provider or self.fetching:
            return
        prov = self.provider
        self.fetching = True
        self.update_fetch_buttons()
        self.v_msg.set(f"取得中…（{d1} 〜 {d2}）")

        def done(hits, err):
            self.fetching = False
            self.cooldown_until = time.monotonic() + FETCH_COOLDOWN_SEC  # 連続取得を防ぐ
            self.update_fetch_buttons()
            if err:
                self.handle_error("取得失敗", err)
                return
            new = sum(self.store.add_post(h["post_id"], h["team_id"], h["channel_id"],
                                          h["create_at"]) for h in hits)
            if mark:
                self.store.mark_synced(d2)
            self.store.save()
            self.update_sync_label()
            self.v_msg.set(f"{d1} 〜 {d2}: ヒット {len(hits)} 件 / 新規 {new} 件")
            self.refresh()
        self.run_bg(lambda: prov.search_mentions(d1, d2), done)

    # ---- 表示 ----
    def display_range_ms(self) -> tuple[int, int] | None:
        rng = DISPLAY_RANGES[self.v_range.get()]
        if rng is None:
            return 0, 2**62
        if rng == "custom":
            p = self.parse_period(self.v_from, self.v_to)
            if not p:
                return None
            d1, d2 = p
        else:
            d2 = date.today()
            d1 = d2 - timedelta(days=rng - 1)
        return (int(datetime.combine(d1, dtime.min).timestamp() * 1000),
                int(datetime.combine(d2, dtime.max).timestamp() * 1000))

    def refresh(self):
        """保存済みのデータで一覧を作り直す。本文は、未取得の表示行の分だけサーバーから取る"""
        rng = self.display_range_ms()
        if not rng:
            return
        ms1, ms2 = rng
        flt = self.v_filter.get()
        ids = self.store.query(ms1, ms2, include_hidden=self.v_hidden.get(),
                               status=None if flt == "すべて" else flt)
        missing = {i: self.store.items[i] for i in ids if i not in self.posts}
        if not (missing and self.provider):
            self.render(ids)
            return
        prov = self.provider

        def done(res, err):
            if err:
                self.render(ids)
                self.handle_error("本文の取得失敗", err)
                return
            self.posts.update(res)
            self.render(ids)
        self.run_bg(lambda: prov.fetch_posts(missing), done)

    def render(self, ids: list[str]):
        self.close_editor()
        sel = list(self.tree.selection())
        self.tree.delete(*self.tree.get_children())
        ids = self.sorted_ids([i for i in ids if i in self.store.items])
        for pid in ids:
            it = self.store.items[pid]
            v = self.posts.get(pid)
            created = datetime.fromtimestamp(it["create_at"] / 1000).strftime("%Y-%m-%d %H:%M")
            self.tree.insert("", "end", iid=pid, tags=("hidden",) if it["hidden"] else (),
                             values=(created, v.channel if v else "", v.sender if v else "",
                                     it.get("priority", ""), it["status"], it["memo"],
                                     self.body(pid).replace("\n", " ")[:150]))
        self.shown = ids
        self.lf_list.config(text=f"保存済みの一覧（このPCに暗号化して保存：全{len(self.store.items)}件"
                                 f" / 表示 {len(ids)}件）")
        keep = [s for s in sel if self.tree.exists(s)]
        if keep:
            self.tree.selection_set(keep)

    def body(self, pid: str) -> str:
        if pid not in self.posts:
            return NO_LOGIN
        v = self.posts[pid]
        return v.message if v else NOT_FOUND

    def on_select(self, _=None):
        sel = self.tree.selection()
        self.txt.delete("1.0", "end")
        if len(sel) == 1:
            pid = sel[0]
            v = self.posts.get(pid)
            head = f"[{v.channel}] {v.sender}\n\n" if v else ""
            self.txt.insert("end", head + self.body(pid))
        elif sel:
            self.txt.insert("end", f"{len(sel)} 件を選択中")

    # ---- ダブルクリック: 編集 or 投稿を開く ----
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
        v = self.posts.get(pid)
        if col == "created":
            return it["create_at"]
        if col == "channel":
            return v.channel if v else ""
        if col == "sender":
            return v.sender if v else ""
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

    # ---- 投稿を開く ----
    def open_link(self, pid: str):
        if not pid:
            return
        if not self.provider:
            messagebox.showinfo("投稿を開く", "ログインしてください", parent=self.root)
            return
        item = self.store.items[pid]
        try:
            url = None
            if self.store.settings.get("open_with") == "desktop":
                url = self.provider.app_link(pid, item)
            if url is None:
                webbrowser.open(self.provider.permalink(pid, item))
                return
        except ApiError as e:
            self.handle_error("投稿を開く", e)
            return
        try:
            if sys.platform == "win32":
                os.startfile(url)  # noqa: S606
            else:
                webbrowser.open(url)
        except OSError:
            messagebox.showerror(
                "デスクトップアプリで開く",
                "デスクトップアプリを起動できませんでした。\n"
                "インストールされているか確認するか、設定でブラウザに切り替えてください。",
                parent=self.root)

    # ---- 無操作タイムアウト ----
    def touch(self, _=None):
        self.last_active = time.monotonic()

    def check_idle(self):
        mins = self.store.settings["idle_minutes"]
        if (not self.locked and mins > 0
                and time.monotonic() - self.last_active >= mins * 60):
            self.idle_timeout()
        self.root.after(30_000, self.check_idle)

    def idle_timeout(self, force_lock: bool = False):
        lock = force_lock or self.store.settings["idle_action"] == "lock"
        if not lock and not self.provider:
            return                    # ログアウト済みなら何もしない
        if self.provider:
            self.provider.logout()
            self.provider = None
        self.after_logout("無操作のためログアウトしました")
        if not lock:
            return
        self.locked = True
        self.root.withdraw()
        if not ask_unlock(self.root, self.store, "ロック中"):
            self.root.destroy()
            return
        self.locked = False
        self.touch()
        self.build_login_fields()          # 初期化された場合に備えて作り直す
        self.update_title()
        self.update_sync_label()
        self.root.deiconify()
        self.v_msg.set("ロックを解除しました。ログインすると本文を表示します")
        self.refresh()

    # ---- メニュー ----
    def open_settings(self):
        res = SettingsDialog(self.root, self.store.settings).show()
        if res:
            self.store.settings.update(res)
            self.store.save()
            self.touch()

    def make_recovery_code(self):
        if self.store.has_recovery and not messagebox.askyesno(
                "バックアップコードの作り直し",
                "新しいコードを作ると、今のバックアップコードは使えなくなります。続けますか？",
                parent=self.root):
            return
        RecoveryCodeDialog(self.root, self.store.create_recovery_code()).show()

    def delete_recovery_code(self):
        if not self.store.has_recovery:
            messagebox.showinfo("バックアップコード", "バックアップコードは作られていません", parent=self.root)
            return
        if messagebox.askyesno(
                "バックアップコードの削除",
                "削除すると、パスワードを忘れたときは初期化するしかなくなります。削除しますか？",
                parent=self.root):
            self.store.remove_recovery_code()
            messagebox.showinfo("バックアップコード", "削除しました", parent=self.root)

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
                it, v = self.store.items[pid], self.posts.get(pid)
                w.writerow([pid,
                            datetime.fromtimestamp(it["create_at"] / 1000).strftime("%Y-%m-%d %H:%M"),
                            v.channel if v else "", v.sender if v else "",
                            it.get("priority", ""), it["status"], it["memo"], self.body(pid)])
        messagebox.showinfo("CSV書き出し", f"{len(self.shown)} 件を書き出しました", parent=self.root)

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
        rows = [("作成者", AUTHOR), ("ライセンス", LICENSE), ("GitHub", GITHUB_URL),
                ("対応する接続先", "、".join(c.display_name for c in PROVIDERS.values()))]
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
        txt = tk.Text(win, width=80, height=24, wrap="word")
        txt.pack(padx=8, pady=8)
        txt.insert("end", f"""■ 保存場所
  データフォルダ : {APP_DIR}
  データファイル : {DATA_FILE}
  サーバー証明書 : {CA_BUNDLE}{"" if CA_BUNDLE.exists() else "（未配置）"}

■ 保存している内容（接続先アカウントごとに分けて保存）
  ・接続先の種類、アカウント名、接続先URLとユーザー名
  ・投稿ID、チーム、チャンネル、投稿日時
  ・優先度、ステータス、メモ、非表示フラグ、変更履歴
  ・アプリの設定
  ※ 投稿の本文・送信者名・チャンネル名は保存しません（表示のたびにサーバーから取得し、メモリにだけ置きます）
  ※ 接続先のパスワードとセッション情報は保存しません

■ 暗号化の方式（エンベロープ暗号化）
  ・データはランダムな「データ用の鍵」（256ビット）で、AES-256-GCM により暗号化します（改ざんの検知を含む）
  ・データ用の鍵は、アプリ用パスワードから作った鍵で包んで保存します
    バックアップコードを作った場合は、コードから作った鍵でも包んで保存します
  ・パスワードやコードから鍵を作るときは、ランダムなソルト（16バイト）と scrypt（N={SCRYPT_N}, r={SCRYPT_R}, p={SCRYPT_P}）を使います
  ・鍵はメモリにだけ置き、アプリの終了時に破棄します
  ・管理者を含め、アプリ用パスワードもバックアップコードも知らない人は復号できません
  ・バックアップコード: {"作成済み" if self.store.has_recovery else "未作成（「ファイル」メニューで作れます）"}

■ パスワードを忘れた場合
  ロック解除の画面の「パスワードを忘れた場合」から操作します。
  ・バックアップコードがある場合: コードを入力すると、データを残したまま新しいパスワードを設定できます
  ・ない場合: 初期化します。今のデータファイルは削除せず「.日時.old」という名前で残します
    失われるのは優先度・ステータス・メモだけで、投稿はサーバーから取得し直せます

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

    def on_close(self):
        if self.provider:
            self.provider.logout()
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
