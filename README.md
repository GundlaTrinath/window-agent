# Window Agent

A compact Python / Tkinter assistant using Google AI Studio's Gemini API and
Pillow for screenshots, with streaming Markdown replies and voice conversation.

The compact 380 × 520 window uses a classic light theme with soft green accents
and stays on top when you click or work in other apps.
Chats start empty, without introductory text or suggestion buttons.

Install dependencies inside the project's virtual environment:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Add your [Google AI Studio API key](https://aistudio.google.com/apikey) to the
local `.env` file (already ignored by Git):

```dotenv
GEMINI_API_KEY=your_gemini_api_key_here
GEMINI_MODEL=gemini-3.5-flash-lite
VOICE_NAME=en-US-EmmaMultilingualNeural
```

For a fresh checkout, copy `.env.example` to `.env` first. The model can be
changed to a Gemini model supporting images and function calling that is
available to your key. Environment variables take precedence over `.env`.
Settings are reloaded on each Send, so saving a key does not require a restart.

Run from this folder in PowerShell:

```powershell
.\.venv\Scripts\python.exe main.py
```

Or activate `.venv` and run `python main.py`.

- **Ctrl + Shift + Space:** show or hide the window, even while using another app.
- **Enter:** send a message. **Shift + Enter:** insert a new line.
- **Send:** hide the agent, capture all connected screens, restore the window,
  and send your question, screenshot, and completed conversation to Gemini.
  The reply is kept short and focused on your request.
- **Stop:** stop the loop and ignore late responses. An API request already
  sent may finish on Google's servers; Stop does not undo that request.
- **Voice:** start continuous microphone input. Speak a request and pause;
  Gemini transcribes it, the agent captures the screen, and the answer appears
  progressively in chat and is spoken using a female neural voice.
- **Stop voice:** stop microphone input, speech playback, transcription, and
  any active response. Voice stays active when the window is hidden until you
  stop it or quit. Use headphones to prevent speaker audio from being picked up
  as a new request. Speaking again interrupts the current reply.
- **Web search:** informs answers without adding source lists or citation links to chat.
- **Automatic context:** the agent chooses relevant files and working folders
  from your request, screenshot, conversation, and diagnostic results. No folder
  picker is needed. For issues, it proactively proposes file inspections and
  terminal diagnostics even when you do not explicitly ask it to run commands.
- **Allow once / Deny:** review each folder listing, file read, file write, or
  terminal command before it runs. File writes show a diff and the full new
  content; terminal reviews show the exact PowerShell command and working folder.
  Reviews appear inside the existing agent window, temporarily replacing the chat
  area. Deny or Cancel stops further actions for that request. Earlier
  approved changes are not undone. There is no automatic approval or timeout approval.
- **Continue:** answer an agent question or confirm a manual step in the compact
  review panel. Empty answers do not continue. Voice input cannot approve actions.
- **Mouse wheel / touchpad:** scroll the chat, review preview, or answer box
  under the pointer, even while the typing box has focus. The scrollbar remains
  available. Chat returns automatically after you resolve a review.
- **⧉ Copy:** copy a code block exactly, including indentation and line breaks.
  The button briefly shows **✓ Copied** after copying.
- **Escape** or the title bar **X:** hide the window while the shortcut stays active.
- **New chat:** clear both the visible chat and the model's conversation context.
- **Quit:** exit the app and release the shortcut.

Replies stream from Gemini as text arrives. Markdown headings, emphasis, lists,
inline code, code blocks, simple tables, and safe web links are rendered in
selectable chat text. Raw HTML is not executed. Code can be selected and copied.
The Stop button remains usable during streaming; partial responses are not
added to conversation memory after cancellation or a failed request.

Voice uses the default Windows microphone and output device. About 0.8 seconds
of silence ends a spoken phrase. Requests under one minute are held in memory
and sent to Gemini for transcription, never written to an audio file. Longer
speech is discarded with a prompt to pause and try a shorter request.

Speech uses the female **Emma Multilingual Neural** voice through `edge-tts`,
which accesses Microsoft's online Edge speech service without a paid speech API
key. Spoken reply text is sent to that service; synthesized audio is decoded
and played entirely in memory. Internet access is required. If neural speech
is unavailable, the app falls back to an installed Windows **female** voice.
If no female voice is installed and the online service fails, it shows an error
instead of switching to a male voice. `VOICE_NAME` can select another Edge voice.
The service's availability may change. See the [edge-tts project](https://github.com/rany2/edge-tts).
Code blocks are shown in chat rather than read aloud.
Voice replies use a relaxed, conversational style: usually one or two short
sentences, with more detail only when requested. Citation numbers, raw URLs,
and list markers are omitted from speech. Source lists are hidden in chat.
Typed chat outside voice mode retains its normal Markdown response style.

