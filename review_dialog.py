"""A model cannot approve its own action: only these UI controls resolve review."""

import tkinter as tk
from tkinter import ttk

from theme import BG, PANEL, TEXT, MUTED, ACCENT, BORDER


class ReviewPanel(tk.Frame):
    def __init__(self, parent, request, resolve):
        super().__init__(parent, bg=BG, padx=4, pady=4)
        self.resolve = resolve
        self.resolved = False
        self.question = request.get("question", False)
        self.heading = tk.Label(self, text=request["title"], bg=BG, fg=TEXT,
                                font=("Segoe UI", 10, "bold"), anchor="w", justify="left")
        self.heading.pack(fill="x", pady=(0, 6))
        controls = tk.Frame(self, bg=BG)
        controls.pack(side="bottom", fill="x", pady=(6, 0))
        self.deny_button = tk.Button(controls, text="Cancel" if self.question else "Deny",
                                    command=lambda: self.finish(None), bg=PANEL, fg=TEXT,
                                    relief="flat", padx=12, pady=5)
        self.deny_button.pack(side="right")
        self.allow_button = tk.Button(controls, text="Continue" if self.question else "Allow once",
                                     command=self.accept, bg=ACCENT, fg="white", relief="flat", padx=12, pady=5)
        self.allow_button.pack(side="right", padx=8)
        self.feedback = tk.Label(self, bg=BG, fg=MUTED, text="Waiting for your decision.",
                                 font=("Segoe UI", 8), anchor="w", justify="left")
        self.feedback.pack(side="bottom", fill="x")
        self.answer = None
        if self.question:
            self.answer = tk.Text(self, height=2, width=1, wrap="word", bg=PANEL, fg=TEXT,
                                  font=("Segoe UI", 10), relief="solid", bd=1, padx=5, pady=4)
            self.answer.pack(side="bottom", fill="x", pady=6)
        body = tk.Frame(self, bg=BORDER)
        body.pack(fill="both", expand=True)
        self.preview = tk.Text(body, wrap="word", bg=PANEL, fg=TEXT,
                               font=("Segoe UI", 10) if self.question else ("Consolas", 9),
                               relief="flat", padx=6, pady=6, width=1, height=2)
        scroll = ttk.Scrollbar(body, command=self.preview.yview)
        scroll.pack(side="right", fill="y")
        self.preview.pack(fill="both", expand=True)
        self.preview.configure(yscrollcommand=scroll.set)
        self.preview.insert("1.0", request["detail"])
        self.preview.configure(state="disabled")
        self.bind("<Configure>", self.resize_labels)
        # Enter never accidentally grants permission to execute a command.
        (self.answer if self.question else self.deny_button).focus_set()

    def resize_labels(self, event):
        width = max(100, event.width - 8)
        self.heading.configure(wraplength=width)
        self.feedback.configure(wraplength=width)

    def accept(self):
        decision = self.answer.get("1.0", "end-1c").strip() if self.question else True
        if not decision:
            self.feedback.configure(text="Enter your answer to continue, or cancel.")
            return
        self.finish(decision)

    def finish(self, decision):
        if self.resolved:
            return
        self.resolved = True
        self.destroy()
        self.resolve(decision)
