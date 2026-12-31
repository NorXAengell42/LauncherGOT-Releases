# -*- coding: utf-8 -*-
"""
Synchronisation automatique des missions validées & annoncées vers le serveur MILSIM uniquement.
Ne touche jamais aux profils 'dev' ni 'liberation'.
"""

import hashlib
import json
import logging
import os
import re
import shutil
import tempfile
import unicodedata
import urllib.error
import urllib.request
from datetime import datetime

DOSSIER_MILSIM = r"F:\Jeux\Arma3_Serveur_Dedie\milsim"
DOSSIER_MPMISSIONS = os.path.join(DOSSIER_MILSIM, "mpmissions")
DOSSIER_SAUVEGARDES = os.path.join(DOSSIER_MPMISSIONS, "_sauvegardes")
CHEMIN_CFG_MILSIM = os.path.join(DOSSIER_MILSIM, "server.cfg")
CHEMIN_ETAT_MILSIM = os.path.join(DOSSIER_MILSIM, "mission_milsim_etat.json")

DOSSIER_LAUNCHER = os.path.dirname(os.path.abspath(__file__))
CHEMIN_ENV_LOCAL = os.path.join(DOSSIER_LAUNCHER, ".env.local")

MOTIF_TEMPLATE_CFG = re.compile(
    r'^([ \t]*template\s*=\s*")([^"]*)("\s*;.*)$',
    re.IGNORECASE | re.MULTILINE,
)

log = logging.getLogger("sync_mission_milsim")


def _charger_env_local(chemin=CHEMIN_ENV_LOCAL):
    """Lit les paires CLE=VALEUR depuis .env.local."""
    vars_env = {}
    if not os.path.isfile(chemin):
        return vars_env
    try:
        with open(chemin, "r", encoding="utf-8") as f:
            for ligne_brute in f:
                ligne = ligne_brute.strip()
                if not ligne or ligne.startswith("#") or "=" not in ligne:
                    continue
                cle, valeur = ligne.split("=", 1)
                vars_env[cle.strip()] = valeur.strip()
    except OSError:
        return {}
    return vars_env


def _lire_config_api(chemin_env=CHEMIN_ENV_LOCAL):
    """Retourne (url_base_api, token) depuis l'environnement ou .env.local."""
    env_local = _charger_env_local(chemin_env)
    url_statut = (os.environ.get("GOT_STATUT_URL") or env_local.get("GOT_STATUT_URL", "")).strip()
    token = (os.environ.get("GOT_PUSH_TOKEN") or env_local.get("GOT_PUSH_TOKEN", "")).strip()
    if not url_statut:
        return "", token
    url_propre = url_statut.rstrip("/")
    if url_propre.endswith("/api/statut"):
        url_base = url_propre[: -len("/api/statut")]
    elif url_propre.endswith("/api/mission_milsim"):
        url_base = url_propre[: -len("/api/mission_milsim")]
    else:
        url_base = url_propre
    return url_base, token


def _verifier_verrou_milsim():
    """Garantit que les chemins cibles restent strictement verrouillés sur milsim."""
    dossier_norm = os.path.normpath(DOSSIER_MILSIM).lower()
    if os.path.basename(dossier_norm) != "milsim":
        raise RuntimeError(f"Chemin cible refusé (doit cibler milsim) : {DOSSIER_MILSIM}")
    for nom_interdit in ("dev", "liberation"):
        if nom_interdit in dossier_norm.split(os.sep):
            raise RuntimeError(f"Chemin cible interdit ({nom_interdit}) : {DOSSIER_MILSIM}")


def assainir_nom_pbo(nom):
    """Retourne un nom .pbo sûr ([a-zA-Z0-9._-]) ou '' si invalide."""
    if not isinstance(nom, str):
        return ""
    brut = nom.strip()
    if not brut or "/" in brut or "\\" in brut or ".." in brut or "\x00" in brut:
        return ""
    if not brut.lower().endswith(".pbo"):
        return ""

    stem = brut[:-4]
    stem_ascii = unicodedata.normalize("NFKD", stem).encode("ascii", "ignore").decode("ascii")
    stem_propre = re.sub(r"[^a-zA-Z0-9._-]", "_", stem_ascii)
    stem_propre = re.sub(r"_+", "_", stem_propre).strip("._")

    if not stem_propre or ".." in stem_propre or len(stem_propre) > 176:
        return ""
    if not re.fullmatch(r"[a-zA-Z0-9._-]+", stem_propre):
        return ""
    return f"{stem_propre}.pbo"


