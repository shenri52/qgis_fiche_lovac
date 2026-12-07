# -*- coding: utf-8 -*-
"""Logique sans interface : détection des couches LOVAC, lecture des valeurs, réglages."""
import html
import re

from qgis.PyQt.QtCore import QDate, QDateTime, QSettings
from qgis.core import NULL, Qgis, QgsMessageLog, QgsProject, QgsVectorLayer

from . import lovac_schema as S
from .lovac_schema import CHAMPS_IGNORES


# ------------------------------------------------------------------------------
# Valeurs
# ------------------------------------------------------------------------------
def journaliser(message, niveau=None):
    """Écrit un message dans le journal de QGIS (onglet « Fiche LOVAC »)."""
    niveau = niveau if niveau is not None else Qgis.MessageLevel.Info
    QgsMessageLog.logMessage(str(message), "Fiche LOVAC", niveau)


def normaliser(nom):
    """Nom de champ / de couche simplifié pour les comparaisons."""
    return "".join(ch for ch in (nom or "").lower().strip() if ch.isalnum() or ch == "_")


def _est_null(val):
    """True si `val` est le NULL de QGIS (comparaison impossible = pas NULL)."""
    try:
        return bool(val == NULL)
    except (TypeError, ValueError):
        return False


def nettoyer(val):
    """Retourne une chaîne propre ou None si la valeur est vide / NULL."""
    if val is None or _est_null(val):
        return None
    if isinstance(val, QDateTime):
        return val.toString("dd/MM/yyyy HH:mm")
    if isinstance(val, QDate):
        return val.toString("dd/MM/yyyy")
    s = str(val).strip()
    if s == "" or s.upper() in ("NULL", "NONE", "NAN"):
        return None
    return s


def est_anonyme(valeur):
    """Reconnaît les valeurs d'anonymisation utilisées dans les Fichiers fonciers."""
    v = (valeur or "").strip().upper()
    # Dans les livraisons anonymisées du Cerema, le nom d'une personne
    # physique est remplacé par « X ». Certaines anciennes variantes utilisent XXX.
    return v == "X" or v.startswith("XXX") or "ANONYM" in v


def nom_commune(enreg):
    """Nom de la commune (pas le code INSEE).

    Priorité aux champs de libellé ; si seule une valeur « 69381 - LYON »
    (ou un code seul) est disponible, on retire le code INSEE du début.
    Retourne une chaîne ou None.
    """
    nom = enreg.premier(["libcom", "nomcom", "nom_commune"])
    if nom:
        return str(nom).strip() or None
    brut = enreg.premier(["idcomtxt", "commune", "ff_idcom"])
    if brut is None:
        return None
    s = str(brut).strip()
    m = re.match(r"^(\d[\dA-Ba-b]{4})\s*[-–—]\s*(.+)$", s)
    if m:
        s = m.group(2).strip()
    return s or None


def est_zero(valeur):
    try:
        return float(str(valeur).replace(",", ".")) == 0
    except ValueError:
        return False


def formater_nombre(s):
    try:
        x = float(s.replace(",", ".").replace("\u202f", "").replace(" ", ""))
    except ValueError:
        return s
    if x == int(x):
        return f"{int(x):,}".replace(",", "\u202f")
    return f"{x:,.2f}".replace(",", "\u202f").replace(".", ",")


class Enreg:
    """Une entité (ligne de table) avec accès insensible à la casse aux champs."""

    def __init__(self, feat, layer=None):
        self.feat = feat
        self.layer = layer
        self._reel = {}
        self._val = {}
        noms = feat.fields().names()
        for nom, val in zip(noms, feat.attributes()):
            cle = normaliser(nom)
            self._reel[cle] = nom
            self._val[cle] = nettoyer(val)

    def existe(self, champ):
        return normaliser(champ) in self._val

    def get(self, champ):
        return self._val.get(normaliser(champ))

    def premier(self, champs, ignorer_anonyme=False):
        for c in champs:
            v = self.get(c)
            if v is not None and not (ignorer_anonyme and est_anonyme(v)):
                return v
        return None

    def cles(self):
        return list(self._val.keys())

    def nom_reel(self, cle):
        return self._reel.get(cle, cle)


