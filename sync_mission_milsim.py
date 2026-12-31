# -*- coding: utf-8 -*-
"""
Synchronisation automatique des missions validées & annoncées vers le serveur MILSIM en ligne (VPS Netcup).
Ne touche jamais aux profils 'dev' ni 'liberation', et laisse '@xeno_passerelle' exclusivement en -serverMod=.
"""

import argparse
import hashlib
import json
import logging
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unicodedata
import urllib.error
import urllib.request
from datetime import datetime

DOSSIER_LAUNCHER = os.path.dirname(os.path.abspath(__file__))
DOSSIER_OUTILS = os.path.dirname(DOSSIER_LAUNCHER)
CHEMIN_ENV_LOCAL = os.path.join(DOSSIER_LAUNCHER, ".env.local")

# Cible VPS Netcup (milsim uniquement)
VPS_MPMISSIONS = "/home/arma3/arma3server/mpmissions"
VPS_PROFIL_MILSIM = "/home/arma3/profils/milsim"
VPS_BACKUP_DIR = "/home/arma3/backups_missions"
VPS_SERVER_CFG = f"{VPS_PROFIL_MILSIM}/server.cfg"
VPS_ETAT_MILSIM = f"{VPS_PROFIL_MILSIM}/mission_milsim_etat.json"
VPS_ADDONS_REQUIS = f"{VPS_PROFIL_MILSIM}/mission_addons_requis.json"
VPS_CATALOGUE_MODS = f"{VPS_PROFIL_MILSIM}/catalogue_addons_workshop.json"
VPS_MODS_BASE = f"{VPS_PROFIL_MILSIM}/mods_base.txt"
VPS_MODS_ACTIFS = f"{VPS_PROFIL_MILSIM}/mods_actifs.txt"
VPS_START_SCRIPT = "/home/arma3/start_milsim.sh"

# Cibles locales historiques (conservées pour rétrocompatibilité des imports)
DOSSIER_MILSIM = r"F:\Jeux\Arma3_Serveur_Dedie\milsim"
DOSSIER_MPMISSIONS = os.path.join(DOSSIER_MILSIM, "mpmissions")
DOSSIER_SAUVEGARDES = os.path.join(DOSSIER_MPMISSIONS, "_sauvegardes")
CHEMIN_CFG_MILSIM = os.path.join(DOSSIER_MILSIM, "server.cfg")
CHEMIN_ETAT_MILSIM = os.path.join(DOSSIER_MILSIM, "mission_milsim_etat.json")

MOTIF_TEMPLATE_CFG = re.compile(
    r'^([ \t]*template\s*=\s*")([^"]*)("\s*;.*)$',
    re.IGNORECASE | re.MULTILINE,
)

log = logging.getLogger("sync_mission_milsim")


def _importer_controle_vps():
    if DOSSIER_OUTILS not in sys.path:
        sys.path.insert(0, DOSSIER_OUTILS)
    import controle_vps  # type: ignore

    return controle_vps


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


def _verifier_verrou_milsim(chemin=DOSSIER_MILSIM):
    """Garantit que le chemin cible reste strictement verrouillé sur milsim."""
    norm = chemin.replace("\\", "/").rstrip("/").lower()
    segments = [s for s in norm.split("/") if s]
    if "milsim" not in segments:
        raise RuntimeError(f"Chemin cible refusé (doit cibler milsim) : {chemin}")
    for nom_interdit in ("dev", "liberation"):
        if nom_interdit in segments:
            raise RuntimeError(f"Chemin cible interdit ({nom_interdit}) : {chemin}")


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
            "User-Agent": "GOT-SyncMilsim/2.0",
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


def remplacer_template_texte(contenu, template_nom):
    """Remplace uniquement la ligne `template = "...";` dans un contenu server.cfg."""
    nom = str(template_nom or "").strip()
    if nom.lower().endswith(".pbo"):
        nom = nom[:-4]
    if not nom or ".." in nom or not re.fullmatch(r"[a-zA-Z0-9._-]+", nom):
        raise ValueError(f"Nom de template invalide : {template_nom!r}")

    nouveau_contenu, nb_remplacements = MOTIF_TEMPLATE_CFG.subn(
        lambda m: f"{m.group(1)}{nom}{m.group(3)}",
        contenu,
        count=1,
    )
    if nb_remplacements != 1:
        raise ValueError("Ligne `template = \"...\";` introuvable dans server.cfg")
    return nouveau_contenu


