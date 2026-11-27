"""A Tkinter chat interface with a native Windows global keyboard shortcut."""

import ctypes
from ctypes import wintypes
import queue
import sys
import tempfile
import threading
import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk
import webbrowser

from PIL import ImageGrab

from agent import AgentError, Cancelled, Settings, VisionAgent, check_cancelled
from web_tools import valid_web_url
from markdown_view import MarkdownView, speech_text
from voice import Microphone, SpeechOutput, transcribe
from review_dialog import ReviewPanel
from theme import BG, PANEL, INPUT, TEXT, MUTED, ACCENT, BORDER, USER_BG, SELECTION


def capture_screen():
    """Return PNG bytes; automatically delete the temporary file before returning."""
    with tempfile.TemporaryFile(mode="w+b", prefix="window-agent-", suffix=".png") as temporary:
        with ImageGrab.grab(all_screens=True) as screenshot:
            screenshot.save(temporary, format="PNG")
        temporary.seek(0)
        return temporary.read()


class GlobalHotkey(threading.Thread):
    """Keep Windows messages off Tk's event loop; send events through a queue."""

    def __init__(self, events):
        super().__init__(daemon=True)
        self.events = events
        self.stop_event = threading.Event()

    def run(self):
        if sys.platform != "win32":
            self.events.put(("error", "Global shortcut requires Windows."))
            return

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
        user32.RegisterHotKey.restype = wintypes.BOOL
        user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.UnregisterHotKey.restype = wintypes.BOOL
        user32.PeekMessageW.argtypes = [
            ctypes.POINTER(wintypes.MSG), wintypes.HWND,
            wintypes.UINT, wintypes.UINT, wintypes.UINT,
        ]
        user32.PeekMessageW.restype = wintypes.BOOL
        # MOD_CONTROL | MOD_SHIFT | MOD_NOREPEAT; VK_SPACE.
        if not user32.RegisterHotKey(None, 1, 0x0002 | 0x0004 | 0x4000, 0x20):
            code = ctypes.get_last_error()
            self.events.put(("error", f"Shortcut unavailable (Windows error {code}). It may be in use."))
            return

        self.events.put(("ready", "Ctrl+Shift+Space · show / hide"))
        try:
            message = wintypes.MSG()
            while not self.stop_event.is_set():
                while user32.PeekMessageW(ctypes.byref(message), None, 0x0312, 0x0312, 1):
                    self.events.put(("toggle", None))
                self.stop_event.wait(0.03)
        finally:
            user32.UnregisterHotKey(None, 1)


class ChatApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Window Agent")
        self.configure(bg=BG)
        self.geometry("380x520")
        self.minsize(360, 440)
        self.attributes("-topmost", True)
        self.update_idletasks()
        x = max(0, (self.winfo_screenwidth() - 380) // 2)
        y = max(0, (self.winfo_screenheight() - 520) // 2)
        self.geometry(f"+{x}+{y}")

        self.events = queue.Queue()
        self.review_panel = None
        self.hidden = False
        self.hotkey_ready = False
        self.message_views = []
        self.reply_view = None
        self.stream_text = ""
        self.stream_after_id = None
        self.voice_active = False
        self.voice_id = 0
        self.voice_seq = 0
        self.microphone = None
        self.transcribe_cancel = threading.Event()
        self.speaker = SpeechOutput()
        self.capture_in_progress = False
        self.capture_after_id = None
        self.current_sources = []
        self.history = []
        self.request_in_progress = False
        self.run_id = 0
        self.cancel_event = threading.Event()
        self.pending_task = ""
        self.agent_status = tk.StringVar(value="Ready")
        self.closed = False
        self.shortcut_text = tk.StringVar(value="Registering keyboard shortcut…")
        self.default_font = tkfont.nametofont("TkDefaultFont")
        self.default_font.configure(family="Segoe UI", size=10)
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure("Vertical.TScrollbar", background=BORDER, troughcolor=BG,
                        bordercolor=BG, arrowcolor=MUTED, lightcolor=BORDER,
                        darkcolor=BORDER, arrowsize=10, gripcount=0)

        self.build_header()
        self.build_composer()
        self.build_conversation()

        self.protocol("WM_DELETE_WINDOW", self.hide)
        self.bind("<Escape>", lambda event: self.hide())
        self.hotkey = GlobalHotkey(self.events)
        self.hotkey.start()
        self.after(50, self.process_events)
        self.after(150, self.entry.focus_set)

    def label(self, parent, text, size=10, color=TEXT, bold=False, **kwargs):
        return tk.Label(
            parent, text=text, bg=parent.cget("bg"), fg=color,
            font=("Segoe UI", size, "bold" if bold else "normal"), **kwargs,
        )

    def button(self, parent, text, command, primary=False):
        normal = ACCENT if primary else PANEL
        hover = "#245541" if primary else "#EAF0E7"
        button = tk.Button(
            parent, text=text, command=command, bg=normal,
            fg="#FFFFFF" if primary else TEXT, activebackground=hover,
            activeforeground="#FFFFFF" if primary else TEXT,
            relief="flat", bd=0, padx=8, pady=5, cursor="hand2",
            font=("Segoe UI", 9, "bold" if primary else "normal"),
            highlightthickness=1, highlightbackground=BORDER,
            highlightcolor=ACCENT,
        )
        button.bind("<Enter>", lambda event: button.configure(bg=hover))
        button.bind("<Leave>", lambda event: button.configure(bg=normal))
        return button

    def build_header(self):
        header = tk.Frame(self, bg=PANEL, padx=12, pady=8)
        header.pack(fill="x")
        badge = tk.Frame(header, bg=USER_BG, width=28, height=28)
        badge.pack(side="left", padx=(0, 8))
        badge.pack_propagate(False)
        self.label(badge, "W", size=13, color=ACCENT, bold=True).pack(expand=True)
        titles = tk.Frame(header, bg=PANEL)
        titles.pack(side="left")
        self.label(titles, "Window Agent", size=12, bold=True).pack(anchor="w")
        self.new_chat_button = self.button(header, "New chat", self.reset_chat)
        self.new_chat_button.pack(side="right")
        self.voice_button = self.button(header, "Voice", self.toggle_voice)
        self.voice_button.pack(side="right", padx=(0, 6))
        tk.Frame(self, bg=BORDER, height=1).pack(fill="x")

    def build_composer(self):
        bottom = tk.Frame(self, bg=BG, padx=10, pady=6)
        bottom.pack(side="bottom", fill="x")
        footer = tk.Frame(bottom, bg=BG)
        footer.pack(side="bottom", fill="x", pady=(4, 0))
        self.shortcut_label = tk.Label(
            footer, textvariable=self.shortcut_text, bg=BG, fg=MUTED,
            font=("Segoe UI", 8), anchor="w", wraplength=270, justify="left",
        )
        self.shortcut_label.pack(side="left", fill="x", expand=True)
        self.button(footer, "Quit", self.close).pack(side="right")

        status_row = tk.Frame(bottom, bg=BG)
        status_row.pack(fill="x", pady=(0, 3))
        tk.Label(status_row, textvariable=self.agent_status, bg=BG, fg=MUTED,
                 font=("Segoe UI", 8), anchor="w").pack(side="left", fill="x", expand=True)
        composer = tk.Frame(bottom, bg=INPUT, highlightbackground=BORDER, highlightthickness=1)
        composer.pack(fill="x")
        self.send_button = self.button(composer, "Send ↑", self.send_or_stop, primary=True)
        self.send_button.pack(side="right", padx=(0, 8), pady=6)
        self.entry = tk.Text(
            composer, height=2, wrap="word", bg=INPUT, fg=TEXT,
            insertbackground=ACCENT, selectbackground=SELECTION,
            relief="flat", bd=0, highlightthickness=0, font=("Segoe UI", 10), padx=8, pady=6,
            undo=True, width=1,
        )
        self.entry.pack(side="left", fill="both", expand=True)
        self.entry.bind("<Return>", self.on_enter)
        self.entry.bind("<Shift-Return>", lambda event: None)
        self.entry.bind("<FocusIn>", lambda event: composer.configure(highlightbackground=ACCENT))
        self.entry.bind("<FocusOut>", lambda event: composer.configure(highlightbackground=BORDER))

    def build_conversation(self):
        area = tk.Frame(self, bg=BG)
        area.pack(fill="both", expand=True, padx=(12, 6), pady=(8, 0))
        self.conversation_area = area
        self.chat_body = tk.Frame(area, bg=BG)
        self.chat_body.pack(fill="both", expand=True)
        self.canvas = tk.Canvas(self.chat_body, bg=BG, highlightthickness=0, bd=0,
                                yscrollincrement=20)
        scrollbar = ttk.Scrollbar(self.chat_body, orient="vertical", command=self.canvas.yview)
        scrollbar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.canvas.configure(yscrollcommand=scrollbar.set)
        self.messages = tk.Frame(self.canvas, bg=BG)
        self.message_window = self.canvas.create_window((0, 0), window=self.messages, anchor="nw")
        self.messages.bind("<Configure>", self.update_scroll_region)
        self.canvas.bind("<Configure>", self.resize_conversation)
        self.chat_body._wheel_target = self.canvas
        self.entry._wheel_target = self.entry
        self.scroll_tag = f"AgentScroll{id(self)}"
        for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.bind_class(self.scroll_tag, sequence, self.on_scroll)
        self.install_scroll_routing(self)

    def install_scroll_routing(self, widget):
        # Windows may send wheel events to the focused input instead of the
        # widget under the pointer. Run before Text's default class binding.
        tags = widget.bindtags()
        if self.scroll_tag not in tags:
            widget.bindtags((self.scroll_tag, *tags))
        for child in widget.winfo_children():
            self.install_scroll_routing(child)

    def update_scroll_region(self, event=None):
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def resize_conversation(self, event):
        self.canvas.itemconfigure(self.message_window, width=event.width)

    def on_scroll(self, event):
        hovered = self.winfo_containing(event.x_root, event.y_root)
        if hovered is None or hovered.winfo_toplevel() != self:
            return "break"
        target = None
        current = hovered
        while current is not None:
            target = getattr(current, "_wheel_target", None)
            if target is not None:
                break
            current = current.master
        if target is None:
            target = self.review_panel.preview if self.review_panel is not None else self.canvas
        delta = event.delta
        if getattr(event, "num", None) in (4, 5):
            delta = 120 if event.num == 4 else -120
        if delta:
            units = max(1, round(abs(delta) * 3 / 120))
            target.yview_scroll(-units if delta > 0 else units, "units")
        return "break"

    def scroll_chat_key(self, event):
        if event.keysym in {"Home", "End"}:
            self.canvas.yview_moveto(0 if event.keysym == "Home" else 1)
        else:
            self.canvas.yview_scroll(-1 if event.keysym == "Prior" else 1, "pages")
        return "break"

    def add_message(self, text, role):
        is_user = role == "user"
        row = tk.Frame(self.messages, bg=BG)
        row.pack(fill="x", pady=(4, 14), padx=(0, 8))
        anchor = "e" if is_user else "w"
        self.label(row, "YOU" if is_user else ("ACTION" if role == "tool" else "WINDOW AGENT"), 8, MUTED, True).pack(
            anchor=anchor, pady=(0, 6)
        )
        bubble = tk.Frame(row, bg=USER_BG if is_user else PANEL, padx=12, pady=10,
                          highlightbackground=BORDER, highlightthickness=1)
        bubble.pack(anchor=anchor, fill="x", padx=(28, 0) if is_user else (0, 8))
        view = MarkdownView(bubble, self.open_link, bubble.cget("bg"))
        for key in ("<Prior>", "<Next>", "<Control-Home>", "<Control-End>"):
            view.bind(key, self.scroll_chat_key)
        view.pack(fill="x")
        view.set_markdown(text, literal=is_user or role == "tool")
        view.row = row
        self.message_views.append(view)
        self.install_scroll_routing(row)
        self.after_idle(self.scroll_to_bottom)
        return view

    def render_reply(self, text):
        if self.stream_after_id is not None:
            self.after_cancel(self.stream_after_id)
            self.stream_after_id = None
        self.stream_text = text
        if not text:
            if self.reply_view is not None:
                self.message_views.remove(self.reply_view)
                self.reply_view.row.destroy()
                self.reply_view = None
            return
        at_bottom = self.canvas.yview()[1] >= 0.97
        if self.reply_view is None:
            self.reply_view = self.add_message(text, "assistant")
        else:
            self.reply_view.set_markdown(text)
            self.install_scroll_routing(self.reply_view)
        if at_bottom:
            self.after_idle(self.scroll_to_bottom)

    def flush_stream(self):
        self.stream_after_id = None
        self.render_reply(self.stream_text)

    def open_link(self, url):
        if not valid_web_url(url):
            return
        try:
            if not webbrowser.open(url):
                self.add_message("Could not open your browser. Please try again.", "assistant")
        except Exception:
            self.add_message("Could not open your browser. Please try again.", "assistant")

    def scroll_to_bottom(self):
        self.update_idletasks()
        self.canvas.yview_moveto(1.0)

    def on_enter(self, event):
        if event.state & 0x0001:
            return None
        self.send_message()
        return "break"

    def send_or_stop(self):
        if self.request_in_progress:
            self.stop_request()
        else:
            self.send_message()

    def show_review(self, request, reply):
        if self.review_panel is not None:
            reply.put(None)
            return
        self.speaker.stop()
        self.transcribe_cancel.set()
        self.voice_seq += 1
        self.deiconify()
        self.hidden = False
        self.agent_status.set("Waiting for your answer…" if request.get("question") else "Waiting for Allow / Deny…")

        def resolve(decision):
            self.review_panel = None
            self.chat_body.pack(fill="both", expand=True)
            reply.put(decision)
            self.agent_status.set("Continuing…" if decision else "Denied")
            self.entry.focus_set()

        self.chat_body.pack_forget()
        self.review_panel = ReviewPanel(self.conversation_area, request, resolve)
        self.review_panel.pack(fill="both", expand=True)
        self.review_panel._wheel_target = self.review_panel.preview
        if self.review_panel.answer is not None:
            self.review_panel.answer._wheel_target = self.review_panel.answer
        self.install_scroll_routing(self.review_panel)
        self.after_idle(self.focus_review)

    def focus_review(self):
        panel = self.review_panel
        if panel is not None:
            (panel.answer if panel.question else panel.deny_button).focus_set()

    def dismiss_review(self):
        if self.review_panel is not None:
            self.review_panel.finish(None)

    def send_message(self):
        text = self.entry.get("1.0", "end-1c").strip()
        if not text or self.request_in_progress:
            return
        try:
            settings = Settings.load()
        except AgentError as error:
            self.add_message(str(error), "assistant")
            return
        self.add_message(text, "user")
        self.entry.delete("1.0", "end")
        self.pending_task = text
        self.request_in_progress = True
        self.run_id += 1
        self.cancel_event = threading.Event()
        self.current_sources = []
        self.reply_view = None
        self.stream_text = ""
        self.send_button.configure(text="Stop")
        self.new_chat_button.configure(state="disabled")
        self.agent_status.set("Starting…")
        try:
            threading.Thread(
                target=self.agent_worker,
                args=(self.run_id, settings, text, list(self.history), self.cancel_event, self.voice_active),
                daemon=True,
            ).start()
        except Exception:
            self.finish_request("Could not start the agent. Please try again.")

    def agent_worker(self, run_id, settings, task, history, cancel, voice_mode=False):
        def emit(kind, payload):
            self.events.put(("agent", (run_id, kind, payload)))

        def review(request):
            check_cancelled(cancel)
            reply = queue.Queue()
            emit("review", (request, reply))
            while True:
                check_cancelled(cancel)
                try:
                    return reply.get(timeout=.1)
                except queue.Empty:
                    continue

        def take_screenshot():
            check_cancelled(cancel)
            reply = queue.Queue()
            emit("capture", reply)
            while True:
                check_cancelled(cancel)
                try:
                    result = reply.get(timeout=0.1)
                    if isinstance(result, Exception):
                        raise result
                    return result
                except queue.Empty:
                    continue

        agent = None
        try:
            agent = VisionAgent(settings)
            answer = agent.run(task, history, take_screenshot, cancel,
                               status=lambda text: emit("status", text),
                               on_sources=lambda sources: emit("sources", sources),
                               on_text=lambda text: emit("text", text),
                               voice_mode=voice_mode,
                               review=review, on_action=lambda text: emit("action", text))
            check_cancelled(cancel)
            emit("answer", answer)
        except Cancelled:
            pass
        except AgentError as error:
            emit("failure", str(error))
        except Exception:
            # Never display raw provider errors, request data, or API keys.
            emit("failure", "The agent could not finish. Please try again.")
        finally:
            if agent is not None:
                agent.close()

    def begin_capture(self, run_id, reply):
        self.capture_in_progress = True
        self.agent_status.set("Capturing screen…")
        self.withdraw()
        self.hidden = True
        # Give Windows time to repaint the desktop without the agent window.
        self.capture_after_id = self.after(250, self.start_capture, run_id, reply)

    def start_capture(self, run_id, reply):
        self.capture_after_id = None
        if self.closed or run_id != self.run_id:
            return
        # Capture and PNG compression must not block Tk's event loop.
        try:
            threading.Thread(target=self.capture_worker, args=(run_id, reply), daemon=True).start()
        except Exception:
            self.events.put(("agent", (run_id, "captured", (reply, AgentError("Could not start screen capture.")))))

    def capture_worker(self, run_id, reply):
        try:
            result = capture_screen()
        except Exception:
            result = AgentError("Could not capture the screen. Please try again.")
        self.events.put(("agent", (run_id, "captured", (reply, result))))

    def finish_capture(self):
        self.capture_in_progress = False
        # Restore on both success and failure, even if the hotkey is unavailable.
        self.deiconify()
        self.hidden = False
        self.attributes("-topmost", True)
        self.lift()
        self.entry.focus_set()

    def handle_agent_event(self, run_id, kind, payload):
        if run_id != self.run_id or not self.request_in_progress:
            return
        if kind == "capture":
            self.begin_capture(run_id, payload)
        elif kind == "captured":
            reply, result = payload
            self.finish_capture()
            reply.put(result)
        elif kind == "status":
            self.agent_status.set(payload)
        elif kind == "review":
            self.show_review(*payload)
        elif kind == "action":
            self.add_message(payload, "tool")
        elif kind == "sources":
            self.current_sources = payload
        elif kind == "text":
            self.stream_text = payload
            if self.stream_after_id is None:
                self.stream_after_id = self.after(40, self.flush_stream)
        elif kind == "answer":
            remembered_answer = payload
            if self.current_sources:
                remembered_answer += "\nSources:\n" + "\n".join(
                    f"[{s['id']}] {s['title']}: {s['url']}" for s in self.current_sources
                )
            self.history.extend([("user", self.pending_task), ("model", remembered_answer)])
            self.render_reply(payload)
            self.finish_request()
            if self.voice_active:
                spoken = speech_text(payload)
                if spoken:
                    self.agent_status.set("Speaking · interrupt anytime")
                    voice_id, sequence = self.voice_id, self.voice_seq
                    self.speaker.speak(spoken, lambda error: self.events.put(
                        ("voice", (voice_id, "playback_done", (sequence, error)))
                    ))
        elif kind == "failure":
            self.finish_request(payload)

    def finish_request(self, error=None):
        self.dismiss_review()
        if self.stream_after_id is not None:
            self.render_reply(self.stream_text)
        self.reply_view = None
        self.request_in_progress = False
        self.send_button.configure(state="normal", text="Send ↑")
        self.new_chat_button.configure(state="normal")
        self.agent_status.set("Listening…" if self.voice_active else "Ready")
        if error:
            self.add_message(error, "assistant")
            if not self.entry.get("1.0", "end-1c").strip():
                self.entry.insert("1.0", self.pending_task)

    def stop_request(self, show_message=True):
        self.cancel_event.set()
        self.run_id += 1  # Ignore late network responses from the cancelled run.
        if self.capture_after_id is not None:
            self.after_cancel(self.capture_after_id)
            self.capture_after_id = None
        if self.capture_in_progress:
            self.finish_capture()
        self.speaker.stop()
        self.finish_request("Stopped. You can edit your request and send again." if show_message else None)

    def toggle_voice(self):
        if self.voice_active:
            self.stop_voice()
            return
        if self.request_in_progress:
            return
        try:
            Settings.load()
        except AgentError as error:
            self.add_message(str(error), "assistant")
            return
        self.voice_active = True
        self.voice_id += 1
        self.voice_seq = 0
        voice_id = self.voice_id
        self.voice_button.configure(text="Stop voice", fg=ACCENT)
        self.agent_status.set("Starting microphone…")
        self.microphone = Microphone(lambda kind, data: self.events.put(("voice", (voice_id, kind, data))))
        self.microphone.start()

    def stop_voice(self):
        self.voice_active = False
        self.voice_id += 1
        self.transcribe_cancel.set()
        if self.microphone is not None:
            self.microphone.stop()
            self.microphone = None
        self.speaker.stop()
        if self.request_in_progress:
            self.stop_request(show_message=False)
        self.voice_button.configure(text="Voice", fg=TEXT)
        self.agent_status.set("Ready")

    def handle_voice_event(self, voice_id, kind, payload):
        if not self.voice_active or voice_id != self.voice_id:
            return
        if self.review_panel is not None:
            # Microphone input cannot grant approval or replace a pending review.
            return
        if kind in {"ready", "quiet"}:
            self.agent_status.set("Listening…")
        elif kind == "speech_start":
            self.voice_seq += 1
            self.transcribe_cancel.set()
            self.speaker.stop()
            if self.request_in_progress:
                self.stop_request(show_message=False)
            self.agent_status.set("Listening to you…")
        elif kind == "utterance":
            self.transcribe_cancel = threading.Event()
            self.agent_status.set("Transcribing…")
            threading.Thread(target=self.transcribe_worker,
                             args=(voice_id, self.voice_seq, payload, self.transcribe_cancel), daemon=True).start()
        elif kind == "transcript":
            sequence, text, error = payload
            if sequence != self.voice_seq:
                return
            if error:
                self.add_message(error, "assistant")
                self.agent_status.set("Listening…")
            elif text:
                self.entry.delete("1.0", "end")
                self.entry.insert("1.0", text)
                self.send_message()
            else:
                self.agent_status.set("Listening…")
        elif kind == "playback_done":
            sequence, error = payload
            if sequence == self.voice_seq:
                self.agent_status.set("Listening…")
                if error:
                    self.add_message(error, "assistant")
        elif kind == "error":
            self.stop_voice()
            self.add_message(payload, "assistant")
        elif kind == "too_long":
            self.agent_status.set("Pause, then try a shorter request")
            self.add_message("Please keep each spoken request under one minute and pause between requests.", "assistant")

    def transcribe_worker(self, voice_id, sequence, audio, cancel):
        try:
            text = transcribe(Settings.load(), audio, cancel)
            check_cancelled(cancel)
            payload = (sequence, text, None)
        except Cancelled:
            return
        except AgentError as error:
            payload = (sequence, "", str(error))
        except Exception:
            payload = (sequence, "", "Voice transcription failed. Please try again.")
        self.events.put(("voice", (voice_id, "transcript", payload)))

    def reset_chat(self):
        if self.request_in_progress:
            return
        if self.voice_active:
            self.stop_voice()
        self.history.clear()
        self.current_sources = []
        for child in self.messages.winfo_children():
            child.destroy()
        self.message_views.clear()
        self.reply_view = None
        self.entry.delete("1.0", "end")
        self.canvas.yview_moveto(0.0)
        self.entry.focus_set()

    def process_events(self):
        try:
            while True:
                kind, text = self.events.get_nowait()
                if kind == "toggle":
                    self.toggle()
                elif kind == "ready":
                    self.hotkey_ready = True
                    self.shortcut_text.set(text)
                elif kind == "error":
                    self.shortcut_text.set(text)
                    self.shortcut_label.configure(fg="#936126")
                elif kind == "agent":
                    self.handle_agent_event(*text)
                elif kind == "voice":
                    self.handle_voice_event(*text)
        except queue.Empty:
            pass
        self.after(50, self.process_events)

    def hide(self):
        if self.capture_in_progress:
            return
        if self.hotkey_ready:
            self.withdraw()
            self.hidden = True
        else:
            # Preserve taskbar access if another application owns the shortcut.
            self.iconify()

    def toggle(self):
        # A shortcut must not reveal the agent in the middle of a capture.
        if self.capture_in_progress:
            return
        if self.hidden or self.state() == "iconic":
            self.deiconify()
            self.hidden = False
            self.lift()
            self.attributes("-topmost", True)
            self.after(100, self.finish_show)
        else:
            self.hide()

    def finish_show(self):
        if self.closed or self.hidden or self.capture_in_progress:
            return
        self.focus_force()
        self.entry.focus_set()

    def close(self):
        if self.closed:
            return
        self.closed = True
        self.cancel_event.set()
        self.dismiss_review()
        self.stop_voice()
        if self.stream_after_id is not None:
            self.after_cancel(self.stream_after_id)
            self.stream_after_id = None
        self.cancel_event.set()
        if self.capture_after_id is not None:
            self.after_cancel(self.capture_after_id)
            self.capture_after_id = None
        self.hotkey.stop_event.set()
        self.hotkey.join(timeout=1)
        self.destroy()


if __name__ == "__main__":
    app = ChatApp()
    try:
        app.mainloop()
    finally:
        if not app.closed:
            app.close()
