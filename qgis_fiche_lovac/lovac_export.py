# -*- coding: utf-8 -*-
"""Exports CSV et PDF de la fiche, préférences d'export et flux des fonds de carte."""
import csv
import datetime
import html
import os
import re
import unicodedata

from qgis.PyQt.QtCore import QMarginsF, QRectF, QSettings, QStandardPaths, QSize
from qgis.PyQt.QtGui import QColor, QFont, QPageSize, QPainter, QPdfWriter, QTextDocument
from qgis.core import (
    Qgis, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeature,
    QgsFillSymbol, QgsGeometry, QgsMapRendererParallelJob, QgsMapSettings,
    QgsMarkerSymbol, QgsProject, QgsRasterLayer, QgsRectangle,
    QgsSingleSymbolRenderer, QgsVectorLayer,
)

from .lovac_utils import evaluer_ligne, journaliser, nom_commune, proprietaires

CLE_FLUX_PDF = "plugin_lovac_info/wms_uri"
CLE_FLUX_VUE = "plugin_lovac_info/vue_uri"
WMS_URI_DEFAUT = (
    "crs=EPSG:3857&format=image/jpeg&layers=ORTHOIMAGERY.ORTHOPHOTOS&styles="
    "&url=https://data.geopf.fr/wms-r"
)
PDF_URI_DEFAUT = WMS_URI_DEFAUT
VUE_URI_DEFAUT = WMS_URI_DEFAUT
DPI_CARTE = 150


# ------------------------------------------------------------------------------
# Flux du fond de la vue aérienne
# ------------------------------------------------------------------------------
def _flux(cle, defaut):
    v = QSettings().value(cle, defaut)
    return str(v if v is not None else "").strip()


def uri_flux_pdf():
    """Flux de repli du fond de carte PDF (vide = aucun)."""
    return _flux(CLE_FLUX_PDF, PDF_URI_DEFAUT)


def uri_flux_vue():
    """Flux du fond de la fenêtre « Vue aérienne » (vide = aucun)."""
    return _flux(CLE_FLUX_VUE, VUE_URI_DEFAUT)


def enregistrer_flux(pdf=None, vue=None):
    st = QSettings()
    if pdf is not None:
        st.setValue(CLE_FLUX_PDF, (pdf or "").strip())
    if vue is not None:
        st.setValue(CLE_FLUX_VUE, (vue or "").strip())


def _parametre(cle, defaut, conv, mini=None, maxi=None):
    v = QSettings().value(f"{CLE_EXPORT}/{cle}", defaut)
    try:
        x = conv(v)
    except (TypeError, ValueError):
        return defaut
    if mini is not None:
        x = max(mini, x)
    if maxi is not None:
        x = min(maxi, x)
    return x


def marge_carte():
    return _parametre("marge", 0.20, float, 0.0, 5.0)


def opacite_ortho():
    return _parametre("opacite_ortho", 0.40, float, 0.0, 1.0)


def mots_ortho():
    brut = str(QSettings().value(f"{CLE_EXPORT}/mots_ortho",
                                 "ortho, aerien, aerial, imagery, photo, satellite, bdortho") or "")
    return tuple(m.strip().lower() for m in brut.split(",") if m.strip())


def enregistrer_parametres(marge=None, opacite=None, mots=None):
    st = QSettings()
    if marge is not None:
        st.setValue(f"{CLE_EXPORT}/marge", float(marge))
    if opacite is not None:
        st.setValue(f"{CLE_EXPORT}/opacite_ortho", float(opacite))
    if mots is not None:
        st.setValue(f"{CLE_EXPORT}/mots_ortho", ", ".join(m.strip() for m in mots.split(",") if m.strip()))


