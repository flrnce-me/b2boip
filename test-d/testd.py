#!/usr/bin/env python3
"""Test D - rekordbox suit-il une horloge Link externe, et de combien ses kicks s'en écartent-ils ?

Trois commandes :
  python3 testd.py check                                   vérifie Carabiner, l'horloge, les sources audio
  python3 testd.py run --bpm 140 --source <source> --nom essai1
                                                           publie un Link à 140 BPM, enregistre la source audio,
                                                           journalise l'horloge ; Ctrl+C pour arrêter
  python3 testd.py analyse enregistrements/essai1          compare les kicks enregistrés aux temps Link

Pendant `run`, taper un libellé + Entrée pose un repère (ex. le nom du morceau) : l'analyse se fait par repère.
Dépendances : numpy, matplotlib (présents), parecord (PipeWire/Pulse), le binaire Carabiner dans ./carabiner/.
"""
import argparse, collections, json, os, re, signal, socket, subprocess, sys, threading, time, wave
from pathlib import Path
import numpy as np

ICI = Path(__file__).resolve().parent
CARABINER = ICI / "carabiner" / "Carabiner"
PORT = 17000
SR = 48000
CANAUX = 2
QUANTUM = 4


def now_us():
    return time.monotonic_ns() // 1000


# ----------------------------------------------------------------------------- Carabiner
class Horloge:
    """Lance Carabiner et dialogue avec lui en TCP. Journalise tout ce qu'il envoie."""

    def __init__(self, journal, bpm=None, imposer=False, faux=False):
        self.journal = journal; self.bpm_voulu = bpm; self.imposer = imposer; self.faux = faux
        self.proc = None; self.sock = None; self.etat = {}; self.lock = threading.Lock()
        self.reponses = []; self.cond = threading.Condition()

    def demarrer(self):
        if self.faux:
            cmd = [sys.executable, str(ICI / "faux_carabiner.py"), "--port", str(PORT)]
        elif CARABINER.exists():
            cmd = [str(CARABINER), "--port", str(PORT), "--poll", "100"]
        else:
            sys.exit(f"Carabiner introuvable : {CARABINER} (voir README.md, ou --faux pour un essai sans Link)")
        self.proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(50):
            try:
                self.sock = socket.create_connection(("127.0.0.1", PORT), timeout=1); break
            except OSError:
                time.sleep(0.1)
        else:
            sys.exit("Carabiner ne répond pas sur le port 17000")
        self.sock.settimeout(None)
        threading.Thread(target=self._lire, daemon=True).start()
        if self.bpm_voulu:
            self.envoyer(f"bpm {self.bpm_voulu:.2f}")
        time.sleep(0.3)

    def arreter(self):
        try:
            if self.sock: self.sock.close()
        finally:
            if self.proc: self.proc.terminate()

    def envoyer(self, msg):
        self.sock.sendall((msg + "\n").encode())

    def _lire(self):
        tampon = b""
        while True:
            try:
                bloc = self.sock.recv(4096)
            except OSError:
                return
            if not bloc: return
            tampon += bloc
            while b"\n" in tampon:
                ligne, tampon = tampon.split(b"\n", 1)
                self._traiter(ligne.decode(errors="replace").strip())

    def _traiter(self, ligne):
        t = now_us()
        self.journal.write(json.dumps({"t_us": t, "msg": ligne}) + "\n"); self.journal.flush()
        champs = dict(re.findall(r":([a-z-]+)\s+([-\d.]+|true|false)", ligne))
        with self.lock:
            if ligne.startswith("status"):
                self.etat.update(champs); self.etat["t_us"] = t
                if self.imposer and self.bpm_voulu and abs(float(champs.get("bpm", self.bpm_voulu)) - self.bpm_voulu) > 0.005:
                    self.envoyer(f"bpm {self.bpm_voulu:.2f}")
        with self.cond:
            self.reponses.append((t, ligne)); self.cond.notify_all()

    def demander(self, msg, prefixe, delai=1.0):
        """Envoie une requête et attend la réponse qui commence par `prefixe`."""
        with self.cond:
            n = len(self.reponses)
        self.envoyer(msg)
        fin = time.monotonic() + delai
        with self.cond:
            while time.monotonic() < fin:
                for t, l in self.reponses[n:]:
                    if l.startswith(prefixe): return t, l
                self.cond.wait(timeout=0.05)
        return None, None

    def beat_a(self, t_us):
        _, l = self.demander(f"beat-at-time {t_us} {QUANTUM}", "beat-at-time")
        if not l: return None
        m = re.search(r":beat\s+([-\d.]+)", l)
        return float(m.group(1)) if m else None


