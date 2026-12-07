# -*- coding: utf-8 -*-
"""Fenêtre de fiche LOVAC (compatible Qt5 / Qt6 via qgis.PyQt)."""
import html

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QUrl, Qt
from qgis.PyQt.QtGui import QDesktopServices
from qgis.PyQt.QtWidgets import (
    QAbstractItemView, QApplication, QComboBox, QDialog, QFileDialog, QFormLayout, QFrame,
    QHBoxLayout, QHeaderView, QLabel, QMessageBox, QPushButton, QScrollArea, QSizePolicy,
    QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget,
)

from . import lovac_schema as S
from .lovac_utils import (
    evaluer_ligne, filtrer_sections, formater_nombre, lignes_hors_schema,
    masquer_vides_defaut, noms_champs_defaut, nom_commune, proprietaires,
)

MSG_ANONYME = "Pour afficher ces données, vous devez disposer des données non anonymisées."
DECALAGE_DETAIL_PX = 22      # retrait des libellés « … » (détail du champ précédent)
LARGEUR_MAX_FICHE = 960      # px : la fiche ne peut pas être étirée au-delà

# Documentation du Cerema (données, pas aide du plugin)
DOC_GENERALE = ("Présentation de LOVAC", "https://datafoncier.cerema.fr/lovac")
DOC_DICTIONNAIRE = ("Dictionnaire de données LOVAC",
                    "https://doc-datafoncier.cerema.fr/doc/lovac/")
DOC_PAR_MODE = {
    "fil": ("Documentation Cerema",
            "https://doc-datafoncier.cerema.fr/doc/lovac/lovac_fil"),
    "exh": ("Documentation Cerema",
            "https://doc-datafoncier.cerema.fr/doc/lovac/lovac_exh"),
    "extff": ("Documentation Cerema",
              "https://doc-datafoncier.cerema.fr/doc/lovac/extff"),
}
NOM_LOGEMENT = {"fil": "Logement vacant", "exh": "Local vacant", "extff": "Logement"}


class Options:
    """Options d'affichage lues dans les Réglages (onglet Général) à l'ouverture de la fiche."""

    def __init__(self):
        self.masquer_vides = masquer_vides_defaut()
        self.noms_champs = noms_champs_defaut()


def _titre(texte):
    """Texte d'onglet : '&' doublé pour ne pas être pris pour un raccourci clavier."""
    return texte.replace("&", "&&")


# ------------------------------------------------------------------------------
# Briques d'affichage
# ------------------------------------------------------------------------------
def _scroll(widget):
    sa = QScrollArea()
    sa.setWidgetResizable(True)
    sa.setFrameShape(QFrame.Shape.NoFrame)
    sa.setWidget(widget)
    return sa


def _message(texte):
    w = QWidget()
    lay = QVBoxLayout(w)
    lbl = QLabel(texte)
    lbl.setWordWrap(True)
    lbl.setTextFormat(Qt.TextFormat.RichText)
    lay.addWidget(lbl)
    lay.addStretch()
    return w


def _cadre_mise_en_avant():
    cadre = QFrame()
    cadre.setFrameShape(QFrame.Shape.StyledPanel)
    cadre.setStyleSheet(
        "QFrame {"
        "  background-color: palette(alternate-base);"
        "  border: 1px solid palette(mid);"
        "  border-radius: 5px;"
        "  padding: 6px;"
        "}"
    )
    return cadre


