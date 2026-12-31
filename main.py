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

import os
import sys

import webview

from pont_ui import VERSION_LAUNCHER, ApiLauncherGOT


def _chemin_ressource(chemin_relatif):
    """Résout un chemin de ressource en exécution source ou PyInstaller (--onefile)."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, chemin_relatif)


def main():
    url_ui = _chemin_ressource(os.path.join("ui", "index.html"))
    if not os.path.isfile(url_ui):
        raise FileNotFoundError(f"Interface WebView2 introuvable : {url_ui}")

    api = ApiLauncherGOT()
    fenetre = webview.create_window(
        title=f"Launcher G.O.T — Arma 3 ({VERSION_LAUNCHER})",
        url=url_ui,
        js_api=api,
        width=1180,
        height=760,
        min_size=(940, 600),
        frameless=True,
        easy_drag=False,
        background_color="#0b0c0e",
        text_select=False,
    )
    api.attacher_fenetre(fenetre)
    fenetre.events.closed += api.fermer

    # Force WebView2 (Edge Chromium) sous Windows pour le support complet clip-path CSS
    webview.start(gui="edgechromium", debug=False)


if __name__ == "__main__":
    main()
