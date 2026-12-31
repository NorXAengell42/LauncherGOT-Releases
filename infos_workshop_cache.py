# -*- coding: utf-8 -*-
"""
Cache local des métadonnées Steam Workshop (nom, taille, aperçu, résumé court)
via l'API officielle batch ISteamRemoteStorage/GetPublishedFileDetails/v1/.
"""

import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

DOSSIER_LAUNCHER = os.path.dirname(os.path.abspath(__file__))
CHEMIN_CACHE_INFOS = os.path.join(DOSSIER_LAUNCHER, "infos_workshop_cache.json")
URL_API_STEAM_DETAILS = (
    "https://api.steampowered.com/ISteamRemoteStorage/GetPublishedFileDetails/v1/"
)
TTL_INFOS_SECONDES = 7 * 24 * 3600
TAILLE_LOT_MAX = 100

_VERROU_CACHE = threading.RLock()
_MOTIF_BBCODE = re.compile(r"\[/?[a-z0-9*]+(?:=[^\]]*)?\]", re.IGNORECASE)
_MOTIF_URL = re.compile(r"https?://\S+", re.IGNORECASE)


def formater_taille_octets(octets):
    """Formate un nombre d'octets en chaîne lisible en français."""
    try:
        n = int(octets or 0)
    except (TypeError, ValueError):
        return ""
    if n <= 0:
        return ""
    if n >= 1024 ** 3:
        val = n / (1024 ** 3)
        return f"{val:.2f}".replace(".", ",") + " Go"
    if n >= 1024 ** 2:
        val = n / (1024 ** 2)
        return (f"{val:.0f}" if val >= 100 else f"{val:.1f}".replace(".", ",")) + " Mo"
    if n >= 1024:
        return f"{round(n / 1024)} Ko"
    return f"{n} o"


def _nettoyer_description_courte(texte, max_len=130):
    """Retire le BBCode et condense la description pour affichage en une ligne."""
    if not texte:
        return ""
    propre = _MOTIF_BBCODE.sub(" ", str(texte))
    propre = _MOTIF_URL.sub("", propre)
    propre = " ".join(propre.split()).strip(" -–—·:;")
    if len(propre) <= max_len:
        return propre
    coupe = propre[:max_len].rsplit(" ", 1)[0].strip()
    return (coupe or propre[:max_len]) + "…"


def _lire_cache():
    if not os.path.isfile(CHEMIN_CACHE_INFOS):
        return {}
    try:
        with open(CHEMIN_CACHE_INFOS, "r", encoding="utf-8") as f:
            donnees = json.load(f)
        return donnees if isinstance(donnees, dict) else {}
    except Exception:
        return {}


def _ecrire_cache(cache):
    try:
        tmp = CHEMIN_CACHE_INFOS + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cache, f, indent=2, ensure_ascii=False)
        os.replace(tmp, CHEMIN_CACHE_INFOS)
        return True
    except OSError:
        return False


def _interroger_lot_details(ids_lot, timeout=10):
    charge = {"itemcount": str(len(ids_lot))}
    for index, mod_id in enumerate(ids_lot):
        charge[f"publishedfileids[{index}]"] = mod_id
    corps = urllib.parse.urlencode(charge).encode("utf-8")
    req = urllib.request.Request(
        URL_API_STEAM_DETAILS,
        data=corps,
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "User-Agent": "LauncherGOT/3.2",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        donnees = json.loads(resp.read().decode("utf-8", errors="replace"))

    items = (donnees.get("response") or {}).get("publishedfiledetails") or []
    resultats = {}
    maintenant = time.time()
    for item in items:
        if not isinstance(item, dict):
            continue
        pid = str(item.get("publishedfileid") or "").strip()
        if not pid.isdigit() or int(item.get("result") or 0) != 1:
            continue
        try:
            taille = int(item.get("file_size") or 0)
        except (TypeError, ValueError):
            taille = 0
        try:
            ts_maj = int(item.get("time_updated") or 0)
        except (TypeError, ValueError):
            ts_maj = 0
        image_url = str(item.get("preview_url") or "").strip()
        if image_url and not image_url.startswith(("https://", "http://")):
            image_url = ""
        resultats[pid] = {
            "nom": str(item.get("title") or "").strip(),
            "taille": taille,
            "taille_texte": formater_taille_octets(taille),
            "image_url": image_url,
            "description_courte": _nettoyer_description_courte(item.get("description") or ""),
            "time_updated": ts_maj,
            "maj_cache": maintenant,
        }
    return resultats


def lire_infos_cache_mods(ids_mods):
    """Lit immédiatement les métadonnées disponibles en cache (zéro réseau)."""
    with _VERROU_CACHE:
        cache = _lire_cache()
    sortie = {}
    for mid in ids_mods or []:
        cle = str(mid or "").strip()
        if cle.isdigit() and isinstance(cache.get(cle), dict):
            sortie[cle] = dict(cache[cle])
    return sortie


def recuperer_infos_batch_mods(ids_mods, forcer=False, ttl=TTL_INFOS_SECONDES, timeout=10):
    """
    Récupère et met en cache les infos Steam Workshop (nom, taille, image, résumé court)
    en une seule requête batch pour les IDs absents ou expirés.
    """
    propres = []
    vus = set()
    for mid in ids_mods or []:
        cle = str(mid or "").strip()
        if cle.isdigit() and cle not in vus:
            vus.add(cle)
            propres.append(cle)
    if not propres:
        return {}

    maintenant = time.time()
    with _VERROU_CACHE:
        cache = _lire_cache()

    a_chercher = []
    for cle in propres:
        entree = cache.get(cle)
        if not forcer and isinstance(entree, dict) and entree.get("nom"):
            try:
                maj_cache = float(entree.get("maj_cache") or 0.0)
            except (TypeError, ValueError):
                maj_cache = 0.0
            if maj_cache > 0 and (maintenant - maj_cache) < float(ttl):
                continue
        a_chercher.append(cle)

    if a_chercher:
        modifie = False
        for debut in range(0, len(a_chercher), TAILLE_LOT_MAX):
            lot = a_chercher[debut : debut + TAILLE_LOT_MAX]
            try:
                infos_lot = _interroger_lot_details(lot, timeout=timeout)
            except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError, ValueError):
                continue
            for pid, data in infos_lot.items():
                cache[pid] = data
                modifie = True
        if modifie:
            with _VERROU_CACHE:
                _ecrire_cache(cache)

    return {cle: dict(cache[cle]) for cle in propres if isinstance(cache.get(cle), dict)}
