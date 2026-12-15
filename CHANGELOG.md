# Historique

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
- Sauvegardes versionnées et datées, sans jamais écraser ni effacer. Les notes renommées ou déplacées emmènent leurs versions, les notes supprimées sont mises de côté.
- Commandes `etat`, `details`, `sauver`, `versions`, `config`, `auto`, `installer`.
- Mesure des changements par traits de stylo, identifiés par leur UUID (les traits remis à l'échelle sont ignorés), et par caractères pour le texte tapé. Les PDF et images sont comptés à part.
- Reprise sans doublon après une sauvegarde interrompue.
