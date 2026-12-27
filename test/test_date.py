"""Un video senza data riceve una data stabile, salvata una volta sola."""
import os
import tempfile
import unittest
from unittest import mock

import yt2podcast
from aiuti import (installa, progetto_finto, leggi_stato, leggi_cfg,
                   scrivi_stato, finto_download_ok, crea_file)


def feed_senza_date(caso, ids):
    elenco = [{"id": i, "title": f"Video {i}", "description": "", "published": ""}
              for i in ids]
    p = mock.patch.object(yt2podcast, "fetch_channel_feed",
                          side_effect=lambda _i: ("A", [dict(v) for v in elenco]))
    p.start()
    caso.addCleanup(p.stop)


class TestDataStabile(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = progetto_finto(t.name)
        installa(self)
        self.cfg = leggi_cfg(self.d)
        finto_download_ok()

    def date_nel_feed(self):
        with open(os.path.join(self.d, "docs", "a.xml"), encoding="utf-8") as f:
            return [r.strip() for r in f if "<pubDate>" in r]

    def test_la_data_si_salva_e_non_cambia(self):
        feed_senza_date(self, ["V1", "V2"])
        yt2podcast.process_channel(self.cfg, self.cfg["channels"][0])
        primo = leggi_stato(self.d, "a")["episodes"]
        self.assertEqual([e["id"] for e in primo], ["V1", "V2"])
        self.assertTrue(all(e["published"] for e in primo))
        date = self.date_nel_feed()
        with mock.patch.object(yt2podcast, "rfc822", wraps=yt2podcast.rfc822):
            yt2podcast.process_channel(self.cfg, self.cfg["channels"][0])
        self.assertEqual(leggi_stato(self.d, "a")["episodes"], primo)
        self.assertEqual(self.date_nel_feed(), date)

    def test_episodio_gia_salvato_senza_data_resta_al_suo_posto(self):
        eps = [{"id": "N", "title": "n", "file": "N.mp3",
                "published": "2026-03-10T10:00:00+00:00"},
               {"id": "S", "title": "s", "file": "S.mp3", "published": ""}]
        for i in ("N", "S"):
            crea_file(self.d, f"docs/audio/a/{i}.mp3")
        scrivi_stato(self.d, "a", {"episodes": eps})
        feed_senza_date(self, ["N", "S"])
        yt2podcast.process_channel(self.cfg, self.cfg["channels"][0])
        st = leggi_stato(self.d, "a")["episodes"]
        self.assertEqual([e["id"] for e in st], ["N", "S"])
        self.assertEqual(st[1]["published"], "2026-03-10T09:59:59+00:00")

    def test_video_vecchio_senza_data_non_scavalca_i_nuovi(self):
        self.cfg["max_episodes"] = 2
        eps = [{"id": i, "title": i, "file": f"{i}.mp3",
                "published": f"2026-03-{g}T10:00:00+00:00"}
               for i, g in (("A", "10"), ("B", "09"))]
        for i in "AB":
            crea_file(self.d, f"docs/audio/a/{i}.mp3")
        scrivi_stato(self.d, "a", {"episodes": eps})
        feed_senza_date(self, ["NUOVO", "A", "B", "VECCHIO"])
        yt2podcast.process_channel(self.cfg, self.cfg["channels"][0])
        self.assertEqual([e["id"] for e in leggi_stato(self.d, "a")["episodes"]],
                         ["NUOVO", "A"])