def mettre_a_jour_template_cfg(chemin_cfg, template_nom, dossier_sauvegardes=DOSSIER_SAUVEGARDES):
    """Sauvegarde server.cfg puis remplace uniquement `template = "...";`."""
    if not chemin_cfg or not os.path.isfile(chemin_cfg):
        raise FileNotFoundError(f"Fichier server.cfg introuvable : {chemin_cfg}")

    with open(chemin_cfg, "r", encoding="utf-8", newline="") as f:
        contenu = f.read()

    nouveau_contenu = remplacer_template_texte(contenu, template_nom)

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


def _executer_scp_vers_vps(chemin_local, chemin_tmp_distant, timeout=90):
    cvps = _importer_controle_vps()
    cmd = ["scp", "-q", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=accept-new"]
    if os.path.exists(cvps.CHEMIN_CLE_SSH_VPS):
        cmd.extend(["-i", cvps.CHEMIN_CLE_SSH_VPS])
    if getattr(cvps, "PORT_SSH_VPS", 22) != 22:
        cmd.extend(["-P", str(cvps.PORT_SSH_VPS)])
    cmd.extend([chemin_local, f"{cvps.UTILISATEUR_SSH_VPS}@{cvps.HOTE_VPS}:{chemin_tmp_distant}"])
    drapeaux = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    res = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=timeout,
        creationflags=drapeaux,
        encoding="utf-8",
        errors="replace",
    )
    if res.returncode != 0:
        raise RuntimeError(f"Échec SCP vers VPS : {res.stderr.strip() or res.stdout.strip()}")


def _installer_fichier_vps(donnees, chemin_distant, mode="0644"):
    """Transfère des octets vers le VPS via /tmp puis déplacement atomique avec chown arma3:arma3."""
    cvps = _importer_controle_vps()
    if isinstance(donnees, str):
        donnees = donnees.encode("utf-8")

    with tempfile.NamedTemporaryFile(delete=False) as tmp:
        tmp.write(donnees)
        chemin_local = tmp.name

    nom_tmp = f"/tmp/got_milsim_{os.path.basename(chemin_local)}"
    try:
        _executer_scp_vers_vps(chemin_local, nom_tmp)
        cmd = (
            f"sudo -n install -o arma3 -g arma3 -m {shlex.quote(mode)} "
            f"{shlex.quote(nom_tmp)} {shlex.quote(chemin_distant)} && rm -f {shlex.quote(nom_tmp)}"
        )
        code, _, err = cvps._executer_ssh(cmd, timeout=20)
        if code != 0:
            raise RuntimeError(f"Échec installation distante {chemin_distant} : {err}")
    finally:
        if os.path.exists(chemin_local):
            os.remove(chemin_local)


def _lire_texte_vps(chemin_distant):
    cvps = _importer_controle_vps()
    code, out, _ = cvps._executer_ssh(f"sudo -n cat {shlex.quote(chemin_distant)} 2>/dev/null || true", timeout=15)
    return out if code == 0 else ""


def resoudre_mods_depuis_addons(addons, catalogue, mods_base):
    """
    Calcule la liste ordonnée d'IDs Workshop (@<id> excluant @xeno_passerelle) :
    - Base MilSim (mods_base)
    - Plus tout mod Workshop résolu depuis les addons[] de la mission via catalogue
    Retourne (ids_finaux, ids_ajoutes_mission, addons_non_resolus).
    """
    ids_finaux = []
    vus = set()
    for mid in mods_base:
        propre = str(mid).strip().lstrip("@")
        if re.fullmatch(r"\d+", propre) and propre not in vus:
            ids_finaux.append(propre)
            vus.add(propre)

    catalogue_lower = {
        str(k).strip().lower(): str(v).strip().lstrip("@")
        for k, v in (catalogue or {}).items()
    }
    ids_ajoutes_mission = []
    addons_non_resolus = []
    for addon in addons or []:
        nom = str(addon).strip()
        if not nom or nom.lower().startswith("a3_"):
            continue
        mid = catalogue_lower.get(nom.lower(), "")
        if re.fullmatch(r"\d+", mid):
            if mid not in vus:
                ids_finaux.append(mid)
                vus.add(mid)
                ids_ajoutes_mission.append(mid)
        else:
            addons_non_resolus.append(nom)

    return ids_finaux, ids_ajoutes_mission, addons_non_resolus


