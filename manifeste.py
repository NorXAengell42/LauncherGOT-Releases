# -*- coding: utf-8 -*-
"""
Récupération du statut et de la liste exacte des mods requis depuis
l'API distante Cloudflare G.O.T (lecture seule, identique pour tous les joueurs),
et vérification de l'état local de chaque mod dans Steam Workshop.
"""

import json
import os
import re
import urllib.error
import urllib.request

from crypto_connexion import charger_cle_connexion, dechiffrer_connexion
from detection_steam import (
    dossier_contient_pbo,
    lire_etat_acf_workshop,
    lire_nom_mod,
)
from steamworks_ugc import obtenir_etats_mods_via_steamworks

MOTIF_ID_WORKSHOP = re.compile(r"(\d{6,})$")


def extraire_id_workshop(entree):
    """Extrait l'ID numérique Workshop depuis un dict, un chemin ou une chaîne."""
    if isinstance(entree, dict):
        return str(entree.get("id", "")).strip()
    texte = str(entree).strip().rstrip("\\/")
    correspondance = MOTIF_ID_WORKSHOP.search(texte)
    return correspondance.group(1) if correspondance else texte


def recuperer_statut_distant(url, timeout=4.0):
    """
    Appelle GET <url> et retourne (statut_dict, erreur_str).
    En cas de succès, erreur_str vaut "".
    """
    cible = (url or "").strip()
    if not cible:
        return None, "URL de statut distant non configurée"
    try:
        req = urllib.request.Request(
            cible,
            method="GET",
            headers={
                "Accept": "application/json",
                "User-Agent": "GOT-LauncherArma3/1.2",
            },
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            brut = resp.read().decode("utf-8", errors="replace")
        donnees = json.loads(brut)
        if not isinstance(donnees, dict):
            return None, "Réponse distante invalide"
        return donnees, ""
    except urllib.error.HTTPError as err:
        return None, f"Erreur HTTP {err.code}"
    except (urllib.error.URLError, TimeoutError, OSError):
        return None, "API de statut injoignable"
    except ValueError:
        return None, "JSON distant illisible"


def extraire_connexion_statut(statut):
    """
    Extrait les infos de connexion (hote_public, port, mot_de_passe) depuis la réponse
    de GET /api/statut en déchiffrant connexion_chiffree si présent.
    """
    if not isinstance(statut, dict):
        return {
            "hote_public": "",
            "port": 2302,
            "mot_de_passe": "",
            "source": "aucune",
            "erreur": "",
        }

    port_defaut = int(statut.get("port") or 2302)
    enveloppe = statut.get("connexion_chiffree")
    if isinstance(enveloppe, dict) and enveloppe:
        cle = charger_cle_connexion()
        donnees, err = dechiffrer_connexion(enveloppe, cle)
        if donnees:
            return {
                "hote_public": str(donnees.get("hote_public") or "").strip(),
                "port": int(donnees.get("port") or port_defaut),
                "mot_de_passe": str(donnees.get("mot_de_passe") or ""),
                "source": "chiffre",
                "erreur": "",
            }
        return {
            "hote_public": str(statut.get("hote_public") or "").strip(),
            "port": port_defaut,
            "mot_de_passe": "",
            "source": "erreur",
            "erreur": err,
        }

    return {
        "hote_public": str(statut.get("hote_public") or "").strip(),
        "port": port_defaut,
        "mot_de_passe": "",
        "source": "clair",
        "erreur": "",
    }


def construire_profil_depuis_statut_distant(statut):
    """Convertit la réponse JSON de GET /api/statut en structure profil."""
    if not isinstance(statut, dict):
        return None

    mods_ws = []
    for entree in statut.get("mods_workshop", []):
        mod_id = extraire_id_workshop(entree)
        if not mod_id:
            continue
        nom = entree.get("nom", "") if isinstance(entree, dict) else ""
        timeupdated_min = (
            int(entree.get("timeupdated_min", 0)) if isinstance(entree, dict) else 0
        )
        mods_ws.append({
            "id": mod_id,
            "nom": str(nom or "").strip(),
            "timeupdated_min": timeupdated_min,
            "obligatoire": True,
        })

    mods_locaux = [
        str(m).strip()
        for m in statut.get("mods_locaux", [])
        if isinstance(m, str) and m.strip()
    ]

    return {
        "id": str(statut.get("profil_id") or "").strip(),
        "nom": str(statut.get("profil_nom") or "Serveur G.O.T").strip(),
        "port": int(statut.get("port") or 2302),
        "file_patching": bool(statut.get("file_patching", False)),
        "battleye": False,
        "mods_workshop": mods_ws,
        "mods_locaux": mods_locaux,
        "source": "distant",
    }


def verifier_mods_profil(
    profil,
    dossier_workshop,
    chemin_acf,
    arma3_exe=None,
    interroger_steamworks=False,
):
    """
    Vérifie l'état local de chaque mod requis par un profil distant.
    Retourne une liste de dicts {id, nom, statut, type, chemin, detail, abonne, en_telechargement}.
    Statuts possibles : 'OK', 'MAJ_ATTENTE', 'EN_TELECHARGEMENT', 'ABONNE_EN_ATTENTE',
                        'MANQUANT', 'INFO_LOCAL'.
    """
    etat_acf = lire_etat_acf_workshop(chemin_acf) if chemin_acf else {}
    etats_sw = {}
    if interroger_steamworks and arma3_exe:
        ids_ws = [str(m["id"]) for m in profil.get("mods_workshop", []) if m.get("id")]
        if ids_ws:
            try:
                res_sw = obtenir_etats_mods_via_steamworks(arma3_exe, ids_ws)
                if isinstance(res_sw, dict) and res_sw.get("ok"):
                    etats_sw = res_sw.get("etats") or {}
            except Exception:
                etats_sw = {}

    resultats = []

    for mod in profil.get("mods_workshop", []):
        mod_id = str(mod["id"])
        timeupdated_min = int(mod.get("timeupdated_min", 0))
        dossier_mod = (
            os.path.join(dossier_workshop, mod_id) if dossier_workshop else ""
        )
        nom = mod.get("nom") or ""
        if not nom and dossier_mod and os.path.isdir(dossier_mod):
            nom = lire_nom_mod(dossier_mod, repli=f"Mod {mod_id}")
        if not nom:
            nom = f"Mod {mod_id}"

        present = bool(dossier_mod and dossier_contient_pbo(dossier_mod))
        info_acf = etat_acf.get(mod_id, {})
        tu_local = int(info_acf.get("timeupdated", 0))
        tu_dernier = int(info_acf.get("latest_timeupdated", 0))
        manifest = info_acf.get("manifest", "")
        latest_manifest = info_acf.get("latest_manifest", "")
        abonne = bool(info_acf.get("abonne", False))
        en_dl = bool(info_acf.get("en_telechargement", False))

        info_sw = etats_sw.get(mod_id) if isinstance(etats_sw, dict) else None
        sw_en_dl = bool(
            info_sw and (info_sw.get("en_telechargement") or info_sw.get("en_attente"))
        )
        en_dl_effectif = en_dl or sw_en_dl
        abonne_effectif = abonne or bool(info_sw and info_sw.get("abonne"))

        if not present:
            if en_dl_effectif:
                statut = "EN_TELECHARGEMENT"
                detail = "Téléchargement Steam en cours"
            elif abonne_effectif:
                statut = "ABONNE_EN_ATTENTE"
                detail = "Abonné sur Steam · en attente de téléchargement"
            else:
                statut = "MANQUANT"
                detail = "Non abonné ou non téléchargé"
        elif info_sw is not None:
            ts_steam = int(info_sw.get("timestamp_steam") or 0)
            if en_dl_effectif:
                statut = "EN_TELECHARGEMENT"
                detail = "Mise à jour Steam en cours"
            elif info_sw.get("maj_requise"):
                statut = "MAJ_ATTENTE"
                detail = "Mise à jour requise selon Steam"
            elif timeupdated_min > 0 and max(tu_local, ts_steam) < timeupdated_min:
                statut = "MAJ_ATTENTE"
                detail = "Version locale antérieure au serveur"
            else:
                statut = "OK"
                detail = "Prêt"
        elif en_dl:
            statut = "EN_TELECHARGEMENT"
            detail = "Mise à jour Steam en cours"
        elif (
            (tu_dernier > tu_local and tu_local > 0)
            or (latest_manifest and manifest and latest_manifest != manifest)
        ):
            statut = "MAJ_ATTENTE"
            detail = "Mise à jour Steam en attente"
        elif timeupdated_min > 0 and tu_local < timeupdated_min:
            statut = "MAJ_ATTENTE"
            detail = "Version locale antérieure au serveur"
        else:
            statut = "OK"
            detail = "Prêt"

        resultats.append({
            "id": mod_id,
            "nom": nom,
            "statut": statut,
            "type": "workshop",
            "chemin": dossier_mod if present else "",
            "detail": detail,
            "abonne": abonne_effectif or present,
            "en_telechargement": en_dl_effectif,
        })

    for entree_locale in profil.get("mods_locaux", []):
        est_chemin = os.path.sep in entree_locale or "/" in entree_locale
        if est_chemin and dossier_contient_pbo(entree_locale):
            nom_local = lire_nom_mod(entree_locale, repli=os.path.basename(entree_locale))
            resultats.append({
                "id": "LOCAL",
                "nom": f"{nom_local} [LOCAL]",
                "statut": "OK",
                "type": "local",
                "chemin": entree_locale,
                "detail": "Build local détecté",
            })
        else:
            resultats.append({
                "id": "LOCAL",
                "nom": f"{entree_locale} [DEV LOCAL]",
                "statut": "INFO_LOCAL",
                "type": "local",
                "chemin": "",
                "detail": "Mod local requis sur le serveur DEV (absent côté client)",
            })

    return resultats
