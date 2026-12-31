# -*- coding: utf-8 -*-
"""
Détection automatique de Steam, des bibliothèques Steam, d'Arma 3
et de l'état des mods Steam Workshop (via appworkshop_107410.acf).
Aucune dépendance externe : uniquement la bibliothèque standard Python.
"""

import ctypes
import os
import re
import urllib.parse
import winreg

APP_ID_ARMA3 = "107410"
MOTIF_PAIRE_VDF = re.compile(r'"((?:\\.|[^"\\])*)"\s*"((?:\\.|[^"\\])*)"')
MOTIF_CLE_VDF = re.compile(r'"((?:\\.|[^"\\])*)"')
MOTIF_NOM_META = re.compile(r'name\s*=\s*"([^"]+)"', re.IGNORECASE)


def _desechapper_vdf(valeur):
    """Déséchappe une chaîne VDF (ex: double antislash -> antislash simple)."""
    return valeur.replace(r"\\", "\\").replace(r'\"', '"')


def trouver_chemin_steam():
    """Retourne le chemin d'installation de Steam via le registre Windows, ou None."""
    cibles = [
        (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam", "InstallPath"),
    ]
    for ruche, cle, nom_valeur in cibles:
        try:
            with winreg.OpenKey(ruche, cle) as handle:
                valeur, _ = winreg.QueryValueEx(handle, nom_valeur)
                if valeur and os.path.isdir(valeur):
                    return os.path.normpath(valeur)
        except OSError:
            continue
    return None


def trouver_exe_steam(chemin_steam=None):
    """Retourne le chemin complet vers steam.exe, ou None."""
    base = chemin_steam or trouver_chemin_steam()
    if not base:
        return None
    exe = os.path.join(base, "steam.exe")
    return exe if os.path.isfile(exe) else None


def parser_vdf(chemin_fichier):
    """Parse un fichier VDF/ACF Valve en dictionnaires Python imbriqués."""
    if not chemin_fichier or not os.path.isfile(chemin_fichier):
        return {}
    try:
        with open(chemin_fichier, "r", encoding="utf-8", errors="replace") as f:
            lignes = f.readlines()
    except OSError:
        return {}

    racine = {}
    pile = [racine]
    cle_en_attente = None

    for ligne_brute in lignes:
        ligne = ligne_brute.strip()
        if not ligne or ligne.startswith("//"):
            continue
        if ligne == "{":
            if cle_en_attente is not None:
                enfant = {}
                pile[-1][cle_en_attente] = enfant
                pile.append(enfant)
                cle_en_attente = None
            continue
        if ligne == "}":
            if len(pile) > 1:
                pile.pop()
            cle_en_attente = None
            continue

        paire = MOTIF_PAIRE_VDF.match(ligne)
        if paire:
            cle = _desechapper_vdf(paire.group(1))
            val = _desechapper_vdf(paire.group(2))
            pile[-1][cle] = val
            cle_en_attente = None
            continue

        cle_seule = MOTIF_CLE_VDF.match(ligne)
        if cle_seule:
            cle_en_attente = _desechapper_vdf(cle_seule.group(1))

    return racine


def trouver_bibliotheques_steam(chemin_steam=None):
    """Retourne la liste ordonnée des dossiers bibliothèques Steam existants."""
    base = chemin_steam or trouver_chemin_steam()
    if not base:
        return []

    bibliotheques = [os.path.normpath(base)]
    vus = {os.path.normcase(bibliotheques[0])}
    fichier_vdf = os.path.join(base, "steamapps", "libraryfolders.vdf")
    donnees = parser_vdf(fichier_vdf)
    section = donnees.get("libraryfolders") or donnees.get("LibraryFolders") or {}

    if isinstance(section, dict):
        for cle, entree in section.items():
            if not str(cle).isdigit():
                continue
            chemin = entree.get("path") if isinstance(entree, dict) else entree
            if isinstance(chemin, str):
                normalise = os.path.normpath(chemin)
                cle_norm = os.path.normcase(normalise)
                if os.path.isdir(normalise) and cle_norm not in vus:
                    bibliotheques.append(normalise)
                    vus.add(cle_norm)

    return bibliotheques


def trouver_arma3_exe(bibliotheques=None):
    """Localise arma3_x64.exe dans les bibliothèques Steam."""
    libs = bibliotheques if bibliotheques is not None else trouver_bibliotheques_steam()
    for lib in libs:
        candidat = os.path.join(lib, "steamapps", "common", "Arma 3", "arma3_x64.exe")
        if os.path.isfile(candidat):
            return os.path.normpath(candidat)
    return None


def trouver_workshop_arma3(bibliotheques=None):
    """
    Retourne (dossier_content_107410, chemin_appworkshop_acf) en privilégiant
    la bibliothèque qui héberge Arma 3 ou le plus grand nombre de mods.
    """
    libs = bibliotheques if bibliotheques is not None else trouver_bibliotheques_steam()
    meilleur = None
    meilleur_score = -1

    for lib in libs:
        dossier_content = os.path.join(lib, "steamapps", "workshop", "content", APP_ID_ARMA3)
        fichier_acf = os.path.join(lib, "steamapps", "workshop", f"appworkshop_{APP_ID_ARMA3}.acf")
        if not (os.path.isdir(dossier_content) or os.path.isfile(fichier_acf)):
            continue

        nb_mods = 0
        if os.path.isdir(dossier_content):
            try:
                nb_mods = sum(
                    1
                    for entree in os.listdir(dossier_content)
                    if entree.isdigit() and os.path.isdir(os.path.join(dossier_content, entree))
                )
            except OSError:
                nb_mods = 0

        a_arma3 = os.path.isfile(
            os.path.join(lib, "steamapps", "common", "Arma 3", "arma3_x64.exe")
        )
        score = nb_mods + (10000 if a_arma3 else 0) + (100 if os.path.isfile(fichier_acf) else 0)
        if score > meilleur_score:
            meilleur_score = score
            meilleur = (os.path.normpath(dossier_content), os.path.normpath(fichier_acf))

    return meilleur if meilleur else (None, None)


def lire_etat_acf_workshop(chemin_acf):
    """
    Extrait les métadonnées locales de chaque mod dans appworkshop_107410.acf
    et détecte les téléchargements/abonnements Steam en cours.
    Retourne {mod_id: {timeupdated, latest_timeupdated, size, manifest, latest_manifest,
                       installe, abonne, en_telechargement}}.
    """
    donnees = parser_vdf(chemin_acf)
    racine = donnees.get("AppWorkshop") or {}
    installes = racine.get("WorkshopItemsInstalled") or {}
    details = racine.get("WorkshopItemDetails") or {}

    ids_en_dl = set()
    if chemin_acf:
        dossier_ws = os.path.dirname(chemin_acf)
        for sous in ("downloads", "temp"):
            dossier_app = os.path.join(dossier_ws, sous, APP_ID_ARMA3)
            if os.path.isdir(dossier_app):
                try:
                    for entree in os.listdir(dossier_app):
                        if entree.isdigit():
                            ids_en_dl.add(str(entree))
                except OSError:
                    pass

    etat = {}
    tous_ids = set(ids_en_dl)
    if isinstance(installes, dict):
        tous_ids.update(installes.keys())
    if isinstance(details, dict):
        tous_ids.update(details.keys())

    for mod_id in tous_ids:
        inst = installes.get(mod_id, {}) if isinstance(installes, dict) else {}
        det = details.get(mod_id, {}) if isinstance(details, dict) else {}
        if not isinstance(inst, dict):
            inst = {}
        if not isinstance(det, dict):
            det = {}

        def _entier(val, defaut=0):
            try:
                return int(val)
            except (TypeError, ValueError):
                return defaut

        abonne = bool(str(det.get("subscribedby") or "").strip())
        installe = isinstance(installes, dict) and str(mod_id) in installes

        etat[str(mod_id)] = {
            "size": _entier(inst.get("size")),
            "timeupdated": _entier(inst.get("timeupdated") or det.get("timeupdated")),
            "latest_timeupdated": _entier(det.get("latest_timeupdated")),
            "manifest": str(inst.get("manifest") or det.get("manifest") or ""),
            "latest_manifest": str(det.get("latest_manifest") or ""),
            "installe": installe,
            "abonne": abonne,
            "en_telechargement": str(mod_id) in ids_en_dl,
        }

    return etat


def lire_nom_mod(dossier_mod, repli=""):
    """Lit le nom lisible d'un mod depuis meta.cpp puis mod.cpp."""
    for nom_fichier in ("meta.cpp", "mod.cpp"):
        chemin = os.path.join(dossier_mod, nom_fichier)
        if not os.path.isfile(chemin):
            continue
        try:
            with open(chemin, "r", encoding="utf-8", errors="replace") as f:
                contenu = f.read(8192)
            correspondance = MOTIF_NOM_META.search(contenu)
            if correspondance:
                return correspondance.group(1).strip()
        except OSError:
            continue
    return repli


def _dossier_documents_utilisateur():
    """Retourne le dossier Documents réel de l'utilisateur (gère OneDrive)."""
    try:
        buf = ctypes.create_unicode_buffer(260)
        # CSIDL_PERSONAL = 5
        if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0 and buf.value:
            if os.path.isdir(buf.value):
                return os.path.normpath(buf.value)
    except Exception:
        pass
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders",
        ) as cle:
            brut, _ = winreg.QueryValueEx(cle, "Personal")
            chemin = os.path.expandvars(str(brut))
            if os.path.isdir(chemin):
                return os.path.normpath(chemin)
    except OSError:
        pass
    repli = os.path.join(os.path.expanduser("~"), "Documents")
    return os.path.normpath(repli) if os.path.isdir(repli) else None


