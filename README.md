# Fiche LOVAC

Extension QGIS de consultation des données **LOVAC du Cerema** (logements vacants). Un clic sur la carte ouvre la fiche d'un logement ou d'un local vacant.

- **Données de référence :** <https://doc-datafoncier.cerema.fr/doc/lovac/>
- **Dépôt GitHub :** <https://github.com/shenri52/qgis_fiche_lovac>
- **Compatibilité :** QGIS 3.34 et versions ultérieures, y compris QGIS 4.
- **Licence :** GPL v2 (voir `LICENSE`).

## Tables utilisées

Les trois tables sont indépendantes. Il n'y a pas de table propriétaires : les propriétaires sont lus dans les colonnes de chaque table.

| Table | Contenu | Outil |
|---|---|---|
| `lovac_fil` | Logements privés vacants depuis plus de 2 ans | Logement vacant |
| `lovac_exh` | Locaux vacants, table exhaustive | Local vacant |
| `extff` | Logements issus des Fichiers fonciers | Logement FF |

Chaque table doit avoir une géométrie. Au moins une des trois suffit pour charger.

## Installation

1. Télécharger l'archive ZIP de la dernière version publiée sur le dépôt GitHub.
2. Dans QGIS : **Extensions → Installer/Gérer les extensions → Installer depuis un ZIP**.
3. Sélectionner l'archive et valider. La barre d'outils **Fiche LOVAC** apparaît (les mêmes actions sont dans le menu Extensions).

## Utilisation

1. **Importer les couches LOVAC** avec le premier bouton de la barre d'outils.
2. Activer l'outil voulu (logement vacant, local vacant ou logement FF), puis cliquer sur la carte.
3. Consulter la fiche. Quand plusieurs logements se trouvent sous le clic, un sélecteur et les boutons Précédent / Suivant permettent de passer de l'un à l'autre.

### Importer les couches

L'assistant charge les couches depuis :

- une **connexion PostgreSQL** déjà enregistrée dans QGIS (le plugin ne la modifie pas et ne modifie aucune donnée) ;
- un ou plusieurs **fichiers GeoPackage**, qui ne sont pas modifiés non plus.

Les tables sont reconnues par leur nom, y compris avec préfixe ou suffixe (`lovac_fil_2025`, `exh_2025`…), puis, pour un GeoPackage, par leurs champs. Les tables statistiques communales sont ignorées. Quand une table PostgreSQL comporte plusieurs colonnes géométriques, le plugin retient `geom` en priorité.

Le **millésime** est lu dans le nom des tables quand il est unique, sinon à saisir (quatre chiffres, ex. 2025). Les couches sont regroupées dans un groupe portant ce millésime. Une couche déjà présente dans le projet depuis la même source n'est pas rechargée.

Les couches de la même table qui se retrouvent avec le même libellé reçoivent automatiquement le nom de leur table (puis celui du fichier GeoPackage) entre crochets, pour rester distinguables dans le projet.

### Utiliser des couches non importées par le plugin

L'import par l'assistant n'est pas obligatoire. Le plugin cherche les couches du projet par leur rôle mémorisé, puis par leur nom ou leurs champs. Les tables `lovac_fil` et `lovac_exh` ayant la même structure, leurs champs ne suffisent pas à les distinguer.

Quand un outil ne trouve aucune couche, le plugin propose d'**associer une couche du projet** à la table voulue (les couches les plus plausibles sont proposées en premier). L'association se consulte et se modifie dans **Réglages → Liaison des données**.

Le rôle (`fil`, `exh` ou `extff`) est mémorisé sur la couche, donc **enregistré dans le projet QGIS** : il n'affecte pas les autres projets. Pensez à enregistrer le projet après une association. Aucune correspondance champ par champ n'est faite : la fiche affiche les champs qu'elle reconnaît, les autres vont dans l'onglet dédié.

### Fiches

