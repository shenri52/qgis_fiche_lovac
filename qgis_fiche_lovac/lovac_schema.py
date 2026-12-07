# -*- coding: utf-8 -*-
"""
Classement des champs LOVAC (Cerema) par thème, pour les trois tables principales :
  - lovac_fil : logements privés vacants de plus de 2 ans
  - lovac_exh : table exhaustive des locaux vacants (mêmes champs que lovac_fil)
  - extff     : logements issus des Fichiers fonciers

Source : https://doc-datafoncier.cerema.fr/doc/lovac/

Dans lovac_fil / lovac_exh, les propriétaires sont « à plat » : jusqu'à six jeux de champs
suffixés _1 à _6 (ff_ddenom_1, ff_ccodro_1, …). Il n'y a pas de table propriétaires.

Chaque « ligne » affichée est décrite par R(libellé, champ1, champ2, ...) :
  - plusieurs champs sont combinés (ex. code + libellé) ;
  - unite  : suffixe ajouté (ex. " m²") ;
  - sens   : champ sensible (anonymisé dans les données publiques) ;
  - zv     : un 0 est considéré comme « vide » ;
  - mapping: traduction d'un code (appliquée au premier champ).
"""


def R(label, *champs, unite="", sep=" — ", sens=False, num=False, zv=False, mapping=None):
    return {
        "label": label,
        "champs": list(champs),
        "unite": unite,
        "sep": sep,
        "sens": sens,
        "num": bool(num or unite),
        "zv": zv,
        "mapping": mapping,
    }


def _norm(nom):
    return "".join(ch for ch in (nom or "").lower().strip() if ch.isalnum() or ch == "_")


# Champs techniques jamais affichés
CHAMPS_IGNORES = {
    "idpk", "fid", "ogc_fid", "gid", "geom", "geometry", "ban_geom", "geomrnb", "ff_geomrnb",
    "ff_geomloc", "ffgeomloc",
}

MAX_PROPRIETAIRES = 6      # lovac_fil / lovac_exh : propriétaires 1 à 6

# ------------------------------------------------------------------------------
# Modalités (doc Cerema)
# ------------------------------------------------------------------------------
DTELOC = {"1": "Maison", "2": "Appartement", "3": "Dépendance",
          "4": "Local commercial ou industriel"}
CTPDL = {"BND": "Bien non délimité", "CL": "Copropriété en lot",
         "CLV": "Copropriété en lot et en volume", "CV": "Copropriété en volume",
         "MP": "Multi-propriété", "TF": "Transparence fiscale"}
CCTHP = {
    "B": "Meublé à usage d'habitation (locations occasionnelles)",
    "D": "Division fiscale (TP) ou local démoli (TH)",
    "F": "Fonctionnaire logé", "G": "Occupation à titre gratuit",
    "L": "Occupation par un locataire", "N": "Dépendance non imposable",
    "P": "Occupation par le propriétaire", "R": "Artisan exonéré",
    "T": "Local imposé à la taxe professionnelle", "U": "Utilisation commune",
    "V": "Local vacant", "X": "Bail rural", "Z": "Indéterminé (vacance non confirmée)",
}
RPPO_RS = {
    "MR": "Acquisition récente", "NC": "Pas un logement d'habitation",
    "NO": "Non occupé par le propriétaire", "PM": "Propriétaire moral uniquement",
    "RPPO": "Résidence principale / propriétaire occupant", "RS": "Résidence secondaire",
    "INCONNU": "ccthp ou autre variable non renseignée",
}
DCAPEC2 = {"1": "Grand luxe", "2": "Luxe", "3": "Très confortable", "4": "Confortable",
           "5": "Assez confortable", "6": "Ordinaire", "7": "Médiocre", "8": "Très médiocre"}
CCOGRM = {
    "0": "Personnes morales non remarquables", "1": "État", "2": "Région",
    "3": "Département", "4": "Commune", "5": "Office HLM",
    "6": "Personnes morales représentant des sociétés", "7": "Copropriétaire",
    "8": "Associé", "9": "Établissements publics ou organismes assimilés",
}

# ==============================================================================
# lovac_fil / lovac_exh
# ==============================================================================
_COG = ("cog_2028", "cog_2027", "cog_2026", "cog_2025", "cog_2024", "cog_2023", "cog_2022")

