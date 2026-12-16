"""Lap detection: a start/finish line, the moments the track crosses it, the laps in between.

No user interface here (same philosophy as loader.py): this file only needs numpy.

THE ALGORITHM, in five steps
----------------------------
1. A *line* is defined by a centre point C, a unit direction d (the direction of travel)
   and a half-width W.  The line itself is perpendicular to d and extends W metres on
   each side of C.
2. For every GPS point P we compute  s = (P - C) . d   (a dot product).
      s < 0  ->  the point is *before* the line      (we have not reached it yet)
      s >= 0 ->  the point is *after* the line
3. A crossing happens between two consecutive points when s goes from negative to
   positive.  Going backwards (positive to negative) is ignored, which makes the
   detection direction-aware.
4. The GPS only gives one point per second, so the line is almost never crossed exactly
   *on* a sample.  We find *where* between the two samples with a linear interpolation:
         f = -s_before / (s_after - s_before)      (0 = at the first point, 1 = at the second)
         crossing time = t_before + f * (t_after - t_before)
   This is what gives lap times better than the 1 s sampling period.
   We also check that the crossing happens within W metres of C sideways, so that a
   different part of the circuit passing "behind" the line is not counted.
5. Two crossings closer than `min_lap` seconds are the same crossing seen twice (GPS
   jitter makes the track wobble around the line).  The second one is dropped.
   Lap n = the time between crossing n and crossing n+1.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .loader import Track

DEFAULT_HALF_WIDTH = 10.0   # metres on each side of the line's centre
DEFAULT_MIN_LAP = 5.0       # seconds: shorter "laps" are treated as GPS jitter


@dataclass(frozen=True)
class FinishLine:
    """Start/finish line in the track's local frame (metres east / north of the 1st point)."""

    cx: float
    cy: float
    dx: float            # unit vector of the direction of travel
    dy: float
    half_width: float = DEFAULT_HALF_WIDTH

    @property
    def ends(self) -> tuple[tuple[float, float], tuple[float, float]]:
        """The two end points of the line (it is perpendicular to the direction of travel)."""
        nx, ny = -self.dy, self.dx
        w = self.half_width
        return ((self.cx - nx * w, self.cy - ny * w), (self.cx + nx * w, self.cy + ny * w))


@dataclass(frozen=True)
class Lap:
    number: int          # 1, 2, 3...
    t_start: float       # seconds since the start of the recording
    t_end: float
    distance: float      # metres driven during the lap
    max_speed: float     # km/h

    @property
    def time(self) -> float:
        return self.t_end - self.t_start

    @property
    def mean_speed(self) -> float:
        """km/h"""
        return self.distance / self.time * 3.6 if self.time > 0 else 0.0


# ---------------------------------------------------------------------------
# Building a line
# ---------------------------------------------------------------------------
def line_at(track: Track, i: int, half_width: float = DEFAULT_HALF_WIDTH) -> FinishLine:
    """A line centred on sample `i`, perpendicular to the direction of travel there.

    The direction is the vector between the samples a few points before and after `i`
    (a single pair of points is too noisy).  If the car is nearly stopped we widen the
    window until the vector is long enough to give a reliable direction.
    """
    n = len(track.t)
    i = int(np.clip(i, 0, n - 1))
    k = 2
    while True:
        a, b = max(i - k, 0), min(i + k, n - 1)
        vx, vy = track.x[b] - track.x[a], track.y[b] - track.y[a]
        norm = float(np.hypot(vx, vy))
        if norm >= 1.0 or (a == 0 and b == n - 1):
            break
        k *= 2
    if norm < 1e-9:
        vx, vy, norm = 1.0, 0.0, 1.0
    return FinishLine(float(track.x[i]), float(track.y[i]), vx / norm, vy / norm, half_width)


# ---------------------------------------------------------------------------
# Crossings and laps
# ---------------------------------------------------------------------------
def find_crossings(track: Track, line: FinishLine, min_lap: float = DEFAULT_MIN_LAP) -> list[float]:
    """Times (seconds) at which the track crosses the line in the direction of travel."""
    nx, ny = -line.dy, line.dx
    px, py = track.x - line.cx, track.y - line.cy
    s = px * line.dx + py * line.dy        # position along the direction of travel
    u = px * nx + py * ny                  # position sideways along the line

    before, after = s[:-1], s[1:]
    candidates = np.where((before < 0) & (after >= 0))[0]    # step 2 and 3

    times: list[float] = []
    for i in candidates:
        f = -before[i] / (after[i] - before[i])               # step 4
        if abs(u[i] + f * (u[i + 1] - u[i])) > line.half_width:
            continue                                          # crossed beside the line
        t = float(track.t[i] + f * (track.t[i + 1] - track.t[i]))
        if times and t - times[-1] < min_lap:                 # step 5
            continue
        times.append(t)
    return times


def laps_from_crossings(track: Track, crossings: list[float]) -> list[Lap]:
    """One lap per pair of consecutive crossings."""
    dist = track.distance
    laps = []
    for n, (t0, t1) in enumerate(zip(crossings[:-1], crossings[1:]), start=1):
        inside = (track.t >= t0) & (track.t <= t1)
        # speed samples inside the lap; falls back to the nearest sample if none
        vmax = float(track.speed[inside].max()) if inside.any() else float(
            np.interp((t0 + t1) / 2, track.t, track.speed))
        laps.append(Lap(n, t0, t1,
                        float(np.interp(t1, track.t, dist) - np.interp(t0, track.t, dist)),
                        vmax))
    return laps


def detect_laps(track: Track, line: FinishLine, min_lap: float = DEFAULT_MIN_LAP
                ) -> tuple[list[Lap], list[float]]:
    """Returns (laps, crossing times)."""
    crossings = find_crossings(track, line, min_lap)
    return laps_from_crossings(track, crossings), crossings


def lap_path(track: Track, lap: Lap) -> tuple[np.ndarray, np.ndarray]:
    """x, y (metres) of the track during a lap, including the exact entry/exit points."""
    inside = (track.t > lap.t_start) & (track.t < lap.t_end)
    t = np.concatenate(([lap.t_start], track.t[inside], [lap.t_end]))
    return np.interp(t, track.t, track.x), np.interp(t, track.t, track.y)


def auto_line(track: Track, half_width: float = DEFAULT_HALF_WIDTH,
              min_lap: float = DEFAULT_MIN_LAP, max_candidates: int = 300) -> FinishLine | None:
    """Pick the line that produces the most laps.

    We try a line at many points along the recording and keep the place that the track
    crosses most often (the earliest one wins a tie).  Returns None if no place is
    crossed at least twice, i.e. the recording contains no complete lap.
    """
    n = len(track.t)
    best_count, best_line = 1, None
    for i in np.unique(np.linspace(0, n - 1, min(n, max_candidates)).astype(int)):
        line = line_at(track, int(i), half_width)
        count = len(find_crossings(track, line, min_lap))
        if count > best_count:
            best_count, best_line = count, line
    return best_line
