"""Tests of the backups themselves, on a synthetic Samsung Notes folder. Run: py -m unittest discover -s tests"""
import contextlib, glob, hashlib, io, json, os, shutil, sqlite3, struct, subprocess, sys, tempfile, unittest, uuid, zipfile
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import snotes  # noqa: E402

RACINE = "uncategorized:///"
T0 = 1_780_000_000_000


def ident(nom):
    return str(uuid.uuid5(uuid.NAMESPACE_DNS, nom))


def page(nom, traits, genre=1):
    b = struct.pack("<I", 8) + bytes(4) + struct.pack("<HH", 1, 0) + struct.pack("<I", 14) + bytes(10)
    b += struct.pack("<I", traits)
    for i in range(traits):
        contenu = bytes(10) + b"$\0" + ident(f"{nom}-{i}").encode() + b"x" * 60
        b += struct.pack("<BHI", genre, 0, len(contenu) + 32) + contenu + bytes(32)
    return b + bytes(32 + 58)


def media_info(medias):
    b = struct.pack("<IH", 5500, len(medias))
    for i, (nom, data) in enumerate(medias.items()):
        e = struct.pack("<IH", i, len(nom)) + nom.encode("utf-16le") + hashlib.sha256(data).hexdigest().encode()
        b += struct.pack("<I", len(e)) + e
    return b + b"EOFX"


