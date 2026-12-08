"""Test A (partie 1) : compare la grille que Mixxx a calculée à la vérité de chaque piste.

Lit une COPIE de la bibliothèque Mixxx (jamais l'original). Grille Mixxx 2.5 = un tempo constant
+ la position du premier temps (en images audio). Aucune dépendance hors numpy et bibliothèque standard.
Usage : python3 -I lire_grilles_mixxx.py <copie_de_mixxxdb.sqlite>
"""
import json, sqlite3, struct, sys
from pathlib import Path
import numpy as np

def varint(b, i):
    n = s = 0
    while True:
        o = b[i]; i += 1
        n |= (o & 0x7F) << s; s += 7
        if not o & 0x80:
            return n, i

def lire_grille(blob):
    """Décode le blob 'BeatGrid-2.0' (protobuf : champ 1 = tempo double, champ 2 = premier temps)."""
    bpm = premier = None; i = 0
    while i < len(blob):
        tag, i = varint(blob, i); champ = tag >> 3
        ln, i = varint(blob, i); sous = blob[i:i + ln]; i += ln
        if champ == 1:   # message Bpm { double bpm = 1 }
            bpm = struct.unpack("<d", sous[1:9])[0]
        elif champ == 2: # message FramePos { varint = image audio du premier temps }
            premier, _ = varint(sous, 1)
    return bpm, premier

def main(chemin_db):
    dossier = Path(__file__).parent / "pistes"
    c = sqlite3.connect(f"file:{chemin_db}?mode=ro", uri=True)
    for titre, blob, sr in c.execute("select title, beats, samplerate from library order by id"):
        v = json.loads((dossier / f"{titre}.json").read_text())
        bpm, premier = lire_grille(blob)
        vrais = np.array(v["temps_s"])
        pas = 60.0 / bpm
        grille = premier / sr + np.arange(int((v["temps_s"][-1] + 5) / pas) + 2) * pas
        grille = grille[(grille >= vrais[0] - 0.05) & (grille < vrais[-1] + 0.01)]  # on ignore le prolongement de grille avant le 1er vrai temps
        # pour chaque temps de la grille Mixxx : écart au temps vrai le plus proche (en ms, + = grille en retard)
        idx = np.abs(grille[:, None] - vrais[None, :]).argmin(axis=1)
        ecart = (grille - vrais[idx]) * 1000
        # une grille à demi-tempo tombe sur un temps vrai sur deux : on compte les temps vrais "sautés"
        ratio = (60.0 / v["bpm"]) and pas / (60.0 / v["bpm"])
        print(f"\n== {titre} - vrai tempo {v['bpm']} BPM, Mixxx a trouvé {bpm:.4f} BPM (rapport de période Mixxx/vrai = {ratio:.3f})")
        print(f"   1er temps vrai {v['decalage_premier_temps_s']*1000:.1f} ms ; 1er temps Mixxx {premier/sr*1000:.1f} ms")
        print(f"   écart grille-vrai : début {np.abs(ecart[:8]).mean():.1f} ms | milieu {np.abs(ecart[len(ecart)//2-4:len(ecart)//2+4]).mean():.1f} ms | fin {np.abs(ecart[-8:]).mean():.1f} ms | pire {np.abs(ecart).max():.1f} ms (valeurs absolues ; signe du décalage constant : {np.sign(np.median(ecart)):+.0f})")
        place = np.bincount(idx % 4, minlength=4)
        occupes = [i + 1 for i, n in enumerate(place) if n > 0]
        print(f"   la grille Mixxx tombe sur le(s) temps n° {occupes} de la mesure (4 = chaque temps ; 2 et 4 = les caisses claires)")
        print(f"   {'tempo juste' if abs(ratio-1) < 0.002 else 'TEMPO FAUX ou multiple'} ; {len(grille)} temps Mixxx pour {len(vrais)} temps vrais")

main(sys.argv[1])
