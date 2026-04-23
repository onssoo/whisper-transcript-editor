#!/usr/bin/env python3
"""
Whisper Transcript Editor
Local GUI tool for audio transcription using OpenAI Whisper.
Edit transcripts, correct speaker names, add metadata, and save as Markdown.

Usage:
    python3 whisper-transcript-editor.py

Requirements:
    pip install -U openai-whisper
    # ffmpeg must be on PATH (whisper depends on it)

Optional (heavy, slow on CPU):
    pip install pyannote.audio
    # Then uncomment the diarization block below and set HF_TOKEN.
"""

import os
import re
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, scrolledtext
from datetime import datetime

# ---------------------------------------------------------------------------
# Optional: automatic speaker diarization via pyannote.audio
# ---------------------------------------------------------------------------
PYANNOTE_AVAILABLE = False
PYANNOTE_PIPELINE = None
# try:
#     from pyannote.audio import Pipeline
#     PYANNOTE_AVAILABLE = True
# except ImportError:
#     pass

# ---------------------------------------------------------------------------
# Whisper import (soft-fail with helpful message)
# ---------------------------------------------------------------------------
try:
    import whisper as whisper_module
except ImportError:
    whisper_module = None

# ---------------------------------------------------------------------------
# Apple Silicon acceleration (MPS via PyTorch)
# ---------------------------------------------------------------------------
_WHY_DEVICE = "cpu"
if whisper_module is not None:
    try:
        import torch
        if torch.backends.mps.is_available() and torch.backends.mps.is_built():
            _WHY_DEVICE = "mps"
    except Exception:
        pass


