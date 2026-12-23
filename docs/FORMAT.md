# Fonctionnement interne

Notes de rétro-ingénierie, établies en comparant les fichiers de l'application Windows avec des exports officiels. Ce n'est pas une documentation de Samsung.

## Où l'application Windows range les notes

`%LOCALAPPDATA%\Packages\SAMSUNGELECTRONICSCoLtd.SamsungNotes_<id>\LocalState\`

| Élément | Contenu |
|---|---|
| `wdoc\<dossier>\` | Une note par dossier. En général, le nom est l'UUID de la note. Pour les notes importées, c'est le nom donné par la colonne `FilePath` de la base. |
| `Storage.sqlite` | Base SQLite (mode WAL). `NoteDB` contient les notes : `UUID`, `Title`, `RecommendedTitle`, `CategoryUUID`, `DeletedStatus` (0 = active, 2 = corbeille), `FilePath`, `LastModifiedAt` (ms), `StrippedContent` (texte tapé). `CategoryTreeDB` contient l'arbre des dossiers : `UUID`, `ParentUUID`, `DisplayName`. La racine est `uncategorized:///`, la corbeille `trash:///`. |
| `SPenSDK30\`, `Thumbnail\`, `RendererCache\`, `Logs\` | Espaces de travail, miniatures et caches |

Un dossier de note contient `note.note`, `pageIdInfo.dat`, `end_tag.bin`, un fichier `<uuid-page>.page` par page, et `media\` (`mediaInfo.dat` plus les médias).

## Fabriquer un `.sdocx` accepté par Samsung Notes

Un `.sdocx` est une archive ZIP **suivie d'une copie de `end_tag.bin` placée après la fin du ZIP**. Sans cette copie, l'app refuse le fichier (« corrompu ou non pris en charge »).

L'ordre des entrées reprend celui de l'export officiel :

1. `media/mediaInfo.dat`
2. les médias, dans l'ordre de `mediaInfo.dat`, **sans compression**
3. les pages, dans l'ordre de `pageIdInfo.dat` (compressées)
4. `pageIdInfo.dat`, `note.note`, `end_tag.bin`

Les fichiers de `wdoc` peuvent être utilisés tels quels. Pages et médias sont identiques octet pour octet à ceux d'un export officiel. Les métadonnées (`note.note`, `end_tag.bin`…) diffèrent légèrement (dates, largeur de page), mais l'app les accepte.

## Structures

**`end_tag.bin`** : `u16` taille (= longueur − 2), `u32` version de format (≥ 2034, 5500 aujourd'hui), puis les champs du document. Le fichier se termine par la signature ASCII `Document for S-Pen SDK`.

**`media/mediaInfo.dat`** : `u32` version (4000 ou 5500), `u16` nombre d'entrées. Chaque entrée : `u32` taille, puis `u32` id, `u16` longueur du nom, nom en UTF-16 (`<id>@<…>.<ext>`), empreinte SHA-256 du fichier en hexadécimal (64 octets ASCII), puis des champs divers. Le fichier se termine éventuellement par `EOFX`. Les fichiers `media\` absents de cette liste sont d'anciennes versions et sont ignorés.

**`pageIdInfo.dat`** : 32 octets d'en-tête d'intégrité, `u16` nombre de pages. Chaque page : `u16` longueur, UUID en UTF-16, 32 octets d'intégrité.

**`.page`** : `u32` position de la table des calques. La table contient `u16` nombre de calques, `u16` calque courant, puis pour chaque calque : `u32` taille de l'en-tête (incluse), l'en-tête, `u32` nombre d'objets, les objets, 32 octets d'intégrité. Un objet est formé de `u8` type, `u16` nombre d'enfants, `u32` taille déclarée D (≥ 32), D − 32 octets de contenu, 32 octets d'intégrité, puis les enfants. Types : 1 trait, 2 zone de texte, 3 image, 4 groupe, 7 forme, 8 ligne. Chaque page se termine 58 octets après le dernier calque.

## Identité des traits

Le contenu d'un objet contient son **UUID** en ASCII, précédé de `24 00` (longueur 36). Quand une note est enregistrée sur un appareil d'une autre largeur de page (1600 sur PC, 777 dans l'export), l'app **recalcule les coordonnées** des traits des pages chargées. Le contenu change, mais l'UUID reste le même. `snotes` compare donc les traits par UUID :

- **nouveau** : UUID absent de la sauvegarde ;
- **effacé** : UUID qui a disparu ;
- **recalculé** : même UUID, contenu différent. Ce cas est ignoré dans l'évaluation.

## Références

- [twangodev/sdocx](https://github.com/twangodev/sdocx) : outils Rust pour lire et convertir les `.sdocx`, qui a servi à comprendre la structure des pages
- [bxff/samsung-notes-format](https://github.com/bxff/samsung-notes-format) : décodage des traits en Python
