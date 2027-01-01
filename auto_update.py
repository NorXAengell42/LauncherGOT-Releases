# -*- coding: utf-8 -*-
"""
Vérification et installation des mises à jour du Launcher G.O.T
via les GitHub Releases (uniquement bibliothèque standard Python).
"""

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request

MOTIF_SHA256 = re.compile(r"\b([a-fA-F0-9]{64})\b")


def _decomposer_version(version_str):
    """Décompose une chaîne de version SemVer (ex. v1.5.0-proto) pour comparaison."""
    brut = str(version_str or "").strip()
    if brut.lower().startswith("v"):
        brut = brut[1:].strip()
    brut = brut.split("+", 1)[0]
    if "-" in brut:
        coeur_str, pre_str = brut.split("-", 1)
    else:
        coeur_str, pre_str = brut, ""

    coeur = []
    for morceau in coeur_str.split("."):
        chiffres = re.match(r"^\d+", morceau.strip())
        coeur.append(int(chiffres.group(0)) if chiffres else 0)
    while len(coeur) < 3:
        coeur.append(0)

    identifiants_pre = []
    if pre_str.strip():
        for elem in pre_str.strip().split("."):
            if elem.isdigit():
                identifiants_pre.append((0, int(elem), ""))
            else:
                identifiants_pre.append((1, 0, elem.casefold()))

    return tuple(coeur), tuple(identifiants_pre)


def comparer_versions(v_locale, v_distante):
    """
    Compare deux versions SemVer (ex. "v1.5.0-proto" vs "v1.6.0").
    Retourne :
      -1 si v_locale < v_distante
       0 si v_locale == v_distante
       1 si v_locale > v_distante
    """
    coeur_loc, pre_loc = _decomposer_version(v_locale)
    coeur_dist, pre_dist = _decomposer_version(v_distante)

    taille_max = max(len(coeur_loc), len(coeur_dist))
    coeur_loc = coeur_loc + (0,) * (taille_max - len(coeur_loc))
    coeur_dist = coeur_dist + (0,) * (taille_max - len(coeur_dist))

    if coeur_loc < coeur_dist:
        return -1
    if coeur_loc > coeur_dist:
        return 1

    # En SemVer, une version sans pré-release (1.5.0) est plus récente que 1.5.0-proto
    if not pre_loc and not pre_dist:
        return 0
    if not pre_loc and pre_dist:
        return 1
    if pre_loc and not pre_dist:
        return -1

    if pre_loc < pre_dist:
        return -1
    if pre_loc > pre_dist:
        return 1
    return 0


def _requete_texte(url, timeout=6.0):
    """Effectue une requête HTTP GET et retourne le corps décodé en UTF-8."""
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "LauncherGOT-AutoUpdater",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as rep:
        return rep.read().decode("utf-8", errors="replace")


def verifier_mise_a_jour(github_repo, version_actuelle, timeout=6.0):
    """
    Interroge l'API GitHub Releases (latest) pour `github_repo` ("owner/repo").
    Retourne un dict {disponible, version, url_exe, nom_exe, sha256, notes, url_page}
    ou None en cas d'erreur / dépôt invalide.
    """
    repo = str(github_repo or "").strip().strip("/")
    if not repo or "/" not in repo or len(repo.split("/")) != 2:
        return None

    url_api = f"https://api.github.com/repos/{repo}/releases/latest"
    try:
        donnees = json.loads(_requete_texte(url_api, timeout=timeout))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError):
        return None

    if not isinstance(donnees, dict):
        return None

    version_distante = str(
        donnees.get("tag_name") or donnees.get("name") or ""
    ).strip()
    if not version_distante:
        return None

    assets = donnees.get("assets")
    if not isinstance(assets, list):
        assets = []

    url_exe = ""
    nom_exe = ""
    url_sha = ""
    digest_exe = ""
    for asset in assets:
        if not isinstance(asset, dict):
            continue
        nom = str(asset.get("name") or "")
        url_dl = str(asset.get("browser_download_url") or "")
        nom_bas = nom.lower()
        if nom_bas.endswith(".exe") and url_dl:
            if not url_exe or nom_bas == "launchergot.exe":
                url_exe = url_dl
                nom_exe = nom
                digest_brut = str(asset.get("digest") or "").strip().lower()
                if digest_brut.startswith("sha256:"):
                    digest_exe = digest_brut.split(":", 1)[1].strip()
        elif nom_bas.endswith(".sha256") and url_dl and not url_sha:
            url_sha = url_dl

    notes = str(donnees.get("body") or "")
    sha256 = ""
    if url_sha:
        try:
            contenu_sha = _requete_texte(url_sha, timeout=timeout)
            corresp = MOTIF_SHA256.search(contenu_sha)
            if corresp:
                sha256 = corresp.group(1).lower()
        except Exception:
            sha256 = ""

    if not sha256 and digest_exe and MOTIF_SHA256.fullmatch(digest_exe):
        sha256 = digest_exe

    if not sha256 and notes:
        corresp = MOTIF_SHA256.search(notes)
        if corresp:
            sha256 = corresp.group(1).lower()

    disponible = comparer_versions(version_actuelle, version_distante) < 0
    return {
        "disponible": disponible,
        "version": version_distante,
        "url_exe": url_exe,
        "nom_exe": nom_exe,
        "sha256": sha256,
        "notes": notes,
        "url_page": str(donnees.get("html_url") or ""),
    }


