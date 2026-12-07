# -*- coding: utf-8 -*-
"""Chargement des couches LOVAC (lovac_fil, lovac_exh, extff) depuis PostgreSQL ou GeoPackage."""
import os
import re
import sqlite3

from qgis.PyQt.QtCore import Qt, QThread, QTimer, pyqtSignal
from qgis.PyQt.QtWidgets import (
    QApplication, QButtonGroup, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
    QFormLayout, QFrame, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QProgressBar,
    QPushButton, QRadioButton, QScrollArea, QVBoxLayout, QWidget,
)
from qgis.core import (
    Qgis, QgsDataSourceUri, QgsProject, QgsProviderRegistry, QgsVectorLayer,
)

from .lovac_utils import CLE_ROLE, journaliser, role_couche, role_depuis_champs

TABLES_LOVAC = {
    "lovac_fil": {"label": "Logements vacants depuis plus de 2 ans"},
    "lovac_exh": {"label": "Locaux vacants — exhaustif"},
    "extff": {"label": "Logements des Fichiers fonciers"},
}
# Motifs de nom de table (préfixes / suffixes tolérés : exh_2025, lovac_fil_2025, …)
MOTIFS_TABLES = (
    ("lovac_fil", r"(?:lovac_)?fil"),
    ("lovac_exh", r"(?:lovac_)?exh"),
    ("extff", r"extff"),
)
# Colonne géométrique retenue quand une table en comporte plusieurs (PostgreSQL)
GEOM_PRIORITE = {"geom": 0, "ff_geomloc": 1, "geomloc": 2, "ff_geomrnb": 3, "geomrnb": 4}
CLES_REPLI = ("idpk", "fid", "ogc_fid", "gid", "id", "ff_idlocal", "invariant")


class _LectureSchemasThread(QThread):
    """Lecture des schémas en arrière-plan après choix de la connexion."""
    terminee = pyqtSignal(list)
    erreur = pyqtSignal(str)

    def __init__(self, connexion):
        super().__init__()
        self.connexion = connexion

    def run(self):
        try:
            schemas = self.connexion.schemas()
            noms = sorted({_nom_schema(s) for s in schemas}, key=str.casefold)
            self.terminee.emit(noms)
        except Exception as exc:
            self.erreur.emit(str(exc))


class _LectureTablesThread(QThread):
    """Lecture des métadonnées en arrière-plan pour garder l'interface animée."""
    terminee = pyqtSignal(object)
    erreur = pyqtSignal(str)

    def __init__(self, connexion, schema):
        super().__init__()
        self.connexion = connexion
        self.schema = schema

    def run(self):
        try:
            retenues = {}                    # table -> (priorité de la géométrie, élément)
            for prop in self.connexion.tables(self.schema):
                try:
                    table = prop.tableName()
                    base = _base_table(table)
                    if base is None:
                        try:
                            champs = [f.name() for f in self.connexion.fields(self.schema, table)]
                            role = role_depuis_champs(champs, table)
                            base = {"fil": "lovac_fil", "exh": "lovac_exh",
                                    "extff": "extff"}.get(role)
                        except Exception as err:
                            journaliser(f"Signature des champs illisible pour {table} : {err}")
                    if base is None:
                        continue
                    try:
                        geom = prop.geometryColumn() or ""
                    except Exception:
                        geom = ""
                    if not geom:
                        continue             # les trois tables LOVAC ont une géométrie
                    priorite = GEOM_PRIORITE.get(geom.lower(), 9)
                    if table in retenues and retenues[table][0] <= priorite:
                        continue
                    try:
                        pks = list(prop.primaryKeyColumns() or [])
                    except Exception:
                        pks = []
                    if not pks:
                        cle = self._champ_cle(table, CLES_REPLI)
                        pks = [cle] if cle else []
                    retenues[table] = (priorite, {
                        "schema": self.schema, "table": table, "geom": geom,
                        "pk": pks[0] if pks else "", "year": _annee(table), "base": base})
                except Exception as err:
                    journaliser(f"Table ignorée lors de la lecture du schéma : {err}")
                    continue
            couches = [elt for _p, elt in retenues.values()]
            self.terminee.emit({"couches": couches})
        except Exception as exc:
            self.erreur.emit(str(exc))

    def _champ_cle(self, table, candidats):
        """Premier champ candidat présent dans la table (clé de repli), sinon ''."""
        try:
            noms = {f.name().lower() for f in self.connexion.fields(self.schema, table)}
        except Exception as err:
            journaliser(f"Champs illisibles pour {table} : {err}")
            return ""
        return next((c for c in candidats if c in noms), "")