class WhisperTranscriptEditor:
    # Regex to parse lines like: [00:00 - 00:05] Unknown: some text here
    SEGMENT_RE = re.compile(
        r'^\s*\[([\d:]+(?:\.\d+)?)\s*[-–~]\s*([\d:]+(?:\.\d+)?)\]\s*([^:]+):\s*(.*)$'
    )

    def __init__(self, root):
        self.root = root
        self.root.title("Whisper Transcript Editor")
        self.audio_path = None
        self.whisper_model = None
        self._loaded_model_name = None
        self.model_name = tk.StringVar(value="medium")

        self._build_ui()
        self._after_init()

    # ------------------------------------------------------------------
    # UI Construction
    # ------------------------------------------------------------------
    def _build_ui(self):
        self.root.geometry("1080x780")
        self.root.minsize(860, 500)
        self.root.grid_rowconfigure(3, weight=1)
        self.root.grid_columnconfigure(0, weight=1)

        # ================================================================
        # ROW 0 — Audio file + Browse
        # ================================================================
        row0 = ttk.Frame(self.root, padding=6)
        row0.grid(row=0, column=0, sticky=tk.EW, padx=6, pady=(6, 0))
        row0.grid_columnconfigure(1, weight=1)

        ttk.Button(row0, text="Browse…", command=self._browse, width=10).grid(row=0, column=0, padx=4)
        self.file_lbl = ttk.Label(row0, text="No file selected", foreground="gray")
        self.file_lbl.grid(row=0, column=1, sticky=tk.W, padx=5)

        # ================================================================
        # ROW 1 — Model + Transcribe + Status
        # ================================================================
        row1 = ttk.Frame(self.root, padding=6)
        row1.grid(row=1, column=0, sticky=tk.EW, padx=6, pady=(0, 0))

        ttk.Label(row1, text="Model:").grid(row=0, column=0, sticky=tk.W)
        mdl_combo = ttk.Combobox(
            row1, textvariable=self.model_name,
            values=["tiny", "base", "small", "medium", "large"],
            state="readonly", width=8
        )
        mdl_combo.grid(row=0, column=1, padx=4)

        ttk.Button(row1, text="▶  Transcribe", command=self._start_transcribe, width=14).grid(
            row=0, column=2, padx=8)

        self.status_lbl = ttk.Label(row1, text="Ready", foreground="blue")
        self.status_lbl.grid(row=0, column=3, sticky=tk.W)

        # ================================================================
        # ROW 2 — Metadata + Save
        # ================================================================
        meta = ttk.Frame(self.root, padding=4)
        meta.grid(row=2, column=0, sticky=tk.EW, padx=6, pady=(4, 0))
        meta.grid_columnconfigure(5, weight=1)

        ttk.Label(meta, text="Date:").grid(row=0, column=0, sticky=tk.W)
        self.ent_date = ttk.Entry(meta, width=11)
        self.ent_date.grid(row=0, column=1, sticky=tk.W, padx=2)
        self.ent_date.insert(0, datetime.now().strftime("%Y-%m-%d"))

        ttk.Label(meta, text="Location:").grid(row=0, column=2, sticky=tk.W, padx=(10, 0))
        self.ent_location = ttk.Entry(meta, width=16)
        self.ent_location.grid(row=0, column=3, sticky=tk.W, padx=2)

        ttk.Label(meta, text="Topic:").grid(row=0, column=4, sticky=tk.W, padx=(10, 0))
        self.ent_topic = ttk.Entry(meta, width=22)
        self.ent_topic.grid(row=0, column=5, sticky=tk.W, padx=2)

        ttk.Button(meta, text="💾  Save Markdown", command=self._save, width=14).grid(
            row=0, column=6, sticky=tk.E, padx=(10, 2))
        ttk.Button(meta, text="🗑  Clear", command=self._clear, width=8).grid(
            row=0, column=7, sticky=tk.E, padx=2)

        ttk.Label(meta, text="Notes:").grid(row=1, column=0, sticky=tk.W, pady=(4, 0))
        self.ent_notes = ttk.Entry(meta)
        self.ent_notes.grid(row=1, column=1, columnspan=7, sticky=tk.EW, padx=2, pady=(4, 0))

        # ================================================================
        # ROW 3 — Main content: sidebar + editor
        # ================================================================
        main_area = ttk.Frame(self.root)
        main_area.grid(row=3, column=0, sticky=tk.NSEW, padx=6, pady=(4, 6))
        main_area.grid_rowconfigure(0, weight=1)
        main_area.grid_columnconfigure(1, weight=1)

        # -- Sidebar (left, fixed width) --
        sidebar = ttk.LabelFrame(main_area, text=" Speakers ", padding=5, width=175)
        sidebar.grid(row=0, column=0, sticky=tk.NS, padx=(0, 4))
        sidebar.grid_propagate(False)
        sidebar.grid_rowconfigure(3, weight=1)

        ttk.Label(sidebar, text="Names:").grid(row=0, column=0, sticky=tk.W)
        self.ent_speakers = ttk.Entry(sidebar, width=14)
        self.ent_speakers.grid(row=0, column=0, sticky=tk.EW, pady=(0, 2))
        ttk.Label(sidebar, text="(Alice, Bob)", foreground="gray", font=("", 9)).grid(
            row=1, column=0, sticky=tk.W, pady=(0, 6))

        ttk.Button(sidebar, text="🎯 Auto Assign", command=self._auto_assign_speakers).grid(
            row=2, column=0, sticky=tk.EW, pady=(0, 6))

        self.spk_btn_container = ttk.Frame(sidebar)
        self.spk_btn_container.grid(row=3, column=0, sticky=tk.NSEW, pady=(0, 6))

        # Bottom-left hint, slightly larger
        dev_hint = f"device: {_WHY_DEVICE.upper()}\n"
        if _WHY_DEVICE == "mps":
            dev_hint += "Metal (Apple Silicon)\n\n"
        else:
            dev_hint += "\n"
        hint = ttk.Label(
            sidebar,
            text=(
                f"{dev_hint}"
                "medium = fast, good\n"
                "large  = best quality\n"
                "(16 GB handles both)\n\n"
                "Shortcuts:\n"
                "Cmd+1..9  assign speaker\n"
                "Cmd+S     save markdown\n\n"
                "Click a transcript line,\n"
                "then a speaker button."
            ),
            foreground="gray", justify=tk.LEFT, font=("", 10)
        )
        hint.grid(row=4, column=0, sticky=tk.EW, pady=(0, 0))

        # -- Editor (right, expands) --
        self.editor = scrolledtext.ScrolledText(
            main_area, wrap=tk.WORD, font=("Menlo", 14),
            padx=10, pady=10, undo=True, maxundo=-1
        )
        self.editor.grid(row=0, column=1, sticky=tk.NSEW)

        # ---------- Shortcuts ----------
        self.root.bind("<Command-s>", lambda _e: self._save())
        self.root.bind("<Control-s>", lambda _e: self._save())
        for i in range(1, 10):
            self.root.bind(f"<Command-Key-{i}>", lambda e, idx=i-1: self._assign_speaker_by_index(idx))
            self.root.bind(f"<Control-Key-{i}>", lambda e, idx=i-1: self._assign_speaker_by_index(idx))

    def _rebuild_speaker_buttons(self):
        """Rebuild quick-assign speaker buttons based on the Speakers field."""
        for w in self.spk_btn_container.winfo_children():
            w.destroy()
        speakers = [s.strip() for s in self.ent_speakers.get().split(",") if s.strip()]
        for idx, name in enumerate(speakers[:9]):
            label = f"{idx+1}. {name}"
            ttk.Button(
                self.spk_btn_container, text=label,
                command=lambda n=name: self._assign_speaker_to_current_line(n)
            ).pack(fill=tk.X, pady=2)

    def _get_current_line_text(self):
        """Get the full text of the line where the cursor currently is."""
        index = self.editor.index(tk.INSERT)
        line_num = int(index.split(".")[0])
        line_start = f"{line_num}.0"
        line_end = f"{line_num}.end"
        return self.editor.get(line_start, line_end)

    def _assign_speaker_to_current_line(self, speaker_name):
        """Replace the speaker name on the current cursor line."""
        index = self.editor.index(tk.INSERT)
        line_num = int(index.split(".")[0])
        line_start = f"{line_num}.0"
        line_end = f"{line_num}.end"
        line_text = self.editor.get(line_start, line_end)
        if not line_text.strip():
            self.set_status("Click on a transcript line first.")
            return
        new_line = self.SEGMENT_RE.sub(lambda m: f"[{m.group(1)} - {m.group(2)}] {speaker_name}: {m.group(4)}", line_text)
        if new_line == line_text:
            self.set_status("Not a segment line. Move cursor to a [timestamp] line.")
            return
        self.editor.delete(line_start, line_end)
        self.editor.insert(line_start, new_line)
        next_line = f"{line_num + 1}.0"
        self.editor.mark_set(tk.INSERT, next_line)
        self.editor.see(next_line)
        self.set_status(f"Assigned speaker '{speaker_name}' — moved to next line.")

    def _assign_speaker_by_index(self, idx):
        """Keyboard shortcut handler for Cmd/Ctrl + number."""
        speakers = [s.strip() for s in self.ent_speakers.get().split(",") if s.strip()]
        if 0 <= idx < len(speakers):
            self._assign_speaker_to_current_line(speakers[idx])

    def _auto_assign_speakers(self):
        """If 1 speaker given, replace all Unknown. If multiple, rebuild buttons."""
        speakers = [s.strip() for s in self.ent_speakers.get().split(",") if s.strip()]
        if not speakers:
            messagebox.showinfo("No speakers", "Enter speaker names in the Speakers field first.")
            return
        if len(speakers) == 1:
            name = speakers[0]
            content = self.editor.get("1.0", tk.END)
            new_content = self.SEGMENT_RE.sub(
                lambda m: f"[{m.group(1)} - {m.group(2)}] {name}: {m.group(4)}", content
            )
            self.editor.delete("1.0", tk.END)
            self.editor.insert("1.0", new_content)
            self.set_status(f"All segments assigned to '{name}'.")
        else:
            self._rebuild_speaker_buttons()
            self.set_status(f"Speaker buttons ready: {', '.join(speakers)}. Click a line, then a button.")

    def _after_init(self):
        if whisper_module is None:
            self.set_status("WARNING: openai-whisper not installed. Run: pip install -U openai-whisper")
        else:
            dev = f" on {_WHY_DEVICE.upper()}" if _WHY_DEVICE != "cpu" else ""
            self.set_status(f"Ready{dev} — select an audio file and hit Transcribe.")
        self._macos_activate()

    def _macos_activate(self):
        """Bring tkinter window to front when launched as a macOS .app bundle."""
        if os.uname().sysname != 'Darwin':
            return
        self.root.lift()
        self.root.attributes('-topmost', True)
        self.root.after_idle(lambda: self.root.attributes('-topmost', False))
        os.system("""/usr/bin/osascript -e 'tell application "System Events" to set frontmost of process "Python" to true' 2>/dev/null &""")

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def set_status(self, msg):
        self.status_lbl.config(text=msg)
        self.root.update_idletasks()

    def _fmt_time(self, sec):
        sec = int(sec)
        m, s = divmod(sec, 60)
        h, m = divmod(m, 60)
        if h:
            return f"{h}:{m:02d}:{s:02d}"
        return f"{m:02d}:{s:02d}"

    # ------------------------------------------------------------------
    # File handling
    # ------------------------------------------------------------------
    def _browse(self):
        p = filedialog.askopenfilename(
            title="Select Audio File",
            filetypes=[
                ("Audio files", "*.mp3 *.m4a *.wav *.flac *.ogg *.aac *.mp4 *.webm *.mpeg *.mpga"),
                ("All files", "*.*")
            ]
        )
        if not p:
            return
        self.audio_path = p
        self.file_lbl.config(text=p, foreground="black")
        base = os.path.splitext(os.path.basename(p))[0].replace("_", " ").replace("-", " ")
        if not self.ent_topic.get().strip():
            self.ent_topic.delete(0, tk.END)
            self.ent_topic.insert(0, base.title())

    # ------------------------------------------------------------------
    # Transcription (runs in background thread)
    # ------------------------------------------------------------------
    def _start_transcribe(self):
        if not self.audio_path:
            messagebox.showwarning("No file", "Please select an audio file first.")
            return
        if whisper_module is None:
            messagebox.showerror(
                "Missing dependency",
                "openai-whisper is not installed.\n\nInstall it with:\n"
                "  pip install -U openai-whisper\n\n"
                "Also ensure ffmpeg is on your PATH."
            )
            return
        self.set_status("Starting transcription thread…")
        t = threading.Thread(target=self._transcribe_thread, daemon=True)
        t.start()

    def _transcribe_thread(self):
        try:
            model_name = self.model_name.get()
            if self.whisper_model is None or self._loaded_model_name != model_name:
                self.root.after(0, lambda: self.set_status(
                    f"Loading Whisper model '{model_name}' on {_WHY_DEVICE.upper()}… (one-time)"))
                self.whisper_model = whisper_module.load_model(model_name, device=_WHY_DEVICE)
                self._loaded_model_name = model_name

            self.root.after(0, lambda: self.set_status(
                f"Transcribing with '{model_name}' on {_WHY_DEVICE.upper()}… please wait"))

            result = self.whisper_model.transcribe(self.audio_path, verbose=False)
            segments = result.get("segments", [])

            lines = []
            for seg in segments:
                t1 = self._fmt_time(seg["start"])
                t2 = self._fmt_time(seg["end"])
                txt = seg["text"].strip()
                lines.append(f"[{t1} - {t2}] Unknown: {txt}")

            output = "\n".join(lines)

            self.root.after(0, lambda: self.editor.delete("1.0", tk.END))
            self.root.after(0, lambda: self.editor.insert("1.0", output))
            self.root.after(0, lambda: self.set_status(
                f"Done — {len(segments)} segments. Edit speaker names, then Save."))

        except Exception as exc:
            self.root.after(0, lambda: self.set_status(f"Error: {exc}"))
            self.root.after(0, lambda e=exc: messagebox.showerror("Transcription failed", str(e)))

    # ------------------------------------------------------------------
    # Parse editor contents back into structured segments
    # ------------------------------------------------------------------
    def _parse_editor(self):
        text = self.editor.get("1.0", tk.END)
        segments = []
        current = None
        buffer_text = ""

        for raw_line in text.splitlines():
            line = raw_line.rstrip()
            if not line:
                continue
            m = self.SEGMENT_RE.match(line)
            if m:
                if current is not None:
                    current["text"] = buffer_text.strip()
                    segments.append(current)
                buffer_text = m.group(4)
                current = {
                    "start": m.group(1),
                    "end": m.group(2),
                    "speaker": m.group(3).strip(),
                    "text": buffer_text,
                }
            else:
                if current is not None:
                    buffer_text += "\n" + line

        if current is not None:
            current["text"] = buffer_text.strip()
            segments.append(current)

        return segments

    # ------------------------------------------------------------------
    # Save as Markdown
    # ------------------------------------------------------------------
    def _save(self):
        segments = self._parse_editor()
        if not segments:
            messagebox.showwarning("Empty", "No transcript segments to save.")
            return

        default_name = "transcript.md"
        if self.audio_path:
            default_name = os.path.splitext(os.path.basename(self.audio_path))[0] + ".md"

        path = filedialog.asksaveasfilename(
            defaultextension=".md",
            initialfile=default_name,
            filetypes=[("Markdown", "*.md"), ("All files", "*.*")]
        )
        if not path:
            return

        date = self.ent_date.get().strip()
        location = self.ent_location.get().strip()
        topic = self.ent_topic.get().strip()
        speakers = [s.strip() for s in self.ent_speakers.get().split(",") if s.strip()]
        notes = self.ent_notes.get().strip()
        src = os.path.basename(self.audio_path) if self.audio_path else ""

        md = ["---"]
        if date:
            md.append(f"date: {date}")
        if location:
            md.append(f"location: {location}")
        if topic:
            md.append(f"topic: {topic}")
        if speakers:
            md.append("speakers:")
            for sp in speakers:
                md.append(f"  - {sp}")
        if src:
            md.append(f"source: {src}")
        md.append("---")
        md.append("")
        md.append(f"# {topic if topic else 'Transcript'}")
        md.append("")
        if date:
            md.append(f"**Date:** {date}")
        if location:
            md.append(f"**Location:** {location}")
        if src:
            md.append(f"**Source:** {src}")
        if speakers:
            md.append(f"**Participants:** {', '.join(speakers)}")
        md.append("")
        md.append("## Transcript")
        md.append("")
        for seg in segments:
            md.append(
                f"**[{seg['start']} - {seg['end']}]** *{seg['speaker']}*: {seg['text']}"
            )
        md.append("")
        if notes:
            md.append("## Notes")
            md.append("")
            md.append(notes)
            md.append("")

        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write("\n".join(md))
            self.set_status(f"Saved → {path}")
        except Exception as exc:
            messagebox.showerror("Save failed", str(exc))

    # ------------------------------------------------------------------
    # Clear everything
    # ------------------------------------------------------------------
    def _clear(self):
        self.audio_path = None
        self.file_lbl.config(text="No file selected", foreground="gray")
        self.editor.delete("1.0", tk.END)
        self.ent_topic.delete(0, tk.END)
        self.ent_speakers.delete(0, tk.END)
        self.ent_notes.delete(0, tk.END)
        self.ent_location.delete(0, tk.END)
        self.ent_date.delete(0, tk.END)
        self.ent_date.insert(0, datetime.now().strftime("%Y-%m-%d"))
        self.set_status("Ready")


# -----------------------------------------------------------------------------
def main():
    root = tk.Tk()
    WhisperTranscriptEditor(root)
    root.mainloop()


if __name__ == "__main__":
    main()
