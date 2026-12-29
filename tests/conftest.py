"""Shared pytest fixtures for Mini Skydive."""

import tkinter as tk
import pytest


@pytest.fixture(scope="session")
def tk_root():
    """Create one hidden Tkinter root for the entire pytest session."""
    root = tk.Tk()
    root.withdraw()
    yield root
    root.destroy()