def construire_page(enreg, sections, opts, note=None, forcer=False, scope=None):
    """
    Page défilante : sections (titre, lignes) évaluées sur `enreg`.
    Retourne None si rien à afficher (sauf forcer=True ou note).
    `scope` ('lovac', 'lovac_proprio', 'extff') : applique les champs décochés dans les réglages.
    """
    if scope:
        sections = filtrer_sections(scope, sections)
    nb_anon = 0
    blocs = []
    for titre, lignes in sections:
        rows = []
        for lg in lignes:
            statut, texte = evaluer_ligne(enreg, lg, opts.masquer_vides)
            if statut == "anon":
                nb_anon += 1
            elif statut == "ok":
                rows.append((lg, texte))
        if rows:
            blocs.append((titre, rows))
    if not blocs and not nb_anon and not note and not forcer:
        return None

    contenu = QWidget()
    lay = QVBoxLayout(contenu)
    lay.setSpacing(8)
    if note:
        n = QLabel(f"<i>{note}</i>")
        n.setWordWrap(True)
        n.setTextFormat(Qt.TextFormat.RichText)
        lay.addWidget(n)
    if nb_anon:
        n = QLabel(f"<i>{MSG_ANONYME}</i>")
        n.setWordWrap(True)
        n.setTextFormat(Qt.TextFormat.RichText)
        lay.addWidget(n)
    if not blocs and not note and not nb_anon:
        lay.addWidget(QLabel("<i>Aucune donnée renseignée dans cet onglet.</i>"))

    for titre, rows in blocs:
        entete = QLabel(f"<b>{html.escape(titre)}</b>")
        entete.setTextFormat(Qt.TextFormat.RichText)
        lay.addWidget(entete)
        trait = QFrame()
        trait.setFrameShape(QFrame.Shape.HLine)
        trait.setFrameShadow(QFrame.Shadow.Sunken)
        lay.addWidget(trait)

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(3)
        for lg, texte in rows:
            etiquette = f"{html.escape(lg['label'])} :"
            if opts.noms_champs:
                etiquette += (" <span style='color:gray'>(" +
                              html.escape(", ".join(lg["champs"])) + ")</span>")
            lbl = QLabel(etiquette)
            lbl.setTextFormat(Qt.TextFormat.RichText)
            lbl.setWordWrap(False)
            if lg["label"].lstrip().startswith("…"):
                # détail du champ précédent : libellé décalé vers la droite
                lbl.setContentsMargins(DECALAGE_DETAIL_PX, 0, 0, 0)
            lbl.setToolTip("Champ(s) : " + ", ".join(lg["champs"]))
            val = QLabel(texte)
            val.setTextFormat(Qt.TextFormat.RichText)
            val.setWordWrap(True)
            val.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            form.addRow(lbl, val)
        lay.addLayout(form)

    lay.addStretch()
    return _scroll(contenu)


def _tableau(enregs, colonnes):
    """Tableau en lecture seule ; les colonnes entièrement vides sont masquées."""
    cols = []
    for titre, champs, sens, unite in colonnes:
        if champs is None:                      # numéro d'ordre (propriétaire n°i)
            vals = [str(getattr(e, "i", n + 1)) for n, e in enumerate(enregs)]
        else:
            vals = [e.premier(champs, ignorer_anonyme=sens) for e in enregs]
        if any(v is not None for v in vals):
            cols.append((titre, vals, unite))
    t = QTableWidget(len(enregs), len(cols))
    t.setHorizontalHeaderLabels([c[0] for c in cols])
    t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    t.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    t.verticalHeader().setVisible(False)
    for j, (_titre, vals, unite) in enumerate(cols):
        for i, v in enumerate(vals):
            txt = "" if v is None else ((formater_nombre(v) + unite) if unite else v)
            t.setItem(i, j, QTableWidgetItem(txt))
    t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    t.horizontalHeader().setStretchLastSection(True)
    return t



