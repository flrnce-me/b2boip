"""Test A, partie 2 : peut-on retrouver un petit décalage en écoutant le son autour des temps attendus ?

Scénario simulé : l'horloge commune dit « un temps tombe à l'instant T », mais le son du DJ est en
réalité décalé de d (inconnu, ±40 ms au départ). L'estimateur écoute une fenêtre de ±60 ms autour de
chaque temps attendu, cherche où les attaques (début des sons) tombent vraiment, et propose une correction.
On compare à la vraie valeur de d. Rien n'est joué dans Mixxx ni envoyé nulle part. numpy + bibliothèque standard.
Usage : python3 -I test_residu.py
"""
import json, wave
from pathlib import Path
import numpy as np

SR = 44100
DOSSIER = Path(__file__).parent / "pistes"
FENETRE_S = 0.060         # on cherche le décalage dans ±60 ms
NB_ESSAIS = 12            # décalages de départ tirés au hasard par piste et par condition
BLOCS_S = [4, 8, 16]      # durée d'écoute utilisée pour chaque estimation
DERIVE = 1e-4             # l'horloge et le son n'ont pas exactement le même tempo (0,01 %, soit 12 ms sur 2 min)


def charger(nom):
    w = wave.open(str(DOSSIER / f"{nom}.wav"))
    x = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.float64) / 32768
    return x, json.loads((DOSSIER / f"{nom}.json").read_text())


def bruit_rose(n, rng):
    spec = np.fft.rfft(rng.standard_normal(n))
    f = np.arange(spec.size); f[0] = 1
    b = np.fft.irfft(spec / np.sqrt(f), n)
    return b / b.std()


def decaler(x, dec_s):
    """Retarde le son de dec_s secondes (négatif = avance), au plus près de l'échantillon."""
    k = int(round(dec_s * SR)); y = np.zeros_like(x)
    if k >= 0: y[k:] = x[:len(x) - k]
    else: y[:k] = x[-k:]
    return y


def fonction_attaque(x):
    """Plus c'est grand, plus un son démarre fort à cet instant."""
    a = np.abs(x); c = np.concatenate([[0], np.cumsum(a)]); m = 88      # moyenne glissante sur 2 ms
    e = (c[m:] - c[:-m]) / m; e = np.concatenate([e, np.zeros(m - 1)])
    eps = 1e-3 * (e.mean() + 1e-9)
    h = 22                                                              # 0,5 ms de chaque côté
    o = np.zeros_like(e); o[h:-h] = np.maximum(0, np.log(e[2 * h:] + eps) - np.log(e[:-2 * h] + eps))
    return o


def estimer(o, attendus_s):
    """Retourne la correction (secondes) à ajouter aux temps attendus pour tomber sur les attaques."""
    W = int(FENETRE_S * SR); decal = np.arange(-W, W + 1)
    score = np.zeros(decal.size)
    for t in attendus_s:
        i = int(round(t * SR))
        if i - W < 0 or i + W >= o.size: continue
        score += o[i + decal]
    k = np.arange(-176, 177); g = np.exp(-0.5 * (k / 44.0) ** 2); g /= g.sum()      # lissage 1 ms
    score = np.convolve(score, g, mode="same")
    j = int(score.argmax())
    if 0 < j < score.size - 1:                                                       # affinage sous l'échantillon
        a, b, c = score[j - 1], score[j], score[j + 1]; j = j + 0.5 * (a - c) / (a - 2 * b + c + 1e-12)
    return float(np.interp(j, np.arange(score.size), decal)) / SR


def essai(nom, autre, condition, rng):
    x, v = charger(nom)
    vrais = np.array(v["temps_s"])
    d0 = rng.uniform(-0.040, 0.040)                      # décalage de départ inconnu de l'estimateur
    son = decaler(x, d0)
    if condition in ("autre piste", "bruit + autre piste"):
        y, _ = charger(autre)
        son = son + 0.7 * decaler(y, rng.uniform(0, 0.5))   # un second morceau joue en même temps
    if condition in ("bruit", "bruit + autre piste"):
        son = son + 0.8 * son.std() * bruit_rose(son.size, rng)  # bruit à ~ -2 dB sous le signal
    o = fonction_attaque(son)
    resultats = {}
    for B in BLOCS_S:
        erreurs = []
        for debut in np.arange(1.0, 119.0 - B, B):
            dans = vrais[(vrais >= debut) & (vrais < debut + B)]
            if dans.size < 4: continue
            # l'horloge se trompe un peu de rythme : attendu = vrai*(1-DERIVE) ; le son, lui, est à d0
            attendus = dans * (1 - DERIVE)
            vrai_decalage = np.mean(dans + d0 - attendus)                # ce qu'il faut trouver (moyenne sur le bloc)
            erreurs.append((estimer(o, attendus) - vrai_decalage) * 1000)
        resultats[B] = erreurs
    return resultats


def main():
    rng = np.random.default_rng(7)
    pistes = ["etalon_clic_120", "dubstep_140", "dnb_174", "riddim_swing_150"]
    conditions = ["propre", "bruit", "autre piste", "bruit + autre piste"]
    print("Erreur de l'estimateur = (correction trouvée - correction vraie), en ms. 0 = parfait.")
    print("biais = erreur moyenne (réglable une fois pour toutes) ; dispersion = écart-type (ce qu'on ne peut pas régler)\n")
    for cond in conditions:
        print(f"### condition : {cond}")
        print(f"{'piste':<18}{'bloc':>5}{'biais':>9}{'dispersion':>12}{'|err|>5 ms':>12}{'|err|>2 ms':>12}{'estimations':>13}")
        for k, nom in enumerate(pistes):
            autre = pistes[(k + 1) % len(pistes)]
            tout = {B: [] for B in BLOCS_S}
            for _ in range(NB_ESSAIS):
                for B, e in essai(nom, autre, cond, rng).items(): tout[B] += e
            for B in BLOCS_S:
                e = np.array(tout[B])
                print(f"{nom:<18}{B:>4}s{e.mean():>+8.2f} {e.std():>10.2f}  {100*(np.abs(e-e.mean())>5).mean():>10.1f}%{100*(np.abs(e-e.mean())>2).mean():>11.1f}%{e.size:>13}")
        print()


main()
