<div align="center">

<img src="docs/logo.svg" alt="snotes" width="112">

# snotes

**Versioned backups of Samsung Notes on Windows, as real `.sdocx` files,<br>with change tracking down to the pen stroke.**

[![CI](https://github.com/tilio66/snotes/actions/workflows/ci.yml/badge.svg)](https://github.com/tilio66/snotes/actions/workflows/ci.yml)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)
![Windows](https://img.shields.io/badge/platform-Windows-0078D6)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

**English** · [Français](README.fr.md)

<img src="docs/demo.svg" alt="snotes status: which notes changed since their last backup, and by how much" width="100%">

</div>

## Why

Samsung Notes has no API and no bulk export: your handwritten notes live in one app, on one account. `snotes` turns them into dated `.sdocx` files that you own, in any folder you like (Google Drive, OneDrive, a USB stick), and tells you when a backup is worth making.

## Features

- **Real `.sdocx` files** that open in Samsung Notes on PC, tablet or phone.
- **Versions, never overwrites.** A new dated version only when a note really changed. Deleted notes are set aside, never erased.
- **Knows what changed.** Counts pen strokes added or erased page by page, typed text, PDFs and images. Strokes the app merely rescaled while syncing are ignored.
- **Read-only.** Never touches your notes.
- **Weekly auto-backup** through the Windows Task Scheduler.
- **One file, no dependencies.** Python standard library only.

## Quick start

```powershell
pipx install git+https://github.com/tilio66/snotes
snotes            # what changed since the last backup
snotes sauver     # back up what changed
```

Needs Windows 10 or 11 with **Samsung Notes for Windows** synced with Samsung Cloud, and **Python 3.10+**. On first run, `snotes` asks where to save backups and which folders to track.

Without pipx: `git clone https://github.com/tilio66/snotes`, then `py snotes.py installer` in the folder.

> The interface is in French. Every command is explained in English below.

## Commands

| Command | What it does |
|---|---|
| `snotes etat` | Which notes changed since their last backup, how much, and whether a backup is worth it. Default command. `--tout` also lists up-to-date notes |
| `snotes details [filter]` | Pages added or removed, strokes written or erased per page, typed text, PDFs and images |
| `snotes sauver [filter]` | Save a new version of the notes that changed. `--importants` skips small changes, `--forcer` saves everything |
| `snotes versions <filter>` | Saved versions of a note |
| `snotes config` | Backup folder, tracked folders, versions kept. Interactive, or `--destination`, `--dossiers`, `--garder` |
| `snotes auto activer` | Weekly automatic backup (`--jour dimanche --heure 20:00`). Also `auto desactiver`, `auto statut` |

`[filter]` is part of a note's name or folder, e.g. `snotes details chap3`.

## Backups

```
Backups/Samsung Notes/
├── Cours/Maths/Chap3/Cours/
│   ├── 2026-11-06_07h36.sdocx
│   └── 2026-11-13_18h02.sdocx          ← next version
├── _Supprimées dans Samsung Notes/…    ← notes deleted in the app, set aside
├── _export_samsung_notes.json          ← backup state
└── _journal_export.txt                 ← log of each run
```

To restore a note, open the `.sdocx`: Samsung Notes imports it as a new note.

A change is **important** from 50 strokes, 5 % of the note's handwriting or 100 typed characters, or when a written page, a PDF or an image is added or removed. Thresholds live in `%LOCALAPPDATA%\snotes\config.json`.

## Limitations

- The Samsung Notes format is undocumented, so an app update may break `snotes`. It then reports the failure instead of writing a doubtful file. Open a backup now and then to check it.
- Only notes already synced to the PC are visible.
- Typed-text details start from a note's second backup.

How it works inside (in French): [`.sdocx` format](docs/FORMAT.md) · [change measurement](docs/MESURE.md). Tests: `py -m unittest discover -s tests`.

## Disclaimer

Personal project, **not affiliated with Samsung**. "Samsung Notes" is a trademark of Samsung Electronics. `snotes` contains no Samsung code: it reads files already on your own PC, for interoperability and backup.

## License

[MIT](LICENSE)