class Sauvegarde(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="test_snotes_")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.app, self.dest, self.home = (os.path.join(self.tmp, x) for x in ("app", "dest", "home"))
        os.makedirs(os.path.join(self.tmp, "temp"))
        for p in (mock.patch.dict(os.environ, {"SNOTES_HOME": self.home}),
                  mock.patch.object(tempfile, "tempdir", os.path.join(self.tmp, "temp")),
                  mock.patch.object(snotes.time, "sleep"),
                  mock.patch.object(snotes, "interactif", return_value=False)):
            p.start()
            self.addCleanup(p.stop)
        self.dossiers, self.notes = {}, {}

    # --- faux Samsung Notes
    def note(self, uid, titre, traits=5, dossier=None, ms=T0, genre=1, medias=None):
        self.notes[uid] = (titre, dossier or RACINE, ms)
        d = os.path.join(self.app, "wdoc", uid)
        shutil.rmtree(d, ignore_errors=True)
        os.makedirs(os.path.join(d, "media"))
        tag = struct.pack("<I", 5500) + snotes.SIG
        fichiers = {"end_tag.bin": struct.pack("<H", len(tag)) + tag, "note.note": b"note",
                    "pageIdInfo.dat": bytes(32) + struct.pack("<HH", 1, 36) + ident(uid).encode("utf-16le") + bytes(32),
                    ident(uid) + ".page": page(uid, traits, genre)}
        if medias:
            fichiers["media/mediaInfo.dat"] = media_info(medias)
        for nom, data in fichiers.items():
            with open(os.path.join(d, nom), "wb") as f:
                f.write(data)

    def renommer(self, uid, titre):
        self.notes[uid] = (titre, *self.notes[uid][1:])

    def snotes(self, *args, dest=True):
        base = os.path.join(self.app, "Storage.sqlite")
        os.makedirs(self.app, exist_ok=True)
        if os.path.exists(base):
            os.remove(base)
        with contextlib.closing(sqlite3.connect(base)) as con:
            con.execute("CREATE TABLE CategoryTreeDB(UUID, ParentUUID, DisplayName)")
            con.execute("CREATE TABLE NoteDB(UUID, Title, CategoryUUID, DeletedStatus, LastModifiedAt, StrippedContent)")
            con.executemany("INSERT INTO CategoryTreeDB VALUES(?,?,?)",
                            [(RACINE, None, "Dossiers")] + [(c, RACINE, n) for c, n in self.dossiers.items()])
            con.executemany("INSERT INTO NoteDB VALUES(?,?,?,0,?,'')",
                            [(u, t, d, ms) for u, (t, d, ms) in self.notes.items()])
            con.commit()
        self.sortie = io.StringIO()
        with contextlib.redirect_stdout(self.sortie):
            return snotes.main(["--localstate", self.app, *(["--dest", self.dest] if dest else []), *args])

    def config(self, **cfg):
        os.makedirs(self.home, exist_ok=True)
        with open(os.path.join(self.home, "config.json"), "w", encoding="utf-8") as f:
            json.dump(cfg, f)

    def traits(self, rel):
        """Nombre de traits de chaque version sauvegardée de la note rangée dans rel, de la plus vieille à la plus récente."""
        d = os.path.join(self.dest, *rel.split("/"))
        return [sum(len(o.get("1", {})) for _, o, _ in snotes.resumer_sdocx(os.path.join(d, v))["pages"])
                for v in snotes.lister_versions(d)]

    # --- cas courants
    def test_cycle_et_archive_valide(self):
        self.note("a", "Été : idées", 5)
        self.assertEqual(self.snotes("sauver"), 0)
        fichier, = glob.glob(os.path.join(self.dest, "*", "*.sdocx"))
        with open(fichier, "rb") as f:
            self.assertTrue(f.read().endswith(snotes.SIG))
        with zipfile.ZipFile(fichier) as z:
            self.assertIsNone(z.testzip())
        self.snotes("sauver")
        self.assertEqual(self.traits("Été - idées"), [5])          # inchangée : pas de nouvelle version
        self.note("a", "Été : idées", 9, ms=T0 + 3_600_000)
        self.snotes("sauver")
        self.assertEqual(self.traits("Été - idées"), [5, 9])

    def test_type_objet_inconnu_est_un_changement(self):
        self.note("a", "A", 5)
        self.snotes("sauver")
        self.note("a", "A", 5, genre=9)
        self.snotes("sauver")
        self.assertEqual(len(self.traits("A")), 2)

    # --- rangement : les versions d'une note ne se mélangent jamais avec celles d'une autre
    def test_note_homonyme_d_un_dossier(self):
        self.dossiers["m"] = "Maths"
        self.note("a", "Maths", 3)
        self.note("b", "Chap1", 7, "m")
        self.snotes("sauver")
        self.renommer("a", "Algèbre")
        self.snotes("sauver")
        self.assertEqual((self.traits("Algèbre"), self.traits("Maths/Chap1")), ([3], [7]))
        self.renommer("a", "Maths")
        self.snotes("sauver")
        del self.notes["a"]
        self.snotes("sauver")
        self.assertEqual((self.traits(snotes.SUPPRIMEES + "/Maths"), self.traits("Maths/Chap1")), ([3], [7]))

    def test_note_supprimee_puis_recreee(self):
        self.config(garder_versions=1)
        self.note("a", "A", 3)
        self.snotes("sauver")
        del self.notes["a"]
        self.note("b", "A", 7)
        self.snotes("sauver", "A")
        self.assertEqual((self.traits("A"), self.traits(snotes.SUPPRIMEES + "/A")), ([7], [3]))

    def test_echange_de_noms(self):
        self.config(garder_versions=1)
        self.note("a", "A", 3)
        self.note("b", "B", 7)
        self.snotes("sauver")
        self.renommer("a", "B")
        self.note("b", "A", 8, ms=T0 + 3_600_000)
        self.snotes("sauver", "A")                                  # même avec un filtre
        self.assertEqual((self.traits("A"), self.traits("B")), ([8], [3]))
        self.assertFalse(os.path.exists(os.path.join(self.dest, snotes.EN_ATTENTE)))

    def test_changement_de_casse(self):
        self.note("a", "chimie", 3)
        self.snotes("sauver")
        avant = snotes.lister_versions(os.path.join(self.dest, "chimie"))
        self.renommer("a", "Chimie")
        self.snotes("sauver")
        self.assertIn("Chimie", os.listdir(self.dest))
        self.assertEqual(snotes.lister_versions(os.path.join(self.dest, "Chimie")), avant)

    def test_deplacement_interrompu(self):
        self.note("a", "A", 3)
        self.note("b", "B", 7)
        self.snotes("sauver")
        self.renommer("a", "B")
        self.renommer("b", "A")
        for etape in range(1, 5):
            vrai, appels = snotes.deplacer_versions, []

            def coupe(src, dst):
                appels.append(1)
                if len(appels) == etape:
                    raise KeyboardInterrupt
                vrai(src, dst)
            with self.subTest(etape=etape), mock.patch.object(snotes, "deplacer_versions", coupe):
                self.assertEqual(self.snotes("sauver"), 130)
        self.snotes("sauver")
        self.assertEqual((self.traits("A"), self.traits("B")), ([7], [3]))

    # --- « --garder » n'efface jamais la version qui vient d'être écrite
    def test_horloge_qui_recule(self):
        self.config(garder_versions=1)
        for n, ms in ((3, T0), (4, T0 - 86_400_000), (5, T0 - 86_400_000), (6, T0)):
            self.note("a", "A", n, ms=ms)
            self.snotes("sauver")
            self.assertEqual(self.traits("A"), [n])

    # --- pannes : ne rien faire vaut mieux que se tromper, et l'échec se voit
    def test_app_videe(self):
        self.note("a", "A", 3)
        self.snotes("sauver")
        self.notes.clear()
        with self.assertRaises(SystemExit):
            self.snotes("sauver")
        self.assertEqual(self.traits("A"), [3])

    def test_fichiers_de_suivi_illisibles(self):
        self.note("a", "A", 3)
        self.snotes("sauver")
        for chemin in (os.path.join(self.dest, snotes.MANIFESTE), os.path.join(self.home, "config.json")):
            with self.subTest(chemin):
                with open(chemin, "w") as f:
                    f.write('{"tronqu')
                with self.assertRaises(SystemExit):
                    self.snotes("sauver")
                with open(chemin) as f:
                    self.assertEqual(f.read(), '{"tronqu')
                os.remove(chemin)

    def test_config_avec_bom(self):
        os.makedirs(self.home)
        with open(os.path.join(self.home, "config.json"), "w", encoding="utf-8-sig") as f:
            json.dump({"garder_versions": 4}, f)
        self.assertEqual(snotes.charger_config()["garder_versions"], 4)

    def test_dossier_suivi_introuvable(self):
        self.dossiers["c"] = "Cours"
        self.note("a", "A", 3, "c")
        self.config(dossiers=["cours"])
        self.assertEqual(self.snotes("sauver"), 0)
        self.assertEqual(self.traits("Cours/A"), [3])
        self.dossiers["c"] = "Cours 2025"
        self.assertEqual(self.snotes("sauver"), 1)
        self.snotes("etat")
        self.assertIn("introuvable", self.sortie.getvalue())
        self.assertNotIn("Tout est à jour", self.sortie.getvalue())

    def test_derniere_version_abimee(self):
        self.note("a", "A", 3)
        self.snotes("sauver")
        fichier, = glob.glob(os.path.join(self.dest, "A", "*.sdocx"))
        with open(fichier, "rb") as f:
            intact = f.read()
        debut = intact.index(b".page") + 5                          # données compressées de la première page
        for i, abime in enumerate((b"", intact[:debut] + b"\xff" * 40 + intact[debut + 40:])):
            with self.subTest(i):
                for vieux in glob.glob(os.path.join(self.dest, "A", "*")):
                    os.remove(vieux)
                with open(fichier, "wb") as f:
                    f.write(abime)
                shutil.rmtree(self.home)
                self.note("a", "A", 4 + i, ms=T0 + 3_600_000)
                self.assertEqual(self.snotes("sauver"), 0)
                self.assertEqual(len(os.listdir(os.path.join(self.dest, "A"))), 2)

    def test_une_note_en_echec_n_arrete_pas_les_autres(self):
        self.note("a", "A", 3)
        self.note("b", "B", 4)
        os.remove(os.path.join(self.app, "wdoc", "a", "note.note"))
        self.assertEqual(self.snotes("sauver"), 1)
        self.assertEqual(self.traits("B"), [4])

    def test_aucune_copie_de_la_base_ne_reste(self):
        os.makedirs(self.app)
        with contextlib.closing(sqlite3.connect(os.path.join(self.app, "Storage.sqlite"))) as con:
            con.execute("CREATE TABLE Autre(x)")
        with self.assertRaises(sqlite3.DatabaseError):
            snotes.lire_base(self.app)
        self.assertEqual(os.listdir(tempfile.gettempdir()), [])

    # --- chemins
    def test_chemins_hors_du_dossier_refuses(self):
        for nom in (r"\\serveur\x.png", "../x.png", "C:x.png", "x\x1b.png"):
            with self.subTest(nom), self.assertRaises(ValueError):
                snotes.lire_media_info(media_info({nom: b"x"}))
        with self.assertRaises(ValueError):
            snotes.chemin_abs(self.dest, "../voisin")

    def test_chemin_tres_long(self):
        self.dest = os.path.join(self.dest, *["d" * 80] * 3)
        self.note("a", "A" * 80, 3)
        self.assertEqual(self.snotes("sauver"), 0)
        self.assertEqual(len(snotes.lister_versions(snotes.chemin_abs(self.dest, "A" * 80))), 1)

    def test_destination_relative_rendue_absolue(self):
        self.snotes("config", "--destination", "sauvegardes", dest=False)
        self.assertEqual(snotes.charger_config()["destination"], os.path.abspath("sauvegardes"))


