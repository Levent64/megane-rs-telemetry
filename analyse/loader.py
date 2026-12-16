"""Reading GPS recordings and computing the quantities we care about.

Two formats are recognised automatically:
  * STM32 CSV:  hhmmss,lat_udeg,lon_udeg,speed_mkmh[,altitude_dm]   (no header)
  * GPS Logger (BasicAirData) TXT export: columns type,date time,latitude,...

This module contains NO user interface: it is reused as-is later for lap detection.
"""
from __future__ import annotations

import csv
import math
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import numpy as np

EARTH_RADIUS = 6_371_000.0  # metres


@dataclass
class Track:
    """One GPS recording, stored as numpy arrays (one element per point)."""

    name: str
    source: str            # "STM32" or "GPS Logger"
    t: np.ndarray          # time in seconds since the first point
    lat: np.ndarray        # degrees
    lon: np.ndarray        # degrees
    x: np.ndarray          # metres east of the first point
    y: np.ndarray          # metres north of the first point
    speed: np.ndarray      # km/h
    altitude: np.ndarray | None = None   # metres (None if the source has none)

    # ---- derived quantities ---------------------------------------------------
    @property
    def distance(self) -> np.ndarray:
        """Cumulative distance travelled (m) at each point."""
        return cumulative_distance(self.lat, self.lon)

    @property
    def total_distance(self) -> float:
        return float(self.distance[-1])

    @property
    def duration(self) -> float:
        return float(self.t[-1] - self.t[0])

    @property
    def max_speed(self) -> float:
        return float(self.speed.max())

    @property
    def mean_speed(self) -> float:
        """Total distance / duration, in km/h."""
        return self.total_distance / self.duration * 3.6 if self.duration > 0 else 0.0

    @property
    def sample_rate(self) -> float:
        """Average sampling frequency (Hz)."""
        return (len(self.t) - 1) / self.duration if self.duration > 0 else 0.0

    @property
    def elevation_gain(self) -> float | None:
        """Sum of all climbs (m), or None when there is no altitude."""
        if self.altitude is None:
            return None
        return float(np.clip(np.diff(self.altitude), 0, None).sum())


# ---------------------------------------------------------------------------
# Geometry
# ---------------------------------------------------------------------------
def cumulative_distance(lat: np.ndarray, lon: np.ndarray) -> np.ndarray:
    """Cumulative distance (m) along the track, using the haversine formula."""
    p1, p2 = np.radians(lat[:-1]), np.radians(lat[1:])
    dp = p2 - p1
    dl = np.radians(lon[1:] - lon[:-1])
    a = np.sin(dp / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(dl / 2) ** 2
    segments = 2 * EARTH_RADIUS * np.arcsin(np.sqrt(a))
    return np.concatenate(([0.0], np.cumsum(segments)))


def to_meters(lat: np.ndarray, lon: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Equirectangular projection around the first point (fine over a few km)."""
    lat0, lon0 = lat[0], lon[0]
    y = np.radians(lat - lat0) * EARTH_RADIUS
    x = np.radians(lon - lon0) * EARTH_RADIUS * math.cos(math.radians(lat0))
    return x, y


def _build(name, source, t, lat, lon, speed, altitude=None) -> Track:
    t, lat, lon, speed = (np.asarray(a, dtype=float) for a in (t, lat, lon, speed))
    if len(t) < 2:
        raise ValueError("at least 2 points are needed to analyze a track")
    x, y = to_meters(lat, lon)
    if altitude is not None:
        altitude = np.asarray(altitude, dtype=float)
    return Track(name, source, t - t[0], lat, lon, x, y, speed, altitude)


# ---------------------------------------------------------------------------
# Format 1: STM32 CSV
# ---------------------------------------------------------------------------
def _load_stm32(path: Path) -> Track:
    """hhmmss,lat_udeg,lon_udeg,speed_mkmh[,altitude_dm]  (altitude: tenths of a metre)."""
    t, lat, lon, speed, alt = [], [], [], [], []
    offset = 0.0              # +24 h each time we pass midnight
    previous = None
    columns = None            # 4 or 5, must be the same on every line
    with open(path, newline="") as f:
        for number, row in enumerate(csv.reader(f), start=1):
            if not row:
                continue
            if len(row) not in (4, 5):
                raise ValueError(f"line {number}: expected 4 or 5 columns, found {len(row)}")
            if columns is None:
                columns = len(row)
            elif len(row) != columns:
                raise ValueError(f"line {number}: {len(row)} columns, but earlier lines had {columns}")
            try:
                hhmmss = int(row[0])
                hours, rest = divmod(hhmmss, 10000)
                minutes, seconds = divmod(rest, 100)
                secs = hours * 3600 + minutes * 60 + seconds
                la, lo, v = int(row[1]), int(row[2]), int(row[3])
                a = int(row[4]) if columns == 5 else None
            except ValueError:
                raise ValueError(f"line {number}: non-numeric values") from None
            if previous is not None and secs + offset < previous - 43200:
                offset += 86400  # midnight passed
            secs += offset
            previous = secs
            t.append(secs)
            lat.append(la / 1e6)       # microdegrees -> degrees
            lon.append(lo / 1e6)
            speed.append(v / 1000.0)   # thousandths of km/h -> km/h
            if a is not None:
                alt.append(a / 10.0)   # tenths of a metre -> metres
    return _build(path.name, "STM32", t, lat, lon, speed, alt if columns == 5 else None)


# ---------------------------------------------------------------------------
# Format 2: GPS Logger (BasicAirData) TXT export
# ---------------------------------------------------------------------------
def _load_gpslogger(path: Path) -> Track:
    t, lat, lon, speed, alt = [], [], [], [], []
    with open(path, newline="") as f:
        for number, row in enumerate(csv.DictReader(f), start=2):
            if row.get("type") != "T":      # T = track point ; W = waypoint
                continue
            try:
                stamp = datetime.strptime(row["date time"], "%Y-%m-%d %H:%M:%S.%f")
                t.append(stamp.timestamp())
                lat.append(float(row["latitude"]))
                lon.append(float(row["longitude"]))
                speed.append(float(row["speed(m/s)"] or 0) * 3.6)   # m/s -> km/h
                alt.append(float(row["altitude(m)"]))
            except (KeyError, ValueError):
                raise ValueError(f"line {number}: invalid GPS Logger format") from None
    return _build(path.name, "GPS Logger", t, lat, lon, speed, alt)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------
def load(path: str | Path) -> Track:
    """Open a file, detect its format and return a Track."""
    path = Path(path)
    with open(path, newline="") as f:
        first_line = f.readline()
    if first_line.startswith("type,date time"):
        return _load_gpslogger(path)
    if first_line.count(",") in (3, 4):
        return _load_stm32(path)
    raise ValueError("unrecognized format (expected STM32 CSV or GPS Logger TXT)")
