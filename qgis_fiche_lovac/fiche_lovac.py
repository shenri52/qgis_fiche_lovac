# -*- coding: utf-8 -*-
"""Fiche LOVAC — consultation des données LOVAC (logements vacants) du Cerema dans QGIS.

Les fiches lisent les couches présentes dans le projet (lovac_fil, lovac_exh, extff), qu'elles
aient été importées par le plugin ou non : si aucune couche n'est reconnue, le plugin propose
de lier une couche du projet. Un assistant permet de les charger depuis une connexion PostgreSQL déjà enregistrée dans
QGIS (sans la modifier) ou depuis un ou plusieurs fichiers GeoPackage.
Compatible QGIS 3.x (Qt5) et QGIS 4 (Qt6).
"""
import os

from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QCursor, QIcon
from qgis.PyQt import sip
try:                                    # Qt6 : QAction est dans QtGui
    from qgis.PyQt.QtGui import QAction
except ImportError:                     # Qt5
    from qgis.PyQt.QtWidgets import QAction

from qgis.core import (
    Qgis, QgsCoordinateTransform, QgsFeatureRequest, QgsGeometry, QgsPointXY,
    QgsProject, QgsRectangle,
)
from qgis.gui import QgsMapTool

from .lovac_dialog import FicheLovacDialog
from .lovac_import_dialog import ImportLovacDialog
from .lovac_liaison import LiaisonDialog
from .lovac_reglages import ReglagesDialog
from .lovac_utils import assembler_contexte, couches_du_role, role_couche

TITRE = "Fiche LOVAC"
MENU = "Fiche LOVAC"
TOLERANCE_PIXELS = 6


class IdentifyLovacTool(QgsMapTool):
    """Outil de clic sur la carte."""

    def __init__(self, canvas, plugin, mode):
        super().__init__(canvas)
        self.plugin = plugin
        self.mode = mode                      # 'fil', 'exh' ou 'extff'
        self.setCursor(QCursor(Qt.CursorShape.WhatsThisCursor))

    def canvasReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.plugin.identifier(event.mapPoint(), self.mode)


NOMS = {
    "fil": ("Logement vacant", "lovac_fil", "logement vacant depuis plus de 2 ans"),
    "exh": ("Local vacant", "lovac_exh", "local vacant (exhaustif)"),
    "extff": ("Logement FF", "extff", "logement des Fichiers fonciers"),
}


