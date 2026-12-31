# -*- coding: utf-8 -*-
"""
Launcher G.O.T — Arma 3 (v2.2.0-proto)
Interface sombre à 3 onglets (Serveur, Solo / Mods & Presets, Paramètres avancés) :
- Reçoit le statut serveur en temps réel via WebSocket (ClientStatutWS) avec
  repli HTTP doux si déconnecté, et interroge Steam A2S sur événement
- Vérifie appworkshop_107410.acf avant d'autoriser le clic sur REJOINDRE LE SERVEUR
- Permet de composer des presets de mods locaux avec aperçu, dépendances Steam Workshop et lancement Solo / Éditeur
- Gère les paramètres avancés de lancement et l'auto-mise à jour GitHub Releases
"""

import os
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from PIL import Image, ImageTk

from auto_update import telecharger_et_preparer_maj, verifier_mise_a_jour
from client_ws import ClientStatutWS
from config_joueur import (
    URL_STATUT_DISTANT_DEFAUT,
    charger_config_joueur,
    sauvegarder_config_joueur,
    url_ws_depuis_url_statut,
)
from dependances_steam import (
    analyser_dependances_selection,
    lire_cache_dependances,
    recuperer_infos_workshop,
    telecharger_image_mod,
)
from detection_steam import (
    lister_profils_arma3,
    trouver_arma3_exe,
    trouver_bibliotheques_steam,
    trouver_chemin_steam,
    trouver_workshop_arma3,
)
from gestion_mimalloc import installer_mimalloc, nom_malloc_mimalloc_local
from lanceur_arma import (
    lancer_arma3,
    ouvrir_dernier_rpt_client,
    ouvrir_dossier_mod,
    ouvrir_mod_steam,
    ouvrir_telechargements_steam,
    steam_est_lance,
)
from jonctions_workshop import synchroniser_jonctions_workshop
from manifeste import (
    construire_profil_depuis_statut_distant,
    extraire_connexion_statut,
    recuperer_statut_distant,
    verifier_mods_profil,
)
from presets_mods import (
    URL_WORKSHOP_BASE,
    charger_presets,
    charger_presets_missions,
    definir_preset,
    enregistrer_preset_mission,
    formater_taille_octets,
    lire_details_mod,
    lister_mods_workshop_locaux,
    supprimer_preset,
    supprimer_preset_mission,
)
from requete_a2s import interroger_info_a2s, interroger_joueurs_a2s
from themes_got import THEME_DEFAUT, obtenir_theme, options_themes
from verification_maj import lire_etat_maj_en_cache, verifier_maj_mods

VERSION_LAUNCHER = "v2.4.0-proto"
INTERVALLE_SECOURS_MS = 8000
LIBELLE_PROFIL_DEFAUT = "(Défaut Arma 3)"

OPTIONS_APRES_LANCEMENT = (
    ("garder", "Garder le launcher ouvert"),
    ("reduire", "Réduire le launcher"),
    ("fermer", "Fermer le launcher"),
)

OPTIONS_SERVEUR_DEFAUT = (
    ("", "Auto (selon statut en ligne)"),
    ("dev", "dev"),
    ("milsim", "milsim"),
    ("liberation", "liberation"),
)

# Palette dynamique DA Arma 3 / G.O.T (Acier NATO par défaut)
_CONFIG_THEME_INIT = charger_config_joueur()
_PALETTE_ACTIVE = obtenir_theme(_CONFIG_THEME_INIT.get("theme", THEME_DEFAUT))
COULEUR_FOND = _PALETTE_ACTIVE["fond"]
COULEUR_CARTE = _PALETTE_ACTIVE["carte"]
COULEUR_BORDURE = _PALETTE_ACTIVE["bordure"]
COULEUR_TEXTE = _PALETTE_ACTIVE["texte"]
COULEUR_TEXTE_SECONDAIRE = _PALETTE_ACTIVE["texte_secondaire"]
COULEUR_VERT = _PALETTE_ACTIVE["vert"]
COULEUR_VERT_FONCE = _PALETTE_ACTIVE["vert_fonce"]
COULEUR_ROUGE = _PALETTE_ACTIVE["rouge"]
COULEUR_BLEU = _PALETTE_ACTIVE["accent"]
COULEUR_ORANGE = _PALETTE_ACTIVE["orange"]
COULEUR_BOUTON_NEUTRE = _PALETTE_ACTIVE["bouton_neutre"]
COULEUR_BOUTON_SURVOL = _PALETTE_ACTIVE["bouton_survol"]
OPTIONS_THEMES = tuple(options_themes())


