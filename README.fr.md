<div align="center">

<img src="docs/logo.svg" alt="snotes" width="112">

# snotes

**Sauvegardes versionnées de Samsung Notes sur Windows, en vrais fichiers `.sdocx`,<br>avec le suivi des changements au trait de stylo près.**

[![CI](https://github.com/tilio66/snotes/actions/workflows/ci.yml/badge.svg)](https://github.com/tilio66/snotes/actions/workflows/ci.yml)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)
![Windows](https://img.shields.io/badge/platform-Windows-0078D6)
[![Licence : MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

[English](README.md) · **Français**

<img src="docs/demo.svg" alt="snotes etat : quelles notes ont changé depuis leur dernière sauvegarde, et de combien" width="100%">

</div>

## Pourquoi

Samsung Notes n'a ni API publique ni export automatique et versionné : tes notes manuscrites vivent dans une seule app, sur un seul compte. `snotes` en fait des fichiers `.sdocx` datés qui t'appartiennent, dans le dossier de ton choix (Google Drive, OneDrive, une clé USB), et te dit quand une sauvegarde vaut le coup.

## Points forts

- **De vrais `.sdocx`**, ouvrables dans Samsung Notes sur PC, tablette ou téléphone.
- **Des versions, jamais d'écrasement.** Une nouvelle version datée seulement si la note a vraiment changé. Toutes les versions sont gardées, sauf si tu fixes une limite (`--garder`), et les sauvegardes des notes supprimées sont mises de côté, pas effacées.
- **Sait ce qui a changé.** Compte les traits de stylo ajoutés ou effacés page par page, le texte tapé, les PDF et les images. Les traits seulement remis à l'échelle par l'app pendant la synchro sont ignorés.
- **Lecture seule.** Ne modifie jamais tes notes.
- **Sauvegarde automatique** chaque semaine, via le Planificateur de tâches de Windows.
- **Un seul fichier, aucune dépendance.** Uniquement la bibliothèque standard de Python.

## Démarrage rapide

```powershell
pipx install git+https://github.com/tilio66/snotes
snotes            # ce qui a changé depuis la dernière sauvegarde
snotes sauver     # sauvegarde ce qui a changé
```

Il faut Windows 10 ou 11 avec **Samsung Notes pour Windows** synchronisé avec Samsung Cloud, et **Python 3.10+**. La commande ci-dessus demande aussi [pipx](https://pipx.pypa.io) et Git.

Au premier lancement, `snotes` pose trois questions (Entrée garde la valeur entre crochets) : le dossier de sauvegarde, les numéros des dossiers à suivre (`tout` = tous) et le nombre de versions à garder par note (`0` = toutes).

Sans pipx ni Git : télécharge le ZIP (**Code > Download ZIP**), extrais-le, lance `py snotes.py installer` dans ce dossier, puis ouvre un nouveau terminal. `installer` n'est pas testé avec le Python du Microsoft Store : préfère [python.org](https://www.python.org/downloads/).

## Commandes

| Commande | Rôle |
|---|---|
| `snotes etat` | Quelles notes ont changé depuis leur dernière sauvegarde, de combien, et s'il vaut la peine de sauvegarder. Commande par défaut. `--tout` liste aussi les notes à jour |
| `snotes details [filtre]` | Pages ajoutées ou supprimées, traits écrits ou effacés page par page, texte tapé, PDF et images |
| `snotes sauver [filtre]` | Crée une nouvelle version des notes qui ont changé. `--importants` ignore les petits changements, `--forcer` sauvegarde tout |
| `snotes versions <filtre>` | Versions sauvegardées d'une note |
| `snotes config` | Assistant, ou `--destination "D:\Backups"`, `--dossiers "Cours,Perso"` (dossiers de premier niveau, `tout` = tous), `--garder 5` (efface les plus anciennes, `0` = toutes) |
| `snotes auto activer` | Sauvegarde automatique chaque semaine (`--jour dimanche --heure 20:00`). Lance d'abord `snotes config`. Aussi `auto desactiver`, `auto statut` |

`[filtre]` est un morceau du nom ou du dossier d'une note, par exemple `snotes details chap3`.

## Sauvegardes

```
Backups/Samsung Notes/
├── Cours/Maths/Chap3/Cours/
│   ├── 2026-11-06_07h36.sdocx
│   └── 2026-11-13_18h02.sdocx          ← version suivante
├── _Supprimées dans Samsung Notes/…    ← notes supprimées dans l'app, mises de côté
├── _export_samsung_notes.json          ← suivi des sauvegardes
└── _journal_export.txt                 ← bilan de chaque sauvegarde
```

Chaque note a son dossier. Le nom du fichier porte la date de dernière modification de la note, pas celle de la sauvegarde.

Pour restaurer une note, ouvre le `.sdocx` : Samsung Notes l'importe comme nouvelle note.

Un changement est **important** à partir de 50 traits, de 5 % de l'écriture de la note ou de 100 caractères tapés, ou quand une page écrite, un PDF ou une image est ajouté ou retiré. Les seuils se règlent dans `%LOCALAPPDATA%\snotes\config.json`.

## Limites

- Le format de Samsung Notes n'est pas documenté : une mise à jour de l'app peut casser `snotes`. Il vérifie la structure et les médias de la note avant d'écrire et signale les échecs, mais ne peut pas repérer tout changement de format. Ouvre de temps en temps une sauvegarde pour vérifier.
- `snotes` ne voit que les notes déjà synchronisées sur le PC.
- Déplacer, redimensionner ou recolorier des traits, images ou formes existants n'est **pas détecté** : rien ne le distingue d'une remise à l'échelle par l'app. Si tu n'as fait que ça, lance `snotes sauver <note> --forcer`.
- Le texte tapé est comparé grâce à un cache en clair sur ce PC (`%LOCALAPPDATA%\snotes`). Sur un nouveau PC, des notes inchangées peuvent être sauvegardées une fois de plus.
- Les sauvegardes automatiques n'affichent aucune fenêtre. Vérifie-les avec `snotes auto statut`, ou dans `_journal_export.txt` (dans le dossier de sauvegarde, ou dans `%LOCALAPPDATA%\snotes` si le lecteur était absent).

## Désinstaller

```powershell
snotes auto desactiver     # d'abord, si tu as activé la sauvegarde automatique
pipx uninstall snotes      # inutile si tu as utilisé « installer »
```

Supprime ensuite `%LOCALAPPDATA%\snotes` (réglages et cache). Avec `installer`, retire aussi ce dossier de ton `Path` utilisateur. Tes sauvegardes ne sont pas touchées.

## Sous le capot

Fonctionnement interne : [format `.sdocx`](docs/FORMAT.md) · [mesure des changements](docs/MESURE.md). Tests : `py -m unittest discover -s tests`.

## Avertissement

Projet personnel, **non affilié à Samsung**. « Samsung Notes » est une marque de Samsung Electronics. `snotes` ne contient aucun code de Samsung : il lit des fichiers présents sur ton propre PC, à des fins d'interopérabilité et de sauvegarde.

## Licence

[MIT](LICENSE)