- **Logement vacant** (`lovac_fil`) et **Local vacant** (`lovac_exh`) : logement, vacance, propriétaires 1 à 6, mutations et DV3F.
- **Logement FF** (`extff`) : logement et propriétaires issus des Fichiers fonciers.

Les onglets sans donnée sont masqués. Les champs absents du dictionnaire sont regroupés dans un onglet dédié. Des boutons ouvrent la documentation (présentation de LOVAC et documentation de la table).

### Vue aérienne

Le bouton **Vue aérienne** ouvre une mini-carte QGIS centrée sur le logement. Le fond IGN est utilisé par défaut ; le flux est modifiable dans les réglages.

### Exports

Le CSV et le PDF reposent sur les mêmes 13 informations prédéfinies, que l'on coche ou décoche dans Réglages → Export (dont la date et la durée de vacance).

- **Export CSV** : une ligne par logement sous le clic, avec ces champs et, si l'option est activée, les propriétaires dans une colonne (séparés par ` | `).
- **Fiche PDF** : fiche A4 avec ces champs, une carte et, si l'option est activée, la liste des propriétaires. Le PDF s'ouvre automatiquement après sa création.

Pour `lovac_fil` et `lovac_exh`, les propriétaires sont les droits 1 à 6 ; pour `extff`, c'est le propriétaire unique porté par chaque ligne. La durée de vacance est approximative, car le Cerema ne fournit que l'année de début : elle s'affiche par exemple « depuis 2020 (environ 6 ans) ».

Le fond de carte du PDF est, par ordre de priorité, une orthophoto déjà chargée dans le projet, puis le flux de repli défini dans les réglages.

### Réglages

- masquer les champs vides, afficher les noms techniques ;
- choisir les informations affichées dans les fiches `lovac_fil` / `lovac_exh`, la sous-fiche Propriétaire et la fiche `extff` ;
- choisir les champs de l'export (CSV et PDF), les propriétaires et la carte du PDF ;
- configurer les flux de fond de carte du PDF et de la vue aérienne ;
- lier les tables LOVAC à des couches du projet (onglet *Liaison des données*).

Les préférences sont enregistrées dans le profil QGIS de l'utilisateur et conservées entre les sessions ; elles sont communes à tous les projets. Seule la liaison des données est propre au projet ouvert.

## Données et confidentialité

Les données LOVAC contiennent des informations sur les propriétaires. Le plugin est destiné aux données LOVAC non anonymisées (hors open data). L'export CSV peut inclure les noms des propriétaires : décochez l'option dans Réglages → Export pour les exclure.

L'accès, la conservation et l'utilisation des données doivent respecter les conditions de mise à disposition du Cerema et la réglementation sur les données personnelles.

## Liens

- [Présentation de LOVAC – Cerema](https://datafoncier.cerema.fr/lovac)
- [Documentation LOVAC – Cerema](https://doc-datafoncier.cerema.fr/doc/lovac/)
- [Dépôt et historique du projet](https://github.com/shenri52/qgis_fiche_lovac)
- [Signaler un problème](https://github.com/shenri52/qgis_fiche_lovac/issues)
- [Fiche Fichier Foncier](https://github.com/shenri52/qgis_plugin_info_ff) : plugin équivalent pour les Fichiers fonciers.

## Historique

### 1.0.0
- Import PostgreSQL ou GeoPackage des trois tables (`lovac_fil`, `lovac_exh`, `extff`), avec libellés de couches toujours uniques.
- Une fiche par table (logement, vacance, propriétaires, mutations et DV3F).
- Liaison manuelle d'une couche du projet à une table, proposée quand aucune couche n'est reconnue et modifiable dans les réglages ; elle est enregistrée dans le projet.
- Vue aérienne, export CSV et fiche PDF, avec les mêmes champs réglables.
- Réglages des champs affichés et exportés ; fenêtre toujours contenue dans l'écran.
