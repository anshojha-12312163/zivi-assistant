"""Zivi Voice Assistant — Modern CustomTkinter UI (Phase 1: Items 1-6 + Safety 11-12)."""

from datetime import datetime
import json
import queue
import re
import threading
import time
import tkinter as tk
from typing import Any, Callable, Dict, List, Optional, Tuple

import customtkinter as ctk

from src.agent import AgentStep, execute_agent_step, run_general_agent
from src.approval_queue import add_pending_action
from src.config import (
    LOGS_DIR,
    MAX_SCREEN_STEPS,
    USER_DATA_DIR,
    delete_gemini_api_key,
    ensure_local_dirs,
    has_gemini_api_key,
    load_user_settings,
    sanitize_error,
    save_gemini_api_key,
    save_user_settings,
)
from src.context import ConversationContext, resolve_follow_up
from src.dev_helper import commit_and_push_changes, inspect_git_changes
from src.email_helper import classify_and_draft_email, fetch_recent_emails, save_draft_to_file
from src.intent import (
    CommandIntent,
    IntentError,
    is_approval_phrase,
    is_cancel_phrase,
    parse_intent,
)
from src.job_helper import match_job_with_resume, read_resume_pdf, save_cover_letter
from src.launcher import is_open_command, open_targets_locally
from src.notifier import notify_user, speak_text
from src.router import (
    route_command_locally,
    run_fast_media,
    run_fast_youtube,
    run_fast_youtube_inpage_search,
    run_fast_youtube_play_result,
)
from src.screen_control import (
    ScreenStep,
    decide_next_screen_step,
    execute_screen_step,
    is_potentially_final_step,
    take_screenshot,
)
from src.voice import (
    SUPPORTED_LANGUAGES,
    VoiceError,
    extract_after_wake_word,
    record_and_transcribe,
)
from src.whatsapp import CONTACTS_PATH, confirm_send_whatsapp, load_contacts, prepare_whatsapp_chat

_VOICE_STOP_RE = re.compile(
    r"^(?:stop|stop\s*listening|stop\s*zivi|ruko|band\s*karo|bas\s*karo|chup\s*ho\s*jao)$",
    re.IGNORECASE,
)

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")


