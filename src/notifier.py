"""Windows Desktop Notifications & Built-in Speech Synthesis (TTS) for Zivi."""

import os
import subprocess
import threading
from typing import Callable, Optional


def speak_text(text: str, enabled: bool = True) -> None:
    """Speak a short status/notification aloud using Windows SpeechSynthesizer."""
    if not enabled or not text.strip() or "PYTEST_CURRENT_TEST" in os.environ:
        return

    clean = text.strip().replace("'", " ")[:240]

    def _run() -> None:
        try:
            ps = (
                "Add-Type -AssemblyName System.Speech; "
                "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                f"$s.Speak('{clean}')"
            )
            subprocess.Popen(
                ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps],
                shell=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except Exception:
            pass

    threading.Thread(target=_run, daemon=True).start()


def notify_user(
    title: str,
    message: str,
    speak: bool = False,
    on_fallback: Optional[Callable[[str], None]] = None,
) -> bool:
    """Show a Windows balloon/toast notification without blocking the UI."""
    clean_title = (title.strip() or "Zivi Assistant").replace("'", " ")
    clean_msg = message.strip().replace("'", " ")[:200]

    if "PYTEST_CURRENT_TEST" in os.environ:
        return True

    if speak:
        speak_text(f"{clean_title}. {clean_msg}", enabled=True)

    def _balloon() -> None:
        try:
            ps_script = (
                "Add-Type -AssemblyName System.Windows.Forms; "
                "$n = New-Object System.Windows.Forms.NotifyIcon; "
                "$n.Icon = [System.Drawing.SystemIcons]::Information; "
                "$n.Visible = $true; "
                f"$n.ShowBalloonTip(5000, '{clean_title}', '{clean_msg}', "
                "[System.Windows.Forms.ToolTipIcon]::Info); "
                "Start-Sleep -Seconds 5; $n.Dispose()"
            )
            subprocess.Popen(
                ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps_script],
                shell=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except Exception:
            if callable(on_fallback):
                on_fallback(f"{clean_title}: {clean_msg}")

    threading.Thread(target=_balloon, daemon=True).start()
    return True
