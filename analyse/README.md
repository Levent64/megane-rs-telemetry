# Trip analysis

Desktop application (PySide6 + pyqtgraph) to analyze the GPS recordings of the
telemetry project: track coloured by speed, speed and altitude curves, a synchronised
cursor and summary statistics.

## Install (once, from the repository root)

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r analyse/requirements.txt
```

## Run

```bash
source .venv/bin/activate
python -m analyse                         # then Ctrl+O, or drop a file onto the window
python -m analyse data/test2_stm32.csv    # open a file directly
```

## Supported formats (detected automatically)

| Source | Format |
|---|---|
| STM32 | headerless CSV: `hhmmss,lat_microdeg,lon_microdeg,speed_millikmh[,altitude_decimetres]` (the altitude column is optional) |
| GPS Logger (BasicAirData) | TXT export (`type,date time,latitude,longitude,...`) |

## Usage

- Hover the track or the curves to select a point (position, speed, distance, altitude).
- Click to lock / unlock the selection.
- Arrow keys step one point; Shift + arrow steps 10 points; Home / End jump to the ends.
- The Time / Distance buttons change the horizontal axis of the curves.

## Code layout

- `loader.py`: file reading and computations (distance, duration, speeds). No GUI.
  Lap detection and sectors will live here.
- `app.py`: the window.