def synchroniser_mission_milsim_vps(serveur_milsim_actif=None, chemin_env=CHEMIN_ENV_LOCAL):
    """
    Synchronise la dernière mission validée & annoncée vers le VPS Netcup (milsim uniquement) :
    - Télécharge le .pbo depuis le Worker et vérifie son SHA-256.
    - Dépose le .pbo dans /home/arma3/arma3server/mpmissions/.
    - Enregistre les addons[] de la mission dans mission_addons_requis.json et met à jour mods_actifs.txt.
    - Si le service arma3-milsim est arrêté : met à jour template = dans server.cfg.
    - Si le service est actif : laisse en_attente_redemarrage=True sans couper le serveur.
    """
    _verifier_verrou_milsim(VPS_PROFIL_MILSIM)
    cvps = _importer_controle_vps()

    if serveur_milsim_actif is None:
        code, etat_svc, _ = cvps._executer_ssh("systemctl is-active arma3-milsim.service || true", timeout=10)
        serveur_milsim_actif = code == 0 and etat_svc.strip() == "active"

    meta = recuperer_meta_mission_milsim(chemin_env=chemin_env)
    if not meta:
        return {"ok": True, "statut": "aucune_mission", "telecharge": False, "cfg_maj": False}

    nom_fichier = assainir_nom_pbo(meta.get("nom_fichier", ""))
    sha_attendu = str(meta.get("sha256", "")).strip().lower()
    if not nom_fichier or not re.fullmatch(r"[a-f0-9]{64}", sha_attendu):
        return {"ok": False, "statut": "meta_invalide", "erreur": "Métadonnées de mission invalides"}

    template_nom = nom_fichier[:-4]
    addons_mission = [a for a in (meta.get("addons") or []) if isinstance(a, str) and a.strip()]

    # Vérifier SHA-256 distant si déjà présent
    chemin_pbo_vps = f"{VPS_MPMISSIONS}/{nom_fichier}"
    _, sha_out, _ = cvps._executer_ssh(
        f"sudo -n sha256sum {shlex.quote(chemin_pbo_vps)} 2>/dev/null | awk '{{print $1}}' || true",
        timeout=10,
    )
    telecharge = False
    if sha_out.strip().lower() != sha_attendu:
        url_base, token = _lire_config_api(chemin_env)
        if not url_base or not token:
            return {"ok": False, "statut": "config_manquante", "erreur": "GOT_STATUT_URL/GOT_PUSH_TOKEN manquant"}
        try:
            donnees_pbo, _ = _requete_worker(f"{url_base}/api/mission_milsim/pbo", token, timeout=60.0)
        except (urllib.error.URLError, TimeoutError, OSError) as err:
            return {"ok": False, "statut": "erreur_telechargement", "erreur": str(err)}
        sha_recu = hashlib.sha256(donnees_pbo).hexdigest().lower()
        if sha_recu != sha_attendu:
            return {
                "ok": False,
                "statut": "sha256_invalide",
                "erreur": f"SHA-256 discordant ({sha_recu} != {sha_attendu})",
            }
        _installer_fichier_vps(donnees_pbo, chemin_pbo_vps, mode="0644")
        telecharge = True

    # Fallback Linux : si le bot n'a pas fourni addons[], les extraire sur le VPS via HEMTT
    if not addons_mission:
        addons_vps = _extraire_addons_pbo_vps(cvps, chemin_pbo_vps)
        if addons_vps:
            addons_mission = addons_vps
            log.info("Addons extraits via HEMTT sur le VPS (%d entrées).", len(addons_mission))

    # Résoudre la liste de mods à partir de la base + des addons[] envoyés par la mission
    mods_base_txt = _lire_texte_vps(VPS_MODS_BASE)
    mods_base = [
        l.strip().lstrip("@")
        for l in mods_base_txt.splitlines()
        if l.strip() and not l.strip().startswith("#")
    ]
    catalogue_txt = _lire_texte_vps(VPS_CATALOGUE_MODS)
    try:
        catalogue = json.loads(catalogue_txt) if catalogue_txt.strip() else {}
    except json.JSONDecodeError:
        catalogue = {}

    ids_finaux, ids_ajoutes_mission, addons_non_resolus = resoudre_mods_depuis_addons(
        addons_mission, catalogue, mods_base
    )
    # Ajouter aussi le mod de la carte (extrait du suffixe de nom de mission, ex. .chernarus_summer.pbo)
    if "." in template_nom:
        carte_nom = template_nom.rsplit(".", 1)[-1].strip()
        if carte_nom:
            ids_finaux, ajouts_carte, _ = resoudre_mods_depuis_addons([carte_nom], catalogue, ids_finaux)
            ids_ajoutes_mission.extend(ajouts_carte)

    rapport_addons = {
        "nom_fichier": nom_fichier,
        "template": template_nom,
        "addons_mission": addons_mission,
        "mods_base": mods_base,
        "mods_ajoutes_mission": ids_ajoutes_mission,
        "mods_actifs": ids_finaux,
        "addons_non_resolus": addons_non_resolus,
        "mis_a_jour_le": datetime.now().isoformat(timespec="seconds"),
    }
    _installer_fichier_vps(
        json.dumps(rapport_addons, ensure_ascii=False, indent=2) + "\n",
        VPS_ADDONS_REQUIS,
        mode="0644",
    )

    if ids_finaux:
        contenu_mods = "\n".join(f"@{mid}" for mid in ids_finaux) + "\n"
        _installer_fichier_vps(contenu_mods, VPS_MODS_ACTIFS, mode="0644")

    # Vérifier si des mods demandés manquent sur le VPS (présence du lien symbolique @<id>)
    _, out_installes, _ = cvps._executer_ssh(
        "sudo -n ls -1 /home/arma3/arma3server/ 2>/dev/null | grep '^@' || true",
        timeout=10,
    )
    installes = {l.strip().lstrip("@") for l in out_installes.splitlines() if l.strip()}
    mods_manquants_vps = [mid for mid in ids_finaux if mid not in installes]

    telechargement_lance = False
    if mods_manquants_vps:
        telechargement_lance = lancer_telechargement_mods_vps(mods_manquants_vps)

    nouvel_etat = {
        "cible": "vps_milsim",
        "nom_fichier": nom_fichier,
        "template": template_nom,
        "sha256": sha_attendu,
        "titre": str(meta.get("titre", "")),
        "auteur": str(meta.get("auteur", "")),
        "briefing_id": str(meta.get("briefing_id", "")),
        "nb_addons": len(addons_mission),
        "mods_manquants_vps": mods_manquants_vps,
        "telechargement_lance": telechargement_lance,
        "depose_le": str(meta.get("depose_le", "")),
        "synchronise_le": datetime.now().isoformat(timespec="seconds"),
    }

    if serveur_milsim_actif:
        nouvel_etat["cfg_appliquee"] = False
        nouvel_etat["en_attente_redemarrage"] = True
        _installer_fichier_vps(json.dumps(nouvel_etat, ensure_ascii=False, indent=2) + "\n", VPS_ETAT_MILSIM)
        return {
            "ok": True,
            "statut": "en_attente_redemarrage",
            "nom_fichier": nom_fichier,
            "template": template_nom,
            "telecharge": telecharge,
            "cfg_maj": False,
            "en_attente_redemarrage": True,
            "mods_actifs_count": len(ids_finaux),
            "mods_ajoutes_mission": ids_ajoutes_mission,
            "mods_manquants_vps": mods_manquants_vps,
            "addons_non_resolus": addons_non_resolus,
        }

    # Sauvegarde server.cfg distant + mise à jour template =
    cfg_actuel = _lire_texte_vps(VPS_SERVER_CFG)
    nouveau_cfg = remplacer_template_texte(cfg_actuel, template_nom)
    horodatage = datetime.now().strftime("%Y%m%d_%H%M%S")
    cvps._executer_ssh(
        f"sudo -n mkdir -p {shlex.quote(VPS_BACKUP_DIR)} && "
        f"sudo -n cp -a {shlex.quote(VPS_SERVER_CFG)} {shlex.quote(f'{VPS_BACKUP_DIR}/server.cfg.{horodatage}.bak')}",
        timeout=15,
    )
    _installer_fichier_vps(nouveau_cfg, VPS_SERVER_CFG, mode="0644")

    nouvel_etat["cfg_appliquee"] = True
    nouvel_etat["en_attente_redemarrage"] = False
    _installer_fichier_vps(json.dumps(nouvel_etat, ensure_ascii=False, indent=2) + "\n", VPS_ETAT_MILSIM)
    return {
        "ok": True,
        "statut": "appliquee",
        "nom_fichier": nom_fichier,
        "template": template_nom,
        "telecharge": telecharge,
        "cfg_maj": True,
        "en_attente_redemarrage": False,
        "mods_actifs_count": len(ids_finaux),
        "mods_ajoutes_mission": ids_ajoutes_mission,
        "mods_manquants_vps": mods_manquants_vps,
        "addons_non_resolus": addons_non_resolus,
    }


