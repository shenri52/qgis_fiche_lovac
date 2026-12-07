# -*- coding: utf-8 -*-
"""Réglages du plugin.

Onglets : Général (affichage commun aux fiches) | Fiche lovac_fil / lovac_exh | Propriétaire
| Fiche extff (champs affichés, sous forme de cases à cocher) | Export (CSV et PDF, carte,
flux des fonds) | Liaison des données (couches du projet associées aux tables LOVAC).
"""
import html

from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QFrame,
    QGroupBox, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QScrollArea, QTabWidget, QVBoxLayout,
    QSpinBox, QDoubleSpinBox, QGridLayout, QWidget,
)

from qgis.core import QgsProject

from . import lovac_schema as S
from .lovac_export import (PDF_URI_DEFAUT, VUE_URI_DEFAUT, CHAMPS_EXPORT_PDF,
                           enregistrer_flux, tester_flux, uri_flux_pdf, uri_flux_vue,
                           champs_export_desactives, enregistrer_champs_export,
                           export_proprietaires_actifs, export_max_proprietaires,
                           enregistrer_options_export, marge_carte, opacite_ortho,
                           mots_ortho, enregistrer_parametres)
from .lovac_utils import (
    ROLES, associer_couche, champs_fiche_desactives, cle_fiche, couches_du_role,
    couches_vecteur_projet, dissocier_couche, enregistrer_affichage, enregistrer_champs_fiche,
    masquer_vides_defaut, noms_champs_defaut, role_memorise,
)
from .lovac_liaison import TABLES as TABLES_LIAISON

TITRES_FICHE = {
    "lovac": "Fiche fil / exh",
    "lovac_proprio": "Propriétaire",
    "extff": "Fiche extff",
}
DETAIL_CSS = "margin-left: 18px;"       # libellés « … » : détail du champ précédent


def _scroll(widget):
    sa = QScrollArea()
    sa.setWidgetResizable(True)
    sa.setFrameShape(QFrame.Shape.NoFrame)
    sa.setWidget(widget)
    return sa


def _titre(texte):
    return texte.replace("&", "&&")


def _case(libelle, champs, coche, cle):
    case = QCheckBox(_titre(libelle))
    case.setChecked(coche)
    case.setToolTip("Champ(s) : " + ", ".join(champs))
    case.setProperty("cle", cle)
    if libelle.lstrip().startswith("…"):
        case.setStyleSheet(f"QCheckBox {{ {DETAIL_CSS} }}")
    return case


class ReglagesDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Réglages — LOVAC")
        self.setMinimumSize(420, 300)
        self.setMaximumWidth(720)
        self._centre = False
        self.cases_fiche = {scope: [] for scope in S.FICHE_REGLABLES}
        self.cases_export = []

        lay = QVBoxLayout(self)
        self.onglets = QTabWidget()
        # Six onglets : défilement et abréviation plutôt qu'une fenêtre plus large que l'écran.
        self.onglets.setUsesScrollButtons(True)
        self.onglets.tabBar().setElideMode(Qt.TextElideMode.ElideRight)
        self.onglets.tabBar().setExpanding(False)
        self.onglets.addTab(self._page_general(), "Général")
        for scope, titre in TITRES_FICHE.items():
            self.onglets.addTab(self._page_fiche(scope), titre)
        self.page_export = _scroll(self._page_export())
        self.onglets.addTab(self.page_export, "Export")
        self.onglets.addTab(self._page_liaison(), "Liaison des données")
        lay.addWidget(self.onglets, 1)

        boutons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        boutons.accepted.connect(self._valider)
        boutons.rejected.connect(self.reject)
        lay.addWidget(boutons)

    # -- taille et position ------------------------------------------------------
    def _zone_ecran(self):
        ecran = self.screen() if hasattr(self, "screen") else None
        ecran = ecran or QApplication.primaryScreen()
        return ecran.availableGeometry()

    def showEvent(self, event):
        super().showEvent(event)
        if self._centre:
            return
        self._centre = True
        zone = self._zone_ecran()
        largeur = min(620, max(self.minimumWidth(), zone.width() - 80))
        hauteur = min(560, max(self.minimumHeight(), zone.height() - 120))
        self.resize(largeur, hauteur)
        parent = self.parentWidget()
        centre = (parent.frameGeometry().center() if parent is not None
                  else zone.center())
        x = centre.x() - self.width() // 2
        y = centre.y() - self.height() // 2
        # Garder toute la fenêtre (barre de titre comprise) dans la zone visible.
        x = max(zone.left(), min(x, zone.right() - self.width()))
        y = max(zone.top() + 30, min(y, zone.bottom() - self.height()))
        self.move(x, y)

    # -- onglet « Général » ------------------------------------------------------
    def _page_general(self):
        page = QWidget()
        pl = QVBoxLayout(page)
        boite = QGroupBox("Affichage des fiches")
        bl = QVBoxLayout(boite)
        self.case_vides = QCheckBox("Masquer les champs vides")
        self.case_vides.setChecked(masquer_vides_defaut())
        self.case_vides.setToolTip(
            "Ne pas afficher les lignes dont la valeur est vide (ou à zéro).")
        bl.addWidget(self.case_vides)
        self.case_noms = QCheckBox("Afficher les noms techniques des champs")
        self.case_noms.setChecked(noms_champs_defaut())
        self.case_noms.setToolTip(
            "Affiche le nom du champ (ex. debutvacance) en gris à côté de chaque libellé.")
        bl.addWidget(self.case_noms)
        note = QLabel("<i>Ces options s'appliquent à l'ouverture de la prochaine fiche. "
                      "Le nom technique d'un champ reste toujours visible au survol de "
                      "son libellé.</i>")
        note.setWordWrap(True)
        note.setTextFormat(Qt.TextFormat.RichText)
        note.setStyleSheet("color: gray;")
        bl.addWidget(note)
        pl.addWidget(boite)
        pl.addStretch()
        return page

    # -- onglets « fiches » -----------------------------------------------------
    def _page_fiche(self, scope):
        off = champs_fiche_desactives(scope)
        page = QWidget()
        pl = QVBoxLayout(page)

        intro = QLabel(
            "Décochez les informations à <b>masquer</b> dans la fiche. "
            "Les réglages s'appliquent à l'ouverture de la prochaine fiche.")
        intro.setWordWrap(True)
        intro.setTextFormat(Qt.TextFormat.RichText)
        pl.addWidget(intro)

        contenu = QWidget()
        cl = QVBoxLayout(contenu)
        for nom_onglet, sections in S.FICHE_REGLABLES[scope]:
            entete = QLabel(f"<b>{html.escape(nom_onglet)}</b>")
            entete.setTextFormat(Qt.TextFormat.RichText)
            cl.addWidget(entete)
            trait = QFrame()
            trait.setFrameShape(QFrame.Shape.HLine)
            trait.setFrameShadow(QFrame.Shadow.Sunken)
            cl.addWidget(trait)
            for titre, lignes in sections:
                boite = QGroupBox(_titre(titre))
                bl = QVBoxLayout(boite)
                bl.setSpacing(2)
                for lg in lignes:
                    cle = cle_fiche(scope, titre, lg)
                    case = _case(lg["label"], lg["champs"], cle not in off, cle)
                    bl.addWidget(case)
                    self.cases_fiche[scope].append(case)
                cl.addWidget(boite)
        cl.addStretch()
        pl.addWidget(_scroll(contenu), 1)

        outils = QHBoxLayout()
        btn_tout = QPushButton("Tout cocher")
        btn_tout.clicked.connect(lambda: self._cocher(self.cases_fiche[scope], True))
        btn_aucun = QPushButton("Tout décocher")
        btn_aucun.clicked.connect(lambda: self._cocher(self.cases_fiche[scope], False))
        outils.addWidget(btn_tout)
        outils.addWidget(btn_aucun)
        outils.addStretch()
        pl.addLayout(outils)
        return page

    def _page_export(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        intro = QLabel("Choisissez les informations à inclure dans l'export CSV et dans la fiche PDF (13 au maximum) : les deux reprennent les mêmes champs. La date et la durée de vacance peuvent être activées ou désactivées comme les autres champs.")
        intro.setWordWrap(True)
        lay.addWidget(intro)
        contenu = QWidget()
        cl = QVBoxLayout(contenu)
        off = champs_export_desactives()
        lignes = CHAMPS_EXPORT_PDF
        vus = set()
        for ligne in lignes:
            label = ligne["label"]
            if label in vus:
                continue
            vus.add(label)
            case = QCheckBox(_titre(label))
            case.setChecked(label not in off)
            case.setProperty("cle", label)
            case.setToolTip("Champ(s) : " + ", ".join(ligne["champs"]))
            cl.addWidget(case)
            self.cases_export.append(case)
        cl.addStretch()
        lay.addWidget(_scroll(contenu), 1)
        outils = QHBoxLayout()
        tout = QPushButton("Tout cocher")
        tout.clicked.connect(lambda: self._cocher(self.cases_export, True))
        aucun = QPushButton("Tout décocher")
        aucun.clicked.connect(lambda: self._cocher(self.cases_export, False))
        outils.addWidget(tout)
        outils.addWidget(aucun)
        outils.addStretch()
        lay.addLayout(outils)
        boite = QGroupBox("Propriétaires")
        bl = QVBoxLayout(boite)
        self.case_export_pro = QCheckBox("Inclure les propriétaires dans le CSV et le PDF")
        self.case_export_pro.setToolTip("Disponible pour lovac_fil et lovac_exh (pas pour extff).")
        self.case_export_pro.setChecked(export_proprietaires_actifs())
        bl.addWidget(self.case_export_pro)
        self.spin_export_pro = QSpinBox()
        self.spin_export_pro.setRange(0, 100)
        self.spin_export_pro.setValue(export_max_proprietaires())
        bl.addWidget(QLabel("Nombre maximum de propriétaires affichés :"))
        bl.addWidget(self.spin_export_pro)
        lay.addWidget(boite)
        note = QLabel("Le PDF est généré au format A4. Les champs sélectionnés et la liste des propriétaires sont repris dans la fiche et dans le CSV (une ligne par logement sous le clic).")
        note.setWordWrap(True)
        lay.addWidget(note)

        # Réglages cartographiques alignés sur Fiche Fichier Foncier.
        params = QGroupBox("Paramètres de la carte PDF")
        g = QGridLayout(params)
        self.spin_marge = QDoubleSpinBox()
        self.spin_marge.setDecimals(2); self.spin_marge.setSingleStep(0.05)
        self.spin_marge.setRange(0.0, 5.0); self.spin_marge.setValue(marge_carte())
        self.spin_marge.setToolTip("Marge autour du local, en proportion de sa largeur/hauteur.")
        g.addWidget(QLabel("Marge autour du local :"), 0, 0)
        g.addWidget(self.spin_marge, 0, 1)
        self.spin_opacite = QDoubleSpinBox()
        self.spin_opacite.setDecimals(2); self.spin_opacite.setSingleStep(0.05)
        self.spin_opacite.setRange(0.0, 1.0); self.spin_opacite.setValue(opacite_ortho())
        self.spin_opacite.setToolTip("Opacité temporaire du fond aérien pendant le PDF.")
        g.addWidget(QLabel("Opacité du fond aérien :"), 1, 0)
        g.addWidget(self.spin_opacite, 1, 1)
        self.champ_mots = QLineEdit(", ".join(mots_ortho()))
        self.champ_mots.setToolTip("Mots-clés séparés par des virgules pour reconnaître une orthophoto du projet.")
        g.addWidget(QLabel("Mots-clés de l'orthophoto :"), 2, 0)
        g.addWidget(self.champ_mots, 2, 1)
        lay.addWidget(params)

        flux = QGroupBox("Flux de fond de carte (WMS / WMTS / XYZ)")
        fl = QVBoxLayout(flux)
        aide = QLabel(
            "Saisissez l'<b>URI de source</b> QGIS du flux (laisser vide = aucun fond). "
            "Astuce : dans QGIS, double-clic sur une couche raster &gt; onglet "
            "<i>Information</i> &gt; <i>Source</i>.")
        aide.setWordWrap(True); aide.setTextFormat(Qt.TextFormat.RichText)
        fl.addWidget(aide)
        self.champ_flux_pdf = QLineEdit(uri_flux_pdf())
        self.champ_flux_pdf.setCursorPosition(0)
        self.champ_flux_pdf.setToolTip("Flux de repli utilisé par le PDF si aucune orthophoto du projet n'est trouvée.")
        fl.addWidget(QLabel("Fiche PDF (repli si aucune orthophoto du projet) :"))
        hpdf = QHBoxLayout(); hpdf.addWidget(self.champ_flux_pdf, 1)
        btn_test_pdf = QPushButton("Tester")
        btn_test_pdf.clicked.connect(lambda: self._tester(self.champ_flux_pdf))
        btn_def_pdf = QPushButton("Défaut")
        btn_def_pdf.clicked.connect(lambda: (self.champ_flux_pdf.setText(PDF_URI_DEFAUT), self.champ_flux_pdf.setCursorPosition(0)))
        hpdf.addWidget(btn_test_pdf); hpdf.addWidget(btn_def_pdf); fl.addLayout(hpdf)

        self.champ_flux = QLineEdit(uri_flux_vue())
        self.champ_flux.setCursorPosition(0)
        self.champ_flux.setToolTip("Flux utilisé dans la fenêtre Vue aérienne de la fiche.")
        fl.addWidget(QLabel("Vue aérienne (fenêtre de la fiche) :"))
        hvue = QHBoxLayout(); hvue.addWidget(self.champ_flux, 1)
        btn_test_vue = QPushButton("Tester")
        btn_test_vue.clicked.connect(lambda: self._tester(self.champ_flux))
        btn_def_vue = QPushButton("Défaut")
        btn_def_vue.clicked.connect(lambda: (self.champ_flux.setText(VUE_URI_DEFAUT), self.champ_flux.setCursorPosition(0)))
        hvue.addWidget(btn_test_vue); hvue.addWidget(btn_def_vue); fl.addLayout(hvue)
        lay.addWidget(flux)
        return page

    # -- onglet « Liaison des données » -----------------------------------------
    def _page_liaison(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        intro = QLabel(
            "Associez chaque table LOVAC à une couche du projet, quand la détection "
            "automatique ne la trouve pas ou se trompe (par exemple pour distinguer "
            "lovac_fil et lovac_exh, qui ont la même structure).<br>"
            "<b>Contrairement aux autres onglets, ces associations sont enregistrées dans le "
            "projet QGIS ouvert</b> : elles n'affectent pas les autres projets.")
        intro.setWordWrap(True)
        intro.setTextFormat(Qt.TextFormat.RichText)
        lay.addWidget(intro)
        if not QgsProject.instance().fileName():
            avertissement = QLabel("Le projet n'est pas encore enregistré : enregistrez-le pour "
                                   "conserver les associations.")
            avertissement.setWordWrap(True)
            avertissement.setStyleSheet("color: #b36b00;")
            lay.addWidget(avertissement)

        couches = sorted(couches_vecteur_projet(), key=lambda c: c.name().lower())
        form = QFormLayout()
        self.combos_liaison = {}
        for role in ROLES:
            combo = QComboBox()
            combo.addItem("— Détection automatique —", None)
            for c in couches:
                combo.addItem(c.name(), c.id())
            lies = [c for c in couches if role_memorise(c) == role]
            if lies:
                combo.setCurrentIndex(max(0, combo.findData(lies[0].id())))
            utilisees = [c.name() for c in couches_du_role(role) if c.isSpatial()]
            combo.setToolTip("Couche actuellement utilisée : "
                             + (utilisees[0] if utilisees else "aucune"))
            self.combos_liaison[role] = combo
            form.addRow(f"{TABLES_LIAISON[role]} :", combo)
        lay.addLayout(form)
        lay.addStretch()
        return page

    def _tester(self, champ):
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            ok, message = tester_flux(champ.text())
        finally:
            QApplication.restoreOverrideCursor()
        if ok:
            QMessageBox.information(self, "Test du flux", message)
        else:
            QMessageBox.warning(self, "Test du flux", message)

    @staticmethod
    def _cocher(cases, etat):
        for c in cases:
            c.setChecked(etat)

    def _valider(self):
        for nom, champ in (("Fiche PDF", self.champ_flux_pdf), ("Vue aérienne", self.champ_flux)):
            uri = champ.text().strip()
            if uri and "url=" not in uri:
                QMessageBox.warning(
                    self, "Réglages",
                    f"Flux « {nom} » : l'URI ne contient pas « url= ». "
                    "Copiez la source d'une couche raster QGIS ou cliquez sur « Défaut ».")
                self.onglets.setCurrentWidget(self.page_export)
                return
        choix = {role: combo.currentData() for role, combo in self.combos_liaison.items()
                 if combo.currentData()}
        if len(set(choix.values())) < len(choix):
            QMessageBox.warning(
                self, "Réglages",
                "Une même couche ne peut pas être associée à plusieurs tables LOVAC.")
            self.onglets.setCurrentIndex(self.onglets.count() - 1)
            return
        enregistrer_affichage(self.case_vides.isChecked(), self.case_noms.isChecked())
        enregistrer_flux(self.champ_flux_pdf.text(), self.champ_flux.text())
        enregistrer_parametres(self.spin_marge.value(), self.spin_opacite.value(), self.champ_mots.text())
        enregistrer_champs_export({c.property("cle") for c in self.cases_export if not c.isChecked()})
        enregistrer_options_export(self.case_export_pro.isChecked(), self.spin_export_pro.value())
        for scope, cases in self.cases_fiche.items():
            enregistrer_champs_fiche(
                scope, {c.property("cle") for c in cases if not c.isChecked()})
        self._enregistrer_liaisons(choix)
        self.accept()

    def _enregistrer_liaisons(self, choix):
        """Applique les liaisons au projet (rien n'est touché si elles n'ont pas changé)."""
        projet = QgsProject.instance()
        for role in ROLES:
            for c in couches_vecteur_projet():
                if role_memorise(c) == role and c.id() != choix.get(role):
                    dissocier_couche(c)
        for role, id_couche in choix.items():
            couche = projet.mapLayer(id_couche)
            if couche is not None and role_memorise(couche) != role:
                associer_couche(couche, role)