LOGEMENT_SECTIONS = [
    ("Identification", [
        R("Numéro invariant du local", "invariant"),
        R("Identifiant du local", "ff_idlocal"),
        R("Identifiant du bâtiment", "ff_idbat"),
        R("Identifiant de la parcelle", "ff_idpar"),
        R("Identifiant de section", "ff_idsec"),
        R("Références cadastrales (section, plan)", "refcad"),
        R("Bâtiment / entrée / niveau / n° de local", "batloc"),
        R("Identifiant du bâtiment RNB", "rnb_id"),
        R("Score de l'appariement RNB", "rnb_id_score"),
        R("Millésime LOVAC", "annee"),
        R("Millésime des Fichiers fonciers", "ff_millesime"),
    ]),
    ("Localisation", [
        R("Commune", "commune", "libcom"),
        R("Identifiant de commune (INSEE)", "ff_idcom"),
        R("Code commune INSEE (COG)", *_COG),
        R("Intercommunalité", "intercommunalite"),
        R("Département", "ccodep"),
        R("Code DSF", "dir"),
        R("Code SIP", "sip"),
        R("Localisant X (Lambert / projection locale)", "ff_x", "ffx"),
        R("Localisant Y (Lambert / projection locale)", "ff_y", "ffy"),
        R("Localisant X (WGS 84)", "ff_x_4326"),
        R("Localisant Y (WGS 84)", "ff_y_4326"),
    ]),
    ("Adresse", [
        R("Adresse du local (n°, indice et voie)", "libvoie"),
        R("Numéro de l'adresse", "loc_num"),
        R("Code de la voie", "loc_voie"),
    ]),
    ("Adresse BAN (Base Adresse Nationale)", [
        R("Adresse complète", "ban_result_label"),
        R("Code postal", "ban_result_postcode"),
        R("Score de rapprochement (0 à 1)", "ban_result_score"),
        R("Identifiant BAN", "ban_result_id"),
        R("Distance localisant FF / point BAN", "distance_ban_ff", unite=" m"),
        R("Latitude BAN", "ban_latitude"),
        R("Longitude BAN", "ban_longitude"),
    ]),
    ("Caractéristiques du local", [
        R("Nature du local", "nature"),
        R("Type de copropriété", "ff_ctpdl", mapping=CTPDL),
        R("Surface des pièces d'habitation", "ff_stoth", unite=" m²"),
        R("Surface des parties d'évaluation", "ff_slocal", unite=" m²"),
        R("Nombre de pièces", "ff_npiece_p2"),
        R("Année de construction", "ff_jannath"),
        R("Nombre de baignoires", "ff_dnbbai", zv=True),
        R("Nombre de douches", "ff_dnbdou", zv=True),
        R("Nombre de WC", "ff_dnbwc", zv=True),
        R("Catégorie de classement cadastral", "ff_dcapec2", mapping=DCAPEC2),
        R("Contenance de la parcelle", "ff_dcntpa", unite=" m²"),
        R("Emprise du bâtiment RNB", "ff_rnb_emp", unite=" m²"),
    ]),
    ("Valeurs locatives", [
        R("Valeur locative (base 1970 / 1975 / 2012)", "vlcad"),
        R("Valeur locative révisée", "vl_revpro"),
        R("Valeur locative totale retenue", "ff_dvltrt"),
    ]),
]

VACANCE_SECTIONS = [
    ("Vacance", [
        R("Date de début de vacance", "debutvacance"),
        R("Historique de la vacance (1767)", "cer_h1767"),
        R("Occurrences du local dans le fichier 1767", "cer_local_occ"),
        R("Occupation (ccthp)", "ff_ccthp", mapping=CCTHP),
        R("Historique de l'occupation (ccthp)", "ffh_ccthp"),
        R("Affectation du local (H, F, S, A)", "aff"),
    ]),
    ("Taxation de la vacance (TLV / THLV)", [
        R("Susceptible TLV / THLV", "potentiel_tlv_thlv"),
        R("Année de référence THLV / TLV", "anrefthlv"),
        R("Taux TLV ou nombre d'années THLV", "txtlv"),
    ]),
]

MUTATION_SECTIONS = [
    ("Dernière mutation (Fichiers fonciers)", [
        R("Date de la dernière mutation", "anmutation"),
        R("Date de mutation (acte)", "ff_jdatat"),
        R("Historique des dates de mutation", "ffh_jdatat"),
    ]),
    ("Dernière mutation onéreuse (DV3F)", [
        R("Date de mutation", "dvf_datemut"),
        R("Identifiant de mutation", "dvf_idmutation"),
        R("Nature de la mutation", "dvf_libnatmut"),
        R("Prix ou évaluation déclarée", "dvf_valeurfonc", unite=" €"),
        R("Nombre de locaux ayant muté", "dvf_nblocmut"),
        R("Nombre de maisons / appartements", "dvf_nblog"),
        R("Vente en l'état futur d'achèvement (VEFA)", "dvf_vefa"),
        R("Typologie du bien", "dvf_codtypbien", "dvf_libtypbien"),
        R("Code « filtre »", "dvf_filtre"),
        R("Typologie du vendeur", "dvf_codtypprov"),
        R("Typologie de l'acheteur", "dvf_codtypproa"),
    ]),
]

