"""Shared pytest fixtures for Zivi Voice Assistant."""

import customtkinter as ctk
import pytest


@pytest.fixture(scope="session")
def tk_root():
    """Create one hidden CustomTkinter root for the entire pytest session."""
    root = ctk.CTk()
    root.withdraw()
    yield root
    root.destroy()
