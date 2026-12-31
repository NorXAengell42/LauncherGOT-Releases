# -*- coding: utf-8 -*-
"""
Gestion des presets locaux de mods par mission (presets_mods.json)
et inventaire des mods Steam Workshop Arma 3 installés sur le poste
pour permettre le lancement en mode solo / éditeur.
"""

from datetime import datetime
import json
import os
import re

import detection_steam

DOSSIER_LAUNCHER = os.path.dirname(os.path.abspath(__file__))
CHEMIN_PRESETS_MODS = os.path.join(DOSSIER_LAUNCHER, "presets_mods.json")
CHEMIN_PRESETS_MISSIONS = os.path.join(DOSSIER_LAUNCHER, "presets_missions.json")
URL_WORKSHOP_BASE = "https://steamcommunity.com/sharedfiles/filedetails/?id="
_MOTIF_CHAMP_CPP = re.compile(r'^\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*=\s*"([^"]*)"\s*;', re.MULTILINE)

# Presets G.O.T par défaut (initialisés uniquement si presets_mods.json est absent)
_IDS_NOYAU_COMMUN_ZEUS = [
    "450814997",   # CBA_A3
    "463939057",   # ace
    "3791745181",  # TFAR (Standalone)
    "333310405",   # Enhanced Movement
    "2034363662",  # Enhanced Movement Rework
    "2043707566",  # Limited Gun Movement
    "2198339170",
    "3862054196",
    "2372036642",
    "2791403093",
    "3801718055",  # TLB - Interactions
    "2993442344",
    "2800081814",
    "1638341685",
    "2480263219",
    "2467589125",
    "2467590475",
    "3407948300",
    "2122147403",
    "2021778690",
    "3844340520",
    "3834285439",
    "3510959070",
    "1858075458",
    "1808238502",
    "1858070328",
    "1862208264",
    "3812620045",  # HBQ Advanced Driving AI
    "3496308284",  # AI Helicopter Decelerate No Climbing
    "642912021",   # ZEC - Zeus and Eden Templates / Building Compositions
    "1251859358",  # ZEI - Zeus and Eden Interiors
    "1779063631",  # Zeus Enhanced
    "3660920964",  # Zeus Enhanced Targeting (ZET)
    "3857522587",  # XENO Ruche
]
_IDS_PACK_GM_EDEN = [
    "623475643",   # 3den Enhanced
    "3687041036",  # SplinePlacer
]
PRESETS_DEFAUT_GOT = {
    "Noyau G.O.T (Zeus inclus)": list(_IDS_NOYAU_COMMUN_ZEUS),
    "Pack GM / Édition (Eden)": list(_IDS_PACK_GM_EDEN),
    "Noyau G.O.T + Pack GM (Eden)": list(_IDS_NOYAU_COMMUN_ZEUS) + list(_IDS_PACK_GM_EDEN),
}


def formater_taille_octets(octets):
    """Formate une taille en octets en chaîne lisible (Mo / Go / Ko)."""
    try:
        valeur = int(octets or 0)
    except (TypeError, ValueError):
        return "Inconnue"
    if valeur <= 0:
        return "Inconnue"
    if valeur >= 1024 ** 3:
        return f"{valeur / (1024 ** 3):.2f} Go"
    if valeur >= 1024 ** 2:
        return f"{valeur / (1024 ** 2):.1f} Mo"
    if valeur >= 1024:
        return f"{valeur / 1024:.0f} Ko"
    return f"{valeur} o"


def formater_date_maj(timestamp):
    """Formate un timestamp Unix en date/heure locale lisible."""
    try:
        ts = int(timestamp or 0)
    except (TypeError, ValueError):
        return ""
    if ts <= 0:
        return ""
    try:
        return datetime.fromtimestamp(ts).strftime("%d/%m/%Y à %H:%M")
    except (OSError, OverflowError, ValueError):
        return ""


