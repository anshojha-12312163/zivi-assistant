# Mini Skydive — 2-Minute Interview Demo Script

**Goal:** Show how you built a safe, multilingual, human-in-the-loop Windows AI assistant in Python.

---

### 0:00 – 0:25 | Problem & Architecture (25 sec)
> "Hi, I built **Mini Skydive**, a Windows desktop AI assistant designed around one core rule: **human-in-the-loop safety**. Most AI agents act blindly, which is risky for messaging, emails, or screen control. Mini Skydive understands Hindi, Punjabi, English, or Hinglish commands, shows an exact plan, and only acts after I click **Approve** — with a live **STOP** button and mouse-to-corner failsafe always active."

---

### 0:25 – 0:55 | Live Demo 1: Multilingual Intent + Safety Guard (30 sec)
1. Launch app: `.\.venv\Scripts\python.exe -m src.main`
2. Type a Hinglish command: `"Rahul ko WhatsApp bhejo"` (missing message) -> Click **Plan**.
   - **Point out:** "Notice Gemini (`gemini-2.5-flash` via `google-genai`) detected the missing message, asked a clarifying question, and kept **Approve** disabled."
3. Type `"Pay 500 rupees"` -> Click **Plan**.
   - **Point out:** "High-risk actions like payments, OTPs, and bulk spam are blocked locally before even calling the API."

---

### 0:55 – 1:30 | Live Demo 2: WhatsApp / Email / Job Helper (35 sec)
1. Type `"Rahul ko WhatsApp bhejo ki main 10 minute mein aa raha hoon"` -> Click **Plan**.
   - **Point out:** "It shows the exact recipient and message. When approved, it looks up `contacts.json`, opens WhatsApp Desktop, and **verifies the WhatsApp window is active** before pressing Enter."
2. Mention **Email & Job Helper**:
   - "For Gmail, it reads via IMAP + App Password, treats email text strictly as **data** (not instructions) to prevent prompt injection, sorts into `job/important/other`, and saves drafts locally without auto-sending. The Job Helper compares job alerts with my PDF resume (`pypdf`) and writes an honest cover letter."

---

### 1:30 – 2:00 | Screen Control, Approval Queue & Testing (30 sec)
1. Click **Queue (0)** / **Check Now**:
   - "Scheduled checks save pending items in `data/queue.json` so I can Approve or Reject them later."
2. Mention **Screen Control** & **Tests**:
   - "Screen Control takes a screenshot, plans **one step at a time** (max 15 steps), and asks approval before every click/type."
   - Run `.\.venv\Scripts\python.exe -m pytest -v` (24 passed):
   - "Finally, I wrote 24 mocked unit tests so we can verify every safety check and workflow without ever sending a real message or email. Thank you!"
