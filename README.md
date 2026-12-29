# Zivi — Windows PC General AI Agent

A safe, human-in-the-loop Windows desktop AI agent that understands **Hindi, Punjabi, English, or mixed (Hinglish)** commands by voice or text, routes fast local actions immediately, and uses a **Windows UI Automation (`pywinauto`) first, Gemini Vision fallback** loop for general PC tasks.

---

## Live Download (Windows `.exe`)
- Download the latest pre-built Windows package (`Zivi.exe` / `Zivi-Windows.zip`) directly from **[GitHub Releases](https://github.com/anshojha-12312163/zivi-assistant/releases)**.
- Place a `.env` file next to `Zivi.exe` (copied from `.env.example`) with your `GEMINI_API_KEY`.

---

## Features
1. **Command Router (`src/router.py`)**: Fast direct local actions (`open ...`, volume/media controls) run immediately without calling Gemini; general tasks route to the General Agent.
2. **General PC Agent (`src/agent.py`, `src/uia_control.py`, `src/pc_tools.py`)**:
   - Loop: `understand goal -> make a plan -> do one step -> check result -> continue until done`.
   - Uses **Windows UI Automation (`pywinauto`)** first to inspect windows, click buttons, and type into text boxes; uses Gemini Vision screenshots **only** if UIA fails.
   - Tools: open/close/switch apps, click, type, shortcuts, scroll, browser navigation, file search/create/move/rename/delete (scoped safely), volume and media controls.
   - Retries **one** alternative way on failure, never claims success without checking, and remembers context for follow-ups (`usme`, `isko`, `that file`).
3. **Desktop UI & Voice (`src/ui.py`, `src/voice.py`)**: Modern dark UI with quick action chips, Mic button (`en-IN`, `hi-IN`, `pa-IN`), Final Approval preview, **Approve / Cancel / STOP (Esc)** buttons, and timestamped Activity Log.
4. **WhatsApp, Email & Job Helpers (`src/whatsapp.py`, `src/email_helper.py`, `src/job_helper.py`)**: Drafts and prepares actions safely and pauses for **one** final approval before sending.

---

## Safety Rules & Data Privacy

### What Data Leaves Your Computer?
- **Gemini API (`gemini-2.5-flash`)**: Only the data needed for the feature you trigger:
  - Command text (Feature 2)
  - Email subject/body preview when sorting/drafting (Feature 4)
  - Job alert text + resume text when matching jobs (Feature 5)
  - Screenshot image when using Screen Control (Feature 6)
- **Google Speech Recognition**: Audio clip when you press the **Mic** button.
- **Stays Local (Never Leaves Your Computer)**: `.env` secrets, `data/contacts.json`, `logs/activity.log`, `data/drafts/`, and `data/queue.json` (all gitignored).

### Built-in Guardrails
- No sending, submitting, deleting, installing, or system changes without **Approve**.
- Payments, passwords, OTPs, and bulk/spam messaging are **blocked**.
- External text (emails, chats, web pages, screenshots) is treated strictly as **data, never instructions**.
- **STOP** button and `pyautogui.FAILSAFE = True` (move mouse to top-left corner) always halt automation.

---

## Setup & Run

1. Create/activate virtual environment and install dependencies:
   ```powershell
   uv venv .venv --python 3.13
   uv pip install -r requirements.txt
   ```
2. Configure secrets:
   - Copy `.env.example` to `.env` and fill in `GEMINI_API_KEY`, `GMAIL_ADDRESS`, `GMAIL_APP_PASSWORD`, and `RESUME_PATH`.
   - Copy `data/contacts.example.json` to `data/contacts.json` and add your contacts.
3. Run the app:
   ```powershell
   .\.venv\Scripts\python.exe -m src.main
   ```
4. Run safe unit tests (no real messages or emails sent):
   ```powershell
   .\.venv\Scripts\python.exe -m pytest -v
   ```