# ----------------------------------------------------------------------------- capture audio
class Capture:
    """parecord → fichier WAV, avec l'heure monotone à chaque bloc pour relier échantillons et horloge."""

    def __init__(self, source, dossier):
        self.source = source; self.dossier = dossier
        self.wav = wave.open(str(dossier / "audio.wav"), "wb")
        self.wav.setnchannels(CANAUX); self.wav.setsampwidth(2); self.wav.setframerate(SR)
        self.journal = open(dossier / "echantillons.jsonl", "w")
        self.n = 0; self.niveaux = collections.deque(maxlen=10); self.proc = None; self.stop = False

    def demarrer(self):
        cmd = ["parecord", "--raw", "--format=s16le", f"--rate={SR}", f"--channels={CANAUX}",
               "--latency-msec=20", "-d", self.source]
        self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        threading.Thread(target=self._boucle, daemon=True).start()

    def _boucle(self):
        taille = SR // 10 * CANAUX * 2                       # blocs de 100 ms
        while not self.stop:
            bloc = self.proc.stdout.read(taille)
            if not bloc: break
            t = now_us()
            self.journal.write(json.dumps({"n_avant": self.n, "n_apres": self.n + len(bloc) // (CANAUX * 2), "t_us": t}) + "\n")
            self.wav.writeframes(bloc)
            self.n += len(bloc) // (CANAUX * 2)
            x = np.frombuffer(bloc, dtype="<i2").astype(np.float32) / 32768
            self.niveaux.append(20 * np.log10(np.sqrt(np.mean(x * x)) + 1e-9))   # niveau du bloc ; l'affichage prend le max de la dernière seconde

    def arreter(self):
        self.stop = True
        if self.proc: self.proc.terminate()
        time.sleep(0.2)
        self.wav.close(); self.journal.close()
        err = self.proc.stderr.read().decode(errors="replace").strip() if self.proc else ""
        return err


# ----------------------------------------------------------------------------- commandes
def cmd_check(args):
    print("Carabiner :", "présent" if CARABINER.exists() else "ABSENT (à télécharger dans test-d/carabiner/)")
    if CARABINER.exists():
        j = open(os.devnull, "w"); h = Horloge(j, bpm=120)
        h.demarrer()
        t0 = now_us(); b0 = h.beat_a(t0); time.sleep(1.0); t1 = now_us(); b1 = h.beat_a(t1)
        with h.lock: etat = dict(h.etat)
        h.arreter()
        if b0 is None or b1 is None:
            print("  ✘ pas de réponse à beat-at-time"); return
        vitesse = (b1 - b0) / ((t1 - t0) / 1e6) * 60
        debut = float(etat.get("start", 0))
        print(f"  ✔ dialogue OK ; tempo mesuré sur 1 s : {vitesse:.3f} BPM (attendu 120) ; pairs Link : {etat.get('peers','?')}")
        print(f"  horloge : :start = {debut:.0f} µs, maintenant = {t1} µs → {'même base de temps (monotone) ✔' if 0 < debut < t1 else 'BASE DE TEMPS DIFFÉRENTE ✘'}")
    print("\nSources audio disponibles (parecord -d <nom>) :")
    out = subprocess.run(["pactl", "list", "short", "sources"], capture_output=True, text=True).stdout
    for l in out.strip().splitlines():
        print("  ", l.split("\t")[1])
    print("\nNotes : pour Link, le pare-feu du PC doit laisser entrer l'UDP 20808 depuis le réseau local (voir README.md).")


def cmd_run(args):
    dossier = ICI / "enregistrements" / args.nom
    dossier.mkdir(parents=True, exist_ok=True)
    infos = {"bpm": args.bpm, "source": args.source, "debut_us": now_us(), "quantum": QUANTUM, "sr": SR}
    (dossier / "infos.json").write_text(json.dumps(infos, indent=1))
    jh = open(dossier / "horloge.jsonl", "w"); jr = open(dossier / "reperes.jsonl", "w")
    h = Horloge(jh, bpm=args.bpm, imposer=args.imposer, faux=args.faux); h.demarrer()
    if args.faux: print("⚠ FAUSSE horloge Link (--faux) : aucun pair réseau, sert seulement à tester la chaîne de mesure.")
    cap = Capture(args.source, dossier); cap.demarrer()
    print(f"Link publié à {args.bpm} BPM. Enregistrement de « {args.source} » → {dossier}")
    print("Tape un libellé + Entrée pour poser un repère (ex. le nom du morceau). Ctrl+C pour arrêter.\n")

    def lire_reperes():
        for ligne in sys.stdin:
            jr.write(json.dumps({"t_us": now_us(), "libelle": ligne.strip()}) + "\n"); jr.flush()
            print(f"   ▸ repère : {ligne.strip()}")
    threading.Thread(target=lire_reperes, daemon=True).start()

    fini = False
    def stop(*_):
        nonlocal fini; fini = True
    signal.signal(signal.SIGINT, stop)
    while not fini:
        t = now_us(); b = h.beat_a(t)
        with h.lock: etat = dict(h.etat)
        jh.write(json.dumps({"t_us": t, "beat_at_time": b}) + "\n"); jh.flush()
        pairs = etat.get("peers", "?"); bpm = etat.get("bpm", "?")
        print(f"\r  {cap.n / SR:6.0f} s | pairs Link : {pairs} | tempo : {bpm} | temps {'?' if b is None else int(b % QUANTUM) + 1}/{QUANTUM} | niveau {max(cap.niveaux, default=-120.0):6.1f} dBFS   ", end="", flush=True)
        time.sleep(1.0)
    print("\nArrêt…")
    err = cap.arreter(); h.arreter(); jh.close(); jr.close()
    if err: print("parecord :", err)
    print(f"Enregistré {cap.n / SR:.0f} s. Analyse : python3 testd.py analyse enregistrements/{args.nom}")


# ----------------------------------------------------------------------------- analyse
def fonction_attaque(x, sr):
    a = np.abs(x); c = np.concatenate([[0], np.cumsum(a)]); m = max(1, int(sr * 0.002))
    e = (c[m:] - c[:-m]) / m; e = np.concatenate([e, np.zeros(m - 1)])
    eps = 1e-3 * (e.mean() + 1e-9); h = max(1, int(sr * 0.0005))
    o = np.zeros_like(e); o[h:-h] = np.maximum(0, np.log(e[2 * h:] + eps) - np.log(e[:-2 * h] + eps))
    return o


def score_decalages(o, positions, W, sr):
    decal = np.arange(-W, W + 1); score = np.zeros(decal.size); n = 0
    for i in positions:
        i = int(round(i))
        if i - W < 0 or i + W >= o.size: continue
        score += o[i + decal]; n += 1
    if n == 0: return decal, score, 0
    k = np.arange(-4 * int(sr * 0.001), 4 * int(sr * 0.001) + 1); g = np.exp(-0.5 * (k / (sr * 0.001)) ** 2); g /= g.sum()
    return decal, np.convolve(score, g, mode="same"), n


def meilleur(decal, score, sr):
    j = int(score.argmax())
    if 0 < j < score.size - 1:
        a, b, c = score[j - 1], score[j], score[j + 1]; jf = j + 0.5 * (a - c) / (a - 2 * b + c + 1e-12)
    else:
        jf = j
    conf = score[j] / (np.median(score) + 1e-12)
    return float(np.interp(jf, np.arange(score.size), decal)) / sr * 1000, float(conf)


def cmd_analyse(args):
    dossier = Path(args.dossier)
    if not dossier.is_absolute(): dossier = ICI / dossier
    infos = json.loads((dossier / "infos.json").read_text()); sr = infos["sr"]
    w = wave.open(str(dossier / "audio.wav")); x = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.float64) / 32768
    x = x.reshape(-1, CANAUX).mean(axis=1)
    duree = x.size / sr
    print(f"Enregistrement : {duree:.0f} s, tempo publié {infos['bpm']} BPM, source {infos['source']}")

    # 1) échantillon ↔ heure monotone : droite t = a + b·n sur tous les blocs
    ech = [json.loads(l) for l in open(dossier / "echantillons.jsonl")]
    n = np.array([e["n_apres"] for e in ech], float); t = np.array([e["t_us"] for e in ech], float)
    b, a = np.polyfit(n, t, 1)
    ppm = (b * sr / 1e6 - 1) * 1e6
    res = t - (a + b * n)
    print(f"Horloge de capture : écart de cadence {ppm:+.1f} ppm par rapport à l'horloge du PC ; gigue des blocs ±{np.std(res)/1000:.1f} ms")
    t_de_n = lambda nn: a + b * nn
    n_de_t = lambda tt: (tt - a) / b

    # 2) ligne de temps Link : beat = beat0 + bpm/60 · (t - t0)
    hor = [json.loads(l) for l in open(dossier / "horloge.jsonl")]
    bat = [(h["t_us"], h["beat_at_time"]) for h in hor if "beat_at_time" in h and h["beat_at_time"] is not None]
    tb = np.array([p[0] for p in bat], float); bb = np.array([p[1] for p in bat], float)
    pente, orig = np.polyfit(tb, bb, 1); bpm_mesure = pente * 60e6
    resid_beat = (bb - (orig + pente * tb)) * 60e3 / bpm_mesure
    msgs = [h["msg"] for h in hor if "msg" in h]
    tempos = sorted({re.search(r":bpm\s+([-\d.]+)", m).group(1) for m in msgs if m.startswith("status") and ":bpm" in m})
    pairs = sorted({re.search(r":peers\s+(\d+)", m).group(1) for m in msgs if m.startswith("status") and ":peers" in m})
    print(f"Ligne de temps Link : {bpm_mesure:.4f} BPM mesurés (publié {infos['bpm']}) ; tempos vus dans les statuts : {tempos} ; pairs vus : {pairs}")
    if np.abs(resid_beat).max() > 5:
        print(f"  ⚠ la ligne de temps a bougé (jusqu'à {np.abs(resid_beat).max():.0f} ms) : quelqu'un a touché au tempo ou à la phase pendant l'enregistrement.")
    if "0" in pairs and len(pairs) == 1:
        print("  ⚠ aucun pair Link n'a jamais été vu : rekordbox n'a pas rejoint la session (réseau ? pare-feu ? bouton LINK ?)")

    # 3) temps attendus en échantillons
    k0 = int(np.ceil(orig + pente * t_de_n(0))); k1 = int(np.floor(orig + pente * t_de_n(x.size)))
    beats = np.arange(k0, k1 + 1)
    t_beats = (beats - orig) / pente
    s_beats = n_de_t(t_beats)

    # 4) repères → segments
    rep = [json.loads(l) for l in open(dossier / "reperes.jsonl")] if (dossier / "reperes.jsonl").exists() else []
    bornes = [(infos["debut_us"], "début")] + [(r["t_us"], r["libelle"]) for r in rep]
    segments = []
    for i, (tdeb, lib) in enumerate(bornes):
        tfin = bornes[i + 1][0] if i + 1 < len(bornes) else t_de_n(x.size)
        sdeb, sfin = max(0, n_de_t(tdeb)), min(x.size, n_de_t(tfin))
        if sfin - sdeb > 10 * sr: segments.append((lib, sdeb, sfin))

    if args.basses:
        # ne garder que les basses (< 150 Hz, là où vit le kick) : moyenne par 12 → 4 kHz, puis coupe nette par FFT
        f = 12; x = x[: x.size // f * f].reshape(-1, f).mean(axis=1); sr = sr // f
        X = np.fft.rfft(x); X[int(150 * x.size / sr):] = 0; x = np.fft.irfft(X, x.size)
        s_beats = s_beats / f; segments = [(l, a_ / f, b_ / f) for l, a_, b_ in segments]
        print("(mode --basses : seules les fréquences sous 150 Hz sont écoutées)")
    o = fonction_attaque(x, sr)
    demi_temps = int(60 / bpm_mesure * sr / 2)
    BLOC = 8.0; W_fin = int(0.060 * sr)
    print("\nRésultats par segment (décalage = kicks enregistrés - temps Link ; positif = le son est en retard sur l'horloge)")
    print(f"{'segment':<28}{'grossier':>10}{'médiane':>10}{'dispersion':>12}{'min…max':>16}{'dérive':>12}{'blocs douteux':>15}{'temps fort sur':>16}")
    tout = []
    for lib, sdeb, sfin in segments:
        dans = (s_beats >= sdeb) & (s_beats < sfin)
        decal, sc, nb = score_decalages(o, s_beats[dans], demi_temps, sr)
        if nb < 8: continue
        d0_ms, conf0 = meilleur(decal, sc, sr)
        d0 = int(round(d0_ms / 1000 * sr))
        offs, confs, tmid = [], [], []
        for deb in np.arange(sdeb, sfin - BLOC * sr, BLOC * sr):
            m = (s_beats >= deb) & (s_beats < deb + BLOC * sr)
            dec, s, nb2 = score_decalages(o, s_beats[m] + d0, W_fin, sr)
            if nb2 < 4: continue
            d_ms, c = meilleur(dec, s, sr); offs.append(d0_ms + d_ms); confs.append(c); tmid.append((deb + BLOC * sr / 2 - sdeb) / sr)
        offs = np.array(offs); confs = np.array(confs); tmid = np.array(tmid)
        if offs.size < 2: continue
        med = np.median(offs); mad = 1.4826 * np.median(np.abs(offs - med))
        douteux = int((confs < 2.0).sum())
        derive = np.polyfit(tmid / 60, offs, 1)[0] if offs.size > 2 else 0.0
        # temps fort : énergie d'attaque sur chaque position de la mesure, au décalage trouvé
        e = np.zeros(QUANTUM); c = np.zeros(QUANTUM)
        for kk, ss in zip(beats[dans], s_beats[dans]):
            i = int(round(ss + d0))
            if 0 <= i < o.size - 1: e[kk % QUANTUM] += o[max(0, i - W_fin // 4): i + W_fin // 4].max(); c[kk % QUANTUM] += 1
        e = e / np.maximum(c, 1); fort = int(e.argmax()) + 1
        print(f"{lib[:27]:<28}{d0_ms:>+9.1f}ms{med:>+9.1f}ms{mad:>10.1f}ms{offs.min():>+8.1f}…{offs.max():<+7.1f}{derive:>+8.2f}ms/min{douteux:>8}/{offs.size:<6}{fort:>8} sur {QUANTUM}")
        tout.append((lib, tmid + (sdeb / sr), offs, confs))

    # 5) graphique
    try:
        import matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
        fig, ax = plt.subplots(figsize=(11, 4))
        for lib, tm, offs, confs in tout:
            ax.plot(tm, offs, ".-", label=lib[:20]); ax.plot(tm[confs < 2], offs[confs < 2], "rx")
        ax.set_xlabel("temps (s)"); ax.set_ylabel("décalage kicks - Link (ms)"); ax.grid(alpha=.3); ax.legend(fontsize=8)
        ax.set_title(f"Test D - {dossier.name} - {bpm_mesure:.2f} BPM (croix rouges = estimation douteuse)")
        fig.tight_layout(); nomfig = "decalages-basses.png" if args.basses else "decalages.png"
        fig.savefig(dossier / nomfig, dpi=110)
        print(f"\nGraphique : {dossier / nomfig}")
    except Exception as ex:
        print("(pas de graphique :", ex, ")")
    print("\nLecture : « dispersion » (écart robuste entre blocs de 8 s) est le chiffre clé. ≤ 3 ms = excellent ; ≤ 10 ms = utilisable ;"
          " au-delà, ou beaucoup de blocs douteux, l'estimateur décroche sur ce morceau. « grossier » = latence totale de la chaîne (fixe, sans importance).")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = p.add_subparsers(dest="cmd", required=True)
    sp.add_parser("check").set_defaults(f=cmd_check)
    r = sp.add_parser("run"); r.add_argument("--bpm", type=float, required=True); r.add_argument("--source", required=True)
    r.add_argument("--nom", required=True); r.add_argument("--imposer", action="store_true", help="réimposer le tempo si un pair le change")
    r.add_argument("--faux", action="store_true", help="fausse horloge Link locale (test sans Carabiner)")
    r.set_defaults(f=cmd_run)
    an = sp.add_parser("analyse"); an.add_argument("dossier"); an.add_argument("--basses", action="store_true", help="n'écouter que les basses (kick)")
    an.set_defaults(f=cmd_analyse)
    args = p.parse_args(); args.f(args)


if __name__ == "__main__":
    main()