This is continuous, turn-based voice with interruption, not the native Gemini
Live audio-to-audio stream. The documented Gemini Live WebSocket endpoints
returned HTTP 404 during connection checks in this environment, so voice uses
the verified `GEMINI_MODEL` with a separate transcription request before each
answer. Model and network latency affect response timing. Transcription also
uses your Gemini API quota. The microphone is off until you click Voice.

The app must remain running for the shortcut to work. If another app has already
registered the shortcut, a warning appears at the bottom; closing then minimizes
to the taskbar so the window remains accessible. Run only one instance at a time.

Each turn runs an observe → reason → optional tools → answer loop.
Gemini can request fresh screenshots using `take_screenshot`, look up public
web information using `web_search`, and request reviewed local tools. Each
turn is limited to ten model calls and three screenshots, including the first
capture. The final model call disables tools. Each API request has a 45-second
timeout. Temporary server errors (500, 502, 503, 504) before any streamed output get one retry after two
seconds, so there can be at most twenty API attempts per turn. Stop also cancels
the retry wait. Authentication and quota errors are not retried.

Web search uses Bing's public RSS search feed with up to five results per query
and two distinct searches per turn. Repeated successful queries reuse results
within that turn. No additional search API key is needed. Search sends only the
model's query to Bing; returned titles, URLs, and snippets go to Gemini. The
assistant uses the results without showing source lists or numbered citations.
Sources stay in conversation context. Results are snippets,
not full-page browsing. The public feed can be unavailable or rate-limited;
search failures are returned to the model without inventing sources.

Try: "Search the web for the official Python download page" or
"Find the latest documentation for the error on my screen."

Every capture hides the agent briefly, including model-requested rechecks. The
show/hide shortcut is ignored only during capture to keep the agent out of the
image. While Gemini is thinking, the window is usable and can be hidden normally.

Screenshots are captured through an automatically deleted file in the system's
temporary directory. The file is deleted as soon as its PNG bytes are loaded
into memory, before the API request. This cleanup also runs if capture or
encoding fails. Only the bytes are passed between threads and sent to Gemini,
so cancelling a turn or an API failure does not leave a screenshot file behind.
No new screenshots are saved in the project folder.

The initial screen and
any rechecks are included in the current turn; earlier turns retain their text,
not their images. Nothing is sent until you submit a nonempty request with a
configured key. Provider usage may count against your API quota or billing.

`.env` is excluded from Git. Conversation memory is kept in this process and cleared on restart.
Errors and cancelled turns are not added to the model's conversation history.

Local tools include `list_directory`, `read_file`, `write_file`, `run_terminal`,
and `ask_user`. Each local operation waits for a fresh human review. The agent
chooses absolute target paths and the working folder for each terminal command.
Relative file paths resolve from your user home folder. It starts with focused,
read-only checks for issues, uses the results to choose further steps, and asks
for clarification only when it cannot identify the relevant target. It does not
assume the agent installation folder is the project you are troubleshooting.
Folder listings return up to 200 entries. File tools handle UTF-8 text up to 64 KB,
can access relevant local-drive paths, and exclude `.env`, Git metadata, virtual
environments, and private configuration folders. File writes check that the
file has not changed during review and replace it through a temporary file.
The read result, approved new content, and terminal output can be sent to Gemini.

Terminal commands run in Windows PowerShell without interactive input, with a
60-second limit and up to 32 KB of combined output. Output and exit status appear
in chat. Stop and timeout terminate the command's Windows job, including its
child processes; this does not undo completed changes. Background services and
interactive terminals are not supported. Process cleanup uses Windows
[job objects](https://learn.microsoft.com/en-us/windows/win32/procthread/job-objects).
Terminal execution is **not sandboxed**: an approved command runs with your
Windows account permissions and may access other folders or the network.
Review the exact command and working folder before allowing it. The file-tool exclusions
do not restrict PowerShell. Common secret environment variables are removed
from the child environment, and the configured Gemini key is redacted from
tool output; this is not a general secret scanner.

If a requirement is unclear or a manual check is needed, the agent can use
`ask_user` to wait for your answer. No response means it keeps waiting. Stop,
Cancel, or Quit cancels the pending review. The agent still cannot click or type
into other applications.

Try: "Why is this Python script failing?", "My local server isn't starting",
or "Fix the error on my screen". The agent chooses suitable inspections and
diagnostic commands; approve or deny each proposed step in the review panel.

Code: `main.py` handles the UI and hidden captures; `web_tools.py` handles search;
`theme.py` defines the shared palette; `markdown_view.py` renders Markdown and
code-copy controls; `local_tools.py` executes reviewed file and terminal tools;
`review_dialog.py` handles human decisions; `windows_job.py` manages terminal processes;
`voice.py` handles speech detection,
transcription, and playback. `agent.py` handles Gemini streaming,
conversation inputs, the screenshot tool loop, and concise response instructions.
The integration follows Google's [image input documentation](https://aistudio.google.com/docs/image-understanding)
and [content generation API](https://aistudio.google.com/api-reference/generate-content).

