# -*- coding: utf-8 -*-
"""
Vérification d'intégrité locale et Steam Workshop d'un mod Arma 3 individuel.
Réutilise detection_steam et verification_maj sans duplication.
"""

from datetime import datetime
import os
import re

from detection_steam import lire_etat_acf_workshop
from steamworks_ugc import obtenir_etat_mod_via_steamworks
from verification_maj import verifier_maj_mods

MOTIF_VERSION_MOD = re.compile(r'^\s*version\s*=\s*"([^"]+)"', re.IGNORECASE | re.MULTILINE)


def _formater_date_unix(timestamp):
    """Formate un timestamp Unix en date lisible française, ou chaîne vide."""
    try:
        ts = int(timestamp or 0)
        if ts <= 0:
            return ""
        return datetime.fromtimestamp(ts).strftime("%d/%m/%Y à %H:%M")
    except (OSError, OverflowError, ValueError):
        return ""


def _lire_version_mod(dossier_mod):
    """Lit le champ version dans mod.cpp / meta.cpp si présent."""
    if not dossier_mod or not os.path.isdir(dossier_mod):
        return ""
    for nom in ("mod.cpp", "meta.cpp"):
        chemin = os.path.join(dossier_mod, nom)
        if not os.path.isfile(chemin):
            continue
        try:
            with open(chemin, "r", encoding="utf-8", errors="replace") as f:
                contenu = f.read(4096)
            correspondance = MOTIF_VERSION_MOD.search(contenu)
            if correspondance:
                return correspondance.group(1).strip()
        except OSError:
            continue
    return ""


def _calculer_taille_et_pbos(dossier_mod):
    """
    Parcourt le dossier du mod pour compter les fichiers .pbo/.bisign,
    détecter les .pbo vides (0 octet) et mesurer la taille totale sur disque.
    """
    taille_totale = 0
    nb_pbo = 0
    nb_bisign = 0
    pbos_vides = []
    pbos_sans_bisign = []

    if not dossier_mod or not os.path.isdir(dossier_mod):
        return {
            "taille_disque": 0,
            "nb_pbo": 0,
            "nb_bisign": 0,
            "pbos_vides": [],
            "pbos_sans_bisign": [],
        }

    fichiers_pbo = []
    fichiers_bisign = set()

    for racine, _dossiers, fichiers in os.walk(dossier_mod):
        for nom in fichiers:
            chemin = os.path.join(racine, nom)
            try:
                taille = os.path.getsize(chemin)
            except OSError:
                continue
            taille_totale += taille
            nom_bas = nom.lower()
            if nom_bas.endswith(".pbo"):
                nb_pbo += 1
                fichiers_pbo.append((nom, taille, os.path.normcase(chemin)))
            elif nom_bas.endswith(".bisign"):
                nb_bisign += 1
                # Une signature Arma 3 s'appelle typiquement <fichier.pbo>.<cle>.bisign
                prefixe = nom_bas.split(".pbo.", 1)[0] + ".pbo"
                fichiers_bisign.add((os.path.normcase(racine), prefixe))

    for nom, taille, chemin_norm in fichiers_pbo:
        if taille <= 0:
            pbos_vides.append(nom)
        dossier_norm = os.path.normcase(os.path.dirname(chemin_norm))
        if (dossier_norm, nom.lower()) not in fichiers_bisign:
            pbos_sans_bisign.append(nom)

    return {
        "taille_disque": taille_totale,
        "nb_pbo": nb_pbo,
        "nb_bisign": nb_bisign,
        "pbos_vides": pbos_vides,
        "pbos_sans_bisign": pbos_sans_bisign,
    }


def _formater_octets(nb_octets):
    """Formate une taille en octets de façon lisible."""
    try:
        val = float(nb_octets or 0)
    except (TypeError, ValueError):
        val = 0.0
    if val >= 1024 ** 3:
        return f"{val / (1024 ** 3):.2f} Go"
    if val >= 1024 ** 2:
        return f"{val / (1024 ** 2):.1f} Mo"
    if val >= 1024:
        return f"{val / 1024:.0f} Ko"
    return f"{int(val)} o"


