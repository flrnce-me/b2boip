#!/usr/bin/env python3
"""B2BoIP - service horloge (le serveur est le maître du temps).

Répond à « quelle heure est-il ? » en UDP, avec l'heure du serveur à la nanoseconde.
Le client en déduit son décalage d'horloge et le retard réseau (méthode NTP à 4 instants).

Protocole (petit-boutiste, struct) :
  requête : b"B2B1" | seq u32 | t1 u64 (heure client à l'envoi)
            | rtt_ns i64 | decalage_ns i64   (dernière mesure du client, 0 si inconnue ; pour le journal)
  réponse : b"B2B1" | seq u32 | t1 u64 (renvoyé tel quel) | t2 u64 (réception serveur) | t3 u64 (envoi serveur)

Heure serveur = CLOCK_REALTIME (synchronisée NTP, stable d'un redémarrage à l'autre).
Journal : un CSV par jour dans --journaux (heure serveur, adresse, seq, rtt, décalage), gardé 14 jours.
Bibliothèque standard uniquement.
"""
import argparse, os, socket, struct, sys, time
from pathlib import Path

MAGIE = b"B2B1"
REQ = struct.Struct("<4sIQqq")
REP = struct.Struct("<4sIQQQ")
IP_FREEBIND = 15            # Linux : permet de se lier à une adresse de VPN avant qu'elle existe
MAX_PAR_SECONDE = 50        # par adresse ; au-delà, on ignore (protection basique)
GARDER_JOURS = 14


def maintenant():
    return time.clock_gettime_ns(time.CLOCK_REALTIME)


class Journal:
    def __init__(self, dossier):
        self.dossier = Path(dossier) if dossier else None
        self.jour, self.f = None, None
        if self.dossier:
            self.dossier.mkdir(parents=True, exist_ok=True)
            self.purger()

    def purger(self):
        limite = time.time() - GARDER_JOURS * 86400
        for p in self.dossier.glob("horloge-*.csv"):
            if p.stat().st_mtime < limite:
                p.unlink()

    def ecrire(self, t, adresse, seq, rtt, dec):
        if not self.dossier:
            return
        jour = time.strftime("%Y%m%d", time.gmtime(t / 1e9))
        if jour != self.jour:
            if self.f:
                self.f.close()
            p = self.dossier / f"horloge-{jour}.csv"
            neuf = not p.exists()
            self.f = open(p, "a", buffering=1)
            if neuf:
                self.f.write("heure_serveur_ns,adresse,seq,rtt_ns,decalage_ns\n")
            self.jour = jour
            self.purger()
        self.f.write(f"{t},{adresse},{seq},{rtt},{dec}\n")


def main():
    p = argparse.ArgumentParser(description="Service horloge B2BoIP")
    p.add_argument("--adresse", default="127.0.0.1")
    p.add_argument("--port", type=int, default=47100)
    p.add_argument("--journaux", default="", help="dossier des journaux CSV (vide = pas de journal)")
    a = p.parse_args()

    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_IP, IP_FREEBIND, 1)
    s.bind((a.adresse, a.port))
    journal = Journal(a.journaux)
    compteur = {}            # adresse -> (seconde, nombre)
    print(f"horloge B2BoIP à l'écoute sur {a.adresse}:{a.port}", flush=True)

    while True:
        donnees, (ip, port) = s.recvfrom(64)
        t2 = maintenant()
        if len(donnees) != REQ.size:
            continue
        magie, seq, t1, rtt, dec = REQ.unpack(donnees)
        if magie != MAGIE:
            continue
        seconde = t2 // 1_000_000_000
        sec, n = compteur.get(ip, (seconde, 0))
        n = n + 1 if sec == seconde else 1
        compteur[ip] = (seconde, n)
        if n > MAX_PAR_SECONDE:
            continue
        if len(compteur) > 1000:
            compteur.clear()
        s.sendto(REP.pack(MAGIE, seq, t1, t2, maintenant()), (ip, port))
        journal.ecrire(t2, ip, seq, rtt, dec)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(0)