def evaluer_ligne(enreg, ligne, masquer_vides=True):
    """
    Calcule l'affichage d'une ligne du schéma.
    Retourne (statut, html) avec statut in {"ok", "anon", None}.
    Un champ sensible vide n'est pas « anonymisé » : il est simplement vide.
    """
    presents = [c for c in ligne["champs"] if enreg.existe(c)]
    if not presents:
        return None, None  # champ absent de la couche : on n'affiche rien

    valeurs, anonyme = [], False
    for c in presents:
        v = enreg.get(c)
        if v is None:
            continue
        if ligne["sens"] and est_anonyme(v):
            anonyme = True
            continue
        valeurs.append(v)

    if ligne["sens"] and anonyme and not valeurs:
        return "anon", None

    if ligne["zv"] and masquer_vides:
        valeurs = [v for v in valeurs if not est_zero(v)]

    uniques = []
    for v in valeurs:
        if v not in uniques:
            uniques.append(v)

    if not uniques:
        if masquer_vides:
            return None, None
        return "ok", "<span style='color:gray'>—</span>"

    if ligne["mapping"] and uniques[0] in ligne["mapping"]:
        uniques[0] = f"{uniques[0]} — {ligne['mapping'][uniques[0]]}"
    if ligne["num"]:
        uniques = [formater_nombre(v) for v in uniques]

    texte = ligne["sep"].join(html.escape(v) for v in uniques)
    if ligne["unite"]:
        texte += html.escape(ligne["unite"])
    return "ok", texte


def lignes_hors_schema(enreg, connus, masquer_vides=True):
    """Champs présents dans la couche mais absents du dictionnaire."""
    lignes = []
    for cle in enreg.cles():
        if cle in connus or cle in CHAMPS_IGNORES:
            continue
        if masquer_vides and enreg.get(cle) is None:
            continue
        lignes.append({
            "label": enreg.nom_reel(cle), "champs": [cle], "unite": "", "sep": " ",
            "sens": False, "num": False, "zv": False, "mapping": None,
        })
    return lignes


# ------------------------------------------------------------------------------
# Réglages d'affichage des fiches (champs décochés = masqués)
# ------------------------------------------------------------------------------
CLE_FICHE = "plugin_lovac_info/fiche"


CLE_AFFICHAGE = "plugin_lovac_info/affichage"


def _booleen(valeur, defaut):
    if valeur is None or valeur == "":
        return defaut
    return str(valeur).lower() not in ("false", "0")


def masquer_vides_defaut():
    """Masquer les champs vides dans les fiches (réglage commun aux fiches)."""
    return _booleen(QSettings().value(f"{CLE_AFFICHAGE}/masquer_vides", True), True)


def noms_champs_defaut():
    """Afficher les noms techniques des champs à côté des libellés."""
    return _booleen(QSettings().value(f"{CLE_AFFICHAGE}/noms_champs", False), False)


def enregistrer_affichage(masquer_vides, noms_champs):
    st = QSettings()
    st.setValue(f"{CLE_AFFICHAGE}/masquer_vides", bool(masquer_vides))
    st.setValue(f"{CLE_AFFICHAGE}/noms_champs", bool(noms_champs))


def cle_fiche(scope, titre_section, ligne):
    """Identifiant stable d'une ligne de fiche (fiche + rubrique + premier champ)."""
    return f"{scope}:{titre_section}:{ligne['champs'][0]}"


def champs_fiche_desactives(scope):
    brut = QSettings().value(f"{CLE_FICHE}/desactives_{scope}", "") or ""
    return {c for c in str(brut).split("|") if c}


def enregistrer_champs_fiche(scope, desactives):
    QSettings().setValue(f"{CLE_FICHE}/desactives_{scope}", "|".join(sorted(desactives)))


def filtrer_sections(scope, sections):
    """Retire des sections les lignes décochées dans les réglages (et les rubriques vides)."""
    off = champs_fiche_desactives(scope)
    if not off:
        return sections
    res = []
    for titre, lignes in sections:
        gardees = [lg for lg in lignes if cle_fiche(scope, titre, lg) not in off]
        if gardees:
            res.append((titre, gardees))
    return res