def lister_profils_arma3():
    """
    Liste les noms de profils Arma 3 détectés dans Documents\\Arma 3
    et Documents\\Arma 3 - Other Profiles (décodés depuis l'encodage %20).
    """
    docs = _dossier_documents_utilisateur()
    if not docs:
        return []

    trouves = []
    vus = set()

    def _ajouter(nom_brut):
        nom = urllib.parse.unquote(nom_brut).strip()
        if not nom:
            return
        cle = nom.casefold()
        if cle not in vus:
            vus.add(cle)
            trouves.append(nom)

    dossier_principal = os.path.join(docs, "Arma 3")
    if os.path.isdir(dossier_principal):
        try:
            for nom in sorted(os.listdir(dossier_principal)):
                bas = nom.lower()
                if not bas.endswith(".arma3profile"):
                    continue
                if bas.endswith(".vars.arma3profile") or bas.endswith(".3den.arma3profile"):
                    continue
                _ajouter(nom[: -len(".Arma3Profile")])
        except OSError:
            pass

    dossier_autres = os.path.join(docs, "Arma 3 - Other Profiles")
    if os.path.isdir(dossier_autres):
        try:
            for nom in sorted(os.listdir(dossier_autres)):
                if os.path.isdir(os.path.join(dossier_autres, nom)):
                    _ajouter(nom)
        except OSError:
            pass

    return sorted(trouves, key=lambda s: s.casefold())


def dossier_contient_pbo(dossier_mod):
    """Vérifie qu'un dossier de mod contient au moins un fichier .pbo."""
    if not dossier_mod or not os.path.isdir(dossier_mod):
        return False
    for sous in ("addons", "Addons", ""):
        cible = os.path.join(dossier_mod, sous) if sous else dossier_mod
        if not os.path.isdir(cible):
            continue
        try:
            for nom in os.listdir(cible):
                if nom.lower().endswith(".pbo"):
                    return True
        except OSError:
            continue
    return False
