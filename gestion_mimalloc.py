# -*- coding: utf-8 -*-
"""
Détection, téléchargement et installation automatique de mimalloc (build Arma 3
de GoldJohnKing sur GitHub) dans <Arma 3>\\Dll\\.
"""

import json
import os
import urllib.error
import urllib.request

URL_API_LATEST_MIMALLOC = (
    "https://api.github.com/repos/GoldJohnKing/mimalloc/releases/latest"
)
NOM_FICHIER_SECOURS = "mimalloc_v372_20261201.dll"
URL_SECOURS_MIMALLOC = (
    "https://github.com/GoldJohnKing/mimalloc/releases/download/"
    "Arma-3-v3.7.2-20261201/mimalloc_v372_20261201.dll"
)
NOM_MALLOC_SECOURS = os.path.splitext(NOM_FICHIER_SECOURS)[0]
TAILLE_MIN_DLL_OCTETS = 100 * 1024
USER_AGENT_MIMALLOC = "LauncherGOT-Arma3"


def dossier_dll_arma3(arma3_exe):
    """Retourne le chemin <Arma 3>\\Dll à partir du chemin d'arma3_x64.exe."""
    if not arma3_exe:
        return ""
    dossier_jeu = os.path.dirname(os.path.abspath(arma3_exe))
    return os.path.join(dossier_jeu, "Dll")


def lister_mimalloc_locaux(arma3_exe):
    """Retourne la liste triée (plus récent en premier) des DLL mimalloc présentes."""
    dossier = dossier_dll_arma3(arma3_exe)
    if not dossier or not os.path.isdir(dossier):
        return []
    trouves = []
    try:
        for entree in os.listdir(dossier):
            nom_bas = entree.lower()
            if nom_bas.startswith("mimalloc") and nom_bas.endswith(".dll"):
                chemin = os.path.join(dossier, entree)
                if os.path.isfile(chemin):
                    trouves.append(chemin)
    except OSError:
        return []
    trouves.sort(key=lambda p: os.path.getmtime(p), reverse=True)
    return trouves


def nom_malloc_mimalloc_local(arma3_exe):
    """Retourne le nom (sans .dll) de la DLL mimalloc la plus récente, ou ''."""
    locaux = lister_mimalloc_locaux(arma3_exe)
    if not locaux:
        return ""
    return os.path.splitext(os.path.basename(locaux[0]))[0]


def _recuperer_info_derniere_release(timeout=10.0):
    """Interroge l'API GitHub pour trouver la dernière DLL mimalloc Arma 3."""
    req = urllib.request.Request(
        URL_API_LATEST_MIMALLOC,
        headers={
            "User-Agent": USER_AGENT_MIMALLOC,
            "Accept": "application/vnd.github+json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as rep:
            donnees = json.loads(rep.read().decode("utf-8", errors="replace"))
        tag = str(donnees.get("tag_name") or "").strip()
        for asset in donnees.get("assets") or []:
            nom = str(asset.get("name") or "").strip()
            url = str(asset.get("browser_download_url") or "").strip()
            if (
                nom.lower().startswith("mimalloc")
                and nom.lower().endswith(".dll")
                and url.startswith("https://")
            ):
                return nom, url, tag
    except Exception:
        pass
    return NOM_FICHIER_SECOURS, URL_SECOURS_MIMALLOC, "Arma-3-v3.7.2-20261201"


def _est_dll_valide(chemin):
    """Vérifie qu'un fichier téléchargé a une taille cohérente et un en-tête PE (MZ)."""
    try:
        if os.path.getsize(chemin) < TAILLE_MIN_DLL_OCTETS:
            return False
        with open(chemin, "rb") as f:
            entete = f.read(2)
        return entete == b"MZ"
    except OSError:
        return False


def installer_mimalloc(arma3_exe, on_statut=None, forcer_telechargement=False, timeout=25.0):
    """
    Vérifie et installe la dernière DLL mimalloc dans <Arma 3>\\Dll\\.
    Retourne (succes: bool, nom_malloc: str, message: str).
    """
    dossier = dossier_dll_arma3(arma3_exe)
    if not dossier or not os.path.isdir(os.path.dirname(dossier)):
        return False, "", "Dossier d'installation Arma 3 introuvable."

    local_existant = nom_malloc_mimalloc_local(arma3_exe)
    if local_existant and not forcer_telechargement:
        return True, local_existant, f"mimalloc déjà installé ({local_existant})."

    try:
        os.makedirs(dossier, exist_ok=True)
    except OSError as exc:
        return False, local_existant, f"Impossible de créer le dossier Dll : {exc}"

    if on_statut:
        on_statut("Recherche de la dernière version de mimalloc…")

    nom_fichier, url_dl, tag = _recuperer_info_derniere_release(timeout=10.0)
    nom_malloc = os.path.splitext(nom_fichier)[0]
    destination = os.path.join(dossier, nom_fichier)

    if os.path.isfile(destination) and _est_dll_valide(destination) and not forcer_telechargement:
        return True, nom_malloc, f"mimalloc déjà à jour ({nom_malloc})."

    if on_statut:
        on_statut(f"Téléchargement de {nom_fichier}…")

    chemin_tmp = destination + ".tmp"
    req = urllib.request.Request(
        url_dl,
        headers={"User-Agent": USER_AGENT_MIMALLOC},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as rep:
            contenu = rep.read()
        with open(chemin_tmp, "wb") as f:
            f.write(contenu)

        if not _est_dll_valide(chemin_tmp):
            try:
                os.remove(chemin_tmp)
            except OSError:
                pass
            return (
                False,
                local_existant,
                "Le fichier mimalloc téléchargé est invalide ou corrompu.",
            )

        os.replace(chemin_tmp, destination)
        return (
            True,
            nom_malloc,
            f"mimalloc installé avec succès ({nom_malloc}, {tag}).",
        )
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        try:
            if os.path.isfile(chemin_tmp):
                os.remove(chemin_tmp)
        except OSError:
            pass
        if local_existant:
            return (
                False,
                local_existant,
                f"Échec de mise à jour mimalloc ({exc}). Version locale conservée : {local_existant}.",
            )
        return False, "", f"Échec du téléchargement mimalloc : {exc}"
