# -*- coding: utf-8 -*-
"""
Création et synchronisation des jonctions NTFS dans !Workshop\\@NomDuMod
pour que les mods téléchargés via Steam soient immédiatement visibles
aussi dans le Launcher officiel d'Arma 3.
"""

import os
import re
import subprocess

_CARACTERES_INTERDITS = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')


def nettoyer_nom_jonction(nom_mod, mod_id=""):
    """
    Transforme un nom de mod en nom de dossier Windows valide préfixé par '@'.
    Ex: "XENO Ruche [DEV]" -> "@XENO Ruche [DEV]"
    """
    brut = str(nom_mod or "").strip()
    if not brut:
        brut = f"Mod {mod_id}".strip()
    propre = _CARACTERES_INTERDITS.sub(" ", brut)
    propre = re.sub(r"\s+", " ", propre).strip().rstrip(".")
    if not propre:
        propre = f"Mod {mod_id}".strip() or "Mod"
    if not propre.startswith("@"):
        propre = "@" + propre
    return propre[:120]


def _est_lien_ou_jonction(chemin):
    """Vérifie si le chemin est une jonction NTFS ou un lien symbolique."""
    if not chemin:
        return False
    try:
        if os.path.islink(chemin):
            return True
        isjunction = getattr(os.path, "isjunction", None)
        if isjunction is not None:
            return bool(isjunction(chemin))
    except OSError:
        return False
    return False


def _cible_jonction(chemin):
    """Retourne la cible normalisée d'une jonction NTFS / symlink, ou ''."""
    try:
        cible = os.readlink(chemin)
        if cible.startswith("\\\\?\\"):
            cible = cible[4:]
        return os.path.normcase(os.path.normpath(cible))
    except OSError:
        return ""


def _creer_jonction_ntfs(lien, cible):
    """
    Crée une jonction NTFS via `cmd /c mklink /J` (ne nécessite pas de droits admin).
    Retourne (succes: bool, erreur: str).
    """
    try:
        proc = subprocess.run(
            ["cmd", "/c", "mklink", "/J", lien, cible],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            timeout=10,
        )
        if proc.returncode == 0:
            return True, ""
        msg = (proc.stderr or proc.stdout or f"code {proc.returncode}").strip()
        return False, msg
    except Exception as exc:
        return False, str(exc)


def synchroniser_jonctions_workshop(arma3_exe, mods):
    """
    Crée les jonctions manquantes dans <dossier_arma3>\\!Workshop\\@NomDuMod
    pour chaque mod Workshop valide présent dans `mods` ([{"id", "nom", "chemin"}]).

    Retourne un dictionnaire récapitulatif :
    {"creees": int, "existantes": int, "erreurs": [(nom, msg), ...], "dossier": str}
    """
    resultat = {"creees": 0, "existantes": 0, "erreurs": [], "dossier": ""}
    if not arma3_exe:
        return resultat

    dossier_arma3 = os.path.dirname(os.path.abspath(arma3_exe))
    if not os.path.isdir(dossier_arma3):
        return resultat

    dossier_workshop_arma = os.path.join(dossier_arma3, "!Workshop")
    resultat["dossier"] = dossier_workshop_arma
    try:
        os.makedirs(dossier_workshop_arma, exist_ok=True)
    except OSError as exc:
        resultat["erreurs"].append(("!Workshop", str(exc)))
        return resultat

    noms_utilises = set()
    for mod in mods or ():
        if not isinstance(mod, dict):
            continue
        mod_id = str(mod.get("id") or "").strip()
        nom = str(mod.get("nom") or "").strip()
        cible = os.path.normpath(str(mod.get("chemin") or "").strip())
        if not cible or not os.path.isdir(cible):
            continue

        nom_lien = nettoyer_nom_jonction(nom, mod_id=mod_id)
        cle_nom = os.path.normcase(nom_lien)
        if cle_nom in noms_utilises:
            nom_lien = nettoyer_nom_jonction(f"{nom} ({mod_id})", mod_id=mod_id)
            cle_nom = os.path.normcase(nom_lien)
        noms_utilises.add(cle_nom)

        chemin_lien = os.path.join(dossier_workshop_arma, nom_lien)
        cible_norm = os.path.normcase(cible)

        if os.path.lexists(chemin_lien):
            if _est_lien_ou_jonction(chemin_lien):
                if _cible_jonction(chemin_lien) == cible_norm:
                    resultat["existantes"] += 1
                    continue
                # Ancienne jonction cassée ou pointant ailleurs : on ne touche que si elle pointe
                # vers une cible différente du même dossier Workshop.
                try:
                    os.rmdir(chemin_lien)
                except OSError as exc:
                    resultat["erreurs"].append((nom_lien, str(exc)))
                    continue
            else:
                # Dossier réel existant (ne jamais supprimer)
                resultat["existantes"] += 1
                continue

        ok, err = _creer_jonction_ntfs(chemin_lien, cible)
        if ok:
            resultat["creees"] += 1
        else:
            resultat["erreurs"].append((nom_lien, err))

    return resultat
