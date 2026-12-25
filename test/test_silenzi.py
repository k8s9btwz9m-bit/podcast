"""Taglio dei silenzi: a scelta per podcast, spento di suo, capitoli giusti."""
import os
import tempfile
import unittest
from unittest import mock

import pannello
import regole
import yt2podcast
from aiuti import progetto_finto, leggi_cfg
from audio import crea_mp3, sonda

# 2 s di suono, 3 di silenzio, 2 di suono, 3 di silenzio, 2 di suono
PEZZI = [(2, True), (3, False), (2, True), (3, False), (2, True)]
CAPITOLI = [(0, 5, "Primo"), (5, 10, "Secondo"), (10, 12, "Terzo = fine; #3")]


class TestTaglio(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = progetto_finto(t.name)
        self.file = crea_mp3(os.path.join(self.d, "p.mp3"), PEZZI, CAPITOLI)

    def test_accorcia_le_pause_e_sposta_i_capitoli(self):
        tolti = yt2podcast.taglia_silenzi(self.file, {"audio_quality": "9"})
        durata, capitoli, tag = sonda(self.file)
        self.assertAlmostEqual(tolti, 5.2, delta=0.3)
        self.assertAlmostEqual(durata, 6.8, delta=0.3)
        self.assertEqual([c[2] for c in capitoli], [c[2] for c in CAPITOLI])
        # 5 s cadeva nella prima pausa (2..5 diventa 2..2,4); 10 s nella seconda
        for (inizio, _f, _t), atteso in zip(capitoli, (0, 2.4, 4.8)):
            self.assertAlmostEqual(inizio, atteso, delta=0.25)
        self.assertEqual(tag.get("title"), "Prova")

    def test_senza_silenzi_non_tocca_il_file(self):
        p = crea_mp3(os.path.join(self.d, "q.mp3"), [(3, True)])
        with open(p, "rb") as f:
            prima = f.read()
        self.assertEqual(yt2podcast.taglia_silenzi(p, {}), 0)
        with open(p, "rb") as f:
            self.assertEqual(f.read(), prima)


class TestScelta(unittest.TestCase):
    def test_spento_di_suo_e_per_podcast(self):
        self.assertFalse(regole.regole_effettive({"taglia_silenzi": True}, {})["silenzi"])
        self.assertTrue(regole.regole_effettive({}, {"taglia_silenzi": True})["silenzi"])
        self.assertIn("taglia_silenzi", pannello.CHIAVI_REGOLE)
        self.assertIn("taglia_silenzi", yt2podcast.CHIAVI_REGOLE)
        self.assertEqual(pannello._regole_valide({"taglia_silenzi": True}),
                         {"taglia_silenzi": True})

    def scarica(self, cfg, regole_show):
        """download_audio con yt-dlp finto che produce un mp3 vero."""
        vero = yt2podcast.subprocess.run

        def falso(cmd, **kw):
            if cmd[0] != "yt-dlp":
                return vero(cmd, **kw)
            crea_mp3(os.path.join(self.dest, "V.mp3"), PEZZI, CAPITOLI)
            return mock.Mock(stdout="12\n", stderr="", returncode=0)

        with mock.patch.object(yt2podcast.subprocess, "run", side_effect=falso):
            return yt2podcast.download_audio("V", self.dest, cfg, regole_show)

    def test_solo_se_acceso(self):
        with tempfile.TemporaryDirectory() as d:
            self.dest = os.path.join(d, "audio")
            spento = regole.regole_effettive({}, {})
            info, _m, _t = self.scarica({}, spento)
            self.assertEqual(info.get("silenzi_s", 0), 0)
            self.assertAlmostEqual(sonda(os.path.join(self.dest, "V.mp3"))[0], 12, delta=0.3)
            os.remove(os.path.join(self.dest, "V.mp3"))
            acceso = regole.regole_effettive({}, {"taglia_silenzi": True})
            info, _m, _t = self.scarica({}, acceso)
            self.assertEqual(info["silenzi_s"], 5)
            # il silenzio tolto non va contato come sponsor
            self.assertEqual(info["tagliati_s"], 0)
            self.assertEqual(info["chapters"], 3)
            self.assertAlmostEqual(sonda(os.path.join(self.dest, "V.mp3"))[0], 6.8, delta=0.3)