def _extraire_addons_pbo_vps(cvps, chemin_pbo_vps):
    """Extrait addons[] d'un PBO de mission directement sur le VPS via HEMTT Linux."""
    py_script = (
        "import json, os, re, subprocess, tempfile\n"
        f"pbo = {chemin_pbo_vps!r}\n"
        "if not os.path.isfile(pbo): print('[]'); raise SystemExit(0)\n"
        "with tempfile.TemporaryDirectory(prefix='xeno_sqm_') as d:\n"
        "    sqm = os.path.join(d, 'mission.sqm')\n"
        "    r = subprocess.run(['/usr/local/bin/hemtt', 'utils', 'pbo', 'extract', pbo, 'mission.sqm', sqm], capture_output=True)\n"
        "    if r.returncode != 0 or not os.path.isfile(sqm): print('[]'); raise SystemExit(0)\n"
        "    raw = open(sqm, 'rb').read()\n"
        "    if raw[:4] == b'\\x00raP':\n"
        "        txt_path = os.path.join(d, 'mission.cpp')\n"
        "        r2 = subprocess.run(['/usr/local/bin/hemtt', 'utils', 'config', 'derapify', sqm, '-f', 'cpp', txt_path], capture_output=True)\n"
        "        if r2.returncode != 0 or not os.path.isfile(txt_path): print('[]'); raise SystemExit(0)\n"
        "        txt = open(txt_path, 'r', encoding='utf-8', errors='replace').read()\n"
        "    else:\n"
        "        txt = raw.decode('utf-8', errors='replace')\n"
        "    m = re.search(r'addons\\[\\]\\s*=\\s*\\{([^}]*)\\}\\s*;', txt, re.S | re.I)\n"
        "    addons = sorted(set(re.findall(r'\"([^\"]+)\"', m.group(1))), key=str.lower) if m else []\n"
        "    print(json.dumps(addons))\n"
    )
    cmd = f"sudo -n python3 -c {shlex.quote(py_script)}"
    code, out, _ = cvps._executer_ssh(cmd, timeout=30)
    if code != 0 or not out.strip():
        return []
    try:
        res = json.loads(out.strip().splitlines()[-1])
        return [a for a in res if isinstance(a, str) and a.strip()]
    except Exception:
        return []