def tester_flux(uri):
    """(ok, message) : le flux répond-il ? (appel réseau bloquant, quelques secondes)"""
    if not (uri or "").strip():
        return False, "Aucun flux saisi."
    try:
        couche = QgsRasterLayer(uri.strip(), "test_flux_lovac", "wms")
        if couche.isValid():
            return True, "Flux accessible."
        detail = couche.error().summary() if couche.error() else ""
        return False, "Flux invalide ou inaccessible." + (f"\n{detail}" if detail else "")
    except Exception as err:
        return False, f"Flux invalide : {err}"


# ------------------------------------------------------------------------------
# Export CSV
# ------------------------------------------------------------------------------
def dossier_telechargements():
    chemin = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation)
    return chemin or os.path.expanduser("~")


def _nettoyer_nom(texte):
    texte = unicodedata.normalize("NFKD", texte or "").encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Za-z0-9_-]+", "_", texte).strip("_")


def nom_fichier_defaut(ctx):
    e = ctx.entite()
    ident = _nettoyer_nom(e.premier(["ff_idlocal", "invariant"]) or "")
    if len(ctx.entites) > 1 or not ident:
        ident = "selection"
    nom = f"lovac_{ctx.mode}_{ident}_{datetime.date.today():%Y%m%d}.csv"
    return os.path.join(dossier_telechargements(), nom)


def _entete_csv(ligne):
    unite = ligne["unite"].strip()
    return f"{ligne['label']} ({unite})" if unite else ligne["label"]


def _valeur_csv(entite, ligne):
    """Valeur brute (sans unité ni mise en forme) d'une ligne d'export, '' si vide."""
    champs = ligne["champs"]
    if champs == ["__duree_vacance__"]:
        return _duree_vacance(entite.premier(["debutvacance"]))
    if champs == ["__nom_commune__"]:
        return nom_commune(entite) or ""
    valeurs = []
    for c in champs:
        v = entite.get(c)
        if v is not None and v not in valeurs:
            valeurs.append(v)
    return ligne["sep"].join(valeurs)


def _colonne_presente(entites, ligne):
    if ligne["champs"][0].startswith("__"):
        return True
    return any(e.existe(c) for e in entites for c in ligne["champs"])


MSG_ANONYME_EXPORT = "Propriétaire anonymisé"


def noms_proprietaires(entite):
    """(noms, anonymes) : noms lisibles des propriétaires et présence de droits anonymisés."""
    pros = proprietaires(entite)
    noms = [p.premier(["ff_ddenom", "cer_nom_usage"], ignorer_anonyme=True) for p in pros]
    noms = [str(n) for n in noms if n]
    return noms, bool(pros) and not noms


