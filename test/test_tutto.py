"""Feed unico "Tutto Nazgûl": tutti i podcast, per data, senza copiare l'audio."""
import os
import tempfile
import unittest
from xml.etree import ElementTree as ET

import pannello
import yt2podcast
from aiuti import (SITE, installa, progetto_finto, leggi_cfg, scrivi_stato,
                   finto_download_ok, finto_elenco_playlist, canale_playlist_nuovo,
                   crea_file)


def ep(i, giorno):
    return {"id": i, "title": f"T {i}", "file": f"{i}.mp3", "duration": 600,
            "published": f"2026-01-{giorno:02d}T10:00:00+00:00"}


class TestTutto(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = progetto_finto(t.name)
        installa(self)
        canale_playlist_nuovo(self.d)
        self.cfg = leggi_cfg(self.d)
        for slug, eps in (("a", [ep("A1", 20), ep("A2", 10)]), ("pl", [ep("P1", 15)])):
            for e in eps:
                crea_file(self.d, f"docs/audio/{slug}/{e['file']}")
            scrivi_stato(self.d, slug, {"episodes": eps})

    def voci(self):
        radice = ET.parse(os.path.join(self.d, "docs", "tutto-nazgul.xml")).getroot()
        return radice.find("channel").findall("item")

    def audio_presenti(self):
        return sorted(os.path.relpath(os.path.join(r, n), self.d)
                      for r, _d, nomi in os.walk(os.path.join(self.d, "docs", "audio"))
                      for n in nomi)

    def test_tutti_in_ordine_di_data_senza_copie(self):
        prima = self.audio_presenti()
        yt2podcast.giro(self.cfg, elabora=False)
        self.assertEqual([v.findtext("title") for v in self.voci()],
                         ["A · T A1", "Playlist pl · T P1", "A · T A2"])
        self.assertEqual([v.find("enclosure").get("url") for v in self.voci()],
                         [f"{SITE}/audio/a/A1.mp3", f"{SITE}/audio/pl/P1.mp3",
                          f"{SITE}/audio/a/A2.mp3"])
        self.assertEqual(self.audio_presenti(), prima)
        with open(os.path.join(self.d, "docs", "index.html"), encoding="utf-8") as f:
            self.assertIn(f"{SITE}/tutto-nazgul.xml", f.read())

    def test_i_nomi_dei_feed_speciali_sono_riservati(self):
        for titolo, atteso in (("Tutto Nazgul", "tutto-nazgul-2"),
                               ("Raccolta clip", "raccolta-clip-2")):
            self.assertEqual(yt2podcast._slug_libero(self.cfg, titolo), atteso)

    def test_il_pannello_lo_elenca(self):
        yt2podcast.giro(self.cfg, elabora=False)
        t = pannello.costruisci_stato(self.d)["feed_speciali"]["tutto"]
        self.assertEqual((t["feed_url"], t["episodi"]), (f"{SITE}/tutto-nazgul.xml", 3))
