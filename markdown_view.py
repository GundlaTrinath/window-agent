"""Markdown displayed as selectable Tk text, without executing HTML."""

import tkinter as tk
from tkinter import font as tkfont
import math
import re
from markdown_it import MarkdownIt

from web_tools import valid_web_url
from theme import TEXT, MUTED, ACCENT, SELECTION, CODE_BG, CODE_HEADER


PARSER = MarkdownIt("commonmark", {"html": False}).enable(["table", "strikethrough"])


def markdown_spans(markdown):
    spans = []
    styles = []
    lists = []

    def add(text, extra=(), url=None):
        if text:
            tags = tuple(styles) + tuple(extra)
            if "bold" in tags and "italic" in tags:
                tags += ("bold_italic",)
            spans.append((text, tags, url))

    def inline(tokens):
        link = None
        for token in tokens:
            if token.type in {"strong_open", "em_open", "s_open"}:
                styles.append({"strong_open": "bold", "em_open": "italic", "s_open": "strike"}[token.type])
            elif token.type in {"strong_close", "em_close", "s_close"}:
                styles.pop()
            elif token.type == "link_open":
                target = token.attrGet("href")
                link = target if valid_web_url(target) else None
            elif token.type == "link_close":
                link = None
            elif token.type in {"softbreak", "hardbreak"}:
                add("\n")
            elif token.type == "code_inline":
                add(token.content, ("code",), link)
            elif token.type == "image":
                add(token.content or "[image]")
            else:
                add(token.content, (), link)

    for token in PARSER.parse(markdown):
        kind = token.type
        if kind == "inline":
            inline(token.children or [])
        elif kind == "heading_open":
            styles.append("h" + str(min(int(token.tag[1:]), 3)))
        elif kind == "heading_close":
            styles.pop()
            add("\n\n")
        elif kind in {"bullet_list_open", "ordered_list_open"}:
            lists.append(int(token.attrGet("start") or 1) if kind == "ordered_list_open" else None)
        elif kind in {"bullet_list_close", "ordered_list_close"}:
            lists.pop()
            if not lists:
                add("\n")
        elif kind == "list_item_open":
            if spans and not spans[-1][0].endswith("\n"):
                add("\n")
            number = lists[-1]
            add("  " * (len(lists) - 1) + ("• " if number is None else f"{number}. "))
            if number is not None:
                lists[-1] += 1
        elif kind == "paragraph_close":
            add("\n" if lists else "\n\n")
        elif kind in {"fence", "code_block"}:
            add(token.content.rstrip("\n") + "\n", ("code_block",))
            add("\n")
        elif kind == "blockquote_open":
            styles.append("quote")
            add("▏ ")
        elif kind == "blockquote_close":
            styles.pop()
        elif kind == "hr":
            add("────────────────────\n", ("quote",))
        elif kind == "table_open":
            styles.append("code")
        elif kind == "table_close":
            styles.pop()
            add("\n")
        elif kind == "th_open":
            styles.append("bold")
        elif kind == "th_close":
            styles.pop()
            add("  |  ")
        elif kind == "td_close":
            add("  |  ")
        elif kind == "tr_close":
            add("\n")
    return spans


def speech_text(markdown):
    text = "".join(text for text, tags, _ in markdown_spans(markdown)
                   if "code_block" not in tags)
    text = re.sub(r"\[\d+(?:\s*[,;\-]\s*\d+)*\]", "", text)
    text = re.sub(r"https?://[^\s]+", "", text)
    text = re.sub(r"(?m)^\s*(?:[•▏]\s*|\d+[.)]\s+)", "", text)
    text = re.sub(r"\s+([,.!?;:])", r"\1", text)
    return " ".join(text.split())


