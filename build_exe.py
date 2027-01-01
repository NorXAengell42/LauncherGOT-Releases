# -*- coding: utf-8 -*-
"""
Script autonome de compilation du Launcher G.O.T en exécutable Windows (.exe)
via PyInstaller (--onefile --windowed --name LauncherGOT).
N'embarque AUCUN secret partagé (l'authentification passe par jeton d'appareil
individuel délivré après validation admin côté serveur).
Calcule dist/LauncherGOT.exe.sha256.
"""

import hashlib
import importlib.util
import os
import shutil
import subprocess
import sys

DOSSIER_LAUNCHER = os.path.dirname(os.path.abspath(__file__))
CHEMIN_MAIN = os.path.join(DOSSIER_LAUNCHER, "main.py")
CHEMIN_CHANGELOG = os.path.join(DOSSIER_LAUNCHER, "CHANGELOG.md")
CHEMIN_ICONE = os.path.join(DOSSIER_LAUNCHER, "ui", "assets", "got_logo.ico")
CHEMIN_EXE = os.path.join(DOSSIER_LAUNCHER, "dist", "LauncherGOT.exe")
CHEMIN_SHA256 = CHEMIN_EXE + ".sha256"


def _calculer_sha256(chemin_fichier):
    """Calcule le condensat SHA-256 hexadécimal d'un fichier."""
    hachage = hashlib.sha256()
    with open(chemin_fichier, "rb") as f:
        while True:
            bloc = f.read(65536)
            if not bloc:
                break
            hachage.update(bloc)
    return hachage.hexdigest()


def construire_exe():
    """Compile LauncherGOT.exe avec PyInstaller et génère son fichier .sha256."""
    if importlib.util.find_spec("PyInstaller") is None:
        print(
            "PyInstaller n'est pas installé dans cet environnement Python.\n"
            "Installe-le avec :\n"
            f"  {sys.executable} -m pip install pyinstaller"
        )
        return 1

    commande = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--windowed",
        "--name",
        "LauncherGOT",
        "--paths",
        DOSSIER_LAUNCHER,
        "--add-data",
        f"{os.path.join(DOSSIER_LAUNCHER, 'ui')};ui",
    ]
    if os.path.isfile(CHEMIN_ICONE):
        commande.extend(["--icon", CHEMIN_ICONE])
    if os.path.isfile(CHEMIN_CHANGELOG):
        commande.extend(["--add-data", f"{CHEMIN_CHANGELOG};."])
    commande.extend([
        "--hidden-import",
        "webview",
        "--hidden-import",
        "websockets",
        "--hidden-import",
        "pont_ui",
        "--hidden-import",
        "identite_appareil",
        CHEMIN_MAIN,
    ])

    print("Compilation PyInstaller en cours (zéro secret embarqué)…")
    resultat = subprocess.run(commande, cwd=DOSSIER_LAUNCHER)
    if resultat.returncode != 0:
        print(f"Échec de la compilation PyInstaller (code {resultat.returncode}).")
        return resultat.returncode

    if not os.path.isfile(CHEMIN_EXE):
        print(f"Exécutable attendu introuvable : {CHEMIN_EXE}")
        return 1

    empreinte = _calculer_sha256(CHEMIN_EXE)
    with open(CHEMIN_SHA256, "w", encoding="utf-8") as f:
        f.write(f"{empreinte}  LauncherGOT.exe\n")

    # Nettoyage des fichiers temporaires de compilation (standard propre)
    for dossier_temp in (
        os.path.join(DOSSIER_LAUNCHER, "build"),
        os.path.join(DOSSIER_LAUNCHER, "__pycache__"),
    ):
        if os.path.isdir(dossier_temp):
            shutil.rmtree(dossier_temp, ignore_errors=True)
    spec_genere = os.path.join(DOSSIER_LAUNCHER, "LauncherGOT.spec")
    if os.path.isfile(spec_genere) and "--keep-spec" not in sys.argv:
        # On conserve LauncherGOT.spec uniquement s'il est suivi dans git
        pass

    print(f"Build terminé : {CHEMIN_EXE}")
    print(f"SHA-256 écrit : {CHEMIN_SHA256} ({empreinte})")
    return 0


if __name__ == "__main__":
    raise SystemExit(construire_exe())
