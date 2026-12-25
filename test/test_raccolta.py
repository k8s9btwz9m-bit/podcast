"""Raccolta settimanale: le clip brevi in una puntata, ogni clip un capitolo."""
import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import datetime
from unittest import mock
from xml.etree import ElementTree as ET

import pannello
import yt2podcast
from aiuti import progetto_finto, leggi_cfg, leggi_stato, scrivi_stato
from audio import crea_mp3, sonda

# lunedi' 28 dicembre 2026: la settimana da raccogliere e' 21-27
LUNEDI = datetime(2026, 12, 28, 8, 0).astimezone()


class TestRaccolta(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = progetto_finto(t.name)
        self.cfg = leggi_cfg(self.d)
        eps = []
        for ident, giorno, secondi, durata in (
                ("MERC", "23", 3, 300), ("LUN", "21", 2, 600),
                ("LUNGA", "22", 2, 3000), ("VECCHIA", "15", 2, 300)):
            crea_mp3(os.path.join(self.d, "docs", "audio", "a", ident + ".mp3"),
                     [(secondi, True)])
            eps.append({"id": ident, "title": "T " + ident, "file": ident + ".mp3",
                        "duration": durata,
                        "published": f"2026-12-{giorno}T10:00:00+00:00"})
        scrivi_stato(self.d, "a", {"episodes": eps})

    def cartella(self):
        p = os.path.join(self.d, "docs", "audio", "raccolta-clip")
        return sorted(os.listdir(p)) if os.path.isdir(p) else []

    def test_una_puntata_con_un_capitolo_per_clip(self):
        yt2podcast.crea_raccolta(self.cfg, LUNEDI)
        self.assertEqual(self.cartella(), ["clip-2026-W52.mp3"])
        durata, capitoli, _t = sonda(os.path.join(
            self.d, "docs", "audio", "raccolta-clip", "clip-2026-W52.mp3"))
        self.assertAlmostEqual(durata, 5, delta=0.3)
        self.assertEqual([c[2] for c in capitoli], ["A · T LUN", "A · T MERC"])
        self.assertAlmostEqual(capitoli[1][0], 2, delta=0.15)
        yt2podcast.crea_feed_raccolta(self.cfg)
        item = ET.parse(os.path.join(self.d, "docs", "raccolta-clip.xml")) \
            .getroot().find("channel").find("item")
        self.assertEqual(item.findtext("guid"), "clip-2026-W52")
        self.assertIn("00:00 A · T LUN", item.findtext("description"))

    def test_non_si_rifa_e_ne_resta_una_sola(self):
        yt2podcast.crea_raccolta(self.cfg, LUNEDI)
        with mock.patch.object(yt2podcast, "_unisci_clip") as unisci:
            yt2podcast.crea_raccolta(self.cfg, LUNEDI)
        unisci.assert_not_called()
        st = leggi_stato(self.d, "a")
        st["episodes"][0]["published"] = "2026-12-30T10:00:00+00:00"
        scrivi_stato(self.d, "a", st)
        yt2podcast.crea_raccolta(self.cfg, datetime(2027, 1, 4, 8).astimezone())
        self.assertEqual(self.cartella(), ["clip-2026-W53.mp3"])

    def test_regolabile(self):
        for regole in ({"attiva": False}, {"escludi": ["a"]}):
            self.cfg["raccolta_clip"] = regole
            yt2podcast.crea_raccolta(self.cfg, LUNEDI)
            self.assertEqual(self.cartella(), [])
            if os.path.exists(os.path.join(self.d, "state", "raccolta-clip.json")):
                os.remove(os.path.join(self.d, "state", "raccolta-clip.json"))
        # tetto della puntata: entrano le piu' recenti
        self.cfg["raccolta_clip"] = {"max_minuti_puntata": 8}
        yt2podcast.crea_raccolta(self.cfg, LUNEDI)
        ep = leggi_stato(self.d, "raccolta-clip")["episodes"][0]
        self.assertEqual(ep["chapters"], 1)
        self.assertIn("T MERC", ep["description"])

    def test_sito_pieno_non_la_crea(self):
        with mock.patch.object(yt2podcast, "peso_sito_mb", return_value=900):
            yt2podcast.crea_raccolta(self.cfg, LUNEDI)
        self.assertEqual(self.cartella(), [])

    def test_il_giro_completo_la_prepara(self):
        with mock.patch.object(yt2podcast, "crea_raccolta") as crea, \
                mock.patch.object(yt2podcast, "process_channel",
                                  side_effect=lambda c, ch: yt2podcast._show_da_stato(c, ch)):
            yt2podcast.giro(self.cfg, solo="a")
            yt2podcast.giro(self.cfg, elabora=False)
            crea.assert_not_called()
            yt2podcast.giro(self.cfg)
            crea.assert_called_once()
            crea.side_effect = RuntimeError("ffmpeg")
            r = yt2podcast.giro(self.cfg)
        self.assertEqual(r["esito"], "problemi")
        self.assertIn("raccolta", [e["codice"] for e in r["errori"]])


class TestRaccoltaPannello(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = progetto_finto(t.name)
        self.s = pannello.crea_server(self.d, 0, lanciatore=lambda a: None)
        threading.Thread(target=self.s.serve_forever, daemon=True).start()
        self.addCleanup(self.s.server_close)
        self.addCleanup(self.s.shutdown)

    def post(self, corpo):
        host = f"127.0.0.1:{self.s.server_address[1]}"
        r = urllib.request.Request(
            f"http://{host}/api/raccolta", data=json.dumps(corpo).encode(),
            headers={"Origin": "http://" + host, "X-Podcast": "1",
                     "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(r) as risposta:
                return risposta.status
        except urllib.error.HTTPError as e:
            return e.code

    def test_salva_le_impostazioni(self):
        base = pannello.costruisci_stato(self.d)["feed_speciali"]["raccolta"]
        self.assertEqual((base["attiva"], base["max_minuti_clip"],
                          base["max_minuti_puntata"], base["escludi"]), (True, 15, 60, []))
        nuove = {"attiva": False, "max_minuti_clip": 8, "max_minuti_puntata": 40,
                 "escludi": ["a"]}
        self.assertEqual(self.post(nuove), 200)
        self.assertEqual(leggi_cfg(self.d)["raccolta_clip"], nuove)
        for male in ({"max_minuti_clip": 0}, {"max_minuti_puntata": 500},
                     {"escludi": "a"}, {"escludi": ["../x"]}, {"altro": 1}):
            self.assertEqual(self.post(male), 400, male)
        self.assertEqual(leggi_cfg(self.d)["raccolta_clip"], nuove)
