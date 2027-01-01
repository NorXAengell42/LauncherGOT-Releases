# -*- coding: utf-8 -*-
"""
Lancement direct d'Arma 3 (arma3_x64.exe) sans le launcher Bohemia
et sans BattlEye, avec démarrage automatique de Steam et attente
conditionnelle de l'état réel de Steam (sans timer fixe à l'aveugle).
"""

import ctypes
from ctypes import wintypes
import os
import shlex
import subprocess
import threading
import time
import webbrowser

try:
    import winreg
except ImportError:
    winreg = None

from detection_steam import trouver_exe_steam

TIMEOUT_ATTENTE_STEAM_SEC = 60.0
CADENCE_SONDE_STEAM_SEC = 0.5

_TH32CS_SNAPPROCESS = 0x00000002
_INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value


class _PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.POINTER(ctypes.c_ulong)),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * 260),
    ]


def _processus_existe_win32(nom_exe):
    """Vérifie via Toolhelp32 (sans sous-processus) si nom_exe tourne."""
    if os.name != "nt":
        return None
    try:
        kernel32 = ctypes.windll.kernel32
        snap = kernel32.CreateToolhelp32Snapshot(_TH32CS_SNAPPROCESS, 0)
        if snap == _INVALID_HANDLE_VALUE or not snap:
            return None
        try:
            entree = _PROCESSENTRY32W()
            entree.dwSize = ctypes.sizeof(_PROCESSENTRY32W)
            cible = nom_exe.lower()
            ok = kernel32.Process32FirstW(snap, ctypes.byref(entree))
            while ok:
                if entree.szExeFile.lower() == cible:
                    return True
                ok = kernel32.Process32NextW(snap, ctypes.byref(entree))
            return False
        finally:
            kernel32.CloseHandle(snap)
    except Exception:
        return None


def steam_est_lance():
    """Vérifie si le processus steam.exe est actif sous Windows."""
    resultat = _processus_existe_win32("steam.exe")
    if resultat is not None:
        return resultat
    try:
        sortie = subprocess.check_output(
            ["tasklist", "/FI", "IMAGENAME eq steam.exe", "/NH"],
            creationflags=subprocess.CREATE_NO_WINDOW,
            stderr=subprocess.DEVNULL,
            text=True,
            errors="replace",
        )
        return "steam.exe" in sortie.lower()
    except Exception:
        return False


def etat_steam():
    """
    Retourne l'état réel de Steam :
    - "actif" : steam.exe tourne et un utilisateur est connecté (ActiveProcess)
    - "connexion" : steam.exe tourne mais aucune session active encore
    - "ferme" : steam.exe n'est pas en cours d'exécution
    """
    if not steam_est_lance():
        return "ferme"
    if winreg is None:
        return "actif"
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam\ActiveProcess"
        ) as cle:
            pid, _ = winreg.QueryValueEx(cle, "pid")
            active_user, _ = winreg.QueryValueEx(cle, "ActiveUser")
            if int(pid) > 0 and int(active_user) > 0:
                return "actif"
            return "connexion"
    except OSError:
        return "connexion"


def steam_est_pret():
    """
    Vérifie que Steam est réellement lancé ET connecté à une session utilisateur
    via la clé registre HKCU\\Software\\Valve\\Steam\\ActiveProcess.
    """
    return etat_steam() == "actif"


def demarrer_steam(chemin_steam_exe=None):
    """Lance Steam en arrière-plan s'il n'est pas déjà ouvert."""
    if steam_est_lance():
        return True
    exe = chemin_steam_exe or trouver_exe_steam()
    if not exe or not os.path.isfile(exe):
        return False
    try:
        subprocess.Popen([exe, "-silent"], close_fds=True)
        return True
    except OSError:
        return False