class PanneauProprietaires(QWidget):
    """
    Propriétaires d'un logement lovac_fil / lovac_exh (jusqu'à six, champs « à plat ») :
    « Synthèse » (résumé + liste) et « Détail » (sélecteur + rubriques du propriétaire choisi).
    """

    def __init__(self, enreg, pros, opts, parent=None):
        super().__init__(parent)
        self.pros = pros
        self.opts = opts
        nb = len(pros)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.tabs = QTabWidget()
        lay.addWidget(self.tabs)

        # --- Onglet 1 : Synthèse ---
        synth = QWidget()
        sl = QVBoxLayout(synth)
        resume = construire_page(enreg, S.PROPRIO_SYNTHESE_SECTIONS, opts, scope="lovac")
        if resume is not None:
            sl.addWidget(resume, 3)
        sl.addWidget(QLabel(
            "<b>Propriétaires</b> <span style='color:gray'>"
            "(double-clic sur une ligne pour ouvrir le détail)</span>"))
        colonnes = [
            ("N°", None, False, ""),
            ("Dénomination", ["ff_ddenom"], True, ""),
            ("Droit", ["ff_ccodro"], False, ""),
            ("Groupe", ["ff_catpro2txt", "ff_ccogrm"], False, ""),
            ("Localisation", ["ff_locprop"], False, ""),
        ]
        self.table = _tableau(pros, colonnes)
        self.table.cellDoubleClicked.connect(self._ouvrir_ligne)
        sl.addWidget(self.table, 2)
        self.tabs.addTab(synth, "Synthèse")

        # --- Onglet 2 : Détail ---
        page = QWidget()
        dl = QVBoxLayout(page)
        dl.setContentsMargins(6, 6, 6, 6)
        dl.setSpacing(6)
        cadre = _cadre_mise_en_avant()
        cl = QVBoxLayout(cadre)
        cl.setContentsMargins(8, 6, 8, 6)
        cl.setSpacing(4)
        haut = QHBoxLayout()
        titre = QLabel("<b>Propriétaire sélectionné :</b>")
        titre.setTextFormat(Qt.TextFormat.RichText)
        haut.addWidget(titre)
        self.lbl_position = QLabel()
        self.lbl_position.setStyleSheet("color: gray; font-weight: bold;")
        haut.addWidget(self.lbl_position)
        haut.addStretch()
        cl.addLayout(haut)
        ligne = QHBoxLayout()
        self.combo = QComboBox()
        self.combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.combo.setMinimumHeight(26)
        for p in pros:
            self.combo.addItem(self._libelle(p))
        ligne.addWidget(self.combo, 1)
        self.btn_prec = QPushButton("◀ Précédent")
        self.btn_prec.clicked.connect(
            lambda: self.combo.setCurrentIndex(max(0, self.combo.currentIndex() - 1)))
        self.btn_suiv = QPushButton("Suivant ▶")
        self.btn_suiv.clicked.connect(
            lambda: self.combo.setCurrentIndex(min(nb - 1, self.combo.currentIndex() + 1)))
        if nb > 1:
            ligne.addWidget(self.btn_prec)
            ligne.addWidget(self.btn_suiv)
        else:
            self.btn_prec.hide()
            self.btn_suiv.hide()
        cl.addLayout(ligne)
        dl.addWidget(cadre)
        self.page_detail = None
        self._placeholder_detail = QWidget()
        dl.addWidget(self._placeholder_detail, 1)
        self._layout_detail = dl
        self.tabs.addTab(page, "Détail")

        self._maj_navigation()
        self._remplir_details()
        self.combo.currentIndexChanged.connect(self._changer_choix)

    @staticmethod
    def _libelle(p):
        nom = p.premier(["ff_ddenom", "cer_nom_usage"], ignorer_anonyme=True)
        droit = p.get("ff_ccodro")
        return " — ".join(m for m in (nom or f"Propriétaire n°{p.i}", droit) if m)

    def _maj_navigation(self):
        idx, nb = self.combo.currentIndex(), len(self.pros)
        self.lbl_position.setText(f"Propriétaire {idx + 1} sur {nb}")
        self.btn_prec.setEnabled(idx > 0)
        self.btn_suiv.setEnabled(idx < nb - 1)

    def _remplir_details(self):
        if self._placeholder_detail is not None:
            self._layout_detail.removeWidget(self._placeholder_detail)
            self._placeholder_detail.deleteLater()
            self._placeholder_detail = None
        if self.page_detail is not None:
            self._layout_detail.removeWidget(self.page_detail)
            self.page_detail.deleteLater()
            self.page_detail = None
        i = self.combo.currentIndex()
        if i < 0:
            return
        p = self.pros[i]
        # Toutes les rubriques du propriétaire sont visibles dans une seule page.
        self.page_detail = construire_page(
            p, S.PROPRIO_N_SECTIONS, self.opts, scope="lovac_proprio", forcer=True)
        if self.page_detail is None:
            self.page_detail = _message("<i>Aucune donnée renseignée pour ce propriétaire.</i>")
        self._layout_detail.addWidget(self.page_detail, 1)

    def _changer_choix(self, _index):
        self._maj_navigation()
        self._remplir_details()

    def _ouvrir_ligne(self, ligne, _colonne):
        self.combo.setCurrentIndex(ligne)
        self.tabs.setCurrentIndex(1)



