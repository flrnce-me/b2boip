"""Fabrique des pistes de test avec des temps connus au dixième de milliseconde.

Sortie : un .wav par piste + un .json "verite" (instants exacts des temps et des débuts de mesure).
Aucune dépendance en dehors de numpy et de la bibliothèque standard.
"""
import json, wave
from pathlib import Path
import numpy as np

SR = 44100
DUREE = 120          # secondes
SORTIE = Path(__file__).parent / "pistes"
SORTIE.mkdir(exist_ok=True)


def kick(sr=SR, dur=0.30):
    t = np.arange(int(sr * dur)) / sr
    f = 45 + 110 * np.exp(-t * 28)                      # glissando 155 -> 45 Hz
    ph = 2 * np.pi * np.cumsum(f) / sr
    return np.sin(ph) * np.exp(-t * 9) * 0.95


def snare(sr=SR, dur=0.22, graine=1):
    rng = np.random.default_rng(graine)
    t = np.arange(int(sr * dur)) / sr
    bruit = rng.standard_normal(t.size)
    ton = np.sin(2 * np.pi * 190 * t)
    return (0.7 * bruit + 0.5 * ton) * np.exp(-t * 20) * 0.55


def hat(sr=SR, dur=0.05, graine=2):
    rng = np.random.default_rng(graine)
    t = np.arange(int(sr * dur)) / sr
    b = rng.standard_normal(t.size)
    b = np.diff(b, prepend=0)                            # grossier passe-haut
    return b * np.exp(-t * 90) * 0.25


def basse(freq, dur, sr=SR):
    t = np.arange(int(sr * dur)) / sr
    return np.sin(2 * np.pi * freq * t) * np.minimum(1, t * 200) * np.exp(-t * 2.5) * 0.35


def poser(buf, son, instant_s):
    i = int(round(instant_s * SR))
    fin = min(buf.size, i + son.size)
    if i < buf.size:
        buf[i:fin] += son[: fin - i]
    return i / SR                                        # instant réel (échantillon près)


def ecrire(nom, buf, verite):
    buf = np.clip(buf, -1, 1)
    pcm = (buf * 32767).astype("<i2")
    with wave.open(str(SORTIE / f"{nom}.wav"), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes(pcm.tobytes())
    (SORTIE / f"{nom}.json").write_text(json.dumps(verite, indent=1))
    print(f"{nom}: {len(verite['temps_s'])} temps, 1er temps à {verite['temps_s'][0]:.4f} s")


def piste(nom, bpm, decalage_s, motif, description, swing=0.0):
    """motif : liste de (position_en_temps, instrument) sur une mesure de 4 temps."""
    buf = np.zeros(int(SR * DUREE))
    duree_temps = 60.0 / bpm
    temps, debuts_mesure, kicks = [], [], []
    n = 0
    while decalage_s + n * duree_temps < DUREE - 1:
        t0 = decalage_s + n * duree_temps
        temps.append(round(int(round(t0 * SR)) / SR, 6))
        if n % 4 == 0:
            debuts_mesure.append(temps[-1])
            for pos, inst in motif:
                dt = pos * duree_temps
                if swing and (pos * 2) % 2 == 1:           # croches impaires décalées
                    dt += swing * duree_temps / 2
                x = t0 + dt
                if inst == "kick":
                    kicks.append(poser(buf, kick(), x))
                elif inst == "snare":
                    poser(buf, snare(), x)
                elif inst == "hat":
                    poser(buf, hat(), x)
            poser(buf, basse(41.2 if (n // 4) % 2 == 0 else 55.0, 4 * duree_temps), t0)
        n += 1
    verite = {"nom": nom, "bpm": bpm, "description": description,
              "decalage_premier_temps_s": temps[0], "temps_s": temps,
              "debuts_mesure_s": debuts_mesure, "kicks_s": kicks}
    ecrire(nom, buf, verite)


# 1) Étalon : un clic net chaque temps, 120 BPM (pour vérifier la chaîne de mesure elle-même)
buf = np.zeros(int(SR * DUREE)); clic = np.sin(2 * np.pi * 1000 * np.arange(int(SR * 0.02)) / SR) * np.exp(-np.arange(int(SR * 0.02)) / SR * 150)
temps = []
for n in range(int((DUREE - 1 - 0.250) / 0.5)):
    t = 0.250 + n * 0.5
    temps.append(poser(buf, clic, t))
ecrire("etalon_clic_120", buf, {"nom": "etalon_clic_120", "bpm": 120, "description": "clic net chaque temps",
                                "decalage_premier_temps_s": temps[0], "temps_s": temps,
                                "debuts_mesure_s": temps[::4], "kicks_s": temps})

# 2) Dubstep / riddim demi-tempo : 140 BPM, kick sur le 1, caisse claire sur le 3, charleston en croches
piste("dubstep_140", 140, 0.337,
      [(0, "kick"), (2, "snare")] + [(i * 0.5, "hat") for i in range(8)],
      "demi-tempo : kick temps 1, caisse claire temps 3, charleston croches, premier temps à 0,337 s")

# 3) DnB : 174 BPM, kick sur 1 et sur le « et » du 3, caisse claire sur 2 et 4
piste("dnb_174", 174, 0.512,
      [(0, "kick"), (1, "snare"), (2.5, "kick"), (3, "snare")] + [(i * 0.5, "hat") for i in range(8)],
      "DnB : kick temps 1 et 3,5, caisse claire temps 2 et 4, premier temps à 0,512 s")

# 4) Riddim « swingué » : 150 BPM, croches décalées (cas difficile pour la détection des temps)
piste("riddim_swing_150", 150, 0.201,
      [(0, "kick"), (2, "snare")] + [(i * 0.5, "hat") for i in range(8)],
      "riddim avec swing 25 % sur les croches, premier temps à 0,201 s", swing=0.25)
