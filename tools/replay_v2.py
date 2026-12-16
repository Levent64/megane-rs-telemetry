#!/usr/bin/env python3
"""Rejoue un fichier NMEA vers la STM32 (USART2 via ST-LINK) et enregistre les lignes CSV renvoyees.

usage: replay_v2.py /dev/ttyACM0 data/test1.nmea data/test1_stm32.csv
"""
import re
import sys
import time

import serial

CSV = re.compile(r"^\d{6},-?\d+,-?\d+,\d+(,-?\d+)?$")   # hhmmss,lat_udeg,lon_udeg,speed_mkmh


def main(port: str, path_in: str, path_out: str, baud: int = 9600) -> None:
    n_csv = n_autre = n_perdu = 0
    with serial.Serial(port, baud, timeout=1) as ser, \
            open(path_in) as fin, open(path_out, "w") as fout:
        time.sleep(2)              # la carte redemarre quand on ouvre le port
        ser.reset_input_buffer()   # on jette le "Hello UART!" du demarrage
        for raw in fin:
            line = raw.strip()
            if not line:
                continue
            ser.write((line + "\r\n").encode("ascii"))
            rep = ser.readline().decode("ascii", errors="replace").strip()
            if CSV.match(rep):
                fout.write(rep + "\n")
                n_csv += 1
            elif rep == "":
                n_perdu += 1
                print(f"pas de reponse pour : {line}")
            else:
                n_autre += 1       # [autre], [RMC erreur], [RMC invalide]
    print(f"{n_csv} lignes CSV ecrites dans {path_out}")
    print(f"{n_autre} autres reponses, {n_perdu} sans reponse")


if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit("usage: replay_v2.py /dev/ttyACM0 entree.nmea sortie.csv")
    main(sys.argv[1], sys.argv[2], sys.argv[3])