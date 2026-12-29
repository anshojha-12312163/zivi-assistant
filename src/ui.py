"""Features 1-7: Tkinter Desktop UI with Auto-Safe Steps & Single Final Approval."""

from datetime import datetime
import queue
import threading
import time
import tkinter as tk
from tkinter import scrolledtext, ttk
from typing import Any, Callable, Dict, List, Optional, Tuple

from src.approval_queue import (
    list_pending,
    resolve_action,
    run_scheduled_email_check,
)
from src.config import LOGS_DIR, MAX_SCREEN_STEPS, ensure_local_dirs, sanitize_error
from src.email_helper import (
    EmailItem,
    classify_and_draft_email,
    fetch_recent_emails,
    save_draft_to_file,
)
from src.intent import CommandIntent, IntentError, parse_intent
from src.job_helper import match_job_with_resume, read_resume_pdf, save_cover_letter
from src.screen_control import (
    ScreenStep,
    decide_next_screen_step,
    execute_screen_step,
    is_potentially_final_step,
    take_screenshot,
)
from src.voice import SUPPORTED_LANGUAGES, VoiceError, record_and_transcribe
from src.whatsapp import confirm_send_whatsapp, prepare_whatsapp_chat


class MiniSkydiveApp:
    """Desktop assistant: runs safe steps automatically, asks ONE final approval before final actions."""

    def __init__(
        self,
        root: tk.Tk,
        on_approve: Optional[Callable[[List[str], threading.Event], None]] = None,
        voice_fn: Callable[..., str] = record_and_transcribe,
        intent_fn: Callable[[str], CommandIntent] = parse_intent,
        whatsapp_prepare_fn: Callable[..., Tuple[str, str]] = prepare_whatsapp_chat,
        whatsapp_send_fn: Callable[..., str] = confirm_send_whatsapp,
        screenshot_fn: Callable[[], Any] = take_screenshot,
        screen_decide_fn: Callable[..., ScreenStep] = decide_next_screen_step,
        screen_exec_fn: Callable[..., str] = execute_screen_step,
    ) -> None:
        self.root = root
        self.root.title("Mini Skydive - Desktop AI Assistant")
        self.root.geometry("780x650")
        self.root.minsize(660, 540)

        ensure_local_dirs()
        self.log_file = LOGS_DIR / "activity.log"

        self.on_approve = on_approve
        self.voice_fn = voice_fn
        self.intent_fn = intent_fn
        self.whatsapp_prepare_fn = whatsapp_prepare_fn
        self.whatsapp_send_fn = whatsapp_send_fn
        self.screenshot_fn = screenshot_fn
        self.screen_decide_fn = screen_decide_fn
        self.screen_exec_fn = screen_exec_fn

        self.stop_event = threading.Event()
        self._ui_queue: "queue.Queue[Callable[[], None]]" = queue.Queue()
        self.pending_plan: List[str] = []
        self.current_intent: Optional[CommandIntent] = None
        self.pending_final_action: Optional[Tuple[str, Dict[str, Any]]] = None
        self.is_busy = False

        # Screen control tracking
        self.screen_step_num = 0
        self.screen_history: List[str] = []

        self._build_ui()
        # Esc hotkey always triggers immediate STOP
        self.root.bind_all("<Escape>", lambda _e: self.trigger_stop())
        self.refresh_queue_badge()
        self._poll_ui_queue()
        self.log("Mini Skydive started. Speak (Mic) or type a command to begin.")

    def _ui_call(self, fn: Callable[[], None]) -> None:
        """Schedule a callback on the Tkinter main thread safely from any thread."""
        self._ui_queue.put(fn)

    def _process_ui_queue(self) -> None:
        """Run all pending UI callbacks queued by background threads."""
        while True:
            try:
                fn = self._ui_queue.get_nowait()
            except queue.Empty:
                break
            fn()

    def _poll_ui_queue(self) -> None:
        self._process_ui_queue()
        self.root.after(20, self._poll_ui_queue)

    def _build_ui(self) -> None:
        """Create all UI widgets (no Plan button; Mic & Run start immediately)."""
        pad = {"padx": 10, "pady": 6}

        header = tk.Frame(self.root)
        header.pack(fill="x", **pad)

        tk.Label(header, text="Mini Skydive", font=("Segoe UI", 15, "bold")).pack(side="left")

        self.status_var = tk.StringVar(value="Status: Ready")
        tk.Label(
            header,
            textvariable=self.status_var,
            font=("Segoe UI", 10),
            fg="#1f4e79",
        ).pack(side="right")

        self.lang_var = tk.StringVar(value="English (India)")
        lang_menu = ttk.Combobox(
            header,
            textvariable=self.lang_var,
            values=list(SUPPORTED_LANGUAGES.keys()),
            state="readonly",
            width=16,
        )
        lang_menu.pack(side="right", padx=(0, 12))
        tk.Label(header, text="Voice Language:", font=("Segoe UI", 9)).pack(side="right", padx=4)

        # Command input frame (Enter or Mic starts immediately)
        cmd_frame = tk.LabelFrame(self.root, text="1. Command (Hindi / Punjabi / English / Mixed)")
        cmd_frame.pack(fill="x", **pad)

        self.command_var = tk.StringVar()
        self.command_entry = tk.Entry(cmd_frame, textvariable=self.command_var, font=("Segoe UI", 11))
        self.command_entry.pack(side="left", fill="x", expand=True, padx=8, pady=8)
        self.command_entry.bind("<Return>", lambda _e: self.handle_command())

        self.mic_btn = tk.Button(
            cmd_frame, text="Mic", width=8, command=self.handle_mic, bg="#e8f0fe"
        )
        self.mic_btn.pack(side="left", padx=4, pady=8)

        self.run_btn = tk.Button(
            cmd_frame, text="Run", width=8, command=self.handle_command, bg="#d2e3fc"
        )
        self.run_btn.pack(side="left", padx=(4, 8), pady=8)

        # Final Approval View frame
        plan_frame = tk.LabelFrame(
            self.root, text="2. Final Approval Preview (Only for Send / Submit / Delete / Settings)"
        )
        plan_frame.pack(fill="both", expand=True, **pad)

        self.plan_text = scrolledtext.ScrolledText(
            plan_frame, height=8, font=("Consolas", 10), state="disabled", wrap="word"
        )
        self.plan_text.pack(fill="both", expand=True, padx=8, pady=8)

        # Approval, Queue & Safety buttons frame
        btn_frame = tk.Frame(self.root)
        btn_frame.pack(fill="x", **pad)

        self.approve_btn = tk.Button(
            btn_frame,
            text="Approve",
            width=11,
            bg="#1e8e3e",
            fg="white",
            font=("Segoe UI", 10, "bold"),
            state="disabled",
            command=self.approve_plan,
        )
        self.approve_btn.pack(side="left", padx=(0, 6))

        self.cancel_btn = tk.Button(
            btn_frame,
            text="Cancel",
            width=11,
            bg="#f1f3f4",
            font=("Segoe UI", 10),
            state="disabled",
            command=self.cancel_plan,
        )
        self.cancel_btn.pack(side="left", padx=(0, 12))

        self.queue_btn = tk.Button(
            btn_frame,
            text="Queue (0)",
            width=12,
            bg="#fef7e0",
            command=self.open_queue_window,
        )
        self.queue_btn.pack(side="left", padx=(0, 6))

        self.check_btn = tk.Button(
            btn_frame,
            text="Check Now",
            width=11,
            bg="#f1f3f4",
            command=self.handle_scheduled_check,
        )
        self.check_btn.pack(side="left")

        # STOP button (plus Esc hotkey) is always enabled
        self.stop_btn = tk.Button(
            btn_frame,
            text="STOP (Esc)",
            width=12,
            bg="#d93025",
            fg="white",
            font=("Segoe UI", 10, "bold"),
            command=self.trigger_stop,
        )
        self.stop_btn.pack(side="right")

        # Activity log frame
        log_frame = tk.LabelFrame(self.root, text="3. Activity Log")
        log_frame.pack(fill="both", expand=True, **pad)

        self.log_text = scrolledtext.ScrolledText(
            log_frame, height=9, font=("Consolas", 9), state="disabled", wrap="word"
        )
        self.log_text.pack(fill="both", expand=True, padx=8, pady=8)

    def log(self, message: str) -> None:
        """Append a timestamped, sanitized message to the Activity Log and local log file."""
        timestamp = datetime.now().strftime("%H:%M:%S")
        line = f"[{timestamp}] {sanitize_error(message)}"

        self.log_text.configure(state="normal")
        self.log_text.insert("end", line + "\n")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

        try:
            with open(self.log_file, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except OSError:
            pass

    def _set_plan_text(self, content: str) -> None:
        self.plan_text.configure(state="normal")
        self.plan_text.delete("1.0", "end")
        self.plan_text.insert("1.0", content)
        self.plan_text.configure(state="disabled")

    def set_final_approval(self, lines: List[str], action_kind: str, payload: Dict[str, Any]) -> None:
        """Show exact final action details and enable Approve/Cancel."""
        self.pending_plan = list(lines)
        self.pending_final_action = (action_kind, payload)
        formatted = "\n".join(f"{i}. {step}" for i, step in enumerate(self.pending_plan, start=1))
        self._set_plan_text(formatted)
        self.approve_btn.configure(state="normal")
        self.cancel_btn.configure(state="normal")
        self.status_var.set("Status: Waiting for Final Approval")

    def refresh_queue_badge(self) -> None:
        """Update Queue (N) button count."""
        count = len(list_pending())
        self.queue_btn.configure(text=f"Queue ({count})")

    def handle_command(self) -> None:
        """Parse command and immediately run safe steps (no Plan button needed)."""
        cmd = self.command_var.get().strip()
        if not cmd:
            self.log("Please type or speak a command first.")
            return

        self.stop_event.clear()
        self.current_intent = None
        self.pending_final_action = None
        self.pending_plan = []
        self._set_plan_text("")
        self.approve_btn.configure(state="disabled")
        self.cancel_btn.configure(state="disabled")
        self.screen_step_num = 0
        self.screen_history = []
        self.run_btn.configure(state="disabled")
        self.status_var.set("Status: Running safe steps...")
        self.log(f"Command received: {cmd}")

        def worker() -> None:
            try:
                intent = self.intent_fn(cmd)
                self._ui_call(lambda i=intent: self._handle_parsed_intent(i))
            except IntentError as exc:
                err_msg = sanitize_error(str(exc))
                self._ui_call(lambda m=err_msg: self._on_error(m))
            except Exception as exc:
                err_msg = sanitize_error(f"Unexpected error: {exc}")
                self._ui_call(lambda m=err_msg: self._on_error(m))

        threading.Thread(target=worker, daemon=True).start()

    def _handle_parsed_intent(self, intent: CommandIntent) -> None:
        """Check clarify/blocked, otherwise immediately run safe steps in background."""
        if self.stop_event.is_set():
            self._finish_run("STOPPED")
            return

        self.current_intent = intent

        if intent.action == "blocked":
            reason = intent.blocked_reason or "Action blocked by safety rules."
            self._set_plan_text(f"PAUSED / BLOCKED:\n{reason}")
            self._finish_run("Blocked", clear_preview=False)
            self.log(f"Blocked: {reason}")
            return

        if intent.needs_clarification or intent.action == "clarify":
            question = intent.clarification_question or "Please clarify your command."
            self._set_plan_text(f"Clarification needed:\n{question}")
            self._finish_run("Needs Clarification", clear_preview=False)
            self.log(f"Clarification needed: {question}")
            return

        self.log(f"Intent understood: {intent.action}. Running safe steps...")
        threading.Thread(target=self._run_safe_phase, daemon=True).start()

    def _run_safe_phase(self) -> None:
        """Run all safe preparation steps automatically; pause only for final approval."""
        intent = self.current_intent
        if intent is None:
            return

        try:
            if intent.action == "whatsapp_send":
                recipient, phone = self.whatsapp_prepare_fn(
                    recipient_name=intent.recipient or "",
                    message=intent.message or "",
                    stop_event=self.stop_event,
                )
                self._ui_call(
                    lambda r=recipient, p=phone, msg=(intent.message or ""): self._request_whatsapp_approval(
                        r, p, msg
                    )
                )

            elif intent.action == "email_check":
                emails = fetch_recent_emails(limit=5)
                if not emails:
                    self._ui_call(lambda: self.log("No recent emails found."))
                for item in emails:
                    if self.stop_event.is_set():
                        break
                    analyzed = classify_and_draft_email(item)
                    draft_path = save_draft_to_file(analyzed)
                    msg = f"Email [{analyzed.category}]: {analyzed.subject}"
                    if draft_path:
                        msg += f" -> Draft saved: {draft_path.name}"
                    self._ui_call(lambda m=msg: self.log(m))
                self._ui_call(lambda: self._finish_run("Done"))

            elif intent.action == "job_match":
                resume_text = read_resume_pdf()
                job_text = intent.goal or ""
                if not job_text or len(job_text) < 40:
                    emails = fetch_recent_emails(limit=5)
                    job_emails = [
                        classify_and_draft_email(e)
                        for e in emails
                        if not self.stop_event.is_set()
                    ]
                    alerts = [e for e in job_emails if e.category == "job"]
                    if not alerts:
                        self._ui_call(lambda: self.log("No job alert emails found."))
                        self._ui_call(lambda: self._finish_run("Done"))
                        return
                    job_text = f"{alerts[0].subject}\n{alerts[0].body_preview}"

                result = match_job_with_resume(job_text, resume_text)
                cl_path = save_cover_letter(result)
                self._ui_call(
                    lambda res=result, p=cl_path: self.log(
                        f"Job Match: {res.job_title} -> {res.match_score}/100 | "
                        f"Cover letter saved: {p.name}"
                    )
                )
                self._ui_call(lambda: self._finish_run("Done"))

            elif intent.action == "screen_control":
                self._run_safe_screen_loop(intent.goal or "Complete task")

            else:
                self._ui_call(lambda a=intent.action: self.log(f"Unsupported action: {a}"))
                self._ui_call(lambda: self._finish_run("Ready"))

        except Exception as exc:
            err_msg = sanitize_error(f"Error: {exc}")
            self._ui_call(lambda m=err_msg: self._on_error(m))

    def _request_whatsapp_approval(self, recipient: str, phone: str, message: str) -> None:
        self.run_btn.configure(state="normal")
        self.log(f"WhatsApp chat opened for {recipient} ({phone}). Waiting for final approval.")
        self.set_final_approval(
            lines=[
                "FINAL APPROVAL: Send WhatsApp Message",
                f"Recipient: {recipient} ({phone})",
                f"Message: {message}",
                "Action: Press Enter in active WhatsApp window",
            ],
            action_kind="whatsapp_send",
            payload={"recipient": recipient, "phone": phone, "message": message},
        )

    def _run_safe_screen_loop(self, goal: str) -> None:
        """Auto-run safe screen steps, verifying each; pause for final action or user manual step."""
        while not self.stop_event.is_set():
            self.screen_step_num += 1
            if self.screen_step_num > MAX_SCREEN_STEPS:
                self._ui_call(
                    lambda: self.log(f"Reached max {MAX_SCREEN_STEPS} steps. Stopping safely.")
                )
                self._ui_call(lambda: self._finish_run("Done"))
                return

            screenshot = self.screenshot_fn()
            step = self.screen_decide_fn(
                goal=goal,
                screenshot=screenshot,
                step_number=self.screen_step_num,
                history=self.screen_history,
            )

            if step.verification_note:
                self._ui_call(
                    lambda n=step.verification_note: self.log(f"Screen check: {n}")
                )

            if step.action_type == "done":
                self._ui_call(lambda d=step.description: self.log(f"Task complete: {d}"))
                self._ui_call(lambda: self._finish_run("Done"))
                return

            if step.action_type == "unexpected":
                self._ui_call(
                    lambda d=step.description: self.log(f"Stopped (unexpected screen): {d}")
                )
                self._ui_call(lambda: self._finish_run("Stopped (Unexpected)"))
                return

            if step.action_type == "pause_for_user":
                self._ui_call(
                    lambda d=step.description: self._on_pause_for_user(d)
                )
                return

            if is_potentially_final_step(step):
                self._ui_call(
                    lambda s=step, g=goal: self._request_screen_final_approval(s, g)
                )
                return

            # Safe step -> execute automatically
            res = self.screen_exec_fn(step, approved_final=False, stop_event=self.stop_event)
            self.screen_history.append(f"{step.description} -> {res}")
            self._ui_call(lambda d=step.description, r=res: self.log(f"Auto step: {d} ({r})"))
            time.sleep(0.4)

        self._ui_call(lambda: self._finish_run("STOPPED"))

    def _on_pause_for_user(self, description: str) -> None:
        self._set_plan_text(
            f"PAUSED FOR USER:\n{description}\n\n"
            "Complete payment / password / OTP / CAPTCHA manually, then run your next command."
        )
        self._finish_run("Paused for User", clear_preview=False)
        self.log(f"Paused for manual step: {description}")

    def _request_screen_final_approval(self, step: ScreenStep, goal: str) -> None:
        self.run_btn.configure(state="normal")
        self.log(f"Final approval required: {step.description}")
        lines = [
            f"FINAL APPROVAL (Screen Step {self.screen_step_num}/{MAX_SCREEN_STEPS})",
            f"Action: {step.description}",
            f"Details: {step.final_details or step.reason or 'May send/submit/delete/change settings'}",
        ]
        self.set_final_approval(
            lines=lines,
            action_kind="screen_final",
            payload={"step": step, "goal": goal},
        )

    def approve_plan(self) -> None:
        """Execute the ONE pending final action after user approval."""
        if not self.pending_final_action and not self.pending_plan:
            return

        self.stop_event.clear()
        self.approve_btn.configure(state="disabled")
        self.cancel_btn.configure(state="disabled")
        self.run_btn.configure(state="disabled")
        self.status_var.set("Status: Executing approved action...")
        self.log("Final action approved by user.")

        if self.on_approve:
            plan_to_run = list(self.pending_plan)

            def worker() -> None:
                try:
                    self.on_approve(plan_to_run, self.stop_event)
                    self._ui_call(lambda: self._finish_run("Done"))
                except Exception as exc:
                    err_msg = sanitize_error(f"Execution error: {exc}")
                    self._ui_call(lambda m=err_msg: self._on_error(m))

            threading.Thread(target=worker, daemon=True).start()
            return

        action_tuple = self.pending_final_action
        self.pending_final_action = None

        def worker() -> None:
            try:
                if not action_tuple:
                    self._ui_call(lambda: self._finish_run("Ready"))
                    return

                kind, payload = action_tuple
                if kind == "whatsapp_send":
                    res = self.whatsapp_send_fn(
                        recipient_name=payload["recipient"],
                        phone=payload["phone"],
                        stop_event=self.stop_event,
                    )
                    self._ui_call(lambda r=res: self.log(r))
                    self._ui_call(lambda: self._finish_run("Done"))

                elif kind == "screen_final":
                    step: ScreenStep = payload["step"]
                    res = self.screen_exec_fn(step, approved_final=True, stop_event=self.stop_event)
                    self.screen_history.append(f"[APPROVED] {step.description} -> {res}")
                    self._ui_call(lambda r=res: self.log(f"Final step executed: {r}"))
                    self._ui_call(lambda: self._finish_run("Done"))

            except Exception as exc:
                err_msg = sanitize_error(f"Execution error: {exc}")
                self._ui_call(lambda m=err_msg: self._on_error(m))

        threading.Thread(target=worker, daemon=True).start()

    def _on_error(self, error_msg: str) -> None:
        self.log(error_msg)
        self._finish_run("Error")

    def _finish_run(self, status_text: str, clear_preview: bool = True) -> None:
        self.pending_plan = []
        self.pending_final_action = None
        if clear_preview:
            self._set_plan_text("")
        self.run_btn.configure(state="normal")
        self.approve_btn.configure(state="disabled")
        self.cancel_btn.configure(state="disabled")
        self.status_var.set(f"Status: {status_text}")

    def cancel_plan(self) -> None:
        """Cancel the pending final action without executing it."""
        self._finish_run("Cancelled")
        self.log("Final action cancelled by user. Nothing sent/submitted.")

    def trigger_stop(self) -> None:
        """Immediately halt all active/pending actions (STOP button or Esc key)."""
        self.stop_event.set()
        self._finish_run("STOPPED")
        self.log("STOP triggered! All active/pending actions halted.")

    def handle_scheduled_check(self) -> None:
        """Run email check in background and save pending approvals to Queue."""
        self.log("Running scheduled email check...")
        self.check_btn.configure(state="disabled")

        def worker() -> None:
            try:
                added = run_scheduled_email_check(limit=3)
                self._ui_call(lambda c=len(added): self._on_check_done(c))
            except Exception as exc:
                err_msg = sanitize_error(str(exc))
                self._ui_call(lambda m=err_msg: self._on_check_error(m))

        threading.Thread(target=worker, daemon=True).start()

    def _on_check_done(self, count: int) -> None:
        self.check_btn.configure(state="normal")
        self.refresh_queue_badge()
        self.log(f"Scheduled check complete: {count} new item(s) added to Queue.")

    def _on_check_error(self, err: str) -> None:
        self.check_btn.configure(state="normal")
        self.status_var.set("Status: Error")
        self.log(f"Scheduled check error: {sanitize_error(err)}")

    def open_queue_window(self) -> None:
        """Open a simple window showing pending approvals with Approve/Reject buttons."""
        win = tk.Toplevel(self.root)
        win.title("Approval Queue")
        win.geometry("560x380")

        pending = list_pending()
        if not pending:
            tk.Label(win, text="No pending items in the approval queue.", padx=20, pady=20).pack()
            return

        for item in pending:
            row = tk.Frame(win, relief="groove", borderwidth=1, padx=8, pady=6)
            row.pack(fill="x", padx=10, pady=4)

            tk.Label(row, text=item.summary, anchor="w", wraplength=340, justify="left").pack(
                side="left", fill="x", expand=True
            )

            def on_decide(q_item=item, decision="approved", frame=row) -> None:
                resolve_action(q_item.id, decision)
                if decision == "approved" and q_item.payload.get("draft_reply"):
                    save_draft_to_file(
                        EmailItem(
                            uid=q_item.id,
                            sender=q_item.payload.get("sender", ""),
                            subject=q_item.payload.get("subject", "Queued Reply"),
                            body_preview=q_item.payload.get("body_preview", ""),
                            category="important",
                            draft_reply=q_item.payload.get("draft_reply", ""),
                        )
                    )
                self.log(f"Queue item {q_item.id} {decision}.")
                self.refresh_queue_badge()
                frame.destroy()

            tk.Button(
                row,
                text="Approve",
                bg="#1e8e3e",
                fg="white",
                command=lambda q=item, f=row: on_decide(q, "approved", f),
            ).pack(side="right", padx=4)
            tk.Button(
                row,
                text="Reject",
                bg="#f1f3f4",
                command=lambda q=item, f=row: on_decide(q, "rejected", f),
            ).pack(side="right", padx=4)

    def handle_mic(self) -> None:
        """Record voice in a background thread and start immediately when recognized."""
        if self.is_busy:
            return

        self.is_busy = True
        self.stop_event.clear()
        self.mic_btn.configure(state="disabled", text="Listening...")
        self.status_var.set("Status: Listening...")

        lang_label = self.lang_var.get()
        lang_code = SUPPORTED_LANGUAGES.get(lang_label, "en-IN")
        self.log(f"Listening ({lang_label})...")

        def worker() -> None:
            try:
                text = self.voice_fn(language_code=lang_code, stop_event=self.stop_event)
                self._ui_call(lambda t=text: self._on_voice_success(t))
            except VoiceError as exc:
                err_msg = sanitize_error(str(exc))
                self._ui_call(lambda m=err_msg: self._on_voice_error(m))
            except Exception as exc:
                err_msg = sanitize_error(f"Unexpected mic error: {exc}")
                self._ui_call(lambda m=err_msg: self._on_voice_error(m))

        threading.Thread(target=worker, daemon=True).start()

    def _on_voice_success(self, text: str) -> None:
        self.is_busy = False
        self.mic_btn.configure(state="normal", text="Mic")
        self.command_var.set(text)
        self.log(f"Voice recognized: {text}")
        # Start immediately — no Plan button!
        self.handle_command()

    def _on_voice_error(self, error_msg: str) -> None:
        self.is_busy = False
        self.mic_btn.configure(state="normal", text="Mic")
        self.run_btn.configure(state="normal")
        self.status_var.set("Status: Error")
        self.log(sanitize_error(error_msg))