def lancer_telechargement_mods_vps(ids_manquants):
    """Lance en arrière-plan sur le VPS le téléchargement SteamCMD des mods Workshop manquants."""
    ids_propres = [str(m).strip().lstrip("@") for m in ids_manquants if re.fullmatch(r"\d+", str(m).strip().lstrip("@"))]
    if not ids_propres:
        return False
    cvps = _importer_controle_vps()
    script_distant = "/home/arma3/installer_mods_milsim.sh"
    contenu_script = (
        "#!/usr/bin/env bash\n"
        "set -uo pipefail\n"
        "LOCK='/tmp/arma3_mods_download.lock'\n"
        "exec 9>\"$LOCK\"\n"
        "if ! flock -n 9; then\n"
        "  echo 'Téléchargement déjà en cours.'\n"
        "  exit 0\n"
        "fi\n"
        "trap 'rm -f \"$LOCK\"' EXIT\n"
        "WORK='/home/arma3/workshop'\n"
        "SRV='/home/arma3/arma3server'\n"
        "STEAMCMD='/home/arma3/steamcmd/steamcmd.sh'\n"
        "for ID in \"$@\"; do\n"
        "  [[ \"$ID\" =~ ^[0-9]+$ ]] || continue\n"
        "  if [[ -e \"$SRV/@$ID\" ]]; then continue; fi\n"
        "  for ESSAI in 1 2 3; do\n"
        "    echo \"--- $ID essai $ESSAI/3 $(date -Iseconds) ---\"\n"
        "    if \"$STEAMCMD\" +force_install_dir \"$WORK\" +login groupeoperationterrestre +workshop_download_item 107410 \"$ID\" validate +quit; then\n"
        "      if [[ -d \"$WORK/steamapps/workshop/content/107410/$ID\" ]]; then\n"
        "        python3 - \"$WORK/steamapps/workshop/content/107410/$ID\" <<'PY'\n"
        "import os, sys\n"
        "base = sys.argv[1]\n"
        "for root, dirs, files in os.walk(base, topdown=False):\n"
        "    for name in files:\n"
        "        low = name.lower()\n"
        "        if low.endswith(('.pbo', '.bisign', '.bikey')) and name != low:\n"
        "            src, dst = os.path.join(root, name), os.path.join(root, low)\n"
        "            if not os.path.exists(dst): os.rename(src, dst)\n"
        "    for name in dirs:\n"
        "        low = name.lower()\n"
        "        if low in ('addons', 'keys') and name != low:\n"
        "            src, dst = os.path.join(root, name), os.path.join(root, low)\n"
        "            if not os.path.exists(dst): os.rename(src, dst)\n"
        "PY\n"
        "        ln -sfn \"$WORK/steamapps/workshop/content/107410/$ID\" \"$SRV/@$ID\"\n"
        "        echo \"[LINK] @$ID créé (noms normalisés en minuscules)\"\n"
        "        break\n"
        "      fi\n"
        "    fi\n"
        "    sleep 5\n"
        "  done\n"
        "done\n"
        "echo \"=== FIN TELECHARGEMENT MODS $(date -Iseconds) ===\"\n"
    )
    _installer_fichier_vps(contenu_script, script_distant, mode="0755")
    args_str = " ".join(shlex.quote(i) for i in ids_propres)
    cmd = (
        f"nohup sudo -n -u arma3 {shlex.quote(script_distant)} {args_str} "
        f">> /home/arma3/install_mods_milsim.log 2>&1 < /dev/null &"
    )
    code, _, _ = cvps._executer_ssh(cmd, timeout=15)
    return code == 0


def synchroniser_mission_milsim(serveur_milsim_actif=False, chemin_env=CHEMIN_ENV_LOCAL):
    """Point d'entrée historique (redirige désormais vers le VPS Netcup milsim)."""
    return synchroniser_mission_milsim_vps(
        serveur_milsim_actif=serveur_milsim_actif,
        chemin_env=chemin_env,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Synchronise la mission MilSim vers le VPS Netcup.")
    parser.add_argument("--forcer-cfg", action="store_true", help="Met à jour server.cfg même sans re-tester l'état.")
    args = parser.parse_args()
    etat_actif = False if args.forcer_cfg else None
    print(json.dumps(synchroniser_mission_milsim_vps(serveur_milsim_actif=etat_actif), ensure_ascii=False, indent=2))
