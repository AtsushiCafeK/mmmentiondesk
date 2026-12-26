"""ダイアログ（パスワード、バックアップコード、初期化の確認、設定）"""
import tkinter as tk
from tkinter import ttk

from ..config import IDLE_ACTIONS, MIN_PASSWORD_LEN, OPEN_WITH


FORGOT = "\x00forgot"  # 「パスワードを忘れた」を押したときの戻り値


def _place(win: tk.Toplevel, parent):
    win.resizable(False, False)
    if parent.winfo_viewable():
        win.transient(parent)


class PasswordDialog(tk.Toplevel):
    def __init__(self, parent, title: str, message: str, confirm: bool = False,
                 forgot: bool = False):
        super().__init__(parent)
        self.title(title)
        self.resizable(False, False)
        if parent.winfo_viewable():
            self.transient(parent)
        self.result: str | None = None
        self.confirm = confirm

        f = ttk.Frame(self, padding=12)
        f.pack()
        ttk.Label(f, text=message, wraplength=340, justify="left").grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 8))
        self.v1, self.v2, self.v_err = tk.StringVar(), tk.StringVar(), tk.StringVar()
        ttk.Label(f, text="パスワード").grid(row=1, column=0, sticky="e", padx=(0, 4))
        e1 = ttk.Entry(f, textvariable=self.v1, show="*", width=32)
        e1.grid(row=1, column=1, pady=2)
        if confirm:
            ttk.Label(f, text="確認用").grid(row=2, column=0, sticky="e", padx=(0, 4))
            ttk.Entry(f, textvariable=self.v2, show="*", width=32).grid(row=2, column=1, pady=2)
        ttk.Label(f, textvariable=self.v_err, foreground="red").grid(
            row=3, column=0, columnspan=2, sticky="w")
        b = ttk.Frame(f)
        b.grid(row=4, column=0, columnspan=2, pady=(8, 0))
        ttk.Button(b, text="OK", command=self._ok).pack(side="left", padx=4)
        ttk.Button(b, text="キャンセル", command=self.destroy).pack(side="left")
        if forgot:
            lk = ttk.Label(f, text="パスワードを忘れた場合", foreground="blue", cursor="hand2")
            lk.grid(row=5, column=0, columnspan=2, pady=(8, 0))
            lk.bind("<Button-1>", lambda e: self._forgot())

        self.bind("<Return>", lambda e: self._ok())
        self.bind("<Escape>", lambda e: self.destroy())
        e1.focus_set()
        self.grab_set()

    def _forgot(self):
        self.result = FORGOT
        self.destroy()

    def _ok(self):
        pw = self.v1.get()
        if self.confirm:
            if len(pw) < MIN_PASSWORD_LEN:
                self.v_err.set(f"{MIN_PASSWORD_LEN}文字以上にしてください")
                return
            if pw != self.v2.get():
                self.v_err.set("確認用と一致しません")
                return
        self.result = pw
        self.destroy()

    def show(self) -> str | None:
        self.wait_window()
        return self.result


class ChoiceDialog(tk.Toplevel):
    """メッセージと選択ボタン。押したボタンのキーを返す（閉じたら None）"""

    def __init__(self, parent, title: str, message: str, choices: list[tuple[str, str]]):
        super().__init__(parent)
        self.title(title)
        _place(self, parent)
        self.result: str | None = None
        f = ttk.Frame(self, padding=14)
        f.pack()
        ttk.Label(f, text=message, wraplength=380, justify="left").pack(anchor="w", pady=(0, 10))
        b = ttk.Frame(f)
        b.pack()
        for key, label in choices:
            ttk.Button(b, text=label, command=lambda k=key: self._pick(k)).pack(side="left", padx=4)
        self.bind("<Escape>", lambda e: self.destroy())
        self.grab_set()

    def _pick(self, key: str):
        self.result = key
        self.destroy()

    def show(self) -> str | None:
        self.wait_window()
        return self.result


class TextInputDialog(tk.Toplevel):
    """1行の入力。expect を指定すると、その文字列と一致したときだけ OK になる"""

    def __init__(self, parent, title: str, message: str, label: str,
                 expect: str | None = None, width: int = 36):
        super().__init__(parent)
        self.title(title)
        _place(self, parent)
        self.result: str | None = None
        self.expect = expect
        f = ttk.Frame(self, padding=14)
        f.pack()
        ttk.Label(f, text=message, wraplength=380, justify="left").grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 8))
        ttk.Label(f, text=label).grid(row=1, column=0, sticky="e", padx=(0, 4))
        self.v = tk.StringVar()
        e = ttk.Entry(f, textvariable=self.v, width=width)
        e.grid(row=1, column=1)
        self.v_err = tk.StringVar()
        ttk.Label(f, textvariable=self.v_err, foreground="red").grid(
            row=2, column=0, columnspan=2, sticky="w")
        b = ttk.Frame(f)
        b.grid(row=3, column=0, columnspan=2, pady=(8, 0))
        ttk.Button(b, text="OK", command=self._ok).pack(side="left", padx=4)
        ttk.Button(b, text="キャンセル", command=self.destroy).pack(side="left")
        self.bind("<Return>", lambda e: self._ok())
        self.bind("<Escape>", lambda e: self.destroy())
        e.focus_set()
        self.grab_set()

    def _ok(self):
        val = self.v.get().strip()
        if self.expect is not None and val != self.expect:
            self.v_err.set(f"「{self.expect}」と入力してください")
            return
        if not val:
            return
        self.result = val
        self.destroy()

    def show(self) -> str | None:
        self.wait_window()
        return self.result