def attendre_steam_pret(
    evenement_annulation=None,
    timeout=TIMEOUT_ATTENTE_STEAM_SEC,
    on_statut=None,
):
    """
    Attend par sondage conditionnel que Steam soit actif et connecté
    (ActiveProcess pid > 0 et ActiveUser > 0).
    Utilise threading.Event.wait() au lieu de time.sleep() pour rester
    interrompable immédiatement.
    """
    if steam_est_pret():
        return True, "Steam prêt."

    if not steam_est_lance():
        if on_statut:
            on_statut("Démarrage de Steam…")
        if not demarrer_steam():
            return False, "Steam est fermé et steam.exe est introuvable."

    if on_statut:
        on_statut("Attente que Steam soit connecté…")

    signal = evenement_annulation or threading.Event()
    debut = time.monotonic()

    while not signal.is_set():
        if steam_est_pret():
            return True, "Steam prêt."
        ecoule = time.monotonic() - debut
        if ecoule >= timeout:
            return (
                False,
                f"Steam ne semble pas connecté après {int(timeout)} s. "
                "Vérifie ta connexion Steam puis réessaie.",
            )
        signal.wait(CADENCE_SONDE_STEAM_SEC)

    return False, "Attente de Steam annulée."


def _ouvrir_url_steam(url_steam, url_secours=None):
    """
    Ouvre une URL de protocole steam:// directement via steam.exe
    (même commande que HKCR\\steam\\shell\\open\\command), avec repli
    sur ShellExecuteW (os.startfile) puis navigateur web si fourni.
    Retourne (succes: bool, message: str).
    """
    exe = trouver_exe_steam()
    if exe and os.path.isfile(exe):
        try:
            subprocess.Popen([exe, "--", url_steam], close_fds=True)
            return True, "Ouverture dans Steam…"
        except OSError as exc:
            dernier_erreur = str(exc)
    else:
        dernier_erreur = "steam.exe introuvable."

    try:
        os.startfile(url_steam)
        return True, "Ouverture dans Steam…"
    except OSError as exc:
        dernier_erreur = str(exc)

    if url_secours:
        try:
            if webbrowser.open(url_secours):
                return True, "Steam indisponible — page ouverte dans le navigateur."
        except Exception as exc:
            dernier_erreur = str(exc)

    return False, f"Impossible d'ouvrir Steam : {dernier_erreur}"


def ouvrir_mod_steam(mod_id):
    """Ouvre la page Workshop du mod dans le client Steam."""
    mod_id_str = str(mod_id or "").strip()
    if not mod_id_str.isdigit():
        return False, "ID Workshop invalide."
    url_web = f"https://steamcommunity.com/sharedfiles/filedetails/?id={mod_id_str}"
    url_steam = f"steam://openurl/{url_web}"
    return _ouvrir_url_steam(url_steam, url_secours=url_web)


def ouvrir_telechargements_steam():
    """Ouvre l'onglet Téléchargements du client Steam."""
    return _ouvrir_url_steam("steam://open/downloads")


def valider_fichiers_steam(app_id="107410"):
    """Lance la vérification officielle d'intégrité Steam pour Arma 3 (rafraîchit aussi le Workshop)."""
    app_str = str(app_id or "107410").strip()
    if not app_str.isdigit():
        return False, "AppID Steam invalide."
    return _ouvrir_url_steam(f"steam://validate/{app_str}")


def ouvrir_dossier_mod(chemin_dossier):
    """Ouvre le dossier du mod dans l'explorateur Windows."""
    if not chemin_dossier or not os.path.isdir(chemin_dossier):
        return False
    try:
        os.startfile(chemin_dossier)
        return True
    except OSError:
        return False


def ouvrir_dernier_rpt_client():
    """
    Ouvre l'explorateur Windows sur le dossier des journaux client Arma 3
    (%LOCALAPPDATA%\\Arma 3) contenant les fichiers .rpt.
    """
    local_app_data = os.environ.get("LOCALAPPDATA") or os.path.join(
        os.path.expanduser("~"), "AppData", "Local"
    )
    dossier_rpt = os.path.join(local_app_data, "Arma 3")
    if not os.path.isdir(dossier_rpt):
        return False
    try:
        os.startfile(dossier_rpt)
        return True
    except OSError:
        return False


