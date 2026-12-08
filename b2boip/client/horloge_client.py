#!/usr/bin/env python3
"""B2BoIP - client horloge (Test B1).

Demande l'heure au serveur plusieurs fois par seconde, en déduit :
  - le retard aller-retour (rtt),
  - le décalage entre l'horloge locale (compteur haute précision de ce PC) et l'heure serveur.
Affiche un résumé toutes les 10 s et écrit chaque mesure dans un CSV.

Usage : python3 horloge_client.py --serveur <adresse> --duree 3600 --nom moi
Fonctionne sous Linux, Windows et macOS. Bibliothèque standard uniquement.
"""
import argparse, csv, socket, statistics, struct, sys, time
from pathlib import Path

MAGIE = b"B2B1"
REQ = struct.Struct("<4sIQqq")
REP = struct.Struct("<4sIQQQ")


def horloge():
    return time.perf_counter_ns()      # haute précision, monotone, sur tous les systèmes


def main():
    p = argparse.ArgumentParser(description="Client horloge B2BoIP (Test B1)")
    p.add_argument("--serveur", required=True, help="adresse du service horloge")
    p.add_argument("--port", type=int, default=47100)
    p.add_argument("--duree", type=float, default=60, help="secondes")
    p.add_argument("--frequence", type=float, default=10, help="mesures par seconde (max 50)")
    p.add_argument("--nom", default="client", help="nom du fichier de résultats")
    a = p.parse_args()

    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(1.0)
    sortie = Path(f"horloge-{a.nom}-{time.strftime('%Y%m%d-%H%M%S')}.csv")
    f = open(sortie, "w", newline="")
    w = csv.writer(f)
    w.writerow(["heure_locale_ns", "seq", "rtt_ns", "decalage_ns", "aller_ns", "retour_ns"])

    pas = 1.0 / min(a.frequence, 50)
    fin = time.monotonic() + a.duree
    seq, perdus, dernier_rtt, dernier_dec = 0, 0, 0, 0
    fenetre, reference = [], None
    prochain_resume = time.monotonic() + 10
    print(f"mesure vers {a.serveur}:{a.port} pendant {a.duree:.0f} s → {sortie}", flush=True)

    while time.monotonic() < fin:
        seq += 1
        t1 = horloge()
        s.sendto(REQ.pack(MAGIE, seq, t1, dernier_rtt, dernier_dec), (a.serveur, a.port))
        try:
            while True:
                donnees = s.recv(64)
                t4 = horloge()
                if len(donnees) == REP.size:
                    m, rseq, rt1, t2, t3 = REP.unpack(donnees)
                    if m == MAGIE and rseq == seq and rt1 == t1:
                        break
        except socket.timeout:
            perdus += 1
            continue
        rtt = (t4 - t1) - (t3 - t2)
        dec = ((t2 - t1) + (t3 - t4)) // 2        # heure serveur ≈ heure locale + dec
        dernier_rtt, dernier_dec = rtt, dec
        w.writerow([t1, seq, rtt, dec, t2 - t1, t4 - t3])
        fenetre.append((rtt, dec))

        if time.monotonic() >= prochain_resume and fenetre:
            rtts = [r for r, _ in fenetre]
            # le décalage le plus fiable est celui des allers-retours les plus rapides
            meilleurs = sorted(fenetre)[: max(1, len(fenetre) // 4)]
            decs = [d for _, d in meilleurs]
            med = statistics.median(decs)
            reference = med if reference is None else reference
            print(f"rtt min/méd/max {min(rtts)/1e6:6.2f} / {statistics.median(rtts)/1e6:6.2f} / {max(rtts)/1e6:6.2f} ms"
                  f" | décalage : variation depuis le début {(med - reference)/1e6:+.3f} ms"
                  f" ± {(max(decs)-min(decs))/2e6:.3f} | perdus {perdus}", flush=True)
            fenetre, prochain_resume = [], time.monotonic() + 10
        time.sleep(max(0.0, pas - (horloge() - t1) / 1e9))

    f.close()
    print(f"terminé : {seq} requêtes, {perdus} perdues, résultats dans {sortie}")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(0)