def _requete_worker(url, token, timeout=15.0):
    req = urllib.request.Request(
        url,
        method="GET",
        headers={
            "Authorization": f"Bearer {token}",
            "User-Agent": "GOT-SyncMilsim/1.0",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read(), resp.headers


def recuperer_meta_mission_milsim(chemin_env=CHEMIN_ENV_LOCAL, timeout=10.0):
    """Lit GET /api/mission_milsim avec GOT_STATUT_URL et GOT_PUSH_TOKEN (.env.local)."""
    url_base, token = _lire_config_api(chemin_env)
    if not url_base or not token:
        return None
    url = f"{url_base}/api/mission_milsim"
    try:
        corps, _ = _requete_worker(url, token, timeout=timeout)
        data = json.loads(corps.decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as err:
        log.warning("Impossible de lire les métadonnées mission milsim : %s", err)
        return None
    if not isinstance(data, dict) or not data.get("ok"):
        return None
    meta = data.get("meta")
    return meta if isinstance(meta, dict) else None


def _charger_etat(chemin_etat=CHEMIN_ETAT_MILSIM):
    if not os.path.isfile(chemin_etat):
        return {}
    try:
        with open(chemin_etat, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _sauvegarder_etat(etat, chemin_etat=CHEMIN_ETAT_MILSIM):
    dossier = os.path.dirname(os.path.abspath(chemin_etat))
    os.makedirs(dossier, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".etat_milsim_", suffix=".tmp", dir=dossier)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            json.dump(etat, f, ensure_ascii=False, indent=2)
        os.replace(tmp_path, chemin_etat)
    except Exception:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        raise


def mettre_a_jour_template_cfg(chemin_cfg, template_nom, dossier_sauvegardes=DOSSIER_SAUVEGARDES):
    """
    Sauvegarde server.cfg dans _sauvegardes/ avant modification et remplace uniquement
    la ligne `template = "...";`, en préservant les mots de passe et le reste intact.
    """
    if not chemin_cfg or not os.path.isfile(chemin_cfg):
        raise FileNotFoundError(f"Fichier server.cfg introuvable : {chemin_cfg}")

    nom = str(template_nom or "").strip()
    if nom.lower().endswith(".pbo"):
        nom = nom[:-4]
    if not nom or ".." in nom or not re.fullmatch(r"[a-zA-Z0-9._-]+", nom):
        raise ValueError(f"Nom de template invalide : {template_nom!r}")

    with open(chemin_cfg, "r", encoding="utf-8", newline="") as f:
        contenu = f.read()

    nouveau_contenu, nb_remplacements = MOTIF_TEMPLATE_CFG.subn(
        lambda m: f"{m.group(1)}{nom}{m.group(3)}",
        contenu,
        count=1,
    )
    if nb_remplacements != 1:
        raise ValueError(f"Ligne `template = \"...\";` introuvable dans {chemin_cfg}")

    os.makedirs(dossier_sauvegardes, exist_ok=True)
    horodatage = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    nom_bak = f"{os.path.basename(chemin_cfg)}.{horodatage}.bak"
    shutil.copy2(chemin_cfg, os.path.join(dossier_sauvegardes, nom_bak))

    dossier_cfg = os.path.dirname(os.path.abspath(chemin_cfg))
    fd, tmp_path = tempfile.mkstemp(prefix=".server_cfg_", suffix=".tmp", dir=dossier_cfg)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(nouveau_contenu)
        os.replace(tmp_path, chemin_cfg)
    except Exception:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        raise

    return True


def _sha256_fichier(chemin):
    h = hashlib.sha256()
    with open(chemin, "rb") as f:
        while True:
            bloc = f.read(65536)
            if not bloc:
                break
            h.update(bloc)
    return h.hexdigest().lower()


def synchroniser_mission_milsim(serveur_milsim_actif=False, chemin_env=CHEMIN_ENV_LOCAL):
    """
    Synchronise la dernière mission validée & annoncée sur le serveur milsim uniquement.
    - Si serveur_milsim_actif=True : télécharge le .pbo et marque en_attente_redemarrage=True
      sans toucher à server.cfg ni redémarrer le serveur.
    - Si serveur_milsim_actif=False : télécharge le .pbo (si nécessaire) et met à jour server.cfg.
    """
    _verifier_verrou_milsim()
    etat = _charger_etat(CHEMIN_ETAT_MILSIM)

    meta = recuperer_meta_mission_milsim(chemin_env=chemin_env)
    if not meta:
        return {
            "ok": True,
            "statut": "aucune_mission",
            "telecharge": False,
            "cfg_maj": False,
            "en_attente_redemarrage": bool(etat.get("en_attente_redemarrage", False)),
        }

    nom_fichier = assainir_nom_pbo(meta.get("nom_fichier", ""))
    sha_attendu = str(meta.get("sha256", "")).strip().lower()
    if not nom_fichier or not re.fullmatch(r"[a-f0-9]{64}", sha_attendu):
        return {
            "ok": False,
            "statut": "meta_invalide",
            "erreur": "Métadonnées de mission invalides",
        }

    template_nom = nom_fichier[:-4]
    chemin_pbo = os.path.join(DOSSIER_MPMISSIONS, nom_fichier)
    fichier_present_valide = (
        os.path.isfile(chemin_pbo) and _sha256_fichier(chemin_pbo) == sha_attendu
    )

    deja_meme_mission = (
        etat.get("sha256") == sha_attendu
        and etat.get("nom_fichier") == nom_fichier
        and fichier_present_valide
    )
    if deja_meme_mission and etat.get("cfg_appliquee") is True:
        return {
            "ok": True,
            "statut": "deja_appliquee",
            "nom_fichier": nom_fichier,
            "template": template_nom,
            "telecharge": False,
            "cfg_maj": False,
            "en_attente_redemarrage": False,
        }

    telecharge = False
    if not fichier_present_valide:
        url_base, token = _lire_config_api(chemin_env)
        if not url_base or not token:
            return {"ok": False, "statut": "config_manquante", "erreur": "GOT_STATUT_URL/GOT_PUSH_TOKEN manquant"}
        url_pbo = f"{url_base}/api/mission_milsim/pbo"
        try:
            donnees_pbo, _ = _requete_worker(url_pbo, token, timeout=60.0)
        except (urllib.error.URLError, TimeoutError, OSError) as err:
            return {"ok": False, "statut": "erreur_telechargement", "erreur": str(err)}

        sha_recu = hashlib.sha256(donnees_pbo).hexdigest().lower()
        if sha_recu != sha_attendu:
            return {
                "ok": False,
                "statut": "sha256_invalide",
                "erreur": f"SHA-256 discordant ({sha_recu} != {sha_attendu})",
            }

        os.makedirs(DOSSIER_MPMISSIONS, exist_ok=True)
        fd, tmp_pbo = tempfile.mkstemp(prefix=".mission_", suffix=".tmp", dir=DOSSIER_MPMISSIONS)
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(donnees_pbo)
            os.replace(tmp_pbo, chemin_pbo)
        except Exception:
            if os.path.exists(tmp_pbo):
                os.remove(tmp_pbo)
            raise
        telecharge = True

    nouvel_etat = {
        "nom_fichier": nom_fichier,
        "template": template_nom,
        "sha256": sha_attendu,
        "titre": str(meta.get("titre", "")),
        "auteur": str(meta.get("auteur", "")),
        "briefing_id": str(meta.get("briefing_id", "")),
        "depose_le": str(meta.get("depose_le", "")),
        "synchronise_le": datetime.now().isoformat(timespec="seconds"),
    }

    if serveur_milsim_actif:
        nouvel_etat["cfg_appliquee"] = False
        nouvel_etat["en_attente_redemarrage"] = True
        _sauvegarder_etat(nouvel_etat, CHEMIN_ETAT_MILSIM)
        return {
            "ok": True,
            "statut": "en_attente_redemarrage",
            "nom_fichier": nom_fichier,
            "template": template_nom,
            "telecharge": telecharge,
            "cfg_maj": False,
            "en_attente_redemarrage": True,
        }

    mettre_a_jour_template_cfg(CHEMIN_CFG_MILSIM, template_nom, DOSSIER_SAUVEGARDES)
    nouvel_etat["cfg_appliquee"] = True
    nouvel_etat["en_attente_redemarrage"] = False
    _sauvegarder_etat(nouvel_etat, CHEMIN_ETAT_MILSIM)
    return {
        "ok": True,
        "statut": "appliquee",
        "nom_fichier": nom_fichier,
        "template": template_nom,
        "telecharge": telecharge,
        "cfg_maj": True,
        "en_attente_redemarrage": False,
    }


if __name__ == "__main__":
    print(json.dumps(synchroniser_mission_milsim(serveur_milsim_actif=True), ensure_ascii=False, indent=2))