class MarkdownView(tk.Text):
    def __init__(self, parent, open_link, background, **kwargs):
        super().__init__(parent, bg=background, fg=TEXT, relief="flat", bd=0,
                         highlightthickness=0, wrap="word", height=1, width=1,
                         font=("Segoe UI", 11), cursor="xterm", padx=0, pady=0,
                         selectbackground=SELECTION, **kwargs)
        self.open_link = open_link
        self.link_tags = []
        self.resize_id = None
        self.fit_width = None
        self.source = ""
        self.code_toolbars = []
        self.copy_buttons = []
        self.copy_timers = []
        self.line_height = tkfont.Font(font=self.cget("font")).metrics("linespace")
        for name, options in {
            "bold": {"font": ("Segoe UI", 11, "bold")},
            "italic": {"font": ("Segoe UI", 11, "italic")},
            "bold_italic": {"font": ("Segoe UI", 11, "bold italic")},
            "strike": {"overstrike": True},
            "h1": {"font": ("Segoe UI", 17, "bold")},
            "h2": {"font": ("Segoe UI", 15, "bold")},
            "h3": {"font": ("Segoe UI", 12, "bold")},
            "code": {"font": ("Consolas", 10), "foreground": ACCENT},
            "code_block": {"font": ("Consolas", 10), "background": CODE_BG, "spacing1": 0, "spacing3": 1},
            "quote": {"foreground": MUTED},
        }.items():
            self.tag_configure(name, **options)
        self.bind("<Configure>", self.on_resize)
        self.configure(state="disabled")

    def set_markdown(self, text, literal=False):
        self.source = text
        self.clear_code_controls()
        self.configure(state="normal")
        self.delete("1.0", "end")
        for tag in self.link_tags:
            self.tag_delete(tag)
        self.link_tags.clear()
        spans = [(text, (), None)] if literal else markdown_spans(text)
        code_blocks = iter(token for token in PARSER.parse(text) if token.type in {"fence", "code_block"})
        for content, tags, url in spans:
            if "code_block" in tags:
                token = next(code_blocks)
                self.insert_code_toolbar(token.info.split()[0] if token.info else "code", token.content)
            if url:
                tag = f"url_{len(self.link_tags)}"
                self.link_tags.append(tag)
                self.tag_configure(tag, foreground=ACCENT, underline=True)
                self.tag_bind(tag, "<Button-1>", lambda event, target=url: self.open_link(target))
                self.tag_bind(tag, "<Enter>", lambda event: self.configure(cursor="hand2"))
                self.tag_bind(tag, "<Leave>", lambda event: self.configure(cursor="xterm"))
                tags += (tag,)
            self.insert("end", content, tags)
        # Extra paragraph newlines should not leave a large blank bubble.
        while self.get("1.0", "end-1c").endswith("\n"):
            self.delete("end-2c", "end-1c")
        self.configure(state="disabled")
        self.schedule_fit()

    def insert_code_toolbar(self, language, code):
        toolbar = tk.Frame(self, bg=CODE_HEADER, height=28, width=max(100, self.winfo_width()))
        toolbar.pack_propagate(False)
        tk.Label(toolbar, text=language.upper(), bg=CODE_HEADER, fg=MUTED,
                 font=("Segoe UI", 8), padx=7).pack(side="left")
        button = tk.Button(toolbar, text="⧉ Copy", bg=CODE_HEADER, fg=ACCENT,
                           activebackground=SELECTION, activeforeground=TEXT,
                           font=("Segoe UI Symbol", 9), relief="flat", bd=0,
                           padx=7, pady=3, cursor="hand2", takefocus=True)
        button.configure(command=lambda: self.copy_code(code, button))
        button.pack(side="right")
        self.code_toolbars.append(toolbar)
        self.copy_buttons.append(button)
        self.window_create("end", window=toolbar, stretch=True)
        self.insert("end", "\n")

    def copy_code(self, code, button):
        self.clipboard_clear()
        self.clipboard_append(code)
        button.configure(text="✓ Copied")
        timer = self.after(1300, lambda: button.configure(text="⧉ Copy") if button.winfo_exists() else None)
        self.copy_timers.append(timer)

    def clear_code_controls(self):
        for timer in self.copy_timers:
            self.after_cancel(timer)
        self.copy_timers.clear()
        for toolbar in self.code_toolbars:
            toolbar.destroy()
        self.code_toolbars.clear()
        self.copy_buttons.clear()

    def schedule_fit(self):
        if self.resize_id is None:
            self.resize_id = self.after_idle(self.fit)

    def on_resize(self, event):
        if event.width != self.fit_width:
            self.schedule_fit()

    def fit(self):
        self.resize_id = None
        self.fit_width = self.winfo_width()
        for toolbar in self.code_toolbars:
            toolbar.configure(width=max(1, self.fit_width))
        # Tk otherwise estimates offscreen line heights until its next redraw.
        # Force measurement of all wrapped lines, fonts and embedded toolbars.
        count = self.count("1.0", "end", "update", "ypixels")
        pixels = count[0] if isinstance(count, tuple) else count
        height = max(1, math.ceil((pixels or 0) / self.line_height))
        if int(self.cget("height")) != height:
            self.configure(height=height)
        self.yview_moveto(0)

    def destroy(self):
        self.clear_code_controls()
        if self.resize_id is not None:
            self.after_cancel(self.resize_id)
            self.resize_id = None
        super().destroy()