def verifier_integrite_mod(
    mod_id,
    dossier_workshop,
    chemin_acf,
    interroger_steam=True,
    arma3_exe="",
):
    """
    Effectue un diagnostic complet d'un mod Workshop :
    1. Présence du dossier, meta.cpp/mod.cpp, version éventuelle, fichiers .pbo et .pbo vides.
    2. Présence des signatures .bisign (avertissement non bloquant).
    3. Cohérence taille disque vs appworkshop_107410.acf.
    4. Cohérence manifest / latest_manifest et date de MAJ lisible dans l'ACF.
    5. État direct via le client Steam (ISteamUGC::GetItemState), y compris mods privés/non listés.
    6. Interrogation forcée de l'API publique Steam Workshop (si interroger_steam=True).

    Retourne un dictionnaire structuré prêt pour l'affichage UI.
    """
    mod_id_str = str(mod_id or "").strip().lstrip("@")
    if not mod_id_str.isdigit():
        return {
            "ok": False,
            "id": mod_id_str,
            "statut_global": "erreur",
            "etat_maj": "inconnu",
            "resume": "ID Workshop invalide.",
            "reparation_recommandee": False,
            "controles": [],
        }

    dossier_mod = (
        os.path.join(dossier_workshop, mod_id_str) if dossier_workshop else ""
    )
    etat_acf = lire_etat_acf_workshop(chemin_acf) if chemin_acf else {}
    info_acf = etat_acf.get(mod_id_str, {}) if isinstance(etat_acf, dict) else {}

    controles = []
    a_erreur = False
    a_avertissement = False

    def _ajouter(label, etat, detail):
        nonlocal a_erreur, a_avertissement
        controles.append({"label": label, "etat": etat, "detail": detail})
        if etat == "err":
            a_erreur = True
        elif etat == "warn":
            a_avertissement = True

    # 1. Dossier local
    dossier_existe = bool(dossier_mod and os.path.isdir(dossier_mod))
    if dossier_existe:
        _ajouter("Dossier local", "ok", "Présent sur le disque")
    else:
        _ajouter("Dossier local", "err", "Introuvable dans le dossier Steam Workshop")

    # 2. Fichiers PBO / métadonnées / signatures / version éventuelle
    scan = _calculer_taille_et_pbos(dossier_mod)
    version_mod = _lire_version_mod(dossier_mod) if dossier_existe else ""
    if dossier_existe:
        a_meta = any(
            os.path.isfile(os.path.join(dossier_mod, nom))
            for nom in ("meta.cpp", "mod.cpp")
        )
        if a_meta:
            detail_meta = "meta.cpp / mod.cpp présent"
            if version_mod:
                detail_meta = f"Version {version_mod} · {detail_meta}"
            _ajouter("Métadonnées", "ok", detail_meta)
        else:
            _ajouter("Métadonnées", "warn", "meta.cpp et mod.cpp absents")

        if scan["nb_pbo"] <= 0:
            _ajouter("Fichiers PBO", "err", "Aucun fichier .pbo trouvé")
        elif scan["pbos_vides"]:
            apercu = ", ".join(scan["pbos_vides"][:3])
            suffixe = "…" if len(scan["pbos_vides"]) > 3 else ""
            _ajouter(
                "Fichiers PBO",
                "err",
                f"{len(scan['pbos_vides'])} fichier(s) vide(s) : {apercu}{suffixe}",
            )
        else:
            _ajouter(
                "Fichiers PBO",
                "ok",
                f"{scan['nb_pbo']} PBO intègre(s) ({_formater_octets(scan['taille_disque'])})",
            )

        if scan["nb_pbo"] > 0:
            if not scan["pbos_sans_bisign"]:
                _ajouter("Signatures (.bisign)", "ok", f"{scan['nb_bisign']} signature(s)")
            else:
                _ajouter(
                    "Signatures (.bisign)",
                    "warn",
                    f"{len(scan['pbos_sans_bisign'])} PBO sans signature .bisign",
                )

    # 3. Cohérence taille disque vs ACF
    taille_acf = int(info_acf.get("size") or 0)
    if dossier_existe and taille_acf > 0:
        ecart = abs(scan["taille_disque"] - taille_acf)
        seuil = max(1024 * 1024, int(taille_acf * 0.01))
        if ecart > seuil:
            _ajouter(
                "Taille disque / Steam",
                "warn",
                f"Disque : {_formater_octets(scan['taille_disque'])} vs Steam : {_formater_octets(taille_acf)}",
            )
        else:
            _ajouter(
                "Taille disque / Steam",
                "ok",
                f"Cohérente ({_formater_octets(taille_acf)})",
            )

    # 4. État ACF Steam (manifeste / date de MAJ / téléchargement)
    en_dl = bool(info_acf.get("en_telechargement", False))
    abonne = bool(info_acf.get("abonne", False))
    manifest_local = str(info_acf.get("manifest") or "")
    manifest_dernier = str(info_acf.get("latest_manifest") or "")
    tu_local = int(info_acf.get("timeupdated") or 0)
    tu_dernier = int(info_acf.get("latest_timeupdated") or 0)

    # 5. État direct via le client Steam (ISteamUGC::GetItemState — fonctionne aussi en privé)
    etat_maj = "inconnu"
    etat_sw = None
    ts_steamworks = 0
    if interroger_steam and arma3_exe:
        res_sw = obtenir_etat_mod_via_steamworks(arma3_exe, mod_id_str)
        if res_sw.get("ok"):
            etat_sw = res_sw
            ts_steamworks = int(res_sw.get("timestamp_steam") or 0)

    date_maj_texte = _formater_date_unix(tu_local or ts_steamworks)
    suffixe_date = f" · MAJ le {date_maj_texte}" if date_maj_texte else ""
    suffixe_version = f" · v{version_mod.lstrip('vV')}" if version_mod else ""

    if en_dl:
        _ajouter("Manifeste Steam", "warn", f"Téléchargement ou mise à jour en cours{suffixe_date}")
    elif manifest_local and manifest_dernier and manifest_local != manifest_dernier:
        _ajouter(
            "Manifeste Steam",
            "err",
            f"Décalage manifeste (local {manifest_local} ≠ Steam {manifest_dernier}){suffixe_date}",
        )
    elif tu_dernier > tu_local and tu_local > 0:
        _ajouter("Manifeste Steam", "err", f"Mise à jour Steam en attente dans l’ACF{suffixe_date}")
    elif not dossier_existe and abonne:
        _ajouter("Manifeste Steam", "warn", "Abonné sur Steam · en attente de téléchargement")
    elif manifest_local:
        _ajouter("Manifeste Steam", "ok", f"Manifeste {manifest_local}{suffixe_date}{suffixe_version}")
    else:
        _ajouter("Manifeste Steam", "warn", "Non référencé dans appworkshop_107410.acf")

    if etat_sw is not None:
        if etat_sw.get("en_telechargement") or etat_sw.get("en_attente"):
            _ajouter("Client Steam (UGC)", "warn", "Téléchargement ou mise à jour en cours dans Steam")
        elif etat_sw.get("maj_requise"):
            etat_maj = "maj_dispo"
            _ajouter("Client Steam (UGC)", "err", f"Mise à jour requise selon Steam{suffixe_date}")
        elif etat_sw.get("installe"):
            etat_maj = "a_jour"
            _ajouter("Client Steam (UGC)", "ok", f"À jour selon Steam{suffixe_date}")
        elif etat_sw.get("abonne"):
            _ajouter("Client Steam (UGC)", "warn", "Abonné mais non installé sur ce PC")
        else:
            _ajouter("Client Steam (UGC)", "warn", "Non abonné sur ce compte Steam")

    # 6. Vérification distante API Steam Workshop
    if interroger_steam:
        res_api = verifier_maj_mods({mod_id_str: tu_local}, forcer=True)
        info_api = res_api.get(mod_id_str, {}) if isinstance(res_api, dict) else {}
        etat_api = str(info_api.get("statut") or "inconnu")
        ts_steam = int(info_api.get("steam_timeupdated") or 0)
        if etat_api == "maj_dispo":
            etat_maj = "maj_dispo"
            _ajouter(
                "API Steam Workshop",
                "err",
                "Version plus récente détectée sur le Workshop",
            )
        elif etat_api == "a_jour":
            etat_maj = "a_jour"
            _ajouter("API Steam Workshop", "ok", "À jour par rapport au Workshop")
        elif ts_steam <= 0:
            if etat_sw is not None and etat_maj in ("a_jour", "maj_dispo"):
                _ajouter(
                    "API Steam Workshop",
                    "ok",
                    "Mod privé / non listé — état confirmé directement par Steam",
                )
            else:
                _ajouter(
                    "API Steam Workshop",
                    "warn",
                    "Mod non listé/privé ou API indisponible (manifeste non vérifiable publiquement)",
                )
        else:
            _ajouter("API Steam Workshop", "warn", "Comparaison locale impossible")

    if a_erreur:
        statut_global = "erreur"
        resume = "Anomalie détectée — réparation via Steam recommandée."
    elif a_avertissement:
        statut_global = "avertissement"
        resume = "Mod utilisable, mais un ou plusieurs points méritent attention."
    else:
        statut_global = "ok"
        resume = "Mod vérifié : aucun problème détecté."

    return {
        "ok": True,
        "id": mod_id_str,
        "statut_global": statut_global,
        "etat_maj": etat_maj,
        "resume": resume,
        "reparation_recommandee": a_erreur,
        "manifest_local": manifest_local,
        "manifest_dernier": manifest_dernier,
        "date_maj": date_maj_texte,
        "version_mod": version_mod,
        "nb_pbo": scan["nb_pbo"],
        "taille_disque": scan["taille_disque"],
        "controles": controles,
    }
