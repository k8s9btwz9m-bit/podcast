"""Lavori sull'audio con ffmpeg: taglio dei silenzi e unione delle clip.

L'audio passa per un file grezzo (PCM): cosi' si sa al campione dove cade ogni
taglio e dove comincia ogni capitolo."""
import json
import os
import re
import shutil
import subprocess
import tempfile

SOGLIA_DB = -40      # sotto questo livello e' silenzio (dopo il volume uniforme)
PAUSA_MIN_S = 1.0    # solo le pause piu' lunghe di cosi' si accorciano
MARGINE_S = 0.2      # quanto silenzio resta a ogni lato del taglio
BLOCCO = 1 << 16


def _lancia(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
    if r.returncode != 0:
        raise RuntimeError(f"ffmpeg: {(r.stderr or '').strip()[-300:]}")
    return r


def _info(percorso):
    """Formato dell'audio e capitoli: (frequenza, canali, [(inizio, fine, titolo)])."""
    r = _lancia(["ffprobe", "-v", "error", "-select_streams", "a:0",
                 "-show_entries", "stream=sample_rate,channels", "-show_chapters",
                 "-of", "json", percorso])
    d = json.loads(r.stdout)
    s = d["streams"][0]
    capitoli = [(float(c["start_time"]), float(c["end_time"]),
                 c.get("tags", {}).get("title", "")) for c in d.get("chapters", [])]
    return int(s["sample_rate"]), min(int(s["channels"]), 2), capitoli


def _silenzi(percorso):
    r = _lancia(["ffmpeg", "-hide_banner", "-nostats", "-i", percorso, "-map", "0:a:0",
                 "-af", f"silencedetect=noise={SOGLIA_DB}dB:d={PAUSA_MIN_S}",
                 "-f", "null", "-"])
    trovati, inizio = [], None
    for chiave, valore in re.findall(r"silence_(start|end): (-?[\d.]+)", r.stderr):
        if chiave == "start":
            inizio = max(0.0, float(valore))
        elif inizio is not None:
            trovati.append((inizio, float(valore)))
            inizio = None
    return trovati


def rimappa(t, tagli):
    """Dove finisce l'istante `t` dopo aver tolto gli intervalli `tagli`."""
    return t - sum(min(t, b) - a for a, b in tagli if a < t)


def _decodifica(percorso, uscita, frequenza, canali, tagli=()):
    """Accoda a `uscita` il PCM del file, saltando i tagli. Restituisce i byte scritti."""
    passo = 2 * canali
    salti = [(int(a * frequenza) * passo, int(b * frequenza) * passo) for a, b in tagli]
    p = subprocess.Popen(
        ["ffmpeg", "-v", "error", "-i", percorso, "-map", "0:a:0", "-f", "s16le",
         "-ac", str(canali), "-ar", str(frequenza), "pipe:1"],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    posizione, scritti, i = 0, 0, 0
    try:
        while True:
            blocco = p.stdout.read(BLOCCO)
            if not blocco:
                break
            fine, qui = posizione + len(blocco), posizione
            while i < len(salti) and salti[i][0] < fine:
                a, b = salti[i]
                if a > qui:
                    scritti += uscita.write(blocco[qui - posizione:a - posizione])
                qui = max(qui, min(b, fine))
                if b > fine:
                    break
                i += 1
            scritti += uscita.write(blocco[qui - posizione:])
            posizione = fine
    finally:
        p.stdout.close()
        if p.wait() != 0:
            raise RuntimeError(f"ffmpeg non legge {os.path.basename(percorso)}")
    return scritti


def _protetto(testo):
    return re.sub(r"([=;#\\\n])", r"\\\1", testo or "")


def _scrivi_capitoli(percorso, capitoli, titolo=None):
    with open(percorso, "w", encoding="utf-8") as f:
        f.write(";FFMETADATA1\n")
        if titolo:
            f.write(f"title={_protetto(titolo)}\n")
        for a, b, t in capitoli:
            f.write(f"[CHAPTER]\nTIMEBASE=1/1000\nSTART={round(a * 1000)}\n"
                    f"END={round(b * 1000)}\ntitle={_protetto(t)}\n")


def _codifica(pcm, destinazione, frequenza, canali, qualita, meta, originale=None):
    """PCM -> mp3 con i capitoli di `meta`; tag e copertina da `originale`."""
    cmd = ["ffmpeg", "-y", "-v", "error", "-f", "s16le", "-ar", str(frequenza),
           "-ac", str(canali), "-i", pcm]
    if originale:
        cmd += ["-i", originale, "-f", "ffmetadata", "-i", meta,
                "-map", "0:a", "-map", "1:v?", "-c:v", "copy",
                "-map_metadata", "1", "-map_chapters", "2"]
    else:
        cmd += ["-f", "ffmetadata", "-i", meta, "-map", "0:a",
                "-map_metadata", "1", "-map_chapters", "1"]
    _lancia(cmd + ["-c:a", "libmp3lame", "-q:a", str(qualita),
                   "-id3v2_version", "3", destinazione])


def taglia_silenzi(percorso, cfg):
    """Accorcia sul posto le pause lunghe; i capitoli seguono i tagli.

    Restituisce i secondi tolti (0: il file non e' stato toccato). Solleva se
    qualcosa va storto, e anche allora il file resta com'era."""
    frequenza, canali, capitoli = _info(percorso)
    tagli = [(a + MARGINE_S, b - MARGINE_S) for a, b in _silenzi(percorso)]
    tolti = sum(b - a for a, b in tagli)
    if tolti < 1:
        return 0
    nuovi = [(rimappa(a, tagli), rimappa(b, tagli), t) for a, b, t in capitoli]
    with tempfile.TemporaryDirectory() as d:
        pcm, meta, fatto = (os.path.join(d, n) for n in ("a.pcm", "meta.txt", "a.mp3"))
        with open(pcm, "wb") as f:
            _decodifica(percorso, f, frequenza, canali, tagli)
        _scrivi_capitoli(meta, [c for c in nuovi if c[1] - c[0] > 0.05])
        _codifica(pcm, fatto, frequenza, canali, cfg.get("audio_quality", "7"), meta,
                  originale=percorso)
        shutil.move(fatto, percorso)
    return tolti


def unisci_clip(clip, destinazione, cfg, titolo):
    """Mette in fila le clip, ognuna un capitolo. `clip`: [(percorso, nome)].

    Restituisce gli istanti d'inizio dei capitoli, in secondi."""
    frequenza, canali = 44100, 1 if cfg.get("mono", False) else 2
    capitoli, byte = [], 0
    al_secondo = 2 * canali * frequenza
    with tempfile.TemporaryDirectory() as d:
        pcm, meta, fatto = (os.path.join(d, n) for n in ("a.pcm", "meta.txt", "a.mp3"))
        with open(pcm, "wb") as f:
            for percorso, nome in clip:
                inizio = byte / al_secondo
                byte += _decodifica(percorso, f, frequenza, canali)
                capitoli.append((inizio, byte / al_secondo, nome))
        _scrivi_capitoli(meta, capitoli, titolo)
        _codifica(pcm, fatto, frequenza, canali, cfg.get("audio_quality", "7"), meta)
        os.makedirs(os.path.dirname(destinazione), exist_ok=True)
        shutil.move(fatto, destinazione)
    return [c[0] for c in capitoli]
