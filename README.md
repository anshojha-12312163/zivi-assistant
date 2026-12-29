# Mini Skydive — Windows Desktop AI Assistant

A safe, human-in-the-loop desktop AI assistant for Windows that understands **Hindi, Punjabi, English, or mixed (Hinglish)** commands by voice or text, plans steps, and acts **only after your explicit approval**.

---

## Features
1. **Desktop UI & Voice (`src/ui.py`, `src/voice.py`)**: Command box, Mic button (`en-IN`, `hi-IN`, `pa-IN` — starts immediately, no Plan button), Final Approval preview, **Approve / Cancel / STOP (Esc)** buttons, and timestamped Activity Log.
2. **Command Understanding (`src/intent.py`)**: Uses Gemini (`gemini-2.5-flash` via `google-genai`) to convert natural language into structured JSON intents and asks clarifying questions if contact, file, or target is unclear.
3. **WhatsApp Helper (`src/whatsapp.py`)**: Safe phase looks up exact contact in `data/contacts.json` and opens WhatsApp Desktop with pre-filled text; asks **ONE final approval** showing recipient & message, and verifies the **WhatsApp window is active** before pressing Enter.
4. **Email Helper (`src/email_helper.py`)**: Safe auto-run reads recent Gmail via IMAP + App Password, sorts into `job` / `important` / `other`, and saves reply drafts locally in `data/drafts/` (never auto-sends).
5. **Job Helper (`src/job_helper.py`)**: Safe auto-run compares job alerts against your local PDF resume (`pypdf`), gives a match score with honest reasons, and drafts a cover letter without inventing experience.
6. **Screen Control (`src/screen_control.py`)**: Safe steps (opening apps/sites, navigating, searching, reading, filling drafts) run automatically while verifying each step on screen; **pauses for ONE final approval** before any send/post/submit/apply/delete/install/settings (or uncertain) button, and pauses for manual completion of payments/passwords/OTPs/CAPTCHAs. Maximum **15 steps** per task.
7. **Approval Queue (`src/approval_queue.py`)**: Saves pending email/job actions to `data/queue.json` so you can Approve or Reject them later.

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
