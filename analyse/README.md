# Trip analysis

Desktop application (PySide6 + pyqtgraph) to analyze the GPS recordings of the
telemetry project: track coloured by speed, speed and altitude curves, a synchronised
cursor, summary statistics and lap detection (lap times, best lap, delta to best).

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

## Laps

The program looks for a start/finish line automatically (the spot the track crosses most
often) and lists every complete lap: time, delta to the best lap, average and max speed.
The best lap is shown in purple.

- **Click a lap** in the table to highlight it on the map and on the curves.
- **Set start/finish**, then click on the track, to place the line yourself
  (for example on the main straight of a circuit). **Auto line** goes back to the automatic one.
- The orange tick on the line shows the direction of travel: only crossings in that
  direction count.
- Only complete laps are listed: the part of the recording before the first crossing and after
  the last one is ignored.

How it works (see the docstring at the top of `laps.py`): the line is a point and a
direction; for each GPS point the sign of `(P - C) . d` tells whether it is before or after
the line; when it flips from negative to positive between two samples, the exact crossing time
is interpolated between them. Crossings less than 5 s apart are treated as GPS jitter.

## Code layout

- `loader.py`: file reading and computations (distance, duration, speeds). No GUI.
- `laps.py`: start/finish line, crossings, lap times. No GUI (numpy only).
- `app.py`: the window.
