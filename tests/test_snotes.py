"""Tests of the change measurement (docs/MESURE.md) on synthetic note summaries. Run: py -m unittest discover -s tests"""
import os, subprocess, sys, unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import snotes  # noqa: E402

CFG = snotes.CONFIG_DEFAUT


def traits(n, prefixe="t", empreinte="a", taille=100):
    return {f"{prefixe}{i}": [1, taille, empreinte] for i in range(n)}


def note(*pages, medias=None):
    """pages = (uuid, {uuid_trait: [nombre, octets, empreinte]}) ; résumé au format de snotes.resumer."""
    return {"pages": [[u, {"1": t} if t else {}, 100] for u, t in pages], "medias": medias or {}}


def bilan(av, ap, texte_av=None, texte_ap=None):
    d = snotes.comparer(av, ap, texte_av, texte_ap)
    return d, snotes.niveau(d, CFG)


class Mesure(unittest.TestCase):
    base = note(("p1", traits(600)))

    def test_note_inchangee(self):
        self.assertEqual(bilan(self.base, self.base)[1], "aucun")

    def test_redimensionnement_pur_ignore(self):
        d, niv = bilan(self.base, note(("p1", traits(600, empreinte="b"))))
        self.assertEqual(niv, "aucun")
        self.assertEqual(d["recalcules"], 600)

    def test_redimensionnement_plus_ajout_compte_seulement_les_ajouts(self):
        ap = note(("p1", {**traits(600, empreinte="b"), **traits(3, "n")}))
        d, niv = bilan(self.base, ap)
        self.assertEqual((d["1"]["plus"], d["1"]["moins"]), (3, 0))
        self.assertEqual(niv, "mineur")

    def test_beaucoup_de_traits_important(self):
        ap = note(("p1", {**traits(600), **traits(60, "n")}))
        self.assertEqual(bilan(self.base, ap)[1], "important")

    def test_traits_effaces(self):
        d, niv = bilan(self.base, note(("p1", traits(590))))
        self.assertEqual((d["1"]["moins"], niv), (10, "mineur"))

    def test_page_ecrite_ajoutee_important(self):
        self.assertEqual(bilan(self.base, note(("p1", traits(600)), ("p2", traits(5, "n"))))[1], "important")

    def test_page_vide_ajoutee_mineur(self):
        d, niv = bilan(self.base, note(("p1", traits(600)), ("p2", {})))
        self.assertTrue(d["change"])
        self.assertEqual(niv, "mineur")

    def test_pdf_importe_important(self):
        ap = note(("p1", traits(600)), medias={"cours.pdf": ["e1", 50_000]})
        self.assertEqual(bilan(self.base, ap)[1], "important")

    def test_texte_tape(self):
        self.assertEqual(bilan(self.base, self.base, "", "x" * 150)[1], "important")
        self.assertEqual(bilan(self.base, self.base, "abc", "abcd")[1], "mineur")


class Affichage(unittest.TestCase):
    def test_barre(self):
        for frac, pleins in ((-1, 0), (0, 0), (0.5, 4), (1, 8), (2, 8)):
            self.assertEqual(snotes.barre(frac).count("█"), pleins)

    def test_formats(self):
        self.assertEqual(snotes.nb(1234567), "1 234 567")
        self.assertEqual(snotes.pl(2, "page"), "2 pages")
        self.assertEqual(snotes.pct(0.01), "< 0,1 %")

    def test_cli_version(self):
        r = subprocess.run([sys.executable, snotes.__file__, "--version"], capture_output=True, text=True)
        self.assertEqual(r.stdout.strip(), "snotes " + snotes.VERSION)


if __name__ == "__main__":
    unittest.main()