class LauncherGOT:
    """Fenêtre principale du launcher dédié G.O.T pour Arma 3."""

    def __init__(self, racine):
        self.racine = racine
        self.racine.title(f"Launcher G.O.T — Arma 3 ({VERSION_LAUNCHER})")
        self.racine.geometry("920x690")
        self.racine.minsize(780, 520)
        self.racine.configure(bg=COULEUR_FOND)

        self.config = charger_config_joueur()
        self.chemin_steam = trouver_chemin_steam()
        self.bibliotheques = trouver_bibliotheques_steam(self.chemin_steam)
        self.arma3_exe = self._resoudre_arma3_exe()
        self.dossier_workshop, self.chemin_acf = trouver_workshop_arma3(
            self.bibliotheques
        )
        self.profils_arma3 = lister_profils_arma3()

        self.statut_distant = None
        self.connexion_distante = None
        self.profil_actif = None
        self.serveur_a2s_info = None
        self.resultats_mods = []
        self.mods_par_iid = {}
        self.signature_mods_precedente = None

        self.scan_en_cours = False
        self.a2s_en_cours = False
        self.verif_mods_en_cours = False
        self.lancement_en_cours = False
        self._fermeture_demandee = False
        self._annulation_lancement = threading.Event()
        self._after_secours_id = None
        self._after_notif_id = None

        self.ws_etat = "deconnecte"
        self.client_ws = None
        self._url_ws_active = ""
        self._etat_serveur_precedent = None

        # État onglet Solo / Mods & Presets
        self.mods_workshop_locaux = []
        self.mods_solo_par_id = {}
        self.mods_solo_coches = set()
        self.tri_solo_colonne = "active"
        self.tri_solo_desc = False
        self.solo_entetes_tri = {}
        self.solo_lignes_widgets = {}
        self.mod_solo_ouvert_id = None
        self.cadre_accordeon_solo = None
        self.widgets_accordeon_solo = {}
        self.photo_mod_solo_courante = None
        self.solo_deps_bloquantes = False
        self.solo_deps_installees_manquantes = []
        self._mods_solo_fetch_en_cours = set()
        self._scan_deps_solo_en_cours = False
        self.presets_mods = charger_presets()
        self.presets_missions = charger_presets_missions()
        self.mode_preset_solo = "perso"
        self.etats_maj_workshop = {}
        self._verif_maj_workshop_en_cours = False
        self.scan_solo_en_cours = False

        # État auto-update & mimalloc
        self.info_maj_dispo = None
        self.verif_maj_en_cours = False
        self.telechargement_maj_en_cours = False
        self._install_mimalloc_en_cours = False

        self.racine.protocol("WM_DELETE_WINDOW", self._fermer_application)

        self._configurer_styles()
        self._construire_interface()
        self._charger_etat_initial_solo()
        self._charger_parametres_dans_formulaire()

        self._lancer_rafraichissement_complet()
        self._demarrer_client_ws()
        self._verifier_mimalloc_au_demarrage()
        self._verifier_maj_au_demarrage()
        self._planifier_boucle_secours()

    # ------------------------------------------------------------------
    # Utilitaires généraux et fermeture propre
    # ------------------------------------------------------------------

    def _resoudre_arma3_exe(self):
        chemin_manuel = (self.config.get("chemin_arma3_exe") or "").strip()
        return chemin_manuel or trouver_arma3_exe(self.bibliotheques)

    def _planifier_ui(self, fn):
        """Exécute un callback sur le thread Tkinter si la fenêtre existe encore."""
        if self._fermeture_demandee:
            return
        try:
            self.racine.after(0, lambda: None if self._fermeture_demandee else fn())
        except (tk.TclError, RuntimeError):
            pass

    def _fermer_application(self):
        """Arrête proprement le client WebSocket, les tâches et ferme la fenêtre."""
        if self._fermeture_demandee:
            return
        self._fermeture_demandee = True
        self._annulation_lancement.set()

        for attr in ("_after_secours_id", "_after_notif_id"):
            identifiant = getattr(self, attr, None)
            if identifiant is not None:
                try:
                    self.racine.after_cancel(identifiant)
                except tk.TclError:
                    pass
                setattr(self, attr, None)

        if self.client_ws is not None:
            try:
                self.client_ws.arreter(timeout=1.5)
            except Exception:
                pass
            self.client_ws = None

        try:
            self.racine.destroy()
        except tk.TclError:
            pass

    def _creer_bouton(self, parent, texte, commande, bg=COULEUR_BOUTON_NEUTRE, fg=COULEUR_TEXTE, padx=12, pady=8, **kwargs):
        return tk.Button(
            parent,
            text=texte,
            bg=bg,
            fg=fg,
            activebackground=COULEUR_BOUTON_SURVOL,
            activeforeground=COULEUR_TEXTE,
            relief="flat",
            padx=padx,
            pady=pady,
            cursor="hand2",
            command=commande,
            **kwargs,
        )

    # ------------------------------------------------------------------
    # Styles & construction globale (En-tête, Bannière MàJ, Notebook)
    # ------------------------------------------------------------------

    def _configurer_styles(self):
        style = ttk.Style()
        style.theme_use("clam")

        style.configure(
            "GOT.TNotebook",
            background=COULEUR_FOND,
            borderwidth=0,
            tabmargins=(0, 0, 0, 0),
        )
        style.configure(
            "GOT.TNotebook.Tab",
            background=COULEUR_BOUTON_NEUTRE,
            foreground=COULEUR_TEXTE_SECONDAIRE,
            bordercolor=COULEUR_BORDURE,
            lightcolor=COULEUR_BOUTON_NEUTRE,
            darkcolor=COULEUR_BOUTON_NEUTRE,
            focuscolor=COULEUR_CARTE,
            padding=(16, 7),
            font=("Segoe UI", 9, "bold"),
        )
        style.map(
            "GOT.TNotebook.Tab",
            background=[
                ("selected", COULEUR_CARTE),
                ("active", COULEUR_BOUTON_SURVOL),
            ],
            foreground=[
                ("selected", COULEUR_TEXTE),
                ("active", COULEUR_TEXTE),
            ],
            lightcolor=[("selected", COULEUR_CARTE)],
            darkcolor=[("selected", COULEUR_CARTE)],
        )

        style.configure(
            "GOT.Treeview",
            background=COULEUR_CARTE,
            foreground=COULEUR_TEXTE,
            fieldbackground=COULEUR_CARTE,
            borderwidth=0,
            rowheight=24,
            font=("Segoe UI", 9),
        )
        style.configure(
            "GOT.Treeview.Heading",
            background=COULEUR_BOUTON_NEUTRE,
            foreground=COULEUR_TEXTE,
            relief="flat",
            font=("Segoe UI", 9, "bold"),
        )
        style.map(
            "GOT.Treeview",
            background=[("selected", COULEUR_BLEU)],
            foreground=[("selected", "#FFFFFF")],
        )

        style.configure(
            "GOT.TCombobox",
            fieldbackground=COULEUR_CARTE,
            background=COULEUR_BOUTON_NEUTRE,
            foreground=COULEUR_TEXTE,
            arrowcolor=COULEUR_TEXTE,
            bordercolor=COULEUR_BORDURE,
            padding=4,
        )
        style.map(
            "GOT.TCombobox",
            fieldbackground=[("readonly", COULEUR_CARTE)],
            foreground=[("readonly", COULEUR_TEXTE)],
            selectbackground=[("readonly", COULEUR_CARTE)],
            selectforeground=[("readonly", COULEUR_TEXTE)],
        )

        style.configure(
            "GOT.Vertical.TScrollbar",
            background=COULEUR_BOUTON_NEUTRE,
            troughcolor=COULEUR_FOND,
            bordercolor=COULEUR_BORDURE,
            arrowcolor=COULEUR_TEXTE_SECONDAIRE,
        )

    def _construire_interface(self):
        conteneur = tk.Frame(self.racine, bg=COULEUR_FOND, padx=14, pady=12)
        conteneur.pack(fill="both", expand=True)

        # En-tête principal
        entete = tk.Frame(conteneur, bg=COULEUR_FOND)
        entete.pack(fill="x", pady=(0, 8))
        tk.Label(
            entete,
            text="LAUNCHER G.O.T — ARMA 3",
            font=("Segoe UI", 14, "bold"),
            fg=COULEUR_TEXTE,
            bg=COULEUR_FOND,
        ).pack(side="left")
        tk.Label(
            entete,
            text=f"  {VERSION_LAUNCHER}  •  Sans BattlEye",
            font=("Segoe UI", 9),
            fg=COULEUR_TEXTE_SECONDAIRE,
            bg=COULEUR_FOND,
        ).pack(side="left", pady=(4, 0))
        self.lbl_steam = tk.Label(
            entete,
            text="Steam : vérification…",
            font=("Segoe UI", 9, "bold"),
            fg=COULEUR_TEXTE_SECONDAIRE,
            bg=COULEUR_FOND,
        )
        self.lbl_steam.pack(side="right")

        # Bannière discrète de mise à jour (affichée uniquement si MàJ disponible)
        self.cadre_maj = tk.Frame(
            conteneur,
            bg=COULEUR_CARTE,
            highlightbackground=COULEUR_BLEU,
            highlightthickness=1,
            padx=12,
            pady=7,
        )
        self.lbl_maj_info = tk.Label(
            self.cadre_maj,
            text="",
            font=("Segoe UI", 9, "bold"),
            fg=COULEUR_TEXTE,
            bg=COULEUR_CARTE,
            anchor="w",
        )
        self.lbl_maj_info.pack(side="left", fill="x", expand=True)

        self.btn_maj_fermer = self._creer_bouton(
            self.cadre_maj,
            "✕",
            self._masquer_banniere_maj,
            bg=COULEUR_BOUTON_NEUTRE,
            fg=COULEUR_TEXTE_SECONDAIRE,
            padx=8,
            pady=3,
            font=("Segoe UI", 8, "bold"),
        )
        self.btn_maj_fermer.pack(side="right", padx=(6, 0))

        self.btn_maj_installer = self._creer_bouton(
            self.cadre_maj,
            "Mettre à jour",
            self._on_installer_maj,
            bg=COULEUR_BLEU,
            fg="#FFFFFF",
            padx=12,
            pady=4,
            font=("Segoe UI", 9, "bold"),
        )
        self.btn_maj_installer.pack(side="right")

        # Notebook à 3 onglets
        self.notebook = ttk.Notebook(conteneur, style="GOT.TNotebook")
        self.notebook.pack(fill="both", expand=True)

        self.onglet_serveur = tk.Frame(self.notebook, bg=COULEUR_FOND, pady=8)
        self.onglet_solo = tk.Frame(self.notebook, bg=COULEUR_FOND, pady=8)
        self.onglet_parametres = tk.Frame(self.notebook, bg=COULEUR_FOND, pady=8)

        self.notebook.add(self.onglet_serveur, text="Serveur")
        self.notebook.add(self.onglet_solo, text="Solo / Mods & Presets")
        self.notebook.add(self.onglet_parametres, text="Paramètres avancés")

        self._construire_onglet_serveur(self.onglet_serveur)
        self._construire_onglet_solo(self.onglet_solo)
        self._construire_onglet_parametres(self.onglet_parametres)

        self.lbl_statut_bas = tk.Label(
            conteneur,
            text="",
            font=("Segoe UI", 8),
            fg=COULEUR_TEXTE_SECONDAIRE,
            bg=COULEUR_FOND,
            anchor="w",
        )
        self.lbl_statut_bas.pack(fill="x", pady=(6, 0))

    # ------------------------------------------------------------------
    # Onglet 1 : Serveur (face avant simple)
    # ------------------------------------------------------------------

    def _construire_onglet_serveur(self, parent):
        # Carte état serveur en direct
        carte_srv = tk.Frame(
            parent,
            bg=COULEUR_CARTE,
            highlightbackground=COULEUR_BORDURE,
            highlightthickness=1,
            padx=14,
            pady=12,
        )
        carte_srv.pack(fill="x", pady=(0, 10))

        ligne_etat = tk.Frame(carte_srv, bg=COULEUR_CARTE)
        ligne_etat.pack(fill="x")

        self.lbl_etat_serveur = tk.Label(
            ligne_etat,
            text="● Interrogation du statut en ligne…",
            font=("Segoe UI", 12, "bold"),
            fg=COULEUR_ORANGE,
            bg=COULEUR_CARTE,
            anchor="w",
        )
        self.lbl_etat_serveur.pack(side="left", fill="x", expand=True)

        self.lbl_ws_etat = tk.Label(
            ligne_etat,
            text="WS: ●",
            font=("Segoe UI", 8, "bold"),
            fg=COULEUR_ORANGE,
            bg=COULEUR_CARTE,
            anchor="e",
        )
        self.lbl_ws_etat.pack(side="right")

        self.lbl_notif_pret = tk.Label(
            ligne_etat,
            text="",
            font=("Segoe UI", 8, "bold"),
            fg=COULEUR_VERT,
            bg=COULEUR_CARTE,
            padx=8,
        )

        self.lbl_details_serveur = tk.Label(
            carte_srv,
            text="Synchronisation avec le serveur de statut G.O.T…",
            font=("Segoe UI", 9),
            fg=COULEUR_TEXTE_SECONDAIRE,
            bg=COULEUR_CARTE,
            anchor="w",
        )
        self.lbl_details_serveur.pack(fill="x", pady=(4, 0))

        self.lbl_message_info = tk.Label(
            carte_srv,
            text="",
            font=("Segoe UI", 9, "bold"),
            fg=COULEUR_ORANGE,
            bg=COULEUR_CARTE,
            anchor="w",
        )

        # Deux panneaux joueurs côte à côte : Arma 3 (A2S) et Vocal TFAR
        cadre_joueurs = tk.Frame(parent, bg=COULEUR_FOND)
        cadre_joueurs.pack(fill="x", pady=(0, 10))
        cadre_joueurs.columnconfigure(0, weight=1, uniform="joueurs")
        cadre_joueurs.columnconfigure(1, weight=1, uniform="joueurs")

        carte_arma = tk.Frame(
            cadre_joueurs,
            bg=COULEUR_CARTE,
            highlightbackground=COULEUR_BORDURE,
            highlightthickness=1,
            padx=12,
            pady=8,
        )
        carte_arma.grid(row=0, column=0, sticky="nsew", padx=(0, 5))
        self.lbl_titre_arma = tk.Label(
            carte_arma,
            text="JOUEURS ARMA 3 (0)",
            font=("Segoe UI", 8, "bold"),
            fg=COULEUR_TEXTE_SECONDAIRE,
            bg=COULEUR_CARTE,
            anchor="w",
        )
        self.lbl_titre_arma.pack(fill="x")
        self.lbl_liste_arma = tk.Label(
            carte_arma,
            text="Aucun joueur",
            font=("Segoe UI", 9),
            fg=COULEUR_TEXTE,
            bg=COULEUR_CARTE,
            anchor="w",
            justify="left",
            wraplength=390,
        )
        self.lbl_liste_arma.pack(fill="x", pady=(3, 0))

        carte_tfar = tk.Frame(
            cadre_joueurs,
            bg=COULEUR_CARTE,
            highlightbackground=COULEUR_BORDURE,
            highlightthickness=1,
            padx=12,
            pady=8,
        )
        carte_tfar.grid(row=0, column=1, sticky="nsew", padx=(5, 0))
        self.lbl_titre_tfar = tk.Label(
            carte_tfar,
            text="VOCAL TFAR (0)",
            font=("Segoe UI", 8, "bold"),
            fg=COULEUR_TEXTE_SECONDAIRE,
            bg=COULEUR_CARTE,
            anchor="w",
        )
        self.lbl_titre_tfar.pack(fill="x")
        self.lbl_liste_tfar = tk.Label(
            carte_tfar,
            text="Aucun joueur",
            font=("Segoe UI", 9),
            fg=COULEUR_TEXTE,
            bg=COULEUR_CARTE,
            anchor="w",
            justify="left",
            wraplength=390,
        )
        self.lbl_liste_tfar.pack(fill="x", pady=(3, 0))

        # Tableau des mods requis
        entete_mods = tk.Frame(parent, bg=COULEUR_FOND)
        entete_mods.pack(fill="x", pady=(0, 4))
        self.lbl_resume_mods = tk.Label(
            entete_mods,
            text="Mods requis : en attente du statut en ligne",
            font=("Segoe UI", 9, "bold"),
            fg=COULEUR_TEXTE,
            bg=COULEUR_FOND,
        )
        self.lbl_resume_mods.pack(side="left")
        tk.Label(
            entete_mods,
            text="Double-clic : ouvrir la page Workshop (ou le dossier pour un mod local)",
            font=("Segoe UI", 8),
            fg=COULEUR_TEXTE_SECONDAIRE,
            bg=COULEUR_FOND,
        ).pack(side="right")

        cadre_table = tk.Frame(
            parent,
            bg=COULEUR_CARTE,
            highlightbackground=COULEUR_BORDURE,
            highlightthickness=1,
        )
        cadre_table.pack(fill="both", expand=True, pady=(0, 10))

        colonnes = ("statut", "nom", "id", "detail")
        self.table_mods = ttk.Treeview(
            cadre_table,
            columns=colonnes,
            show="headings",
            style="GOT.Treeview",
            selectmode="browse",
        )
        self.table_mods.heading("statut", text="Statut")
        self.table_mods.heading("nom", text="Nom du mod")
        self.table_mods.heading("id", text="ID / Source")
        self.table_mods.heading("detail", text="Détail")

        self.table_mods.column("statut", width=115, anchor="center", stretch=False)
        self.table_mods.column("nom", width=330, anchor="w")
        self.table_mods.column("id", width=115, anchor="center", stretch=False)
        self.table_mods.column("detail", width=260, anchor="w")

        self.table_mods.tag_configure("OK", foreground=COULEUR_VERT)
        self.table_mods.tag_configure("MAJ_ATTENTE", foreground=COULEUR_ORANGE)
        self.table_mods.tag_configure("INFO_LOCAL", foreground=COULEUR_ORANGE)
        self.table_mods.tag_configure("MANQUANT", foreground=COULEUR_ROUGE)

        ascenseur = ttk.Scrollbar(
            cadre_table,
            orient="vertical",
            style="GOT.Vertical.TScrollbar",
            command=self.table_mods.yview,
        )
        self.table_mods.configure(yscrollcommand=ascenseur.set)
        self.table_mods.pack(side="left", fill="both", expand=True)
        ascenseur.pack(side="right", fill="y")
        self.table_mods.bind("<Double-1>", self._on_double_clic_mod)
        self.table_mods.bind("<<TreeviewSelect>>", self._on_selection_mod)

        # Barre choix de profil Arma 3
        barre_profil = tk.Frame(
            parent,
            bg=COULEUR_CARTE,
            highlightbackground=COULEUR_BORDURE,
            highlightthickness=1,
            padx=12,
            pady=7,
        )
        barre_profil.pack(fill="x", pady=(0, 10))
        tk.Label(
            barre_profil,
            text="Profil Arma 3 :",
            font=("Segoe UI", 9, "bold"),
            fg=COULEUR_TEXTE,
            bg=COULEUR_CARTE,
        ).pack(side="left", padx=(0, 8))

        valeurs_profils = self._construire_valeurs_profils()
        self.var_profil_arma = tk.StringVar(value=self._libelle_profil_configure())
        self.combo_profil_arma = ttk.Combobox(
            barre_profil,
            textvariable=self.var_profil_arma,
            values=valeurs_profils,
            state="readonly",
            style="GOT.TCombobox",
            width=28,
            font=("Segoe UI", 9),
        )
        self.combo_profil_arma.pack(side="left")
        self.combo_profil_arma.bind(
            "<<ComboboxSelected>>", self._on_changement_profil_arma
        )
        tk.Label(
            barre_profil,
            text="Sélection mémorisée automatiquement (-name=…)",
            font=("Segoe UI", 8),
            fg=COULEUR_TEXTE_SECONDAIRE,
            bg=COULEUR_CARTE,
        ).pack(side="left", padx=(10, 0))

        # Barre d'actions finale
        barre_actions = tk.Frame(parent, bg=COULEUR_FOND)
        barre_actions.pack(fill="x")

        self._creer_bouton(
            barre_actions,
            "Actualiser",
            self._lancer_rafraichissement_complet,
            pady=9,
        ).pack(side="left", padx=(0, 6))

        self.btn_ouvrir_steam = self._creer_bouton(
            barre_actions,
            "Ouvrir dans Steam",
            self._ouvrir_mod_dans_steam,
            pady=9,
            state="disabled",
        )
        self.btn_ouvrir_steam.pack(side="left", padx=(0, 6))

        self.btn_copier_lien_srv = self._creer_bouton(
            barre_actions,
            "Copier lien",
            self._copier_lien_mod_serveur,
            pady=9,
            state="disabled",
        )
        self.btn_copier_lien_srv.pack(side="left", padx=(0, 6))

        self.btn_ouvrir_dossier = self._creer_bouton(
            barre_actions,
            "Ouvrir dossier mod",
            self._ouvrir_dossier_mod_selectionne,
            pady=9,
            state="disabled",
        )
        self.btn_ouvrir_dossier.pack(side="left", padx=(0, 6))

        self._creer_bouton(
            barre_actions,
            "Téléchargements Steam",
            self._ouvrir_telechargements_steam_ui,
            pady=9,
        ).pack(side="left")

        self.btn_rejoindre = tk.Button(
            barre_actions,
            text="REJOINDRE LE SERVEUR",
            bg=COULEUR_BOUTON_NEUTRE,
            fg=COULEUR_TEXTE_SECONDAIRE,
            activebackground=COULEUR_VERT,
            activeforeground="#0D1117",
            font=("Segoe UI", 10, "bold"),
            relief="flat",
            padx=22,
            pady=9,
            cursor="hand2",
            state="disabled",
            command=self._on_rejoindre,
        )
        self.btn_rejoindre.pack(side="right")

    # ------------------------------------------------------------------
    # Onglet 2 : Solo / Mods & Presets
    # ------------------------------------------------------------------

    def _construire_onglet_solo(self, parent):
        # Barre de gestion des presets
        carte_presets = tk.Frame(
            parent,
            bg=COULEUR_CARTE,
            highlightbackground=COULEUR_BORDURE,
            highlightthickness=1,
            padx=12,
            pady=9,
        )
        carte_presets.pack(fill="x", pady=(0, 8))

        tk.Label(
            carte_presets,
            text="Preset :",
            font=("Segoe UI", 9, "bold"),
            fg=COULEUR_TEXTE,
            bg=COULEUR_CARTE,
        ).pack(side="left", padx=(0, 6))

        self.btn_mode_preset_perso = self._creer_bouton(
            carte_presets,
            "Perso",
            lambda: self._basculer_mode_presets_solo("perso"),
            bg=COULEUR_BLEU,
            fg="#FFFFFF",
            padx=9,
            pady=4,
            font=("Segoe UI", 8, "bold"),
        )
        self.btn_mode_preset_perso.pack(side="left", padx=(0, 2))

        self.btn_mode_preset_missions = self._creer_bouton(
            carte_presets,
            "Missions",
            lambda: self._basculer_mode_presets_solo("missions"),
            bg=COULEUR_BOUTON_NEUTRE,
            fg=COULEUR_TEXTE_SECONDAIRE,
            padx=9,
            pady=4,
            font=("Segoe UI", 8, "bold"),
        )
        self.btn_mode_preset_missions.pack(side="left", padx=(0, 8))

        self.var_preset_selection = tk.StringVar()
        self.combo_presets = ttk.Combobox(
            carte_presets,
            textvariable=self.var_preset_selection,
            values=sorted(self.presets_mods.keys(), key=str.casefold),
            state="readonly",
            style="GOT.TCombobox",
            width=26,
            font=("Segoe UI", 9),
        )
        self.combo_presets.pack(side="left", padx=(0, 6))
        self.combo_presets.bind(
            "<<ComboboxSelected>>", lambda _e: self._on_charger_preset_solo()
        )

        self._creer_bouton(
            carte_presets,
            "Supprimer",
            self._on_supprimer_preset_solo,
            bg=COULEUR_BOUTON_NEUTRE,
            fg=COULEUR_ROUGE,
            padx=10,
            pady=4,
            font=("Segoe UI", 9),
        ).pack(side="left", padx=(0, 14))

        tk.Label(
            carte_presets,
            text="Nom :",
            font=("Segoe UI", 9),
            fg=COULEUR_TEXTE_SECONDAIRE,
            bg=COULEUR_CARTE,
        ).pack(side="left", padx=(0, 6))

        self.var_nom_preset = tk.StringVar()
        self.entree_nom_preset = tk.Entry(
            carte_presets,
            textvariable=self.var_nom_preset,
            bg=COULEUR_FOND,
            fg=COULEUR_TEXTE,
            insertbackground=COULEUR_TEXTE,
            relief="flat",
            highlightbackground=COULEUR_BORDURE,
            highlightthickness=1,
            font=("Segoe UI", 9),
            width=20,
        )
        self.entree_nom_preset.pack(side="left", fill="x", expand=True, padx=(0, 6), ipady=4)

        self._creer_bouton(
            carte_presets,
            "Sauvegarder preset",
            self._on_sauvegarder_preset_solo,
            bg=COULEUR_VERT_FONCE,
            fg="#FFFFFF",
            padx=10,
            pady=4,
            font=("Segoe UI", 9, "bold"),
        ).pack(side="left")

        # Barre recherche + boutons rapides
        barre_filtre = tk.Frame(parent, bg=COULEUR_FOND)
        barre_filtre.pack(fill="x", pady=(0, 8))

        tk.Label(
            barre_filtre,
            text="Rechercher :",
            font=("Segoe UI", 9, "bold"),
            fg=COULEUR_TEXTE,
            bg=COULEUR_FOND,
        ).pack(side="left", padx=(0, 6))

        self.var_filtre_solo = tk.StringVar()
        self.var_filtre_solo.trace_add("write", lambda *_: self._remplir_liste_solo())
        cadre_recherche = tk.Frame(
            barre_filtre,
            bg=COULEUR_CARTE,
            highlightbackground=COULEUR_BORDURE,
            highlightthickness=1,
        )
        cadre_recherche.pack(side="left", fill="x", expand=True, padx=(0, 8))

        entree_filtre = tk.Entry(
            cadre_recherche,
            textvariable=self.var_filtre_solo,
            bg=COULEUR_CARTE,
            fg=COULEUR_TEXTE,
            insertbackground=COULEUR_TEXTE,
            relief="flat",
            highlightthickness=0,
            bd=0,
            font=("Segoe UI", 9),
            width=26,
        )
        entree_filtre.pack(side="left", fill="x", expand=True, padx=(6, 2), ipady=4)

        btn_effacer_filtre = tk.Button(
            cadre_recherche,
            text="×",
            command=lambda: (self.var_filtre_solo.set(""), entree_filtre.focus_set()),
            bg=COULEUR_CARTE,
            fg=COULEUR_TEXTE_SECONDAIRE,
            activebackground=COULEUR_BOUTON_SURVOL,
            activeforeground=COULEUR_TEXTE,
            relief="flat",
            bd=0,
            padx=6,
            pady=1,
            font=("Segoe UI", 10, "bold"),
            cursor="hand2",
        )
        btn_effacer_filtre.pack(side="right", padx=(0, 2))

        self._creer_bouton(
            barre_filtre,
            "Tout cocher",
            lambda: self._cocher_visibles_solo(True),
            padx=10,
            pady=4,
        ).pack(side="left", padx=(0, 6))

        self._creer_bouton(
            barre_filtre,
            "Tout décocher",
            lambda: self._cocher_visibles_solo(False),
            padx=10,
            pady=4,
        ).pack(side="left", padx=(0, 6))

        self._creer_bouton(
            barre_filtre,
            "Actualiser liste",
            self._rafraichir_mods_locaux_async,
            padx=10,
            pady=4,
        ).pack(side="left", padx=(0, 6))

        self._creer_bouton(
            barre_filtre,
            "Vérifier MàJ",
            lambda: self._verifier_maj_workshop_async(forcer=True),
            padx=10,
            pady=4,
        ).pack(side="left")

        # Liste accordéon défilante des mods Workshop locaux
        self.cadre_liste_solo = tk.Frame(
            parent,
            bg=COULEUR_CARTE,
            highlightbackground=COULEUR_BORDURE,
            highlightthickness=1,
        )
        self.cadre_liste_solo.pack(fill="both", expand=True, pady=(0, 8))

        entete_liste = tk.Frame(self.cadre_liste_solo, bg=COULEUR_BOUTON_NEUTRE, padx=8, pady=5)
        entete_liste.pack(fill="x")
        lbl_entete_active = tk.Label(
            entete_liste,
            text="☑",
            font=("Segoe UI", 9, "bold"),
            fg=COULEUR_TEXTE,
            bg=COULEUR_BOUTON_NEUTRE,
            width=4,
            anchor="center",
            cursor="hand2",
        )
        lbl_entete_active.pack(side="left")
        lbl_entete_nom = tk.Label(
            entete_liste,
            text="Nom du mod",
            font=("Segoe UI", 9, "bold"),
            fg=COULEUR_TEXTE,
            bg=COULEUR_BOUTON_NEUTRE,
            anchor="w",
            cursor="hand2",
        )
        lbl_entete_nom.pack(side="left", fill="x", expand=True, padx=(4, 8))
        lbl_entete_id = tk.Label(
            entete_liste,
            text="ID Workshop",
            font=("Segoe UI", 9, "bold"),
            fg=COULEUR_TEXTE,
            bg=COULEUR_BOUTON_NEUTRE,
            width=15,
            anchor="center",
            cursor="hand2",
        )
        lbl_entete_id.pack(side="left")
        lbl_entete_taille = tk.Label(
            entete_liste,
            text="Taille",
            font=("Segoe UI", 9, "bold"),
            fg=COULEUR_TEXTE,
            bg=COULEUR_BOUTON_NEUTRE,
            width=12,
            anchor="e",
            cursor="hand2",
        )
        lbl_entete_taille.pack(side="left")
        tk.Label(
            entete_liste,
            text=" ",
            font=("Segoe UI", 9, "bold"),
            fg=COULEUR_TEXTE,
            bg=COULEUR_BOUTON_NEUTRE,
            width=4,
            anchor="center",
        ).pack(side="left")

        self.solo_entetes_tri = {
            "active": lbl_entete_active,
            "nom": lbl_entete_nom,
            "id": lbl_entete_id,
            "taille": lbl_entete_taille,
        }
        for cle_col, widget_lbl in self.solo_entetes_tri.items():
            widget_lbl.bind(
                "<Button-1>",
                lambda _e, col=cle_col: self._on_clic_entete_tri_solo(col),
            )
        self._maj_entetes_tri_solo()

        tk.Frame(self.cadre_liste_solo, bg=COULEUR_BORDURE, height=1).pack(fill="x")

        corps_liste = tk.Frame(self.cadre_liste_solo, bg=COULEUR_CARTE)
        corps_liste.pack(fill="both", expand=True)

        self.canvas_solo = tk.Canvas(
            corps_liste,
            bg=COULEUR_CARTE,
            highlightthickness=0,
            bd=0,
        )
        asc_solo = ttk.Scrollbar(
            corps_liste,
            orient="vertical",
            style="GOT.Vertical.TScrollbar",
            command=self.canvas_solo.yview,
        )
        self.canvas_solo.configure(yscrollcommand=asc_solo.set)
        self.canvas_solo.pack(side="left", fill="both", expand=True)
        asc_solo.pack(side="right", fill="y")

        self.frame_liste_solo = tk.Frame(self.canvas_solo, bg=COULEUR_CARTE)
        self._canvas_solo_window = self.canvas_solo.create_window(
            (0, 0), window=self.frame_liste_solo, anchor="nw"
        )
        self.frame_liste_solo.bind("<Configure>", self._on_configure_frame_solo)
        self.canvas_solo.bind("<Configure>", self._on_configure_canvas_solo)
        self.racine.bind_all("<MouseWheel>", self._on_molette_solo, add="+")

        # Bandeau d'alerte dépendances manquantes (affiché uniquement si bloquant)
        self.cadre_alerte_deps_solo = tk.Frame(
            parent,
            bg=COULEUR_CARTE,
            highlightbackground=COULEUR_ORANGE,
            highlightthickness=1,
            padx=10,
            pady=6,
        )
        self.lbl_alerte_deps_solo = tk.Label(
            self.cadre_alerte_deps_solo,
            text="",
            font=("Segoe UI", 8, "bold"),
            fg=COULEUR_ORANGE,
            bg=COULEUR_CARTE,
            anchor="w",
            justify="left",
            wraplength=680,
        )
        self.lbl_alerte_deps_solo.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self.btn_alerte_activer_deps = self._creer_bouton(
            self.cadre_alerte_deps_solo,
            "Activer installées",
            self._activer_toutes_dependances_installees_solo,
            bg=COULEUR_VERT_FONCE,
            fg="#FFFFFF",
            padx=9,
            pady=3,
            font=("Segoe UI", 8, "bold"),
        )

        # Pied onglet Solo : compteur + bouton LANCER EN SOLO / ÉDITEUR
        self.barre_solo_bas = tk.Frame(parent, bg=COULEUR_FOND)
        self.barre_solo_bas.pack(fill="x")

        self.lbl_compteur_solo = tk.Label(
            self.barre_solo_bas,
            text="0 mod(s) sélectionné(s)",
            font=("Segoe UI", 9, "bold"),
            fg=COULEUR_TEXTE_SECONDAIRE,
            bg=COULEUR_FOND,
        )
        self.lbl_compteur_solo.pack(side="left")

        self.btn_lancer_solo = tk.Button(
            self.barre_solo_bas,
            text="LANCER EN SOLO / ÉDITEUR",
            bg=COULEUR_BLEU,
            fg="#FFFFFF",
            activebackground=COULEUR_VERT,
            activeforeground="#0D1117",
            font=("Segoe UI", 10, "bold"),
            relief="flat",
            padx=22,
            pady=9,
            cursor="hand2",
            command=self._on_lancer_solo,
        )
        self.btn_lancer_solo.pack(side="right")

    # ------------------------------------------------------------------
    # Onglet 3 : Paramètres avancés (arrière-boutique)
    # ------------------------------------------------------------------

    def _construire_onglet_parametres(self, parent):
        cadre_scroll = tk.Frame(parent, bg=COULEUR_FOND)
        cadre_scroll.pack(fill="both", expand=True)

        canvas = tk.Canvas(
            cadre_scroll,
            bg=COULEUR_FOND,
            highlightthickness=0,
            borderwidth=0,
        )
        asc = ttk.Scrollbar(
            cadre_scroll,
            orient="vertical",
            style="GOT.Vertical.TScrollbar",
            command=canvas.yview,
        )
        canvas.configure(yscrollcommand=asc.set)
        canvas.pack(side="left", fill="both", expand=True)
        asc.pack(side="right", fill="y")

        contenu = tk.Frame(canvas, bg=COULEUR_FOND)
        fenetre_id = canvas.create_window((0, 0), window=contenu, anchor="nw")

        contenu.bind(
            "<Configure>",
            lambda _e: canvas.configure(scrollregion=canvas.bbox("all")),
        )
        canvas.bind(
            "<Configure>",
            lambda e: canvas.itemconfigure(fenetre_id, width=e.width),
        )

        def _on_molette(event):
            if event.delta:
                canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

        canvas.bind(
            "<Enter>",
            lambda _e: canvas.bind_all("<MouseWheel>", _on_molette),
        )
        canvas.bind(
            "<Leave>",
            lambda _e: canvas.unbind_all("<MouseWheel>"),
        )

        # Variables de formulaire
        self.var_no_pause = tk.BooleanVar()
        self.var_window = tk.BooleanVar()
        self.var_huge_pages = tk.BooleanVar()
        self.var_enable_ht = tk.BooleanVar()
        self.var_notif_pret = tk.BooleanVar()
        self.var_apres_lancement = tk.StringVar()

        self.var_malloc = tk.StringVar()
        self.var_theme = tk.StringVar()
        self.var_cpu_count = tk.StringVar()
        self.var_args_perso = tk.StringVar()

        self.var_chemin_arma3 = tk.StringVar()
        self.var_serveur_defaut = tk.StringVar()
        self.var_url_statut = tk.StringVar()
        self.var_hote_serveur = tk.StringVar()

        self.var_github_repo = tk.StringVar()
        self.var_auto_update = tk.BooleanVar()

        # Section 1 : Apparence & Options de lancement
        sec_launch = self._creer_carte_section(contenu, "APPARENCE & OPTIONS DE LANCEMENT")

        ligne_theme = tk.Frame(sec_launch, bg=COULEUR_CARTE)
        ligne_theme.pack(fill="x", pady=(0, 6))
        lbl_theme = tk.Label(
            ligne_theme,
            text="Thème visuel (au redémarrage) :",
            font=("Segoe UI", 9),
            fg=COULEUR_TEXTE,
            bg=COULEUR_CARTE,
            width=30,
            anchor="w",
        )
        lbl_theme.pack(side="left")
        combo_theme = ttk.Combobox(
            ligne_theme,
            textvariable=self.var_theme,
            values=[libelle for _cle, libelle in OPTIONS_THEMES],
            state="readonly",
            style="GOT.TCombobox",
            width=34,
            font=("Segoe UI", 9),
        )
        combo_theme.pack(side="left")
        self._attacher_infobulle(
            combo_theme,
            "Palette de couleurs sobre inspirée d'Arma 3.\n"
            "Acier NATO est appliqué par défaut.\n"
            "Enregistrez puis relancez le launcher pour appliquer le nouveau thème.",
        )

        cb_nopause = self._ajouter_checkbutton(
            sec_launch, "No Pause (-noPause)", self.var_no_pause
        )
        self._attacher_infobulle(
            cb_nopause,
            "Empêche Arma 3 de se mettre en pause lorsque la fenêtre perd le focus (Alt-Tab).\n"
            "Indispensable en multijoueur et pratique sur double écran.",
        )
        cb_window = self._ajouter_checkbutton(
            sec_launch, "Fenêtré (-window)", self.var_window
        )
        self._attacher_infobulle(
            cb_window,
            "Lance Arma 3 en mode fenêtré au lieu du plein écran.",
        )
        cb_huge = self._ajouter_checkbutton(
            sec_launch, "Huge Pages (-hugePages)", self.var_huge_pages
        )
        self._attacher_infobulle(
            cb_huge,
            "Active les grandes pages mémoire (2 Mo) pour réduire les micro-saccades CPU.\n"
            "Recommandé avec mimalloc.\n"
            "Prérequis Windows : privilège « Lock pages in memory » dans gpedit.msc "
            "(sinon Arma 3 ignore l'option sans erreur).",
        )
        cb_ht = self._ajouter_checkbutton(
            sec_launch,
            "Activer Hyper-Threading (-enableHT)",
            self.var_enable_ht,
        )
        self._attacher_infobulle(
            cb_ht,
            "Recommandé sur la majorité des CPU modernes pour lisser les images.\n"
            "Attention : désactivez cette option si votre processeur possède plus de 8 cœurs physiques "
            "ou si vous constatez des saccades.\n"
            "Ignoré automatiquement si -cpuCount ou -cpuAffinity est renseigné.",
        )
        cb_notif = self._ajouter_checkbutton(
            sec_launch,
            "Notification sonore quand le serveur est prêt",
            self.var_notif_pret,
        )
        self._attacher_infobulle(
            cb_notif,
            "Émet un signal sonore discret dès que le serveur passe à l'état EN LIGNE.",
        )

        ligne_apres = tk.Frame(sec_launch, bg=COULEUR_CARTE)
        ligne_apres.pack(fill="x", pady=(6, 0))
        tk.Label(
            ligne_apres,
            text="Comportement après lancement :",
            font=("Segoe UI", 9),
            fg=COULEUR_TEXTE,
            bg=COULEUR_CARTE,
            width=30,
            anchor="w",
        ).pack(side="left")
        combo_apres = ttk.Combobox(
            ligne_apres,
            textvariable=self.var_apres_lancement,
            values=[libelle for _cle, libelle in OPTIONS_APRES_LANCEMENT],
            state="readonly",
            style="GOT.TCombobox",
            width=34,
            font=("Segoe UI", 9),
        )
        combo_apres.pack(side="left")
        self._attacher_infobulle(
            combo_apres,
            "Action effectuée par le launcher juste après le démarrage d'Arma 3.",
        )

        # Section 2 : Performances Arma 3
        sec_perf = self._creer_carte_section(contenu, "PERFORMANCES ARMA 3")

        ligne_malloc = tk.Frame(sec_perf, bg=COULEUR_CARTE)
        ligne_malloc.pack(fill="x", pady=3)
        lbl_malloc = tk.Label(
            ligne_malloc,
            text="Malloc (-malloc) :",
            font=("Segoe UI", 9),
            fg=COULEUR_TEXTE,
            bg=COULEUR_CARTE,
            width=30,
            anchor="w",
        )
        lbl_malloc.pack(side="left")
        ent_malloc = tk.Entry(
            ligne_malloc,
            textvariable=self.var_malloc,
            bg=COULEUR_FOND,
            fg=COULEUR_TEXTE,
            insertbackground=COULEUR_TEXTE,
            relief="flat",
            highlightbackground=COULEUR_BORDURE,
            highlightthickness=1,
            font=("Segoe UI", 9),
        )
        ent_malloc.pack(side="left", fill="x", expand=True, ipady=4, padx=(0, 6))
        self.btn_installer_mimalloc = self._creer_bouton(
            ligne_malloc,
            "Installer / MàJ mimalloc",
            self._on_installer_mimalloc_manuel,
            bg=COULEUR_BLEU,
            fg="#FFFFFF",
            padx=10,
            pady=3,
            font=("Segoe UI", 9),
        )
        self.btn_installer_mimalloc.pack(side="left")
        info_malloc = (
            "Allocateur mémoire 64-bit chargé depuis <Arma 3>\\Dll\\.\n"
            "mimalloc (build Arma 3 de GoldJohnKing) améliore les 1% low et les chargements.\n"
            "Il est installé et sélectionné automatiquement au démarrage s'il est absent."
        )
        self._attacher_infobulle(ent_malloc, info_malloc)
        self._attacher_infobulle(self.btn_installer_mimalloc, info_malloc)

        ent_cpu = self._ajouter_champ_texte(
            sec_perf, "Cœurs CPU (-cpuCount, 0 = auto) :", self.var_cpu_count
        )
        self._attacher_infobulle(
            ent_cpu,
            "Force le nombre de cœurs CPU utilisés par Arma 3 (0 = détection automatique).\n"
            "Si supérieur à 0, désactive automatiquement -enableHT.",
        )
        ent_args = self._ajouter_champ_texte(
            sec_perf, "Arguments personnalisés :", self.var_args_perso
        )
        self._attacher_infobulle(
            ent_args,
            "Arguments de lancement supplémentaires passés tels quels à arma3_x64.exe\n"
            "(ex. -maxMem=16384 -exThreads=7). -noSplash, -skipIntro et -world=empty "
            "sont déjà actifs par défaut.",
        )

        # Section 3 : Chemins & Réseau
        sec_reseau = self._creer_carte_section(contenu, "CHEMINS & RÉSEAU")

        ligne_exe = tk.Frame(sec_reseau, bg=COULEUR_CARTE)
        ligne_exe.pack(fill="x", pady=3)
        tk.Label(
            ligne_exe,
            text="Chemin manuel arma3_x64.exe :",
            font=("Segoe UI", 9),
            fg=COULEUR_TEXTE,
            bg=COULEUR_CARTE,
            width=30,
            anchor="w",
        ).pack(side="left")
        tk.Entry(
            ligne_exe,
            textvariable=self.var_chemin_arma3,
            bg=COULEUR_FOND,
            fg=COULEUR_TEXTE,
            insertbackground=COULEUR_TEXTE,
            relief="flat",
            highlightbackground=COULEUR_BORDURE,
            highlightthickness=1,
            font=("Segoe UI", 9),
        ).pack(side="left", fill="x", expand=True, ipady=4, padx=(0, 6))
        self._creer_bouton(
            ligne_exe,
            "Parcourir…",
            self._parcourir_arma3_exe,
            padx=10,
            pady=3,
            font=("Segoe UI", 9),
        ).pack(side="left")

        ligne_srv_def = tk.Frame(sec_reseau, bg=COULEUR_CARTE)
        ligne_srv_def.pack(fill="x", pady=3)
        tk.Label(
            ligne_srv_def,
            text="Serveur par défaut :",
            font=("Segoe UI", 9),
            fg=COULEUR_TEXTE,
            bg=COULEUR_CARTE,
            width=30,
            anchor="w",
        ).pack(side="left")
        ttk.Combobox(
            ligne_srv_def,
            textvariable=self.var_serveur_defaut,
            values=[libelle for _cle, libelle in OPTIONS_SERVEUR_DEFAUT],
            state="readonly",
            style="GOT.TCombobox",
            width=34,
            font=("Segoe UI", 9),
        ).pack(side="left")

        self._ajouter_champ_texte(
            sec_reseau, "URL API statut distante :", self.var_url_statut
        )
        self._ajouter_champ_texte(
            sec_reseau,
            "Hôte local (override, vide = auto) :",
            self.var_hote_serveur,
        )

        # Section 4 : Mises à jour GitHub
        sec_maj = self._creer_carte_section(contenu, "MISES À JOUR GITHUB")
        self._ajouter_champ_texte(
            sec_maj, "Dépôt GitHub (ex: org/repo) :", self.var_github_repo
        )

        ligne_maj_actions = tk.Frame(sec_maj, bg=COULEUR_CARTE)
        ligne_maj_actions.pack(fill="x", pady=(4, 0))
        tk.Checkbutton(
            ligne_maj_actions,
            text="Vérifier les mises à jour au démarrage",
            variable=self.var_auto_update,
            bg=COULEUR_CARTE,
            fg=COULEUR_TEXTE,
            selectcolor=COULEUR_FOND,
            activebackground=COULEUR_CARTE,
            activeforeground=COULEUR_TEXTE,
            highlightthickness=0,
            font=("Segoe UI", 9),
        ).pack(side="left")

        self.btn_verifier_maj = self._creer_bouton(
            ligne_maj_actions,
            "Vérifier maintenant",
            self._on_verifier_maj_manuel,
            bg=COULEUR_BLEU,
            fg="#FFFFFF",
            padx=12,
            pady=4,
            font=("Segoe UI", 9, "bold"),
        )
        self.btn_verifier_maj.pack(side="right")

        # Barre Utilitaires + Enregistrer
        barre_utilitaires = tk.Frame(contenu, bg=COULEUR_FOND)
        barre_utilitaires.pack(fill="x", pady=(4, 4))

        self._creer_bouton(
            barre_utilitaires,
            "Ouvrir dossier .rpt client",
            self._on_ouvrir_dossier_rpt,
            padx=14,
            pady=8,
        ).pack(side="left")

        self._creer_bouton(
            barre_utilitaires,
            "Enregistrer les paramètres",
            self._on_enregistrer_parametres,
            bg=COULEUR_VERT_FONCE,
            fg="#FFFFFF",
            padx=18,
            pady=8,
            font=("Segoe UI", 9, "bold"),
        ).pack(side="right")

    def _creer_carte_section(self, parent, titre):
        carte = tk.Frame(
            parent,
            bg=COULEUR_CARTE,
            highlightbackground=COULEUR_BORDURE,
            highlightthickness=1,
            padx=14,
            pady=10,
        )
        carte.pack(fill="x", pady=(0, 10))
        tk.Label(
            carte,
            text=titre,
            font=("Segoe UI", 8, "bold"),
            fg=COULEUR_TEXTE_SECONDAIRE,
            bg=COULEUR_CARTE,
            anchor="w",
        ).pack(fill="x", pady=(0, 6))
        return carte

    def _ajouter_checkbutton(self, parent, texte, variable):
        cb = tk.Checkbutton(
            parent,
            text=texte,
            variable=variable,
            bg=COULEUR_CARTE,
            fg=COULEUR_TEXTE,
            selectcolor=COULEUR_FOND,
            activebackground=COULEUR_CARTE,
            activeforeground=COULEUR_TEXTE,
            highlightthickness=0,
            font=("Segoe UI", 9),
            anchor="w",
        )
        cb.pack(fill="x", pady=1)
        return cb

    def _ajouter_champ_texte(self, parent, libelle, variable):
        ligne = tk.Frame(parent, bg=COULEUR_CARTE)
        ligne.pack(fill="x", pady=3)
        tk.Label(
            ligne,
            text=libelle,
            font=("Segoe UI", 9),
            fg=COULEUR_TEXTE,
            bg=COULEUR_CARTE,
            width=30,
            anchor="w",
        ).pack(side="left")
        entree = tk.Entry(
            ligne,
            textvariable=variable,
            bg=COULEUR_FOND,
            fg=COULEUR_TEXTE,
            insertbackground=COULEUR_TEXTE,
            relief="flat",
            highlightbackground=COULEUR_BORDURE,
            highlightthickness=1,
            font=("Segoe UI", 9),
        )
        entree.pack(side="left", fill="x", expand=True, ipady=4)
        return entree

    # ------------------------------------------------------------------
    # Profils Arma 3 & hôte
    # ------------------------------------------------------------------

    def _construire_valeurs_profils(self):
        valeurs = [LIBELLE_PROFIL_DEFAUT]
        for nom in self.profils_arma3:
            if nom not in valeurs:
                valeurs.append(nom)
        configure = (self.config.get("nom_profil_arma") or "").strip()
        if configure and configure not in valeurs:
            valeurs.append(configure)
        return valeurs

    def _libelle_profil_configure(self):
        configure = (self.config.get("nom_profil_arma") or "").strip()
        return configure if configure else LIBELLE_PROFIL_DEFAUT

    def _on_changement_profil_arma(self, _event=None):
        choix = (self.var_profil_arma.get() or "").strip()
        nom_profil = "" if choix == LIBELLE_PROFIL_DEFAUT else choix
        self.config["nom_profil_arma"] = nom_profil
        if sauvegarder_config_joueur(self.config):
            libelle = nom_profil if nom_profil else "profil par défaut Arma 3"
            self.lbl_statut_bas.configure(
                text=f"Profil Arma 3 enregistré : {libelle}",
                fg=COULEUR_VERT,
            )
        else:
            self.lbl_statut_bas.configure(
                text="Impossible d'enregistrer config_joueur.json.",
                fg=COULEUR_ROUGE,
            )

    def _hote_configure(self):
        hote_local = (self.config.get("hote_serveur") or "").strip()
        hote_api = ""
        if isinstance(self.connexion_distante, dict):
            hote_api = (self.connexion_distante.get("hote_public") or "").strip()
        if not hote_api and isinstance(self.statut_distant, dict):
            hote_api = (self.statut_distant.get("hote_public") or "").strip()
        return hote_local or hote_api or "127.0.0.1"

    def _ports_a2s_candidats(self, statut, connexion):
        ports = []
        if isinstance(statut, dict) and (
            statut.get("etat") in ("demarrage", "en_ligne")
            or statut.get("en_ligne")
        ):
            port_api = int(
                (connexion.get("port") if isinstance(connexion, dict) else None)
                or statut.get("port")
                or 2302
            )
            ports.append(port_api + 1)
        ordre_defaut = (
            (2313, 2303)
            if (self.config.get("serveur_par_defaut") or "").strip() == "dev"
            else (2303, 2313)
        )
        for p_defaut in ordre_defaut:
            if p_defaut not in ports:
                ports.append(p_defaut)
        return ports

    def _interroger_a2s_synchrone(self, statut, connexion):
        hote_local = (self.config.get("hote_serveur") or "").strip()
        hote_a2s = hote_local or (
            (connexion.get("hote_public") or "").strip()
            if isinstance(connexion, dict)
            else ""
        )
        if not hote_a2s:
            return None, None
        for pq in self._ports_a2s_candidats(statut, connexion):
            candidat = interroger_info_a2s(hote_a2s, pq, timeout=0.6)
            if candidat:
                joueurs = interroger_joueurs_a2s(hote_a2s, pq, timeout=0.5)
                return candidat, joueurs
        return None, None

    # ------------------------------------------------------------------
    # WebSocket temps réel + repli HTTP doux
    # ------------------------------------------------------------------

    def _demarrer_client_ws(self):
        url_statut = (self.config.get("url_statut_distant") or "").strip()
        url_ws = url_ws_depuis_url_statut(url_statut)
        if self.client_ws is not None and url_ws == self._url_ws_active:
            return

        if self.client_ws is not None:
            try:
                self.client_ws.arreter(timeout=1.5)
            except Exception:
                pass
            self.client_ws = None

        self._url_ws_active = url_ws
        if not url_ws:
            self._on_ws_etat_change("indisponible")
            return

        self.client_ws = ClientStatutWS(
            url_ws=url_ws,
            callback_statut=lambda d: self._planifier_ui(
                lambda data=d: self._on_ws_statut_recu(data)
            ),
            callback_etat_ws=lambda e: self._planifier_ui(
                lambda etat=e: self._on_ws_etat_change(etat)
            ),
        )
        demarre = self.client_ws.demarrer()
        if not demarre:
            self._on_ws_etat_change("indisponible")

    def _on_ws_etat_change(self, etat):
        self.ws_etat = etat
        if etat == "connecte":
            self.lbl_ws_etat.configure(text="WS: ●", fg=COULEUR_VERT)
        elif etat == "connexion":
            self.lbl_ws_etat.configure(text="WS: ● …", fg=COULEUR_ORANGE)
        elif etat == "indisponible":
            self.lbl_ws_etat.configure(text="WS: ● secours", fg=COULEUR_TEXTE_SECONDAIRE)
        else:
            self.lbl_ws_etat.configure(text="WS: ● déco", fg=COULEUR_ROUGE)

    def _on_ws_statut_recu(self, donnees):
        if not isinstance(donnees, dict):
            return
        connexion = extraire_connexion_statut(donnees)
        etat_api = str(donnees.get("etat") or "")
        serveur_actif = etat_api in ("demarrage", "en_ligne") or bool(
            donnees.get("en_ligne")
        )
        if not serveur_actif:
            self._appliquer_scan(
                donnees, "", connexion, None, None, forcer_verif_mods=False
            )
            return

        if self.a2s_en_cours:
            self._appliquer_scan(
                donnees,
                "",
                connexion,
                self.serveur_a2s_info,
                None,
                forcer_verif_mods=False,
            )
            return

        self.a2s_en_cours = True

        def _tache_a2s():
            info_a2s, joueurs_a2s = self._interroger_a2s_synchrone(donnees, connexion)

            def _terminer():
                self.a2s_en_cours = False
                self._appliquer_scan(
                    donnees,
                    "",
                    connexion,
                    info_a2s,
                    joueurs_a2s,
                    forcer_verif_mods=False,
                )

            self._planifier_ui(_terminer)

        threading.Thread(target=_tache_a2s, daemon=True).start()

    def _planifier_boucle_secours(self):
        if self._fermeture_demandee:
            return
        self._after_secours_id = self.racine.after(
            INTERVALLE_SECOURS_MS, self._boucle_secours
        )

    def _boucle_secours(self):
        self._after_secours_id = None
        if self._fermeture_demandee:
            return
        self._maj_badge_steam()
        # Re-check HTTP uniquement si le WebSocket n'est pas connecté
        if self.ws_etat != "connecte":
            self._scanner_en_arriere_plan(forcer_verif_mods=False)
        self._planifier_boucle_secours()

    def _lancer_rafraichissement_complet(self):
        self.config = charger_config_joueur()
        self.arma3_exe = self._resoudre_arma3_exe()
        self.dossier_workshop, self.chemin_acf = trouver_workshop_arma3(
            self.bibliotheques
        )
        self.profils_arma3 = lister_profils_arma3()
        if hasattr(self, "combo_profil_arma"):
            self.combo_profil_arma.configure(values=self._construire_valeurs_profils())
            self.var_profil_arma.set(self._libelle_profil_configure())
        self._maj_badge_steam()
        self._scanner_en_arriere_plan(forcer_verif_mods=True)

    def _maj_badge_steam(self):
        actif = steam_est_lance()
        arma_ok = bool(self.arma3_exe and os.path.isfile(self.arma3_exe))
        if actif and arma_ok:
            self.lbl_steam.configure(
                text="● Steam actif • Arma 3 détecté", fg=COULEUR_VERT
            )
        elif arma_ok:
            self.lbl_steam.configure(
                text="● Steam arrêté (démarrage auto)", fg=COULEUR_ORANGE
            )
        else:
            self.lbl_steam.configure(
                text="● arma3_x64.exe introuvable", fg=COULEUR_ROUGE
            )

    def _scanner_en_arriere_plan(self, forcer_verif_mods=False):
        if self.scan_en_cours:
            return
        self.scan_en_cours = True
        url_statut = (self.config.get("url_statut_distant") or "").strip()

        def _tache():
            statut, erreur_api = recuperer_statut_distant(url_statut, timeout=4.0)
            connexion = (
                extraire_connexion_statut(statut)
                if isinstance(statut, dict)
                else None
            )
            info_a2s, joueurs_a2s = self._interroger_a2s_synchrone(statut, connexion)
            self._planifier_ui(
                lambda: self._appliquer_scan(
                    statut,
                    erreur_api,
                    connexion,
                    info_a2s,
                    joueurs_a2s,
                    forcer_verif_mods,
                )
            )

        threading.Thread(target=_tache, daemon=True).start()

    def _appliquer_scan(
        self,
        statut,
        erreur_api,
        connexion,
        info_a2s,
        joueurs_a2s,
        forcer_verif_mods,
    ):
        self.scan_en_cours = False
        self.statut_distant = statut
        self.connexion_distante = connexion
        self.serveur_a2s_info = info_a2s

        # Mise à jour message d'info éventuel
        msg_info = (
            (statut.get("message_info") or "").strip()
            if isinstance(statut, dict)
            else ""
        )
        if msg_info:
            self.lbl_message_info.configure(text=f"ℹ {msg_info}")
            self.lbl_message_info.pack(fill="x", pady=(4, 0))
        else:
            self.lbl_message_info.pack_forget()

        # Panneau Joueurs Arma 3 (A2S en direct, repli API distante)
        if joueurs_a2s:
            liste_arma_txt = ", ".join(f"{n} ({d})" for n, d in joueurs_a2s.items())
            nb_arma = len(joueurs_a2s)
        elif isinstance(statut, dict) and statut.get("joueurs_arma"):
            noms = [str(n) for n in statut.get("joueurs_arma", []) if str(n).strip()]
            liste_arma_txt = ", ".join(noms) if noms else "Aucun joueur"
            nb_arma = len(noms)
        else:
            liste_arma_txt = "Aucun joueur"
            nb_arma = 0
        self.lbl_titre_arma.configure(text=f"JOUEURS ARMA 3 ({nb_arma})")
        self.lbl_liste_arma.configure(text=liste_arma_txt)

        # Panneau Vocal TFAR (API distante)
        tfrs_actif = (
            bool(statut.get("tfrs_actif")) if isinstance(statut, dict) else False
        )
        noms_tfar = (
            [str(n) for n in statut.get("joueurs_tfar", []) if str(n).strip()]
            if isinstance(statut, dict)
            else []
        )
        etat_tfrs_txt = "ACTIF" if tfrs_actif else "INACTIF"
        self.lbl_titre_tfar.configure(
            text=f"VOCAL TFAR ({len(noms_tfar)}) — {etat_tfrs_txt}",
            fg=COULEUR_VERT if tfrs_actif else COULEUR_TEXTE_SECONDAIRE,
        )
        self.lbl_liste_tfar.configure(
            text=", ".join(noms_tfar) if noms_tfar else "Aucun joueur connecté"
        )

        # API distante injoignable
        if erreur_api or not isinstance(statut, dict):
            self.profil_actif = None
            self.signature_mods_precedente = None
            self.resultats_mods = []
            self._vider_table_mods()
            self._masquer_notif_serveur_pret()
            self.lbl_etat_serveur.configure(
                text=f"● Statut en ligne indisponible ({erreur_api or 'erreur'})",
                fg=COULEUR_ROUGE,
            )
            self.lbl_details_serveur.configure(
                text="Impossible de récupérer la liste des mods requis depuis l'API distante."
            )
            self.lbl_resume_mods.configure(
                text="Mods requis : en attente de l'API distante"
            )
            self._maj_etat_bouton_rejoindre()
            return

        # Serveur hors ligne
        etat_api = str(statut.get("etat") or "")
        serveur_actif_api = etat_api in ("demarrage", "en_ligne") or bool(
            statut.get("en_ligne")
        )
        if not serveur_actif_api and not info_a2s:
            self._etat_serveur_precedent = "hors_ligne"
            self.profil_actif = None
            self.signature_mods_precedente = None
            self.resultats_mods = []
            self._vider_table_mods()
            self._masquer_notif_serveur_pret()
            self.lbl_etat_serveur.configure(text="● HORS LIGNE", fg=COULEUR_ROUGE)
            self.lbl_details_serveur.configure(
                text="Veille temps réel active — le bouton Rejoindre s'activera dès que le serveur sera prêt."
            )
            self.lbl_resume_mods.configure(text="Mods requis : aucun serveur actif")
            self._maj_pied_de_page()
            self._maj_etat_bouton_rejoindre()
            return

        # Notification sonore + bandeau discret lors de la transition vers en_ligne
        etat_normalise = (
            "en_ligne"
            if etat_api == "en_ligne"
            else ("demarrage" if etat_api == "demarrage" else "hors_ligne")
        )
        if (
            self._etat_serveur_precedent in ("hors_ligne", "demarrage")
            and etat_normalise == "en_ligne"
        ):
            self._notifier_serveur_pret()
        elif etat_normalise != "en_ligne":
            self._masquer_notif_serveur_pret()
        self._etat_serveur_precedent = etat_normalise

        # Serveur en cours de démarrage ou en ligne
        profil = construire_profil_depuis_statut_distant(statut)
        self.profil_actif = profil

        if etat_api == "demarrage":
            self.lbl_etat_serveur.configure(
                text=f"● DÉMARRAGE — {profil['nom']}", fg=COULEUR_ORANGE
            )
            details_dem = f"Port : {profil['port']}"
            if info_a2s:
                details_dem += f"  |  Carte : {info_a2s['carte']}  |  Mission : {info_a2s['mission']}"
            details_dem += "  |  Chargement en cours — connexion verrouillée jusqu'à ce que le serveur soit prêt."
            self.lbl_details_serveur.configure(text=details_dem)
        elif info_a2s:
            verrou = " • Protégé" if info_a2s.get("protege_mdp") else ""
            self.lbl_etat_serveur.configure(
                text=f"● EN LIGNE — {info_a2s['nom']}", fg=COULEUR_VERT
            )
            self.lbl_details_serveur.configure(
                text=(
                    f"{profil['nom']}  |  Port : {info_a2s['port_jeu']}  |  "
                    f"Carte : {info_a2s['carte']}  |  Mission : {info_a2s['mission']}  |  "
                    f"Joueurs : {info_a2s['joueurs']}/{info_a2s['max_joueurs']}  |  "
                    f"Ping : {info_a2s['ping_ms']} ms{verrou}"
                )
            )
        else:
            self.lbl_etat_serveur.configure(
                text=f"● EN LIGNE — {profil['nom']}", fg=COULEUR_VERT
            )
            self.lbl_details_serveur.configure(
                text=f"Port : {profil['port']}  |  Statut distant actif (A2S direct non joignable sur {self._hote_configure()})"
            )

        signature_mods = (
            profil["id"],
            tuple(m["id"] for m in profil["mods_workshop"]),
            tuple(profil["mods_locaux"]),
        )
        if signature_mods != self.signature_mods_precedente or forcer_verif_mods:
            self.signature_mods_precedente = signature_mods
            self._verifier_mods_en_arriere_plan(profil)

        self._maj_etat_bouton_rejoindre()

    def _notifier_serveur_pret(self):
        if not bool(self.config.get("notif_serveur_pret", True)):
            return
        try:
            self.racine.bell()
        except tk.TclError:
            pass
        self.lbl_notif_pret.configure(text="★ Serveur prêt !")
        self.lbl_notif_pret.pack(side="right", padx=(0, 10))
        if not self.lancement_en_cours:
            self.lbl_statut_bas.configure(text="Serveur prêt !", fg=COULEUR_VERT)
        if self._after_notif_id is not None:
            try:
                self.racine.after_cancel(self._after_notif_id)
            except tk.TclError:
                pass
        self._after_notif_id = self.racine.after(
            15000, self._masquer_notif_serveur_pret
        )

    def _masquer_notif_serveur_pret(self):
        if self._after_notif_id is not None:
            try:
                self.racine.after_cancel(self._after_notif_id)
            except tk.TclError:
                pass
            self._after_notif_id = None
        try:
            self.lbl_notif_pret.pack_forget()
        except tk.TclError:
            pass

    def _vider_table_mods(self):
        for item in self.table_mods.get_children():
            self.table_mods.delete(item)
        self.mods_par_iid.clear()
        self._maj_boutons_mod_selectionne()

    def _verifier_mods_en_arriere_plan(self, profil):
        if not profil or self.verif_mods_en_cours:
            return
        self.verif_mods_en_cours = True
        self.lbl_resume_mods.configure(text="Mods requis : vérification…")

        def _tache():
            _, chemin_acf = trouver_workshop_arma3(self.bibliotheques)
            if chemin_acf:
                self.chemin_acf = chemin_acf
            res = verifier_mods_profil(profil, self.dossier_workshop, self.chemin_acf)
            self._planifier_ui(lambda: self._appliquer_resultats_mods(profil, res))

        threading.Thread(target=_tache, daemon=True).start()

    def _appliquer_resultats_mods(self, profil, resultats):
        self.verif_mods_en_cours = False
        if not self.profil_actif or self.profil_actif["id"] != profil["id"]:
            return
        self.resultats_mods = resultats
        self._vider_table_mods()

        nb_ok = 0
        nb_maj = 0
        nb_manq = 0
        nb_info_local = 0
        for mod in resultats:
            statut = mod["statut"]
            if statut == "OK":
                nb_ok += 1
                libelle_statut = "✔ Prêt"
            elif statut == "MAJ_ATTENTE":
                nb_maj += 1
                libelle_statut = "⏳ MàJ attente"
            elif statut == "INFO_LOCAL":
                nb_info_local += 1
                libelle_statut = "⚠ Local DEV"
            else:
                nb_manq += 1
                libelle_statut = "✖ Manquant"

            iid = self.table_mods.insert(
                "",
                "end",
                values=(libelle_statut, mod["nom"], mod["id"], mod["detail"]),
                tags=(statut,),
            )
            self.mods_par_iid[iid] = mod

        total = len(resultats)
        details = f"{nb_ok}/{total} prêts"
        if nb_maj:
            details += f" • {nb_maj} MàJ en attente"
        if nb_manq:
            details += f" • {nb_manq} manquant(s)"
        if nb_info_local:
            details += f" • {nb_info_local} local DEV"
        self.lbl_resume_mods.configure(
            text=f"Mods requis (API distante) : {details}"
        )
        self._maj_pied_de_page()
        self._maj_etat_bouton_rejoindre()

    def _maj_pied_de_page(self):
        self.lbl_statut_bas.configure(
            text=f"Arma 3 : {self.arma3_exe or 'introuvable'}  |  Workshop : {self.dossier_workshop or 'introuvable'}",
            fg=COULEUR_TEXTE_SECONDAIRE,
        )

    def _maj_etat_bouton_solo(self):
        if not hasattr(self, "btn_lancer_solo"):
            return
        if self.lancement_en_cours:
            self.btn_lancer_solo.configure(
                state=tk.DISABLED,
                bg=COULEUR_ORANGE,
                fg="#FFFFFF",
            )
            return

        arma_ok_solo = bool(self.arma3_exe and os.path.isfile(self.arma3_exe))
        if not arma_ok_solo:
            self.btn_lancer_solo.configure(
                state=tk.DISABLED,
                bg=COULEUR_BOUTON_NEUTRE,
                fg=COULEUR_TEXTE_SECONDAIRE,
            )
        elif self.solo_deps_bloquantes:
            self.btn_lancer_solo.configure(
                state=tk.DISABLED,
                bg=COULEUR_BOUTON_NEUTRE,
                fg=COULEUR_TEXTE_SECONDAIRE,
            )
        else:
            self.btn_lancer_solo.configure(
                state=tk.NORMAL,
                bg=COULEUR_BLEU,
                fg="#FFFFFF",
            )

    def _maj_etat_bouton_rejoindre(self):
        if self.lancement_en_cours:
            self.btn_rejoindre.configure(
                state="disabled",
                bg=COULEUR_ORANGE,
                fg="#FFFFFF",
            )
            self._maj_etat_bouton_solo()
            return

        self._maj_etat_bouton_solo()

        etat_api = (
            str(self.statut_distant.get("etat") or "")
            if isinstance(self.statut_distant, dict)
            else ""
        )
        serveur_ok = bool(
            self.profil_actif
            and isinstance(self.statut_distant, dict)
            and etat_api == "en_ligne"
        )
        arma_ok = bool(self.arma3_exe and os.path.isfile(self.arma3_exe))
        bloquants = [
            m
            for m in self.resultats_mods
            if m["statut"] in ("MANQUANT", "MAJ_ATTENTE")
        ]

        if not serveur_ok or not arma_ok:
            self.btn_rejoindre.configure(
                state="disabled",
                bg=COULEUR_BOUTON_NEUTRE,
                fg=COULEUR_TEXTE_SECONDAIRE,
            )
        elif bloquants or not self.resultats_mods:
            self.btn_rejoindre.configure(
                state="disabled",
                bg=COULEUR_ROUGE,
                fg="#FFFFFF",
            )
        else:
            self.btn_rejoindre.configure(
                state="normal",
                bg=COULEUR_VERT_FONCE,
                fg="#FFFFFF",
            )

    def _mod_selectionne(self):
        selection = self.table_mods.selection()
        if not selection:
            return None
        return self.mods_par_iid.get(selection[0])

    def _maj_boutons_mod_selectionne(self):
        mod = self._mod_selectionne()
        est_ws = bool(mod and mod.get("type") == "workshop" and str(mod.get("id", "")).isdigit())
        self.btn_ouvrir_steam.configure(state="normal" if est_ws else "disabled")
        if hasattr(self, "btn_copier_lien_srv"):
            self.btn_copier_lien_srv.configure(state="normal" if est_ws else "disabled")

        if mod and mod.get("chemin") and os.path.isdir(mod["chemin"]):
            self.btn_ouvrir_dossier.configure(state="normal")
        else:
            self.btn_ouvrir_dossier.configure(state="disabled")

    def _copier_lien_mod(self, mod_id, nom_mod="", bouton=None):
        mod_id_str = str(mod_id or "").strip()
        if not mod_id_str.isdigit():
            return
        url = f"{URL_WORKSHOP_BASE}{mod_id_str}"
        try:
            self.racine.clipboard_clear()
            self.racine.clipboard_append(url)
            self.racine.update_idletasks()
        except tk.TclError:
            return
        libelle = f"« {nom_mod} »" if nom_mod else mod_id_str
        self.lbl_statut_bas.configure(
            text=f"Lien Workshop copié : {url} ({libelle})",
            fg=COULEUR_VERT,
        )
        if bouton is not None:
            texte_initial = bouton.cget("text")
            bouton.configure(text="Lien copié !")
            self.racine.after(
                1800,
                lambda b=bouton, t=texte_initial: (
                    None if self._fermeture_demandee else b.configure(text=t)
                ),
            )

    def _copier_lien_mod_serveur(self):
        mod = self._mod_selectionne()
        if mod and mod.get("type") == "workshop" and str(mod.get("id", "")).isdigit():
            self._copier_lien_mod(mod["id"], mod.get("nom", ""), self.btn_copier_lien_srv)

    def _on_selection_mod(self, _event):
        self._maj_boutons_mod_selectionne()

    def _appliquer_retour_steam(self, succes, message, contexte=""):
        texte = f"{message} ({contexte})" if contexte else message
        self.lbl_statut_bas.configure(
            text=texte,
            fg=COULEUR_VERT if succes else COULEUR_ROUGE,
        )
        if not succes:
            messagebox.showwarning("Ouverture Steam", texte)

    def _ouvrir_telechargements_steam_ui(self):
        ok, msg = ouvrir_telechargements_steam()
        self._appliquer_retour_steam(ok, msg, "Téléchargements")

    def _on_double_clic_mod(self, _event):
        mod = self._mod_selectionne()
        if not mod:
            return
        if mod.get("type") == "workshop" and str(mod.get("id", "")).isdigit():
            ok, msg = ouvrir_mod_steam(mod["id"])
            self._appliquer_retour_steam(ok, msg, mod.get("nom", mod["id"]))
        elif mod.get("chemin") and os.path.isdir(mod["chemin"]):
            ouvrir_dossier_mod(mod["chemin"])

    def _ouvrir_mod_dans_steam(self):
        mod = self._mod_selectionne()
        if mod and mod.get("type") == "workshop" and str(mod.get("id", "")).isdigit():
            ok, msg = ouvrir_mod_steam(mod["id"])
            self._appliquer_retour_steam(ok, msg, mod.get("nom", mod["id"]))

    def _ouvrir_dossier_mod_selectionne(self):
        mod = self._mod_selectionne()
        if not mod:
            return
        chemin = mod.get("chemin", "")
        if not ouvrir_dossier_mod(chemin):
            messagebox.showwarning(
                "Dossier introuvable",
                "Ce mod n'est pas encore présent sur le disque.",
            )

    # ------------------------------------------------------------------
    # Lancement Arma 3 (Serveur & Solo partagés)
    # ------------------------------------------------------------------

    def _executer_lancement_arma(
        self,
        *,
        hote="",
        port=2302,
        mot_de_passe="",
        dossiers_mods=None,
        file_patching=False,
        solo=False,
    ):
        """Lance Arma 3 en thread daemon avec options de config et gestion post-lancement."""
        if self.lancement_en_cours:
            return
        if not self.arma3_exe or not os.path.isfile(self.arma3_exe):
            messagebox.showerror(
                "arma3_x64.exe introuvable",
                "Chemin arma3_x64.exe introuvable. Renseigne-le dans Paramètres avancés.",
            )
            return

        no_pause = bool(self.config.get("no_pause", True))
        window = bool(self.config.get("window", False))
        huge_pages = bool(self.config.get("huge_pages", True))
        enable_ht = bool(self.config.get("enable_ht", True))
        nom_profil_arma = (self.config.get("nom_profil_arma") or "").strip()
        malloc = str(self.config.get("malloc") or "").strip()
        try:
            cpu_count = int(self.config.get("cpu_count") or 0)
        except (TypeError, ValueError):
            cpu_count = 0
        args_perso = str(self.config.get("args_perso") or "").strip()
        mods_liste = list(dossiers_mods or [])

        self.lancement_en_cours = True
        self._annulation_lancement.clear()
        self._maj_etat_bouton_rejoindre()
        self.lbl_statut_bas.configure(
            text="Préparation du lancement…", fg=COULEUR_ORANGE
        )

        def _notifier_statut(texte):
            self._planifier_ui(
                lambda t=texte: self.lbl_statut_bas.configure(
                    text=t, fg=COULEUR_ORANGE
                )
            )

        def _executer():
            succes, message, _args = lancer_arma3(
                arma3_exe=self.arma3_exe,
                hote=hote,
                port=port,
                mot_de_passe=mot_de_passe,
                dossiers_mods=mods_liste,
                file_patching=file_patching,
                no_pause=no_pause,
                window=window,
                huge_pages=huge_pages,
                enable_ht=enable_ht,
                nom_profil_arma=nom_profil_arma,
                on_statut=_notifier_statut,
                evenement_annulation=self._annulation_lancement,
                solo=solo,
                malloc=malloc,
                cpu_count=cpu_count,
                args_perso=args_perso,
            )

            def _terminer():
                self.lancement_en_cours = False
                self._maj_etat_bouton_rejoindre()
                self.lbl_statut_bas.configure(
                    text=message, fg=COULEUR_VERT if succes else COULEUR_ROUGE
                )
                if succes:
                    self._appliquer_apres_lancement()
                else:
                    messagebox.showerror("Lancement impossible", message)

            self._planifier_ui(_terminer)

        threading.Thread(target=_executer, daemon=True).start()

    def _appliquer_apres_lancement(self):
        comportement = (
            str(self.config.get("apres_lancement") or "garder").strip().lower()
        )
        if comportement == "reduire":
            try:
                self.racine.iconify()
            except tk.TclError:
                pass
        elif comportement == "fermer":
            self._fermer_application()

    def _on_rejoindre(self):
        if not self.profil_actif or self.lancement_en_cours:
            return
        hote = self._hote_configure()
        port_distant = (
            int(self.connexion_distante.get("port") or 0)
            if isinstance(self.connexion_distante, dict)
            else 0
        )
        port = (
            self.serveur_a2s_info["port_jeu"]
            if self.serveur_a2s_info
            else (port_distant or self.profil_actif["port"])
        )
        mdp = ""
        if (
            isinstance(self.connexion_distante, dict)
            and self.connexion_distante.get("source") == "chiffre"
        ):
            mdp = str(self.connexion_distante.get("mot_de_passe") or "")
        if not mdp:
            mdp = self.config.get("mot_de_passe", "")

        dossiers_mods = [m["chemin"] for m in self.resultats_mods if m.get("chemin")]
        file_patching = self.profil_actif.get("file_patching", False)

        # Enregistrer automatiquement un preset de mission pour pouvoir le recharger plus tard
        ids_ws = [
            str(m["id"])
            for m in self.resultats_mods
            if m.get("type") == "workshop" and str(m.get("id", "")).isdigit()
        ]
        if ids_ws:
            nom_serveur = str(self.profil_actif.get("nom") or self.profil_actif.get("id") or "Serveur G.O.T")
            nom_mission = ""
            if isinstance(self.serveur_a2s_info, dict):
                nom_mission = str(self.serveur_a2s_info.get("mission") or "").strip()
            if not nom_mission:
                nom_mission = str(self.profil_actif.get("mission") or self.profil_actif.get("id") or "Mission")
            if enregistrer_preset_mission(nom_serveur, nom_mission, ids_ws):
                self.presets_missions = charger_presets_missions()
                if self.mode_preset_solo == "missions":
                    self._maj_liste_presets_ui()

        self._executer_lancement_arma(
            hote=hote,
            port=port,
            mot_de_passe=mdp,
            dossiers_mods=dossiers_mods,
            file_patching=file_patching,
            solo=False,
        )

    # ------------------------------------------------------------------
    # Logique onglet Solo / Mods & Presets
    # ------------------------------------------------------------------

    def _charger_etat_initial_solo(self):
        dernier = (self.config.get("dernier_preset_solo") or "").strip()
        if dernier and dernier in self.presets_mods:
            self.var_preset_selection.set(dernier)
            self.var_nom_preset.set(dernier)
            self.mods_solo_coches = set(self.presets_mods[dernier])
        self._rafraichir_mods_locaux_async()

    def _rafraichir_mods_locaux_async(self):
        if self.scan_solo_en_cours:
            return
        self.scan_solo_en_cours = True

        def _tache():
            dossier_ws, chemin_acf = trouver_workshop_arma3(self.bibliotheques)
            mods = lister_mods_workshop_locaux(
                dossier_ws or self.dossier_workshop,
                chemin_acf or self.chemin_acf,
            )
            stats_jonctions = {"creees": 0, "existantes": 0, "erreurs": []}
            if self.arma3_exe and mods:
                stats_jonctions = synchroniser_jonctions_workshop(self.arma3_exe, mods)

            def _appliquer():
                self.scan_solo_en_cours = False
                if dossier_ws:
                    self.dossier_workshop = dossier_ws
                if chemin_acf:
                    self.chemin_acf = chemin_acf
                self.mods_workshop_locaux = mods
                self.mods_solo_par_id = {m["id"]: m for m in mods}
                self._remplir_liste_solo()
                self._maj_etat_dependances_solo()
                self._precharger_dependances_coches_async()
                creees = int(stats_jonctions.get("creees", 0) or 0)
                if creees > 0:
                    self.lbl_statut_bas.configure(
                        text=f"{creees} jonction(s) !Workshop créée(s) automatiquement.",
                        fg=COULEUR_VERT,
                    )

            self._planifier_ui(_appliquer)

        threading.Thread(target=_tache, daemon=True).start()

    def _on_clic_entete_tri_solo(self, colonne):
        if colonne == "active":
            if self.tri_solo_colonne == "active":
                # Désactive le regroupement par activé -> retour en mode alphabétique
                self.tri_solo_colonne = "nom"
                self.tri_solo_desc = False
            else:
                self.tri_solo_colonne = "active"
                self.tri_solo_desc = False
        elif self.tri_solo_colonne == colonne:
            self.tri_solo_desc = not self.tri_solo_desc
        else:
            self.tri_solo_colonne = colonne
            self.tri_solo_desc = colonne == "taille"

        self._maj_entetes_tri_solo()
        self._remplir_liste_solo()

    def _maj_entetes_tri_solo(self):
        if not self.solo_entetes_tri:
            return
        libelles = {
            "active": "☑",
            "nom": "Nom du mod",
            "id": "ID Workshop",
            "taille": "Taille",
        }
        col_active = self.tri_solo_colonne
        for cle, lbl in self.solo_entetes_tri.items():
            if not lbl.winfo_exists():
                continue
            if cle == col_active:
                if cle == "active":
                    lbl.configure(text="☑▲", fg=COULEUR_VERT)
                else:
                    fleche = "▼" if self.tri_solo_desc else "▲"
                    lbl.configure(text=f"{libelles[cle]} {fleche}", fg=COULEUR_BLEU)
            else:
                lbl.configure(text=libelles[cle], fg=COULEUR_TEXTE)

    def _mods_solo_filtres(self):
        filtre = (self.var_filtre_solo.get() or "").strip().casefold()
        if not filtre:
            mods = list(self.mods_workshop_locaux)
        else:
            mods = [
                m
                for m in self.mods_workshop_locaux
                if filtre in m["nom"].casefold() or filtre in m["id"]
            ]

        col = self.tri_solo_colonne
        desc = self.tri_solo_desc
        if col == "active":
            mods.sort(
                key=lambda m: (
                    0 if m["id"] in self.mods_solo_coches else 1,
                    m["nom"].casefold(),
                )
            )
        elif col == "id":
            mods.sort(
                key=lambda m: (
                    int(m["id"]) if str(m["id"]).isdigit() else 0,
                    str(m["id"]),
                ),
                reverse=desc,
            )
        elif col == "taille":
            mods.sort(
                key=lambda m: (
                    int(m.get("taille", 0) or 0),
                    m["nom"].casefold(),
                ),
                reverse=desc,
            )
        else:
            mods.sort(key=lambda m: m["nom"].casefold(), reverse=desc)
        return mods

    def _on_configure_frame_solo(self, _event=None):
        if hasattr(self, "canvas_solo"):
            self.canvas_solo.configure(scrollregion=self.canvas_solo.bbox("all"))

    def _on_configure_canvas_solo(self, event):
        if hasattr(self, "_canvas_solo_window"):
            self.canvas_solo.itemconfigure(self._canvas_solo_window, width=event.width)
        lbl_desc = self.widgets_accordeon_solo.get("lbl_desc")
        if lbl_desc is not None and lbl_desc.winfo_exists():
            lbl_desc.configure(wraplength=max(260, event.width - 230))
        if hasattr(self, "lbl_alerte_deps_solo"):
            self.lbl_alerte_deps_solo.configure(wraplength=max(320, event.width - 170))

    def _on_molette_solo(self, event):
        if self._fermeture_demandee or not hasattr(self, "canvas_solo"):
            return
        try:
            if self.notebook.select() != str(self.onglet_solo):
                return
        except tk.TclError:
            return

        widget = event.widget
        est_dans_liste = False
        while widget is not None:
            if widget is self.cadre_liste_solo:
                est_dans_liste = True
                break
            widget = getattr(widget, "master", None)
        if not est_dans_liste:
            return

        bbox = self.canvas_solo.bbox("all")
        if not bbox or (bbox[3] - bbox[1]) <= self.canvas_solo.winfo_height():
            return
        delta = -1 if event.delta > 0 else 1
        self.canvas_solo.yview_scroll(delta * 3, "units")

    def _remplir_liste_solo(self):
        mod_ouvert_prec = self.mod_solo_ouvert_id
        self._fermer_accordeon_solo(reinitialiser_id=False)
        for enfant in self.frame_liste_solo.winfo_children():
            enfant.destroy()
        self.solo_lignes_widgets.clear()

        mods_filtres = self._mods_solo_filtres()
        if not mods_filtres:
            texte_vide = (
                "Aucun mod ne correspond au filtre."
                if self.mods_workshop_locaux
                else "Aucun mod Workshop Arma 3 détecté localement."
            )
            tk.Label(
                self.frame_liste_solo,
                text=texte_vide,
                font=("Segoe UI", 9),
                fg=COULEUR_TEXTE_SECONDAIRE,
                bg=COULEUR_CARTE,
                pady=20,
            ).pack(fill="x")
            self.mod_solo_ouvert_id = None
            self._maj_compteur_solo()
            return

        ids_filtres = {m["id"] for m in mods_filtres}
        for mod in mods_filtres:
            self._creer_ligne_mod_solo(mod)

        if mod_ouvert_prec and mod_ouvert_prec in ids_filtres:
            self.mod_solo_ouvert_id = None
            self._ouvrir_accordeon_solo(mod_ouvert_prec)
        else:
            self.mod_solo_ouvert_id = None

        self._maj_compteur_solo()
        self.frame_liste_solo.update_idletasks()
        self._on_configure_frame_solo()

    def _creer_ligne_mod_solo(self, mod):
        mod_id = mod["id"]
        est_coche = mod_id in self.mods_solo_coches

        conteneur = tk.Frame(self.frame_liste_solo, bg=COULEUR_CARTE)
        conteneur.pack(fill="x")

        ligne = tk.Frame(conteneur, bg=COULEUR_CARTE, padx=8, pady=5, cursor="hand2")
        ligne.pack(fill="x")

        lbl_coche = tk.Label(
            ligne,
            text="☑" if est_coche else "☐",
            font=("Segoe UI", 11, "bold"),
            fg=COULEUR_VERT if est_coche else COULEUR_TEXTE_SECONDAIRE,
            bg=COULEUR_CARTE,
            width=3,
            anchor="center",
            cursor="hand2",
        )
        lbl_coche.pack(side="left")

        lbl_nom = tk.Label(
            ligne,
            text=mod["nom"],
            font=("Segoe UI", 9, "bold" if est_coche else "normal"),
            fg=COULEUR_VERT if est_coche else COULEUR_TEXTE,
            bg=COULEUR_CARTE,
            anchor="w",
        )
        lbl_nom.pack(side="left", fill="x", expand=True, padx=(4, 8))

        lbl_id = tk.Label(
            ligne,
            text=mod_id,
            font=("Segoe UI", 8),
            fg=COULEUR_TEXTE_SECONDAIRE,
            bg=COULEUR_CARTE,
            width=13,
            anchor="center",
        )
        lbl_id.pack(side="left")

        lbl_taille = tk.Label(
            ligne,
            text=formater_taille_octets(mod.get("taille", 0)),
            font=("Segoe UI", 8),
            fg=COULEUR_TEXTE_SECONDAIRE,
            bg=COULEUR_CARTE,
            width=10,
            anchor="e",
        )
        lbl_taille.pack(side="left")

        lbl_fleche = tk.Label(
            ligne,
            text="▸",
            font=("Segoe UI", 10, "bold"),
            fg=COULEUR_TEXTE_SECONDAIRE,
            bg=COULEUR_CARTE,
            width=3,
            anchor="center",
        )
        lbl_fleche.pack(side="left", padx=(4, 0))

        sep = tk.Frame(conteneur, bg=COULEUR_BORDURE, height=1)
        sep.pack(fill="x")

        lbl_coche.bind("<Button-1>", lambda _e, mid=mod_id: self._on_clic_coche_solo(mid))
        for w in (ligne, lbl_nom, lbl_id, lbl_taille, lbl_fleche):
            w.bind("<Button-1>", lambda _e, mid=mod_id: self._on_clic_ligne_solo(mid))

        self.solo_lignes_widgets[mod_id] = {
            "conteneur": conteneur,
            "ligne": ligne,
            "lbl_coche": lbl_coche,
            "lbl_nom": lbl_nom,
            "lbl_id": lbl_id,
            "lbl_taille": lbl_taille,
            "lbl_fleche": lbl_fleche,
            "sep": sep,
        }

    def _maj_visuel_ligne_solo(self, mod_id):
        widgets = self.solo_lignes_widgets.get(mod_id)
        if not widgets:
            return
        est_coche = mod_id in self.mods_solo_coches
        est_ouvert = self.mod_solo_ouvert_id == mod_id
        bg_ligne = "#22262E" if est_ouvert else COULEUR_CARTE

        for cle in ("ligne", "lbl_coche", "lbl_nom", "lbl_id", "lbl_taille", "lbl_fleche"):
            widgets[cle].configure(bg=bg_ligne)

        widgets["lbl_coche"].configure(
            text="☑" if est_coche else "☐",
            fg=COULEUR_VERT if est_coche else COULEUR_TEXTE_SECONDAIRE,
        )
        widgets["lbl_nom"].configure(
            font=("Segoe UI", 9, "bold" if est_coche else "normal"),
            fg=COULEUR_VERT if est_coche else COULEUR_TEXTE,
        )
        widgets["lbl_fleche"].configure(
            text="▾" if est_ouvert else "▸",
            fg=COULEUR_BLEU if est_ouvert else COULEUR_TEXTE_SECONDAIRE,
        )

        if est_ouvert and self.widgets_accordeon_solo:
            btn_cocher = self.widgets_accordeon_solo.get("btn_cocher")
            if btn_cocher is not None and btn_cocher.winfo_exists():
                btn_cocher.configure(
                    text="Décocher" if est_coche else "Cocher",
                    bg=COULEUR_ORANGE if est_coche else COULEUR_VERT_FONCE,
                )

    def _maj_compteur_solo(self):
        ids_disponibles = {m["id"] for m in self.mods_workshop_locaux}
        nb_sel = (
            len(self.mods_solo_coches & ids_disponibles)
            if ids_disponibles
            else len(self.mods_solo_coches)
        )
        self.lbl_compteur_solo.configure(
            text=f"{nb_sel} mod(s) sélectionné(s) ({len(self.mods_workshop_locaux)} installés)",
            fg=COULEUR_VERT if nb_sel > 0 else COULEUR_TEXTE_SECONDAIRE,
        )

    def _on_clic_coche_solo(self, mod_id):
        self._basculer_mod_solo(mod_id, verifier_deps=True)
        return "break"

    def _basculer_mod_solo(self, mod_id, forcer_etat=None, verifier_deps=True):
        nouvel_etat = (
            mod_id not in self.mods_solo_coches
            if forcer_etat is None
            else bool(forcer_etat)
        )
        if nouvel_etat:
            self.mods_solo_coches.add(mod_id)
        else:
            self.mods_solo_coches.discard(mod_id)

        if self.tri_solo_colonne == "active":
            self._remplir_liste_solo()
        else:
            self._maj_visuel_ligne_solo(mod_id)
        self._maj_compteur_solo()
        self._maj_etat_dependances_solo()
        if self.mod_solo_ouvert_id:
            self._rafraichir_section_deps_accordeon()

        if nouvel_etat and verifier_deps:
            self._verifier_dependances_activation_mod(mod_id)

    def _on_clic_ligne_solo(self, mod_id):
        if self.mod_solo_ouvert_id == mod_id:
            self._fermer_accordeon_solo()
        else:
            self._ouvrir_accordeon_solo(mod_id)

    def _fermer_accordeon_solo(self, reinitialiser_id=True):
        ancien_id = self.mod_solo_ouvert_id
        if reinitialiser_id:
            self.mod_solo_ouvert_id = None
        if self.cadre_accordeon_solo is not None:
            try:
                self.cadre_accordeon_solo.destroy()
            except tk.TclError:
                pass
            self.cadre_accordeon_solo = None
        self.widgets_accordeon_solo.clear()
        self.photo_mod_solo_courante = None
        if ancien_id:
            self._maj_visuel_ligne_solo(ancien_id)
        self._on_configure_frame_solo()

    def _ouvrir_accordeon_solo(self, mod_id):
        mod = self.mods_solo_par_id.get(mod_id)
        widgets = self.solo_lignes_widgets.get(mod_id)
        if not mod or not widgets:
            return

        self._fermer_accordeon_solo()
        self.mod_solo_ouvert_id = mod_id
        self._maj_visuel_ligne_solo(mod_id)

        details = lire_details_mod(
            mod.get("chemin", ""),
            mod_id=mod_id,
            taille=mod.get("taille", 0),
            timeupdated=mod.get("timeupdated", 0),
        )

        bg_acc = "#15171C"
        self.cadre_accordeon_solo = tk.Frame(
            widgets["conteneur"],
            bg=bg_acc,
            highlightbackground=COULEUR_BLEU,
            highlightthickness=1,
            padx=12,
            pady=10,
        )
        self.cadre_accordeon_solo.pack(fill="x", padx=8, pady=(0, 8), before=widgets["sep"])

        corps_haut = tk.Frame(self.cadre_accordeon_solo, bg=bg_acc)
        corps_haut.pack(fill="x")

        cadre_img = tk.Frame(
            corps_haut,
            width=164,
            height=94,
            bg=COULEUR_FOND,
            highlightbackground=COULEUR_BORDURE,
            highlightthickness=1,
        )
        cadre_img.pack_propagate(False)
        cadre_img.pack(side="left", anchor="n", padx=(0, 12))

        lbl_img = tk.Label(
            cadre_img,
            text="Chargement…",
            font=("Segoe UI", 8),
            fg=COULEUR_TEXTE_SECONDAIRE,
            bg=COULEUR_FOND,
            justify="center",
        )
        lbl_img.pack(fill="both", expand=True)

        col_infos = tk.Frame(corps_haut, bg=bg_acc)
        col_infos.pack(side="left", fill="both", expand=True)

        tk.Label(
            col_infos,
            text=details["nom"],
            font=("Segoe UI", 10, "bold"),
            fg=COULEUR_TEXTE,
            bg=bg_acc,
            anchor="w",
        ).pack(fill="x")

        morceaux = [
            f"ID : {details['id']}",
            f"Auteur : {details['auteur']}",
            f"Taille : {details['taille_formatee']}",
            f"PBO : {details['nb_pbo']}",
        ]
        if details["maj_le"]:
            morceaux.append(f"MàJ locale : {details['maj_le']}")
        tk.Label(
            col_infos,
            text="  •  ".join(morceaux),
            font=("Segoe UI", 8),
            fg=COULEUR_TEXTE_SECONDAIRE,
            bg=bg_acc,
            anchor="w",
        ).pack(fill="x", pady=(2, 2))

        lbl_maj_steam = tk.Label(
            col_infos,
            text=self._texte_statut_maj_mod(mod_id)[0],
            font=("Segoe UI", 8, "bold"),
            fg=self._texte_statut_maj_mod(mod_id)[1],
            bg=bg_acc,
            anchor="w",
        )
        lbl_maj_steam.pack(fill="x", pady=(0, 4))
        self.widgets_accordeon_solo["lbl_maj_steam"] = lbl_maj_steam
        self._verifier_maj_mod_unique_async(mod_id)

        largeur_canvas = max(600, self.canvas_solo.winfo_width() or 820)
        lbl_desc = tk.Label(
            col_infos,
            text=details["description"],
            font=("Segoe UI", 9),
            fg=COULEUR_TEXTE,
            bg=bg_acc,
            anchor="w",
            justify="left",
            wraplength=max(260, largeur_canvas - 230),
        )
        lbl_desc.pack(fill="x")

        # Section Dépendances Steam Workshop
        cadre_deps = tk.Frame(self.cadre_accordeon_solo, bg=bg_acc)
        cadre_deps.pack(fill="x", pady=(10, 8))

        entete_deps = tk.Frame(cadre_deps, bg=bg_acc)
        entete_deps.pack(fill="x")
        tk.Label(
            entete_deps,
            text="Dépendances Steam Workshop :",
            font=("Segoe UI", 8, "bold"),
            fg=COULEUR_TEXTE_SECONDAIRE,
            bg=bg_acc,
            anchor="w",
        ).pack(side="left")

        btn_activer_deps = self._creer_bouton(
            entete_deps,
            "Activer les dépendances installées",
            lambda mid=mod_id: self._activer_dependances_mod_solo(mid),
            bg=COULEUR_VERT_FONCE,
            fg="#FFFFFF",
            padx=8,
            pady=2,
            font=("Segoe UI", 8, "bold"),
        )

        frame_liste_deps = tk.Frame(cadre_deps, bg=bg_acc)
        frame_liste_deps.pack(fill="x", pady=(3, 0))

        # Barre d'actions
        barre_actions = tk.Frame(self.cadre_accordeon_solo, bg=bg_acc)
        barre_actions.pack(fill="x", pady=(2, 0))

        btn_steam = self._creer_bouton(
            barre_actions,
            "Ouvrir dans Steam",
            lambda mid=mod_id, nom=details["nom"]: self._ouvrir_mod_solo_steam(mid, nom),
            bg=COULEUR_BLEU,
            fg="#FFFFFF",
            padx=10,
            pady=4,
            font=("Segoe UI", 8, "bold"),
        )
        btn_steam.pack(side="left", padx=(0, 6))

        btn_copier = self._creer_bouton(
            barre_actions,
            "Copier le lien",
            None,
            bg=COULEUR_BOUTON_NEUTRE,
            fg=COULEUR_TEXTE,
            padx=10,
            pady=4,
            font=("Segoe UI", 8),
        )
        btn_copier.configure(
            command=lambda mid=mod_id, nom=details["nom"], b=btn_copier: self._copier_lien_mod(
                mid, nom, b
            )
        )
        btn_copier.pack(side="left", padx=(0, 6))

        btn_dossier = self._creer_bouton(
            barre_actions,
            "Ouvrir dossier",
            lambda chemin=mod.get("chemin", ""): self._ouvrir_dossier_mod_solo(chemin),
            bg=COULEUR_BOUTON_NEUTRE,
            fg=COULEUR_TEXTE,
            padx=10,
            pady=4,
            font=("Segoe UI", 8),
        )
        btn_dossier.pack(side="left", padx=(0, 6))

        est_coche = mod_id in self.mods_solo_coches
        btn_cocher = self._creer_bouton(
            barre_actions,
            "Décocher" if est_coche else "Cocher",
            lambda mid=mod_id: self._basculer_mod_solo(mid, verifier_deps=True),
            bg=COULEUR_ORANGE if est_coche else COULEUR_VERT_FONCE,
            fg="#FFFFFF",
            padx=10,
            pady=4,
            font=("Segoe UI", 8, "bold"),
        )
        btn_cocher.pack(side="right")

        self.widgets_accordeon_solo = {
            "mod_id": mod_id,
            "lbl_img": lbl_img,
            "lbl_desc": lbl_desc,
            "frame_liste_deps": frame_liste_deps,
            "btn_activer_deps": btn_activer_deps,
            "btn_cocher": btn_cocher,
            "bg": bg_acc,
        }

        self._on_configure_frame_solo()
        self._charger_infos_accordeon_async(mod_id)

    def _charger_infos_accordeon_async(self, mod_id):
        infos_cache = lire_cache_dependances(mod_id)
        if infos_cache is not None:
            self._afficher_deps_dans_accordeon(mod_id, infos_cache)
        else:
            self._afficher_message_deps_accordeon(
                "Vérification des dépendances Steam…", COULEUR_TEXTE_SECONDAIRE
            )

        def _tache():
            infos = infos_cache if infos_cache is not None else recuperer_infos_workshop(mod_id)
            image_pil = None
            if infos.get("ok") and infos.get("image_url"):
                chemin_img = telecharger_image_mod(mod_id, infos["image_url"])
                if chemin_img and os.path.isfile(chemin_img):
                    try:
                        with Image.open(chemin_img) as img_brute:
                            img_conv = img_brute.convert("RGBA")
                            img_conv.thumbnail((160, 90), Image.Resampling.LANCZOS)
                            image_pil = img_conv
                    except Exception:
                        image_pil = None

            def _appliquer():
                if infos_cache is None:
                    self._maj_etat_dependances_solo()
                if self.mod_solo_ouvert_id != mod_id or not self.widgets_accordeon_solo:
                    return
                self._afficher_deps_dans_accordeon(mod_id, infos)

                lbl_img = self.widgets_accordeon_solo.get("lbl_img")
                if lbl_img is not None and lbl_img.winfo_exists():
                    if image_pil is not None:
                        photo = ImageTk.PhotoImage(image_pil)
                        self.photo_mod_solo_courante = photo
                        lbl_img.configure(image=photo, text="")
                    else:
                        self.photo_mod_solo_courante = None
                        lbl_img.configure(image="", text="Aucun aperçu")

            self._planifier_ui(_appliquer)

        threading.Thread(target=_tache, daemon=True).start()

    def _afficher_message_deps_accordeon(self, texte, couleur):
        frame_deps = self.widgets_accordeon_solo.get("frame_liste_deps")
        btn_deps = self.widgets_accordeon_solo.get("btn_activer_deps")
        bg_acc = self.widgets_accordeon_solo.get("bg", COULEUR_CARTE)
        if frame_deps is None or not frame_deps.winfo_exists():
            return
        for enfant in frame_deps.winfo_children():
            enfant.destroy()
        if btn_deps is not None and btn_deps.winfo_exists():
            btn_deps.pack_forget()
        tk.Label(
            frame_deps,
            text=texte,
            font=("Segoe UI", 8),
            fg=couleur,
            bg=bg_acc,
            anchor="w",
        ).pack(fill="x")

    def _rafraichir_section_deps_accordeon(self):
        mod_id = self.mod_solo_ouvert_id
        if not mod_id or not self.widgets_accordeon_solo:
            return
        infos = lire_cache_dependances(mod_id)
        if infos is not None:
            self._afficher_deps_dans_accordeon(mod_id, infos)

    def _afficher_deps_dans_accordeon(self, mod_id, infos):
        if self.mod_solo_ouvert_id != mod_id or not self.widgets_accordeon_solo:
            return
        frame_deps = self.widgets_accordeon_solo.get("frame_liste_deps")
        btn_deps = self.widgets_accordeon_solo.get("btn_activer_deps")
        bg_acc = self.widgets_accordeon_solo.get("bg", COULEUR_CARTE)
        if frame_deps is None or not frame_deps.winfo_exists():
            return

        for enfant in frame_deps.winfo_children():
            enfant.destroy()

        if not infos or not infos.get("ok"):
            self._afficher_message_deps_accordeon(
                "Impossible de récupérer les dépendances Steam (hors ligne ou erreur réseau).",
                COULEUR_TEXTE_SECONDAIRE,
            )
            return

        dependances = infos.get("dependances") or []
        if not dependances:
            self._afficher_message_deps_accordeon(
                "Aucune dépendance requise sur Steam Workshop.",
                COULEUR_TEXTE_SECONDAIRE,
            )
            return

        a_activer = False
        for dep in dependances:
            dep_id = dep["id"]
            dep_nom = dep["nom"]
            est_installee = dep_id in self.mods_solo_par_id
            est_active = dep_id in self.mods_solo_coches

            if est_installee and est_active:
                statut = "✓ Active"
                couleur = COULEUR_VERT
            elif est_installee:
                statut = "⚠ Installée (non cochée)"
                couleur = COULEUR_ORANGE
                a_activer = True
            else:
                statut = "✕ Non installée"
                couleur = COULEUR_ROUGE

            ligne_dep = tk.Frame(frame_deps, bg=bg_acc)
            ligne_dep.pack(fill="x", pady=1)
            tk.Label(
                ligne_dep,
                text=f"• {dep_nom} ({dep_id})",
                font=("Segoe UI", 8),
                fg=COULEUR_TEXTE,
                bg=bg_acc,
                anchor="w",
            ).pack(side="left")
            tk.Label(
                ligne_dep,
                text=statut,
                font=("Segoe UI", 8, "bold"),
                fg=couleur,
                bg=bg_acc,
                anchor="e",
            ).pack(side="right")

        if btn_deps is not None and btn_deps.winfo_exists():
            if a_activer:
                btn_deps.pack(side="right")
            else:
                btn_deps.pack_forget()

        self._on_configure_frame_solo()

    def _activer_dependances_mod_solo(self, mod_id):
        infos = lire_cache_dependances(mod_id)
        if not infos:
            return
        modifie = False
        for dep in infos.get("dependances") or []:
            dep_id = dep["id"]
            if dep_id in self.mods_solo_par_id and dep_id not in self.mods_solo_coches:
                self.mods_solo_coches.add(dep_id)
                self._maj_visuel_ligne_solo(dep_id)
                modifie = True
        if modifie:
            self._maj_compteur_solo()
            self._maj_etat_dependances_solo()
            self._rafraichir_section_deps_accordeon()

    def _activer_toutes_dependances_installees_solo(self):
        if not self.solo_deps_installees_manquantes:
            return
        modifie = False
        for dep_id in self.solo_deps_installees_manquantes:
            if dep_id in self.mods_solo_par_id and dep_id not in self.mods_solo_coches:
                self.mods_solo_coches.add(dep_id)
                self._maj_visuel_ligne_solo(dep_id)
                modifie = True
        if modifie:
            self._maj_compteur_solo()
            self._maj_etat_dependances_solo()
            self._rafraichir_section_deps_accordeon()

    def _verifier_dependances_activation_mod(self, mod_id):
        infos = lire_cache_dependances(mod_id)
        if infos is not None:
            self._proposer_dependances_manquantes_mod(mod_id, infos)
            return
        if mod_id in self._mods_solo_fetch_en_cours:
            return
        self._mods_solo_fetch_en_cours.add(mod_id)

        def _tache():
            infos_dist = recuperer_infos_workshop(mod_id)

            def _terminer():
                self._mods_solo_fetch_en_cours.discard(mod_id)
                self._maj_etat_dependances_solo()
                if self.mod_solo_ouvert_id == mod_id and self.widgets_accordeon_solo:
                    self._afficher_deps_dans_accordeon(mod_id, infos_dist)
                if mod_id in self.mods_solo_coches and infos_dist.get("ok"):
                    self._proposer_dependances_manquantes_mod(mod_id, infos_dist)

            self._planifier_ui(_terminer)

        threading.Thread(target=_tache, daemon=True).start()

    def _proposer_dependances_manquantes_mod(self, mod_id, infos):
        dependances = infos.get("dependances") or []
        manquantes = [d for d in dependances if d["id"] not in self.mods_solo_coches]
        if not manquantes:
            return

        installees = [d for d in manquantes if d["id"] in self.mods_solo_par_id]
        non_installees = [d for d in manquantes if d["id"] not in self.mods_solo_par_id]

        mod_nom = (self.mods_solo_par_id.get(mod_id) or {}).get("nom", f"Mod {mod_id}")
        lignes = [f"Le mod « {mod_nom} » nécessite des dépendances Steam Workshop manquantes :"]
        if installees:
            lignes.append("\nInstallées localement (non cochées) :")
            for d in installees:
                lignes.append(f"  • {d['nom']} ({d['id']})")
        if non_installees:
            lignes.append("\nNon installées sur ce poste :")
            for d in non_installees:
                lignes.append(f"  • {d['nom']} ({d['id']})")

        if installees:
            lignes.append("\nVoulez-vous activer automatiquement les dépendances installées ?")
            if messagebox.askyesno(
                "Dépendances requises",
                "\n".join(lignes),
                parent=self.racine,
            ):
                for d in installees:
                    self.mods_solo_coches.add(d["id"])
                    self._maj_visuel_ligne_solo(d["id"])
                self._maj_compteur_solo()
                self._maj_etat_dependances_solo()
                self._rafraichir_section_deps_accordeon()
        else:
            lignes.append(
                "\nAbonnez-vous à ces mods sur Steam Workshop avant de lancer."
            )
            messagebox.showwarning(
                "Dépendances manquantes",
                "\n".join(lignes),
                parent=self.racine,
            )

    def _maj_etat_dependances_solo(self):
        analyse = analyser_dependances_selection(
            self.mods_solo_coches,
            self.mods_solo_par_id.keys(),
        )
        inst = analyse["manquantes_installes"]
        non_inst = analyse["manquantes_non_installes"]

        self.solo_deps_installees_manquantes = [dep_id for dep_id, _nom, _parents in inst]
        self.solo_deps_bloquantes = bool(inst or non_inst)

        if self.solo_deps_bloquantes:
            elements = []
            for _dep_id, dep_nom, _parents in non_inst:
                elements.append(f"{dep_nom} (non installée)")
            for _dep_id, dep_nom, _parents in inst:
                elements.append(f"{dep_nom} (non cochée)")

            resume = ", ".join(elements[:4])
            if len(elements) > 4:
                resume += f" (+{len(elements) - 4} autre(s))"

            couleur = COULEUR_ROUGE if non_inst else COULEUR_ORANGE
            self.cadre_alerte_deps_solo.configure(highlightbackground=couleur)
            self.lbl_alerte_deps_solo.configure(
                text=f"⚠ Dépendances manquantes : {resume}",
                fg=couleur,
            )
            if inst:
                self.btn_alerte_activer_deps.pack(side="right")
            else:
                self.btn_alerte_activer_deps.pack_forget()

            if not self.cadre_alerte_deps_solo.winfo_ismapped():
                self.cadre_alerte_deps_solo.pack(
                    fill="x", pady=(0, 8), before=self.barre_solo_bas
                )
        else:
            if self.cadre_alerte_deps_solo.winfo_ismapped():
                self.cadre_alerte_deps_solo.pack_forget()

        self._maj_etat_bouton_solo()

    def _precharger_dependances_coches_async(self):
        if self._scan_deps_solo_en_cours:
            return
        manquants_cache = [
            mid
            for mid in sorted(self.mods_solo_coches)
            if mid.isdigit() and lire_cache_dependances(mid) is None
        ]
        if not manquants_cache:
            return

        self._scan_deps_solo_en_cours = True

        def _tache():
            try:
                for mid in manquants_cache:
                    if self._fermeture_demandee:
                        break
                    recuperer_infos_workshop(mid)
            finally:
                def _fin():
                    self._scan_deps_solo_en_cours = False
                    self._maj_etat_dependances_solo()
                    if self.mod_solo_ouvert_id in manquants_cache:
                        self._rafraichir_section_deps_accordeon()

                self._planifier_ui(_fin)

        threading.Thread(target=_tache, daemon=True).start()

    def _ouvrir_mod_solo_steam(self, mod_id, nom_mod=""):
        if str(mod_id or "").isdigit():
            ok, msg = ouvrir_mod_steam(mod_id)
            self._appliquer_retour_steam(ok, msg, nom_mod or mod_id)

    def _ouvrir_dossier_mod_solo(self, chemin):
        if not ouvrir_dossier_mod(chemin):
            messagebox.showwarning(
                "Dossier introuvable",
                "Ce mod n'est pas encore présent sur le disque.",
            )

    def _cocher_visibles_solo(self, etat):
        for mod in self._mods_solo_filtres():
            mod_id = mod["id"]
            if etat:
                self.mods_solo_coches.add(mod_id)
            else:
                self.mods_solo_coches.discard(mod_id)
            if self.tri_solo_colonne != "active":
                self._maj_visuel_ligne_solo(mod_id)
        if self.tri_solo_colonne == "active":
            self._remplir_liste_solo()
        self._maj_compteur_solo()
        self._maj_etat_dependances_solo()
        if self.mod_solo_ouvert_id:
            self._rafraichir_section_deps_accordeon()
        if etat:
            self._precharger_dependances_coches_async()

    def _texte_statut_maj_mod(self, mod_id):
        mod = self.mods_solo_par_id.get(mod_id) or {}
        ts_local = int(mod.get("timeupdated", 0) or 0)
        etat = self.etats_maj_workshop.get(mod_id) or lire_etat_maj_en_cache(mod_id, ts_local)
        statut = etat.get("statut", "inconnu")
        if statut == "maj_dispo":
            return "⚠ Mise à jour disponible sur Steam Workshop", COULEUR_ORANGE
        if statut == "a_jour":
            return "✓ À jour (Steam Workshop)", COULEUR_VERT
        return "État MàJ Steam : non vérifié", COULEUR_TEXTE_SECONDAIRE

    def _verifier_maj_mod_unique_async(self, mod_id):
        mod = self.mods_solo_par_id.get(mod_id)
        if not mod or not str(mod_id).isdigit():
            return
        ts_local = int(mod.get("timeupdated", 0) or 0)

        def _tache():
            res = verifier_maj_mods({mod_id: ts_local}, forcer=False)
            if mod_id not in res:
                return

            def _appliquer():
                self.etats_maj_workshop[mod_id] = res[mod_id]
                if self.mod_solo_ouvert_id == mod_id:
                    lbl = self.widgets_accordeon_solo.get("lbl_maj_steam")
                    if lbl is not None and lbl.winfo_exists():
                        texte, couleur = self._texte_statut_maj_mod(mod_id)
                        lbl.configure(text=texte, fg=couleur)

            self._planifier_ui(_appliquer)

        threading.Thread(target=_tache, daemon=True).start()

    def _verifier_maj_workshop_async(self, forcer=True):
        if self._verif_maj_workshop_en_cours:
            return
        mods_map = {
            m["id"]: int(m.get("timeupdated", 0) or 0)
            for m in self.mods_workshop_locaux
            if str(m.get("id", "")).isdigit()
        }
        if not mods_map:
            return
        self._verif_maj_workshop_en_cours = True
        self.lbl_statut_bas.configure(
            text=f"Vérification des MàJ Steam pour {len(mods_map)} mod(s)…",
            fg=COULEUR_ORANGE,
        )

        def _tache():
            resultats = verifier_maj_mods(mods_map, forcer=forcer)

            def _appliquer():
                self._verif_maj_workshop_en_cours = False
                self.etats_maj_workshop.update(resultats)
                nb_maj = sum(1 for v in resultats.values() if v.get("statut") == "maj_dispo")
                if nb_maj > 0:
                    self.lbl_statut_bas.configure(
                        text=f"{nb_maj} mise(s) à jour détectée(s) sur Steam Workshop.",
                        fg=COULEUR_ORANGE,
                    )
                else:
                    self.lbl_statut_bas.configure(
                        text=f"Tous les mods vérifiés ({len(resultats)}) sont à jour.",
                        fg=COULEUR_VERT,
                    )
                if self.mod_solo_ouvert_id:
                    lbl = self.widgets_accordeon_solo.get("lbl_maj_steam")
                    if lbl is not None and lbl.winfo_exists():
                        texte, couleur = self._texte_statut_maj_mod(self.mod_solo_ouvert_id)
                        lbl.configure(text=texte, fg=couleur)

            self._planifier_ui(_appliquer)

        threading.Thread(target=_tache, daemon=True).start()

    def _basculer_mode_presets_solo(self, mode):
        self.mode_preset_solo = "missions" if mode == "missions" else "perso"
        if self.mode_preset_solo == "perso":
            self.btn_mode_preset_perso.configure(bg=COULEUR_BLEU, fg="#FFFFFF")
            self.btn_mode_preset_missions.configure(bg=COULEUR_BOUTON_NEUTRE, fg=COULEUR_TEXTE_SECONDAIRE)
        else:
            self.btn_mode_preset_missions.configure(bg=COULEUR_BLEU, fg="#FFFFFF")
            self.btn_mode_preset_perso.configure(bg=COULEUR_BOUTON_NEUTRE, fg=COULEUR_TEXTE_SECONDAIRE)
        self._maj_liste_presets_ui()

    def _maj_liste_presets_ui(self, selection=""):
        self.presets_mods = charger_presets()
        self.presets_missions = charger_presets_missions()
        if self.mode_preset_solo == "missions":
            noms = [e["nom"] for e in self.presets_missions]
        else:
            noms = sorted(self.presets_mods.keys(), key=str.casefold)
        self.combo_presets.configure(values=noms)
        if selection and selection in noms:
            self.var_preset_selection.set(selection)
        elif self.var_preset_selection.get() not in noms:
            self.var_preset_selection.set(noms[0] if noms else "")

    def _on_charger_preset_solo(self):
        nom = (self.var_preset_selection.get() or "").strip()
        if self.mode_preset_solo == "missions":
            entree = next((e for e in self.presets_missions if e["nom"] == nom), None)
            if not entree:
                messagebox.showinfo(
                    "Aucun preset", "Sélectionne un preset de mission à charger."
                )
                return
            ids_preset = entree["mods"]
        else:
            if not nom or nom not in self.presets_mods:
                messagebox.showinfo(
                    "Aucun preset", "Sélectionne un preset sauvegardé à charger."
                )
                return
            ids_preset = self.presets_mods[nom]

        self.mods_solo_coches = set(ids_preset)
        if self.mode_preset_solo == "perso":
            self.var_nom_preset.set(nom)
            self.config["dernier_preset_solo"] = nom
            sauvegarder_config_joueur(self.config)
        self._remplir_liste_solo()
        self._maj_etat_dependances_solo()
        self._precharger_dependances_coches_async()

        ids_locaux = {m["id"] for m in self.mods_workshop_locaux}
        manquants = [mid for mid in ids_preset if mid not in ids_locaux]
        if manquants:
            self.lbl_statut_bas.configure(
                text=f"Preset « {nom} » chargé ({len(manquants)} mod(s) non installé(s) localement).",
                fg=COULEUR_ORANGE,
            )
        else:
            self.lbl_statut_bas.configure(
                text=f"Preset « {nom} » chargé ({len(ids_preset)} mod(s)).",
                fg=COULEUR_VERT,
            )

    def _on_sauvegarder_preset_solo(self):
        nom = (self.var_nom_preset.get() or "").strip()
        if not nom:
            messagebox.showwarning(
                "Nom requis", "Saisis un nom pour enregistrer le preset."
            )
            return

        ids_ordonnes = [
            m["id"]
            for m in self.mods_workshop_locaux
            if m["id"] in self.mods_solo_coches
        ]
        # Conserver aussi d'éventuels IDs cochés non encore scannés
        for mod_id in sorted(self.mods_solo_coches):
            if mod_id not in ids_ordonnes:
                ids_ordonnes.append(mod_id)

        if not definir_preset(nom, ids_ordonnes):
            messagebox.showerror(
                "Erreur", "Impossible d'enregistrer presets_mods.json."
            )
            return

        self.config["dernier_preset_solo"] = nom
        sauvegarder_config_joueur(self.config)
        self._maj_liste_presets_ui(selection=nom)
        self.lbl_statut_bas.configure(
            text=f"Preset « {nom} » enregistré ({len(ids_ordonnes)} mod(s)).",
            fg=COULEUR_VERT,
        )

    def _on_supprimer_preset_solo(self):
        nom = (self.var_preset_selection.get() or "").strip()
        if self.mode_preset_solo == "missions":
            if not nom or not any(e["nom"] == nom for e in self.presets_missions):
                messagebox.showinfo(
                    "Aucun preset", "Sélectionne un preset de mission à supprimer."
                )
                return
            if not messagebox.askyesno(
                "Supprimer le preset",
                f"Supprimer définitivement le preset de mission « {nom} » ?",
            ):
                return
            if supprimer_preset_mission(nom):
                self._maj_liste_presets_ui()
                self.lbl_statut_bas.configure(
                    text=f"Preset de mission « {nom} » supprimé.", fg=COULEUR_TEXTE_SECONDAIRE
                )
            return

        if not nom or nom not in self.presets_mods:
            messagebox.showinfo(
                "Aucun preset", "Sélectionne un preset à supprimer."
            )
            return
        if not messagebox.askyesno(
            "Supprimer le preset",
            f"Supprimer définitivement le preset « {nom} » ?",
        ):
            return
        if supprimer_preset(nom):
            if self.config.get("dernier_preset_solo") == nom:
                self.config["dernier_preset_solo"] = ""
                sauvegarder_config_joueur(self.config)
            if self.var_nom_preset.get().strip() == nom:
                self.var_nom_preset.set("")
            self._maj_liste_presets_ui()
            self.lbl_statut_bas.configure(
                text=f"Preset « {nom} » supprimé.", fg=COULEUR_TEXTE_SECONDAIRE
            )

    def _on_lancer_solo(self):
        if self.lancement_en_cours:
            return
        self._maj_etat_dependances_solo()
        if self.solo_deps_bloquantes:
            messagebox.showwarning(
                "Dépendances manquantes",
                "Impossible de lancer : certains mods sélectionnés ont des dépendances requises non cochées ou non installées.",
                parent=self.racine,
            )
            return
        dossiers_mods = [
            m["chemin"]
            for m in self.mods_workshop_locaux
            if m["id"] in self.mods_solo_coches and m.get("chemin")
        ]
        self._executer_lancement_arma(
            dossiers_mods=dossiers_mods,
            file_patching=False,
            solo=True,
        )

    # ------------------------------------------------------------------
    # Logique onglet Paramètres avancés
    # ------------------------------------------------------------------

    @staticmethod
    def _libelle_pour_cle(options, cle, defaut_index=0):
        for k, libelle in options:
            if k == cle:
                return libelle
        return options[defaut_index][1]

    @staticmethod
    def _cle_pour_libelle(options, libelle_saisi, defaut=""):
        for k, libelle in options:
            if libelle == libelle_saisi or k == libelle_saisi:
                return k
        return defaut

    @staticmethod
    def _attacher_infobulle(widget, texte):
        fenetre = {"tip": None}

        def _afficher(_evt):
            if fenetre["tip"] is not None:
                return
            tip = tk.Toplevel(widget)
            tip.wm_overrideredirect(True)
            x = widget.winfo_rootx() + 18
            y = widget.winfo_rooty() + widget.winfo_height() + 4
            tip.wm_geometry(f"+{x}+{y}")
            lbl = tk.Label(
                tip,
                text=texte,
                justify="left",
                bg="#1a1d21",
                fg="#e6e8ec",
                relief="solid",
                borderwidth=1,
                padx=8,
                pady=6,
                wraplength=360,
                font=("Segoe UI", 8),
            )
            lbl.pack()
            fenetre["tip"] = tip

        def _masquer(_evt):
            tip = fenetre["tip"]
            if tip is not None:
                tip.destroy()
                fenetre["tip"] = None

        widget.bind("<Enter>", _afficher, add="+")
        widget.bind("<Leave>", _masquer, add="+")

    def _charger_parametres_dans_formulaire(self):
        self.var_no_pause.set(bool(self.config.get("no_pause", True)))
        self.var_window.set(bool(self.config.get("window", False)))
        self.var_huge_pages.set(bool(self.config.get("huge_pages", True)))
        self.var_enable_ht.set(bool(self.config.get("enable_ht", True)))
        self.var_notif_pret.set(bool(self.config.get("notif_serveur_pret", True)))

        apres = str(self.config.get("apres_lancement") or "garder").strip().lower()
        self.var_apres_lancement.set(
            self._libelle_pour_cle(OPTIONS_APRES_LANCEMENT, apres)
        )

        self.var_malloc.set(str(self.config.get("malloc") or ""))
        theme_cfg = str(self.config.get("theme") or THEME_DEFAUT).strip().lower()
        self.var_theme.set(self._libelle_pour_cle(OPTIONS_THEMES, theme_cfg))
        self.var_cpu_count.set(str(self.config.get("cpu_count") or 0))
        self.var_args_perso.set(str(self.config.get("args_perso") or ""))

        self.var_chemin_arma3.set(str(self.config.get("chemin_arma3_exe") or ""))
        srv_def = str(self.config.get("serveur_par_defaut") or "").strip().lower()
        self.var_serveur_defaut.set(
            self._libelle_pour_cle(OPTIONS_SERVEUR_DEFAUT, srv_def)
        )
        self.var_url_statut.set(
            str(self.config.get("url_statut_distant") or URL_STATUT_DISTANT_DEFAUT)
        )
        self.var_hote_serveur.set(str(self.config.get("hote_serveur") or ""))

        self.var_github_repo.set(str(self.config.get("github_repo") or ""))
        self.var_auto_update.set(bool(self.config.get("auto_update", True)))

    def _parcourir_arma3_exe(self):
        initial = self.var_chemin_arma3.get().strip() or self.arma3_exe or ""
        dossier_initial = os.path.dirname(initial) if initial else ""
        fichier = filedialog.askopenfilename(
            parent=self.racine,
            title="Sélectionner arma3_x64.exe",
            initialdir=dossier_initial if os.path.isdir(dossier_initial) else None,
            filetypes=[("Exécutable Arma 3", "arma3_x64.exe"), ("Exécutables", "*.exe")],
        )
        if fichier:
            self.var_chemin_arma3.set(os.path.normpath(fichier))

    def _on_ouvrir_dossier_rpt(self):
        if not ouvrir_dernier_rpt_client():
            messagebox.showinfo(
                "Dossier introuvable",
                "Le dossier %LOCALAPPDATA%\\Arma 3 n'existe pas encore sur ce poste.",
            )

    def _on_enregistrer_parametres(self):
        cpu_brut = self.var_cpu_count.get().strip() or "0"
        try:
            cpu_count = int(cpu_brut)
            if cpu_count < 0:
                raise ValueError
        except ValueError:
            messagebox.showwarning(
                "Valeur invalide",
                "Le nombre de cœurs CPU (-cpuCount) doit être un entier positif ou nul (0 = auto).",
            )
            return

        chemin_exe = self.var_chemin_arma3.get().strip()
        if chemin_exe and not os.path.isfile(chemin_exe):
            messagebox.showwarning(
                "Chemin introuvable",
                f"Le fichier spécifié est introuvable :\n{chemin_exe}",
            )
            return

        ancienne_url = (self.config.get("url_statut_distant") or "").strip()
        ancien_hote = (self.config.get("hote_serveur") or "").strip()

        nouvelle_url = self.var_url_statut.get().strip() or URL_STATUT_DISTANT_DEFAUT
        nouvel_hote = self.var_hote_serveur.get().strip()

        self.config["no_pause"] = bool(self.var_no_pause.get())
        self.config["window"] = bool(self.var_window.get())
        self.config["huge_pages"] = bool(self.var_huge_pages.get())
        self.config["enable_ht"] = bool(self.var_enable_ht.get())
        self.config["notif_serveur_pret"] = bool(self.var_notif_pret.get())
        self.config["apres_lancement"] = self._cle_pour_libelle(
            OPTIONS_APRES_LANCEMENT, self.var_apres_lancement.get(), defaut="garder"
        )

        ancien_theme = str(self.config.get("theme") or THEME_DEFAUT).strip().lower()
        nouveau_theme = self._cle_pour_libelle(
            OPTIONS_THEMES, self.var_theme.get(), defaut=THEME_DEFAUT
        )
        self.config["theme"] = nouveau_theme
        self.config["malloc"] = self.var_malloc.get().strip()
        self.config["cpu_count"] = cpu_count
        self.config["args_perso"] = self.var_args_perso.get().strip()

        self.config["chemin_arma3_exe"] = chemin_exe
        self.config["serveur_par_defaut"] = self._cle_pour_libelle(
            OPTIONS_SERVEUR_DEFAUT, self.var_serveur_defaut.get(), defaut=""
        )
        self.config["url_statut_distant"] = nouvelle_url
        self.config["hote_serveur"] = nouvel_hote

        self.config["github_repo"] = self.var_github_repo.get().strip()
        self.config["auto_update"] = bool(self.var_auto_update.get())

        if not sauvegarder_config_joueur(self.config):
            messagebox.showerror(
                "Erreur d'enregistrement",
                "Impossible d'écrire config_joueur.json.",
            )
            return

        self.arma3_exe = self._resoudre_arma3_exe()
        self._maj_badge_steam()
        self._maj_etat_bouton_rejoindre()

        if nouvelle_url != ancienne_url:
            self._demarrer_client_ws()
            self._scanner_en_arriere_plan(forcer_verif_mods=True)
        elif nouvel_hote != ancien_hote:
            self._scanner_en_arriere_plan(forcer_verif_mods=False)

        if nouveau_theme != ancien_theme:
            self.lbl_statut_bas.configure(
                text="Paramètres enregistrés. Relancez le launcher pour appliquer le nouveau thème.",
                fg=COULEUR_VERT,
            )
        else:
            self.lbl_statut_bas.configure(
                text="Paramètres avancés enregistrés et appliqués.", fg=COULEUR_VERT
            )

    # ------------------------------------------------------------------
    # Gestion automatique de mimalloc (GoldJohnKing)
    # ------------------------------------------------------------------

    def _verifier_mimalloc_au_demarrage(self):
        if not self.arma3_exe or not os.path.isfile(self.arma3_exe):
            return
        malloc_cfg = str(self.config.get("malloc") or "").strip().lower()
        if malloc_cfg and not malloc_cfg.startswith("mimalloc"):
            return
        if nom_malloc_mimalloc_local(self.arma3_exe):
            return
        self._lancer_installation_mimalloc(forcer=False, interactif=False)

    def _on_installer_mimalloc_manuel(self):
        if not self.arma3_exe or not os.path.isfile(self.arma3_exe):
            messagebox.showwarning(
                "Arma 3 introuvable",
                "Impossible de localiser arma3_x64.exe pour installer mimalloc.",
            )
            return
        self._lancer_installation_mimalloc(forcer=True, interactif=True)

    def _lancer_installation_mimalloc(self, forcer=False, interactif=False):
        if self._install_mimalloc_en_cours:
            return
        self._install_mimalloc_en_cours = True
        if hasattr(self, "btn_installer_mimalloc"):
            self.btn_installer_mimalloc.configure(state="disabled")

        def _tache():
            def _maj_statut(msg):
                self._planifier_ui(
                    lambda m=msg: self.lbl_statut_bas.configure(
                        text=m, fg=COULEUR_TEXTE_SECONDAIRE
                    )
                )

            ok, nom_malloc, msg = installer_mimalloc(
                self.arma3_exe,
                on_statut=_maj_statut,
                forcer_telechargement=forcer,
            )

            def _fin():
                self._install_mimalloc_en_cours = False
                if hasattr(self, "btn_installer_mimalloc"):
                    self.btn_installer_mimalloc.configure(state="normal")
                if ok and nom_malloc:
                    self.config["malloc"] = nom_malloc
                    self.var_malloc.set(nom_malloc)
                    sauvegarder_config_joueur(self.config)
                    self.lbl_statut_bas.configure(text=msg, fg=COULEUR_VERT)
                    if interactif:
                        messagebox.showinfo("mimalloc prêt", msg)
                else:
                    self.lbl_statut_bas.configure(text=msg, fg=COULEUR_ORANGE)
                    if interactif:
                        messagebox.showwarning("mimalloc", msg)

            self._planifier_ui(_fin)

        threading.Thread(target=_tache, daemon=True).start()

    # ------------------------------------------------------------------
    # Auto-update GitHub Releases
    # ------------------------------------------------------------------

    def _verifier_maj_au_demarrage(self):
        if not bool(self.config.get("auto_update", True)):
            return
        repo = (self.config.get("github_repo") or "").strip()
        if not repo:
            return
        self._lancer_verification_maj(repo, interactif=False)

    def _on_verifier_maj_manuel(self):
        repo = self.var_github_repo.get().strip()
        if not repo or "/" not in repo:
            messagebox.showwarning(
                "Dépôt GitHub invalide",
                "Saisis un dépôt au format « proprietaire/depot » avant de vérifier.",
            )
            return
        self._lancer_verification_maj(repo, interactif=True)

    def _lancer_verification_maj(self, repo, interactif=False):
        if self.verif_maj_en_cours:
            return
        self.verif_maj_en_cours = True
        if interactif and hasattr(self, "btn_verifier_maj"):
            self.btn_verifier_maj.configure(
                state="disabled", text="Vérification…"
            )

        def _tache():
            info = verifier_mise_a_jour(repo, VERSION_LAUNCHER)

            def _terminer():
                self.verif_maj_en_cours = False
                if hasattr(self, "btn_verifier_maj"):
                    self.btn_verifier_maj.configure(
                        state="normal", text="Vérifier maintenant"
                    )
                if info is None:
                    if interactif:
                        messagebox.showwarning(
                            "Vérification impossible",
                            "Impossible de récupérer la dernière release GitHub (dépôt introuvable ou hors ligne).",
                        )
                    return

                if info.get("disponible"):
                    self._afficher_banniere_maj(info)
                    if interactif:
                        messagebox.showinfo(
                            "Mise à jour disponible",
                            f"Nouvelle version disponible : {info['version']} (actuelle : {VERSION_LAUNCHER}).",
                        )
                elif interactif:
                    messagebox.showinfo(
                        "Launcher à jour",
                        f"Tu utilises déjà la dernière version ({VERSION_LAUNCHER}).",
                    )

            self._planifier_ui(_terminer)

        threading.Thread(target=_tache, daemon=True).start()

    def _afficher_banniere_maj(self, info_maj):
        self.info_maj_dispo = info_maj
        version = info_maj.get("version", "")
        self.lbl_maj_info.configure(
            text=f"Nouvelle mise à jour disponible : {version} (actuelle : {VERSION_LAUNCHER})"
        )
        self.cadre_maj.pack(fill="x", pady=(0, 8), before=self.notebook)

    def _masquer_banniere_maj(self):
        if self.telechargement_maj_en_cours:
            return
        self.cadre_maj.pack_forget()

    def _on_installer_maj(self):
        if not self.info_maj_dispo or self.telechargement_maj_en_cours:
            return
        self.telechargement_maj_en_cours = True
        self.btn_maj_installer.configure(
            state="disabled", text="Téléchargement…"
        )
        self.btn_maj_fermer.configure(state="disabled")
        info = dict(self.info_maj_dispo)

        def _progres(recus, total):
            if total > 0:
                pct = min(100, int(recus * 100 / total))
                texte = f"Téléchargement de la mise à jour : {pct} %"
            else:
                mo = recus / (1024 * 1024)
                texte = f"Téléchargement de la mise à jour : {mo:.1f} Mo"
            self._planifier_ui(
                lambda t=texte: self.lbl_maj_info.configure(text=t)
            )

        def _tache():
            succes, message = telecharger_et_preparer_maj(
                info, callback_progres=_progres
            )

            def _terminer():
                self.telechargement_maj_en_cours = False
                self.btn_maj_installer.configure(
                    state="normal", text="Mettre à jour"
                )
                self.btn_maj_fermer.configure(state="normal")
                if succes:
                    self.lbl_maj_info.configure(text=message)
                    self.lbl_statut_bas.configure(text=message, fg=COULEUR_VERT)
                    self.racine.after(400, self._fermer_application)
                else:
                    self.lbl_maj_info.configure(
                        text=f"Nouvelle mise à jour disponible : {info.get('version', '')}"
                    )
                    if "Mode script (.py)" in message:
                        messagebox.showinfo("Mise à jour", message)
                    else:
                        messagebox.showerror("Erreur mise à jour", message)

            self._planifier_ui(_terminer)

        threading.Thread(target=_tache, daemon=True).start()


def main():
    racine = tk.Tk()
    LauncherGOT(racine)
    racine.mainloop()


if __name__ == "__main__":
    main()
