# -*- coding: utf-8 -*-
"""
Vérification intelligente des mises à jour Steam Workshop sans spam :
interroge l'API publique batch ISteamRemoteStorage/GetPublishedFileDetails/v1/
avec cache local et cooldown par mod.
"""

import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

DOSSIER_LAUNCHER = os.path.dirname(os.path.abspath(__file__))
CHEMIN_CACHE_MAJ = os.path.join(DOSSIER_LAUNCHER, "maj_workshop_cache.json")
URL_API_STEAM_DETAILS = (
    "https://api.steampowered.com/ISteamRemoteStorage/GetPublishedFileDetails/v1/"
)

COOLDOWN_VERIF_SECONDES = 30 * 60
TAILLE_LOT_MAX = 100
_VERROU_CACHE = threading.RLock()


def _lire_cache():
    if not os.path.isfile(CHEMIN_CACHE_MAJ):
        return {}
    try:
        with open(CHEMIN_CACHE_MAJ, "r", encoding="utf-8") as f:
            donnees = json.load(f)
        return donnees if isinstance(donnees, dict) else {}
    except Exception:
        return {}


def _ecrire_cache(cache):
    try:
        tmp = CHEMIN_CACHE_MAJ + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cache, f, indent=2, ensure_ascii=False)
        os.replace(tmp, CHEMIN_CACHE_MAJ)
        return True
    except OSError:
        return False


def lire_etat_maj_en_cache(mod_id, timeupdated_local=0):
    """
    Retourne l'état en cache pour un mod sans aucun appel réseau :
    {"statut": "a_jour"|"maj_dispo"|"inconnu", "steam_timeupdated": int, "verifie_le": float}.
    """
    mod_id_str = str(mod_id or "").strip()
    if not mod_id_str.isdigit():
        return {"statut": "inconnu", "steam_timeupdated": 0, "verifie_le": 0.0}

    with _VERROU_CACHE:
        entree = _lire_cache().get(mod_id_str)
    if not isinstance(entree, dict):
        return {"statut": "inconnu", "steam_timeupdated": 0, "verifie_le": 0.0}

    try:
        ts_steam = int(entree.get("steam_timeupdated") or 0)
    except (TypeError, ValueError):
        ts_steam = 0
    try:
        verifie_le = float(entree.get("verifie_le") or 0.0)
    except (TypeError, ValueError):
        verifie_le = 0.0

    statut = _calculer_statut(timeupdated_local, ts_steam)
    return {
        "statut": statut,
        "steam_timeupdated": ts_steam,
        "verifie_le": verifie_le,
    }


def _calculer_statut(ts_local, ts_steam):
    try:
        local = int(ts_local or 0)
    except (TypeError, ValueError):
        local = 0
    try:
        steam = int(ts_steam or 0)
    except (TypeError, ValueError):
        steam = 0
    if steam <= 0:
        return "inconnu"
    if local <= 0:
        return "inconnu"
    if steam > local:
        return "maj_dispo"
    return "a_jour"


def _interroger_lot_steam(ids_lot, timeout=12):
    """Interroge un lot d'IDs Workshop en une seule requête POST batch."""
    charge = {"itemcount": str(len(ids_lot))}
    for index, mod_id in enumerate(ids_lot):
        charge[f"publishedfileids[{index}]"] = mod_id

    corps = urllib.parse.urlencode(charge).encode("utf-8")
    requete = urllib.request.Request(
        URL_API_STEAM_DETAILS,
        data=corps,
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "User-Agent": "LauncherGOT/2.3",
        },
        method="POST",
    )
    with urllib.request.urlopen(requete, timeout=timeout) as reponse:
        donnees = json.loads(reponse.read().decode("utf-8", errors="replace"))

    details = (donnees.get("response") or {}).get("publishedfiledetails") or []
    timestamps = {}
    for item in details:
        if not isinstance(item, dict):
            continue
        pid = str(item.get("publishedfileid") or "").strip()
        if not pid.isdigit():
            continue
        if int(item.get("result") or 0) != 1:
            timestamps[pid] = 0
            continue
        try:
            timestamps[pid] = int(item.get("time_updated") or 0)
        except (TypeError, ValueError):
            timestamps[pid] = 0
    return timestamps


def verifier_maj_mods(mods_map, forcer=False, cooldown=COOLDOWN_VERIF_SECONDES, timeout=12):
    """
    Vérifie les mises à jour pour {mod_id: timeupdated_local}.
    Respecte un cooldown par mod (sauf si forcer=True) pour éviter le spam.
    Effectue au maximum ceil(N / 100) requêtes HTTP batch.

    Retourne {mod_id: {"statut", "steam_timeupdated", "verifie_le"}}.
    """
    maintenant = time.time()
    a_interroger = []
    resultats = {}

    with _VERROU_CACHE:
        cache = _lire_cache()

    for mod_id_brut, ts_local in (mods_map or {}).items():
        mod_id = str(mod_id_brut or "").strip()
        if not mod_id.isdigit():
            continue
        entree = cache.get(mod_id) if isinstance(cache.get(mod_id), dict) else {}
        try:
            verifie_le = float(entree.get("verifie_le") or 0.0)
        except (TypeError, ValueError):
            verifie_le = 0.0
        try:
            ts_steam_cache = int(entree.get("steam_timeupdated") or 0)
        except (TypeError, ValueError):
            ts_steam_cache = 0

        if not forcer and verifie_le > 0 and (maintenant - verifie_le) < float(cooldown):
            resultats[mod_id] = {
                "statut": _calculer_statut(ts_local, ts_steam_cache),
                "steam_timeupdated": ts_steam_cache,
                "verifie_le": verifie_le,
            }
        else:
            a_interroger.append(mod_id)

    for debut in range(0, len(a_interroger), TAILLE_LOT_MAX):
        lot = a_interroger[debut : debut + TAILLE_LOT_MAX]
        try:
            ts_lot = _interroger_lot_steam(lot, timeout=timeout)
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError, ValueError):
            for mod_id in lot:
                entree = cache.get(mod_id) if isinstance(cache.get(mod_id), dict) else {}
                ts_cache = int(entree.get("steam_timeupdated") or 0)
                resultats[mod_id] = {
                    "statut": _calculer_statut(mods_map.get(mod_id, 0), ts_cache),
                    "steam_timeupdated": ts_cache,
                    "verifie_le": float(entree.get("verifie_le") or 0.0),
                }
            continue

        horodatage = time.time()
        for mod_id in lot:
            ts_steam = int(ts_lot.get(mod_id, 0) or 0)
            cache[mod_id] = {
                "steam_timeupdated": ts_steam,
                "verifie_le": horodatage,
            }
            resultats[mod_id] = {
                "statut": _calculer_statut(mods_map.get(mod_id, 0), ts_steam),
                "steam_timeupdated": ts_steam,
                "verifie_le": horodatage,
            }

    if a_interroger:
        with _VERROU_CACHE:
            _ecrire_cache(cache)

    return resultats
