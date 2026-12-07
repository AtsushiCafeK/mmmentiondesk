"""アプリ用パスワードの入力ダイアログ"""
import tkinter as tk
from tkinter import ttk

from ..config import IDLE_ACTIONS, MIN_PASSWORD_LEN, OPEN_WITH


class PasswordDialog(tk.Toplevel):
    def __init__(self, parent, title: str, message: str, confirm: bool = False):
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

        self.bind("<Return>", lambda e: self._ok())
        self.bind("<Escape>", lambda e: self.destroy())
        e1.focus_set()
        self.grab_set()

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
