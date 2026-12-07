# -*- coding: utf-8 -*-
"""Vue aérienne intégrée à QGIS (flux réglable, orthophoto IGN par défaut).

Mini-carte centrée sur le logement : zoom et déplacement sont volontairement bornés autour
de lui. Le fond est un flux WMS / WMTS / XYZ défini dans Réglages > Vue aérienne.
"""
import html

from qgis.PyQt.QtCore import Qt, QTimer
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtWidgets import (
    QApplication, QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout,
)
from qgis.core import (
    Qgis, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeature, QgsFillSymbol,
    QgsGeometry, QgsMarkerSymbol, QgsPointXY, QgsProject, QgsRasterLayer, QgsRectangle,
    QgsSingleSymbolRenderer, QgsVectorLayer,
)
from qgis.gui import QgsMapCanvas, QgsMapToolPan

from .lovac_export import uri_flux_vue
from .lovac_utils import journaliser

CRS_VUE = "EPSG:3857"
DEMI_COTE_MINI_M = 45         # demi-côté du cadrage pour un point (en mètres Web Mercator)
MARGE = 0.35                  # marge autour d'une emprise non ponctuelle
FACTEUR_ZOOM_AVANT = 5
FACTEUR_ZOOM_ARRIERE = 6
ECHELLE_MINI = 100
FACTEUR_DEPLACEMENT = 3
DEPLACEMENT_MINI_M = 150


def _borner(x, mini, maxi):
    return min(max(x, mini), maxi)


def _geometrie_valide(g):
    return g is not None and not g.isNull() and not g.isEmpty()


def _vers_vue(geom, crs_src, crs_vue):
    """Copie reprojetée de la géométrie (None si impossible)."""
    if not _geometrie_valide(geom):
        return None
    g = QgsGeometry(geom)
    try:
        if crs_src != crs_vue:
            ct = QgsCoordinateTransform(crs_src, crs_vue, QgsProject.instance())
            if g.transform(ct) != Qgis.GeometryOperationResult.Success:
                return None
    except Exception as err:
        journaliser(f"Vue aérienne : reprojection impossible ({err})")
        return None
    return g if _geometrie_valide(g) else None


def _symbole(geom, rouge):
    couleur, contour = ("230,30,30,255", "255,255,255,255") if rouge else \
        ("255,160,0,255", "255,255,255,255")
    if geom.type() == Qgis.GeometryType.Point:
        return QgsMarkerSymbol.createSimple({
            "name": "circle", "color": couleur, "size": "4.2" if rouge else "3",
            "outline_color": contour, "outline_width": "0.6"})
    return QgsFillSymbol.createSimple({
        "color": "230,30,30,60" if rouge else "255,160,0,50",
        "outline_color": couleur, "outline_width": "0.8"})


def _couche_memoire(geom, crs, rouge):
    gt = geom.type()
    type_ = ("MultiPoint" if gt == Qgis.GeometryType.Point
             else "MultiLineString" if gt == Qgis.GeometryType.Line else "MultiPolygon")
    layer = QgsVectorLayer(type_, "tmp_lovac", "memory")
    layer.setCrs(crs)
    g = QgsGeometry(geom)
    g.convertToMultiType()
    f = QgsFeature()
    f.setGeometry(g)
    layer.dataProvider().addFeatures([f])
    layer.setRenderer(QgsSingleSymbolRenderer(_symbole(geom, rouge)))
    return layer


