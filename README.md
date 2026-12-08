# B2BoIP · Back to Back over IP

Two DJs playing back to back from two different homes, each one with their own DJ software, their own music files and their own controller.

**Status: research stage. There is nothing you can play with yet.** What exists today is a small clock service, a few measurement tools and their results. No release date, no promise.

## The idea

1. A server holds the reference clock.
2. On each DJ's computer, a small agent turns that clock into a local Ableton Link session. The DJ software follows it, so both DJs are on the same tempo and the same bar.
3. Each DJ's audio is sent with timestamps. You hear your partner exactly one bar late, on the beat (the principle used by NINJAM). Your own actions have no added delay.
4. The server aligns the two signals and mixes them, ready to be streamed.

## What exists

| Part | State |
|---|---|
| Clock server and client (`b2boip/`) | written, not yet tested between two homes |
| Does rekordbox follow an external Link clock? (`test-d/`) | measured, yes |
| Can automatic beat grids be trusted? (`test-a/`) | measured, not on their own |
| Local agent, audio transport, server mix | not written |

Numbers and open questions are in [FINDINGS.md](FINDINGS.md). Code comments and result files are in French.

## Try the clock

Python 3, standard library only. The server runs on Linux, the client on Linux, Windows or macOS.

```bash
python3 b2boip/serveur/horloge_serveur.py --adresse 0.0.0.0 --port 47100
```

```bash
python3 b2boip/client/horloge_client.py --serveur SERVER_ADDRESS --duree 60 --nom me
```

The protocol has no authentication. Keep the server on a private network or a VPN.

## Run the measurements

`test-a/` needs numpy. `generer_pistes.py` builds the synthetic test tracks used by the other scripts.

`test-d/` needs Linux, numpy, matplotlib, `parecord`, and [Carabiner](https://github.com/Deep-Symmetry/carabiner) (not included) placed in `test-d/carabiner/`.

## Help wanted

- **DJs who play back to back:** is hearing your partner one bar late something you could work with? This is the biggest unknown, and only you can answer it.
- **People who know rekordbox, Serato or Ableton Link from the inside.**

Open an issue.

## Licence

[PolyForm Noncommercial 1.0.0](LICENSE.md). You can use, study, change and share this for noncommercial purposes. Selling it or using it commercially is not allowed, with one exception added for DJs: **you may play your own sets with it, paid ones included** (see the end of the licence). This means the code is public, but it is not "open source" in the strict sense.