# ------------------------------------------------------------------------------
# Fenêtre principale
# ------------------------------------------------------------------------------
class FicheLovacDialog(QDialog):
    def __init__(self, parent, ctx):
        super().__init__(parent)
        self.ctx = ctx
        self.opts = Options()
        self._bases = []
        self.vue = None
        self.resize(820, 680)
        self.setMaximumWidth(LARGEUR_MAX_FICHE)

        lay = QVBoxLayout(self)

        self.entete = QLabel()
        self.entete.setTextFormat(Qt.TextFormat.RichText)
        self.entete.setWordWrap(True)
        lay.addWidget(self.entete)

        # Sélecteur de logement mis en avant quand plusieurs logements sont sous le clic
        nb = len(ctx.entites)
        self.zone_entites = _cadre_mise_en_avant()
        el = QVBoxLayout(self.zone_entites)
        el.setContentsMargins(8, 6, 8, 6)
        el.setSpacing(4)
        haut = QHBoxLayout()
        lbl = QLabel(f"<b>{NOM_LOGEMENT[ctx.mode]} sélectionné :</b>")
        lbl.setTextFormat(Qt.TextFormat.RichText)
        haut.addWidget(lbl)
        self.lbl_position = QLabel()
        self.lbl_position.setStyleSheet("color: gray; font-weight: bold;")
        haut.addWidget(self.lbl_position)
        haut.addStretch()
        el.addLayout(haut)
        ligne = QHBoxLayout()
        self.combo_entite = QComboBox()
        self.combo_entite.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.combo_entite.setMinimumHeight(26)
        for i, e in enumerate(ctx.entites):
            self.combo_entite.addItem(self._libelle(e, i))
        self.combo_entite.currentIndexChanged.connect(self._changer_entite)
        ligne.addWidget(self.combo_entite, 1)
        self.btn_prec = QPushButton("◀ Précédent")
        self.btn_prec.clicked.connect(
            lambda: self.combo_entite.setCurrentIndex(max(0, self.combo_entite.currentIndex() - 1)))
        self.btn_suiv = QPushButton("Suivant ▶")
        self.btn_suiv.clicked.connect(
            lambda: self.combo_entite.setCurrentIndex(
                min(nb - 1, self.combo_entite.currentIndex() + 1)))
        ligne.addWidget(self.btn_prec)
        ligne.addWidget(self.btn_suiv)
        el.addLayout(ligne)
        aide = QLabel("<i>Plusieurs logements se trouvent à cet endroit : changez de logement "
                      "ou utilisez Précédent / Suivant pour mettre à jour la fiche.</i>")
        aide.setTextFormat(Qt.TextFormat.RichText)
        aide.setWordWrap(True)
        aide.setStyleSheet("color: gray;")
        el.addWidget(aide)
        self.zone_entites.setVisible(nb > 1)
        lay.addWidget(self.zone_entites)

        self.tabs = QTabWidget()
        lay.addWidget(self.tabs)

        bas = QHBoxLayout()
        courts = {"fil": "Documentation de la table", "exh": "Documentation de la table", "extff": "Documentation de la table"}
        for texte, (libelle, url) in (("Documentation générale", DOC_GENERALE),
                                      (courts[ctx.mode], DOC_PAR_MODE[ctx.mode])):
            btn_doc = QPushButton(texte)
            btn_doc.setToolTip(f"{libelle} (navigateur)")
            btn_doc.clicked.connect(lambda _checked=False, u=url: self._ouvrir_url(u))
            bas.addWidget(btn_doc)
        btn_aerien = QPushButton("Vue aérienne")
        btn_aerien.setToolTip("Orthophoto centrée sur le logement, dans QGIS "
                              "(flux réglable dans Réglages > Vue aérienne)")
        btn_aerien.clicked.connect(self._vue_aerienne)
        bas.addWidget(btn_aerien)
        bas.addStretch()
        btn_csv = QPushButton("Export CSV…")
        btn_csv.setToolTip("Mêmes informations que la fiche PDF (champs réglables dans Réglages > Export), "
                           "une ligne par logement sous le clic, au format CSV")
        btn_csv.clicked.connect(self._export_csv)
        bas.addWidget(btn_csv)
        btn_pdf = QPushButton("Fiche PDF…")
        btn_pdf.setToolTip("Fiche PDF A4 avec la carte, les champs sélectionnés dans Réglages > Export "
                           "(dont la durée de vacance) et les propriétaires")
        btn_pdf.clicked.connect(self._export_pdf)
        bas.addWidget(btn_pdf)
        btn = QPushButton("Fermer")
        btn.clicked.connect(self.close)
        bas.addWidget(btn)
        lay.addLayout(bas)

        self._maj_navigation()
        self._construire(None)

    # -- documentation, vue aérienne, export ---------------------------------
    @staticmethod
    def _ouvrir_url(url):
        QDesktopServices.openUrl(QUrl(url))

    def _vue_aerienne(self):
        from .lovac_vue import VueAerienneDialog
        if self.vue is not None and not sip.isdeleted(self.vue):
            self.vue.close()
        self.vue = None
        try:
            self.vue = VueAerienneDialog(self, self.ctx)
        except ValueError as err:
            QMessageBox.information(self, "Vue aérienne", str(err))
            return
        self.vue.show()
        self.vue.raise_()

    def _export_csv(self):
        from .lovac_export import exporter_csv, nom_fichier_defaut
        chemin, _ = QFileDialog.getSaveFileName(
            self, "Exporter en CSV", nom_fichier_defaut(self.ctx), "CSV (*.csv)")
        if not chemin:
            return
        if not chemin.lower().endswith(".csv"):
            chemin += ".csv"
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            n = exporter_csv(self.ctx, chemin)
        except Exception as err:
            QApplication.restoreOverrideCursor()
            QMessageBox.critical(self, "Export CSV", f"Échec de l'export : {err}")
            return
        QApplication.restoreOverrideCursor()
        QMessageBox.information(self, "Export CSV", f"{n} ligne(s) exportée(s) :\n{chemin}")

    def _export_pdf(self):
        from .lovac_export import exporter_pdf, nom_fichier_defaut_pdf
        chemin, _ = QFileDialog.getSaveFileName(
            self, "Exporter la fiche en PDF", nom_fichier_defaut_pdf(self.ctx), "PDF (*.pdf)")
        if not chemin:
            return
        if not chemin.lower().endswith(".pdf"):
            chemin += ".pdf"
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            exporter_pdf(self.ctx, chemin)
        except Exception as err:
            QApplication.restoreOverrideCursor()
            QMessageBox.critical(self, "Export PDF", f"Échec de l'export : {err}")
            return
        QApplication.restoreOverrideCursor()
        # Ouvre automatiquement le PDF avec le lecteur associé au système.
        QDesktopServices.openUrl(QUrl.fromLocalFile(chemin))
        QMessageBox.information(self, "Export PDF", f"Fiche PDF créée :\n{chemin}")

    # -- titres & navigation ------------------------------------------------
    def _maj_navigation(self):
        nb, idx = len(self.ctx.entites), self.ctx.index
        self.lbl_position.setText(f"{idx + 1} sur {nb}")
        self.btn_prec.setEnabled(idx > 0)
        self.btn_suiv.setEnabled(idx < nb - 1)

    @staticmethod
    def _adresse(e):
        if e.existe("libvoie") or e.existe("loc_num"):
            return e.get("libvoie") or e.get("loc_num") or ""
        return " ".join(x for x in (e.get("ff_dnvoiri"), e.get("ff_dindic"),
                                    e.get("ff_dvoilib")) if x)

    @classmethod
    def _libelle(cls, e, i):
        ident = e.premier(["ff_idlocal", "invariant"]) or f"Logement n°{i + 1}"
        return " — ".join(m for m in (ident, cls._adresse(e) or None) if m)

    def _maj_titres(self):
        e, mode = self.ctx.entite(), self.ctx.mode
        self.setWindowTitle(f"Fiche LOVAC — {S.NOMS_COURTS[mode]}")
        ident = e.premier(["ff_idlocal", "invariant"]) or ""
        commune = nom_commune(e)
        parts = [f"<b>{NOM_LOGEMENT[mode]} {html.escape(ident)}</b>"]
        for x in (self._adresse(e), commune):
            if x:
                parts.append(html.escape(x))
        self.entete.setText(" — ".join(parts))

    # -- reconstruction -------------------------------------------------------
    def _changer_entite(self, index):
        i = self.tabs.currentIndex()
        base = self._bases[i] if 0 <= i < len(self._bases) else None
        self.ctx.index = max(index, 0)
        self._maj_navigation()
        self._construire(base)

    def _construire(self, base_courante):
        while self.tabs.count():
            w = self.tabs.widget(0)
            self.tabs.removeTab(0)
            w.deleteLater()
        self._bases = []
        self._maj_titres()
        for base, titre, widget in self._onglets():
            self.tabs.addTab(widget, _titre(titre))
            self._bases.append(base)
        if base_courante in self._bases:
            self.tabs.setCurrentIndex(self._bases.index(base_courante))

    def _onglets(self):
        c, e, o = self.ctx, self.ctx.entite(), self.opts
        scope = S.SCOPE_PAR_MODE[c.mode]
        res = []

        def ajouter(base, widget, titre=None):
            if widget is not None:
                res.append((base, titre or base, widget))

        onglets = S.ONGLETS[c.mode]
        nom0, sections0 = onglets[0]
        ajouter(nom0, construire_page(e, sections0, o, forcer=True, scope=scope))
        if c.mode == "extff":
            for nom, sections in onglets[1:]:
                ajouter(nom, construire_page(e, sections, o, scope=scope))
        else:
            # Ordre fonctionnel : logement, caractéristiques (2), vacance,
            # propriétaires, valeur locative, puis mutations.
            for nom, sections in onglets[1:3]:
                ajouter(nom, construire_page(e, sections, o, scope=scope))
            ajouter("Propriétaires", *self._onglet_proprios(e))
            for nom, sections in onglets[3:]:
                ajouter(nom, construire_page(e, sections, o, scope=scope))

        extra = lignes_hors_schema(e, S.CHAMPS_CONNUS[c.mode], o.masquer_vides)
        if extra:
            ajouter("Autres", construire_page(e, [("Champs hors dictionnaire", extra)], o))
        return res

    def _onglet_proprios(self, e):
        """(widget, titre) de l'onglet Propriétaires (lovac_fil / lovac_exh)."""
        pros = proprietaires(e)
        if not pros:
            page = construire_page(
                e, S.PROPRIO_SYNTHESE_SECTIONS, self.opts, scope="lovac",
                note="Aucun propriétaire n'est renseigné pour ce logement.")
            return page, "Propriétaires"
        return PanneauProprietaires(e, pros, self.opts), f"Propriétaires ({len(pros)})"