# -*- coding: utf-8 -*-
"""
Gestion de la configuration locale du joueur (config_joueur.json).
Le mot de passe serveur est mémorisé uniquement localement sur le poste
et n'est jamais codé en dur dans le dépôt public.
"""

import json
import os
from urllib.parse import urlsplit, urlunsplit

DOSSIER_LAUNCHER = os.path.dirname(os.path.abspath(__file__))
CHEMIN_CONFIG_JOUEUR = os.path.join(DOSSIER_LAUNCHER, "config_joueur.json")

URL_STATUT_DISTANT_DEFAUT = (
    "https://got-arma3-statut.groupeoperationterrestre.workers.dev/api/statut"
)

CONFIG_DEFAUT = {
    "url_statut_distant": URL_STATUT_DISTANT_DEFAUT,
    "hote_serveur": "127.0.0.1",
    "chemin_arma3_exe": "",
    "mot_de_passe": "",
    "memoriser_mdp": True,
    "no_pause": True,
    "window": False,
    "huge_pages": True,
    "enable_ht": True,
    "nom_profil_arma": "",
    "apres_lancement": "garder",
    "notif_serveur_pret": True,
    "malloc": "mimalloc_v372_20261201",
    "theme": "acier",
    "cpu_count": 0,
    "args_perso": "",
    "serveur_par_defaut": "",
    "github_repo": "NorXAengell42/LauncherGOT-Releases",
    "auto_update": True,
    "dernier_preset_solo": "",
    "fenetre_x": None,
    "fenetre_y": None,
    "fenetre_largeur": 1180,
    "fenetre_hauteur": 760,
    "fenetre_maximisee": False,
}


def url_ws_depuis_url_statut(url_statut):
    """
    Convertit une URL HTTP(S) de statut (ex. https://.../api/statut)
    en URL WebSocket correspondante (ex. wss://.../api/ws).
    """
    brut = str(url_statut or "").strip()
    if not brut:
        return ""
    parties = urlsplit(brut)
    schema = parties.scheme.lower()
    if schema == "https":
        schema_ws = "wss"
    elif schema == "http":
        schema_ws = "ws"
    elif schema in ("wss", "ws"):
        schema_ws = schema
    else:
        return ""

    chemin = parties.path or ""
    chemin_sans_slash = chemin.rstrip("/")
    if chemin_sans_slash.endswith("/api/statut"):
        chemin_ws = chemin_sans_slash[: -len("/api/statut")] + "/api/ws"
    elif chemin_sans_slash.endswith("/statut"):
        chemin_ws = chemin_sans_slash[: -len("/statut")] + "/ws"
    elif chemin_sans_slash.endswith("/api/ws") or chemin_sans_slash.endswith("/ws"):
        chemin_ws = chemin_sans_slash
    else:
        chemin_ws = chemin_sans_slash + "/api/ws"

    return urlunsplit((schema_ws, parties.netloc, chemin_ws, parties.query, ""))


def charger_config_joueur():
    """Charge config_joueur.json en complétant les clés manquantes."""
    config = dict(CONFIG_DEFAUT)
    if not os.path.isfile(CHEMIN_CONFIG_JOUEUR):
        return config
    try:
        with open(CHEMIN_CONFIG_JOUEUR, "r", encoding="utf-8") as f:
            charge = json.load(f)
        if isinstance(charge, dict):
            config.update(charge)
    except Exception:
        pass
    if not (config.get("url_statut_distant") or "").strip():
        config["url_statut_distant"] = URL_STATUT_DISTANT_DEFAUT
    return config


def sauvegarder_config_joueur(config):
    """Enregistre config_joueur.json en UTF-8 sans BOM."""
    a_ecrire = dict(CONFIG_DEFAUT)
    a_ecrire.update(config)
    if not a_ecrire.get("memoriser_mdp", True):
        a_ecrire["mot_de_passe"] = ""
    try:
        with open(CHEMIN_CONFIG_JOUEUR, "w", encoding="utf-8") as f:
            json.dump(a_ecrire, f, indent=2, ensure_ascii=False)
        return True
    except OSError:
        return False
