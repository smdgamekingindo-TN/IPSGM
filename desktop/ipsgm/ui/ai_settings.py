from __future__ import annotations

import json
import threading
from pathlib import Path
from tkinter import messagebox
from urllib.request import Request, urlopen
import tkinter as tk

import customtkinter as ctk

from ipsgm.ui.window_utils import fit_window

from ipsgm.config import get_data_dir


DEFAULT_SETTINGS = {
    "enabled": True,
    "endpoint": "http://127.0.0.1:9931/v1/chat/completions",
    "model": "ggml-org/Qwen3.5-0.8B-GGUF",
    "timeout_seconds": 90,
}


def _settings_path() -> Path:
    return get_data_dir() / "ai_assistant.json"


def load_ai_settings() -> dict:
    settings = dict(DEFAULT_SETTINGS)
    try:
        stored = json.loads(_settings_path().read_text(encoding="utf-8"))
        if isinstance(stored, dict):
            settings.update({key: stored[key] for key in DEFAULT_SETTINGS if key in stored})
    except (OSError, json.JSONDecodeError):
        pass
    return settings


def save_ai_settings(settings: dict) -> None:
    endpoint = str(settings.get("endpoint") or "").strip()
    model = str(settings.get("model") or "").strip()
    try:
        timeout = int(settings.get("timeout_seconds", DEFAULT_SETTINGS["timeout_seconds"]))
    except (TypeError, ValueError) as exc:
        raise ValueError("Timeout must be a whole number of seconds.") from exc
    if not endpoint.startswith(("http://", "https://")):
        raise ValueError("Endpoint must start with http:// or https://.")
    if not endpoint.endswith("/chat/completions"):
        raise ValueError("Use an OpenAI-compatible chat completions endpoint ending in /chat/completions.")
    if not model:
        raise ValueError("Model name is required.")
    if not 5 <= timeout <= 600:
        raise ValueError("Timeout must be between 5 and 600 seconds.")
    payload = {
        "enabled": bool(settings.get("enabled", True)),
        "endpoint": endpoint,
        "model": model,
        "timeout_seconds": timeout,
    }
    _settings_path().write_text(json.dumps(payload, indent=2), encoding="utf-8")


