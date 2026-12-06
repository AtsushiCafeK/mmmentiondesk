"""アプリ用パスワードの入力ダイアログ"""
import tkinter as tk
from tkinter import ttk

from ..config import MIN_PASSWORD_LEN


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