class VueAerienneDialog(QDialog):
    """Mini-carte non modale centrée sur le logement ; zoom et déplacement bornés."""

    def __init__(self, parent, ctx):
        super().__init__(parent)
        crs = QgsCoordinateReferenceSystem(CRS_VUE)
        e = ctx.entite()
        layer = e.layer
        crs_src = layer.crs() if layer is not None and layer.crs().isValid() \
            else QgsCoordinateReferenceSystem("EPSG:2154")
        courante = _vers_vue(e.feat.geometry(), crs_src, crs)
        if courante is None:
            raise ValueError("Aucune géométrie disponible pour ce logement : "
                             "la vue aérienne est impossible.")

        self.setWindowTitle("Vue aérienne")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.resize(720, 560)
        self.setMinimumSize(420, 320)

        rect = courante.boundingBox()
        if rect.width() <= 0 and rect.height() <= 0:
            c = rect.center()
            d = DEMI_COTE_MINI_M
            self._cadre = QgsRectangle(c.x() - d, c.y() - d, c.x() + d, c.y() + d)
        else:
            mx, my = rect.width() * MARGE, rect.height() * MARGE
            m = max(mx, my, DEMI_COTE_MINI_M / 2)
            self._cadre = QgsRectangle(rect.xMinimum() - m, rect.yMinimum() - m,
                                       rect.xMaximum() + m, rect.yMaximum() + m)
        taille = max(self._cadre.width(), self._cadre.height())
        d = max(taille * FACTEUR_DEPLACEMENT, DEPLACEMENT_MINI_M)
        self._zone = QgsRectangle(self._cadre.xMinimum() - d, self._cadre.yMinimum() - d,
                                  self._cadre.xMaximum() + d, self._cadre.yMaximum() + d)
        self._proche = self._loin = None
        self._garde = False

        # --- couches (la première est dessinée au-dessus) ---
        self._couches = [_couche_memoire(courante, crs, True)]
        for i, autre in enumerate(ctx.entites):          # autres logements sous le clic
            if i == ctx.index:
                continue
            g = _vers_vue(autre.feat.geometry(), crs_src, crs)
            if g is not None:
                self._couches.append(_couche_memoire(g, crs, False))
        fond, message_fond = self._charger_fond()
        if fond is not None:
            self._couches.append(fond)

        # --- interface ---
        lay = QVBoxLayout(self)
        ident = e.premier(["ff_idlocal", "invariant"]) or ""
        titre = QLabel(f"<b>Logement {html.escape(ident)}</b>")
        titre.setTextFormat(Qt.TextFormat.RichText)
        lay.addWidget(titre)

        self.canvas = QgsMapCanvas(self)
        self.canvas.setCanvasColor(QColor(255, 255, 255))
        self.canvas.setDestinationCrs(crs)
        if hasattr(self.canvas, "setProject"):
            self.canvas.setProject(QgsProject.instance())
        self.canvas.setLayers(self._couches)
        self.outil = QgsMapToolPan(self.canvas)
        self.canvas.setMapTool(self.outil)
        lay.addWidget(self.canvas, 1)

        etat = QLabel(message_fond)
        etat.setStyleSheet("color: gray;")
        etat.setWordWrap(True)
        lay.addWidget(etat)

        bas = QHBoxLayout()
        btn_plus = QPushButton("＋")
        btn_plus.setToolTip("Zoom avant (molette de la souris également)")
        btn_plus.setFixedWidth(34)
        btn_plus.clicked.connect(self.canvas.zoomIn)
        btn_moins = QPushButton("－")
        btn_moins.setToolTip("Zoom arrière")
        btn_moins.setFixedWidth(34)
        btn_moins.clicked.connect(self.canvas.zoomOut)
        btn_centre = QPushButton("Recentrer")
        btn_centre.clicked.connect(self._cadrer)
        btn_fermer = QPushButton("Fermer")
        btn_fermer.clicked.connect(self.close)
        bas.addWidget(btn_plus)
        bas.addWidget(btn_moins)
        bas.addWidget(btn_centre)
        bas.addStretch()
        bas.addWidget(btn_fermer)
        lay.addLayout(bas)

        QTimer.singleShot(0, self._cadrage_initial)

    @staticmethod
    def _charger_fond():
        """(couche | None, message d'état)."""
        uri = uri_flux_vue()
        if not uri:
            return None, "Aucun flux de fond défini (Réglages > Vue aérienne)."
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            fond = QgsRasterLayer(uri, "Vue aérienne (fiche LOVAC)", "wms")
        except Exception as err:
            journaliser(f"Vue aérienne : flux invalide ({err})")
            fond = None
        finally:
            QApplication.restoreOverrideCursor()
        if fond is None or not fond.isValid():
            return None, ("Fond indisponible (flux invalide ou hors connexion) : "
                          "vérifiez le flux dans Réglages > Vue aérienne.")
        return fond, ("Fond : flux défini dans Réglages > Vue aérienne. "
                      "Zoom et déplacement limités autour du logement.")

    def _cadrage_initial(self):
        self._cadrer()
        ref = self.canvas.scale()
        self._proche = max(ref / FACTEUR_ZOOM_AVANT, ECHELLE_MINI)
        self._loin = ref * FACTEUR_ZOOM_ARRIERE
        self.canvas.extentsChanged.connect(self._limiter)

    def _cadrer(self):
        self._garde = True
        try:
            self.canvas.setExtent(self._cadre)
            self.canvas.refresh()
        finally:
            self._garde = False

    def _limiter(self):
        """Ramène la vue dans les bornes de zoom et de déplacement."""
        if self._garde or self._proche is None:
            return
        echelle = self.canvas.scale()
        echelle_ok = _borner(echelle, self._proche, self._loin)
        c = self.canvas.extent().center()
        cx = _borner(c.x(), self._zone.xMinimum(), self._zone.xMaximum())
        cy = _borner(c.y(), self._zone.yMinimum(), self._zone.yMaximum())
        if echelle_ok == echelle and cx == c.x() and cy == c.y():
            return
        self._garde = True
        try:
            if echelle_ok != echelle:
                self.canvas.zoomScale(echelle_ok)
            self.canvas.setCenter(QgsPointXY(cx, cy))
            self.canvas.refresh()
        finally:
            self._garde = False

    def closeEvent(self, event):
        try:
            self.canvas.extentsChanged.disconnect(self._limiter)
        except (TypeError, RuntimeError):
            pass
        self.canvas.stopRendering()
        self.canvas.setLayers([])
        super().closeEvent(event)