# ------------------------------------------------------------------------------
# Détection des couches
# ------------------------------------------------------------------------------
_RE_EXH = re.compile(r"(?:^|_)(?:lovac_)?exh(?:_|$)")
_RE_FIL = re.compile(r"(?:^|_)(?:lovac_)?fil(?:_|$)")
_RE_EXTFF = re.compile(r"(?:^|_)extff(?:_|$)")


def role_depuis_champs(champs, nom=""):
    """Classe une table LOVAC à partir de sa signature, puis de son nom court.

    Les noms de tables explicites priment. FIL/EXH partagent une grande partie du
    schéma ; une table anonyme ne peut donc pas toujours être distinguée par champs.
    """
    champs = {normaliser(n) for n in champs}
    nom = normaliser(nom)
    # Les marqueurs explicites du nom priment sur les signatures : plusieurs
    # champs FF sont également présents dans les extractions FIL/EXH.
    if _RE_FIL.search(nom):
        return "fil"
    if _RE_EXH.search(nom) or "exhaustif" in nom:
        return "exh"
    if _RE_EXTFF.search(nom):
        return "extff"
    # Ne reconnaître extff par signature que si plusieurs variables propres
    # à l'extraction FF sont présentes simultanément. Un seul champ commun
    # (ex. ff_dteloc ou ff_ccoriv) ne suffit pas.
    marqueurs_extff = {"ff_rppo_rs", "ff_dteloc", "ff_ccoriv"}
    if len(champs & marqueurs_extff) == len(marqueurs_extff):
        return "extff"
    # Dans les extractions SQL, cer_local_occ est une variable propre à FIL.
    if "cer_local_occ" in champs:
        return "fil"
    # FIL et EXH ont le même schéma métier dans les exports GeoPackage/CSV.
    # Sans nom de table ou rôle mémorisé, ne pas inventer une distinction.
    return None


CLE_ROLE = "plugin_lovac/role"
ROLES = ("fil", "exh", "extff")


def role_memorise(layer):
    """Rôle associé explicitement à la couche (importée par le plugin ou liée à la main)."""
    if not isinstance(layer, QgsVectorLayer):
        return None
    try:
        role = str(layer.customProperty(CLE_ROLE, "") or "").strip().lower()
    except Exception as err:
        journaliser(f"Rôle de la couche illisible : {err}", Qgis.MessageLevel.Warning)
        return None
    # Compatibilité avec les couches importées par les versions précédentes,
    # qui mémorisaient le nom de table (lovac_fil/lovac_exh) plutôt que le rôle.
    role = {"lovac_fil": "fil", "lovac_exh": "exh"}.get(role, role)
    return role if role in ROLES else None


def role_couche(layer):
    """'fil', 'exh', 'extff' ou None (rôle mémorisé, puis nom/source, puis champs)."""
    if not isinstance(layer, QgsVectorLayer) or not layer.isValid():
        return None
    # Le nom affiché est volontairement traduit (ex. « Local vacant ») :
    # le rôle mémorisé sur la couche évite de confondre FIL et EXH.
    role = role_memorise(layer)
    if role:
        return role
    source = " ".join((layer.name(), layer.source()))
    return role_depuis_champs(layer.fields().names(), source)


# ------------------------------------------------------------------------------
# Liaison manuelle d'une couche du projet à un rôle (enregistrée dans le .qgz)
# ------------------------------------------------------------------------------
def associer_couche(layer, role):
    """Lie la couche au rôle ; le rôle est mémorisé dans le projet QGIS courant."""
    if role not in ROLES:
        raise ValueError(f"Rôle inconnu : {role}")
    layer.setCustomProperty(CLE_ROLE, role)
    QgsProject.instance().setDirty(True)


def dissocier_couche(layer):
    """Retire la liaison explicite (la détection automatique reprend la main)."""
    if role_memorise(layer) is not None:
        layer.removeCustomProperty(CLE_ROLE)
        QgsProject.instance().setDirty(True)