def construire_arguments_arma3(
    arma3_exe,
    hote="",
    port=2302,
    mot_de_passe="",
    dossiers_mods=None,
    file_patching=False,
    no_pause=True,
    window=False,
    huge_pages=True,
    enable_ht=True,
    nom_profil_arma="",
    solo=False,
    malloc="",
    cpu_count=0,
    args_perso="",
):
    """Construit la liste d'arguments pour subprocess.Popen (sans shell=True)."""
    args = [
        arma3_exe,
        "-noBattlEye",
        "-noSplash",
        "-skipIntro",
        "-world=empty",
    ]
    if not solo:
        args.append(f"-connect={hote}")
        args.append(f"-port={int(port)}")
        if mot_de_passe:
            args.append(f"-password={mot_de_passe}")
    if file_patching:
        args.append("-filePatching")
    if no_pause:
        args.append("-noPause")
    if window:
        args.append("-window")
    if huge_pages:
        args.append("-hugePages")
    if nom_profil_arma:
        args.append(f"-name={nom_profil_arma}")

    malloc_propre = str(malloc or "").strip()
    if malloc_propre:
        if malloc_propre.lower().startswith("-malloc="):
            args.append(malloc_propre)
        else:
            args.append(f"-malloc={malloc_propre}")

    try:
        nb_cpu = int(cpu_count or 0)
    except (TypeError, ValueError):
        nb_cpu = 0
    if nb_cpu > 0:
        args.append(f"-cpuCount={nb_cpu}")

    args_perso_str = str(args_perso or "").strip()
    a_cpu_affinity = "-cpuaffinity" in args_perso_str.lower()
    if enable_ht and nb_cpu <= 0 and not a_cpu_affinity:
        args.append("-enableHT")

    if args_perso_str:
        try:
            tokens = shlex.split(args_perso_str, posix=False)
        except ValueError:
            tokens = args_perso_str.split()
        for token in tokens:
            if token:
                args.append(token)

    if dossiers_mods:
        args.append(f"-mod={';'.join(dossiers_mods)}")
    return args


def lancer_arma3(
    arma3_exe,
    hote="",
    port=2302,
    mot_de_passe="",
    dossiers_mods=None,
    file_patching=False,
    no_pause=True,
    window=False,
    huge_pages=True,
    enable_ht=True,
    nom_profil_arma="",
    on_statut=None,
    evenement_annulation=None,
    timeout_steam=TIMEOUT_ATTENTE_STEAM_SEC,
    solo=False,
    malloc="",
    cpu_count=0,
    args_perso="",
):
    """
    Attend que Steam soit réellement prêt (lancement auto si fermé),
    puis démarre arma3_x64.exe directement et vérifie qu'il ne s'est pas
    refermé instantanément. Retourne (succes: bool, message: str, args: list).
    """
    if not arma3_exe or not os.path.isfile(arma3_exe):
        return False, "arma3_x64.exe introuvable.", []

    steam_ok, message_steam = attendre_steam_pret(
        evenement_annulation=evenement_annulation,
        timeout=timeout_steam,
        on_statut=on_statut,
    )
    if not steam_ok:
        return False, message_steam, []

    if on_statut:
        on_statut("Lancement d'Arma 3…")

    liste_mods = list(dossiers_mods or [])
    args = construire_arguments_arma3(
        arma3_exe=arma3_exe,
        hote=hote,
        port=port,
        mot_de_passe=mot_de_passe,
        dossiers_mods=liste_mods,
        file_patching=file_patching,
        no_pause=no_pause,
        window=window,
        huge_pages=huge_pages,
        enable_ht=enable_ht,
        nom_profil_arma=nom_profil_arma,
        solo=solo,
        malloc=malloc,
        cpu_count=cpu_count,
        args_perso=args_perso,
    )

    try:
        dossier_jeu = os.path.dirname(arma3_exe)
        proc = subprocess.Popen(args, cwd=dossier_jeu, close_fds=True)
        signal = evenement_annulation or threading.Event()
        signal.wait(0.8)
        code = proc.poll()
        if code is not None and code != 0:
            return (
                False,
                f"Arma 3 s'est refermé au démarrage (code {code}). Vérifie Steam et réessaie.",
                args,
            )
        if solo:
            return (
                True,
                f"Arma 3 lancé en solo ({len(liste_mods)} mods).",
                args,
            )
        return (
            True,
            f"Arma 3 lancé vers {hote}:{port} ({len(liste_mods)} mods).",
            args,
        )
    except OSError as exc:
        return False, f"Échec lancement Arma 3 : {exc}", args