def _base_table(table_name):
    """Repère la table LOVAC (lovac_fil, lovac_exh, extff) malgré préfixes et suffixes."""
    name = (table_name or "").lower()
    if "stat" in name:                       # table statistique communale : hors périmètre
        return None
    for base, motif in MOTIFS_TABLES:
        if re.search(rf"(?<![a-z0-9]){motif}(?![a-z0-9])", name) or re.fullmatch(motif + r"20\d{2}", name):
            return base
    return None


def _annee(texte):
    """Millésime (20xx) lu dans un nom de table ou de fichier, sinon ''."""
    m = re.search(r"(?<![0-9])(20\d{2})(?![0-9])", texte or "")
    return m.group(1) if m else ""


def _libelle(table, year, base=None):
    """Libellé humain de la couche ; le nom technique reste dans la source."""
    libelle = TABLES_LOVAC.get(base, {}).get("label") or table
    return f"{libelle} — {year}" if year else libelle


def libelles_uniques(items, year, deja_pris=()):
    """Libellés de couche sans doublon (entre eux et avec les couches déjà dans le projet).

    Un libellé qui se répète reçoit le nom de la table, puis celui du fichier GeoPackage,
    puis un numéro en dernier recours.
    """
    libelles = [_libelle(t["table"], year, t["base"]) for t in items]
    pris = set(deja_pris)

    def conflits():
        compte = {}
        for lib in libelles:
            compte[lib] = compte.get(lib, 0) + 1
        return [i for i, lib in enumerate(libelles) if compte[lib] > 1 or lib in pris]

    for cle in ("table", "stem"):
        for i in conflits():
            ajout = items[i].get(cle) or ""
            if ajout and f"[{ajout}]" not in libelles[i]:
                libelles[i] += f" [{ajout}]"
    for n, i in enumerate(conflits(), start=1):
        libelles[i] += f" ({n})"
    return libelles


def _nom_schema(schema):
    if isinstance(schema, str):
        return schema
    for attr in ("name", "schemaName"):
        value = getattr(schema, attr, None)
        if callable(value):
            try:
                return value()
            except Exception as err:
                journaliser(f"Nom de schéma illisible ({attr}) : {err}")
        elif value:
            return str(value)
    return str(schema)


# Rôle (lovac_utils.role_couche) -> nom de table Cerema
ROLE_VERS_TABLE = {"fil": "lovac_fil", "exh": "lovac_exh", "extff": "extff"}


def _cle_source(source):
    """Forme comparable d'une source (chemins Windows / Linux, casse)."""
    return (source or "").replace("\\", "/").lower()


class _SousCoucheGpkg:
    """Descripteur léger compatible avec les métadonnées de sous-couches QGIS."""
    def __init__(self, chemin, nom):
        self._chemin = chemin
        self._nom = nom

    def name(self):
        return self._nom

    def uri(self):
        return f"{self._chemin}|layername={self._nom}"

    def providerKey(self):
        return "ogr"


def _sous_couches_gpkg(chemin):
    """Énumère toutes les tables vectorielles depuis gpkg_contents.

    querySublayers(FastScan) peut ne retourner qu'une partie des tables selon la
    version QGIS/OGR. La table de métadonnées GeoPackage est la source exhaustive.
    """
    try:
        with sqlite3.connect(chemin) as db:
            noms = [r[0] for r in db.execute(
                "SELECT table_name FROM gpkg_contents "
                "WHERE data_type IN ('features', 'attributes') ORDER BY table_name")
            ]
        if noms:
            return [_SousCoucheGpkg(chemin, nom) for nom in noms]
    except Exception as err:
        journaliser(f"Lecture gpkg_contents impossible ({chemin}) : {err}")

    # Repli pour les fichiers non standards ou anciens.
    registre = QgsProviderRegistry.instance()
    drapeau = getattr(getattr(Qgis, "SublayerQueryFlag", None), "FastScan", None)
    details = None
    if drapeau is not None:
        try:
            details = registre.querySublayers(chemin, drapeau)
        except Exception:
            details = None
    if details is None:
        details = registre.querySublayers(chemin)
    return [d for d in details if d.providerKey() == "ogr"]