class ZiviApp:
    """Modern Zivi Voice Assistant UI with Sidebar, Floating Mic, and Single Final Approval."""

    def __init__(
        self,
        root: Any,
        on_approve: Optional[Callable[[List[str], threading.Event], None]] = None,
        voice_fn: Callable[..., str] = record_and_transcribe,
        intent_fn: Callable[[str], CommandIntent] = parse_intent,
        open_fn: Callable[..., Tuple[List[str], List[str]]] = open_targets_locally,
        whatsapp_prepare_fn: Callable[..., Tuple[str, str]] = prepare_whatsapp_chat,
        whatsapp_send_fn: Callable[..., str] = confirm_send_whatsapp,
        screenshot_fn: Callable[[], Any] = take_screenshot,
        screen_decide_fn: Callable[..., ScreenStep] = decide_next_screen_step,
        screen_exec_fn: Callable[..., str] = execute_screen_step,
        agent_run_fn: Callable[..., Any] = run_general_agent,
        agent_exec_fn: Callable[..., Any] = execute_agent_step,
        prompt_api_key_if_missing: bool = False,
        auto_listen_default: bool = False,
    ) -> None:
        self.root = root
        self.root.title("Zivi — Windows Voice Assistant")
        self.root.geometry("940x680")
        self.root.minsize(780, 560)

        ensure_local_dirs()
        self.log_file = LOGS_DIR / "activity.log"

        self.on_approve = on_approve
        self.voice_fn = voice_fn
        self.intent_fn = intent_fn
        self.open_fn = open_fn
        self.whatsapp_prepare_fn = whatsapp_prepare_fn
        self.whatsapp_send_fn = whatsapp_send_fn
        self.screenshot_fn = screenshot_fn
        self.screen_decide_fn = screen_decide_fn
        self.screen_exec_fn = screen_exec_fn
        self.agent_run_fn = agent_run_fn
        self.agent_exec_fn = agent_exec_fn

        self.stop_event = threading.Event()
        self._ui_queue: "queue.Queue[Callable[[], None]]" = queue.Queue()
        self.context = ConversationContext()

        self.pending_plan: List[str] = []
        self.current_intent: Optional[CommandIntent] = None
        self.pending_final_action: Optional[Tuple[str, Dict[str, Any]]] = None
        saved_cfg = load_user_settings() if auto_listen_default else {}
        self.is_busy = False
        self.wake_word_var = ctk.BooleanVar(value=False)  # Off by default
        self.hands_free_var = ctk.BooleanVar(
            value=bool(saved_cfg.get("hands_free", auto_listen_default))
        )
        self.tts_var = ctk.BooleanVar(value=bool(saved_cfg.get("tts", True)))
        self.theme_var = ctk.StringVar(value="dark")
        self.lang_var = ctk.StringVar(value="English (India)")

        self._anim_step = 0
        self._anim_job: Optional[str] = None
        self.floating_win: Optional[ctk.CTkToplevel] = None
        self.approval_popup: Optional[ctk.CTkToplevel] = None

        self.screen_step_num = 0
        self.screen_history: List[str] = []

        self._build_layout()
        self.root.bind_all("<Escape>", lambda _e: self.trigger_stop())
        self._poll_ui_queue()
        self.log(f"Zivi ready (Data folder: {USER_DATA_DIR}). Speak with Mic or type a command.")
        if prompt_api_key_if_missing and not has_gemini_api_key():
            self.root.after(200, self.open_api_key_setup_dialog)
        elif auto_listen_default and self.hands_free_var.get():
            self.root.after(900, self._schedule_hands_free_listen)

    def _build_layout(self) -> None:
        """Build Sidebar + Top Bar (with always-visible STOP) + Tab Pages."""
        self.root.grid_columnconfigure(1, weight=1)
        self.root.grid_rowconfigure(1, weight=1)

        # Sidebar
        self.sidebar = ctk.CTkFrame(
            self.root, width=200, corner_radius=0, fg_color=("#F1F5F9", "#0F172A")
        )
        self.sidebar.grid(row=0, column=0, rowspan=2, sticky="nsew")
        self.sidebar.grid_propagate(False)

        ctk.CTkLabel(
            self.sidebar,
            text="Zivi AI",
            font=ctk.CTkFont(size=24, weight="bold"),
            text_color=("#0F172A", "#F8FAFC"),
        ).pack(pady=(22, 2))
        ctk.CTkLabel(
            self.sidebar,
            text="Windows PC Agent",
            font=ctk.CTkFont(size=12),
            text_color=("#64748B", "#94A3B8"),
        ).pack(pady=(0, 18))

        self.nav_buttons: Dict[str, ctk.CTkButton] = {}
        for name in ("Home", "Jobs", "Email", "Contacts", "History", "Settings"):
            btn = ctk.CTkButton(
                self.sidebar,
                text=f"  {name}",
                height=38,
                corner_radius=10,
                anchor="w",
                fg_color="transparent",
                hover_color=("#E2E8F0", "#1E293B"),
                text_color=("gray10", "gray90"),
                font=ctk.CTkFont(size=13, weight="bold"),
                command=lambda n=name: self.show_page(n),
            )
            btn.pack(fill="x", padx=12, pady=3)
            self.nav_buttons[name] = btn

        ctk.CTkButton(
            self.sidebar,
            text="Floating Mic",
            height=36,
            corner_radius=10,
            fg_color=("#2563EB", "#2563EB"),
            hover_color=("#1D4ED8", "#1D4ED8"),
            font=ctk.CTkFont(size=13, weight="bold"),
            command=self.open_floating_mic,
        ).pack(side="bottom", fill="x", padx=12, pady=(4, 16))

        # Top Bar (Status + Always-visible STOP)
        self.topbar = ctk.CTkFrame(
            self.root, height=58, corner_radius=0, fg_color=("#FFFFFF", "#111827")
        )
        self.topbar.grid(row=0, column=1, sticky="ew")

        self.status_var = ctk.StringVar(value="Ready")
        self.status_label = ctk.CTkLabel(
            self.topbar,
            textvariable=self.status_var,
            font=ctk.CTkFont(size=13, weight="bold"),
            fg_color=("#E2E8F0", "#1E293B"),
            corner_radius=8,
            padx=12,
            pady=4,
        )
        self.status_label.pack(side="left", padx=(16, 8), pady=12)

        self.context_var = ctk.StringVar(value="Context: none")
        ctk.CTkLabel(
            self.topbar,
            textvariable=self.context_var,
            font=ctk.CTkFont(size=12),
            text_color=("#64748B", "#94A3B8"),
        ).pack(side="left", padx=8)

        self.stop_btn = ctk.CTkButton(
            self.topbar,
            text="STOP (Esc)",
            width=120,
            height=36,
            corner_radius=10,
            fg_color="#EF4444",
            hover_color="#DC2626",
            font=ctk.CTkFont(size=13, weight="bold"),
            command=self.trigger_stop,
        )
        self.stop_btn.pack(side="right", padx=16, pady=10)

        # Page container
        self.page_container = ctk.CTkFrame(self.root, corner_radius=0, fg_color="transparent")
        self.page_container.grid(row=1, column=1, sticky="nsew", padx=14, pady=12)
        self.page_container.grid_rowconfigure(0, weight=1)
        self.page_container.grid_columnconfigure(0, weight=1)

        self.pages: Dict[str, ctk.CTkFrame] = {}
        self._build_home_page()
        self._build_jobs_page()
        self._build_email_page()
        self._build_contacts_page()
        self._build_history_page()
        self._build_settings_page()

        self.show_page("Home")

    def _build_home_page(self) -> None:
        page = ctk.CTkFrame(self.page_container, fg_color="transparent")
        self.pages["Home"] = page

        # Mic + Live Transcript Card
        mic_card = ctk.CTkFrame(
            page,
            corner_radius=16,
            border_width=1,
            border_color=("#CBD5E1", "#334155"),
            fg_color=("#FFFFFF", "#1E293B"),
        )
        mic_card.pack(fill="x", pady=(0, 10))

        mic_top = ctk.CTkFrame(mic_card, fg_color="transparent")
        mic_top.pack(pady=(14, 8))

        self.mic_btn = ctk.CTkButton(
            mic_top,
            text="Tap to Speak",
            width=190,
            height=50,
            corner_radius=25,
            fg_color="#2563EB",
            hover_color="#1D4ED8",
            font=ctk.CTkFont(size=15, weight="bold"),
            command=self.handle_mic,
        )
        self.mic_btn.pack(side="left", padx=(0, 14))

        self.always_on_switch = ctk.CTkSwitch(
            mic_top,
            text="Always-On Voice",
            variable=self.hands_free_var,
            command=self._on_toggle_always_on_voice,
            font=ctk.CTkFont(size=12, weight="bold"),
        )
        self.always_on_switch.pack(side="left")

        self.transcript_var = ctk.StringVar(value="Speak or type any Windows task...")
        ctk.CTkLabel(
            mic_card,
            textvariable=self.transcript_var,
            font=ctk.CTkFont(size=13),
            text_color=("#334155", "#CBD5E1"),
            wraplength=640,
        ).pack(pady=(0, 10), padx=14)

        cmd_row = ctk.CTkFrame(mic_card, fg_color="transparent")
        cmd_row.pack(fill="x", padx=14, pady=(0, 10))

        self.command_var = ctk.StringVar()
        self.command_entry = ctk.CTkEntry(
            cmd_row,
            textvariable=self.command_var,
            placeholder_text="Type any command (English / Hindi / Hinglish / Punjabi)...",
            height=40,
            corner_radius=12,
        )
        self.command_entry.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self.command_entry.bind("<Return>", lambda _e: self.handle_command())

        self.run_btn = ctk.CTkButton(
            cmd_row,
            text="Run",
            width=88,
            height=40,
            corner_radius=12,
            fg_color="#2563EB",
            hover_color="#1D4ED8",
            font=ctk.CTkFont(size=13, weight="bold"),
            command=self.handle_command,
        )
        self.run_btn.pack(side="left")

        quick_row = ctk.CTkFrame(mic_card, fg_color="transparent")
        quick_row.pack(fill="x", padx=14, pady=(0, 12))
        for label, cmd_text in (
            ("Open Chrome", "open chrome"),
            ("Open Notepad", "open notepad"),
            ("Volume Up", "volume up"),
            ("Mute", "mute"),
            ("Check Emails", "check my recent emails"),
        ):
            ctk.CTkButton(
                quick_row,
                text=label,
                height=28,
                corner_radius=14,
                fg_color=("#E2E8F0", "#334155"),
                hover_color=("#CBD5E1", "#475569"),
                text_color=("#0F172A", "#F8FAFC"),
                font=ctk.CTkFont(size=11, weight="bold"),
                command=lambda c=cmd_text: self._run_quick_chip(c),
            ).pack(side="left", padx=(0, 6))

        # Approval Card
        approval_card = ctk.CTkFrame(
            page,
            corner_radius=16,
            border_width=1,
            border_color=("#CBD5E1", "#334155"),
            fg_color=("#FFFFFF", "#1E293B"),
        )
        approval_card.pack(fill="x", pady=(0, 10))

        ctk.CTkLabel(
            approval_card,
            text="Final Approval (Only for Send / Submit / Delete / Upload / Commit / Push / Settings)",
            font=ctk.CTkFont(size=12, weight="bold"),
        ).pack(anchor="w", padx=14, pady=(10, 4))

        self.plan_text = ctk.CTkTextbox(approval_card, height=95, corner_radius=10)
        self.plan_text.pack(fill="x", padx=14, pady=(0, 8))
        self.plan_text.configure(state="disabled")

        btn_row = ctk.CTkFrame(approval_card, fg_color="transparent")
        btn_row.pack(fill="x", padx=14, pady=(0, 12))

        self.approve_btn = ctk.CTkButton(
            btn_row,
            text="Approve (or say 'haan bhejo')",
            fg_color="#1e8e3e",
            hover_color="#166e30",
            state="disabled",
            command=self.approve_plan,
        )
        self.approve_btn.pack(side="left", padx=(0, 8))

        self.cancel_btn = ctk.CTkButton(
            btn_row,
            text="Cancel",
            fg_color="gray40",
            state="disabled",
            command=self.cancel_plan,
        )
        self.cancel_btn.pack(side="left")

        # Activity Log Card
        log_card = ctk.CTkFrame(page, corner_radius=14)
        log_card.pack(fill="both", expand=True)

        ctk.CTkLabel(
            log_card, text="Activity Log", font=ctk.CTkFont(size=12, weight="bold")
        ).pack(anchor="w", padx=14, pady=(10, 4))

        self.log_text = ctk.CTkTextbox(log_card, corner_radius=10)
        self.log_text.pack(fill="both", expand=True, padx=14, pady=(0, 12))
        self.log_text.configure(state="disabled")

    def _build_jobs_page(self) -> None:
        page = ctk.CTkFrame(self.page_container, corner_radius=14)
        self.pages["Jobs"] = page
        ctk.CTkLabel(page, text="Jobs Helper", font=ctk.CTkFont(size=18, weight="bold")).pack(
            anchor="w", padx=18, pady=(18, 6)
        )
        ctk.CTkLabel(
            page,
            text="Role & city search, resume scoring, honest cover letters, and jobs.csv tracking (Phase 2).",
            wraplength=600,
        ).pack(anchor="w", padx=18, pady=6)

    def _build_email_page(self) -> None:
        page = ctk.CTkFrame(self.page_container, corner_radius=14)
        self.pages["Email"] = page
        ctk.CTkLabel(page, text="Gmail Helper", font=ctk.CTkFont(size=18, weight="bold")).pack(
            anchor="w", padx=18, pady=(18, 6)
        )
        ctk.CTkLabel(
            page,
            text="Sort Gmail into job / important / other and save reply drafts locally. Never sends without approval.",
            wraplength=600,
        ).pack(anchor="w", padx=18, pady=6)

    def _build_contacts_page(self) -> None:
        page = ctk.CTkFrame(self.page_container, corner_radius=14)
        self.pages["Contacts"] = page
        ctk.CTkLabel(page, text="Contacts (data/contacts.json)", font=ctk.CTkFont(size=18, weight="bold")).pack(
            anchor="w", padx=18, pady=(18, 8)
        )
        self.contacts_box = ctk.CTkTextbox(page, height=260, corner_radius=10)
        self.contacts_box.pack(fill="both", expand=True, padx=18, pady=(0, 12))
        ctk.CTkButton(page, text="Refresh Contacts", command=self._refresh_contacts_view).pack(
            anchor="w", padx=18, pady=(0, 16)
        )

    def _refresh_contacts_view(self) -> None:
        self.contacts_box.configure(state="normal")
        self.contacts_box.delete("1.0", "end")
        try:
            contacts = load_contacts(CONTACTS_PATH)
            for name, phone in contacts.items():
                self.contacts_box.insert("end", f"{name}: {phone}\n")
        except Exception as exc:
            self.contacts_box.insert("end", f"{exc}\n")
        self.contacts_box.configure(state="disabled")

    def _build_history_page(self) -> None:
        page = ctk.CTkFrame(self.page_container, corner_radius=14)
        self.pages["History"] = page
        ctk.CTkLabel(page, text="Action History", font=ctk.CTkFont(size=18, weight="bold")).pack(
            anchor="w", padx=18, pady=(18, 8)
        )
        self.history_box = ctk.CTkTextbox(page, corner_radius=10)
        self.history_box.pack(fill="both", expand=True, padx=18, pady=(0, 12))
        ctk.CTkButton(page, text="Reload History", command=self._refresh_history_view).pack(
            anchor="w", padx=18, pady=(0, 16)
        )

    def _refresh_history_view(self) -> None:
        self.history_box.configure(state="normal")
        self.history_box.delete("1.0", "end")
        if self.log_file.exists():
            self.history_box.insert("end", self.log_file.read_text(encoding="utf-8"))
        self.history_box.configure(state="disabled")

    def _build_settings_page(self) -> None:
        page = ctk.CTkFrame(self.page_container, corner_radius=14)
        self.pages["Settings"] = page

        ctk.CTkLabel(page, text="Settings & Privacy", font=ctk.CTkFont(size=18, weight="bold")).pack(
            anchor="w", padx=18, pady=(18, 12)
        )

        ctk.CTkLabel(page, text="Theme:").pack(anchor="w", padx=18, pady=(4, 2))
        ctk.CTkSegmentedButton(
            page,
            values=["dark", "light"],
            variable=self.theme_var,
            command=self._change_theme,
        ).pack(anchor="w", padx=18, pady=(0, 12))

        ctk.CTkLabel(page, text="Voice Language:").pack(anchor="w", padx=18, pady=(4, 2))
        ctk.CTkOptionMenu(
            page,
            values=list(SUPPORTED_LANGUAGES.keys()),
            variable=self.lang_var,
        ).pack(anchor="w", padx=18, pady=(0, 12))

        ctk.CTkSwitch(
            page,
            text="Enable 'Hey Zivi' Wake Word (off by default)",
            variable=self.wake_word_var,
        ).pack(anchor="w", padx=18, pady=(4, 8))

        ctk.CTkSwitch(
            page,
            text="Hands-Free Auto-Listen (keeps listening after each command)",
            variable=self.hands_free_var,
        ).pack(anchor="w", padx=18, pady=(4, 8))

        ctk.CTkSwitch(
            page,
            text="Speak Replies & Notifications Aloud (TTS)",
            variable=self.tts_var,
        ).pack(anchor="w", padx=18, pady=(4, 14))

        key_row = ctk.CTkFrame(page, fg_color="transparent")
        key_row.pack(fill="x", padx=18, pady=(0, 12))
        ctk.CTkButton(
            key_row,
            text="Set / Update Gemini API Key",
            command=self.open_api_key_setup_dialog,
        ).pack(side="left", padx=(0, 8))
        ctk.CTkButton(
            key_row,
            text="Clear Stored Key",
            fg_color="gray40",
            command=self._clear_stored_api_key,
        ).pack(side="left")

        ctk.CTkLabel(
            page,
            text=f"User data folder: {USER_DATA_DIR}",
            text_color=("gray30", "gray70"),
        ).pack(anchor="w", padx=18, pady=(0, 10))

        ctk.CTkLabel(
            page,
            text=(
                "What goes to Google?\n"
                "• Open by voice (apps, folders, websites): NOTHING leaves your PC.\n"
                "• Mic button: voice audio goes to Google Speech Recognition.\n"
                "• AI commands / Email / Jobs / Screenshots: sent to Gemini API only when used.\n"
                "• .env secrets, contacts.json, jobs.csv, and logs stay local forever."
            ),
            justify="left",
            wraplength=620,
        ).pack(anchor="w", padx=18, pady=8)

    def _change_theme(self, mode: str) -> None:
        ctk.set_appearance_mode(mode)

    def show_page(self, name: str) -> None:
        """Switch active sidebar page."""
        for page_name, frame in self.pages.items():
            if page_name == name:
                frame.grid(row=0, column=0, sticky="nsew")
                self.nav_buttons[page_name].configure(fg_color=("gray80", "gray25"))
            else:
                frame.grid_forget()
                self.nav_buttons[page_name].configure(fg_color="transparent")
        if name == "Contacts":
            self._refresh_contacts_view()
        elif name == "History":
            self._refresh_history_view()

    def open_floating_mic(self) -> None:
        """Open a compact always-on-top floating mic + STOP window."""
        if self.floating_win and self.floating_win.winfo_exists():
            self.floating_win.focus()
            return
        win = ctk.CTkToplevel(self.root)
        win.title("Zivi Mic")
        win.geometry("220x95")
        win.attributes("-topmost", True)
        self.floating_win = win

        ctk.CTkButton(win, text="Speak", width=90, command=self.handle_mic).pack(
            side="left", padx=10, pady=20
        )
        ctk.CTkButton(
            win,
            text="STOP",
            width=90,
            fg_color="#d93025",
            hover_color="#b3261e",
            command=self.trigger_stop,
        ).pack(side="right", padx=10, pady=20)

    def _ui_call(self, fn: Callable[[], None]) -> None:
        self._ui_queue.put(fn)

    def _process_ui_queue(self) -> None:
        while True:
            try:
                fn = self._ui_queue.get_nowait()
            except queue.Empty:
                break
            fn()

    def _poll_ui_queue(self) -> None:
        self._process_ui_queue()
        self.root.after(20, self._poll_ui_queue)

    def log(self, message: str) -> None:
        """Append a clean, secret-free log line to UI and logs/activity.log."""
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

    def _update_context_label(self) -> None:
        parts = []
        if self.context.last_app:
            parts.append(f"App: {self.context.last_app}")
        if self.context.last_contact:
            parts.append(f"Contact: {self.context.last_contact}")
        self.context_var.set(" | ".join(parts) if parts else "Context: none")

    def set_final_approval(self, lines: List[str], action_kind: str, payload: Dict[str, Any]) -> None:
        """Show exact final action details and open Approval Popup."""
        self.pending_plan = list(lines)
        self.pending_final_action = (action_kind, payload)
        formatted = "\n".join(lines)
        self._set_plan_text(formatted)
        self.approve_btn.configure(state="normal")
        self.cancel_btn.configure(state="normal")
        self.status_var.set("Waiting for Approval")
        notify_user(
            title="Zivi — Approval Needed",
            message=lines[0] if lines else "Please confirm final action.",
            speak=self.tts_var.get(),
        )
        self._show_approval_popup(formatted)

    def _show_approval_popup(self, details: str) -> None:
        """Show a clean Approval Popup window (only when final action awaits approval)."""
        if self.approval_popup and self.approval_popup.winfo_exists():
            self.approval_popup.destroy()
        pop = ctk.CTkToplevel(self.root)
        pop.title("Zivi — Final Approval")
        pop.geometry("460x260")
        pop.attributes("-topmost", True)
        self.approval_popup = pop

        ctk.CTkLabel(
            pop, text="Confirm Final Action", font=ctk.CTkFont(size=15, weight="bold")
        ).pack(pady=(14, 6))
        box = ctk.CTkTextbox(pop, height=130, corner_radius=10)
        box.pack(fill="both", expand=True, padx=16, pady=6)
        box.insert("1.0", details)
        box.configure(state="disabled")

        row = ctk.CTkFrame(pop, fg_color="transparent")
        row.pack(pady=(4, 14))
        ctk.CTkButton(
            row, text="Approve", fg_color="#1e8e3e", command=self.approve_plan
        ).pack(side="left", padx=8)
        ctk.CTkButton(
            row, text="Cancel", fg_color="gray40", command=self.cancel_plan
        ).pack(side="left", padx=8)

    def _clear_stored_api_key(self) -> None:
        delete_gemini_api_key()
        self.log("Removed Gemini API key from Windows Credential Manager.")

    def open_api_key_setup_dialog(self) -> None:
        """First-run / Settings dialog to save the user's Gemini API key in Windows Credential Manager."""
        win = ctk.CTkToplevel(self.root)
        win.title("Welcome to Zivi — Gemini API Key Setup")
        win.geometry("480x270")
        win.attributes("-topmost", True)
        win.grab_set()

        ctk.CTkLabel(
            win,
            text="Welcome to Zivi",
            font=ctk.CTkFont(size=20, weight="bold"),
        ).pack(pady=(18, 4))
        ctk.CTkLabel(
            win,
            text=(
                "Enter your personal Google Gemini API key.\n"
                "It is stored locally in Windows Credential Manager (never uploaded or shared)."
            ),
            wraplength=430,
            justify="center",
        ).pack(pady=(0, 12), padx=18)

        key_var = ctk.StringVar()
        entry = ctk.CTkEntry(
            win,
            textvariable=key_var,
            placeholder_text="AIza...",
            show="*",
            width=400,
            height=38,
        )
        entry.pack(pady=(0, 6))
        entry.focus_set()

        err_var = ctk.StringVar(value="")
        ctk.CTkLabel(win, textvariable=err_var, text_color="#EF4444").pack(pady=(0, 6))

        def _save() -> None:
            try:
                save_gemini_api_key(key_var.get())
                self.log("Gemini API key saved securely to Windows Credential Manager.")
                win.destroy()
            except Exception as exc:
                err_var.set(str(exc))

        row = ctk.CTkFrame(win, fg_color="transparent")
        row.pack(pady=(4, 14))
        ctk.CTkButton(row, text="Save Key", fg_color="#10B981", hover_color="#059669", command=_save).pack(
            side="left", padx=8
        )
        ctk.CTkButton(row, text="Later (Local Open Only)", fg_color="gray40", command=win.destroy).pack(
            side="left", padx=8
        )

    def _run_quick_chip(self, cmd_text: str) -> None:
        self.command_var.set(cmd_text)
        self.handle_command()

    def _close_approval_popup(self) -> None:
        if self.approval_popup and self.approval_popup.winfo_exists():
            self.approval_popup.destroy()
        self.approval_popup = None

    def handle_command(self) -> None:
        """Run user command immediately (local open-by-voice first, else Gemini)."""
        cmd = self.command_var.get().strip()
        if not cmd:
            self.log("Please speak or type a command first.")
            return

        # Voice/text immediate STOP (also turns off Always-On Voice)
        if _VOICE_STOP_RE.match(cmd):
            self.hands_free_var.set(False)
            self.trigger_stop()
            return

        # Voice/text approval or cancel when a final action is waiting
        if self.pending_final_action is not None:
            if is_approval_phrase(cmd):
                self.log(f"Voice/text approval received: '{cmd}'")
                self.approve_plan()
                return
            if is_cancel_phrase(cmd):
                self.log(f"Cancelled by voice/text: '{cmd}'")
                self.cancel_plan()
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
        self.transcript_var.set(cmd)
        self.log(f"Command: {cmd}")

        # Item 5: Resolve follow-up pronouns ('usme', 'isko')
        resolved_cmd, clarify_q = resolve_follow_up(cmd, self.context)
        if clarify_q:
            self._set_plan_text(clarify_q)
            self._finish_run("Needs Clarification", clear_preview=False)
            self.log(clarify_q)
            return

        # Fast direct local routing (YouTube, volume/media, or open-by-voice) before Gemini
        route = route_command_locally(resolved_cmd, context=self.context)
        if route.route == "fast_youtube_play_result":
            res = run_fast_youtube_play_result(index=route.index)
            if res.ok:
                self.context.last_app = "youtube"
                self.context.record_turn(resolved_cmd, res.output)
                self._update_context_label()
                self.log(res.output)
                speak_text(res.output, enabled=self.tts_var.get())
                self.status_var.set("Done")
                return
            # Fallback to Vision if UIA couldn't locate video link on the YouTube page
            self.run_btn.configure(state="disabled")
            self.status_var.set("Playing video on YouTube...")
            threading.Thread(
                target=lambda idx=route.index: self._run_safe_screen_loop(
                    f"Click and play video #{idx} on the open YouTube page"
                ),
                daemon=True,
            ).start()
            return

        if route.route == "fast_youtube_inpage_search" and route.query:
            res = run_fast_youtube_inpage_search(route.query)
            self.context.last_app = "youtube"
            self.context.record_turn(resolved_cmd, res.output)
            self._update_context_label()
            self.log(res.output)
            speak_text(res.output, enabled=self.tts_var.get())
            self.status_var.set("Done" if res.ok else "Error")
            return

        if route.route == "fast_youtube" and route.query:
            try:
                res = run_fast_youtube(route.query)
                self.context.last_app = "youtube"
                self.context.last_url = res.details.get("url")
                self.context.record_turn(resolved_cmd, res.output)
                self._update_context_label()
                self.log(res.output)
                speak_text(res.output, enabled=self.tts_var.get())
                self.status_var.set("Done" if res.ok else "Error")
            except Exception as exc:
                self._on_error(str(exc))
            return

        if route.route == "fast_media" and route.media_action:
            try:
                res = run_fast_media(route.media_action)
                self.context.record_turn(resolved_cmd, res.output)
                self.log(res.output)
                self.status_var.set("Done" if res.ok else "Error")
            except Exception as exc:
                self._on_error(str(exc))
            return

        if route.route == "fast_open":
            try:
                opened, not_found = self.open_fn(resolved_cmd)
            except Exception as exc:
                self._on_error(str(exc))
                return
            if opened:
                self.context.last_app = opened[-1]
                self.context.record_turn(resolved_cmd, f"Opened {', '.join(opened)}")
                self._update_context_label()
                msg = f"Opened: {', '.join(opened)}"
                self.log(msg)
                self.status_var.set(msg)
            if not_found:
                self.log(f"Could not find to open: {', '.join(not_found)}")
                if not opened:
                    self.status_var.set("Target not found")
            return

        # Otherwise parse with Gemini in background
        self.run_btn.configure(state="disabled")
        self.status_var.set("Understanding...")

        def worker() -> None:
            try:
                intent = self.intent_fn(resolved_cmd)
                self._ui_call(lambda i=intent: self._handle_parsed_intent(i))
            except IntentError as exc:
                self._ui_call(lambda m=str(exc): self._on_error(m))
            except Exception as exc:
                self._ui_call(lambda m=f"Something went wrong: {exc}": self._on_error(m))

        threading.Thread(target=worker, daemon=True).start()

    def _handle_parsed_intent(self, intent: CommandIntent) -> None:
        if self.stop_event.is_set():
            self._finish_run("Stopped")
            return

        self.current_intent = intent
        if intent.recipient:
            self.context.last_contact = intent.recipient
            self._update_context_label()

        if intent.action == "blocked":
            reason = intent.blocked_reason or "Blocked for your safety."
            self._set_plan_text(reason)
            self._finish_run("Paused / Blocked", clear_preview=False)
            self.log(reason)
            return

        if intent.needs_clarification or intent.action == "clarify":
            question = intent.clarification_question or "Could you clarify what you want?"
            self._set_plan_text(question)
            self._finish_run("Needs Clarification", clear_preview=False)
            self.log(question)
            return

        self.status_var.set("Running safe steps...")
        if intent.user_reply:
            self.log(intent.user_reply)
        threading.Thread(target=self._run_safe_phase, daemon=True).start()

    def _run_safe_phase(self) -> None:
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
                self.context.last_app = "whatsapp"
                self.context.last_contact = recipient
                self._ui_call(self._update_context_label)
                self._ui_call(
                    lambda r=recipient, p=phone, msg=(intent.message or ""): self._request_whatsapp_approval(
                        r, p, msg
                    )
                )

            elif intent.action == "email_check":
                emails = fetch_recent_emails(limit=5)
                for item in emails:
                    if self.stop_event.is_set():
                        break
                    analyzed = classify_and_draft_email(item)
                    draft_path = save_draft_to_file(analyzed)
                    msg = f"Email [{analyzed.category}]: {analyzed.subject}"
                    if draft_path:
                        msg += f" (Draft: {draft_path.name})"
                    self._ui_call(lambda m=msg: self.log(m))
                self._ui_call(lambda: self._finish_run("Done"))

            elif intent.action == "job_match":
                resume_text = read_resume_pdf()
                result = match_job_with_resume(intent.goal or "", resume_text)
                cl_path = save_cover_letter(result)
                self._ui_call(
                    lambda r=result, p=cl_path: self.log(
                        f"Job Match: {r.job_title} ({r.match_score}/100) -> {p.name}"
                    )
                )
                self._ui_call(lambda: self._finish_run("Done"))

            elif intent.action == "job_auto_apply":
                emails = fetch_recent_emails(limit=5)
                resume_text = read_resume_pdf()
                prepared = 0
                last_summary = ""
                for item in emails:
                    if self.stop_event.is_set():
                        break
                    analyzed = classify_and_draft_email(item)
                    if analyzed.category == "job":
                        match_res = match_job_with_resume(f"{analyzed.subject}\n{analyzed.summary}", resume_text)
                        cl_path = save_cover_letter(match_res)
                        add_pending_action(
                            action_type="job_apply",
                            summary=f"{match_res.job_title} ({match_res.match_score}/100)",
                            payload={"sender": item.sender, "cover_letter": str(cl_path)},
                        )
                        prepared += 1
                        last_summary = f"{match_res.job_title} ({match_res.match_score}/100) -> {cl_path.name}"
                        self._ui_call(lambda s=last_summary: self.log(f"Prepared job application: {s}"))
                if prepared > 0:
                    self._ui_call(
                        lambda n=prepared, s=last_summary: self.set_final_approval(
                            lines=[
                                f"Prepared {n} Job Application(s) from Gmail",
                                f"Latest: {s}",
                                "Approve to mark queued application ready to submit.",
                            ],
                            action_kind="job_auto_apply",
                            payload={"count": prepared, "summary": s},
                        )
                    )
                else:
                    self._ui_call(lambda: self.log("No new job emails found in recent inbox."))
                    self._ui_call(lambda: self._finish_run("Done"))

            elif intent.action == "git_auto_commit":
                summary = inspect_git_changes()
                goal_lower = (intent.goal or "").lower()
                wants_push = "push" in goal_lower
                self._ui_call(
                    lambda s=summary, p=wants_push: self.set_final_approval(
                        lines=[
                            f"Git {'Commit & Push' if p else 'Commit'} on branch '{s.branch}'",
                            f"Changed ({len(s.changed_files)}): {', '.join(s.changed_files[:6])}",
                            f"Message: {s.suggested_message}",
                        ],
                        action_kind="git_commit",
                        payload={"message": s.suggested_message, "push": p},
                    )
                )

            elif intent.action == "screen_control":
                self._run_safe_screen_loop(intent.goal or "Complete task")

            elif intent.action == "general_agent":
                self._run_general_agent_loop(intent.goal or self.transcript_var.get() or "Complete task")

            else:
                self._ui_call(lambda: self.log("I am not sure how to do that yet."))
                self._ui_call(lambda: self._finish_run("Ready"))

        except Exception as exc:
            self._ui_call(lambda m=str(exc): self._on_error(m))

    def _request_whatsapp_approval(self, recipient: str, phone: str, message: str) -> None:
        self.run_btn.configure(state="normal")
        self.log(f"WhatsApp opened for {recipient} ({phone}). Waiting for approval.")
        self.set_final_approval(
            lines=[
                "Send WhatsApp Message?",
                f"To: {recipient} ({phone})",
                f"Message: {message}",
            ],
            action_kind="whatsapp_send",
            payload={"recipient": recipient, "phone": phone, "message": message},
        )

    def _run_safe_screen_loop(self, goal: str) -> None:
        while not self.stop_event.is_set():
            self.screen_step_num += 1
            if self.screen_step_num > MAX_SCREEN_STEPS:
                self._ui_call(lambda: self.log(f"Reached {MAX_SCREEN_STEPS} steps limit."))
                self._ui_call(lambda: self._finish_run("Done"))
                return

            screenshot = self.screenshot_fn()
            step = self.screen_decide_fn(
                goal=goal,
                screenshot=screenshot,
                step_number=self.screen_step_num,
                history=self.screen_history,
            )

            if step.action_type == "done":
                self._ui_call(lambda d=step.description: self.log(f"Done: {d}"))
                self._ui_call(lambda: self._finish_run("Done"))
                return

            if step.action_type in ("unexpected", "pause_for_user"):
                self._ui_call(lambda d=step.description: self._on_pause_for_user(d))
                return

            if is_potentially_final_step(step):
                self._ui_call(lambda s=step, g=goal: self._request_screen_final_approval(s, g))
                return

            res = self.screen_exec_fn(step, approved_final=False, stop_event=self.stop_event)
            self.screen_history.append(f"{step.description} -> {res}")
            self._ui_call(lambda d=step.description: self.log(f"Step: {d}"))
            time.sleep(0.4)

        self._ui_call(lambda: self._finish_run("Stopped"))

    def _on_pause_for_user(self, description: str) -> None:
        self._set_plan_text(f"Paused for you:\n{description}")
        self._finish_run("Paused for User", clear_preview=False)
        self.log(f"Paused: {description}")

    def _request_screen_final_approval(self, step: ScreenStep, goal: str) -> None:
        self.run_btn.configure(state="normal")
        self.set_final_approval(
            lines=[
                f"Screen Step {self.screen_step_num}/{MAX_SCREEN_STEPS}",
                f"Action: {step.description}",
                f"Details: {step.final_details or step.reason}",
            ],
            action_kind="screen_final",
            payload={"step": step, "goal": goal},
        )

    def _run_general_agent_loop(self, goal: str) -> None:
        result = self.agent_run_fn(
            goal=goal,
            context=self.context,
            stop_event=self.stop_event,
            on_log=lambda m: self._ui_call(lambda msg=m: self.log(msg)),
            screenshot_fn=self.screenshot_fn,
            screen_decide_fn=self.screen_decide_fn,
            screen_exec_fn=self.screen_exec_fn,
        )
        self._ui_call(self._update_context_label)

        if result.status == "done":
            self._ui_call(lambda m=result.message: self.log(f"Done: {m}"))
            self._ui_call(lambda: self._finish_run("Done"))
        elif result.status == "needs_approval" and result.pending_step is not None:
            self._ui_call(
                lambda s=result.pending_step, g=goal, msg=result.message: self._request_agent_final_approval(
                    s, g, msg
                )
            )
        elif result.status == "paused":
            self._ui_call(lambda m=result.message: self._on_pause_for_user(m))
        elif result.status == "blocked":
            def _show_blocked() -> None:
                self._set_plan_text(result.message)
                self._finish_run("Paused / Blocked", clear_preview=False)
                self.log(result.message)

            self._ui_call(_show_blocked)
        elif result.status == "stopped":
            self._ui_call(lambda: self._finish_run("Stopped"))
        else:
            self._ui_call(lambda m=result.message: self._on_error(m))

    def _request_agent_final_approval(self, step: AgentStep, goal: str, details: str) -> None:
        self.run_btn.configure(state="normal")
        self.set_final_approval(
            lines=[
                f"Agent Action: {step.description}",
                f"Tool: {step.tool}",
                f"Details: {details}",
            ],
            action_kind="agent_final",
            payload={"step": step, "goal": goal},
        )

    def approve_plan(self) -> None:
        """Execute the ONE pending final action after approval."""
        if not self.pending_final_action and not self.pending_plan:
            return

        self._close_approval_popup()
        self.stop_event.clear()
        self.approve_btn.configure(state="disabled")
        self.cancel_btn.configure(state="disabled")
        self.run_btn.configure(state="disabled")
        self.status_var.set("Sending / Executing...")
        self.log("Approved by user.")

        if self.on_approve:
            plan_to_run = list(self.pending_plan)

            def worker() -> None:
                try:
                    self.on_approve(plan_to_run, self.stop_event)
                    self._ui_call(lambda: self._finish_run("Done"))
                except Exception as exc:
                    self._ui_call(lambda m=f"Error: {exc}": self._on_error(m))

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
                    self._ui_call(lambda r=res: self.log(f"Executed: {r}"))
                    self._ui_call(lambda: self._finish_run("Done"))
                elif kind == "agent_final":
                    agent_step: AgentStep = payload["step"]
                    res = self.agent_exec_fn(agent_step, approved=True, stop_event=self.stop_event)
                    self._ui_call(lambda r=res: self.log(f"Executed: {r.output}"))
                    self._ui_call(lambda: self._finish_run("Done"))
                elif kind == "git_commit":
                    res = commit_and_push_changes(
                        commit_message=payload["message"],
                        approved=True,
                        push=bool(payload.get("push")),
                    )
                    self._ui_call(lambda r=res: self.log(r))
                    self._ui_call(lambda: self._finish_run("Done"))
                elif kind == "job_auto_apply":
                    self._ui_call(
                        lambda: self.log(
                            f"Approved {payload.get('count', 1)} job application(s). Saved in Approval Queue."
                        )
                    )
                    self._ui_call(lambda: self._finish_run("Done"))
            except Exception as exc:
                self._ui_call(lambda m=f"Error: {exc}": self._on_error(m))

        threading.Thread(target=worker, daemon=True).start()

    def _on_error(self, error_msg: str) -> None:
        self.log(error_msg)
        self._finish_run("Error")

    def _finish_run(self, status_text: str, clear_preview: bool = True) -> None:
        self._close_approval_popup()
        self.pending_plan = []
        self.pending_final_action = None
        if clear_preview:
            self._set_plan_text("")
        self.run_btn.configure(state="normal")
        self.approve_btn.configure(state="disabled")
        self.cancel_btn.configure(state="disabled")
        self.status_var.set(status_text)

    def cancel_plan(self) -> None:
        self._finish_run("Cancelled")
        self.log("Cancelled. Nothing was sent or changed.")

    def trigger_stop(self) -> None:
        """Immediately halt everything (STOP button or Esc key)."""
        self.stop_event.set()
        self._stop_listening_animation()
        self._finish_run("Stopped")
        self.log("STOP pressed! Everything halted.")

    def _start_listening_animation(self) -> None:
        dots = ["Listening.", "Listening..", "Listening..."]
        self.mic_btn.configure(text=dots[self._anim_step % 3], fg_color="#d93025")
        self._anim_step += 1
        self._anim_job = self.root.after(300, self._start_listening_animation)

    def _stop_listening_animation(self) -> None:
        if self._anim_job:
            try:
                self.root.after_cancel(self._anim_job)
            except Exception:
                pass
            self._anim_job = None
        self.mic_btn.configure(state="normal", text="Tap to Speak", fg_color=("#3B8ED0", "#1F6AA5"))

    def handle_mic(self) -> None:
        """Record voice and immediately run command (respecting optional Hey Zivi wake word)."""
        if self.is_busy:
            return

        self.is_busy = True
        self.stop_event.clear()
        self.mic_btn.configure(state="disabled")
        self.status_var.set("Listening...")
        self._start_listening_animation()

        lang_label = self.lang_var.get()
        lang_code = SUPPORTED_LANGUAGES.get(lang_label, "en-IN")
        self.log(f"Listening ({lang_label})...")

        def worker() -> None:
            try:
                text = self.voice_fn(language_code=lang_code, stop_event=self.stop_event)
                self._ui_call(lambda t=text: self._on_voice_success(t))
            except VoiceError as exc:
                self._ui_call(lambda m=str(exc): self._on_voice_error(m))
            except Exception as exc:
                self._ui_call(lambda m=f"Mic error: {exc}": self._on_voice_error(m))

        threading.Thread(target=worker, daemon=True).start()

    def _on_voice_success(self, text: str) -> None:
        self.is_busy = False
        self._stop_listening_animation()
        self.transcript_var.set(text)

        triggered, clean_cmd = extract_after_wake_word(text, wake_word_enabled=self.wake_word_var.get())
        if not triggered:
            self.status_var.set("Ready (waiting for 'Hey Zivi')")
            self.log(f"Ignored (wake word 'Hey Zivi' is ON): {text}")
            return

        self.command_var.set(clean_cmd)
        self.handle_command()
        if self.hands_free_var.get() and not self.stop_event.is_set():
            self.root.after(1500, self._schedule_hands_free_listen)

    def _on_toggle_always_on_voice(self) -> None:
        enabled = bool(self.hands_free_var.get())
        save_user_settings({"hands_free": enabled, "tts": bool(self.tts_var.get())})
        if enabled:
            self.stop_event.clear()
            self.log("Always-On Voice enabled.")
            self._schedule_hands_free_listen()
        else:
            self.log("Always-On Voice turned off.")

    def _schedule_hands_free_listen(self) -> None:
        if self.hands_free_var.get() and not self.stop_event.is_set() and not self.is_busy:
            self.handle_mic()

    def _on_voice_error(self, error_msg: str) -> None:
        self.is_busy = False
        self._stop_listening_animation()
        self.run_btn.configure(state="normal")
        self.status_var.set("Ready" if self.hands_free_var.get() else "Error")
        self.log(error_msg)
        # Keep Always-On Voice running across harmless silence/timeout
        if (
            self.hands_free_var.get()
            and not self.stop_event.is_set()
            and "Stopped" not in error_msg
        ):
            self.root.after(800, self._schedule_hands_free_listen)