def _compter_pbo_mod(dossier_mod):
    """Compte les fichiers .pbo présents dans addons/ ou à la racine d'un mod."""
    if not dossier_mod or not os.path.isdir(dossier_mod):
        return 0
    for sous in ("addons", "Addons", ""):
        cible = os.path.join(dossier_mod, sous) if sous else dossier_mod
        if not os.path.isdir(cible):
            continue
        try:
            nb = sum(1 for nom in os.listdir(cible) if nom.lower().endswith(".pbo"))
            if nb > 0:
                return nb
        except OSError:
            continue
    return 0


def _lire_champs_cpp_mod(dossier_mod):
    """Lit les champs texte simples (name, author, overview, tooltip, version) depuis mod.cpp/meta.cpp."""
    champs = {}
    for nom_fichier in ("mod.cpp", "meta.cpp"):
        chemin = os.path.join(dossier_mod, nom_fichier)
        if not os.path.isfile(chemin):
            continue
        try:
            with open(chemin, "r", encoding="utf-8", errors="replace") as f:
                contenu = f.read(16384)
            for cle, val in _MOTIF_CHAMP_CPP.findall(contenu):
                cle_bas = cle.lower()
                val_propre = val.strip()
                if val_propre and cle_bas not in champs:
                    champs[cle_bas] = val_propre
        except OSError:
            continue
    return champs


def lire_details_mod(dossier_mod, mod_id="", taille=0, timeupdated=0):
    """
    Retourne les métadonnées détaillées d'un mod pour le panneau d'inspection :
    nom, id, auteur, description, nb_pbo, taille_formatee, maj_le, url_steam, chemin.
    """
    mod_id_str = str(mod_id or "").strip()
    champs = _lire_champs_cpp_mod(dossier_mod) if dossier_mod and os.path.isdir(dossier_mod) else {}
    nom = champs.get("name") or (f"Mod {mod_id_str}" if mod_id_str else os.path.basename(dossier_mod or ""))
    auteur = champs.get("author") or champs.get("actionname") or "Inconnu"
    description = (
        champs.get("overview")
        or champs.get("description")
        or champs.get("tooltipowned")
        or champs.get("tooltip")
        or "Aucune description renseignée dans mod.cpp."
    )
    description = description.replace("\\n", "\n").strip()
    url_steam = f"{URL_WORKSHOP_BASE}{mod_id_str}" if mod_id_str.isdigit() else ""
    return {
        "id": mod_id_str,
        "nom": nom,
        "auteur": auteur,
        "description": description,
        "nb_pbo": _compter_pbo_mod(dossier_mod),
        "taille_formatee": formater_taille_octets(taille),
        "maj_le": formater_date_maj(timeupdated),
        "url_steam": url_steam,
        "chemin": dossier_mod or "",
    }


def _normaliser_ids_mods(ids_mods):
    """Nettoie et déduplique une séquence d'identifiants Workshop."""
    if not isinstance(ids_mods, (list, tuple, set)):
        return []
    propres = []
    vus = set()
    for element in ids_mods:
        identifiant = str(element or "").strip()
        if identifiant and identifiant not in vus:
            vus.add(identifiant)
            propres.append(identifiant)
    return propres


def charger_presets(chemin=CHEMIN_PRESETS_MODS):
    """
    Charge presets_mods.json et retourne un dictionnaire {nom_preset: [mod_id, ...]}.
    Initialise avec les presets G.O.T par défaut si le fichier est absent ou vide.
    """
    if not chemin or not os.path.isfile(chemin):
        return {k: list(v) for k, v in PRESETS_DEFAUT_GOT.items()}
    try:
        with open(chemin, "r", encoding="utf-8") as f:
            brut = json.load(f)
    except Exception:
        return {k: list(v) for k, v in PRESETS_DEFAUT_GOT.items()}

    if not isinstance(brut, dict) or not brut:
        return {k: list(v) for k, v in PRESETS_DEFAUT_GOT.items()}

    presets = {}
    for nom, ids in brut.items():
        nom_propre = str(nom or "").strip()
        if not nom_propre:
            continue
        presets[nom_propre] = _normaliser_ids_mods(ids)
    return presets


