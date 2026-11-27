# Window Agent

A compact Python / Tkinter assistant using Google AI Studio's Gemini API and
Pillow for screenshots.

The compact 380 × 520 window stays on top when you click or work in other apps.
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
- **Web sources:** click a numbered source beneath an answer to open it in your browser.
- **Escape** or the title bar **X:** hide the window while the shortcut stays active.
- **New chat:** clear both the visible chat and the model's conversation context.
- **Quit:** exit the app and release the shortcut.

The app must remain running for the shortcut to work. If another app has already
registered the shortcut, a warning appears at the bottom; closing then minimizes
to the taskbar so the window remains accessible. Run only one instance at a time.

Each turn runs an observe → reason → optional tools → answer loop.
Gemini can request fresh screenshots using `take_screenshot` and look up public
web information using `web_search`. Each
turn is limited to three model calls and three screenshots, including the first
capture. The final model call disables tools. Each API request has a 45-second
timeout. Temporary server errors (500, 502, 503, 504) get one retry after two
seconds, so there can be at most six API attempts per turn. Stop also cancels
the retry wait. Authentication and quota errors are not retried.

Web search uses Bing's public RSS search feed with up to five results per query
and two distinct searches per turn. Repeated successful queries reuse results
within that turn. No additional search API key is needed. Search sends only the
model's query to Bing; returned titles, URLs, and snippets go to Gemini. The
assistant is instructed to use numbered citations, and source links appear
beneath the answer and stay in conversation context. Results are snippets,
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

The current tools are screen observation and web search. The assistant answers and guides your
task; it cannot click, type, execute commands, or modify files.

Code: `main.py` handles the UI and hidden captures; `web_tools.py` handles search;
`agent.py` handles Gemini,
conversation inputs, the screenshot tool loop, and concise response instructions.
The integration follows Google's [image input documentation](https://aistudio.google.com/docs/image-understanding)
and [content generation API](https://aistudio.google.com/api-reference/generate-content).

