#!/usr/bin/env python3
"""GPS Logger (BasicAirData) TXT -> trames NMEA ($GPRMC + $GPGGA) avec checksum."""
import csv
import sys
from datetime import datetime

MS_TO_KNOTS = 1.943844


def checksum(body: str) -> str:
    """XOR de tous les caracteres entre '$' et '*' (exclus), en hexa sur 2 chiffres."""
    cs = 0
    for ch in body:
        cs ^= ord(ch)
    return f"{cs:02X}"


def frame(body: str) -> str:
    return f"${body}*{checksum(body)}\r\n"


def to_nmea_coord(value: float, is_lat: bool):
    """Degres decimaux -> ddmm.mmmmm (lat) ou dddmm.mmmmm (lon) + hemisphere."""
    hemi = ("N" if value >= 0 else "S") if is_lat else ("E" if value >= 0 else "W")
    v = abs(value)
    deg = int(v)
    minutes = round((v - deg) * 60, 5)
    if minutes >= 60:          # cas limite apres arrondi
        deg += 1
        minutes = 0.0
    width = 2 if is_lat else 3
    return f"{deg:0{width}d}{minutes:08.5f}", hemi


def convert(row):
    t = datetime.strptime(row["date time"], "%Y-%m-%d %H:%M:%S.%f")
    hhmmss = t.strftime("%H%M%S") + f".{t.microsecond // 10000:02d}"
    ddmmyy = t.strftime("%d%m%y")

    lat, ns = to_nmea_coord(float(row["latitude"]), True)
    lon, ew = to_nmea_coord(float(row["longitude"]), False)

    knots = float(row["speed(m/s)"] or 0) * MS_TO_KNOTS
    bearing = row["bearing(deg)"]
    course = f"{float(bearing):.2f}" if bearing else ""

    rmc = f"GPRMC,{hhmmss},A,{lat},{ns},{lon},{ew},{knots:.3f},{course},{ddmmyy},,,A"

    geoid = float(row["geoid_height(m)"] or 0)
    alt_msl = float(row["altitude(m)"]) - geoid   # a verifier : voir remarque
    hdop = float(row["accuracy(m)"] or 0) / 5     # approximation, pas une vraie valeur HDOP
    nsat = int(row["sat_used"] or 0)
    gga = (f"GPGGA,{hhmmss},{lat},{ns},{lon},{ew},1,{nsat:02d},{hdop:.1f},"
           f"{alt_msl:.1f},M,{geoid:.1f},M,,")
    return frame(rmc), frame(gga)


def main(src, dst):
    n = 0
    with open(src, newline="", encoding="utf-8") as f, open(dst, "w", newline="") as out:
        for row in csv.DictReader(f):
            if row["type"] != "T":      # on ne garde que les points de trace
                continue
            rmc, gga = convert(row)
            out.write(rmc)
            out.write(gga)
            n += 1
    print(f"{n} points -> {dst}")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("usage: gen_nmea.py fichier_gpslogger.txt sortie.nmea")
    main(sys.argv[1], sys.argv[2])