PROPRIO_SYNTHESE_SECTIONS = [
    ("Propriétaire / gestionnaire", [
        R("Propriétaire (désignation corrigée)", "cer_propriétaire", "cer_proprietaire", sens=True),
        R("Gestionnaire (désignation corrigée)", "cer_gestionnaire", sens=True),
        R("Gestionnaire ou propriétaire (DGFiP)", "gestre_ppre", sens=True),
        R("Propriétaire (si gestionnaire)", "proprietaire", sens=True),
        R("Groupe de propriétaire", "groupe"),
        R("Compte propriétaire", "ff_idprocpte"),
        R("Nombre de droits de propriété", "ff_ndroit"),
    ]),
    ("Adresse du propriétaire ou du gestionnaire", [
        R("Adresse", "adresse1", "adresse2", "adresse3", "adresse4", sep=" / ", sens=True),
    ]),
]

# Un propriétaire (champs suffixés _1 à _6 dans la couche ; ici sans suffixe)
PROPRIO_N_SECTIONS = [
    ("Identité", [
        R("Dénomination", "ff_ddenom", sens=True),
        R("Nom d'usage", "cer_nom_usage", sens=True),
        R("Identifiant de personne (MAJIC)", "ff_idpersonne"),
        R("Identifiant du droit", "ff_idprodroit"),
        R("Date de naissance", "ff_jdatnss"),
        R("Lieu de naissance", "ff_dldnss"),
        R("Numéro SIREN", "ff_dsiren"),
    ]),
    ("Droit", [
        R("Code du droit réel ou particulier", "ff_ccodro"),
    ]),
    ("Personne morale", [
        R("Groupe de personne morale", "ff_ccogrm", mapping=CCOGRM),
        R("Classification niveau 2", "ff_catpro2txt"),
        R("Classification niveau 3", "ff_catpro3"),
    ]),
    ("Localisation et adresse", [
        R("Localisation généralisée", "ff_locprop"),
        R("Adresse", "cer_ff_adresse", sens=True),
    ]),
]

# Champs de base d'un propriétaire (pour repérer les propriétaires présents)
PROPRIO_N_CLES = ("ff_ddenom", "cer_nom_usage", "ff_idpersonne", "ff_idprodroit", "ff_ccodro")

# ==============================================================================
# extff (un seul propriétaire, champs non suffixés)
# ==============================================================================
EXTFF_LOGEMENT_SECTIONS = [
    ("Identification", [
        R("Identifiant du local", "ff_idlocal"),
        R("Identifiant du bâtiment", "ff_idbat"),
        R("Identifiant de la parcelle", "ff_idpar"),
        R("Identifiant de section", "ff_idsec"),
        R("Identifiant du bâtiment RNB", "ff_rnb_id"),
        R("Score de l'appariement RNB", "ff_rnb_id_score"),
        R("Millésime des Fichiers fonciers", "ff_millesime"),
    ]),
    ("Localisation et adresse", [
        R("Commune (INSEE)", "ff_idcom"),
        R("Département", "ff_ccodep"),
        R("Adresse", "ff_dnvoiri", "ff_dindic", "ff_dvoilib", sep=" "),
        R("Code RIVOLI de la voie", "ff_ccoriv"),
    ]),
    ("Caractéristiques du local", [
        R("Type de local", "ff_dteloc", mapping=DTELOC),
        R("Type de copropriété", "ff_ctpdl", mapping=CTPDL),
        R("Surface des pièces d'habitation", "ff_stoth", unite=" m²"),
        R("Surface des parties d'évaluation", "ff_slocal", unite=" m²"),
        R("Nombre de pièces", "ff_npiece_p2"),
        R("Année de construction", "ff_jannath"),
        R("Nombre de baignoires", "ff_dnbbai", zv=True),
        R("Nombre de douches", "ff_dnbdou", zv=True),
        R("Nombre de WC", "ff_dnbwc", zv=True),
        R("Catégorie de classement cadastral", "ff_dcapec2", mapping=DCAPEC2),
        R("Contenance de la parcelle", "ff_dcntpa", unite=" m²"),
        R("Valeur locative totale retenue", "ff_dvltrt"),
    ]),
    ("Occupation", [
        R("Occupation (ccthp)", "ff_ccthp", mapping=CCTHP),
        R("Résidence principale / secondaire", "ff_rppo_rs", mapping=RPPO_RS),
    ]),
    ("Mutation", [
        R("Date de mutation (acte)", "ff_jdatat"),
    ]),
]

