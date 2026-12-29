"""Entry point for Mini Skydive Desktop UI."""

import tkinter as tk
from src.ui import MiniSkydiveApp


def main() -> None:
    root = tk.Tk()
    MiniSkydiveApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