def lire_geopackages(chemins):
    """
    Repère dans un ou plusieurs GeoPackage les couches LOVAC utiles.
    1) par le nom de la table (même règle que pour PostgreSQL) ;
    2) à défaut, par les champs de la couche (lovac_utils.role_couche).
    Toutes les couches utiles trouvées sont retournées (millésimes ou territoires multiples).
    Format identique à celui de la lecture PostgreSQL.
    """
    couches = []
    for chemin in chemins:
        stem = os.path.splitext(os.path.basename(chemin))[0]
        try:
            sous_couches = _sous_couches_gpkg(chemin)
        except Exception as err:
            journaliser(f"GeoPackage illisible ({chemin}) : {err}")
            continue
        inconnues = []
        for d in sous_couches:
            base = _base_table(d.name())
            if base is None:
                inconnues.append(d)
                continue
            elt = _element_gpkg(d, base, chemin, stem)
            if elt is not None:
                couches.append(elt)
        # Repli : reconnaissance par les champs pour les tables au nom inattendu
        for d in inconnues:
            try:
                essai = QgsVectorLayer(d.uri(), d.name(), "ogr")
                role = role_couche(essai) if essai.isValid() else None
            except Exception as err:
                journaliser(f"Couche {d.name()} ignorée : {err}")
                continue
            base = ROLE_VERS_TABLE.get(role)
            if base is None:
                continue
            elt = _element_gpkg(d, base, chemin, stem)
            if elt is not None:
                couches.append(elt)
    return {"couches": couches}


def _element_gpkg(d, base, chemin, stem):
    """Élément de chargement pour une sous-couche GeoPackage (None si inutilisable)."""
    try:
        essai = QgsVectorLayer(d.uri(), d.name(), "ogr")
        if not essai.isValid():
            return None
        if not essai.isSpatial():
            return None            # les trois tables LOVAC ont une géométrie
    except Exception as err:
        journaliser(f"Couche {d.name()} ignorée : {err}")
        return None
    return {"gpkg": True, "fichier": chemin, "stem": stem, "table": d.name(), "uri": d.uri(),
            "geom": "", "schema": "", "pk": "",
            "year": _annee(d.name()) or _annee(stem), "base": base}