class RecoveryCodeDialog(tk.Toplevel):
    """バックアップコードを1回だけ表示する。「控えました」に印を付けるまで閉じられない"""

    def __init__(self, parent, code: str):
        super().__init__(parent)
        self.title("バックアップコード")
        _place(self, parent)
        f = ttk.Frame(self, padding=16)
        f.pack()
        ttk.Label(f, wraplength=420, justify="left", text=(
            "アプリ用パスワードを忘れたときに、このコードでデータを開いて新しいパスワードを設定できます。\n"
            "このコードが表示されるのは今回だけです。紙に書くか、パスワード管理ソフトに保存してください。\n"
            "このPCの中には保存しないでください（PCごと持ち出されると意味がなくなります）。")
        ).pack(anchor="w")
        v = tk.StringVar(value=code)
        ent = ttk.Entry(f, textvariable=v, width=34, font=("Consolas", 14), justify="center",
                        state="readonly")
        ent.pack(pady=12)
        ttk.Button(f, text="クリップボードにコピー", command=lambda: self._copy(code)).pack()
        self.v_ok = tk.BooleanVar()
        ttk.Checkbutton(f, text="コードを安全な場所に控えました", variable=self.v_ok,
                        command=self._toggle).pack(pady=(12, 4))
        self.btn = ttk.Button(f, text="閉じる", command=self._close, state="disabled")
        self.btn.pack()
        self.protocol("WM_DELETE_WINDOW", lambda: None)  # 控えるまで閉じさせない
        self.grab_set()

    def _copy(self, code: str):
        self.clipboard_clear()
        self.clipboard_append(code)
        # 控えたら自動で消す（60秒後）
        self.after(60_000, lambda: self.clipboard_clear() if self.winfo_exists() else None)

    def _toggle(self):
        self.btn.config(state="normal" if self.v_ok.get() else "disabled")

    def _close(self):
        try:
            self.clipboard_clear()  # 貼り付け先に残らないよう、閉じるときにも消す
        except tk.TclError:
            pass
        self.destroy()

    def show(self) -> None:
        self.wait_window()


class SettingsDialog(tk.Toplevel):
    """設定画面。OKなら result に新しい設定(dict)が入る"""

    def __init__(self, parent, settings: dict):
        super().__init__(parent)
        self.title("設定")
        self.resizable(False, False)
        self.transient(parent)
        self.result: dict | None = None

        f = ttk.Frame(self, padding=12)
        f.pack()
        ttk.Label(f, text="無操作時の自動処理", font=("", 10, "bold")).grid(
            row=0, column=0, columnspan=3, sticky="w", pady=(0, 6))

        ttk.Label(f, text="タイムアウト").grid(row=1, column=0, sticky="e", padx=(0, 6))
        self.v_min = tk.StringVar(value=str(settings["idle_minutes"]))
        ttk.Spinbox(f, from_=0, to=480, increment=5, width=6,
                    textvariable=self.v_min).grid(row=1, column=1, sticky="w")
        ttk.Label(f, text="分（0 = 無効、最大480分）").grid(row=1, column=2, sticky="w", padx=(4, 0))

        ttk.Label(f, text="処理").grid(row=2, column=0, sticky="ne", padx=(0, 6), pady=(6, 0))
        self.v_act = tk.StringVar(value=settings["idle_action"])
        rb = ttk.Frame(f)
        rb.grid(row=2, column=1, columnspan=2, sticky="w", pady=(6, 0))
        for key, label in IDLE_ACTIONS.items():
            ttk.Radiobutton(rb, text=label, value=key, variable=self.v_act).pack(anchor="w")

        ttk.Label(f, foreground="gray", wraplength=360, justify="left", text=(
            "「ログアウトしてロック」では、本文の表示を消し、アプリ用パスワードの再入力を求めます。\n"
            "Mattermost側のセッション期限は、この設定とは別にサーバーの設定に従います。")
        ).grid(row=3, column=0, columnspan=3, sticky="w", pady=(10, 0))

        ttk.Separator(f).grid(row=4, column=0, columnspan=3, sticky="ew", pady=10)
        ttk.Label(f, text="投稿を開くアプリ", font=("", 10, "bold")).grid(
            row=5, column=0, columnspan=3, sticky="w", pady=(0, 6))
        self.v_open = tk.StringVar(value=settings.get("open_with", "browser"))
        ob = ttk.Frame(f)
        ob.grid(row=6, column=0, columnspan=3, sticky="w", padx=(12, 0))
        for key, label in OPEN_WITH.items():
            ttk.Radiobutton(ob, text=label, value=key, variable=self.v_open).pack(anchor="w")
        ttk.Label(f, foreground="gray", wraplength=360, justify="left", text=(
            "デスクトップアプリを選ぶ場合は、同じサーバーをデスクトップアプリに登録しておいてください。")
        ).grid(row=7, column=0, columnspan=3, sticky="w", pady=(6, 0))

        self.v_err = tk.StringVar()
        ttk.Label(f, textvariable=self.v_err, foreground="red").grid(
            row=8, column=0, columnspan=3, sticky="w")
        b = ttk.Frame(f)
        b.grid(row=9, column=0, columnspan=3, pady=(8, 0))
        ttk.Button(b, text="OK", command=self._ok).pack(side="left", padx=4)
        ttk.Button(b, text="キャンセル", command=self.destroy).pack(side="left")
        self.bind("<Escape>", lambda e: self.destroy())
        self.grab_set()

    def _ok(self):
        try:
            m = int(self.v_min.get())
            if not 0 <= m <= 480:
                raise ValueError
        except ValueError:
            self.v_err.set("0〜480の整数で入力してください")
            return
        self.result = {"idle_minutes": m, "idle_action": self.v_act.get(),
                       "open_with": self.v_open.get()}
        self.destroy()

    def show(self) -> dict | None:
        self.wait_window()
        return self.result
