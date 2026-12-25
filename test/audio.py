"""Audio finto ma vero (ffmpeg): toni e silenzi, con capitoli, per le prove."""
import json
import os
import subprocess
import tempfile


def crea_mp3(percorso, pezzi, capitoli=(), titolo="Prova"):
    """`pezzi`: lista di (secondi, suona). `capitoli`: (inizio, fine, titolo)."""
    os.makedirs(os.path.dirname(percorso), exist_ok=True)
    ingressi, catena = [], []
    for n, (s, suona) in enumerate(pezzi):
        sorgente = (f"sine=frequency=440:sample_rate=44100:duration={s}" if suona
                    else f"anullsrc=r=44100:cl=mono:d={s}")
        ingressi += ["-f", "lavfi", "-t", str(s), "-i", sorgente]
        catena.append(f"[{n}:a]")
    with tempfile.TemporaryDirectory() as d:
        meta = os.path.join(d, "meta.txt")
        with open(meta, "w", encoding="utf-8") as f:
            f.write(f";FFMETADATA1\ntitle={titolo}\n")
            for a, b, t in capitoli:
                f.write(f"[CHAPTER]\nTIMEBASE=1/1000\nSTART={int(a * 1000)}\n"
                        f"END={int(b * 1000)}\ntitle={t}\n")
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", *ingressi, "-f", "ffmetadata", "-i", meta,
             "-filter_complex", "".join(catena) + f"concat=n={len(pezzi)}:v=0:a=1[a]",
             "-map", "[a]", "-map_metadata", str(len(pezzi)),
             "-map_chapters", str(len(pezzi)), "-ac", "1", "-q:a", "7", percorso],
            check=True)
    return percorso


def sonda(percorso):
    """(durata in secondi, [(inizio, fine, titolo)], tag)."""
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-show_format", "-show_chapters", "-of", "json",
         percorso], capture_output=True, text=True, check=True)
    d = json.loads(r.stdout)
    capitoli = [(float(c["start_time"]), float(c["end_time"]),
                 c.get("tags", {}).get("title", "")) for c in d.get("chapters", [])]
    return float(d["format"]["duration"]), capitoli, d["format"].get("tags", {})