def _preparer_env_propre():
    """
    Construit un environnement débarrassé des variables PyInstaller (_MEI*)
    de l'instance courante afin que la nouvelle instance --onefile extraie
    ses propres DLL sans référencer un ancien dossier _MEI supprimé.
    """
    env = dict(os.environ)
    meipass = str(getattr(sys, "_MEIPASS", "") or "").strip()
    meipass_norm = os.path.normcase(os.path.normpath(meipass)) if meipass else ""

    for cle in ("_MEIPASS2", "PYINSTALLER_RESET_ENVIRONMENT"):
        env.pop(cle, None)

    for cle in ("TCL_LIBRARY", "TK_LIBRARY"):
        val = str(env.get(cle) or "")
        if val and ("_mei" in val.lower() or (meipass_norm and os.path.normcase(os.path.normpath(val)).startswith(meipass_norm))):
            env.pop(cle, None)

    path_brut = env.get("PATH") or ""
    if path_brut:
        segments = []
        for seg in path_brut.split(os.pathsep):
            seg_str = seg.strip()
            if not seg_str:
                continue
            seg_norm = os.path.normcase(os.path.normpath(seg_str))
            if "_mei" in seg_norm:
                continue
            if meipass_norm and seg_norm.startswith(meipass_norm):
                continue
            segments.append(seg_str)
        env["PATH"] = os.pathsep.join(segments)

    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    return env


def _creer_script_relais_bat(pid_courant, chemin_nouveau, chemin_cible):
    """
    Génère un script .bat temporaire qui attend la fermeture du processus courant,
    remplace l'exécutable par le nouveau binaire (avec retries) et relance le
    launcher dans un environnement PyInstaller propre.
    """
    fd, chemin_bat = tempfile.mkstemp(prefix="got_maj_", suffix=".bat")
    os.close(fd)
    contenu = (
        "@echo off\r\n"
        "chcp 65001 >nul\r\n"
        "setlocal\r\n"
        'set "LOG=%TEMP%\\got_maj.log"\r\n'
        'set "_MEIPASS2="\r\n'
        'set "PYINSTALLER_RESET_ENVIRONMENT=1"\r\n'
        f"set PID={int(pid_courant)}\r\n"
        "set COMPTEUR=0\r\n"
        "set ESSAIS=0\r\n"
        f'echo [%date% %time%] Debut MAJ PID=%PID% "{chemin_nouveau}" -^> "{chemin_cible}" >> "%LOG%"\r\n'
        ":ATTENTE\r\n"
        'tasklist /FI "PID eq %PID%" 2>nul | find "%PID%" >nul\r\n'
        "if not errorlevel 1 (\r\n"
        "  set /a COMPTEUR+=1\r\n"
        "  if %COMPTEUR% GEQ 30 goto REMPLACER\r\n"
        "  ping -n 2 127.0.0.1 >nul\r\n"
        "  goto ATTENTE\r\n"
        ")\r\n"
        ":REMPLACER\r\n"
        f'move /y "{chemin_nouveau}" "{chemin_cible}" >> "%LOG%" 2>&1\r\n'
        "if not errorlevel 1 goto LANCER\r\n"
        "set /a ESSAIS+=1\r\n"
        "if %ESSAIS% GEQ 20 (\r\n"
        '  echo [%date% %time%] ECHEC remplacement apres %ESSAIS% essais >> "%LOG%"\r\n'
        f'  del /q "{chemin_nouveau}" >nul 2>&1\r\n'
        "  goto FIN\r\n"
        ")\r\n"
        "ping -n 2 127.0.0.1 >nul\r\n"
        "goto REMPLACER\r\n"
        ":LANCER\r\n"
        f'if exist "{chemin_cible}" start "" "{chemin_cible}"\r\n'
        'del /q "%LOG%" >nul 2>&1\r\n'
        ":FIN\r\n"
        'del "%~f0" >nul 2>&1\r\n'
    )
    with open(chemin_bat, "w", encoding="utf-8", errors="replace") as f:
        f.write(contenu)
    return chemin_bat