@unittest.skipUnless(os.name == "nt", "Windows")
class Installation(unittest.TestCase):
    def setUp(self):
        self.home = os.path.join(tempfile.mkdtemp(prefix="test_snotes_"), "Zoé д’100%")
        self.addCleanup(shutil.rmtree, os.path.dirname(self.home), ignore_errors=True)
        p = mock.patch.dict(os.environ, {"SNOTES_HOME": self.home})
        p.start()
        self.addCleanup(p.stop)

    def test_lanceur_avec_chemin_accentue(self):
        os.makedirs(self.home)
        faux_python = os.path.join(self.home, "python.cmd")
        with open(faux_python, "w") as f:
            f.write("@echo lance\n")
        with mock.patch.object(snotes, "ajouter_au_path"), mock.patch.object(sys, "executable", faux_python), \
                contextlib.redirect_stdout(io.StringIO()):
            snotes.cmd_installer()
        for page_de_code in ("850", "1252", "65001"):
            r = subprocess.run(f'chcp {page_de_code} >nul & .\\snotes.cmd', shell=True, cwd=self.home, capture_output=True)
            self.assertEqual(r.stdout.strip(), b"lance", (page_de_code, r.stderr))

    def test_path_garde_ses_variables(self):
        import ctypes, winreg
        nom = r"Software\snotes-test-" + uuid.uuid4().hex
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, nom + r"\Environment") as cle:
            self.addCleanup(winreg.DeleteKey, winreg.HKEY_CURRENT_USER, nom)
            self.addCleanup(winreg.DeleteKey, winreg.HKEY_CURRENT_USER, nom + r"\Environment")
            winreg.SetValueEx(cle, "Path", 0, winreg.REG_EXPAND_SZ, r"%USERPROFILE%\bin;")
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, nom) as racine, \
                    mock.patch.object(winreg, "HKEY_CURRENT_USER", racine), mock.patch.object(ctypes, "windll"):
                snotes.ajouter_au_path(r"C:\outil")
                snotes.ajouter_au_path(r"C:\outil")
            self.assertEqual(winreg.QueryValueEx(cle, "Path"), (r"%USERPROFILE%\bin;C:\outil", winreg.REG_EXPAND_SZ))

    def test_auto(self):
        with mock.patch.object(snotes, "powershell") as ps, contextlib.redirect_stdout(io.StringIO()):
            for jour, heure in (("dimanche", "24:00"), ("dimanche", "99:99"), ("jamais", "20:00")):
                with self.subTest(jour=jour, heure=heure), self.assertRaises(SystemExit):
                    snotes.cmd_auto("activer", jour, heure)
            with self.assertRaises(SystemExit):                     # pas encore configuré
                snotes.cmd_auto("activer", "dimanche", "20:00")
            ps.assert_not_called()
            snotes.enregistrer_config({"destination": self.home})
            for jour in ("dimanche", "sunday"):
                snotes.cmd_auto("activer", jour, "8:00")
                self.assertIn("-DaysOfWeek Sunday -At 8:00", ps.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
