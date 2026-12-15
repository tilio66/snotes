# Mesure des changements d'une note

Comment `snotes` décide qu'une note a changé, de combien, et si ça vaut une sauvegarde.
Ce document fixe l'**objectif**, les **décisions** (vérifiées sur de vraies notes) et ce
qu'il faut **couvrir** avant d'y toucher. Code concerné : `analyser_page`, `_compter`,
`_bilan_page`, `comparer`, `niveau` dans `snotes.py`.

## Objectif

Classer chaque note en **aucun / mineur / important** pour ne sauvegarder que ce qui le
mérite, et le faire sur ce qui compte vraiment : **l'écriture** (les traits de stylo) et le
**texte tapé**, pas la taille des fichiers (qu'un PDF importé fausse complètement).

Contrainte : ne jamais signaler comme « changement » un simple **redimensionnement par
l'app**, qui recalcule les coordonnées des traits sans que l'utilisateur ait rien écrit.

## Principe

1. **Chaque objet d'une page a un identifiant unique (UUID)**, lu dans ses premiers octets.
   Un trait est reconnu par son UUID, pas par son contenu.
   - **ajouté** : UUID présent maintenant, absent de la dernière sauvegarde ;
   - **effacé** : UUID qui a disparu ;
   - **recalculé** : même UUID, contenu différent → l'app a recalculé les coordonnées
     (redimensionnement). **Ignoré** (voir décision 1).
2. **Part de l'écriture touchée**, deux vues complémentaires :
   - `encre_pct` : en **octets** des traits (pondère par la taille, donc ≈ la longueur d'encre) ;
   - `pct_traits` : en **nombre** de traits ajoutés + effacés / (avant + ajoutés).
   Une **ampleur** `intensite` (0–100 %) = le maximum de ces deux, du taux de pages
   ajoutées/supprimées et du texte tapé (plancher à 70 % si un PDF/image est importé). Elle ne
   sert **qu'à l'affichage** (dégradé de couleur vert→orange→rouge, tri du plus modifié au
   premier), **jamais** à la classification aucun/mineur/important.
3. **Texte tapé** : comparé caractère par caractère (disponible dès la 2ᵉ sauvegarde, car le
   texte précédent est mis en cache).
4. **PDF et images importés** : comptés à part, jamais mêlés aux traits.
5. **Important** si l'un de ces seuils est atteint (`niveau`) :
   - une **page pleine** ajoutée ou supprimée, ou un **PDF/image** importé/retiré ;
   - **≥ `seuil_traits`** (défaut 50) traits ajoutés + effacés ;
   - des traits **et** `encre_pct ≥ `seuil_encre_pct`** (défaut 5 %) ;
   - **≥ `seuil_texte`** (défaut 100) caractères de texte tapé.
   Seuils réglables dans `%LOCALAPPDATA%\snotes\config.json`.

## Décisions, vérifiées sur de vraies notes (2026-11-27)

1. **Les traits « recalculés » sont ignorés — et ça doit le rester.** Mesuré sur une note
   ouverte sur un autre appareil : des pages entières montrent **des centaines de traits
   recalculés et zéro ajout** (ex. 623, 1006 sur une page). Les compter comme des retouches
   créerait des centaines de **fausses modifications** juste pour avoir consulté la note
   ailleurs. C'est pourquoi un même-UUID-contenu-différent n'est jamais compté.
   - Corollaire (angle mort assumé) : une **vraie retouche sur place** (recolorier, déplacer
     un trait sans ajout) ressemble à un recalcul et **n'est donc pas comptée**. Indissociable
     du redimensionnement sans décoder la géométrie des traits ; non fait, pour ne pas risquer
     les faux positifs ci-dessus. Le nombre de recalculés reste **affiché** dans `details`.
2. **L'UUID est cherché dans les 160 premiers octets** de l'objet. Vérifié : sur 540 000
   traits + images + formes des notes réelles, **0 objet** a son UUID au-delà. La limite ne
   provoque aucun repli sur empreinte, donc aucune fausse modification de ce fait.
3. **`encre_pct` mesure des octets, pas la longueur d'encre.** Choix assumé : approximation
   suffisante, sans décoder l'intérieur des traits. Limite connue : la partie fixe de chaque
   trait (UUID, métadonnées) **sur-pondère les petits traits**. Un `%` basé sur le nombre de
   points serait plus fidèle mais demande un décodeur de traits (dépendance/robustesse).

## Limites connues

- Retouches de traits sur place : non comptées (décision 1).
- `encre_pct` : proxy par octets (décision 3).
- Texte tapé : pas de détail à la 1ʳᵉ sauvegarde d'une note.
- **Reconnaissance de l'écriture manuscrite : absente en local** (base vérifiée : 0 note). On
  ne peut donc pas mesurer/chercher le contenu manuscrit, seulement les traits et le texte tapé.

## À couvrir avant toute modification

Toute évolution de la mesure doit être testée contre ces cas, avec de vraies notes :

- [ ] **Redimensionnement pur** (note ouverte sur un autre appareil) : doit rester **aucun
      changement**, même avec des centaines de traits recalculés.
- [ ] **Redimensionnement + ajout sur la même page** (cas « mélangé » réel) : seuls les
      **ajouts** comptent, pas les recalculés.
- [ ] **Ajout / effacement de traits** : comptés correctement, et `encre_pct` cohérent.
- [ ] **Page écrite ajoutée / supprimée** : classé **important**.
- [ ] **Page vide ajoutée** : comptée comme **changement**, classée **mineur** (rien d'écrit).
- [ ] **Recolorier / déplacer un trait** (même UUID, contenu différent) : **ignoré**, comme un
      redimensionnement (angle mort assumé, décision 1). Une note où l'on ne fait que ça reste
      « aucun changement ».
- [ ] **PDF ou image importé / retiré** : classé **important**, compté à part des traits.
- [ ] **Texte tapé** modifié : compté dès la 2ᵉ sauvegarde.
- [ ] **Note inchangée** : **aucun**, et sauvegarde non recréée.
- [ ] **Reprise après sauvegarde interrompue** : pas de doublon.

Règle d'or : une mesure qui transforme un simple redimensionnement en « changement » est un
**régression**, pas une amélioration. Vérifier sur les données avant de coder (cf. ce doc).