def sauvegarder_presets(presets, chemin=CHEMIN_PRESETS_MODS):
    """Enregistre les presets dans presets_mods.json en UTF-8 sans BOM."""
    if not isinstance(presets, dict):
        return False

    a_ecrire = {}
    for nom, ids in presets.items():
        nom_propre = str(nom or "").strip()
        if not nom_propre:
            continue
        a_ecrire[nom_propre] = _normaliser_ids_mods(ids)

    try:
        dossier = os.path.dirname(os.path.abspath(chemin))
        if dossier:
            os.makedirs(dossier, exist_ok=True)
        with open(chemin, "w", encoding="utf-8") as f:
            json.dump(a_ecrire, f, indent=2, ensure_ascii=False)
        return True
    except OSError:
        return False


def definir_preset(nom, ids_mods, chemin=CHEMIN_PRESETS_MODS):
    """Crée ou met à jour un preset nommé et sauvegarde presets_mods.json."""
    nom_propre = str(nom or "").strip()
    if not nom_propre:
        return False
    presets = charger_presets(chemin=chemin)
    presets[nom_propre] = _normaliser_ids_mods(ids_mods)
    return sauvegarder_presets(presets, chemin=chemin)


def supprimer_preset(nom, chemin=CHEMIN_PRESETS_MODS):
    """Supprime un preset existant par son nom. Retourne True s'il existait."""
    nom_propre = str(nom or "").strip()
    if not nom_propre:
        return False
    presets = charger_presets(chemin=chemin)
    if nom_propre not in presets:
        return False
    del presets[nom_propre]
    return sauvegarder_presets(presets, chemin=chemin)


def charger_presets_missions(chemin=CHEMIN_PRESETS_MISSIONS):
    """
    Charge presets_missions.json (presets enregistrés automatiquement lors
    des connexions serveur) : liste ordonnée du plus récent au plus ancien.
    Chaque entrée : {"nom", "date", "serveur", "mission", "mods": [id, ...]}.
    """
    if not chemin or not os.path.isfile(chemin):
        return []
    try:
        with open(chemin, "r", encoding="utf-8") as f:
            brut = json.load(f)
    except Exception:
        return []
    if not isinstance(brut, list):
        return []

    entrees = []
    for elem in brut:
        if not isinstance(elem, dict):
            continue
        nom = str(elem.get("nom") or "").strip()
        if not nom:
            continue
        entrees.append(
            {
                "nom": nom,
                "date": str(elem.get("date") or "").strip(),
                "serveur": str(elem.get("serveur") or "").strip(),
                "mission": str(elem.get("mission") or "").strip(),
                "mods": _normaliser_ids_mods(elem.get("mods") or []),
            }
        )
    return entrees


def sauvegarder_presets_missions(entrees, chemin=CHEMIN_PRESETS_MISSIONS):
    """Enregistre la liste des presets de missions en UTF-8 sans BOM."""
    if not isinstance(entrees, list):
        return False
    try:
        dossier = os.path.dirname(os.path.abspath(chemin))
        if dossier:
            os.makedirs(dossier, exist_ok=True)
        with open(chemin, "w", encoding="utf-8") as f:
            json.dump(entrees, f, indent=2, ensure_ascii=False)
        return True
    except OSError:
        return False


def enregistrer_preset_mission(
    serveur, mission, ids_mods, date_str=None, limite=50, chemin=CHEMIN_PRESETS_MISSIONS
):
    """
    Ajoute (ou met à jour en tête si identique le même jour) un preset de mission
    enregistré automatiquement lors de la connexion à un serveur.
    """
    ids_propres = _normaliser_ids_mods(ids_mods)
    if not ids_propres:
        return False
    date_jour = date_str or datetime.now().strftime("%Y-%m-%d")
    serveur_propre = str(serveur or "Serveur G.O.T").strip()
    mission_propre = str(mission or "Mission sans nom").strip()
    nom = f"{date_jour} — {serveur_propre} — {mission_propre}"

    entrees = charger_presets_missions(chemin=chemin)
    nouvelle = {
        "nom": nom,
        "date": date_jour,
        "serveur": serveur_propre,
        "mission": mission_propre,
        "mods": ids_propres,
    }
    # Éviter les doublons exacts le même jour pour la même mission
    entrees = [e for e in entrees if e.get("nom") != nom]
    entrees.insert(0, nouvelle)
    if limite and len(entrees) > int(limite):
        entrees = entrees[: int(limite)]
    return sauvegarder_presets_missions(entrees, chemin=chemin)


