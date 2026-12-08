#!/usr/bin/env python3
"""Fausse horloge Link, pour tester testd.py sans Carabiner ni rekordbox.
Parle le même protocole TCP (status, bpm, beat-at-time) sur l'horloge monotone du PC. Aucun pair réseau.
"""
import argparse, socket, threading, time

def now_us(): return time.monotonic_ns() // 1000

def main():
    p = argparse.ArgumentParser(); p.add_argument("--port", type=int, default=17000); p.add_argument("--bpm", type=float, default=120.0)
    a = p.parse_args(); etat = {"bpm": a.bpm, "start": now_us()}
    def beat(t): return (t - etat["start"]) / 1e6 * etat["bpm"] / 60
    def status(): return f"status {{ :peers 0 :bpm {etat['bpm']:.2f} :start {etat['start']} :beat {beat(now_us()):.4f} }}\n"
    srv = socket.create_server(("127.0.0.1", a.port)); srv.listen(1)
    while True:
        c, _ = srv.accept(); f = c.makefile("rwb", buffering=0); c.sendall(status().encode())
        for ligne in f:
            m = ligne.decode().strip().split()
            if not m: continue
            if m[0] == "status": c.sendall(status().encode())
            elif m[0] == "bpm":
                t = now_us(); b = beat(t); etat["bpm"] = float(m[1]); etat["start"] = int(t - b / etat["bpm"] * 60e6)
                c.sendall(status().encode())
            elif m[0] == "beat-at-time":
                t = int(m[1]); q = int(m[2]) if len(m) > 2 else 4
                c.sendall(f"beat-at-time {{ :when {t} :beat {beat(t):.6f} :quantum {q} }}\n".encode())
            elif m[0] == "version": c.sendall(b"version \"faux\"\n")
        c.close()

main()
