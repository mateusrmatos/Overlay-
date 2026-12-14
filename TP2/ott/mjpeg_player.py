#!/usr/bin/env python3
"""Leitor do cliente para a Estrategia 1 (.Mjpeg): recebe os fragmentos que o no
entrega em UDP 127.0.0.1:PORTA (`--player STREAM:PORTA`), remonta as frames JPEG e
mostra-as.

Uso:
    python3 mjpeg_player.py 9991                       # abre o ffplay (janela)
    python3 mjpeg_player.py 9991 --fps 20
    python3 mjpeg_player.py 9991 --salvar /tmp/c1_v1   # grava frame_000001.jpg, ...
    python3 mjpeg_player.py 9991 --sem-janela          # so remonta e mostra contadores

A cada --stats segundos imprime os contadores (completas/incompletas/saltadas).
Termina com Ctrl-C (ou apos --duracao segundos).
"""
import argparse
import os
import shutil
import socket
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ottlib.mjpeg import Remontador   # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("porta", type=int, help="porta UDP local (a mesma de --player STREAM:PORTA)")
    ap.add_argument("--fps", type=float, default=20.0, help="cadencia do ffplay (omissao 20, como o livro)")
    ap.add_argument("--salvar", metavar="DIR", help="grava cada frame completa em DIR/frame_NNNNNN.jpg")
    ap.add_argument("--sem-janela", action="store_true", help="nao abre o ffplay")
    ap.add_argument("--stats", type=float, default=5.0, help="intervalo (s) dos contadores; 0 = so no fim")
    ap.add_argument("--duracao", type=float, default=0.0, help="termina apos N segundos (0 = ate Ctrl-C)")
    a = ap.parse_args()

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", a.porta))
    sock.settimeout(0.5)

    player = None
    if not a.sem_janela:
        exe = shutil.which("ffplay")
        if exe is None:
            print("ffplay nao encontrado: a correr sem janela (use --salvar para guardar as frames)", flush=True)
        else:
            player = subprocess.Popen(
                [exe, "-loglevel", "error", "-fflags", "nobuffer", "-flags", "low_delay",
                 "-framerate", str(a.fps), "-f", "mjpeg", "-i", "-"],
                stdin=subprocess.PIPE,
            )
    if a.salvar:
        os.makedirs(a.salvar, exist_ok=True)

    rem = Remontador()
    t0 = time.monotonic()
    t_stats = t0
    print(f"[mjpeg_player] a escutar em 127.0.0.1:{a.porta}", flush=True)
    try:
        while True:
            agora = time.monotonic()
            if a.duracao and agora - t0 >= a.duracao:
                break
            if a.stats and agora - t_stats >= a.stats:
                print(f"[mjpeg_player] {rem.resumo()}", flush=True)
                t_stats = agora
            try:
                dados, _ = sock.recvfrom(65535)
            except socket.timeout:
                continue
            jpg = rem.adiciona(dados)
            if jpg is None:
                continue
            if a.salvar:
                with open(os.path.join(a.salvar, f"frame_{rem.ultima:06d}.jpg"), "wb") as f:
                    f.write(jpg)
            if player is not None:
                try:
                    player.stdin.write(jpg)
                    player.stdin.flush()
                except (BrokenPipeError, OSError):
                    print("[mjpeg_player] janela fechada", flush=True)
                    player = None
                    if a.sem_janela is False and not a.salvar:
                        break
    except KeyboardInterrupt:
        pass
    finally:
        print(f"[mjpeg_player] FIM: {rem.resumo()}", flush=True)
        if player is not None:
            try:
                player.stdin.close()
            except OSError:
                pass
            player.terminate()
        sock.close()


if __name__ == "__main__":
    main()