class FicheLovacPlugin:
    def __init__(self, iface):
        self.iface = iface
        self.canvas = iface.mapCanvas()
        self.actions = {}
        self.tools = {}
        self.action_import = None
        self.action_reglages = None
        self.toolbar = None
        self.dialog = None

    # -- cycle de vie ---------------------------------------------------------
    def initGui(self):
        dossier = os.path.dirname(__file__)
        fenetre = self.iface.mainWindow()

        # Ordre volontaire : Importer, fil, exh, extff, Réglages.
        self.action_import = QAction(
            QIcon(os.path.join(dossier, "icon_import.svg")),
            "Importer les couches LOVAC", fenetre
        )
        self.action_import.triggered.connect(self.importer_couches)

        for mode, (nom, table, objet) in NOMS.items():
            icone = QIcon(os.path.join(dossier, f"icon_{mode}.svg"))
            libelles = {"fil": "Logement vacant depuis plus de 2 ans",
                        "exh": "Local vacant (exhaustif)",
                        "extff": "Logement des Fichiers fonciers"}
            action = QAction(icone, libelles[mode], fenetre)
            action.setCheckable(True)
            action.triggered.connect(
                lambda checked, m=mode: self.activer_outil(m, checked)
            )
            self.actions[mode] = action
            tool = IdentifyLovacTool(self.canvas, self, mode)
            tool.setAction(action)
            self.tools[mode] = tool

        self.action_reglages = QAction(
            QIcon(os.path.join(dossier, "icon_reglages.svg")),
            "Réglages…", fenetre
        )
        self.action_reglages.setToolTip(
            "Réglages : fiches, export CSV / PDF, vue aérienne et liaison des données")
        self.action_reglages.triggered.connect(self.reglages)

        # Barre d'outils propre au plugin
        self.toolbar = self.iface.addToolBar(MENU)
        self.toolbar.setObjectName("FicheLovacToolBar")
        for action in self._actions_ordonnees():
            self.toolbar.addAction(action)

        # Entrée dans le menu Extensions
        for action in self._actions_ordonnees():
            self.iface.addPluginToMenu(MENU, action)

    def _actions_ordonnees(self):
        return [self.action_import, *self.actions.values(), self.action_reglages]

    def unload(self):
        if self.dialog is not None and not sip.isdeleted(self.dialog):
            self.dialog.close()
        self.dialog = None
        for mode, tool in self.tools.items():
            if self.canvas.mapTool() == tool:
                self.canvas.unsetMapTool(tool)
        for action in self._actions_ordonnees():
            if action is not None:
                self.iface.removePluginMenu(MENU, action)
        if self.toolbar is not None:
            self.iface.mainWindow().removeToolBar(self.toolbar)
            self.toolbar.deleteLater()
            self.toolbar = None

    def activer_outil(self, mode, checked):
        if checked:
            self.canvas.setMapTool(self.tools[mode])
        else:
            self.canvas.unsetMapTool(self.tools[mode])

    def importer_couches(self):
        """Ouvre l'assistant de chargement (PostgreSQL ou GeoPackage)."""
        dlg = ImportLovacDialog(self.iface.mainWindow())
        dlg.exec()

    def reglages(self):
        """Ouvre les réglages (fiches et vue aérienne)."""
        ReglagesDialog(self.iface.mainWindow()).exec()

    # -- messages -------------------------------------------------------------
    def _message(self, texte, niveau=None, duree=6):
        niveau = niveau if niveau is not None else Qgis.MessageLevel.Warning
        self.iface.messageBar().pushMessage(TITRE, texte, level=niveau, duration=duree)

    # -- choix de la couche ---------------------------------------------------
    def _couche_a_interroger(self, mode):
        """Couche active si elle correspond au mode, sinon la première du projet."""
        active = self.iface.activeLayer()
        if role_couche(active) == mode:
            return active
        for couche in couches_du_role(mode):
            if couche.isSpatial():
                return couche
        return None

    # -- identification -------------------------------------------------------
    def identifier(self, point, mode):
        layer = self._couche_a_interroger(mode)
        _nom, table, objet = NOMS[mode]
        if layer is None:
            # Aucune couche reconnue : proposer d'en lier une du projet.
            dlg = LiaisonDialog(self.iface.mainWindow(), mode, objet)
            if dlg.exec():
                layer = self._couche_a_interroger(mode)
        if layer is None:
            self._message(f"Aucune couche « {table} » avec géométrie n'est chargée dans le projet.")
            return

        crs_carte = self.canvas.mapSettings().destinationCrs()
        tol = self.canvas.mapUnitsPerPixel() * TOLERANCE_PIXELS
        rect = QgsRectangle(point.x() - tol, point.y() - tol, point.x() + tol, point.y() + tol)
        pt_couche = QgsPointXY(point)
        if crs_carte != layer.crs():
            try:
                ct = QgsCoordinateTransform(crs_carte, layer.crs(), QgsProject.instance())
                rect = ct.transformBoundingBox(rect)
                pt_couche = ct.transform(point)
            except Exception:
                self._message("Transformation de coordonnées impossible vers la couche "
                              f"« {layer.name()} ».")
                return

        zone = QgsGeometry.fromRect(rect)
        pt_geom = QgsGeometry.fromPointXY(pt_couche)
        touches = []
        for f in layer.getFeatures(QgsFeatureRequest().setFilterRect(rect)):
            g = f.geometry()
            if g is None or g.isNull() or not g.intersects(zone):
                continue
            touches.append((g.distance(pt_geom), f))
        touches.sort(key=lambda t: t[0])

        if not touches:
            self._message(f"Aucune entité de « {layer.name()} » à cet endroit.",
                          Qgis.MessageLevel.Info, 3)
            return
        self.ouvrir_fiche(layer, [f for _d, f in touches[:100]], mode)

    # -- fiche ----------------------------------------------------------------
    def ouvrir_fiche(self, layer, feats, mode):
        ctx = assembler_contexte(layer, feats, mode)
        if self.dialog is not None and not sip.isdeleted(self.dialog):
            self.dialog.close()
        self.dialog = FicheLovacDialog(self.iface.mainWindow(), ctx)
        dialog_ref = self.dialog
        self.dialog.destroyed.connect(
            lambda *_args, ref=dialog_ref: self._dialog_detruit(ref)
        )
        self.dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.dialog.show()
        self.dialog.raise_()

    def _dialog_detruit(self, dialog_ref):
        # Ne pas effacer une éventuelle nouvelle fenêtre ouverte entre-temps.
        if self.dialog is dialog_ref:
            self.dialog = None