# Findings so far

## Automatic beat grids (test A)

Mixxx 2.5.6, default analyser, four clean synthetic tracks, so the easiest possible case.

| Track | Real tempo, tempo found | Grid offset |
|---|---|---|
| click | 120, 120 | 11.7 ms |
| swung riddim | 150, 150 | 4.3 ms |
| drum and bass | 174, **87** | 1.5 ms, but landing on beats 2 and 4 |
| dubstep | 140, **93.33** | unusable, up to 209 ms |

A grid alone is not enough: the offset can already use the whole 5 to 10 ms budget, and the tempo can be wrong.

If a shared clock gets within 40 ms, listening to where the hits really land recovers the remaining offset to well under 1 ms **on synthetic audio**, given at least 8 seconds of listening. With 4 second blocks, 1 to 3 % of estimates failed in noisy conditions. Not tested this way on real music.

## rekordbox following an external Link clock (test D)

A Linux machine published the Link clock with Carabiner. rekordbox on a Mac followed it, and its audio was recorded back on the Linux machine.

- When a track's rhythm pattern was stable, its kicks moved by only 0.05 to 0.25 ms against the clock.
- Over Wi-Fi, the Link session dropped after about 4 minutes, twice. Wired, it held for 34 minutes with no drop.
- On the firewall, opening UDP 20808 is not enough. Link also uses random UDP ports to measure time, so we had to allow all UDP from the DJ machine.
- On dense bass music we saw stable plateaus separated by steps of 2 to 15 ms. We do not know yet whether it is the music fooling the measurement or rekordbox adjusting itself.

## Open questions

1. Where do the 2 to 15 ms steps come from?
2. Does the "1" of the bar land in the right place from one track to the next?
3. Is a partner one bar late playable for DJs who really play back to back?
4. Can Link be switched on in rekordbox from the outside?
