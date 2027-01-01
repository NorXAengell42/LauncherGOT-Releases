# -*- coding: utf-8 -*-
"""
Pont Python <-> WebView2 (pywebview) pour le Launcher G.O.T Arma 3.
Réutilise l'intégralité des modules métier existants sans duplication.
"""

import base64
import ctypes
from ctypes import wintypes
import json
import mimetypes
import os
import sys
import threading
import time
import urllib.request
import webbrowser

# Sons système volontairement désactivés dans le launcher

from auto_update import telecharger_et_preparer_maj, verifier_mise_a_jour
from client_ws import ClientStatutWS
from config_joueur import (
    charger_config_joueur,
    sauvegarder_config_joueur,
    url_ws_depuis_url_statut,
)
from dependances_steam import (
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
from identite_appareil import (
    calculer_empreinte_materielle,
    demander_activation,
    recuperer_connexion_serveur,
    verifier_statut_activation,
)
from infos_workshop_cache import (
    lire_infos_cache_mods,
    recuperer_infos_batch_mods,
)
from jonctions_workshop import synchroniser_jonctions_workshop
from lanceur_arma import (
    etat_steam,
    lancer_arma3,
    ouvrir_dernier_rpt_client,
    ouvrir_dossier_mod,
    ouvrir_mod_steam,
    steam_est_lance,
)
from steamworks_ugc import reparer_mod_via_steamworks
from manifeste import (
    construire_profil_depuis_statut_distant,
    extraire_connexion_statut,
    recuperer_statut_distant,
    verifier_mods_profil,
)
from presets_mods import (
    charger_presets,
    charger_presets_missions,
    definir_preset,
    enregistrer_preset_mission,
    lire_details_mod,
    lister_mods_workshop_locaux,
    supprimer_preset,
    supprimer_preset_mission,
)
from requete_a2s import interroger_info_a2s, interroger_joueurs_a2s
from themes_got import options_themes
from verification_maj import lire_etat_maj_en_cache, verifier_maj_mods
from verification_mod import verifier_integrite_mod

VERSION_LAUNCHER = "v3.2.16-web"
LARGEUR_MIN_FENETRE = 940
HAUTEUR_MIN_FENETRE = 600
INTERVALLE_SECOURS_SEC = 8.0
STATUTS_BLOQUANTS = ("MANQUANT", "ABONNE_EN_ATTENTE", "EN_TELECHARGEMENT", "MAJ_ATTENTE")
STATUTS_EN_COURS = ("ABONNE_EN_ATTENTE", "EN_TELECHARGEMENT")


def _chemin_ressource_interne(nom_relatif):
    """Résout un fichier embarqué (source ou PyInstaller _MEIPASS)."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, nom_relatif)


def _encoder_image_data_uri(chemin_image):
    """Encode une image locale en data URI pour affichage fiable dans WebView2."""
    if not chemin_image or not os.path.isfile(chemin_image):
        return ""
    mime, _ = mimetypes.guess_type(chemin_image)
    if not mime:
        mime = "image/jpeg"
    try:
        with open(chemin_image, "rb") as f:
            b64 = base64.b64encode(f.read()).decode("ascii")
        return f"data:{mime};base64,{b64}"
    except OSError:
        return ""


def _lister_mallocs_disponibles(arma3_exe):
    """Liste les allocateurs mémoire (.dll) présents dans <Arma 3>\\Dll\\."""
    noms = []
    if arma3_exe and os.path.isfile(arma3_exe):
        dossier_dll = os.path.join(os.path.dirname(arma3_exe), "Dll")
        if os.path.isdir(dossier_dll):
            try:
                for entree in sorted(os.listdir(dossier_dll)):
                    bas = entree.lower()
                    if bas.endswith(".dll") and ("malloc" in bas or "mimalloc" in bas):
                        noms.append(os.path.splitext(entree)[0])
            except OSError:
                pass
    return noms


class ApiLauncherGOT:
    """API exposée à JavaScript via pywebview (window.pywebview.api)."""

    def __init__(self):
        self._window = None
        self._stop_event = threading.Event()
        self._verrou = threading.RLock()
        self.config = charger_config_joueur()
        self.chemin_steam = trouver_chemin_steam()
        self.bibliotheques = trouver_bibliotheques_steam(self.chemin_steam)
        self.dossier_workshop, self.chemin_acf = trouver_workshop_arma3(self.bibliotheques)
        self.arma3_exe = self._resoudre_arma3_exe()
        self.mods_locaux = []
        self.mods_par_id = {}
        self.statut_distant = None
        self.serveurs_distants = []
        self.serveur_selectionne_id = ""
        self.statut_serveur_actif = None
        self.profil_serveur = None
        self.connexion_serveur = {"hote_public": "", "port": 2302, "mot_de_passe": "", "source": "aucune"}
        self.resultats_mods_serveur = []
        self.serveur_etait_pret = False
        self._premier_statut_recu = False
        self._fenetre_maximisee = False
        self._info_maj_dispo = None
        self._maj_en_cours = False
        self._etat_activation = {"statut": "en_verification", "empreinte_courte": "", "a_jeton": False}
        self.client_ws = None
        self.ws_etat = "deconnecte"
        self._boucle_demarree = False
        self._dernier_etat_steam = None
        self._surveillant_lock = threading.Lock()
        self._surveillant_actif = False
        self._surveillant_ids = set()
        self._surveillant_debut = 0.0
        self._infos_ws_en_cours = set()
        self._geste_fenetre_lock = threading.Lock()
        self._geste_fenetre_actif = False

    def attacher_fenetre(self, window):
        """Associe la fenêtre pywebview pour les notifications Python -> JS."""
        self._window = window

    def sauvegarder_geometrie_fenetre(self):
        """Enregistre la position, la taille et l'état maximisé de la fenêtre."""
        fen = self._window
        if fen is None:
            return
        try:
            cfg = dict(self.config)
            cfg["fenetre_maximisee"] = bool(self._fenetre_maximisee)
            if not self._fenetre_maximisee:
                w = int(fen.width)
                h = int(fen.height)
                x = int(fen.x)
                y = int(fen.y)
                if w >= 400 and h >= 300:
                    cfg["fenetre_largeur"] = w
                    cfg["fenetre_hauteur"] = h
                    cfg["fenetre_x"] = x
                    cfg["fenetre_y"] = y
            self.config = cfg
            sauvegarder_config_joueur(cfg)
        except Exception:
            pass

    def fermer(self):
        """Sauvegarde la géométrie et arrête proprement les threads de fond / WebSocket."""
        self.sauvegarder_geometrie_fenetre()
        self._stop_event.set()
        if self.client_ws is not None:
            try:
                self.client_ws.arreter()
            except Exception:
                pass

    def _resoudre_arma3_exe(self):
        manuel = (self.config.get("chemin_arma3_exe") or "").strip()
        if manuel and os.path.isfile(manuel):
            return manuel
        return trouver_arma3_exe(self.bibliotheques) or ""

    def _executer_js(self, nom_fonction, *args):
        fen = self._window
        if fen is None or self._stop_event.is_set():
            return
        try:
            args_json = ", ".join(json.dumps(a, ensure_ascii=False) for a in args)
            fen.evaluate_js(f"if (window.{nom_fonction}) window.{nom_fonction}({args_json});")
        except Exception:
            pass

    def _scanner_mods_locaux(self):
        self.dossier_workshop, self.chemin_acf = trouver_workshop_arma3(self.bibliotheques)
        mods = lister_mods_workshop_locaux(self.dossier_workshop, self.chemin_acf)
        for mod in mods:
            etat_cache = lire_etat_maj_en_cache(mod["id"], mod.get("timeupdated", 0))
            mod["etat_maj"] = etat_cache.get("statut", "inconnu")
        with self._verrou:
            self.mods_locaux = mods
            self.mods_par_id = {m["id"]: m for m in mods}
        return mods

    def initialiser(self):
        """Appel initial depuis JS dès pywebviewready."""
        mods = self._scanner_mods_locaux()
        if not self._boucle_demarree:
            self._boucle_demarree = True
            threading.Thread(target=self._tache_jonctions, daemon=True).start()
            threading.Thread(target=self._tache_mimalloc_auto, daemon=True).start()
            threading.Thread(target=self._tache_verif_maj_auto, args=(True,), daemon=True).start()
            threading.Thread(target=self._tache_verif_activation, daemon=True).start()
            self._demarrer_ws()
            threading.Thread(target=self._boucle_secours, daemon=True).start()
            threading.Thread(target=self._boucle_surveillance_steam, daemon=True).start()
            threading.Thread(target=self.rafraichir_serveur, daemon=True).start()

        etat_st = etat_steam()
        self._dernier_etat_steam = etat_st

        return {
            "version": VERSION_LAUNCHER,
            "config": self.config,
            "themes": [{"cle": c, "libelle": lib} for c, lib in options_themes()],
            "profils_arma": lister_profils_arma3(),
            "mallocs": _lister_mallocs_disponibles(self.arma3_exe),
            "mods": mods,
            "presets_perso": charger_presets(),
            "presets_missions": charger_presets_missions(),
            "steam_ok": etat_st == "actif",
            "steam_etat": etat_st,
            "dernier_preset_solo": self.config.get("dernier_preset_solo", ""),
            "mode_exe": bool(getattr(sys, "frozen", False)),
        }

    # ==================== CONTRÔLES FENÊTRE SANS BORDURE ====================

    def fenetre_minimiser(self):
        if self._window is None:
            return False
        try:
            self._window.minimize()
            return True
        except Exception:
            return False

    def fenetre_agrandir_ou_restaurer(self):
        if self._window is None:
            return False
        try:
            if self._fenetre_maximisee:
                self._window.restore()
                self._fenetre_maximisee = False
            else:
                self._window.maximize()
                self._fenetre_maximisee = True
            return self._fenetre_maximisee
        except Exception:
            return False

    def _obtenir_hwnd(self):
        """Retourne le HWND natif Windows de la fenêtre pywebview."""
        if self._window is None or os.name != "nt":
            return 0
        u32 = ctypes.windll.user32
        try:
            native = getattr(self._window, "native", None)
            if native is not None and hasattr(native, "Handle"):
                hwnd = int(native.Handle.ToInt64())
                if hwnd and u32.IsWindow(hwnd):
                    return hwnd
        except Exception:
            pass
        try:
            titre = getattr(self._window, "title", "") or ""
            if titre:
                hwnd = int(u32.FindWindowW(None, titre))
                if hwnd and u32.IsWindow(hwnd):
                    return hwnd
        except Exception:
            pass
        return 0

    def _echelle_dpi_hwnd(self, hwnd):
        """Retourne le facteur d'échelle DPI de la fenêtre (1.0 par défaut)."""
        try:
            dpi = ctypes.windll.user32.GetDpiForWindow(hwnd)
            if dpi and dpi >= 72:
                return float(dpi) / 96.0
        except Exception:
            pass
        return 1.0

    def fenetre_deplacer(self):
        """Déplacement natif fiable via GetCursorPos + SetWindowPos (compatible frameless/WebView2)."""
        if os.name != "nt" or self._fenetre_maximisee:
            return False
        hwnd = self._obtenir_hwnd()
        if not hwnd:
            return False
        with self._geste_fenetre_lock:
            if self._geste_fenetre_actif:
                return False
            self._geste_fenetre_actif = True

        u32 = ctypes.windll.user32
        pt0 = wintypes.POINT()
        rect0 = wintypes.RECT()
        if not u32.GetCursorPos(ctypes.byref(pt0)) or not u32.GetWindowRect(hwnd, ctypes.byref(rect0)):
            with self._geste_fenetre_lock:
                self._geste_fenetre_actif = False
            return False

        def _boucle():
            SWP_NOSIZE = 0x0001
            SWP_NOZORDER = 0x0004
            SWP_NOACTIVATE = 0x0010
            dernier = (pt0.x, pt0.y)
            pt = wintypes.POINT()
            try:
                while (u32.GetAsyncKeyState(0x01) & 0x8000) and not self._stop_event.is_set():
                    if not u32.GetCursorPos(ctypes.byref(pt)):
                        break
                    cur = (pt.x, pt.y)
                    if cur != dernier:
                        dx = cur[0] - pt0.x
                        dy = cur[1] - pt0.y
                        u32.SetWindowPos(
                            hwnd,
                            0,
                            rect0.left + dx,
                            rect0.top + dy,
                            0,
                            0,
                            SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE,
                        )
                        dernier = cur
                    time.sleep(0.006)
            finally:
                with self._geste_fenetre_lock:
                    self._geste_fenetre_actif = False

        threading.Thread(target=_boucle, daemon=True).start()
        return True

    def fenetre_redimensionner(self, bord):
        """Redimensionnement fiable via GetCursorPos + SetWindowPos (contourne FormBorderStyle.None)."""
        if os.name != "nt" or self._fenetre_maximisee:
            return False
        bord_norm = str(bord or "").lower()
        if bord_norm not in ("n", "s", "e", "w", "nw", "ne", "sw", "se"):
            return False
        hwnd = self._obtenir_hwnd()
        if not hwnd:
            return False
        with self._geste_fenetre_lock:
            if self._geste_fenetre_actif:
                return False
            self._geste_fenetre_actif = True

        u32 = ctypes.windll.user32
        pt0 = wintypes.POINT()
        rect0 = wintypes.RECT()
        if not u32.GetCursorPos(ctypes.byref(pt0)) or not u32.GetWindowRect(hwnd, ctypes.byref(rect0)):
            with self._geste_fenetre_lock:
                self._geste_fenetre_actif = False
            return False

        echelle = self._echelle_dpi_hwnd(hwnd)
        min_w = int(round(LARGEUR_MIN_FENETRE * echelle))
        min_h = int(round(HAUTEUR_MIN_FENETRE * echelle))

        def _boucle():
            SWP_NOZORDER = 0x0004
            SWP_NOACTIVATE = 0x0010
            dernier = (pt0.x, pt0.y)
            pt = wintypes.POINT()
            try:
                while (u32.GetAsyncKeyState(0x01) & 0x8000) and not self._stop_event.is_set():
                    if not u32.GetCursorPos(ctypes.byref(pt)):
                        break
                    cur = (pt.x, pt.y)
                    if cur != dernier:
                        dx = cur[0] - pt0.x
                        dy = cur[1] - pt0.y
                        gauche = rect0.left
                        haut = rect0.top
                        droite = rect0.right
                        bas = rect0.bottom

                        if "w" in bord_norm:
                            gauche = min(rect0.left + dx, droite - min_w)
                        if "e" in bord_norm:
                            droite = max(rect0.right + dx, gauche + min_w)
                        if "n" in bord_norm:
                            haut = min(rect0.top + dy, bas - min_h)
                        if "s" in bord_norm:
                            bas = max(rect0.bottom + dy, haut + min_h)

                        u32.SetWindowPos(
                            hwnd,
                            0,
                            gauche,
                            haut,
                            droite - gauche,
                            bas - haut,
                            SWP_NOZORDER | SWP_NOACTIVATE,
                        )
                        dernier = cur
                    time.sleep(0.006)
            finally:
                with self._geste_fenetre_lock:
                    self._geste_fenetre_actif = False

        threading.Thread(target=_boucle, daemon=True).start()
        return True

    def fenetre_fermer(self):
        self.fermer()
        if self._window is None:
            return False
        try:
            self._window.destroy()
            return True
        except Exception:
            return False

    # ==================== TÂCHES DE FOND ====================

    def _tache_jonctions(self):
        if not self.arma3_exe or not self.mods_locaux:
            return
        try:
            res = synchroniser_jonctions_workshop(self.arma3_exe, self.mods_locaux)
            self._executer_js("__got_on_jonctions", res)
        except Exception:
            pass

    def _malloc_effectif(self):
        """Utilise mimalloc en priorité s'il est installé, sinon laisse Arma 3 choisir."""
        local_mimalloc = nom_malloc_mimalloc_local(self.arma3_exe)
        if local_mimalloc:
            return local_mimalloc
        demande = str(self.config.get("malloc") or "").strip()
        if demande and self.arma3_exe and os.path.isfile(self.arma3_exe):
            chemin_dll = os.path.join(os.path.dirname(self.arma3_exe), "Dll", f"{demande}.dll")
            if os.path.isfile(chemin_dll):
                return demande
        return ""

    def _tache_mimalloc_auto(self):
        if not self.arma3_exe or not os.path.isfile(self.arma3_exe):
            return
        if nom_malloc_mimalloc_local(self.arma3_exe):
            return
        ok, nom, msg = installer_mimalloc(self.arma3_exe)
        if ok and nom:
            self.config["malloc"] = nom
            sauvegarder_config_joueur(self.config)
            self._executer_js(
                "__got_on_mimalloc",
                {"ok": True, "message": msg, "mallocs": _lister_mallocs_disponibles(self.arma3_exe)},
            )

    def _demarrer_ws(self):
        url_statut = (self.config.get("url_statut_distant") or "").strip()
        url_ws = url_ws_depuis_url_statut(url_statut)
        if not url_ws:
            return
        if self.client_ws is not None:
            try:
                self.client_ws.arreter()
            except Exception:
                pass
        self.client_ws = ClientStatutWS(
            url_ws=url_ws,
            callback_statut=self._on_ws_statut,
            callback_etat_ws=self._on_ws_etat,
            callback_maj=self._on_ws_maj,
            callback_activation=self._on_ws_activation,
        )
        self.client_ws.demarrer()

    def _on_ws_etat(self, etat):
        self.ws_etat = etat
        self._executer_js("__got_on_ws_state", etat)

    def _on_ws_statut(self, donnees):
        if isinstance(donnees, dict):
            self._traiter_statut_serveur(donnees, "")

    def _on_ws_maj(self, charge):
        """Push instantané de MàJ launcher depuis le Worker (0 polling)."""
        version = str((charge or {}).get("version") or "").strip()
        notes = str((charge or {}).get("notes") or "").strip()
        if not version or version == VERSION_LAUNCHER:
            return
        threading.Thread(target=self._tache_verif_maj_auto, args=(False,), daemon=True).start()

    def _on_ws_activation(self, charge):
        """Débloque/rebloque instantanément dès décision admin sur le Worker."""
        threading.Thread(target=self._tache_verif_activation, daemon=True).start()

    def _tache_verif_activation(self):
        url = (self.config.get("url_statut_distant") or "").strip()
        res = verifier_statut_activation(url)
        with self._verrou:
            self._etat_activation = res
        self._executer_js("__got_on_activation", res)

    def obtenir_etat_activation(self):
        with self._verrou:
            if self._etat_activation.get("statut") == "en_verification":
                _, code = calculer_empreinte_materielle()
                return {"statut": "en_verification", "empreinte_courte": code, "a_jeton": False}
            return dict(self._etat_activation)

    def demander_activation_appareil(self, profil_choisi=None):
        url = (self.config.get("url_statut_distant") or "").strip()
        profil = str(profil_choisi or "").strip()
        if profil:
            self.config["nom_profil_arma"] = profil
            sauvegarder_config_joueur(self.config)
        else:
            profil = (self.config.get("nom_profil_arma") or "").strip()
        if not profil:
            profils = lister_profils_arma3()
            profil = profils[0] if profils else "Joueur"
        res = demander_activation(url, profil, VERSION_LAUNCHER)
        with self._verrou:
            self._etat_activation = {
                "ok": res.get("ok", False),
                "statut": res.get("statut", "non_active"),
                "empreinte_courte": res.get("empreinte_courte", ""),
                "a_jeton": res.get("statut") == "approuve",
                "retry_after": int(res.get("retry_after") or 0),
                "message": res.get("message") or res.get("erreur") or "",
            }
            out = dict(self._etat_activation)
        self._executer_js("__got_on_activation", out)
        return out

    def _boucle_secours(self):
        while not self._stop_event.wait(INTERVALLE_SECOURS_SEC):
            if self.ws_etat != "connecte":
                self.rafraichir_serveur()

    def _boucle_surveillance_steam(self):
        while not self._stop_event.wait(3.0):
            etat = etat_steam()
            if etat != self._dernier_etat_steam:
                self._dernier_etat_steam = etat
                self._executer_js("__got_on_steam_state", etat)

    def _tache_verif_maj_auto(self, au_demarrage=False):
        repo = (self.config.get("github_repo") or "").strip()
        if not repo or self._maj_en_cours:
            return
        try:
            info = verifier_mise_a_jour(repo, VERSION_LAUNCHER)
        except Exception:
            return
        if not isinstance(info, dict) or not info.get("disponible"):
            return
        self._info_maj_dispo = info
        if au_demarrage and getattr(sys, "frozen", False) and self.config.get("auto_update", True):
            self.appliquer_maj_launcher()
        else:
            self._executer_js(
                "__got_on_update_available",
                {
                    "version": info.get("version", ""),
                    "notes": info.get("notes", ""),
                    "mode_exe": bool(getattr(sys, "frozen", False)),
                },
            )

    def _interroger_a2s(self, statut, connexion):
        if not isinstance(statut, dict) or not statut.get("en_ligne"):
            return [], None
        hote = connexion.get("hote_public") or self.config.get("hote_serveur") or "127.0.0.1"
        port_jeu = int(connexion.get("port") or statut.get("port") or 2302)
        ports_candidats = []
        port_q = statut.get("port_query")
        if port_q:
            ports_candidats.append(int(port_q))
        ports_candidats.extend([port_jeu + 1, 2303, 2313])
        vus = set()
        for p in ports_candidats:
            if p in vus:
                continue
            vus.add(p)
            t0 = time.monotonic()
            info = interroger_info_a2s(hote, p, timeout=0.6)
            if info:
                ping_ms = max(1, int((time.monotonic() - t0) * 1000))
                joueurs_map = interroger_joueurs_a2s(hote, p, timeout=0.6)
                if isinstance(joueurs_map, dict):
                    joueurs = [
                        {"nom": str(nom), "duree_texte": str(duree)}
                        for nom, duree in sorted(joueurs_map.items(), key=lambda kv: kv[0].lower())
                    ]
                else:
                    joueurs = []
                return joueurs, ping_ms
        return [], None

    def _extraire_liste_serveurs(self, statut):
        """Construit la liste ordonnée des serveurs en ligne et visibles depuis la réponse Worker."""
        if not isinstance(statut, dict):
            return []
        liste = statut.get("liste_serveurs")
        if isinstance(liste, list) and liste:
            resultat = []
            for entree in liste:
                if not isinstance(entree, dict):
                    continue
                if entree.get("visible_launcher") is False:
                    continue
                if not entree.get("en_ligne"):
                    continue
                sid = str(entree.get("serveur_id") or entree.get("profil_id") or "principal").strip()
                copie = dict(entree)
                copie["serveur_id"] = sid
                resultat.append(copie)
            return resultat
        copie = dict(statut)
        copie["serveur_id"] = str(statut.get("serveur_id") or statut.get("profil_id") or "principal").strip()
        if copie.get("visible_launcher") is False or not copie.get("en_ligne"):
            return []
        return [copie]

    def _resume_serveur(self, s):
        sid = s.get("serveur_id", "")
        nom_defaut = "Serveur"
        if sid == "vps_liberation":
            nom_defaut = "G.O.T — Libération"
        elif sid == "vps_milsim":
            nom_defaut = "G.O.T — MilSim"
        elif sid == "local":
            nom_defaut = "G.O.T — DEV"
        return {
            "serveur_id": sid,
            "origine": s.get("origine", ""),
            "profil_id": s.get("profil_id", ""),
            "profil_nom": s.get("profil_nom") or nom_defaut,
            "etat": s.get("etat", "hors_ligne"),
            "en_ligne": bool(s.get("en_ligne")),
            "port": int(s.get("port") or 2302),
            "nb_mods": len(s.get("mods_workshop") or []),
            "nb_joueurs": len(s.get("joueurs_arma") or []),
            "file_patching": bool(s.get("file_patching")),
            "tfrs_actif": bool(s.get("tfrs_actif")),
            "message_info": s.get("message_info", ""),
        }

    def _appliquer_selection_serveur(self, erreur="", interroger_a2s=True):
        with self._verrou:
            liste = list(self.serveurs_distants)
            sid = self.serveur_selectionne_id
            cible = None
            if sid:
                for s in liste:
                    if s.get("serveur_id") == sid:
                        cible = s
                        break
            if cible is None and liste:
                cible = liste[0]
                self.serveur_selectionne_id = cible.get("serveur_id", "")
            elif cible is None:
                self.serveur_selectionne_id = ""

            statut_actif = cible
            self.statut_serveur_actif = statut_actif
            self.connexion_serveur = extraire_connexion_statut(statut_actif) if statut_actif else {
                "hote_public": "",
                "port": 2302,
                "mot_de_passe": "",
                "source": "aucune",
            }
            self.profil_serveur = (
                construire_profil_depuis_statut_distant(statut_actif) if statut_actif else None
            )
            self.dossier_workshop, self.chemin_acf = trouver_workshop_arma3(self.bibliotheques)
            mods = (
                verifier_mods_profil(self.profil_serveur, self.dossier_workshop, self.chemin_acf)
                if self.profil_serveur
                else []
            )
            self._enrichir_mods_avec_cache(mods)
            self.resultats_mods_serveur = mods
            resumes = [self._resume_serveur(s) for s in liste]
            sid_actif = self.serveur_selectionne_id

        en_ligne = bool(statut_actif and statut_actif.get("en_ligne"))
        nb_manquants = sum(1 for m in mods if m["statut"] == "MANQUANT")
        nb_en_cours = sum(1 for m in mods if m["statut"] in STATUTS_EN_COURS)
        nb_maj = sum(1 for m in mods if m["statut"] == "MAJ_ATTENTE")
        mods_bloquants = (nb_manquants + nb_en_cours + nb_maj) > 0
        pret = en_ligne and not mods_bloquants and bool(self.arma3_exe)

        ids_en_cours = [
            str(m["id"])
            for m in mods
            if m["statut"] in STATUTS_EN_COURS and str(m.get("id", "")).isdigit()
        ]
        if ids_en_cours:
            self._demarrer_surveillant_mods(ids_en_cours)

        self._premier_statut_recu = True
        self.serveur_etait_pret = pret

        joueurs, ping_ms = (
            self._interroger_a2s(statut_actif, self.connexion_serveur)
            if (en_ligne and interroger_a2s)
            else ([], None)
        )
        if not joueurs and isinstance(statut_actif, dict):
            joueurs_statut = statut_actif.get("joueurs_arma") or []
            if isinstance(joueurs_statut, list) and joueurs_statut:
                joueurs = [
                    {"nom": str(n), "duree_texte": ""}
                    for n in joueurs_statut
                    if str(n).strip()
                ]
        etat_st = etat_steam()
        self._dernier_etat_steam = etat_st
        milsim_en_ligne = any(
            bool(s.get("en_ligne")) and str(s.get("serveur_id") or "") == "vps_milsim"
            for s in resumes
        )
        payload = {
            "statut": statut_actif,
            "serveurs": resumes,
            "serveur_selectionne_id": sid_actif,
            "erreur": erreur,
            "mods": mods,
            "nb_manquants": nb_manquants,
            "nb_en_cours": nb_en_cours,
            "nb_maj": nb_maj,
            "joueurs": joueurs,
            "ping_ms": ping_ms,
            "pret": pret,
            "steam_ok": etat_st == "actif",
            "steam_etat": etat_st,
            "prochaine_mission": None if milsim_en_ligne else self._recuperer_resume_mission(),
        }
        self._executer_js("__got_on_serveur", payload)

    def _enrichir_mods_avec_cache(self, mods):
        """Enrichit les mods avec le cache local et lance au besoin un batch Workshop."""
        ids_ws = [str(m.get("id", "")) for m in mods if str(m.get("id", "")).isdigit()]
        if not ids_ws:
            return
        cache = lire_infos_cache_mods(ids_ws)
        a_recuperer = []
        for m in mods:
            mid = str(m.get("id", ""))
            if not mid.isdigit():
                continue
            info = cache.get(mid)
            if info:
                nom_actuel = str(m.get("nom") or "").strip()
                if (not nom_actuel or nom_actuel == f"Mod {mid}") and info.get("nom"):
                    m["nom"] = info["nom"]
                if info.get("taille_texte"):
                    m["taille_texte"] = info["taille_texte"]
                if info.get("image_url"):
                    m["image_url"] = info["image_url"]
                if info.get("description_courte"):
                    m["description_courte"] = info["description_courte"]
            elif m.get("statut") in STATUTS_BLOQUANTS:
                a_recuperer.append(mid)

        manquants_fetch = [mid for mid in a_recuperer if mid not in self._infos_ws_en_cours]
        if manquants_fetch:
            self._infos_ws_en_cours.update(manquants_fetch)
            threading.Thread(
                target=self._tache_recuperer_infos_batch,
                args=(manquants_fetch,),
                daemon=True,
            ).start()

    def _tache_recuperer_infos_batch(self, ids_cibles):
        try:
            infos = recuperer_infos_batch_mods(ids_cibles)
            if infos:
                with self._verrou:
                    for m in self.resultats_mods_serveur:
                        mid = str(m.get("id", ""))
                        if mid in infos:
                            info = infos[mid]
                            nom_actuel = str(m.get("nom") or "").strip()
                            if (not nom_actuel or nom_actuel == f"Mod {mid}") and info.get("nom"):
                                m["nom"] = info["nom"]
                            if info.get("taille_texte"):
                                m["taille_texte"] = info["taille_texte"]
                            if info.get("image_url"):
                                m["image_url"] = info["image_url"]
                            if info.get("description_courte"):
                                m["description_courte"] = info["description_courte"]
                self._executer_js("__got_on_workshop_infos", infos)
        finally:
            self._infos_ws_en_cours.difference_update(ids_cibles)

    def _recuperer_resume_mission(self):
        """Récupère le résumé public de la prochaine mission MilSim et compare les mods locaux."""
        url_statut = (self.config.get("url_statut_distant") or "").strip().rstrip("/")
        if not url_statut:
            return None
        url_base = url_statut[: -len("/api/statut")] if url_statut.endswith("/api/statut") else url_statut
        try:
            req = urllib.request.Request(
                f"{url_base}/api/mission_milsim/resume",
                headers={"User-Agent": "GOT-Launcher/3.2"},
            )
            with urllib.request.urlopen(req, timeout=3.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except Exception:
            return None
        mission = data.get("prochaine_mission") if isinstance(data, dict) else None
        if not isinstance(mission, dict) or not mission.get("nom_fichier"):
            return None
        mods_requis = [str(m).strip().lstrip("@") for m in (mission.get("mods_requis") or []) if str(m).strip()]
        with self._verrou:
            locaux = set(self.mods_par_id.keys())
        mission["mods_requis"] = mods_requis
        mission["mods_manquants"] = [m for m in mods_requis if m not in locaux]
        return mission

    def installer_mods_manquants_mission(self, ids_manquants):
        """
        Revérifie localement les mods manquants d'une mission annoncée, démarre la
        surveillance locale conditionnelle et retourne la liste formatée pour la
        modale guidée (sans ouvrir Steam en rafale).
        """
        propres = []
        vus = set()
        for mid in ids_manquants or []:
            propre = str(mid or "").strip().lstrip("@")
            if propre.isdigit() and propre not in vus:
                vus.add(propre)
                propres.append(propre)

        if not propres:
            return {
                "ok": True,
                "deja_prets": True,
                "nb": 0,
                "items": [],
                "message": "Tous les mods requis pour la prochaine mission sont déjà prêts.",
            }

        self.dossier_workshop, self.chemin_acf = trouver_workshop_arma3(self.bibliotheques)
        profil_mission = {"mods_workshop": [{"id": mid, "nom": ""} for mid in propres]}
        mods_res = verifier_mods_profil(profil_mission, self.dossier_workshop, self.chemin_acf)
        self._enrichir_mods_avec_cache(mods_res)

        items = []
        for m in mods_res:
            statut = m.get("statut")
            mid = str(m.get("id", ""))
            if statut in STATUTS_BLOQUANTS and mid.isdigit():
                nom = str(m.get("nom") or "").strip()
                if not nom:
                    with self._verrou:
                        nom = str((self.mods_par_id.get(mid) or {}).get("nom") or f"Mod {mid}")
                items.append({
                    "id": mid,
                    "nom": nom,
                    "statut": statut,
                    "detail": str(m.get("detail") or ""),
                    "taille_texte": str(m.get("taille_texte") or ""),
                    "image_url": str(m.get("image_url") or ""),
                    "description_courte": str(m.get("description_courte") or ""),
                })

        cibles = [it["id"] for it in items]
        if not cibles:
            mods_locaux = self._scanner_mods_locaux()
            threading.Thread(target=self._tache_jonctions, daemon=True).start()
            self._appliquer_selection_serveur(erreur="", interroger_a2s=False)
            self._executer_js("__got_on_mods_local_updated", mods_locaux, [])
            return {
                "ok": True,
                "deja_prets": True,
                "nb": 0,
                "items": [],
                "message": "Tous les mods requis pour la prochaine mission sont déjà téléchargés et prêts.",
            }

        self._demarrer_surveillant_mods(cibles)
        return {
            "ok": True,
            "deja_prets": False,
            "nb": len(items),
            "items": items,
            "message": f"{len(items)} mod(s) à récupérer : suis les étapes une par une.",
        }

    def _signature_acf(self):
        """Retourne (mtime_ns, size) d'appworkshop_107410.acf pour détecter un changement local."""
        try:
            if self.chemin_acf and os.path.isfile(self.chemin_acf):
                st = os.stat(self.chemin_acf)
                return (st.st_mtime_ns, st.st_size)
        except OSError:
            pass
        return (0, 0)

    def _signature_dossiers_surveilles(self, ids_cibles):
        """Retourne une signature légère des dossiers Workshop surveillés."""
        if not self.dossier_workshop:
            return ()
        etats = []
        for mid in sorted(ids_cibles):
            chemin = os.path.join(self.dossier_workshop, mid)
            try:
                if os.path.isdir(chemin):
                    st = os.stat(chemin)
                    etats.append((mid, st.st_mtime_ns, len(os.listdir(chemin))))
                else:
                    etats.append((mid, 0, 0))
            except OSError:
                etats.append((mid, 0, 0))
        return tuple(etats)

    def _demarrer_surveillant_mods(self, ids_cibles):
        """
        Lance une surveillance locale conditionnelle (zéro polling H24, zéro réseau).
        S'arrête automatiquement dès que tous les mods surveillés sont téléchargés et prêts,
        ou après un délai de sécurité de 30 minutes.
        """
        propres = {str(m).strip().lstrip("@") for m in (ids_cibles or []) if str(m).strip().lstrip("@").isdigit()}
        if not propres:
            return
        with self._surveillant_lock:
            self._surveillant_ids.update(propres)
            self._surveillant_debut = time.monotonic()
            if self._surveillant_actif:
                return
            self._surveillant_actif = True
        threading.Thread(target=self._boucle_surveillance_mods, daemon=True).start()

    def _boucle_surveillance_mods(self):
        """Surveille l'apparition/MàJ des mods Workshop ciblés après un clic de téléchargement."""
        derniere_sig_acf = self._signature_acf()
        with self._surveillant_lock:
            ids_init = set(self._surveillant_ids)
        derniere_sig_dossiers = self._signature_dossiers_surveilles(ids_init)
        with self._verrou:
            anciens_ids = set(self.mods_par_id.keys())
            derniers_statuts = {
                str(m.get("id")): m.get("statut") for m in self.resultats_mods_serveur
            }
        duree_max_sec = 1800.0

        try:
            while not self._stop_event.wait(2.0):
                with self._surveillant_lock:
                    ids_cibles = set(self._surveillant_ids)
                    debut = self._surveillant_debut
                if not ids_cibles:
                    break
                if (time.monotonic() - debut) > duree_max_sec:
                    break

                self.dossier_workshop, self.chemin_acf = trouver_workshop_arma3(self.bibliotheques)
                sig_acf = self._signature_acf()
                sig_dossiers = self._signature_dossiers_surveilles(ids_cibles)
                if sig_acf == derniere_sig_acf and sig_dossiers == derniere_sig_dossiers:
                    continue
                derniere_sig_acf = sig_acf
                derniere_sig_dossiers = sig_dossiers

                mods_locaux = self._scanner_mods_locaux()
                nouveaux_par_id = {m["id"]: m for m in mods_locaux}

                with self._verrou:
                    profil = self.profil_serveur
                mods_res = (
                    verifier_mods_profil(profil, self.dossier_workshop, self.chemin_acf)
                    if profil
                    else []
                )
                self._enrichir_mods_avec_cache(mods_res)
                statuts_par_id = {str(m.get("id")): m.get("statut") for m in mods_res}

                transition = any(
                    statuts_par_id.get(mid) != derniers_statuts.get(mid)
                    for mid in ids_cibles
                )
                derniers_statuts = statuts_par_id

                prets = set()
                noms_prets = []
                for mid in ids_cibles:
                    if mid in statuts_par_id:
                        if statuts_par_id[mid] == "OK":
                            prets.add(mid)
                            info = nouveaux_par_id.get(mid)
                            noms_prets.append(info["nom"] if info else f"Mod {mid}")
                    elif mid in nouveaux_par_id:
                        prets.add(mid)
                        noms_prets.append(nouveaux_par_id[mid]["nom"])

                if prets:
                    with self._surveillant_lock:
                        self._surveillant_ids.difference_update(prets)
                    with self._verrou:
                        if profil:
                            self.resultats_mods_serveur = mods_res
                    threading.Thread(target=self._tache_jonctions, daemon=True).start()
                    self._appliquer_selection_serveur(erreur="", interroger_a2s=False)
                    self._executer_js(
                        "__got_on_mods_local_updated",
                        mods_locaux,
                        noms_prets,
                    )
                elif transition:
                    with self._verrou:
                        if profil:
                            self.resultats_mods_serveur = mods_res
                    self._appliquer_selection_serveur(erreur="", interroger_a2s=False)
                elif set(nouveaux_par_id.keys()) != anciens_ids:
                    anciens_ids = set(nouveaux_par_id.keys())
                    self._appliquer_selection_serveur(erreur="", interroger_a2s=False)
                    self._executer_js("__got_on_mods_local_updated", mods_locaux, [])
                if prets:
                    anciens_ids = set(nouveaux_par_id.keys())
        finally:
            with self._surveillant_lock:
                self._surveillant_actif = False
                if (time.monotonic() - self._surveillant_debut) > duree_max_sec:
                    self._surveillant_ids.clear()

    def _traiter_statut_serveur(self, statut, erreur):
        with self._verrou:
            self.statut_distant = statut
            self.serveurs_distants = self._extraire_liste_serveurs(statut)
        self._appliquer_selection_serveur(erreur=erreur, interroger_a2s=True)

    # ==================== ACTIONS EXPOSÉES À JS ====================

    def selectionner_serveur(self, serveur_id):
        sid = str(serveur_id or "").strip()
        with self._verrou:
            if sid:
                self.serveur_selectionne_id = sid
        threading.Thread(
            target=self._appliquer_selection_serveur,
            kwargs={"erreur": "", "interroger_a2s": True},
            daemon=True,
        ).start()
        return True

    def rafraichir_serveur(self):
        url = (self.config.get("url_statut_distant") or "").strip()
        statut, err = recuperer_statut_distant(url, timeout=4.0)
        self._traiter_statut_serveur(statut, err)
        return True

    def obtenir_details_local_mod(self, mod_id):
        """Retourne immédiatement les infos locales et le cache disque (zéro appel réseau)."""
        mod_id_str = str(mod_id or "").strip()
        with self._verrou:
            mod = self.mods_par_id.get(mod_id_str)
        if not mod:
            return {}

        details = lire_details_mod(
            mod.get("chemin", ""),
            mod_id=mod_id_str,
            taille=mod.get("taille", 0),
            timeupdated=mod.get("timeupdated", 0),
        )
        try:
            entree_dep = lire_cache_dependances(mod_id_str) or {}
        except Exception:
            entree_dep = {}

        if isinstance(entree_dep, dict) and entree_dep:
            if entree_dep.get("description") and details.get("description", "").startswith("Aucune"):
                details["description"] = entree_dep["description"]
            details["dependances"] = entree_dep.get("dependances") or []
            chemin_img = entree_dep.get("image_locale") or ""
            details["image_data"] = _encoder_image_data_uri(chemin_img) if chemin_img else ""
            details["cache_complet"] = bool(details["image_data"])
        else:
            details["dependances"] = []
            details["image_data"] = ""
            details["cache_complet"] = False

        details["etat_maj"] = mod.get("etat_maj", "inconnu")
        return details

    def obtenir_details_workshop_mod(self, mod_id):
        """Charge en arrière-plan les métadonnées/image Workshop et l'état MàJ (avec cache)."""
        mod_id_str = str(mod_id or "").strip()
        with self._verrou:
            mod = self.mods_par_id.get(mod_id_str)
        if not mod:
            return {}

        details = lire_details_mod(
            mod.get("chemin", ""),
            mod_id=mod_id_str,
            taille=mod.get("taille", 0),
            timeupdated=mod.get("timeupdated", 0),
        )
        try:
            entree_dep = lire_cache_dependances(mod_id_str) or {}
        except Exception:
            entree_dep = {}
        if not entree_dep:
            try:
                entree_dep = recuperer_infos_workshop(mod_id_str) or {}
            except Exception:
                entree_dep = {}

        if isinstance(entree_dep, dict):
            if entree_dep.get("description") and details.get("description", "").startswith("Aucune"):
                details["description"] = entree_dep["description"]
            details["dependances"] = entree_dep.get("dependances") or []
            chemin_img = entree_dep.get("image_locale") or ""
            if not chemin_img or not os.path.isfile(chemin_img):
                url_img = entree_dep.get("image_url") or ""
                if url_img:
                    try:
                        chemin_img = telecharger_image_mod(mod_id_str, url_img) or ""
                    except Exception:
                        chemin_img = ""
            details["image_data"] = _encoder_image_data_uri(chemin_img)
        else:
            details["dependances"] = []
            details["image_data"] = ""

        try:
            res_maj = verifier_maj_mods(
                {mod_id_str: mod.get("timeupdated", 0)},
                forcer=False,
            )
            info_maj = res_maj.get(mod_id_str) or {}
            details["etat_maj"] = info_maj.get("statut", mod.get("etat_maj", "inconnu"))
            with self._verrou:
                if mod_id_str in self.mods_par_id:
                    self.mods_par_id[mod_id_str]["etat_maj"] = details["etat_maj"]
        except Exception:
            details["etat_maj"] = mod.get("etat_maj", "inconnu")

        details["cache_complet"] = True
        return details

    def obtenir_details_mod(self, mod_id):
        """Alias rétro-compatible complet."""
        return self.obtenir_details_workshop_mod(mod_id)

    def forcer_maj_mods_manquants(self):
        """
        Revérifie d'abord l'état local (débloque immédiatement si déjà téléchargé).
        Sinon ouvre Steam Workshop pour les mods manquants/MàJ et démarre la surveillance
        locale conditionnelle jusqu'à la fin du téléchargement.
        """
        with self._verrou:
            profil = self.profil_serveur
            mods_res = list(self.resultats_mods_serveur)

        if profil:
            self.dossier_workshop, self.chemin_acf = trouver_workshop_arma3(self.bibliotheques)
            mods_res = verifier_mods_profil(profil, self.dossier_workshop, self.chemin_acf)
            self._enrichir_mods_avec_cache(mods_res)
            with self._verrou:
                self.resultats_mods_serveur = mods_res

        items = []
        for m in mods_res:
            statut = m.get("statut")
            mid = str(m.get("id", ""))
            if statut in STATUTS_BLOQUANTS and mid.isdigit():
                nom = str(m.get("nom") or "").strip()
                if not nom:
                    with self._verrou:
                        nom = str((self.mods_par_id.get(mid) or {}).get("nom") or f"Mod {mid}")
                items.append({
                    "id": mid,
                    "nom": nom,
                    "statut": statut,
                    "detail": str(m.get("detail") or ""),
                    "taille_texte": str(m.get("taille_texte") or ""),
                    "image_url": str(m.get("image_url") or ""),
                    "description_courte": str(m.get("description_courte") or ""),
                })

        cibles = [it["id"] for it in items]
        if not cibles:
            mods_locaux = self._scanner_mods_locaux()
            threading.Thread(target=self._tache_jonctions, daemon=True).start()
            self._appliquer_selection_serveur(erreur="", interroger_a2s=False)
            self._executer_js("__got_on_mods_local_updated", mods_locaux, [])
            return {
                "ok": True,
                "deja_prets": True,
                "nb": 0,
                "items": [],
                "message": "Tous les mods requis sont déjà téléchargés et prêts.",
            }

        self._demarrer_surveillant_mods(cibles)
        return {
            "ok": True,
            "deja_prets": False,
            "nb": len(items),
            "items": items,
            "message": f"{len(items)} mod(s) à récupérer : suis les étapes une par une.",
        }

    def verifier_maj_tous(self, forcer=True):
        def _tache():
            with self._verrou:
                mods_map = {m["id"]: m.get("timeupdated", 0) for m in self.mods_locaux}
            res = verifier_maj_mods(mods_map, forcer=bool(forcer))
            with self._verrou:
                for mid, info in res.items():
                    if mid in self.mods_par_id:
                        self.mods_par_id[mid]["etat_maj"] = info.get("statut", "inconnu")
            self._executer_js("__got_on_maj_batch", res)

        threading.Thread(target=_tache, daemon=True).start()
        return True

    def verifier_mod(self, mod_id):
        """Vérifie l'intégrité locale et Steam Workshop d'un mod individuel."""
        propre = str(mod_id or "").strip().lstrip("@")
        if not propre.isdigit():
            return {"ok": False, "message": "ID Workshop invalide."}

        def _tache():
            self.dossier_workshop, self.chemin_acf = trouver_workshop_arma3(self.bibliotheques)
            diag = verifier_integrite_mod(
                propre,
                self.dossier_workshop,
                self.chemin_acf,
                interroger_steam=True,
                arma3_exe=self.arma3_exe,
            )
            etat_maj = diag.get("etat_maj", "inconnu")
            if etat_maj and etat_maj != "inconnu":
                with self._verrou:
                    if propre in self.mods_par_id:
                        self.mods_par_id[propre]["etat_maj"] = etat_maj
            self._executer_js("__got_on_mod_diag", diag)

        threading.Thread(target=_tache, daemon=True).start()
        return {"ok": True}

    def reparer_mod(self, mod_id):
        """
        Déclenche le retéléchargement / la réparation directe d'un mod Workshop
        via l'API Steamworks UGC (ISteamUGC::DownloadItem), comme le launcher Arma 3 :
        sans ouvrir la page web du mod ni valider tout le jeu.
        """
        propre = str(mod_id or "").strip().lstrip("@")
        if not propre.isdigit():
            return {"ok": False, "message": "ID Workshop invalide."}

        def _tache():
            dernier_envoi = [0.0]

            def _on_progres(recu, total, _etat):
                maintenant = time.monotonic()
                if maintenant - dernier_envoi[0] < 0.35 and (total <= 0 or recu < total):
                    return
                dernier_envoi[0] = maintenant
                self._executer_js(
                    "__got_on_mod_reparation",
                    {
                        "id": propre,
                        "statut": "en_cours",
                        "ok": True,
                        "octets_recus": recu,
                        "octets_total": total,
                        "message": "Téléchargement Steam en cours…",
                    },
                )

            res = reparer_mod_via_steamworks(
                self.arma3_exe,
                propre,
                high_priority=True,
                attendre_sec=15.0,
                on_progres=_on_progres,
            )

            if res.get("ok"):
                if res.get("statut") == "termine":
                    mods = self._scanner_mods_locaux()
                    self._executer_js("__got_on_mods_locaux_maj", mods)
                else:
                    self._demarrer_surveillant_mods([propre])

            self._executer_js("__got_on_mod_reparation", res)

        threading.Thread(target=_tache, daemon=True).start()
        return {
            "ok": True,
            "message": "Demande de retéléchargement envoyée à Steam…",
        }

    def sauvegarder_preset_perso(self, nom, ids_mods):
        ok = definir_preset(nom, ids_mods)
        if ok:
            self.config["dernier_preset_solo"] = str(nom).strip()
            sauvegarder_config_joueur(self.config)
        return {"ok": ok, "presets_perso": charger_presets()}

    def supprimer_preset(self, type_preset, nom):
        if type_preset == "missions":
            ok = supprimer_preset_mission(nom)
            return {"ok": ok, "presets_missions": charger_presets_missions()}
        ok = supprimer_preset(nom)
        return {"ok": ok, "presets_perso": charger_presets()}

    def _appliquer_action_post_lancement(self):
        action = (self.config.get("apres_lancement") or "garder").lower()
        if self._window is None:
            return
        try:
            if action == "reduire":
                self._window.minimize()
            elif action == "fermer":
                self.fermer()
                self._window.destroy()
        except Exception:
            pass

    def rejoindre_serveur(self, mdp_manuel=""):
        def _tache():
            with self._verrou:
                profil = self.profil_serveur
                statut = self.statut_serveur_actif or self.statut_distant
                connexion = dict(self.connexion_serveur)
                mods_res = list(self.resultats_mods_serveur)

            if not profil or not statut:
                self._executer_js("__got_on_launch_done", {"ok": False, "message": "Statut serveur indisponible."})
                return

            # Vérification pré-lancement systématique des mods requis
            self._executer_js("__got_on_launch_status", "Vérification des mods requis…", "ok")
            self.dossier_workshop, self.chemin_acf = trouver_workshop_arma3(self.bibliotheques)
            mods_res = verifier_mods_profil(
                profil,
                self.dossier_workshop,
                self.chemin_acf,
                arma3_exe=self.arma3_exe,
                interroger_steamworks=True,
            )
            with self._verrou:
                self.resultats_mods_serveur = mods_res

            mods_bloquants = [
                m for m in mods_res if m.get("statut") in STATUTS_BLOQUANTS
            ]
            if mods_bloquants:
                res_steam = self.forcer_maj_mods_manquants()
                self._appliquer_selection_serveur(erreur="", interroger_a2s=False)
                self._executer_js(
                    "__got_on_launch_done",
                    {
                        "ok": False,
                        "message": f"Lancement suspendu : {res_steam['message']}",
                    },
                )
                return

            dossiers_mods = [m["chemin"] for m in mods_res if m.get("statut") == "OK" and m.get("chemin")]
            ids_ws = [str(m["id"]) for m in profil.get("mods_workshop", []) if m.get("id")]

            # Récupération authentifiée côté serveur (zéro clé partagée dans l'exe)
            url_statut = (self.config.get("url_statut_distant") or "").strip()
            serveur_id = str(statut.get("serveur_id") or "").strip()
            conn_privee, code_conn, err_conn = recuperer_connexion_serveur(url_statut, serveur_id)
            if conn_privee is None:
                if code_conn in (401, 403):
                    threading.Thread(target=self._tache_verif_activation, daemon=True).start()
                    self._executer_js(
                        "__got_on_launch_done",
                        {
                            "ok": False,
                            "message": "Appareil non activé ou révoqué. Demande l'activation pour rejoindre le serveur.",
                        },
                    )
                    return
                self._executer_js(
                    "__got_on_launch_done",
                    {"ok": False, "message": f"Connexion refusée ({err_conn})."},
                )
                return

            hote = conn_privee.get("hote_public") or self.config.get("hote_serveur") or "127.0.0.1"
            port = int(conn_privee.get("port") or profil.get("port") or 2302)
            mdp = mdp_manuel or conn_privee.get("mot_de_passe") or ""

            if hote not in ("127.0.0.1", "localhost"):
                hote_local_cfg = (self.config.get("hote_serveur") or "127.0.0.1").strip()
                cibles_locales = ["127.0.0.1"]
                if hote_local_cfg and hote_local_cfg not in ("127.0.0.1", "localhost", hote):
                    cibles_locales.append(hote_local_cfg)
                for cible_locale in cibles_locales:
                    if interroger_info_a2s(cible_locale, port + 1, timeout=0.35):
                        hote = cible_locale
                        break

            ok, msg, _ = lancer_arma3(
                arma3_exe=self.arma3_exe,
                hote=hote,
                port=port,
                mot_de_passe=mdp,
                dossiers_mods=dossiers_mods,
                file_patching=bool(profil.get("file_patching", False)),
                no_pause=bool(self.config.get("no_pause", True)),
                window=bool(self.config.get("window", False)),
                huge_pages=bool(self.config.get("huge_pages", True)),
                enable_ht=bool(self.config.get("enable_ht", True)),
                nom_profil_arma=self.config.get("nom_profil_arma", ""),
                on_statut=lambda t: self._executer_js("__got_on_launch_status", t, "ok"),
                malloc=self._malloc_effectif(),
                cpu_count=self.config.get("cpu_count", 0),
                args_perso=self.config.get("args_perso", ""),
            )
            presets_missions = None
            if ok and ids_ws:
                enregistrer_preset_mission(
                    serveur=statut.get("profil_nom") or "Serveur G.O.T",
                    mission=statut.get("mission") or "Mission",
                    ids_mods=ids_ws,
                )
                presets_missions = charger_presets_missions()

            self._executer_js(
                "__got_on_launch_done",
                {"ok": ok, "message": msg, "presets_missions": presets_missions},
            )
            if ok:
                self._appliquer_action_post_lancement()

        threading.Thread(target=_tache, daemon=True).start()
        return True

    def lancer_solo(self, ids_mods):
        with self._verrou:
            etat_act = dict(self._etat_activation)
        if not (etat_act.get("statut") == "approuve" and etat_act.get("a_jeton")):
            self._executer_js(
                "__got_on_launch_result",
                {
                    "ok": False,
                    "message": "Appareil non activé ou en attente de validation. Demande l’activation pour utiliser le launcher.",
                },
            )
            return False

        def _tache():
            with self._verrou:
                dossiers = [
                    self.mods_par_id[mid]["chemin"]
                    for mid in (ids_mods or [])
                    if mid in self.mods_par_id and self.mods_par_id[mid].get("chemin")
                ]
            ok, msg, _ = lancer_arma3(
                arma3_exe=self.arma3_exe,
                dossiers_mods=dossiers,
                solo=True,
                no_pause=bool(self.config.get("no_pause", True)),
                window=bool(self.config.get("window", False)),
                huge_pages=bool(self.config.get("huge_pages", True)),
                enable_ht=bool(self.config.get("enable_ht", True)),
                nom_profil_arma=self.config.get("nom_profil_arma", ""),
                on_statut=lambda t: self._executer_js("__got_on_launch_status", t, "ok"),
                malloc=self._malloc_effectif(),
                cpu_count=self.config.get("cpu_count", 0),
                args_perso=self.config.get("args_perso", ""),
            )
            self._executer_js("__got_on_launch_done", {"ok": ok, "message": msg})
            if ok:
                self._appliquer_action_post_lancement()

        threading.Thread(target=_tache, daemon=True).start()
        return True

    def sauvegarder_parametres(self, payload):
        if not isinstance(payload, dict):
            return {"ok": False}
        ancienne_url = self.config.get("url_statut_distant", "")
        self.config.update(payload)
        ok = sauvegarder_config_joueur(self.config)
        self.arma3_exe = self._resoudre_arma3_exe()
        if payload.get("url_statut_distant") and payload.get("url_statut_distant") != ancienne_url:
            self._demarrer_ws()
        return {"ok": ok, "config": self.config}

    def installer_mimalloc(self):
        def _tache():
            if not self.arma3_exe or not os.path.isfile(self.arma3_exe):
                self._executer_js("__got_on_mimalloc", {"ok": False, "message": "arma3_x64.exe introuvable."})
                return
            ok, nom, msg = installer_mimalloc(self.arma3_exe, forcer_telechargement=True)
            if ok and nom:
                self.config["malloc"] = nom
                sauvegarder_config_joueur(self.config)
            self._executer_js(
                "__got_on_mimalloc",
                {"ok": ok, "message": msg, "mallocs": _lister_mallocs_disponibles(self.arma3_exe)},
            )

        threading.Thread(target=_tache, daemon=True).start()
        return True

    def parcourir_arma3_exe(self):
        if self._window is None:
            return ""
        try:
            import webview
            choix = self._window.create_file_dialog(
                webview.OPEN_DIALOG,
                allow_multiple=False,
                file_types=("Exécutable Arma 3 (arma3_x64.exe)", "Tous (*.*)"),
            )
            if choix:
                return choix[0]
        except Exception:
            pass
        return ""

    def ouvrir_mod_steam(self, mod_id):
        propre = str(mod_id or "").strip().lstrip("@")
        ouvrir_mod_steam(propre)
        if propre.isdigit():
            self._demarrer_surveillant_mods([propre])
        return True

    def ouvrir_dossier_mod(self, mod_id):
        with self._verrou:
            mod = self.mods_par_id.get(str(mod_id))
        if mod and mod.get("chemin"):
            ouvrir_dossier_mod(mod["chemin"])
            return True
        return False

    def ouvrir_telechargements_steam(self):
        ouvrir_telechargements_steam()
        return True

    def ouvrir_rpt_client(self):
        ouvrir_dernier_rpt_client()
        return True

    def ouvrir_github(self):
        """Ouvre le dépôt GitHub public (code source et releases) dans le navigateur."""
        repo = (self.config.get("github_repo") or "NorXAengell42/LauncherGOT-Releases").strip()
        if not repo:
            return False
        url = repo if repo.startswith(("https://", "http://")) else f"https://github.com/{repo}"
        try:
            webbrowser.open(url)
            return True
        except Exception:
            return False

    def obtenir_changelog(self):
        """Lit le fichier CHANGELOG.md embarqué (source ou PyInstaller)."""
        chemin = _chemin_ressource_interne("CHANGELOG.md")
        if not os.path.isfile(chemin):
            return f"Version actuelle : {VERSION_LAUNCHER}\nAucun journal des modifications trouvé."
        try:
            with open(chemin, "r", encoding="utf-8", errors="replace") as f:
                return f.read()
        except OSError:
            return f"Version actuelle : {VERSION_LAUNCHER}\nImpossible de lire le journal des modifications."

    def verifier_maj_launcher(self):
        repo = (self.config.get("github_repo") or "").strip()
        if not repo:
            return {
                "ok": False,
                "disponible": False,
                "message": "Mises à jour automatiques non configurées (dépôt GitHub manquant).",
            }
        try:
            info = verifier_mise_a_jour(repo, VERSION_LAUNCHER)
            if isinstance(info, dict) and info.get("disponible"):
                self._info_maj_dispo = info
                self._executer_js(
                    "__got_on_update_available",
                    {
                        "version": info.get("version", ""),
                        "notes": info.get("notes", ""),
                        "mode_exe": bool(getattr(sys, "frozen", False)),
                    },
                )
                return {
                    "ok": True,
                    "disponible": True,
                    "version": info.get("version", ""),
                    "message": f"Nouvelle version disponible : {info.get('version')}",
                }
            return {
                "ok": True,
                "disponible": False,
                "message": f"Launcher à jour ({VERSION_LAUNCHER}).",
            }
        except Exception as exc:
            return {"ok": False, "disponible": False, "message": f"Erreur vérification MàJ : {exc}"}

    def appliquer_maj_launcher(self):
        """Télécharge la mise à jour vérifiée (SHA-256) et redémarre automatiquement (.exe)."""
        if self._maj_en_cours:
            return False
        info = self._info_maj_dispo
        if not isinstance(info, dict) or not info.get("url_exe"):
            self._executer_js(
                "__got_on_update_status",
                {"ok": False, "etape": "erreur", "message": "Aucune mise à jour prête à installer."},
            )
            return False

        self._maj_en_cours = True

        def _tache():
            def _progres(recus, total):
                pct = int(recus * 100 / total) if total > 0 else 0
                self._executer_js(
                    "__got_on_update_status",
                    {
                        "ok": True,
                        "etape": "telechargement",
                        "pct": pct,
                        "message": f"Téléchargement de la mise à jour {info.get('version', '')}… {pct} %",
                    },
                )

            ok, msg = telecharger_et_preparer_maj(info, callback_progres=_progres)
            self._maj_en_cours = False
            self._executer_js(
                "__got_on_update_status",
                {"ok": ok, "etape": "pret" if ok else "erreur", "message": msg},
            )
            if ok and getattr(sys, "frozen", False):
                time.sleep(0.6)
                self.fenetre_fermer()

        threading.Thread(target=_tache, daemon=True).start()
        return True
