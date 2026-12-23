#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
snotes : sauvegarde et suivi des modifications de Samsung Notes (application Windows)
======================================================================================

  snotes etat               quelles notes ont changé depuis leur dernière sauvegarde, et à quel point
  snotes details [filtre]   le détail : pages, traits d'écriture, texte tapé, PDF et images importés
  snotes sauver [filtre]    sauvegarde les notes qui ont changé (nouvelle version datée)
  snotes versions <filtre>  les versions déjà sauvegardées d'une note
  snotes config             choisir le dossier de sauvegarde et les dossiers de notes à suivre
  snotes auto activer       sauvegarde automatique chaque semaine (aussi : auto desactiver, auto statut)
  snotes installer          rend la commande « snotes » utilisable dans n'importe quel terminal

[filtre] = un morceau du nom ou du dossier d'une note, par exemple : snotes details chap3
Sans installation, lance l'outil avec : py snotes.py etat

Lecture seule : snotes ne modifie jamais tes notes. Il n'écrase jamais une sauvegarde, et n'en efface
que si tu limites le nombre de versions (snotes config --garder).
"""
import argparse, collections, contextlib, datetime, difflib, glob, hashlib, io, json, os, re, shutil
import sqlite3, string, struct, subprocess, sys, tempfile, time, traceback, zipfile, zlib

VERSION = "1.2.0"
SIG = b"Document for S-Pen SDK"
MANIFESTE = "_export_samsung_notes.json"
JOURNAL = "_journal_export.txt"
SUPPRIMEES = "_Supprimées dans Samsung Notes"
EN_ATTENTE = "_En cours de déplacement"
NOM_TACHE = "Sauvegarde Samsung Notes"
RESERVES = {"CON", "PRN", "AUX", "NUL"} | {f"COM{i}" for i in range(1, 10)} | {f"LPT{i}" for i in range(1, 10)}
CONFIG_DEFAUT = {
    "destination": "",        # vide = Google Drive détecté automatiquement
    "dossiers": [],           # dossiers de premier niveau à suivre (vide = tous)
    "garder_versions": 0,     # 0 = garder toutes les versions de chaque note
    "seuil_traits": 50,       # changement « important » à partir de ce nombre de traits ajoutés/effacés…
    "seuil_encre_pct": 5.0,   # … ou de ce pourcentage de l'écriture de la note…
    "seuil_texte": 100,       # … ou de ce nombre de caractères de texte tapé
}
CACHE_FORMAT = 2              # version du format des résumés gardés en cache
ID_OBJET = re.compile(rb"\$\x00([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})")
TYPES_OBJETS = {"1": "traits", "2": "zones de texte", "3": "images", "7": "formes", "8": "lignes"}
JOURS = {"lundi": "Monday", "mardi": "Tuesday", "mercredi": "Wednesday", "jeudi": "Thursday",
         "vendredi": "Friday", "samedi": "Saturday", "dimanche": "Sunday"}


# --------------------------------------------------------------------------
#  Affichage
# --------------------------------------------------------------------------
COULEURS = False
ROUGE, JAUNE, VERT, CYAN, BLEU, GRIS, GRAS = "31;1", "33", "32", "36", "34;1", "90", "1"


def preparer_console():
    global COULEURS
    if sys.stdout is None:                       # lancé sans fenêtre (tâche planifiée)
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = sys.stdout
    for flux in (sys.stdout, sys.stderr):
        try:
            flux.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    COULEURS = sys.stdout.isatty() and not os.environ.get("NO_COLOR")
    if COULEURS and os.name == "nt":
        os.system("")                            # active les couleurs du terminal Windows


def coul(texte, code):
    return f"\033[{code}m{texte}\033[0m" if COULEURS else texte


def gradient(frac):
    """Code couleur vert → orange → rouge pour une fraction 0..1 (0 = vert, 1 = rouge)."""
    frac = 0.0 if frac < 0 else 1.0 if frac > 1 else frac
    if frac < 0.5:
        r, g, b = int(70 + frac * 2 * (235 - 70)), 180, 40
    else:
        r, g, b = 235, int(180 - (frac - 0.5) * 2 * (180 - 45)), 45
    return f"38;2;{r};{g};{b}"


def barre(frac, largeur=8):
    """Petite barre en dégradé vert → rouge, remplie selon frac (0..1)."""
    frac = 0.0 if frac < 0 else 1.0 if frac > 1 else frac
    pleins = round(frac * largeur)
    return "".join(coul("█", gradient((i + 0.5) / largeur)) if i < pleins else coul("·", GRIS)
                   for i in range(largeur))


def nb(n):
    return f"{n:,}".replace(",", " ")


def taille(o):
    for unite, div in (("Go", 1e9), ("Mo", 1e6), ("Ko", 1e3)):
        if abs(o) >= div:
            return f"{o / div:.1f} {unite}".replace(".", ",")
    return f"{o} o"


def pct(x):
    if 0 < x < 0.05:
        return "< 0,1 %"
    return (f"{x:.1f}".replace(".", ",") if x < 10 else f"{x:.0f}") + " %"


def pl(n, mot, pluriel=None):
    return f"{nb(n)} {mot if abs(n) < 2 else (pluriel or mot + 's')}"


def tronquer(texte, n):
    return texte if len(texte) <= n else "…" + texte[-(n - 1):]


def date_version(nom):
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})_(\d{2})h(\d{2})", nom)
    return f"{m.group(3)}/{m.group(2)}/{m.group(1)} à {m.group(4)}h{m.group(5)}" if m else nom


def interactif():
    return bool(sys.stdin and sys.stdin.isatty())


# --------------------------------------------------------------------------
#  Format interne de Samsung Notes
# --------------------------------------------------------------------------
def nom_sur(nom):
    """Un nom lu dans une note (peut-être reçue de quelqu'un) ne doit jamais sortir du dossier de la note."""
    if not nom or re.search(r"[\\/:\x00-\x1f]", nom):
        raise ValueError("nom de fichier interdit dans la note")
    return nom


def lire_media_info(b):
    """media/mediaInfo.dat -> [(nom du fichier, empreinte sha256)] dans l'ordre officiel."""
    _version, nbm = struct.unpack_from("<IH", b, 0)
    p, medias = 6, []
    for _ in range(nbm):
        t = struct.unpack_from("<I", b, p)[0]
        e = b[p + 4:p + 4 + t]
        p += 4 + t
        _id, lg = struct.unpack_from("<IH", e, 0)
        medias.append((nom_sur(e[6:6 + 2 * lg].decode("utf-16le")), e[6 + 2 * lg:6 + 2 * lg + 64].decode("ascii")))
    if b[p:] not in (b"", b"EOFX"):
        raise ValueError("mediaInfo.dat : fin inattendue")
    return medias


def lire_pages(b):
    """pageIdInfo.dat -> identifiants des pages, dans l'ordre de la note."""
    nbp = struct.unpack_from("<H", b, 32)[0]
    p, pages = 34, []
    for _ in range(nbp):
        lg = struct.unpack_from("<H", b, p)[0]
        pages.append(nom_sur(b[p + 2:p + 2 + 2 * lg].decode("utf-16le")))
        p += 2 + 2 * lg + 32
    if p != len(b):
        raise ValueError("pageIdInfo.dat : taille incohérente")
    return pages


def analyser_page(b):
    """Objets d'une page : {type: {identifiant: [nombre, octets, empreinte]}} (1 = trait, 2 = texte, 3 = image…).
    Chaque objet est reconnu par son identifiant unique : un trait simplement remis à l'échelle par l'app
    (quand la note est enregistrée sur un autre appareil) garde son identifiant et n'est pas compté comme nouveau."""
    objets = {}

    def objet(p, profondeur):
        if profondeur > 64 or p + 7 > len(b):
            raise ValueError("objet hors de la page")
        t = b[p]
        enfants = struct.unpack_from("<H", b, p + 1)[0]
        t_decl = struct.unpack_from("<I", b, p + 3)[0]
        if t_decl < 32 or p + 7 + t_decl > len(b):
            raise ValueError("objet invalide")
        if t != 4:                                # 4 = groupe : seul son contenu compte
            charge = b[p + 7:p + 7 + t_decl - 32]
            e = hashlib.blake2b(charge, digest_size=8).hexdigest()
            m = ID_OBJET.search(charge, 0, 160)
            cle = m.group(1).decode() if m else e
            objets.setdefault(str(t), {}).setdefault(cle, [0, len(charge), e])[0] += 1
        p += 7 + t_decl
        for _ in range(enfants):
            p = objet(p, profondeur + 1)
        return p

    p = struct.unpack_from("<I", b, 0)[0]
    calques = struct.unpack_from("<H", b, p)[0]
    p += 4
    if not 1 <= calques <= 64:
        raise ValueError("calques invalides")
    for _ in range(calques):
        h = struct.unpack_from("<I", b, p)[0]
        if not 14 <= h <= 16384:
            raise ValueError("en-tête de calque invalide")
        p += h
        nbo = struct.unpack_from("<I", b, p)[0]
        p += 4
        for _ in range(nbo):
            p = objet(p, 0)
        p += 32
    if p > len(b):
        raise ValueError("page tronquée")
    return objets


def etat_dossier(dossier):
    """Taille + date de chaque fichier de la note (pour repérer très vite ce qui a bougé)."""
    etat = []
    for racine, _, fichiers in os.walk(dossier):
        for f in fichiers:
            chemin = os.path.join(racine, f)
            st = os.stat(chemin)
            etat.append((os.path.relpath(chemin, dossier).replace("\\", "/"), st.st_size, st.st_mtime_ns))
    return sorted(etat)


def empreinte_etat(etat):
    return hashlib.sha256(json.dumps(etat).encode()).hexdigest()


def construire_sdocx(dossier):
    """Reconstruit, à partir du dossier interne de la note, un .sdocx au format de l'export officiel."""
    def lire(nom):
        with open(os.path.join(dossier, *nom.split("/")), "rb") as f:
            return f.read()

    tag = lire("end_tag.bin")
    if not tag.endswith(SIG) or struct.unpack_from("<H", tag, 0)[0] != len(tag) - 2:
        raise ValueError("end_tag.bin invalide")
    contenu = {}
    if os.path.exists(os.path.join(dossier, "media", "mediaInfo.dat")):
        contenu["media/mediaInfo.dat"] = lire("media/mediaInfo.dat")
        for nom, empreinte in lire_media_info(contenu["media/mediaInfo.dat"]):
            data = lire("media/" + nom)
            if hashlib.sha256(data).hexdigest() != empreinte:
                raise ValueError(f"média {nom} incomplet (note en cours d'enregistrement ?)")
            contenu["media/" + nom] = data
    pages = lire("pageIdInfo.dat")
    for uid in lire_pages(pages):
        contenu[uid + ".page"] = lire(uid + ".page")
    contenu["pageIdInfo.dat"] = pages
    contenu["note.note"] = lire("note.note")
    contenu["end_tag.bin"] = tag

    tampon = io.BytesIO()
    with zipfile.ZipFile(tampon, "w") as z:
        for nom, data in contenu.items():           # ordre = ordre de l'export officiel
            info = zipfile.ZipInfo(nom, date_time=(1980, 1, 1, 0, 0, 0))
            info.create_system, info.create_version = 0, 0
            info.flag_bits |= 0x800
            media = nom.startswith("media/") and nom != "media/mediaInfo.dat"
            info.compress_type = zipfile.ZIP_STORED if media else zipfile.ZIP_DEFLATED
            z.writestr(info, data)
    return tampon.getvalue() + tag                   # copie du tag APRÈS le ZIP : indispensable


def construire_stable(dossier, essais=3):
    """Construit le .sdocx en s'assurant que la note n'a pas changé pendant la lecture."""
    erreur = None
    for i in range(essais):
        avant = etat_dossier(dossier)
        try:
            data = construire_sdocx(dossier)
            if etat_dossier(dossier) == avant:
                return data, avant
            erreur = RuntimeError("note modifiée pendant la lecture")
        except (OSError, ValueError, struct.error, UnicodeDecodeError) as e:
            erreur = e
        if i < essais - 1:
            time.sleep(5)
    raise erreur


# --------------------------------------------------------------------------
#  Analyse et comparaison du contenu
# --------------------------------------------------------------------------
def resumer(lire, taille_de):
    """Résumé du contenu d'une note : objets de chaque page et médias (avec leurs empreintes)."""
    pages = []
    for uid in lire_pages(lire("pageIdInfo.dat")):
        b = lire(uid + ".page")
        try:
            objets = analyser_page(b)
        except (ValueError, struct.error, IndexError):
            e = hashlib.blake2b(b, digest_size=8).hexdigest()
            objets = {"?": {e: [1, len(b), e]}}
        pages.append([uid, objets, len(b)])
    medias = {}
    try:
        info = lire("media/mediaInfo.dat")
    except (KeyError, FileNotFoundError):
        info = None
    if info:
        for nom, empreinte in lire_media_info(info):
            medias[nom] = [empreinte, taille_de("media/" + nom)]
    return {"pages": pages, "medias": medias}


def resumer_dossier(dossier):
    def chemin(nom):
        return os.path.join(dossier, *nom.split("/"))

    def lire(nom):
        with open(chemin(nom), "rb") as f:
            return f.read()
    return resumer(lire, lambda nom: os.path.getsize(chemin(nom)))


def resumer_sdocx(source):
    with zipfile.ZipFile(io.BytesIO(source) if isinstance(source, bytes) else source) as z:
        return resumer(z.read, lambda nom: z.getinfo(nom).file_size)


def type_media(nom):
    ext = os.path.splitext(nom)[1].lower()
    if ext == ".pdf":
        return "PDF"
    if ext in (".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".heic"):
        return "image"
    return "interne" if ext == ".spi" else "autre"


def texte_normalise(texte):
    return "\n".join(ligne.rstrip() for ligne in (texte or "").splitlines() if ligne.strip())


def diff_texte(a, b):
    """Caractères ajoutés / supprimés entre deux textes."""
    if a == b:
        return 0, 0
    plus = moins = 0
    if max(len(a), len(b)) > 2000:                # au-delà, caractère par caractère prend des secondes : mot par mot
        motif = r"\S+\s*" if max(len(a), len(b)) <= 20000 else r".+\n?"      # et au-delà de 20 000, ligne par ligne
        la, lb = re.findall(motif, a), re.findall(motif, b)
        for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, la, lb, autojunk=False).get_opcodes():
            if op in ("replace", "delete"):
                moins += sum(len(x) for x in la[i1:i2])
            if op in ("replace", "insert"):
                plus += sum(len(x) for x in lb[j1:j2])
        return plus, moins
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if op in ("replace", "delete"):
            moins += i2 - i1
        if op in ("replace", "insert"):
            plus += j2 - j1
    return plus, moins


def _compter(pages, t):
    total, infos = collections.Counter(), {}
    for _, objets, _ in pages:
        for cle, (n, s, e) in objets.get(t, {}).items():
            total[cle] += n
            infos[cle] = (s, e)
    return total, infos


def _bilan_page(av, ap, t="1"):
    """(ajoutés, retirés, recalculés) pour un type d'objet sur une page."""
    a = {k: v for k, v in (av or {}).get(t, {}).items()}
    b = {k: v for k, v in (ap or {}).get(t, {}).items()}
    plus = sum(v[0] for k, v in b.items() if k not in a)
    moins = sum(v[0] for k, v in a.items() if k not in b)
    recalc = sum(min(v[0], a[k][0]) for k, v in b.items() if k in a and a[k][2] != v[2])
    return plus, moins, recalc


def comparer(av, ap, texte_av=None, texte_ap=None):
    """Ce qui a changé entre deux résumés de note (av = dernière sauvegarde, ap = maintenant)."""
    pav = {u: o for u, o, _ in av["pages"]}
    pap = {u: o for u, o, _ in ap["pages"]}
    oav = [u for u, _, _ in av["pages"]]
    oap = [u for u, _, _ in ap["pages"]]
    d = {"pages_avant": len(oav), "pages_apres": len(oap),
         "pages_plus": [i + 1 for i, u in enumerate(oap) if u not in pav],
         "pages_moins": [i + 1 for i, u in enumerate(oav) if u not in pap],
         "reordonnees": [u for u in oav if u in pap] != [u for u in oap if u in pav]}
    types = sorted({*TYPES_OBJETS, "?"} | {t for _, o, _ in av["pages"] + ap["pages"] for t in o})
    for t in types:
        a, ta = _compter(av["pages"], t)
        b, tb = _compter(ap["pages"], t)
        plus, moins = b - a, a - b
        d[t] = {"avant": sum(a.values()), "apres": sum(b.values()),
                "plus": sum(plus.values()), "moins": sum(moins.values()),
                "recalc": sum(min(a[k], b[k]) for k in a.keys() & b.keys() if ta[k][1] != tb[k][1]),
                "octets_avant": sum(ta[k][0] * n for k, n in a.items()),
                "octets_plus": sum(tb[k][0] * n for k, n in plus.items()),
                "octets_moins": sum(ta[k][0] * n for k, n in moins.items())}
    tr = d["1"]
    # part de l'écriture touchée (0 à 100 %) : traits écrits + effacés, rapportés à toute l'écriture concernée
    d["encre_pct"] = 100 * (tr["octets_plus"] + tr["octets_moins"]) / max(1, tr["octets_avant"] + tr["octets_plus"])
    # part des traits touchés, en nombre (complète l'encre, qui est en octets)
    d["pct_traits"] = 100 * (tr["plus"] + tr["moins"]) / max(1, tr["avant"] + tr["plus"])

    par_page, d["pages_modif"], d["pages_recalc"] = [], [], []
    for i, u in enumerate(oap):
        if u in pav and pav[u] == pap[u]:
            continue
        reel = any(_bilan_page(pav.get(u), pap[u], t)[:2] != (0, 0) for t in types) \
            or _bilan_page(pav.get(u), pap[u], "2")[2]
        plus, moins, _ = _bilan_page(pav.get(u), pap[u])
        if u not in pav:
            par_page.append(("nouvelle", i + 1, plus, moins))
        elif reel:
            d["pages_modif"].append(i + 1)
            par_page.append(("modifiée", i + 1, plus, moins))
        else:
            d["pages_recalc"].append(i + 1)
    for i, u in enumerate(oav):
        if u not in pap:
            par_page.append(("supprimée", i + 1, 0, sum(v[0] for v in pav[u].get("1", {}).values())))
    d["par_page"] = par_page

    emp_av = {e: (nom, s) for nom, (e, s) in av["medias"].items()}
    emp_ap = {e: (nom, s) for nom, (e, s) in ap["medias"].items()}
    d["medias_plus"] = [emp_ap[e] for e in emp_ap if e not in emp_av]
    d["medias_moins"] = [emp_av[e] for e in emp_av if e not in emp_ap]
    d["taille_avant"] = sum(s for _, _, s in av["pages"]) + sum(s for _, s in av["medias"].values())
    d["taille_apres"] = sum(s for _, _, s in ap["pages"]) + sum(s for _, s in ap["medias"].values())

    d["texte_plus"] = d["texte_moins"] = 0
    d["texte_inconnu"] = texte_av is None and bool(texte_ap)
    if texte_av is not None and texte_ap is not None:
        d["texte_plus"], d["texte_moins"] = diff_texte(texte_av, texte_ap)
    imports = [m for m in d["medias_plus"] + d["medias_moins"] if type_media(m[0]) != "interne"]
    d["recalcules"] = sum(d[t]["recalc"] for t in ("1", "3", "7", "8"))
    # les traits seulement remis à l'échelle et les aperçus internes ne comptent pas comme un changement
    d["change"] = bool(d["pages_plus"] or d["pages_moins"] or d["pages_modif"] or d["reordonnees"]
                       or imports or d["texte_plus"] or d["texte_moins"] or d["texte_inconnu"])
    # ampleur du changement, 0 à 100 % : sert au dégradé de couleur et au tri (pas à la classification)
    page_pct = 100 * (len(d["pages_plus"]) + len(d["pages_moins"])) / max(1, d["pages_avant"], d["pages_apres"])
    d["intensite"] = max(d["encre_pct"], d["pct_traits"], page_pct, min(100, (d["texte_plus"] + d["texte_moins"]) / 5))
    if imports:
        d["intensite"] = max(d["intensite"], 70)
    return d


def niveau(d, cfg):
    """aucun / mineur / important."""
    if not d["change"]:
        return "aucun"
    tr = d["1"]
    pages_pleines = [p for p in d["par_page"] if p[0] in ("nouvelle", "supprimée") and (p[2] or p[3])]
    imports = [m for m in d["medias_plus"] + d["medias_moins"] if type_media(m[0]) in ("PDF", "image")]
    if (pages_pleines or imports
            or tr["plus"] + tr["moins"] >= cfg["seuil_traits"]
            or (tr["plus"] + tr["moins"] and d["encre_pct"] >= cfg["seuil_encre_pct"])
            or d["texte_plus"] + d["texte_moins"] >= cfg["seuil_texte"]):
        return "important"
    return "mineur"


def plus_moins(plus, moins, unite):
    return " / ".join(x for x in (f"+{nb(plus)}" if plus else "", f"−{nb(moins)}" if moins else "") if x) + " " + unite


def resume_court(d):
    m = []
    if d["pages_plus"]:
        m.append("+" + pl(len(d["pages_plus"]), "page"))
    if d["pages_moins"]:
        m.append("−" + pl(len(d["pages_moins"]), "page"))
    tr = d["1"]
    if tr["plus"] or tr["moins"]:
        m.append(f"{plus_moins(tr['plus'], tr['moins'], 'traits')} ({pct(d['pct_traits'])} des traits · {pct(d['encre_pct'])} de l'encre)")
    if d["texte_plus"] or d["texte_moins"]:
        m.append("texte " + plus_moins(d["texte_plus"], d["texte_moins"], "caractères"))
    elif d["texte_inconnu"]:
        m.append("texte : comparaison indisponible")
    for signe, liste in (("+", d["medias_plus"]), ("−", d["medias_moins"])):
        c = collections.Counter(type_media(n) for n, _ in liste if type_media(n) in ("PDF", "image"))
        for t, k in sorted(c.items()):
            m.append(signe + pl(k, t, "PDF" if t == "PDF" else None))
    if d["reordonnees"]:
        m.append("pages réordonnées")
    if not m and d["pages_modif"]:
        m.append(pl(len(d["pages_modif"]), "page") + " retouchée" + ("s" if len(d["pages_modif"]) > 1 else ""))
    return " · ".join(m) or "petits changements internes"


# --------------------------------------------------------------------------
#  Base de données de l'app : titres et dossiers
# --------------------------------------------------------------------------
def lire_base(localstate):
    if not os.path.isfile(os.path.join(localstate, "Storage.sqlite")):
        sys.exit("La base de Samsung Notes est introuvable : ouvre l'application une première fois.")
    tmp = tempfile.mkdtemp(prefix="snotes_")
    try:
        for i in range(3):
            try:
                for suffixe in ("", "-wal"):
                    src = os.path.join(localstate, "Storage.sqlite" + suffixe)
                    if os.path.exists(src):
                        shutil.copyfile(src, os.path.join(tmp, "Storage.sqlite" + suffixe))
                # closing : une connexion restée ouverte empêcherait d'effacer cette copie des notes
                with contextlib.closing(sqlite3.connect(os.path.join(tmp, "Storage.sqlite"))) as con:
                    con.row_factory = sqlite3.Row
                    dossiers = {r["UUID"]: (r["ParentUUID"], r["DisplayName"])
                                for r in con.execute("SELECT * FROM CategoryTreeDB")}
                    return dossiers, [dict(r) for r in con.execute("SELECT * FROM NoteDB")]
            except sqlite3.DatabaseError:
                if i == 2:
                    raise
                time.sleep(5)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def nettoyer(texte, defaut):
    t = (texte or "")
    for invisible in ("​", "‌", "‍", "‎", "‏", "﻿"):
        t = t.replace(invisible, "")
    t = t.replace("/", "-").replace("\\", "-").replace(":", " -").replace('"', "'")
    t = re.sub(r"[?*]", "", t)
    t = re.sub(r"[<>|\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]", "_", t)
    t = re.sub(r"\s+", " ", t).strip().rstrip(". ")
    if not t:
        t = defaut
    if t.split(".")[0].upper() in RESERVES:
        t = "_" + t
    return t[:80].rstrip(". ") or defaut


def chemin_dossier(cat, dossiers):
    parties, vus = [], set()
    while cat in dossiers and cat not in vus:
        vus.add(cat)
        parent, nom = dossiers[cat]
        if not parent:                      # racine « Dossiers » de l'app
            break
        parties.append(nettoyer(nom, "Dossier"))
        cat = parent
    return list(reversed(parties))


def titre_note(n):
    return nettoyer(n.get("Title") or n.get("RecommendedTitle") or n.get("DisplayTitle"), "Sans titre")


def dossier_note(localstate, n):
    """Dossier interne de la note (les notes importées n'utilisent pas leur UUID comme nom)."""
    nom = (n.get("FilePath") or "").replace("\\", "/").rstrip("/").split("/")[-1]
    for candidat in (nom, n["UUID"]):
        if candidat and os.path.isdir(os.path.join(localstate, "wdoc", candidat)):
            return os.path.join(localstate, "wdoc", candidat)
    return None


# --------------------------------------------------------------------------
#  Configuration, emplacements, sauvegardes existantes
# --------------------------------------------------------------------------
def maison():
    base = os.environ.get("SNOTES_HOME") or os.path.join(
        os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "snotes")
    os.makedirs(os.path.join(base, "resumes"), exist_ok=True)
    return base


def lire_json(chemin):
    """Contenu du fichier, {} s'il n'existe pas. Illisible : on s'arrête, sinon il serait pris pour vide puis écrasé."""
    try:
        with open(chemin, encoding="utf-8-sig") as f:
            contenu = json.load(f)
        if not isinstance(contenu, dict):
            raise ValueError("contenu inattendu")
        return contenu
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        sys.exit(f"Fichier illisible, rien n'a été fait : {chemin}\n  {e}\n"
                 "Réessaie ; si l'erreur persiste, corrige ce fichier (ou renomme-le pour repartir de zéro).")


def ecrire_json(chemin, contenu):
    with open(chemin + ".tmp", "w", encoding="utf-8") as f:
        json.dump(contenu, f, ensure_ascii=False, indent=1)
    remplacer(chemin + ".tmp", chemin)


def charger_config():
    return dict(CONFIG_DEFAUT, **lire_json(os.path.join(maison(), "config.json")))


def enregistrer_config(cfg):
    ecrire_json(os.path.join(maison(), "config.json"), cfg)


def trouver_localstate():
    base = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Packages")
    trouves = glob.glob(os.path.join(base, "SAMSUNGELECTRONICSCoLtd.SamsungNotes_*", "LocalState"))
    if not trouves:
        sys.exit("Samsung Notes pour Windows est introuvable sur ce PC.")
    return trouves[0]


def trouver_google_drive():
    for lettre in string.ascii_uppercase:
        for nom in ("Mon Drive", "My Drive"):
            if os.path.isdir(f"{lettre}:\\{nom}"):
                return os.path.join(f"{lettre}:\\{nom}", "Backups", "Samsung Notes")
    profil = os.path.expanduser("~")
    for nom in ("Google Drive\\Mon Drive", "Google Drive\\My Drive", "Mon Drive", "My Drive", "Google Drive"):
        if os.path.isdir(os.path.join(profil, nom)):
            return os.path.join(profil, nom, "Backups", "Samsung Notes")
    return None


def destination_par_defaut():
    return trouver_google_drive() or os.path.join(os.path.expanduser("~"), "Documents", "Backup Samsung Notes")


def normaliser(chemin):
    return os.path.abspath(os.path.expanduser(os.path.expandvars(chemin)))


def chemin_abs(dest, rel):
    racine = os.path.abspath(dest)
    chemin = os.path.abspath(os.path.join(racine, *rel.split("/")))
    if chemin != racine and not chemin.startswith(os.path.join(racine, "")):
        raise ValueError(f"chemin hors du dossier de sauvegarde : {rel}")
    if os.name == "nt" and not chemin.startswith("\\\\?\\"):    # préfixe : autorise plus de 260 caractères
        chemin = "\\\\?\\UNC" + chemin[1:] if chemin.startswith("\\\\") else "\\\\?\\" + chemin
    return chemin


def cle_version(nom):
    m = re.match(r"(.*?)(?: \((\d+)\))?\.sdocx$", nom)
    return (m.group(1), int(m.group(2) or 1)) if m else (nom, 0)


def lister_versions(dossier):
    if not os.path.isdir(dossier):
        return []
    return sorted((f for f in os.listdir(dossier)
                   if f.endswith(".sdocx") and os.path.isfile(os.path.join(dossier, f))), key=cle_version)


def charger_manifeste(dest):
    return lire_json(os.path.join(dest, MANIFESTE))


def enregistrer_manifeste(dest, manif):
    ecrire_json(os.path.join(dest, MANIFESTE), manif)


def lire_cache(uid):
    try:
        with open(os.path.join(maison(), "resumes", uid + ".json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def ecrire_cache(uid, version, resume, texte):
    with contextlib.suppress(OSError):           # simple cache : son échec ne doit pas faire échouer la sauvegarde
        with open(os.path.join(maison(), "resumes", uid + ".json"), "w", encoding="utf-8") as f:
            json.dump({"format": CACHE_FORMAT, "version": version, "texte": texte, "resume": resume}, f)


def remplacer(src, dst, essais=5):
    """os.replace avec quelques essais (Google Drive peut verrouiller un fichier un instant)."""
    for i in range(essais):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if i == essais - 1:
                raise
            time.sleep(2)


def nom_libre(dossier, base, ext=".sdocx"):
    """base.sdocx, ou base (2).sdocx… si le nom est déjà pris : on n'écrase jamais."""
    nom, i = base + ext, 2
    while os.path.exists(os.path.join(dossier, nom)):
        nom, i = f"{base} ({i}){ext}", i + 1
    return nom


def deplacer_versions(src, dst):
    """Déplace les fichiers d'une note sans rien écraser. Les sous-dossiers restent : ils sont à d'autres notes."""
    if src == dst or not os.path.isdir(src):
        return
    os.makedirs(dst, exist_ok=True)
    for f in sorted(os.listdir(src), key=cle_version):
        if os.path.isfile(os.path.join(src, f)):
            remplacer(os.path.join(src, f), os.path.join(dst, nom_libre(dst, *os.path.splitext(f))))


def supprimer_vides(dossier, dest):
    """Retire les dossiers devenus vides après un déplacement (jamais le dossier de sauvegarde)."""
    with contextlib.suppress(OSError):
        while dossier.startswith(dest.rstrip(os.sep) + os.sep) and (not os.path.isdir(dossier) or not os.listdir(dossier)):
            if os.path.isdir(dossier):
                os.rmdir(dossier)
            dossier = os.path.dirname(dossier)


def journal(dest, ligne, details=()):
    texte = [f"[{datetime.datetime.now():%Y-%m-%d %H:%M}] {ligne}"] + [f"    ! {d}" for d in details]
    for dossier in (dest, maison()):             # destination absente : le journal va à côté de la configuration
        try:
            f_j, anciennes = os.path.join(dossier, JOURNAL), []
            if os.path.exists(f_j):
                with open(f_j, encoding="utf-8", errors="replace") as f:
                    anciennes = f.read().splitlines()[-2000:]
            with open(f_j, "w", encoding="utf-8") as f:
                f.write("\n".join(anciennes + texte) + "\n")
            return
        except OSError:
            pass


# --------------------------------------------------------------------------
#  Inventaire et évaluation des notes
# --------------------------------------------------------------------------
class Note:
    def __init__(self, uid, rel, dossier_top, ligne, dossier, manif):
        self.uid, self.rel, self.top, self.ligne, self.dossier, self.manif = uid, rel, dossier_top, ligne, dossier, manif
        self.statut, self.diff, self.versions, self.empreinte, self.erreur = None, None, [], None, ""

    @property
    def d_versions(self):
        return None if not self.manif else self.manif["chemin"]

    def nb_pages(self):
        try:
            with open(os.path.join(self.dossier, "pageIdInfo.dat"), "rb") as f:
                return struct.unpack_from("<H", f.read(34), 32)[0]
        except (OSError, struct.error):
            return 0


class Contexte:
    def __init__(self):
        self.dest = maison()                     # pour le journal, tant que la destination n'est pas connue
        self.inconnus = []                       # dossiers suivis qui n'existent pas (ou plus) dans l'app

    def charger(self, a):
        self.cfg = charger_config()
        self.localstate = a.localstate or trouver_localstate()
        dest = normaliser(a.dest or self.cfg["destination"] or destination_par_defaut())
        lecteur = os.path.splitdrive(dest)[0]
        if a.commande != "config" and lecteur and not os.path.isdir(lecteur + os.sep):
            sys.exit(f"Le dossier de sauvegarde {dest} est inaccessible : le lecteur {lecteur} n'est pas là.")
        self.dest = dest


def inventaire(ctx, filtre=None):
    dossiers, notes = lire_base(ctx.localstate)
    actives = [n for n in notes if n.get("DeletedStatus") == 0 and n.get("CategoryUUID") != "trash:///"]
    chemins = {n["UUID"]: chemin_dossier(n.get("CategoryUUID"), dossiers) for n in actives}
    cibles = {n["UUID"]: chemins[n["UUID"]] + [titre_note(n)] for n in actives}
    homonymes = collections.Counter("/".join(r).lower() for r in cibles.values())
    for uid, r in cibles.items():
        if homonymes["/".join(r).lower()] > 1:      # deux notes au même nom dans le même dossier
            r[-1] = f"{r[-1]} [{uid[-6:]}]"
    manif = charger_manifeste(ctx.dest)
    if manif and not actives:                       # app réinitialisée ou déconnectée : tout semblerait supprimé
        sys.exit("Samsung Notes ne contient plus aucune note : par prudence, rien n'est touché dans les sauvegardes.")
    pris = {info["chemin"].lower() for info in manif.values()}
    voulus = {d.lower() for d in ctx.cfg["dossiers"]}
    existants = {"/".join(chemin_dossier(c, dossiers)).lower() for c in dossiers} | {""}
    ctx.inconnus = [d for d in ctx.cfg["dossiers"] if d.lower() not in existants]
    suivies = []
    for n in actives:
        uid = n["UUID"]
        rel = "/".join(cibles[uid])
        top = chemins[uid][0] if chemins[uid] else ""
        if voulus and top.lower() not in voulus:
            continue
        if filtre and filtre.lower() not in rel.lower():
            continue
        info = manif.get(uid)
        if info is None and rel.lower() not in pris and lister_versions(chemin_abs(ctx.dest, rel)):
            info = {"chemin": rel, "etat": ""}      # sauvegardes déjà présentes (suivi perdu ou interrompu)
        suivies.append(Note(uid, rel, top, n, dossier_note(ctx.localstate, n), info))
    suivies.sort(key=lambda x: x.rel.lower())
    supprimees = [(uid, info) for uid, info in manif.items() if uid not in cibles
                  and (not filtre or filtre.lower() in info["chemin"].lower())]
    return suivies, supprimees, manif, {uid: "/".join(r) for uid, r in cibles.items()}


def base_de_comparaison(ctx, note):
    """Résumé de la dernière version sauvegardée (cache local, sinon lecture du dernier .sdocx)."""
    derniere = note.versions[-1]
    cache = lire_cache(note.uid)
    meme_version = bool(cache and cache.get("version") == derniere)
    if meme_version and cache.get("format") == CACHE_FORMAT:
        return cache["resume"], cache.get("texte")
    texte = cache.get("texte") if meme_version else None
    resume = resumer_sdocx(os.path.join(chemin_abs(ctx.dest, note.manif["chemin"]), derniere))
    ecrire_cache(note.uid, derniere, resume, texte)
    return resume, texte


def evaluer(ctx, note, analyse_forcee=False):
    """statut : nouvelle / aucun / mineur / important (+ note.diff = le détail)."""
    note.empreinte = empreinte_etat(etat_dossier(note.dossier))
    note.versions = lister_versions(chemin_abs(ctx.dest, note.manif["chemin"])) if note.manif else []
    if not note.versions:
        note.statut = "nouvelle"
        return note
    if note.manif.get("etat") == note.empreinte and not analyse_forcee:
        note.statut = "aucun"
        return note
    base, texte_base = base_de_comparaison(ctx, note)
    texte = texte_normalise(note.ligne.get("StrippedContent"))
    note.diff = comparer(base, resumer_dossier(note.dossier), texte_base, texte)
    note.statut = niveau(note.diff, ctx.cfg)
    return note


def evaluer_tout(ctx, notes, analyse_forcee=False):
    groupes = collections.defaultdict(list)
    for note in notes:
        if not note.dossier:
            note.statut = "absente"
        else:
            try:
                evaluer(ctx, note, analyse_forcee)
            except Exception as e:
                note.statut, note.erreur = "erreur", f"{type(e).__name__} : {e}"
        groupes[note.statut].append(note)
    return groupes


def message_inconnu(dossier):
    return f"Dossier suivi introuvable dans Samsung Notes : « {dossier} » (renommé ?). À corriger avec : snotes config"


def entete(ctx, notes, titre):
    suivis = ", ".join(ctx.cfg["dossiers"]) if ctx.cfg["dossiers"] else "tous les dossiers"
    print(coul(titre, GRAS) + coul(f"   {pl(len(notes), 'note')} suivie{'s' if len(notes) > 1 else ''} ({suivis})", GRIS))
    print(coul(f"Sauvegardes : {ctx.dest}", GRIS))
    for d in ctx.inconnus:
        print(coul("! " + message_inconnu(d), ROUGE))
    print()


ETIQUETTES = {"important": ("IMPORTANT", ROUGE), "mineur": ("mineur", JAUNE), "nouvelle": ("nouvelle", CYAN),
              "erreur": ("erreur", ROUGE), "absente": ("absente", GRIS)}


# --------------------------------------------------------------------------
#  Commandes
# --------------------------------------------------------------------------
def cmd_etat(ctx, filtre=None, tout=False):
    notes, supprimees, _, _ = inventaire(ctx, filtre)
    entete(ctx, notes, "Samsung Notes : état des sauvegardes")
    leg = "  ".join(coul(f"[{l}]", c) for l, c in
                     (("à sauvegarder", ROUGE), ("petit chgt", JAUNE), ("nouvelle", CYAN),
                      ("déplacée", BLEU), ("à jour", VERT)))
    print("  " + leg + coul("   █· = ampleur du changement", GRIS) + "\n")
    groupes = evaluer_tout(ctx, notes)
    for s in ("important", "mineur"):            # le plus modifié en premier
        groupes[s].sort(key=lambda n: -(n.diff["intensite"] if n.diff else 0))
    largeur = max([len(n.rel) for n in notes] + [10])
    largeur = min(largeur, 50)
    TAG = {"important": ("à sauvegarder", ROUGE), "mineur": ("petit chgt", JAUNE),
           "nouvelle": ("nouvelle", CYAN), "erreur": ("erreur", ROUGE), "absente": ("absente", GRIS)}

    def ligne(label, couleur, nom, info=""):
        return f"  {coul('[' + label.center(13) + ']', couleur)}  {tronquer(nom, largeur).ljust(largeur)}  {info}".rstrip()

    deplacees = [n for n in groupes["aucun"] if n.manif and n.manif.get("chemin") != n.rel]
    ids = {id(n) for n in deplacees}
    a_jour = [n for n in groupes["aucun"] if id(n) not in ids]
    for statut in ("important", "mineur", "nouvelle", "erreur", "absente"):
        for note in groupes[statut]:
            if statut == "nouvelle":
                info = "jamais sauvegardée · " + pl(note.nb_pages(), "page")
            elif statut == "erreur":
                info = note.erreur
            elif statut == "absente":
                info = "contenu pas encore téléchargé sur ce PC"
            else:
                info = barre(note.diff["intensite"] / 100) + " " + resume_court(note.diff)
            if note.manif and note.manif.get("chemin") != note.rel:
                info += coul("  ↪ renommée/déplacée", BLEU)
            label, couleur = TAG[statut]
            print(ligne(label, couleur, note.rel, info))
    for note in sorted(deplacees, key=lambda n: n.rel.lower()):
        print(ligne("déplacée", BLEU, note.rel,
                    coul(f"↪ avant : {note.manif['chemin']}  (le dossier suivra au prochain « sauver »)", GRIS)))
    for _, info in supprimees:
        print(ligne("supprimée", GRIS, info["chemin"],
                    coul("supprimée dans l'app : sera mise de côté, jamais effacée", GRIS)))
    if tout:
        for note in sorted(a_jour, key=lambda n: n.rel.lower()):
            print(ligne("à jour", VERT, note.rel))
    elif a_jour:
        texte = f"  {pl(len(a_jour), 'note')} à jour"
        ident = [n for n in a_jour if n.diff is not None]
        if ident:
            texte += f" (dont {nb(len(ident))} réenregistrée{'s' if len(ident) > 1 else ''} par l'app sans changer le contenu)"
        print(coul(texte, GRIS) + coul("   (snotes etat --tout pour toutes les voir)", GRIS))
    print()
    imp, mini, nouv = len(groupes["important"]), len(groupes["mineur"]), len(groupes["nouvelle"])
    if imp or nouv:
        raisons = ", ".join(x for x in (pl(imp, "changement important", "changements importants") if imp else "",
                                         pl(nouv, "nouvelle note", "nouvelles notes") if nouv else "") if x)
        print(coul("→ Sauvegarde conseillée", VERT + ";1") + f" ({raisons}) :  snotes sauver")
    elif mini:
        print("→ Seulement de petits changements : pas urgent." + coul("  (snotes sauver pour sauvegarder quand même)", GRIS))
    elif deplacees or supprimees:
        quoi = [x for x in ("des notes renommées ou déplacées" if deplacees else "",
                            "des notes supprimées dans l'app" if supprimees else "") if x]
        print("→ Rien d'écrit de nouveau, mais " + " et ".join(quoi) + " :  snotes sauver  réorganise leurs sauvegardes.")
    elif not notes:
        print("→ Aucune note ne correspond.")
    elif not (groupes["erreur"] or groupes["absente"] or ctx.inconnus):
        print(coul("→ Tout est à jour, rien à sauvegarder.", VERT))
    if groupes["erreur"] or groupes["absente"]:
        print(coul(f"→ {pl(len(groupes['erreur']) + len(groupes['absente']), 'note')} impossible(s) à vérifier (voir ci-dessus).", ROUGE))
    if imp or mini:
        print(coul("  Détail des changements :  snotes details", GRIS))


def afficher_details(note):
    d = note.diff
    etiquette, couleur = ETIQUETTES.get(note.statut, ("aucun changement", GRIS))
    print(coul(note.rel, GRAS) + "   " + coul(etiquette, couleur))
    if note.manif and note.manif.get("chemin") != note.rel:
        print(coul(f"  (avant : {note.manif['chemin']})", GRIS))
    print(coul(f"  Dernière version : {date_version(note.versions[-1])}", GRIS))
    print(f"  Ampleur      : {barre(d['intensite'] / 100, 12)}  {pct(d['intensite'])} de la note modifié")
    pages = f"{d['pages_avant']} → {d['pages_apres']}"
    morceaux = [x for x in (pl(len(d["pages_plus"]), "nouvelle", "nouvelles") if d["pages_plus"] else "",
                            pl(len(d["pages_moins"]), "supprimée", "supprimées") if d["pages_moins"] else "",
                            pl(len(d["pages_modif"]), "modifiée", "modifiées") if d["pages_modif"] else "",
                            "ordre changé" if d["reordonnees"] else "") if x]
    print(f"  Pages        : {pages}" + (f"   ({', '.join(morceaux)})" if morceaux else ""))
    tr = d["1"]
    ligne = f"  Écriture     : {nb(tr['avant'])} → {nb(tr['apres'])} traits"
    if tr["plus"] or tr["moins"]:
        bouts = [x for x in (f"+{nb(tr['plus'])} écrits" if tr["plus"] else "",
                             f"−{nb(tr['moins'])} effacés" if tr["moins"] else "") if x]
        ligne += f"   ({', '.join(bouts)} : {pct(d['pct_traits'])} des traits · {pct(d['encre_pct'])} de l'encre)"
    print(ligne)
    if d["texte_plus"] or d["texte_moins"]:
        print("  Texte tapé   : " + plus_moins(d["texte_plus"], d["texte_moins"], "caractères"))
    elif d["texte_inconnu"]:
        print(coul("  Texte tapé   : comparaison indisponible pour cette sauvegarde (le sera dès la prochaine)", GRIS))
    for signe, liste, verbe in (("+", d["medias_plus"], "ajouté"), ("−", d["medias_moins"], "retiré")):
        for nom, s in liste:
            if type_media(nom) in ("PDF", "image"):
                print(f"  {'PDF/images'.ljust(12)} : {signe} {type_media(nom)} {verbe} ({taille(s)})")
    autres = [f"{TYPES_OBJETS[t]} +{d[t]['plus']}/−{d[t]['moins']}" for t in ("2", "3", "7", "8")
              if d[t]["plus"] or d[t]["moins"]]
    if autres:
        print("  Autres       : " + ", ".join(autres))
    if d["recalcules"]:
        print(coul(f"  Recalculés   : {pl(d['recalcules'], 'trait remis', 'traits remis')} à l'échelle par l'app "
                   f"sur {pl(len(d['pages_recalc']) + len(d['pages_modif']), 'page')} (même écriture, ignorés)", GRIS))
    internes = [m for m in d["medias_plus"] + d["medias_moins"] if type_media(m[0]) not in ("PDF", "image")]
    if internes:
        print(coul(f"  Fichiers internes Samsung : {len(internes)} changé(s) (aperçus, ignorés dans l'évaluation)", GRIS))
    delta = d["taille_apres"] - d["taille_avant"]
    imports = sum(s for n, s in d["medias_plus"] if type_media(n) in ("PDF", "image")) \
        - sum(s for n, s in d["medias_moins"] if type_media(n) in ("PDF", "image"))
    ligne = f"  Taille       : {taille(d['taille_avant'])} → {taille(d['taille_apres'])}"
    if delta:
        ligne += f"   ({'+' if delta > 0 else '−'}{taille(abs(delta))}"
        ligne += f", dont {'+' if imports > 0 else '−'}{taille(abs(imports))} de PDF/images)" if imports else ")"
    print(ligne)
    pages_touchees = sorted(d["par_page"], key=lambda p: (p[0] == "supprimée", p[1]))
    if pages_touchees:
        bouts = []
        for genre, num, plus, moins in pages_touchees[:12]:
            etat = " ".join(x for x in (f"+{nb(plus)}" if plus else "", f"−{nb(moins)}" if moins else "") if x)
            bouts.append(f"p.{num}" + (f" ({genre})" if genre != "modifiée" else "") + f" {etat or 'retouchée'}")
        reste = len(pages_touchees) - 12
        print("  Par page     : " + " · ".join(bouts) + (f" · … et {reste} autres" if reste > 0 else ""))
    print()


def afficher_nouvelle(note):
    resume = resumer_dossier(note.dossier)
    vide = {"pages": [], "medias": {}}
    d = comparer(vide, resume)
    imports = [(n, s) for n, (_, s) in resume["medias"].items() if type_media(n) in ("PDF", "image")]
    print(coul(note.rel, GRAS) + "   " + coul("nouvelle (jamais sauvegardée)", CYAN))
    print(f"  Contenu      : {pl(d['pages_apres'], 'page')}, {nb(d['1']['apres'])} traits"
          + (f", {pl(len(imports), 'PDF/image', 'PDF/images')} ({taille(sum(s for _, s in imports))})" if imports else "")
          + f", {taille(d['taille_apres'])} au total")
    print()


def cmd_details(ctx, filtre=None):
    notes, supprimees, _, _ = inventaire(ctx, filtre)
    entete(ctx, notes, "Samsung Notes : détail des changements")
    groupes = evaluer_tout(ctx, notes, analyse_forcee=bool(filtre))
    for s in ("important", "mineur"):            # le plus modifié en premier
        groupes[s].sort(key=lambda n: -(n.diff["intensite"] if n.diff else 0))
    montrees = 0
    for statut in ("important", "mineur", "nouvelle", "aucun"):
        for note in groupes[statut]:
            if statut == "nouvelle":
                afficher_nouvelle(note)
            elif statut == "aucun":
                if not filtre:
                    continue
                print(coul(note.rel, GRAS) + "   " + coul("aucun changement", GRIS))
                print(coul(f"  Identique à la version du {date_version(note.versions[-1])}", GRIS))
                print()
            else:
                afficher_details(note)
            montrees += 1
    for note in groupes["erreur"]:
        print(coul(note.rel, GRAS) + "   " + coul(f"erreur : {note.erreur}", ROUGE))
    for note in groupes["absente"]:
        print(coul(note.rel, GRAS) + "   " + coul("contenu pas encore téléchargé sur ce PC", GRIS))
    for _, info in supprimees:
        print(coul(info["chemin"], GRAS) + "   " + coul("supprimée dans l'app", GRIS))
    if not notes:
        print("Aucune note ne correspond.")
    elif not montrees and not supprimees and not groupes["erreur"] and not groupes["absente"]:
        print(coul("Aucun changement depuis la dernière sauvegarde.", VERT))


def cmd_sauver(ctx, filtre=None, forcer=False, importants=False):
    debut = time.time()
    os.makedirs(ctx.dest, exist_ok=True)
    notes, _, manif, cibles = inventaire(ctx, filtre)
    entete(ctx, notes, "Samsung Notes : sauvegarde")
    stats, problemes = collections.Counter(), [message_inconnu(d) for d in ctx.inconnus]

    def occupe(uid, rel):
        return any(i["chemin"].lower() == rel.lower() for u, i in manif.items() if u != uid)

    def ranger(uid, rel):
        """Déplace les versions d'une note vers rel et l'inscrit aussitôt au manifeste."""
        try:
            if occupe(uid, rel):
                raise ValueError("emplacement encore occupé par une autre note")
            src = chemin_abs(ctx.dest, manif[uid]["chemin"])
            deplacer_versions(src, chemin_abs(ctx.dest, rel))
        except (OSError, ValueError) as e:
            stats["échecs"] += 1
            problemes.append(f"{manif[uid]['chemin']} : déplacement impossible ({e})")
            return False
        manif[uid] = dict(manif[uid], chemin=rel)
        if uid not in cibles:
            del manif[uid]
        enregistrer_manifeste(ctx.dest, manif)
        supprimer_vides(src, chemin_abs(ctx.dest, ""))
        return True

    # Tout ranger AVANT de sauvegarder, même hors filtre : un emplacement libéré peut être repris par une autre note.
    for uid, info in [x for x in manif.items() if x[0] not in cibles]:   # mises de côté, jamais effacées
        if ranger(uid, SUPPRIMEES + "/" + info["chemin"]):
            with contextlib.suppress(OSError):
                os.remove(os.path.join(maison(), "resumes", uid + ".json"))
            stats["mises de côté (supprimées dans l'app)"] += 1
            print(f"  {coul('→', GRIS)} {info['chemin']}  " + coul(f"supprimée dans l'app : rangée dans {SUPPRIMEES}", GRIS))
    renommees = [uid for uid in manif if uid in cibles and manif[uid]["chemin"] != cibles[uid]]
    for uid in renommees:                 # en deux temps, pour les échanges de noms et les changements de casse
        ranger(uid, EN_ATTENTE + "/" + uid)
    for uid in renommees:
        if ranger(uid, cibles[uid]):
            stats["renommées/déplacées"] += 1
    for note in notes:
        if not note.dossier:
            stats["introuvables"] += 1
            problemes.append(f"{note.rel} : contenu absent du PC (pas encore téléchargé ?)")
            continue
        try:
            note.manif = manif.get(note.uid, note.manif)
            if occupe(note.uid, note.rel) or (note.manif and note.manif["chemin"] != note.rel):
                raise RuntimeError("emplacement indisponible, nouvel essai à la prochaine sauvegarde")
            try:
                evaluer(ctx, note)
            except (zipfile.BadZipFile, zlib.error, EOFError, KeyError, ValueError, struct.error):
                note.statut = "illisible"         # dernière version abîmée : raison de plus pour en faire une nouvelle
            if note.statut == "aucun" and not forcer:
                if note.manif.get("etat") != note.empreinte:          # réenregistrée par l'app, contenu identique
                    manif[note.uid] = dict(note.manif, etat=note.empreinte)
                stats["inchangées"] += 1
                continue
            if importants and note.statut == "mineur":
                stats["petits changements laissés pour plus tard"] += 1
                continue
            data, etat = construire_stable(note.dossier)
            d_versions = chemin_abs(ctx.dest, note.rel)
            os.makedirs(d_versions, exist_ok=True)
            ms = note.ligne.get("LastModifiedAt") or 0
            date = datetime.datetime.fromtimestamp(ms / 1000) if ms > 0 else datetime.datetime.now()
            nom = nom_libre(d_versions, date.strftime("%Y-%m-%d_%Hh%M"))
            if note.versions and cle_version(nom) <= cle_version(note.versions[-1]):
                # horloge qui recule : la nouvelle version doit rester la dernière, sinon « --garder » l'effacerait
                base, k = cle_version(note.versions[-1])
                nom = f"{base} ({k + 1}).sdocx"
            tmp = os.path.join(d_versions, nom + ".tmp")
            with open(tmp, "wb") as f:
                f.write(data)
            remplacer(tmp, os.path.join(d_versions, nom))
            if ms > 0:
                os.utime(os.path.join(d_versions, nom), (ms / 1000, ms / 1000))
            ecrire_cache(note.uid, nom, resumer_sdocx(data), texte_normalise(note.ligne.get("StrippedContent")))
            manif[note.uid] = {"chemin": note.rel, "etat": empreinte_etat(etat)}
            enregistrer_manifeste(ctx.dest, manif)      # progression gardée même si la sauvegarde est interrompue
            stats["sauvegardées"] += 1
            detail = "première sauvegarde" if note.statut == "nouvelle" else \
                "la version précédente est illisible" if note.statut == "illisible" else (resume_court(note.diff) if note.diff else "sauvegarde forcée")
            print(f"  {coul('✓', VERT)} {note.rel}  " + coul(detail, GRIS))
            garder = int(ctx.cfg.get("garder_versions") or 0)
            if garder > 0:
                for vieille in lister_versions(d_versions)[:-garder]:
                    os.remove(os.path.join(d_versions, vieille))
                    stats["anciennes versions retirées"] += 1
        except Exception as e:
            stats["échecs"] += 1
            problemes.append(f"{note.rel} : {e}")
            print(f"  {coul('✗', ROUGE)} {note.rel}  " + coul(str(e), ROUGE))

    enregistrer_manifeste(ctx.dest, manif)
    bilan = ", ".join(f"{k} : {v}" for k, v in stats.items()) or "rien à faire"
    journal(ctx.dest, f"{len(notes)} notes : {bilan} ({time.time() - debut:.0f} s)", problemes)
    print()
    print(coul("Bilan : ", GRAS) + bilan)
    for p in problemes:
        print(coul("  ! " + p, ROUGE))
    return 1 if stats["échecs"] or ctx.inconnus else 0


def cmd_versions(ctx, filtre):
    notes, _, _, _ = inventaire(ctx, filtre)
    if not notes:
        print("Aucune note ne correspond à « " + filtre + " ».")
        return
    for note in notes:
        versions = lister_versions(chemin_abs(ctx.dest, note.manif["chemin"])) if note.manif else []
        print(coul(note.rel, GRAS) + coul(f"   {pl(len(versions), 'version')}", GRIS))
        for i, v in enumerate(reversed(versions)):
            s = os.path.getsize(os.path.join(chemin_abs(ctx.dest, note.manif["chemin"]), v))
            print(f"  {date_version(v).ljust(22)} {taille(s).rjust(9)}   " + coul(v + ("   (la plus récente)" if i == 0 else ""), GRIS))
        if not versions:
            print(coul("  pas encore sauvegardée", GRIS))
        print()


def cmd_config(ctx, a):
    cfg = ctx.cfg
    if a.destination or a.dossiers is not None or a.garder is not None:
        if a.garder is not None and a.garder < 0:
            sys.exit("--garder : nombre de versions à garder par note, 0 = toutes.")
        cfg["destination"] = normaliser(a.destination or cfg["destination"] or destination_par_defaut())
        if a.dossiers is not None:
            cfg["dossiers"] = [] if a.dossiers.strip().lower() in ("", "tout", "tous") else \
                [x.strip() for x in a.dossiers.split(",") if x.strip()]
        if a.garder is not None:
            cfg["garder_versions"] = a.garder
        enregistrer_config(cfg)
    elif interactif():
        print(coul("Configuration de snotes", GRAS) + coul("   (Entrée = garder la valeur entre crochets)", GRIS))
        print()
        defaut = cfg["destination"] or destination_par_defaut()
        rep = input(f"Dossier de sauvegarde [{defaut}] : ").strip().strip('"')
        cfg["destination"] = normaliser(rep or defaut)
        dossiers, notes = lire_base(ctx.localstate)
        compte = collections.Counter()
        for n in notes:
            if n.get("DeletedStatus") == 0 and n.get("CategoryUUID") != "trash:///":
                r = chemin_dossier(n.get("CategoryUUID"), dossiers)
                compte[r[0] if r else ""] += 1
        noms = sorted(compte, key=lambda x: (x == "", x.lower()))
        print()
        print("Dossiers de notes :")
        for i, nom in enumerate(noms, 1):
            coche = coul("  ✓ suivi", VERT) if (not cfg["dossiers"] or nom in cfg["dossiers"]) else ""
            print(f"  {i}. {nom or '(notes sans dossier)'}  " + coul(f"({pl(compte[nom], 'note')})", GRIS) + coche)
        actuel = ",".join(str(noms.index(x) + 1) for x in cfg["dossiers"] if x in noms) or "tout"
        rep = input(f"Numéros des dossiers à suivre, séparés par des virgules, ou « tout » [{actuel}] : ").strip().lower()
        if rep in ("tout", "tous"):
            cfg["dossiers"] = []
        elif rep:
            choix = [int(x) for x in re.findall(r"\d+", rep) if 1 <= int(x) <= len(noms)]
            if choix:
                cfg["dossiers"] = [noms[i - 1] for i in choix]
            else:
                print(coul("  Aucun numéro valable : dossiers suivis inchangés.", JAUNE))
        rep = input(f"Combien de versions garder par note (0 = toutes) [{cfg['garder_versions']}] : ").strip()
        if rep.isdigit():
            cfg["garder_versions"] = int(rep)
        enregistrer_config(cfg)
        print()
    dossiers_suivis = ", ".join(x or "(notes sans dossier)" for x in cfg["dossiers"]) or "tous"
    print(coul("Configuration", GRAS) + coul(f"   ({os.path.join(maison(), 'config.json')})", GRIS))
    print(f"  Sauvegardes      : {cfg['destination'] or destination_par_defaut() + '  (détecté automatiquement)'}")
    print(f"  Dossiers suivis  : {dossiers_suivis}")
    print(f"  Versions gardées : {'toutes' if not cfg['garder_versions'] else cfg['garder_versions']}")
    print(f"  « Important » si : ≥ {cfg['seuil_traits']} traits, ≥ {pct(cfg['seuil_encre_pct'])} de l'écriture, "
          f"≥ {cfg['seuil_texte']} caractères tapés, une page pleine ou un PDF/image ajouté ou retiré")


def powershell(commande):
    # chemin complet : sinon Windows chercherait d'abord « powershell.exe » dans le dossier courant
    exe = os.path.join(os.environ["SystemRoot"], "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    if subprocess.run([exe, "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", commande]).returncode:
        sys.exit("Échec : le Planificateur de tâches Windows a refusé l'opération (voir ci-dessus).")


def cmd_auto(action, jour, heure):
    if os.name != "nt":
        sys.exit("La sauvegarde automatique ne fonctionne que sous Windows.")
    if action == "activer":
        jour_en = JOURS.get(jour.strip().lower(), jour.strip().capitalize())      # « dimanche » ou « sunday »
        if jour_en not in JOURS.values() or not re.fullmatch(r"([01]?\d|2[0-3]):[0-5]\d", heure):
            sys.exit("Exemple : snotes auto activer --jour dimanche --heure 20:00")
        if not charger_config()["destination"]:
            sys.exit("Choisis d'abord où sauvegarder, avec : snotes config")
        pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
        if not os.path.exists(pythonw):
            pythonw = sys.executable
        arguments = f'"{os.path.abspath(__file__)}" sauver --silencieux'
        q = lambda s: re.sub("(['‘’‚‛])", r"\1\1", s)     # PowerShell traite aussi ’ comme une apostrophe
        powershell(
            "$ErrorActionPreference = 'Stop'; "
            f"$a = New-ScheduledTaskAction -Execute '{q(pythonw)}' -Argument '{q(arguments)}'; "
            f"$t = New-ScheduledTaskTrigger -Weekly -DaysOfWeek {jour_en} -At {heure}; "
            "$s = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries; "
            f"Register-ScheduledTask -TaskName '{NOM_TACHE}' -Action $a -Trigger $t -Settings $s -Force | Out-Null")
        print(f"Sauvegarde automatique activée : chaque {jour.lower()} à {heure} "
              "(ou au démarrage suivant si le PC était éteint).")
    elif action == "desactiver":
        powershell(f"$t = Get-ScheduledTask -TaskName '{NOM_TACHE}' -ErrorAction SilentlyContinue; "
                   "if ($t) { $t | Unregister-ScheduledTask -Confirm:$false -ErrorAction Stop }; exit 0")
        print("Sauvegarde automatique désactivée.")
    else:
        powershell(
            f"$t = Get-ScheduledTask -TaskName '{NOM_TACHE}' -ErrorAction SilentlyContinue; "
            "if ($t) { $i = $t | Get-ScheduledTaskInfo; "
            "'Sauvegarde automatique : activée'; '  Prochaine : {0:g}' -f $i.NextRunTime; "
            "if ($i.LastTaskResult -eq 267011) { '  Dernière  : jamais lancée' } else { "       # SCHED_S_TASK_HAS_NOT_RUN
            "'  Dernière  : {0:g} ({1})' -f $i.LastRunTime, "
            f"$(if ($i.LastTaskResult) {{ 'échec, voir {JOURNAL}' }} else {{ 'réussie' }}) }} }} "
            "else { 'Sauvegarde automatique : désactivée' }; exit 0")


def ajouter_au_path(dossier):
    """Ajoute dossier au Path de l'utilisateur, sans figer les %VARIABLES% qu'il contient déjà."""
    import ctypes, winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_READ | winreg.KEY_WRITE) as cle:
        try:
            valeur, genre = winreg.QueryValueEx(cle, "Path")
        except FileNotFoundError:
            valeur, genre = "", winreg.REG_EXPAND_SZ
        if dossier.lower() in (p.rstrip("\\").lower() for p in os.path.expandvars(valeur).split(";")):
            return
        winreg.SetValueEx(cle, "Path", 0, genre, (valeur.rstrip(";") + ";" + dossier).lstrip(";"))
    # WM_SETTINGCHANGE : prévient l'Explorateur, pour que les nouveaux terminaux voient le changement
    ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x1A, 0, ctypes.c_wchar_p("Environment"), 2, 5000, None)


def cmd_installer():
    if os.name != "nt":
        sys.exit("L'installation de la commande ne fonctionne que sous Windows.")
    base = maison()
    cible = os.path.join(base, "snotes.py")
    if os.path.abspath(__file__).lower() != os.path.abspath(cible).lower():
        shutil.copyfile(os.path.abspath(__file__), cible)
    # UTF-8 + chcp : cmd.exe lirait mal un chemin accentué (C:/Users/Zoé) écrit dans un autre encodage
    with open(os.path.join(base, "snotes.cmd"), "w", encoding="utf-8", newline="\r\n") as f:
        f.write('@echo off\nchcp 65001 >nul\n"' + sys.executable.replace("%", "%%") + '" "%~dp0snotes.py" %*\n')
    ajouter_au_path(base)
    print(f"Commande installée dans {base}")
    print("Ferme ce terminal, ouvres-en un nouveau, puis tape simplement :  snotes")
    print(coul("(pour mettre l'outil à jour plus tard : relance « py snotes.py installer » avec la nouvelle version)", GRIS))


# --------------------------------------------------------------------------
def main(argv=None):
    preparer_console()
    ap = argparse.ArgumentParser(prog="snotes", formatter_class=argparse.RawDescriptionHelpFormatter,
                                 description="Sauvegarde et suivi des modifications de Samsung Notes.",
                                 epilog="Sans commande, « snotes » affiche l'état (comme « snotes etat »).")
    ap.add_argument("--dest", help="dossier de sauvegarde à utiliser pour cette commande")
    ap.add_argument("--localstate", help=argparse.SUPPRESS)
    ap.add_argument("--version", action="version", version="snotes " + VERSION)
    sous = ap.add_subparsers(dest="commande", metavar="commande")
    p = sous.add_parser("etat", help="quelles notes ont changé, et à quel point")
    p.add_argument("filtre", nargs="?")
    p.add_argument("--tout", action="store_true", help="lister aussi les notes à jour (en vert)")
    sous.add_parser("details", help="détail des changements (pages, traits, texte, PDF/images)").add_argument("filtre", nargs="?")
    p = sous.add_parser("sauver", help="sauvegarde les notes qui ont changé")
    p.add_argument("filtre", nargs="?")
    p.add_argument("--forcer", action="store_true", help="sauvegarde même les notes sans changement")
    p.add_argument("--importants", action="store_true", help="ne sauvegarde que les changements importants et les nouvelles notes")
    p.add_argument("--silencieux", action="store_true", help=argparse.SUPPRESS)
    sous.add_parser("versions", help="versions sauvegardées d'une note").add_argument("filtre")
    p = sous.add_parser("config", help="dossier de sauvegarde, dossiers suivis, nombre de versions",
                        allow_abbrev=False)
    p.add_argument("--destination", help="dossier où ranger les sauvegardes")
    p.add_argument("--dossiers", help="ex. « Cours,Perso » ou « tout »")
    p.add_argument("--garder", type=int, help="nombre de versions gardées par note (0 = toutes)")
    p = sous.add_parser("auto", help="sauvegarde automatique hebdomadaire")
    p.add_argument("action", choices=["activer", "desactiver", "statut"])
    p.add_argument("--jour", default="dimanche", help="lundi, mardi… (défaut : dimanche)")
    p.add_argument("--heure", default="20:00", help="défaut : 20:00")
    sous.add_parser("installer", help="rend la commande « snotes » disponible partout")
    a = ap.parse_args(argv)
    commande = a.commande or "etat"

    if commande == "installer":
        return cmd_installer()
    if commande == "auto":
        return cmd_auto(a.action, a.jour, a.heure)
    if getattr(a, "silencieux", False):
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    a.commande = commande
    ctx = Contexte()
    try:
        ctx.charger(a)
        if commande != "config" and not os.path.exists(os.path.join(maison(), "config.json")) and interactif():
            print(coul("Première utilisation : configuration rapide.", CYAN))
            cmd_config(ctx, argparse.Namespace(destination=None, dossiers=None, garder=None))
            ctx.charger(a)
            print()
        if commande == "etat":
            cmd_etat(ctx, getattr(a, "filtre", None), getattr(a, "tout", False))
        elif commande == "details":
            cmd_details(ctx, a.filtre)
        elif commande == "sauver":
            return cmd_sauver(ctx, a.filtre, a.forcer, a.importants)
        elif commande == "versions":
            cmd_versions(ctx, a.filtre)
        elif commande == "config":
            cmd_config(ctx, a)
    except KeyboardInterrupt:
        print("\nInterrompu.")
        return 130
    except EOFError:
        sys.exit("Aucune réponse possible ici : lance « snotes config » dans un terminal.")
    except SystemExit as e:                       # la tâche planifiée n'a pas d'écran : garder une trace
        if commande == "sauver":
            journal(ctx.dest, f"ERREUR ({commande}) {e.code}")
        raise
    except Exception:
        journal(ctx.dest, f"ERREUR ({commande})", traceback.format_exc().splitlines())
        raise


if __name__ == "__main__":
    sys.exit(main())
