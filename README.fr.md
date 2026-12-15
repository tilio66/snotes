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

Samsung Notes n'a ni API ni export en masse : tes notes manuscrites vivent dans une seule app, sur un seul compte. `snotes` en fait des fichiers `.sdocx` datés qui t'appartiennent, dans le dossier de ton choix (Google Drive, OneDrive, une clé USB), et te dit quand une sauvegarde vaut le coup.

## Points forts

- **De vrais `.sdocx`**, ouvrables dans Samsung Notes sur PC, tablette ou téléphone.
- **Des versions, jamais d'écrasement.** Une nouvelle version datée seulement si la note a vraiment changé. Les notes supprimées sont mises de côté, jamais effacées.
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

Il faut Windows 10 ou 11 avec **Samsung Notes pour Windows** synchronisé avec Samsung Cloud, et **Python 3.10+**. Au premier lancement, `snotes` demande où sauvegarder et quels dossiers suivre.

Sans pipx : `git clone https://github.com/tilio66/snotes`, puis `py snotes.py installer` dans le dossier.

## Commandes

| Commande | Rôle |
|---|---|
| `snotes etat` | Quelles notes ont changé depuis leur dernière sauvegarde, de combien, et s'il vaut la peine de sauvegarder. Commande par défaut. `--tout` liste aussi les notes à jour |
| `snotes details [filtre]` | Pages ajoutées ou supprimées, traits écrits ou effacés page par page, texte tapé, PDF et images |
| `snotes sauver [filtre]` | Crée une nouvelle version des notes qui ont changé. `--importants` ignore les petits changements, `--forcer` sauvegarde tout |
| `snotes versions <filtre>` | Versions sauvegardées d'une note |
| `snotes config` | Dossier de sauvegarde, dossiers suivis, versions gardées. Assistant, ou `--destination`, `--dossiers`, `--garder` |
| `snotes auto activer` | Sauvegarde automatique chaque semaine (`--jour dimanche --heure 20:00`). Aussi `auto desactiver`, `auto statut` |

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

Pour restaurer une note, ouvre le `.sdocx` : Samsung Notes l'importe comme nouvelle note.

Un changement est **important** à partir de 50 traits, de 5 % de l'écriture de la note ou de 100 caractères tapés, ou quand une page écrite, un PDF ou une image est ajouté ou retiré. Les seuils se règlent dans `%LOCALAPPDATA%\snotes\config.json`.

## Limites

- Le format de Samsung Notes n'est pas documenté : une mise à jour de l'app peut casser `snotes`. Il signale alors l'échec au lieu de produire un fichier douteux. Ouvre de temps en temps une sauvegarde pour vérifier.
- `snotes` ne voit que les notes déjà synchronisées sur le PC.
- Le détail du texte tapé n'est disponible qu'à partir de la deuxième sauvegarde d'une note.

Fonctionnement interne : [format `.sdocx`](docs/FORMAT.md) · [mesure des changements](docs/MESURE.md). Tests : `py -m unittest discover -s tests`.

## Avertissement

Projet personnel, **non affilié à Samsung**. « Samsung Notes » est une marque de Samsung Electronics. `snotes` ne contient aucun code de Samsung : il lit des fichiers présents sur ton propre PC, à des fins d'interopérabilité et de sauvegarde.

## Licence

[MIT](LICENSE)
