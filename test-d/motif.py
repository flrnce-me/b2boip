#!/usr/bin/env python3
"""Ré-analyse d'une séance du Test D par « motif de mesure ».

Idée : au lieu de chercher une attaque à chaque temps (fragile dans un mur de basses), on replie
le morceau sur la mesure de l'horloge Link (4 temps) et on obtient son motif rythmique moyen
(kick, caisse claire, demi-temps compris). Puis, bloc par bloc, on cherche de combien le motif local
est décalé par rapport au motif moyen. Si le morceau est calé sur l'horloge, ce décalage reste à 0.

Usage : python3 -I motif.py enregistrements/seance1-140 [--bande basses|large|les-deux]
        python3 -I motif.py --synthese          (contrôle sur les pistes du Test A)
"""
import argparse, json, re, sys, wave
from pathlib import Path
import numpy as np

ICI = Path(__file__).resolve().parent
QUANTUM = 4
SR_ANA = 4000          # résolution de l'analyse : 0,25 ms
BLOC_S = 8.0
FENETRE_MS = 60.0


def bande(x, sr, mode):
    """Ramène à 4 kHz ; 'basses' garde < 150 Hz (le kick), 'large' garde tout."""
    f = sr // SR_ANA
    if mode == "large":
        # enveloppe large bande : on prend |x| avant moyenne pour ne pas perdre les aigus
        return np.abs(x[: x.size // f * f]).reshape(-1, f).mean(axis=1)
    y = x[: x.size // f * f].reshape(-1, f).mean(axis=1)
    Y = np.fft.rfft(y); Y[int(150 * y.size / SR_ANA):] = 0
    return np.abs(np.fft.irfft(Y, y.size))


def attaque(env):
    """Montée de l'énergie (log), lissée sur 2 ms : grand quand un son démarre."""
    m = int(0.002 * SR_ANA); c = np.concatenate([[0], np.cumsum(env)])
    e = np.concatenate([(c[m:] - c[:-m]) / m, np.zeros(m - 1)])
    eps = 0.05 * (e.mean() + 1e-12); h = 2   # eps assez grand : on ignore les montées dans le quasi-silence (pré-oscillations du filtre)
    o = np.zeros_like(e); o[h:-h] = np.maximum(0, np.log(e[2 * h:] + eps) - np.log(e[:-2 * h] + eps))
    return o


def replier(o, debuts_mesure, longueur):
    """Motif moyen sur une mesure : moyenne des tranches [début de mesure, +longueur]."""
    tr = [o[int(round(d)): int(round(d)) + longueur] for d in debuts_mesure
          if 0 <= int(round(d)) and int(round(d)) + longueur <= o.size]
    if not tr: return None, 0
    return np.mean(tr, axis=0), len(tr)


def decalage_circulaire(motif, ref, W):
    """Décalage (en échantillons, ±W) qui superpose le mieux `motif` à `ref` (corrélation circulaire)."""
    a = motif - motif.mean(); b = ref - ref.mean()
    cc = np.fft.irfft(np.fft.rfft(a) * np.conj(np.fft.rfft(b)), a.size)
    lags = np.arange(-W, W + 1); vals = cc[lags % a.size]
    j = int(vals.argmax())
    if 0 < j < vals.size - 1:
        p, q, r = vals[j - 1], vals[j], vals[j + 1]; jf = j + 0.5 * (p - r) / (p - 2 * q + r + 1e-12)
    else:
        jf = j
    net = vals[j] / (np.sqrt((a * a).sum() * (b * b).sum()) + 1e-12)   # 1 = motif identique
    return float(np.interp(jf, np.arange(vals.size), lags)), float(net)


def analyser(o, debuts_mesure, longueur, deb, fin, etiquette):
    dm = debuts_mesure[(debuts_mesure >= deb) & (debuts_mesure + longueur <= fin)]
    ref, n = replier(o, dm, longueur)
    if ref is None or n < 8: return None
    W = int(FENETRE_MS / 1000 * SR_ANA)
    mes_par_bloc = max(2, int(round(BLOC_S / (longueur / SR_ANA))))
    blocs = [replier(o, dm[i:i + mes_par_bloc], longueur)[0] for i in range(0, len(dm) - mes_par_bloc + 1, mes_par_bloc)]
    tps = [dm[i] / SR_ANA for i in range(0, len(dm) - mes_par_bloc + 1, mes_par_bloc)]
    if len(blocs) < 3: return None
    # 1) chaîne : décalage de chaque bloc par rapport au précédent (suit une dérive lente sans motif global flou)
    cum = [0.0]
    for i in range(1, len(blocs)):
        d, _ = decalage_circulaire(blocs[i], blocs[i - 1], W); cum.append(cum[-1] + d)
    # 2) motif de référence = blocs réalignés ; 3) chaque bloc mesuré contre ce motif net (2 passes)
    offs = np.array(cum)
    for _ in range(2):
        ref = np.mean([np.roll(bl, -int(round(o_))) for bl, o_ in zip(blocs, offs)], axis=0)
        # chaque bloc est recherché autour de sa position estimée (±W), ce qui suit une dérive de n'importe quelle taille
        res = [decalage_circulaire(np.roll(bl, -int(round(o_))), ref, W) for bl, o_ in zip(blocs, offs)]
        offs = np.array([int(round(o_)) + r[0] for o_, r in zip(offs, res)]); nets = [r[1] for r in res]
    offs = offs / SR_ANA * 1000
    nets, tps = np.array(nets), np.array(tps)
    if offs.size < 3: return None
    tendance = np.polyval(np.polyfit(np.array(tps), offs, 1), np.array(tps))
    med = np.median(offs); mad = 1.4826 * np.median(np.abs(offs - tendance))
    bons = nets >= 0.5
    derive = np.polyfit((tps - tps[0]) / 60, offs, 1)[0]
    # où tombe l'attaque la plus forte dans la mesure (en ms depuis le « 1 » de l'horloge)
    pic = int(ref.argmax()); pic_ms = pic / SR_ANA * 1000
    temps_ms = longueur / SR_ANA * 1000 / QUANTUM
    nettete = ref.max() / (np.median(ref) + 1e-12)
    # plages stables : blocs consécutifs qui ne bougent pas de plus de 1 ms l'un par rapport à l'autre
    plages, debut = [], 0
    for i in range(1, offs.size + 1):
        if i == offs.size or abs(offs[i] - offs[i - 1]) > 1.0:
            if i - debut >= 2: plages.append((debut, i))
            debut = i
    stable_s = sum((b_ - a_) * BLOC_S for a_, b_ in plages)
    if plages:
        a_, b_ = max(plages, key=lambda p_: p_[1] - p_[0]); longue = ((b_ - a_) * BLOC_S, float(np.std(offs[a_:b_])))
        bruit = float(np.sqrt(np.mean(np.concatenate([(offs[a__:b__] - offs[a__:b__].mean()) ** 2 for a__, b__ in plages]))))
    else:
        longue, bruit = (0.0, float("nan")), float("nan")
    return dict(stable_s=stable_s, total_s=offs.size * BLOC_S, longue=longue, bruit_stable=bruit, sauts=max(0, len(plages) - 1), seg=etiquette, n_mesures=n, blocs=offs.size, mediane=med, dispersion=mad,
                pire=float(np.abs(offs - tendance).max()), derive=derive, part_nette=float(bons.mean()),
                pic_ms=pic_ms, pic_temps=pic_ms / temps_ms + 1, nettete=nettete, ref=ref, offs=offs, tps=tps)


def imprimer(rs, titre):
    print(f"\n{titre}")
    print(f"{'segment':<30}{'temps stable':>14}{'plus longue plage':>19}{'bruit dans les plages':>23}{'sauts':>7}")
    for r in rs:
        print(f"{r['seg'][:29]:<30}{r['stable_s']:>5.0f}/{r['total_s']:<4.0f} s{r['longue'][0]:>12.0f} s{r['bruit_stable']:>17.2f} ms{r['sauts']:>9}")
    print()
    print(f"{'segment':<30}{'mesures':>8}{'dispersion':>12}{'pire':>9}{'dérive':>13}{'blocs nets':>12}{'attaque la + forte':>22}")
    for r in rs:
        print(f"{r['seg'][:29]:<30}{r['n_mesures']:>8}{r['dispersion']:>10.2f}ms{r['pire']:>7.1f}ms{r['derive']:>+9.2f}ms/min"
              f"{100 * r['part_nette']:>10.0f} %{r['pic_ms']:>11.0f} ms (temps {r['pic_temps']:.2f})")


def seance(dossier, mode):
    infos = json.loads((dossier / "infos.json").read_text()); sr = infos["sr"]
    w = wave.open(str(dossier / "audio.wav"))
    x = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.float32) / 32768
    x = x.reshape(-1, 2).mean(axis=1)
    ech = [json.loads(l) for l in open(dossier / "echantillons.jsonl")]
    b, a = np.polyfit([e["n_apres"] for e in ech], [e["t_us"] for e in ech], 1)
    n_de_t = lambda t: (t - a) / b
    hor = [json.loads(l) for l in open(dossier / "horloge.jsonl")]
    bat = np.array([(h["t_us"], h["beat_at_time"]) for h in hor if h.get("beat_at_time") is not None])
    pente, orig = np.polyfit(bat[:, 0], bat[:, 1], 1)
    t_fin = a + b * x.size
    k0 = int(np.ceil((orig + pente * a) / QUANTUM)) * QUANTUM
    k1 = int((orig + pente * t_fin))
    ks = np.arange(k0, k1, QUANTUM)                                      # numéros de temps des « 1 »
    debuts = n_de_t((ks - orig) / pente) / (sr / SR_ANA)                 # en échantillons à 4 kHz
    longueur = int(round(QUANTUM * 60 / (pente * 60e6) * SR_ANA))
    rep = [json.loads(l) for l in open(dossier / "reperes.jsonl")]
    bornes = [(infos["debut_us"], "début")] + [(r["t_us"], r["libelle"]) for r in rep]
    segs = []
    for i, (t0, lib) in enumerate(bornes):
        t1 = bornes[i + 1][0] if i + 1 < len(bornes) else t_fin
        segs.append((lib, n_de_t(t0) / (sr / SR_ANA), n_de_t(t1) / (sr / SR_ANA)))
    # périodes où Link était connecté
    connexions, prev, t_on = [], "0", None
    for h in hor:
        m = re.search(r":peers\s+(\d+)", h.get("msg", ""))
        if not m: continue
        if m.group(1) != prev:
            if m.group(1) == "1": t_on = h["t_us"]
            elif t_on: connexions.append((t_on, h["t_us"])); t_on = None
            prev = m.group(1)
    if t_on: connexions.append((t_on, t_fin))
    t0s = infos["debut_us"]
    print(f"Séance {dossier.name} : {pente * 60e6:.4f} BPM ; Link connecté de "
          + ", ".join(f"{(c0 - t0s) / 1e6:.0f}-{(c1 - t0s) / 1e6:.0f} s" for c0, c1 in connexions))
    modes = ["basses", "large"] if mode == "les-deux" else [mode]
    tous = {}
    for md in modes:
        o = attaque(bande(x, sr, md))
        rs = [r for lib, d0, d1 in segs if (r := analyser(o, debuts, longueur, d0, d1, lib))]
        imprimer(rs, f"- écoute « {md} » -"); tous[md] = rs
    return tous, longueur


def synthese():
    """Contrôle : pistes du Test A, horloge parfaite à leur tempo ; puis horloge fausse de 0,1 %."""
    dossier = ICI.parent / "test-a" / "pistes"
    for nom in ["dubstep_140", "dnb_174", "riddim_swing_150"]:
        v = json.loads((dossier / f"{nom}.json").read_text())
        w = wave.open(str(dossier / f"{nom}.wav")); sr = w.getframerate()
        x = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.float32) / 32768
        if sr % SR_ANA:   # 44,1 kHz : on rééchantillonne grossièrement à 48 kHz par interpolation
            t = np.arange(int(x.size * 48000 / sr)) / 48000; x = np.interp(t, np.arange(x.size) / sr, x).astype(np.float32); sr = 48000
        for ecart in (0.0, 0.001):
            bpm_horloge = v["bpm"] * (1 + ecart)
            longueur = int(round(QUANTUM * 60 / bpm_horloge * SR_ANA))
            premier = v["debuts_mesure_s"][0]
            debuts = (premier + np.arange(0, 200) * QUANTUM * 60 / bpm_horloge) * SR_ANA
            for md in ("basses", "large"):
                o = attaque(bande(x, sr, md))
                r = analyser(o, debuts, longueur, 0, o.size, nom)
                print(f"{nom:<18} horloge {'juste' if not ecart else 'fausse de 0,1 %':<16} écoute {md:<7}: dispersion {r['dispersion']:.2f} ms,"
                      f" dérive {r['derive']:+.2f} ms/min (attendu {ecart * 60000:+.1f}), blocs nets {100 * r['part_nette']:.0f} %,"
                      f" attaque la + forte au temps {r['pic_temps']:.2f}")


def main():
    p = argparse.ArgumentParser(); p.add_argument("dossier", nargs="?"); p.add_argument("--bande", default="les-deux")
    p.add_argument("--synthese", action="store_true"); a = p.parse_args()
    if a.synthese: return synthese()
    d = Path(a.dossier); d = d if d.is_absolute() else ICI / d
    tous, longueur = seance(d, a.bande)
    try:
        import matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
        for md, rs in tous.items():
            fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14, 4.5), gridspec_kw={"width_ratios": [1.6, 1]})
            for r in rs:
                ax1.plot(r["tps"], r["offs"] - r["mediane"], ".-", label=r["seg"][:22])
                ax2.plot(np.arange(r["ref"].size) / SR_ANA * 1000, r["ref"] / r["ref"].max(), lw=.8, label=r["seg"][:22])
            ax1.set_xlabel("temps (s)"); ax1.set_ylabel("glissement du motif (ms)"); ax1.grid(alpha=.3); ax1.set_ylim(-30, 30)
            ax1.set_title(f"Le motif glisse-t-il par rapport à l'horloge ? (écoute {md})")
            for k in range(QUANTUM): ax2.axvline(k * longueur / SR_ANA * 1000 / QUANTUM, color="k", lw=.5, ls=":")
            ax2.set_xlabel("position dans la mesure de l'horloge (ms)"); ax2.set_title("Motif moyen (pointillés = les 4 temps)"); ax2.legend(fontsize=7)
            fig.tight_layout(); fig.savefig(d / f"motif-{md}.png", dpi=110); print(f"Graphique : {d / f'motif-{md}.png'}")
    except Exception as ex:
        print("(pas de graphique :", ex, ")")


if __name__ == "__main__":
    main()
