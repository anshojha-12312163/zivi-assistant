"""Entry point for Zivi Voice Assistant."""

import customtkinter as ctk
from src.ui import ZiviApp


def main() -> None:
    root = ctk.CTk()
    ZiviApp(root, prompt_api_key_if_missing=True, auto_listen_default=True)
    root.mainloop()


if __name__ == "__main__":
    main()
