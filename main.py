"""A Tkinter chat interface with a native Windows global keyboard shortcut."""

import ctypes
from ctypes import wintypes
import queue
import sys
import tempfile
import threading
import tkinter as tk
from tkinter import font as tkfont
import webbrowser

from PIL import ImageGrab

from agent import AgentError, Cancelled, Settings, VisionAgent, check_cancelled
from web_tools import valid_web_url


BG = "#10141e"
PANEL = "#191f2d"
INPUT = "#202839"
TEXT = "#eef1fa"
MUTED = "#9aa6bc"
ACCENT = "#a49aff"
BORDER = "#30394e"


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
        self.hidden = False
        self.hotkey_ready = False
        self.bubble_labels = []
        self.capture_in_progress = False
        self.capture_after_id = None
        self.current_sources = []
        self.history = []
        self.request_in_progress = False
        self.run_id = 0
        self.cancel_event = threading.Event()
        self.pending_task = ""
        self.agent_status = tk.StringVar(value="Ready · Gemini")
        self.closed = False
        self.shortcut_text = tk.StringVar(value="Registering keyboard shortcut…")
        self.default_font = tkfont.nametofont("TkDefaultFont")
        self.default_font.configure(family="Segoe UI", size=10)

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
        hover = "#bbb3ff" if primary else "#2b3448"
        button = tk.Button(
            parent, text=text, command=command, bg=normal,
            fg=BG if primary else TEXT, activebackground=hover,
            activeforeground=BG if primary else TEXT,
            relief="flat", bd=0, padx=8, pady=5, cursor="hand2",
            font=("Segoe UI", 9, "bold" if primary else "normal"),
            highlightthickness=1, highlightbackground=BORDER,
            highlightcolor=ACCENT,
        )
        button.bind("<Enter>", lambda event: button.configure(bg=hover))
        button.bind("<Leave>", lambda event: button.configure(bg=normal))
        return button

    def build_header(self):
        header = tk.Frame(self, bg=BG, padx=12, pady=7)
        header.pack(fill="x")
        badge = tk.Frame(header, bg=ACCENT, width=28, height=28)
        badge.pack(side="left", padx=(0, 8))
        badge.pack_propagate(False)
        self.label(badge, "W", size=13, color=BG, bold=True).pack(expand=True)
        titles = tk.Frame(header, bg=BG)
        titles.pack(side="left")
        self.label(titles, "Window Agent", size=12, bold=True).pack(anchor="w")
        self.new_chat_button = self.button(header, "New chat", self.reset_chat)
        self.new_chat_button.pack(side="right")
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

        tk.Label(bottom, textvariable=self.agent_status, bg=BG, fg=MUTED,
                 font=("Segoe UI", 8), anchor="w").pack(fill="x", pady=(0, 3))
        composer = tk.Frame(bottom, bg=INPUT, highlightbackground=BORDER, highlightthickness=1)
        composer.pack(fill="x")
        self.send_button = self.button(composer, "Send ↑", self.send_or_stop, primary=True)
        self.send_button.pack(side="right", padx=(0, 8), pady=6)
        self.entry = tk.Text(
            composer, height=2, wrap="word", bg=INPUT, fg=TEXT,
            insertbackground=ACCENT, selectbackground="#524877",
            relief="flat", bd=0, font=("Segoe UI", 10), padx=8, pady=6,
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
        self.canvas = tk.Canvas(area, bg=BG, highlightthickness=0, bd=0)
        scrollbar = tk.Scrollbar(area, orient="vertical", command=self.canvas.yview)
        scrollbar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.canvas.configure(yscrollcommand=scrollbar.set)
        self.messages = tk.Frame(self.canvas, bg=BG)
        self.message_window = self.canvas.create_window((0, 0), window=self.messages, anchor="nw")
        self.messages.bind("<Configure>", self.update_scroll_region)
        self.canvas.bind("<Configure>", self.resize_conversation)
        self.bind_all("<MouseWheel>", self.on_scroll)

    def update_scroll_region(self, event=None):
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def resize_conversation(self, event):
        self.canvas.itemconfigure(self.message_window, width=event.width)
        for label in self.bubble_labels:
            label.configure(wraplength=max(160, event.width - 60))

    def on_scroll(self, event):
        # Let the input field handle its own scrolling.
        if event.widget == self.entry:
            return
        self.canvas.yview_scroll(int(-event.delta / 120), "units")

    def add_message(self, text, role, sources=()):
        is_user = role == "user"
        row = tk.Frame(self.messages, bg=BG)
        row.pack(fill="x", pady=(4, 14), padx=(0, 8))
        anchor = "e" if is_user else "w"
        self.label(row, "YOU" if is_user else "WINDOW AGENT", 8, MUTED, True).pack(
            anchor=anchor, pady=(0, 6)
        )
        bubble = tk.Frame(row, bg="#383254" if is_user else PANEL, padx=14, pady=12)
        bubble.pack(anchor=anchor)
        label = self.label(
            bubble, text, 11, TEXT, justify="left",
            wraplength=max(160, self.canvas.winfo_width() - 60),
        )
        label.pack(anchor="w")
        self.bubble_labels.append(label)
        if sources:
            self.label(bubble, "Web sources", 8, MUTED).pack(anchor="w", pady=(10, 3))
            for source in sources:
                url = source["url"]
                if not valid_web_url(url):
                    continue
                link = self.label(
                    bubble, f"[{source['id']}] {source['title']}", 9, ACCENT,
                    justify="left", wraplength=max(160, self.canvas.winfo_width() - 60),
                    cursor="hand2", takefocus=True,
                )
                link.pack(anchor="w", pady=2)
                link.bind("<Button-1>", lambda event, target=url: self.open_link(target))
                link.bind("<Return>", lambda event, target=url: self.open_link(target))
                self.bubble_labels.append(link)
        self.after_idle(self.scroll_to_bottom)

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
        self.send_button.configure(text="Stop")
        self.new_chat_button.configure(state="disabled")
        self.agent_status.set("Starting…")
        try:
            threading.Thread(
                target=self.agent_worker,
                args=(self.run_id, settings, text, list(self.history), self.cancel_event),
                daemon=True,
            ).start()
        except Exception:
            self.finish_request("Could not start the agent. Please try again.")

    def agent_worker(self, run_id, settings, task, history, cancel):
        def emit(kind, payload):
            self.events.put(("agent", (run_id, kind, payload)))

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
                               on_sources=lambda sources: emit("sources", sources))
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
        elif kind == "sources":
            self.current_sources = payload
        elif kind == "answer":
            remembered_answer = payload
            if self.current_sources:
                remembered_answer += "\nSources:\n" + "\n".join(
                    f"[{s['id']}] {s['title']}: {s['url']}" for s in self.current_sources
                )
            self.history.extend([("user", self.pending_task), ("model", remembered_answer)])
            self.add_message(payload, "assistant", sources=self.current_sources)
            self.finish_request()
        elif kind == "failure":
            self.finish_request(payload)

    def finish_request(self, error=None):
        self.request_in_progress = False
        self.send_button.configure(state="normal", text="Send ↑")
        self.new_chat_button.configure(state="normal")
        self.agent_status.set("Ready · Gemini")
        if error:
            self.add_message(error, "assistant")
            if not self.entry.get("1.0", "end-1c").strip():
                self.entry.insert("1.0", self.pending_task)

    def stop_request(self):
        self.cancel_event.set()
        self.run_id += 1  # Ignore late network responses from the cancelled run.
        if self.capture_after_id is not None:
            self.after_cancel(self.capture_after_id)
            self.capture_after_id = None
        if self.capture_in_progress:
            self.finish_capture()
        self.finish_request("Stopped. You can edit your request and send again.")

    def reset_chat(self):
        if self.request_in_progress:
            return
        self.history.clear()
        self.current_sources = []
        for child in self.messages.winfo_children():
            child.destroy()
        self.bubble_labels.clear()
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
                    self.shortcut_label.configure(fg="#ffbc89")
                elif kind == "agent":
                    self.handle_agent_event(*text)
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