class AIAssistantSettingsWindow(ctk.CTkToplevel):
    """Configures an optional local OpenAI-compatible AI endpoint."""

    def __init__(self, master):
        super().__init__(master)
        self.master_app = master
        self.title("IPSGM · AI Assistant Configuration")
        fit_window(self, 760, 590, 540, 420)
        self.configure(fg_color=("#F4F6FA", "#111827"))
        self.protocol("WM_DELETE_WINDOW", self.close)
        master.withdraw()
        settings = load_ai_settings()

        content = ctk.CTkScrollableFrame(self, fg_color="transparent")
        content.pack(fill="both", expand=True)
        ctk.CTkLabel(content, text="AI Assistant Configuration", font=ctk.CTkFont(size=25, weight="bold")).pack(anchor="w", padx=24, pady=(22, 4))
        ctk.CTkLabel(
            content,
            text="Configure the local model used for spreadsheet column suggestions. AI suggestions never import data automatically; review mappings before importing.",
            wraplength=700, justify="left",
        ).pack(anchor="w", padx=24, pady=(0, 18))

        body = ctk.CTkFrame(content)
        body.pack(fill="both", expand=True, padx=24, pady=(0, 16))
        self.enabled_var = tk.BooleanVar(value=bool(settings["enabled"]))
        ctk.CTkCheckBox(body, text="Enable AI-assisted column mapping", variable=self.enabled_var).pack(anchor="w", padx=18, pady=(18, 12))

        ctk.CTkLabel(body, text="OpenAI-compatible Chat Completions URL").pack(anchor="w", padx=18, pady=(8, 4))
        self.endpoint_entry = ctk.CTkEntry(body, height=38)
        self.endpoint_entry.pack(fill="x", padx=18)
        self.endpoint_entry.insert(0, settings["endpoint"])

        ctk.CTkLabel(body, text="Model ID (must match the model loaded by your server)").pack(anchor="w", padx=18, pady=(14, 4))
        self.model_entry = ctk.CTkEntry(body, height=38)
        self.model_entry.pack(fill="x", padx=18)
        self.model_entry.insert(0, settings["model"])

        ctk.CTkLabel(body, text="Request timeout (seconds)").pack(anchor="w", padx=18, pady=(14, 4))
        self.timeout_entry = ctk.CTkEntry(body, height=38, width=180)
        self.timeout_entry.pack(anchor="w", padx=18)
        self.timeout_entry.insert(0, str(settings["timeout_seconds"]))

        self.status_label = ctk.CTkLabel(body, text=f"Settings file: {_settings_path()}", wraplength=680, justify="left", text_color=("gray40", "gray70"))
        self.status_label.pack(anchor="w", padx=18, pady=(18, 8))

        actions = ctk.CTkFrame(content, fg_color="transparent")
        actions.pack(fill="x", padx=24, pady=(0, 20))
        ctk.CTkButton(actions, text="Save Configuration", command=self.save, width=170).pack(side="left")
        self.test_button = ctk.CTkButton(
            actions, text="Test Connection", command=self.test_connection,
            width=150, fg_color="#276749", hover_color="#1F5139")
        self.test_button.pack(side="left", padx=8)
        ctk.CTkButton(actions, text="Close", command=self.close, width=100, fg_color="gray").pack(side="right")

    def _collect(self):
        return {
            "enabled": self.enabled_var.get(),
            "endpoint": self.endpoint_entry.get(),
            "model": self.model_entry.get(),
            "timeout_seconds": self.timeout_entry.get(),
        }

    def save(self):
        try:
            save_ai_settings(self._collect())
            self.status_label.configure(text=f"Saved to {_settings_path()}")
            messagebox.showinfo("AI settings saved", "AI Assistant configuration saved.", parent=self)
        except Exception as exc:
            messagebox.showerror("Invalid AI configuration", str(exc), parent=self)

    def test_connection(self):
        try:
            settings = self._collect()
            save_ai_settings(settings)
            timeout = int(settings["timeout_seconds"])
        except Exception as exc:
            messagebox.showerror("Invalid AI configuration", str(exc), parent=self)
            return

        self.test_button.configure(state="disabled", text="Testing…")
        self.status_label.configure(
            text=f"Connecting to {settings['endpoint']} using model {settings['model']}…")

        def worker():
            error = None
            reply = None
            try:
                payload = {
                    "model": settings["model"],
                    "messages": [{"role": "user", "content": "Reply with OK only."}],
                    "max_tokens": 16,
                    "temperature": 0,
                }
                request = Request(
                    settings["endpoint"],
                    data=json.dumps(payload).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urlopen(request, timeout=timeout) as response:
                    data = json.loads(response.read().decode("utf-8"))
                choices = data.get("choices") or []
                if not choices or not isinstance(choices[0].get("message"), dict):
                    raise ValueError("Server responded, but no chat completion was returned.")
                reply = str(choices[0]["message"].get("content") or "").strip()
                if not reply:
                    raise ValueError("Server returned an empty model response.")
            except Exception as exc:
                error = str(exc)

            def finish():
                if not self.winfo_exists():
                    return
                self.test_button.configure(state="normal", text="Test Connection")
                if error:
                    self.status_label.configure(text=f"Connection failed: {error}")
                    messagebox.showerror("AI connection failed", error, parent=self)
                else:
                    self.status_label.configure(
                        text=f"Connection successful · Model: {settings['model']} · Response: {reply[:100]}")

            try:
                self.after(0, finish)
            except tk.TclError:
                pass

        threading.Thread(target=worker, daemon=True).start()

    def close(self):
        self.destroy()
        if self.master_app.winfo_exists():
            self.master_app.deiconify()
            self.master_app.lift()
