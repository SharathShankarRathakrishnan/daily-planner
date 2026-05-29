# Daily Planner

A clean, minimal desktop daily planner built with Python and PyQt5.

## Features

- Visual 24-hour timeline that starts from your first event of the day
- Dynamic timeline scaling — even short blocks (e.g. 3 min) are always readable
- Add, edit, drag, and delete time blocks with categories and notes
- Mark blocks as done
- Save schedules per day or apply them to all upcoming instances of that weekday
- Customisable colour theme and category colours
- Single-instance — opening the app twice just focuses the existing window
- Unsaved changes protection — warns before closing or switching days

## Download (no Python required)

Go to the [Releases](../../releases) page and download the file for your platform:

| Platform | File |
|---|---|
| Windows | `planner.exe` — double-click to run |
| macOS | `planner-mac.zip` — unzip, then double-click `planner.app` |

No installation or Python needed.

> **macOS note:** On first open, right-click `planner.app` and choose **Open** (instead of double-clicking). This bypasses the Gatekeeper warning for apps from unidentified developers.

## Run from source

**Requirements:** Python 3.8+

1. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```

2. Run the app:
   ```bash
   python planner.py
   ```

## Build the exe yourself

Requires [PyInstaller](https://pyinstaller.org):

```bash
pip install pyinstaller
```

Then double-click **`build.bat`** (Windows) or run:

```bash
pyinstaller --onefile --windowed --name "planner" planner.py
```

The standalone executable will appear in the `dist/` folder.

## Data storage

Your schedule and theme are saved automatically to your home folder:

- `~/.daily_planner_schedule.json`
- `~/.daily_planner_theme.json`

These files stay on your machine and are not shared.