EXTFF_PROPRIO_SECTIONS = [
    ("Propriétaire", [
        R("Nombre de droits de propriété", "ff_ndroit"),
        R("Dénomination", "ff_ddenom", sens=True),
        R("Identifiant de personne (MAJIC)", "ff_idpersonne"),
        R("Date de naissance", "ff_jdatnss"),
    ]),
    ("Personne morale", [
        R("Groupe de personne morale", "ff_ccogrm", mapping=CCOGRM),
        R("Classification niveau 2", "ff_catpro2txt", "ff_catpro2"),
        R("Classification niveau 3", "ff_catpro3"),
        R("Localisation généralisée", "ff_locprop"),
    ]),
]

# ==============================================================================
# Onglets par type de table
# ==============================================================================
_SECTIONS_CARACTERISTIQUES = [s for s in LOGEMENT_SECTIONS if s[0] == "Caractéristiques du local"]
_SECTIONS_VALEUR_LOCATIVE = [s for s in LOGEMENT_SECTIONS if s[0] == "Valeurs locatives"]
_SECTIONS_LOGEMENT = [s for s in LOGEMENT_SECTIONS
                      if s[0] not in ("Caractéristiques du local", "Valeurs locatives")]

ONGLETS = {
    "fil": [
        ("Logement", _SECTIONS_LOGEMENT),
        ("Caractéristiques du logement", _SECTIONS_CARACTERISTIQUES),
        ("Vacance", VACANCE_SECTIONS),
        ("Valeur locative", _SECTIONS_VALEUR_LOCATIVE),
        ("Mutations", MUTATION_SECTIONS),
    ],
    "extff": [
        ("Logement", EXTFF_LOGEMENT_SECTIONS),
        ("Propriétaire", EXTFF_PROPRIO_SECTIONS),
    ],
}
ONGLETS["exh"] = ONGLETS["fil"]

# Portée des réglages (champs décochés) : fil et exh partagent le même jeu de champs
SCOPE_PAR_MODE = {"fil": "lovac", "exh": "lovac", "extff": "extff"}

# Champs réglables dans les réglages : scope -> [(onglet, sections)]
FICHE_REGLABLES = {
    "lovac": [(n, s) for n, s in ONGLETS["fil"]]
             + [("Propriétaires (synthèse)", PROPRIO_SYNTHESE_SECTIONS)],
    "lovac_proprio": [("Détail d'un propriétaire", PROPRIO_N_SECTIONS)],
    "extff": [(n, s) for n, s in ONGLETS["extff"]],
}

TITRES_MODE = {
    "fil": "lovac_fil — logements privés vacants de plus de 2 ans",
    "exh": "lovac_exh — locaux vacants (exhaustif)",
    "extff": "extff — logements des Fichiers fonciers",
}
NOMS_COURTS = {"fil": "Logement vacant", "exh": "Local vacant", "extff": "Logement Fichiers fonciers"}


def _champs(sections):
    res = set()
    for _titre, lignes in sections:
        for lg in lignes:
            res.update(_norm(c) for c in lg["champs"])
    return res


def _champs_proprios():
    """Noms normalisés de tous les champs propriétaires suffixés (_1 à _6, variantes)."""
    res = set()
    for base in _champs(PROPRIO_N_SECTIONS):
        for i in range(1, MAX_PROPRIETAIRES + 1):
            res.update({f"{base}_{i}", f"{base}{i}"})
    for i in range(1, MAX_PROPRIETAIRES + 1):       # cer_ff-adresse_N (tiret dans la doc)
        res.update({f"cer_ffadresse_{i}", f"cer_ffadresse{i}"})
    return res


CHAMPS_CONNUS = {
    "fil": _champs(LOGEMENT_SECTIONS) | _champs(VACANCE_SECTIONS) | _champs(MUTATION_SECTIONS)
           | _champs(PROPRIO_SYNTHESE_SECTIONS) | _champs_proprios(),
    "extff": _champs(EXTFF_LOGEMENT_SECTIONS) | _champs(EXTFF_PROPRIO_SECTIONS),
}
CHAMPS_CONNUS["exh"] = CHAMPS_CONNUS["fil"]