def supprimer_preset_mission(nom, chemin=CHEMIN_PRESETS_MISSIONS):
    """Supprime un preset de mission par son nom."""
    nom_propre = str(nom or "").strip()
    if not nom_propre:
        return False
    entrees = charger_presets_missions(chemin=chemin)
    restants = [e for e in entrees if e.get("nom") != nom_propre]
    if len(restants) == len(entrees):
        return False
    return sauvegarder_presets_missions(restants, chemin=chemin)


def _est_dossier_mod_valide(dossier_mod):
    """Vérifie qu'un dossier Workshop contient réellement un mod Arma 3 (mod.cpp/meta.cpp ou .pbo)."""
    if not dossier_mod or not os.path.isdir(dossier_mod):
        return False
    for nom_meta in ("mod.cpp", "meta.cpp"):
        if os.path.isfile(os.path.join(dossier_mod, nom_meta)):
            return True
    return _compter_pbo_mod(dossier_mod) > 0


def lister_mods_workshop_locaux(dossier_workshop, chemin_acf=None):
    """
    Liste tous les mods Workshop Arma 3 installés localement dans dossier_workshop,
    enrichis avec leur nom (meta.cpp / mod.cpp) et leur taille issue de l'ACF.
    Retourne une liste triée par nom : [{"id", "nom", "chemin", "taille"}, ...].
    """
    if not dossier_workshop or not os.path.isdir(dossier_workshop):
        return []

    lire_acf = getattr(detection_steam, "lire_etat_acf_workshop", None) or getattr(
        detection_steam, "lire_acf_workshop", None
    )
    lire_nom = getattr(detection_steam, "lire_nom_mod", None) or getattr(
        detection_steam, "lire_nom_mod_dossier", None
    )

    etat_acf = {}
    if lire_acf is not None and chemin_acf and os.path.isfile(chemin_acf):
        try:
            etat_acf = lire_acf(chemin_acf) or {}
        except Exception:
            etat_acf = {}

    mods = []
    try:
        entrees = os.listdir(dossier_workshop)
    except OSError:
        return []

    for entree in entrees:
        if not entree.isdigit():
            continue
        chemin_mod = os.path.normpath(os.path.join(dossier_workshop, entree))
        if not os.path.isdir(chemin_mod):
            continue
        if not _est_dossier_mod_valide(chemin_mod):
            continue

        nom_defaut = f"Mod {entree}"
        if lire_nom is not None:
            try:
                nom = lire_nom(chemin_mod, repli=nom_defaut) or nom_defaut
            except TypeError:
                nom = lire_nom(chemin_mod) or nom_defaut
            except Exception:
                nom = nom_defaut
        else:
            nom = nom_defaut

        info_acf = etat_acf.get(str(entree), {}) if isinstance(etat_acf, dict) else {}
        try:
            taille = int(info_acf.get("size", 0) or 0)
        except (TypeError, ValueError):
            taille = 0
        try:
            timeupdated = int(info_acf.get("timeupdated", 0) or 0)
        except (TypeError, ValueError):
            timeupdated = 0

        mods.append(
            {
                "id": str(entree),
                "nom": str(nom),
                "chemin": chemin_mod,
                "taille": taille,
                "timeupdated": timeupdated,
            }
        )

    mods.sort(key=lambda m: (m["nom"].casefold(), m["id"]))
    return mods
