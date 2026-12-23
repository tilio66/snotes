# Historique

## 1.2.0 (2026-12-23)

Sauvegardes plus sûres :

- Les versions de deux notes ne peuvent plus se mélanger : note du même nom qu'un dossier, noms échangés, note supprimée puis recréée.
- `--garder` n'efface plus la version qui vient d'être écrite quand l'horloge recule (heure d'hiver, autre appareil).
- `config.json` ou fichier de suivi illisible, application vidée, lecteur absent : `snotes` s'arrête avec un message au lieu de repartir de zéro.
- Une dernière version abîmée n'empêche plus de sauvegarder la note, et les chemins de plus de 260 caractères fonctionnent.
- Les noms de fichiers lus dans une note ne peuvent plus désigner un fichier hors de cette note.

Échecs visibles :

- `etat` et `sauver` signalent un dossier suivi qui n'existe plus, au lieu d'annoncer que tout est à jour.
- `sauver` renvoie un code d'erreur en cas d'échec, et `auto statut` affiche le résultat de la dernière sauvegarde.

Installation :

- `installer` fonctionne avec un nom d'utilisateur accentué et ne modifie plus les variables contenues dans le `Path`.
- `auto activer` accepte aussi les jours en anglais, vérifie l'heure et demande une configuration existante.
- Une destination relative est enregistrée en chemin complet.

## 1.1.0 (2026-12-15)

- Installation avec `pipx install git+https://github.com/tilio66/snotes`.
- Tests de la mesure des changements et intégration continue sous Windows.
- README en anglais (version française : `README.fr.md`).
- `etat` : étiquettes colorées (à sauvegarder, petit chgt, nouvelle, déplacée, à jour), barre d'ampleur du changement, notes les plus modifiées en premier.
- `etat --tout` liste aussi les notes à jour.
- Les notes renommées ou déplacées sans autre changement sont signalées.
- Part des traits touchés affichée en nombre de traits et en encre.

## 1.0.0 (2026-11-13)

Première version.

- Reconstruction de vrais `.sdocx` à partir des fichiers de l'application Windows, avec la copie du tag placée après le ZIP.
- Sauvegardes versionnées et datées, sans jamais écraser (rien n'est effacé, sauf avec `--garder`). Les notes renommées ou déplacées emmènent leurs versions, les notes supprimées sont mises de côté.
- Commandes `etat`, `details`, `sauver`, `versions`, `config`, `auto`, `installer`.
- Mesure des changements par traits de stylo, identifiés par leur UUID (les traits remis à l'échelle sont ignorés), et par caractères pour le texte tapé. Les PDF et images sont comptés à part.
- Reprise sans doublon après une sauvegarde interrompue.
