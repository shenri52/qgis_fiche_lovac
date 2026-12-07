# -*- coding: utf-8 -*-
"""Liaison d'une couche du projet à une table LOVAC (lovac_fil, lovac_exh, extff).

Proposée quand un outil ne trouve aucune couche. La liaison est mémorisée sur la couche,
donc enregistrée dans le projet QGIS (.qgz) : elle n'affecte pas les autres projets.
"""
from qgis.PyQt.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QLabel, QVBoxLayout,
)
from qgis.core import QgsProject

from .lovac_utils import associer_couche, couches_candidates, journaliser

TABLES = {"fil": "lovac_fil", "exh": "lovac_exh", "extff": "extff"}


class LiaisonDialog(QDialog):
    """Choix de la couche du projet qui contient les données du rôle demandé."""

    def __init__(self, parent, role, objet):
        super().__init__(parent)
        self.role = role
        self.setWindowTitle("Associer une couche")
        self.setMinimumWidth(480)
        lay = QVBoxLayout(self)

        intro = QLabel(
            f"Aucune couche reconnue pour « {TABLES[role]} » ({objet}).<br>"
            "Choisissez la couche du projet qui contient ces données : elle sera "
            "associée à cet outil.")
        intro.setWordWrap(True)
        lay.addWidget(intro)

        self.combo = QComboBox()
        candidates = couches_candidates(role)
        for couche, score in candidates:
            texte = couche.name()
            if score:
                texte += f"  ({score} champ(s) reconnu(s))"
            self.combo.addItem(texte, couche.id())
        lay.addWidget(self.combo)

        note = QLabel(
            "<i>L'association est enregistrée dans le projet QGIS (pensez à enregistrer "
            "le projet) et n'affecte pas les autres projets. Elle se modifie dans "
            "Réglages &gt; Liaison des données.</i>")
        note.setWordWrap(True)
        note.setStyleSheet("color: gray;")
        lay.addWidget(note)

        self.boutons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.boutons.button(QDialogButtonBox.StandardButton.Ok).setText("Associer")
        self.boutons.accepted.connect(self._valider)
        self.boutons.rejected.connect(self.reject)
        lay.addWidget(self.boutons)

        if not candidates:
            intro.setText(intro.text() + "<br><b>Aucune couche vectorielle avec géométrie "
                          "n'est chargée dans le projet.</b>")
            self.combo.setEnabled(False)
            self.boutons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(False)

    def couche_choisie(self):
        return QgsProject.instance().mapLayer(self.combo.currentData())

    def _valider(self):
        couche = self.couche_choisie()
        if couche is None:
            return
        associer_couche(couche, self.role)
        journaliser(f"Couche « {couche.name()} » associée au rôle {self.role}.")
        self.accept()