class ImportLovacDialog(QDialog):
    """Choix de la source (PostgreSQL ou GeoPackage), puis chargement des tables LOVAC trouvées."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Importer les couches LOVAC")
        self.setMinimumWidth(560)
        self.setWindowFlag(Qt.WindowType.Window, True)
        self._metadata = QgsProviderRegistry.instance().providerMetadata("postgres")
        self._connections = {}
        self._tables = []
        self._schemas_thread = None
        self._lecture_thread = None
        self._fichiers = []

        layout = QVBoxLayout(self)

        # Source des données : PostgreSQL ou GeoPackage
        ligne_source = QHBoxLayout()
        ligne_source.addWidget(QLabel("Source des données :"))
        self.radio_pg = QRadioButton("PostgreSQL")
        self.radio_gpkg = QRadioButton("GeoPackage")
        self.radio_pg.setChecked(True)
        self.groupe_source = QButtonGroup(self)
        self.groupe_source.addButton(self.radio_pg)
        self.groupe_source.addButton(self.radio_gpkg)
        ligne_source.addWidget(self.radio_pg)
        ligne_source.addWidget(self.radio_gpkg)
        ligne_source.addStretch()
        layout.addLayout(ligne_source)

        self.intro = QLabel()
        self.intro.setWordWrap(True)
        layout.addWidget(self.intro)

        # Zone PostgreSQL
        self.zone_pg = QWidget()
        form = QFormLayout(self.zone_pg)
        form.setContentsMargins(0, 0, 0, 0)
        self.combo_connexion = QComboBox()
        self.combo_connexion.currentIndexChanged.connect(self._charger_schemas)
        form.addRow("Connexion PostgreSQL :", self.combo_connexion)

        self.combo_schema = QComboBox()
        self.combo_schema.currentIndexChanged.connect(self._analyser_tables)
        form.addRow("Schéma :", self.combo_schema)
        layout.addWidget(self.zone_pg)

        # Zone GeoPackage
        self.zone_gpkg = QWidget()
        ligne_gpkg = QHBoxLayout(self.zone_gpkg)
        ligne_gpkg.setContentsMargins(0, 0, 0, 0)
        ligne_gpkg.addWidget(QLabel("Fichier(s) GeoPackage :"))
        self.edit_gpkg = QLineEdit()
        self.edit_gpkg.setReadOnly(True)
        self.edit_gpkg.setPlaceholderText("Choisissez un ou plusieurs fichiers .gpkg")
        ligne_gpkg.addWidget(self.edit_gpkg, 1)
        self.btn_gpkg = QPushButton("Parcourir…")
        self.btn_gpkg.clicked.connect(self._parcourir_gpkg)
        ligne_gpkg.addWidget(self.btn_gpkg)
        layout.addWidget(self.zone_gpkg)
        self.zone_gpkg.hide()

        form = QFormLayout()
        self.edit_millesime = QLineEdit()
        self.edit_millesime.setPlaceholderText("Ex. : 2024")
        self.edit_millesime.setMaxLength(4)
        self.edit_millesime.setToolTip(
            "Millésime LOVAC à charger (repris du nom des tables s'il y figure)."
        )
        self.edit_millesime.textChanged.connect(self._actualiser_resume)
        form.addRow("Millésime (obligatoire) :", self.edit_millesime)
        layout.addLayout(form)

        self.lbl_resultat = QLabel("Sélectionnez une connexion.")
        self.lbl_resultat.setWordWrap(True)
        self.lbl_resultat.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.scroll_resultat = QScrollArea()
        self.scroll_resultat.setWidgetResizable(True)
        self.scroll_resultat.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll_resultat.setWidget(self.lbl_resultat)
        self.scroll_resultat.setMinimumHeight(110)
        layout.addWidget(self.scroll_resultat, 1)

        self.lbl_attente = QLabel("Connexion et lecture en cours…")
        self.lbl_attente.hide()
        layout.addWidget(self.lbl_attente)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        self.progress.setStyleSheet("QProgressBar { min-height: 9px; } QProgressBar::chunk { width: 28px; }")
        self.progress.hide()
        layout.addWidget(self.progress)
        self._animation = 0
        self._timer_animation = QTimer(self)
        self._timer_animation.setInterval(90)
        self._timer_animation.timeout.connect(self._animer_attente)

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Cancel | QDialogButtonBox.StandardButton.Ok
        )
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Charger dans QGIS")
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Annuler")
        self.buttons.accepted.connect(self._valider)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)

        self.setSizeGripEnabled(False)
        self.setFixedWidth(600)
        self.radio_pg.toggled.connect(self._changer_source)
        self._lister_connexions()
        self._maj_intro()
        self.setFixedHeight(self.sizeHint().height())

    # -- source PostgreSQL / GeoPackage -----------------------------------------
    def _mode_gpkg(self):
        return self.radio_gpkg.isChecked()

    def _maj_intro(self):
        if self._mode_gpkg():
            self.intro.setText(
                "Sélectionnez un ou plusieurs fichiers GeoPackage LOVAC. Toutes les couches "
                "utiles qu'ils contiennent (lovac_fil, lovac_exh, extff) sont repérées et "
                "chargées. Les fichiers ne sont pas modifiés."
            )
        else:
            self.intro.setText(
                "Sélectionnez une connexion PostgreSQL déjà enregistrée dans QGIS. "
                "Si elle n'existe pas, créez-la d'abord dans le gestionnaire "
                "des sources de données de QGIS. Ce plugin ne crée ni ne modifie "
                "aucune connexion ou donnée PostgreSQL."
            )

    def _changer_source(self, *_):
        self._tables = []
        self.edit_millesime.clear()
        gpkg = self._mode_gpkg()
        self.zone_pg.setVisible(not gpkg)
        self.zone_gpkg.setVisible(gpkg)
        self._maj_intro()
        if gpkg:
            self.lbl_resultat.setText("Choisissez un ou plusieurs fichiers GeoPackage.")
            self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(False)
        else:
            self._charger_schemas()
        self.setFixedHeight(self.sizeHint().height())

    def _parcourir_gpkg(self):
        chemins, _ = QFileDialog.getOpenFileNames(
            self, "Choisir des fichiers GeoPackage", "", "GeoPackage (*.gpkg)")
        if not chemins:
            return
        self._fichiers = list(chemins)
        self.edit_gpkg.setText("; ".join(os.path.basename(c) for c in chemins))
        self.edit_gpkg.setToolTip("\n".join(chemins))
        self.edit_millesime.clear()
        self.lbl_resultat.setText("Lecture des GeoPackage…")
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            resultat = lire_geopackages(self._fichiers)
        except Exception as err:
            QApplication.restoreOverrideCursor()
            self._tables = []
            self.lbl_resultat.setText(f"Impossible de lire ce GeoPackage. Détail : {err}")
            self._actualiser_resume()
            return
        QApplication.restoreOverrideCursor()
        self._tables_lues(resultat)

    def _demarrer_attente(self, message):
        self.lbl_attente.setText(message)
        self.lbl_attente.show()
        self.progress.setRange(0, 100)
        self.progress.setTextVisible(False)
        self.progress.show()
        self._animation = 0
        self.progress.setValue(0)
        self._timer_animation.start()
        self.combo_connexion.setEnabled(False)
        self.combo_schema.setEnabled(False)
        self.edit_millesime.setEnabled(False)
        self.radio_pg.setEnabled(False)
        self.radio_gpkg.setEnabled(False)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(False)

    def _lister_connexions(self):
        self.combo_connexion.clear()
        self._connections = {}
        if self._metadata is None:
            self.lbl_resultat.setText("Le fournisseur PostgreSQL de QGIS n'est pas disponible.")
            self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(False)
            return
        try:
            self._connections = dict(self._metadata.connections(False))
        except Exception as exc:
            self.lbl_resultat.setText(f"Impossible de lire les connexions PostgreSQL de QGIS : {exc}")
            self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(False)
            return
        self.combo_connexion.addItem("— Sélectionner une connexion —", None)
        for name in sorted(self._connections, key=str.casefold):
            self.combo_connexion.addItem(name, name)
        self.combo_connexion.setCurrentIndex(0)
        if not self._connections:
            self.lbl_resultat.setText(
                "Aucune connexion PostgreSQL enregistrée dans QGIS. "
                "Créez d'abord la connexion dans le gestionnaire des sources "
                "de données de QGIS, puis relancez cet outil."
            )
        else:
            self.lbl_resultat.setText(
                "Choisissez une connexion PostgreSQL. "
                "Aucune demande de mot de passe ne sera faite avant ce choix."
            )
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(False)

    def _connexion(self):
        name = self.combo_connexion.currentData()
        return self._connections.get(name)

    def _charger_schemas(self, *_):
        self.combo_schema.blockSignals(True)
        self.combo_schema.clear()
        self.combo_schema.blockSignals(False)
        self._tables = []
        self.edit_millesime.clear()

        conn = self._connexion()
        if conn is None:
            self.lbl_resultat.setText("Choisissez une connexion PostgreSQL.")
            self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(False)
            return

        self.lbl_resultat.setText(
            "Connexion sélectionnée : lecture des schémas PostgreSQL… "
            "Si nécessaire, QGIS peut maintenant demander le mot de passe."
        )
        self._demarrer_attente("Connexion à la base PostgreSQL et lecture des schémas…")
        self._schemas_thread = _LectureSchemasThread(conn)
        self._schemas_thread.terminee.connect(self._schemas_lus)
        self._schemas_thread.erreur.connect(self._erreur_lecture_schemas)
        self._schemas_thread.start()

    def _schemas_lus(self, noms):
        self._fin_attente()
        self.combo_schema.blockSignals(True)
        self.combo_schema.clear()
        self.combo_schema.addItem("— Sélectionner un schéma —", None)
        for name in noms:
            self.combo_schema.addItem(name, name)
        self.combo_schema.blockSignals(False)

        if not noms:
            self.lbl_resultat.setText(
                "Aucun schéma accessible avec cette connexion. "
                "Vérifiez les droits de lecture."
            )
        else:
            self.lbl_resultat.setText(
                "Connexion OK. Sélectionnez le schéma contenant les tables LOVAC."
            )
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(False)

    def _erreur_lecture_schemas(self, erreur):
        self._fin_attente()
        self.lbl_resultat.setText(
            "Impossible de lire les schémas de cette connexion. "
            f"Vérifiez les identifiants et les droits de lecture. Détail : {erreur}"
        )
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(False)

    def _animer_attente(self):
        self._animation = (self._animation + 7) % 100
        self.progress.setValue(self._animation)

    def _analyser_tables(self, *_):
        self._tables = []
        self.edit_millesime.clear()
        conn = self._connexion()
        schema = self.combo_schema.currentData()
        if conn is None or not schema:
            self.lbl_resultat.setText("Sélectionnez un schéma.")
            self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(False)
            return

        self.lbl_resultat.setText(f"Lecture des tables du schéma « {schema} »…")
        self._demarrer_attente(f"Analyse des tables du schéma « {schema} »…")
        self._lecture_thread = _LectureTablesThread(conn, schema)
        self._lecture_thread.terminee.connect(self._tables_lues)
        self._lecture_thread.erreur.connect(self._erreur_lecture_tables)
        self._lecture_thread.start()

    def _fin_attente(self):
        self._timer_animation.stop()
        self.progress.hide()
        self.lbl_attente.hide()
        self.combo_connexion.setEnabled(True)
        self.combo_schema.setEnabled(True)
        self.edit_millesime.setEnabled(True)
        self.radio_pg.setEnabled(True)
        self.radio_gpkg.setEnabled(True)
        self.btn_gpkg.setEnabled(True)

    def _tables_lues(self, resultat):
        self._tables = resultat.get("couches", [])
        self._fin_attente()
        if not self._tables and self._mode_gpkg():
            self.lbl_resultat.setText(
                "Aucune couche reconnue dans ce GeoPackage : vérifiez la présence des tables "
                "lovac_fil, lovac_exh ou extff."
            )
        elif not self._tables:
            self.lbl_resultat.setText(
                "Aucune table LOVAC avec géométrie reconnue : vérifiez la présence de "
                "lovac_fil, lovac_exh ou extff dans ce schéma."
            )
        else:
            annees = {t["year"] for t in self._tables}
            if len(annees) == 1 and "" not in annees:
                self.edit_millesime.setText(annees.pop())
                self.lbl_resultat.setText("Tables repérées. Millésime lu dans leur nom (modifiable).")
            else:
                self.lbl_resultat.setText("Tables repérées. Saisissez le millésime.")
        self._actualiser_resume()

    def _erreur_lecture_tables(self, erreur):
        self._fin_attente()
        self._tables = []
        self.lbl_resultat.setText(
            "Impossible de lire les tables de ce schéma. Vérifiez les droits PostgreSQL. "
            f"Détail : {erreur}"
        )
        self._actualiser_resume()

    def _tables_pour_millesime(self):
        return list(self._tables) if self.edit_millesime.text().strip() else []

    def _actualiser_resume(self, *_):
        year = self.edit_millesime.text().strip()
        nombre = {}
        for t in self._tables:
            nombre[t["base"]] = nombre.get(t["base"], 0) + 1
        lignes = []
        for base, info in TABLES_LOVAC.items():
            n = nombre.get(base, 0)
            statut = "Absente" if n == 0 else ("OK" if n == 1 else f"OK ({n} couches)")
            lignes.append(f"{info['label']} : {statut}")
        lignes.append("")
        lignes.append("Au moins une des trois tables suffit pour charger.")
        msg = "\n".join(lignes)
        if not year:
            msg += "\n\nSaisissez le millésime pour activer le chargement."
        elif not re.fullmatch(r"20\d{2}", year):
            msg += "\n\nLe millésime doit être saisi sur quatre chiffres (ex. : 2024)."
        self.lbl_resultat.setText(msg)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(
            bool(self._tables) and bool(re.fullmatch(r"20\d{2}", year))
        )

    def _valider(self):
        year = self.edit_millesime.text().strip()
        tables = self._tables_pour_millesime()
        if not re.fullmatch(r"20\d{2}", year):
            QMessageBox.warning(
                self, "Millésime incorrect",
                "Saisissez un millésime sur quatre chiffres (ex. : 2024)."
            )
            return

        if not tables:
            QMessageBox.warning(
                self, "Aucune couche spatiale",
                "Aucune couche exploitable n'a été trouvée dans la source sélectionnée."
            )
            return

        base_uri = None
        if not self._mode_gpkg():
            conn = self._connexion()
            try:
                base_uri = conn.uri()
                if not base_uri:
                    raise RuntimeError("La connexion sélectionnée ne fournit pas d'URI valide.")
            except Exception as exc:
                QMessageBox.critical(self, "Connexion PostgreSQL", str(exc))
                return

        project = QgsProject.instance()
        root = project.layerTreeRoot()
        group_name = year
        group = root.findGroup(group_name) or root.addGroup(group_name)
        added, skipped, errors = [], [], []
        existing_sources = {_cle_source(layer.source()) for layer in project.mapLayers().values()}

        self.lbl_attente.setText("Ajout des couches dans le projet…")
        self.lbl_attente.show()
        self.progress.setRange(0, max(len(tables), 1))
        self.progress.setValue(0)
        self.progress.setTextVisible(True)
        self.progress.setFormat("%p %")
        self.progress.show()
        self._timer_animation.stop()
        self.combo_connexion.setEnabled(False)
        self.combo_schema.setEnabled(False)
        self.edit_millesime.setEnabled(False)
        self.radio_pg.setEnabled(False)
        self.radio_gpkg.setEnabled(False)
        self.btn_gpkg.setEnabled(False)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(False)
        QApplication.processEvents()

        tables.sort(key=lambda t: (t["base"], t["table"]))
        libelles = libelles_uniques(
            tables, year, {lyr.name() for lyr in project.mapLayers().values()})
        for numero, item in enumerate(tables, start=1):
            self.progress.setValue(numero)
            self.lbl_attente.setText(
                f"Ajout des couches dans le projet… ({numero}/{len(tables)})"
            )
            QApplication.processEvents()
            label = libelles[numero - 1]
            try:
                if item.get("gpkg"):
                    source = item["uri"]
                    fournisseur = "ogr"
                else:
                    uri = QgsDataSourceUri(base_uri)
                    uri.setDataSource(
                        item["schema"], item["table"], item["geom"], "", item["pk"]
                    )
                    source = uri.uri(False)
                    fournisseur = "postgres"
                if _cle_source(source) in existing_sources:
                    skipped.append(item)
                    continue
                layer = QgsVectorLayer(source, label, fournisseur)
                if not layer.isValid():
                    errors.append(
                        f"{label} : couche {'GeoPackage' if fournisseur == 'ogr' else 'PostgreSQL'} "
                        "invalide (géométrie ou clé primaire à vérifier)."
                    )
                    continue
                # Le nom affiché est un libellé utilisateur ; mémoriser le rôle
                # métier dans le format attendu par role_couche (fil/exh/extff).
                role = {"lovac_fil": "fil", "lovac_exh": "exh", "extff": "extff"}.get(item["base"])
                if role:
                    layer.setCustomProperty(CLE_ROLE, role)
                project.addMapLayer(layer, False)
                group.addLayer(layer)
                existing_sources.add(_cle_source(source))
                added.append(item)
            except Exception as exc:
                errors.append(
                    f"{item['table']} ({item['geom'] or 'sans géométrie'}) : {exc}"
                )

        self._fin_attente()

        summary = []
        if added:
            summary.append(
                f"{len(added)} couche(s) ajoutée(s) dans le groupe « {group_name} »"
            )
        if skipped:
            summary.append(
                f"{len(skipped)} couche(s) déjà présentes, non dupliquées"
            )
        if errors:
            summary.append("Échecs :\n" + "\n".join(errors))
        if not summary:
            summary.append("Aucune couche n'a été ajoutée.")
        QMessageBox.information(
            self, "Chargement des couches LOVAC", "\n\n".join(summary)
        )
        self.accept()