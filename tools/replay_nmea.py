#!/usr/bin/env python3
"""Rejoue un fichier NMEA vers la STM32 (USART2 via ST-LINK) et verifie l'echo '[ligne]'."""
import sys
import time

import serial


def main(port: str, path: str, baud: int = 9600) -> None:
    ok = ko = 0
    with serial.Serial(port, baud, timeout=1) as ser, open(path) as f:
        time.sleep(2)              # la carte redemarre quand on ouvre le port
        ser.reset_input_buffer()   # on jette le "Hello UART!" du demarrage
        for raw in f:
            line = raw.strip()
            ser.write((line + "\r\n").encode("ascii"))
            rep = ser.readline().decode("ascii", errors="replace").strip()
            if rep == f"[{line}]":
                ok += 1
            else:
                ko += 1
                print(f"ERREUR\n  envoye : {line}\n  recu   : {rep!r}")
                if ko >= 5:
                    print("trop d'erreurs, arret")
                    break
    print(f"{ok} ok, {ko} erreurs")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("usage: replay_nmea.py /dev/ttyACM0 fichier.nmea")
    main(sys.argv[1], sys.argv[2])