def exporter_csv(ctx, chemin):
    """Écrit une ligne par logement sous le clic, avec les mêmes champs que la fiche PDF
    (réglages Export), plus les propriétaires si cette option est activée.
    Retourne le nombre de lignes."""
    entites = ctx.entites
    if not entites:
        return 0
    colonnes = [lg for lg in champs_export(ctx) if _colonne_presente(entites, lg)]
    avec_pro = export_proprietaires_actifs() and ctx.mode in ("fil", "exh")
    maximum = export_max_proprietaires()
    with open(chemin, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow([_entete_csv(lg) for lg in colonnes] + (["Propriétaires"] if avec_pro else []))
        for e in entites:
            ligne = [_valeur_csv(e, lg) for lg in colonnes]
            if avec_pro:
                noms, anonymes = noms_proprietaires(e)
                texte = " | ".join(noms[:maximum]) if noms else (
                    MSG_ANONYME_EXPORT if anonymes else "")
                if len(noms) > maximum:
                    texte += f" | … et {len(noms) - maximum} autre(s)"
                ligne.append(texte)
            w.writerow(ligne)
    return len(entites)


# ------------------------------------------------------------------------------
# Fiche PDF et préférences d'export
# ------------------------------------------------------------------------------
CLE_EXPORT = "plugin_lovac_info/export"


def champs_export_desactives():
    v = QSettings().value(f"{CLE_EXPORT}/champs_masques", [])
    return set(v or [])


def enregistrer_champs_export(desactives):
    QSettings().setValue(f"{CLE_EXPORT}/champs_masques", sorted(desactives))


def export_proprietaires_actifs():
    return bool(QSettings().value(f"{CLE_EXPORT}/proprietaires", True, type=bool))


def export_max_proprietaires():
    try:
        return max(0, min(100, int(QSettings().value(f"{CLE_EXPORT}/max_proprietaires", 8))))
    except (TypeError, ValueError):
        return 8


def enregistrer_options_export(proprietaires=None, maximum=None):
    st = QSettings()
    if proprietaires is not None:
        st.setValue(f"{CLE_EXPORT}/proprietaires", bool(proprietaires))
    if maximum is not None:
        st.setValue(f"{CLE_EXPORT}/max_proprietaires", int(maximum))


# Liste volontairement courte et stable : 13 informations maximum, communes au CSV et au PDF.
# La date et la durée de vacance font partie de la sélection, comme les autres lignes.
def _ligne_pdf(label, champs, unite=""):
    return {"label": label, "champs": champs, "unite": unite, "sep": " — ",
            "sens": False, "num": False, "zv": False, "mapping": None}


CHAMPS_EXPORT_PDF = [
    _ligne_pdf("Numéro invariant du local", ["invariant"]),
    _ligne_pdf("Commune", ["__nom_commune__"]),
    _ligne_pdf("Adresse complète", ["ban_result_label", "libvoie"]),
    _ligne_pdf("Nature du local", ["nature"]),
    _ligne_pdf("Surface des pièces d'habitation", ["ff_stoth"], " m²"),
    _ligne_pdf("Nombre de pièces", ["ff_npiece_p2"]),
    _ligne_pdf("Année de construction", ["ff_jannath"]),
    _ligne_pdf("Occupation", ["ff_ccthp"]),
    _ligne_pdf("Valeur locative totale retenue", ["ff_dvltrt"]),
    _ligne_pdf("Susceptible TLV / THLV", ["potentiel_tlv_thlv"]),
    _ligne_pdf("Année de référence THLV / TLV", ["anrefthlv"]),
    _ligne_pdf("Année de début de vacance", ["debutvacance"]),
    _ligne_pdf("Durée de vacance", ["__duree_vacance__"]),
]

def champs_export(ctx=None):
    """Les 13 champs prédéfinis (CSV et PDF), selon les préférences utilisateur."""
    off = champs_export_desactives()
    return [lg for lg in CHAMPS_EXPORT_PDF if lg["label"] not in off]

def _duree_vacance(valeur):
    """Formate la durée écoulée depuis la date de début de vacance."""
    if valeur is None or str(valeur).strip() in ("", "NULL", "None"):
        return ""
    if isinstance(valeur, (datetime.date, datetime.datetime)):
        debut = valeur.date() if isinstance(valeur, datetime.datetime) else valeur
    else:
        texte_brut = str(valeur).strip()
        debut = None
        # Le dictionnaire Cerema définit debutvacance comme une année (ANVAC),
        # et non comme une date complète : on retient le 1er janvier de cette année.
        if re.fullmatch(r"20\d{2}", texte_brut):
            debut = datetime.date(int(texte_brut), 1, 1)
        texte = texte_brut[:10]
        for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%Y/%m/%d"):
            if debut is not None:
                break
            try:
                debut = datetime.datetime.strptime(texte, fmt).date()
                break
            except ValueError:
                pass
    if debut is None:
        return ""
    jours = max(0, (datetime.date.today() - debut).days)
    annees, reste = divmod(jours, 365)
    mois = reste // 30
    morceaux = []
    if annees:
        morceaux.append(f"{annees} an{'s' if annees > 1 else ''}")
    if mois or not annees:
        morceaux.append(f"{mois} mois")
    return " et ".join(morceaux)


def nom_fichier_defaut_pdf(ctx):
    return os.path.splitext(nom_fichier_defaut(ctx))[0] + ".pdf"


def _crs_source(layer):
    crs = layer.crs()
    return crs if crs.isValid() else QgsCoordinateReferenceSystem("EPSG:2154")


def _raster_ortho_projet():
    mots = mots_ortho()
    candidats = [c for c in QgsProject.instance().mapLayers().values()
                 if isinstance(c, QgsRasterLayer) and c.isValid()
                 and any(m in c.name().lower() for m in mots)]
    # Les couches visibles sont prioritaires.
    def visible(c):
        n = QgsProject.instance().layerTreeRoot().findLayer(c.id())
        return bool(n and n.isVisible())
    candidats.sort(key=lambda c: 0 if visible(c) else 1)
    return candidats[0] if candidats else None


def construire_carte_pdf(ctx):
    """Construit une mini-carte centrée sur la géométrie du local avec fond aérien."""
    entite = ctx.entite()
    layer = getattr(entite, "layer", None)
    feat = getattr(entite, "feat", None)
    if layer is None or feat is None or not layer.isSpatial():
        return None, "Géométrie indisponible"
    geom = feat.geometry()
    if geom is None or geom.isNull() or geom.isEmpty():
        return None, "Géométrie indisponible"

    projet = QgsProject.instance()
    crs_c = projet.crs()
    if not crs_c.isValid():
        crs_c = QgsCoordinateReferenceSystem("EPSG:2154")
    try:
        geom = QgsGeometry(geom)
        crs_src = _crs_source(layer)
        if crs_src != crs_c:
            transfo = QgsCoordinateTransform(crs_src, crs_c, projet)
            if geom.transform(transfo) != Qgis.GeometryOperationResult.Success:
                return None, "Reprojection de la géométrie impossible"
    except Exception:
        return None, "Reprojection de la géométrie impossible"

    rect = geom.boundingBox()
    dimension = max(rect.width(), rect.height())
    if dimension <= 0:
        centre = rect.center()
        demi = 0.0007 if crs_c.isGeographic() else 70.0
        rect = QgsRectangle(centre.x()-demi, centre.y()-demi,
                            centre.x()+demi, centre.y()+demi)
    else:
        marge = dimension * marge_carte()
        rect = QgsRectangle(rect.xMinimum()-marge, rect.yMinimum()-marge,
                            rect.xMaximum()+marge, rect.yMaximum()+marge)
    ratio = 1.75
    if rect.width() / max(rect.height(), 1e-12) < ratio:
        h = rect.height(); w = h * ratio
    else:
        w = rect.width(); h = w / ratio
    centre = rect.center()
    rect = QgsRectangle(centre.x()-w/2, centre.y()-h/2,
                        centre.x()+w/2, centre.y()+h/2)

    fond = _raster_ortho_projet()
    libelle = f"{fond.name()} (projet)" if fond is not None else ""
    temporaire = False
    if fond is None and uri_flux_pdf():
        try:
            test = QgsRasterLayer(uri_flux_pdf(), "Fond aérien LOVAC", "wms")
            if test.isValid():
                fond = test
                temporaire = True
                libelle = "Flux configuré"
        except Exception as err:
            # Le flux de repli est facultatif : on poursuit sans fond aérien.
            journaliser(f"Flux de repli du PDF inutilisable : {err}")

    # Copie de la géométrie dans une couche mémoire : aucun changement au projet.
    if geom.type() == Qgis.GeometryType.Point:
        symbole = QgsMarkerSymbol.createSimple({"name": "circle", "color": "255,145,0,255",
                                                "size": "4", "outline_color": "255,255,255,255",
                                                "outline_width": "0.7"})
        type_geom = "Point"
    elif geom.type() == Qgis.GeometryType.Line:
        from qgis.core import QgsLineSymbol
        symbole = QgsLineSymbol.createSimple({"line_color": "255,145,0,255", "line_width": "1.0"})
        type_geom = "LineString"
    else:
        symbole = QgsFillSymbol.createSimple({"color": "255,145,0,65",
                                              "outline_color": "220,110,0,255", "outline_width": "0.8"})
        type_geom = "Polygon"
    mem = QgsVectorLayer(type_geom, "Local sélectionné", "memory")
    mem.setCrs(crs_c)
    f = QgsFeature()
    g = QgsGeometry(geom)
    g.convertToSingleType()
    f.setGeometry(g)
    mem.dataProvider().addFeatures([f])
    mem.setRenderer(QgsSingleSymbolRenderer(symbole))

    couches = [mem] + ([fond] if fond is not None else [])
    ms = QgsMapSettings()
    ms.setLayers(couches)
    ms.setDestinationCrs(crs_c)
    ms.setOutputSize(QSize(1200, 650))
    ms.setOutputDpi(DPI_CARTE)
    ms.setExtent(rect)
    ms.setBackgroundColor(QColor(255, 255, 255))
    ms.setTransformContext(projet.transformContext())
    ancienne_opacite = None
    renderer = fond.renderer() if fond is not None else None
    if renderer is not None:
        try:
            ancienne_opacite = renderer.opacity()
            renderer.setOpacity(opacite_ortho())
        except Exception:
            ancienne_opacite = None
    try:
        job = QgsMapRendererParallelJob(ms)
        job.start(); job.waitForFinished()
        img = job.renderedImage()
    finally:
        if renderer is not None and ancienne_opacite is not None:
            renderer.setOpacity(ancienne_opacite)
            if not temporaire:
                fond.triggerRepaint()
    if img.isNull():
        return None, "Rendu cartographique impossible"
    return img, (libelle or "Aucun fond aérien disponible")


# Mise en page A4 reprise du modèle PDF de Fiche Fichier Foncier.
DPI_PDF = 200
PAGE_MARGE_MM = 10
LARGEUR_UTILE_MM = 190


def _px(mm):
    return mm * DPI_PDF / 25.4


def _doc_pdf(writer, html_txt, largeur_mm):
    doc = QTextDocument()
    doc.documentLayout().setPaintDevice(writer)
    doc.setDefaultFont(QFont("Arial", 9))
    doc.setTextWidth(_px(largeur_mm))
    doc.setHtml(html_txt)
    return doc


def _dessiner_doc_pdf(painter, doc, x_mm, y_mm):
    painter.save()
    painter.translate(_px(x_mm), _px(y_mm))
    doc.drawContents(painter)
    painter.restore()
    return doc.size().height() * 25.4 / DPI_PDF


def _html_champs_pdf(paires):
    """Tableau LOVAC à quatre cellules, identique au gabarit Fiche Fichier Foncier."""
    moitie = (len(paires) + 1) // 2
    lignes = []
    for i in range(moitie):
        gauche = paires[i]
        droite = paires[i + moitie] if i + moitie < len(paires) else ("", "")
        fond = "#f2f2f2" if i % 2 == 0 else "#ffffff"
        lignes.append(
            f"<tr bgcolor='{fond}'>"
            f"<td width='19%' style='color:#555'>{html.escape(str(gauche[0]))}</td>"
            f"<td width='31%'><b>{html.escape(str(gauche[1]))}</b></td>"
            f"<td width='19%' style='color:#555'>{html.escape(str(droite[0]))}</td>"
            f"<td width='31%'><b>{html.escape(str(droite[1]))}</b></td></tr>"
        )
    return ("<table width='100%' cellspacing='0' cellpadding='4'>"
            + "".join(lignes) + "</table>")


def exporter_pdf(ctx, chemin):
    """Produit une fiche PDF A4 avec la mise en page du plugin Fiche Fichier Foncier."""
    entite = ctx.entite()
    ident = entite.premier(["ff_idlocal", "invariant"]) or ""
    titre = ("Fiche logement vacant" if ctx.mode == "fil" else
             "Fiche local vacant" if ctx.mode == "exh" else "Fiche LOVAC")
    if ident:
        titre += f" {ident}"
    commune = nom_commune(entite) or ""

    paires = []
    debut = entite.premier(["debutvacance"])
    for ligne in champs_export(ctx):
        if ligne["champs"] == ["__duree_vacance__"]:
            valeur = _duree_vacance(debut)
            if valeur:
                paires.append((ligne["label"], valeur))
            continue
        if ligne["champs"] == ["__nom_commune__"]:
            valeur = nom_commune(entite)
            if valeur:
                paires.append((ligne["label"], str(valeur)))
            continue
        statut, valeur = evaluer_ligne(entite, ligne, True)
        if statut == "ok" and valeur:
            paires.append((ligne["label"], str(valeur)))

    writer = QPdfWriter(chemin)
    writer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
    writer.setResolution(DPI_PDF)
    writer.setPageMargins(QMarginsF(0, 0, 0, 0))
    writer.setTitle(titre)
    writer.setCreator("Fiche LOVAC (QGIS)")

    painter = QPainter(writer)
    if not painter.isActive():
        raise RuntimeError("Impossible de créer le fichier PDF.")
    try:
        x, y = PAGE_MARGE_MM, PAGE_MARGE_MM
        entete = (
            f"<div style='font-size:17pt'><b>{html.escape(titre)}</b></div>"
            f"<div style='font-size:11pt;color:#555'>{html.escape(str(commune))}</div>"
        )
        y += _dessiner_doc_pdf(
            painter, _doc_pdf(writer, entete, LARGEUR_UTILE_MM), x, y
        ) + 4

        image_carte, libelle_fond = construire_carte_pdf(ctx)
        if image_carte is not None:
            largeur_px = _px(LARGEUR_UTILE_MM)
            hauteur_px = largeur_px * image_carte.height() / max(1, image_carte.width())
            cible = QRectF(_px(x), _px(y), largeur_px, hauteur_px)
            painter.drawImage(cible, image_carte)
            y += hauteur_px * 25.4 / DPI_PDF + 1
            legende = "Point/emprise orange : local sélectionné (position indicative)"
            y += _dessiner_doc_pdf(
                painter,
                _doc_pdf(writer,
                         f"<div style='font-size:7pt;color:#666'>{html.escape(legende)}</div>",
                         LARGEUR_UTILE_MM),
                x, y
            ) + 3
        else:
            y += _dessiner_doc_pdf(
                painter,
                _doc_pdf(writer,
                         "<i style='color:#777'>Aucune géométrie disponible : pas de carte.</i>",
                         LARGEUR_UTILE_MM),
                x, y
            ) + 3

        y += _dessiner_doc_pdf(
            painter, _doc_pdf(writer, _html_champs_pdf(paires), LARGEUR_UTILE_MM), x, y
        ) + 4

        if export_proprietaires_actifs() and ctx.mode in ("fil", "exh"):
            maximum = export_max_proprietaires()
            noms, _anonymes = noms_proprietaires(entite)
            if noms:
                corps = "".join(f"<div>{html.escape(n)}</div>" for n in noms[:maximum])
                if len(noms) > maximum:
                    corps += f"<div><i>… et {len(noms) - maximum} autre(s)</i></div>"
            else:
                corps = "<i style='color:#777'>Aucun propriétaire renseigné.</i>"
            y += _dessiner_doc_pdf(
                painter,
                _doc_pdf(
                    writer,
                    f"<div style='font-size:10pt'><b>Propriétaires</b></div>{corps}",
                    LARGEUR_UTILE_MM
                ),
                x, y
            ) + 4

        pied = (
            "Données LOVAC — Cerema — généré le "
            f"{datetime.date.today().strftime('%d/%m/%Y')}"
        )
        _dessiner_doc_pdf(
            painter,
            _doc_pdf(writer,
                     f"<div style='font-size:7pt;color:#888'>{html.escape(pied)}</div>",
                     LARGEUR_UTILE_MM),
            x, 287
        )
    finally:
        painter.end()