def telecharger_et_preparer_maj(info_maj, callback_progres=None):
    """
    Télécharge le nouvel exécutable vers LauncherGOT.new.exe, vérifie son SHA-256
    si disponible, puis prépare et lance le script relais .bat.
    En mode script (.py), retourne un message clair sans écraser Python.
    Retourne (succes: bool, message: str).
    """
    if not getattr(sys, "frozen", False):
        return (
            False,
            "Mode script (.py) détecté : l'auto-remplacement est actif uniquement "
            "dans la version compilée (.exe). Télécharge la release manuellement.",
        )

    if not isinstance(info_maj, dict) or not info_maj.get("url_exe"):
        return False, "Aucune URL de téléchargement .exe fournie dans la release."

    exe_actuel = os.path.abspath(sys.executable)
    dossier_exe = os.path.dirname(exe_actuel)
    chemin_nouveau = os.path.join(dossier_exe, "LauncherGOT.new.exe")

    req = urllib.request.Request(
        info_maj["url_exe"],
        headers={"User-Agent": "LauncherGOT-AutoUpdater"},
    )
    hachage = hashlib.sha256()
    octets_recus = 0

    try:
        with urllib.request.urlopen(req, timeout=30.0) as rep, open(
            chemin_nouveau, "wb"
        ) as sortie:
            total_str = rep.headers.get("Content-Length") or "0"
            try:
                total_octets = int(total_str)
            except ValueError:
                total_octets = 0

            while True:
                bloc = rep.read(65536)
                if not bloc:
                    break
                sortie.write(bloc)
                hachage.update(bloc)
                octets_recus += len(bloc)
                if callback_progres is not None:
                    try:
                        callback_progres(octets_recus, total_octets)
                    except Exception:
                        pass
    except Exception as exc:
        if os.path.isfile(chemin_nouveau):
            try:
                os.remove(chemin_nouveau)
            except OSError:
                pass
        return False, f"Échec du téléchargement de la mise à jour : {exc}"

    sha_attendu = str(info_maj.get("sha256") or "").strip().lower()
    if sha_attendu:
        sha_calcule = hachage.hexdigest().lower()
        if sha_calcule != sha_attendu:
            try:
                os.remove(chemin_nouveau)
            except OSError:
                pass
            return (
                False,
                "Empreinte SHA-256 invalide : le fichier téléchargé a été supprimé.",
            )

    try:
        chemin_bat = _creer_script_relais_bat(
            os.getpid(), chemin_nouveau, exe_actuel
        )
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        subprocess.Popen(
            ["cmd", "/c", chemin_bat],
            env=_preparer_env_propre(),
            cwd=tempfile.gettempdir(),
            creationflags=flags,
            close_fds=True,
        )
    except Exception as exc:
        return False, f"Impossible de lancer le script de mise à jour : {exc}"

    return True, "Mise à jour téléchargée. Redémarrage du launcher…"