def score_couche(layer, role):
    """Nombre de champs de la couche connus du dictionnaire du rôle."""
    connus = S.CHAMPS_CONNUS.get(role, set())
    return sum(1 for n in layer.fields().names() if normaliser(n) in connus)


def couches_vecteur_projet():
    """Couches vectorielles valides du projet, avec géométrie."""
    return [c for c in QgsProject.instance().mapLayers().values()
            if isinstance(c, QgsVectorLayer) and c.isValid() and c.isSpatial()]


def couches_candidates(role):
    """[(couche, score)] à proposer pour le rôle, la plus plausible en premier.

    Les couches déjà liées explicitement à un autre rôle sont écartées.
    """
    res = []
    for c in couches_vecteur_projet():
        autre = role_memorise(c)
        if autre is not None and autre != role:
            continue
        res.append((c, score_couche(c, role)))
    res.sort(key=lambda t: (-t[1], t[0].name().lower()))
    return res


def couches_du_role(role, visibles_d_abord=True):
    projet = QgsProject.instance()
    couches = [c for c in projet.mapLayers().values() if role_couche(c) == role]
    if visibles_d_abord:
        racine = projet.layerTreeRoot()

        def visible(couche):
            n = racine.findLayer(couche.id())
            return bool(n and n.isVisible())
        couches.sort(key=lambda c: 0 if visible(c) else 1)
    return couches


# ------------------------------------------------------------------------------
# Propriétaires « à plat » (lovac_fil / lovac_exh : champs suffixés _1 à _6)
# ------------------------------------------------------------------------------
class Proprio:
    """Vue d'un enregistrement sur le propriétaire n°i : ff_ddenom -> ff_ddenom_i."""

    def __init__(self, enreg, i):
        self.enreg = enreg
        self.i = i

    def _cle(self, champ):
        base = normaliser(champ)
        candidats = [f"{base}_{self.i}", f"{base}{self.i}"]
        if base == "cer_ff_adresse":           # la doc écrit parfois « cer_ff-adresse_N »
            candidats += [f"cer_ffadresse_{self.i}", f"cer_ffadresse{self.i}"]
        for c in candidats:
            if self.enreg.existe(c):
                return c
        return None

    def existe(self, champ):
        return self._cle(champ) is not None

    def get(self, champ):
        c = self._cle(champ)
        return self.enreg.get(c) if c else None

    def premier(self, champs, ignorer_anonyme=False):
        for c in champs:
            v = self.get(c)
            if v is not None and not (ignorer_anonyme and est_anonyme(v)):
                return v
        return None


def _valeur_proprietaire_renseignee(valeur):
    """Ignore les marqueurs de remplissage composés uniquement de `_`."""
    if valeur is None:
        return False
    return re.fullmatch(r"_+", str(valeur).strip()) is None


def proprietaires(enreg):
    """Liste les droits réellement renseignés, en tenant compte de ff_ndroit."""
    res = []
    attendu = None
    brut_ndroit = enreg.get("ff_ndroit")
    if brut_ndroit is not None:
        try:
            n = int(float(str(brut_ndroit).replace(",", ".")))
            if n >= 0:
                attendu = min(n, S.MAX_PROPRIETAIRES)
        except (TypeError, ValueError):
            pass
    if attendu == 0:
        return []
    for i in range(1, S.MAX_PROPRIETAIRES + 1):
        p = Proprio(enreg, i)
        if any(_valeur_proprietaire_renseignee(p.get(c)) for c in S.PROPRIO_N_CLES):
            res.append(p)
            if attendu is not None and len(res) >= attendu:
                break
    return res


# ------------------------------------------------------------------------------
# Contexte d'une fiche
# ------------------------------------------------------------------------------
class Contexte:
    """Logement(s) interrogé(s) dans UNE table (fil, exh ou extff)."""

    def __init__(self, mode, entites):
        self.mode = mode                    # 'fil', 'exh' ou 'extff'
        self.entites = entites              # [Enreg] (plusieurs logements possibles sous le clic)
        self.index = 0

    def entite(self):
        return self.entites[self.index]


def assembler_contexte(layer, feats, role):
    return Contexte(role, [Enreg(f, layer) for f in feats])