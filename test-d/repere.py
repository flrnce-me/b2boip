#!/usr/bin/env python3
"""Pose un repère dans une séance en cours, depuis un autre terminal : python3 repere.py <séance> <libellé>"""
import json, sys, time
from pathlib import Path
seance, libelle = sys.argv[1], " ".join(sys.argv[2:])
f = Path(__file__).resolve().parent / "enregistrements" / seance / "reperes.jsonl"
with open(f, "a") as h:
    h.write(json.dumps({"t_us": time.monotonic_ns() // 1000, "libelle": libelle}) + "\n")
print("repère posé :", libelle)
