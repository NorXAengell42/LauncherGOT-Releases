# -*- coding: utf-8 -*-
"""
Launcher G.O.T — Arma 3 (v3.1.0-web)
Interface WebView2 (pywebview) sans bordure Windows :
- Barre de titre intégrée au thème (réduire / agrandir / fermer)
- Angles biseautés (clip-path, zéro bord arrondi)
- Textures réelles Arma 3 (library_hero.jpg, a3_debrief_bg.png, a3_dlc_bg.png, a3_mods_bg.png)
- 4 thèmes sobres (Acier NATO par défaut, Sable / Acier, Olive, G.O.T Noir & Rouge)
- Auto-mise à jour silencieuse au démarrage + bannière interactive en direct
- Pont Python <-> JS via pont_ui.ApiLauncherGOT
"""

import ctypes
import os
import sys

import webview

from config_joueur import charger_config_joueur
from pont_ui import VERSION_LAUNCHER, ApiLauncherGOT

LARGEUR_DEFAUT = 1180
HAUTEUR_DEFAUT = 800
LARGEUR_MIN = 940
HAUTEUR_MIN = 600


def _chemin_ressource(chemin_relatif):
    """Résout un chemin de ressource en exécution source ou PyInstaller (--onefile)."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, chemin_relatif)


def _geometrie_initiale(cfg):
    """Restaure taille/position validées sur l'espace virtuel multi-écrans Windows."""
    try:
        largeur = max(LARGEUR_MIN, int(cfg.get("fenetre_largeur") or LARGEUR_DEFAUT))
    except (TypeError, ValueError):
        largeur = LARGEUR_DEFAUT
    try:
        hauteur = max(HAUTEUR_MIN, int(cfg.get("fenetre_hauteur") or HAUTEUR_DEFAUT))
    except (TypeError, ValueError):
        hauteur = HAUTEUR_DEFAUT

    x, y = cfg.get("fenetre_x"), cfg.get("fenetre_y")
    try:
        x = int(x) if x is not None else None
        y = int(y) if y is not None else None
    except (TypeError, ValueError):
        x, y = None, None

    if x is not None and y is not None and os.name == "nt":
        try:
            u32 = ctypes.windll.user32
            vx = u32.GetSystemMetrics(76)   # SM_XVIRTUALSCREEN
            vy = u32.GetSystemMetrics(77)   # SM_YVIRTUALSCREEN
            vw = u32.GetSystemMetrics(78)   # SM_CXVIRTUALSCREEN
            vh = u32.GetSystemMetrics(79)   # SM_CYVIRTUALSCREEN
            marge = 60
            if x + largeur < vx + marge or x > vx + vw - marge or y < vy - marge or y > vy + vh - marge:
                x, y = None, None
        except Exception:
            pass

    maximisee = bool(cfg.get("fenetre_maximisee", False))
    return largeur, hauteur, x, y, maximisee


def main():
    url_ui = _chemin_ressource(os.path.join("ui", "index.html"))
    if not os.path.isfile(url_ui):
        raise FileNotFoundError(f"Interface WebView2 introuvable : {url_ui}")

    cfg = charger_config_joueur()
    largeur, hauteur, x, y, maximisee = _geometrie_initiale(cfg)

    api = ApiLauncherGOT()
    fenetre = webview.create_window(
        title=f"Launcher G.O.T — Arma 3 ({VERSION_LAUNCHER})",
        url=url_ui,
        js_api=api,
        width=largeur,
        height=hauteur,
        x=x,
        y=y,
        maximized=maximisee,
        min_size=(LARGEUR_MIN, HAUTEUR_MIN),
        frameless=True,
        easy_drag=False,
        background_color="#0b0c0e",
        text_select=False,
    )
    api.attacher_fenetre(fenetre)
    api._fenetre_maximisee = maximisee
    fenetre.events.closing += api.sauvegarder_geometrie_fenetre
    fenetre.events.closed += api.fermer

    # Force WebView2 (Edge Chromium) sous Windows pour le support complet clip-path CSS
    chemin_icone = _chemin_ressource(os.path.join("ui", "assets", "got_logo.ico"))
    webview.start(
        gui="edgechromium",
        debug=False,
        icon=chemin_icone if os.path.isfile(chemin_icone) else None,
    )


if __name__ == "__main__":
    main()
