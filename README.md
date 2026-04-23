# Whisper Transcript Editor

A local macOS GUI tool for audio transcription using OpenAI Whisper.

## Features

- **Local transcription** — runs entirely on your machine, no cloud APIs
- **Speaker assignment** — manual or semi-automated speaker labeling with keyboard shortcuts (Cmd+1..9)
- **Metadata editing** — Date, Location, Topic, Speakers, Notes
- **Markdown export** — saves transcripts as Obsidian-friendly Markdown with YAML frontmatter
- **macOS app bundle** — can be packaged as `.app` and launched from Finder/Dock

## Requirements

- Python 3.9+
- `ffmpeg` on PATH
- `openai-whisper` Python package

```bash
pip install -U openai-whisper
```

## Usage

Run directly:
```bash
python3 whisper-transcript-editor.py
```

Or open the bundled macOS app (if built).

## Layout

```
┌─ Top bar ──────────────────────────────────────────────┐
│ [Browse…] /path/to/audio.m4a                           │
│ Model: [medium ▼]  [▶ Transcribe]  Ready               │
│ Date: ___  Location: ___  Topic: ___  [Save] [Clear]   │
│ Notes: ________________________________________________ │
├──────┬─────────────────────────────────────────────────┤
│Spkrs │ Transcript Editor                               │
│Names │ [00:00 - 00:05] Alice: hello                    │
│Auto  │ [00:05 - 00:08] Bob: hi                         │
│hint  │                                                 │
└──────┴─────────────────────────────────────────────────┘
```

## Keyboard Shortcuts

| Shortcut | Action |
|----------|--------|
| `Cmd+1..9` | Assign speaker N to current line |
| `Cmd+S` | Save Markdown |

## Model Notes

- `small` (~461 MB) — faster, merges more segments
- `medium` (~1.4 GB) — better segment splitting, recommended for multi-speaker

## License

MIT
