# -*- coding: utf-8 -*-
"""
Publication asynchrone du statut serveur vers le Worker Cloudflare G.O.T.
Utilisé côté serveur par panneau_serveur.py uniquement.
Les secrets (GOT_PUSH_TOKEN) sont lus depuis outils/launcher_got/.env.local
et ne sont jamais codés en dur dans le dépôt.
"""

import json
import os
import re
import threading
import time
import urllib.error
import urllib.request

from crypto_connexion import charger_cle_connexion, chiffrer_connexion
from detection_steam import (
    lire_etat_acf_workshop,
    trouver_bibliotheques_steam,
    trouver_workshop_arma3,
)

DOSSIER_LAUNCHER = os.path.dirname(os.path.abspath(__file__))
CHEMIN_ENV_LOCAL = os.path.join(DOSSIER_LAUNCHER, ".env.local")
DOSSIER_SERVEUR_MULTI = os.path.normpath(
    os.path.join(DOSSIER_LAUNCHER, "..", "..", "serveur_multi")
)
MOTIF_PASSWORD_CFG = re.compile(r'^\s*password\s*=\s*"([^"]*)"\s*;', re.IGNORECASE | re.MULTILINE)
DUREE_CACHE_IP_S = 900.0

CORRESPONDANCE_NOM_PROFIL = {
    "dev": "dev",
    "Dev": "dev",
    "milsim": "milsim",
    "Milsim": "milsim",
    "liberation": "liberation",
    "Libération": "liberation",
}

LIBELLES_PROFILS = {
    "dev": "GOT Dev (Local)",
    "milsim": "GOT MilSim (Local)",
    "liberation": "GOT Libération (Local)",
}


def charger_env_local(chemin=CHEMIN_ENV_LOCAL):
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


def _extraire_id_workshop(entree):
    texte = str(entree).strip().rstrip("\\/")
    for morceau in reversed(texte.replace("/", "\\").split("\\")):
        if morceau.isdigit() and len(morceau) >= 6:
            return morceau
    return texte if texte.isdigit() else ""


def _lire_password_cfg(chemin_cfg):
    """Lit uniquement le champ password joueur (jamais passwordAdmin) d'un server.cfg."""
    if not chemin_cfg or not os.path.isfile(chemin_cfg):
        return ""
    try:
        with open(chemin_cfg, "r", encoding="utf-8", errors="replace") as f:
            contenu = f.read()
    except OSError:
        return ""
    match = MOTIF_PASSWORD_CFG.search(contenu)
    return match.group(1) if match else ""


def _detecter_ip_publique(timeout=4.0):
    """Récupère l'IP publique de la machine serveur (repli si GOT_HOTE_PUBLIC absent)."""
    for url in ("https://api.ipify.org", "https://ifconfig.me/ip"):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "GOT-PanneauServeur/1.0"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                ip = resp.read().decode("utf-8", errors="ignore").strip()
            if ip and len(ip) <= 64 and ("." in ip or ":" in ip):
                return ip
        except (urllib.error.URLError, TimeoutError, OSError):
            continue
    return ""


def charger_manifeste_profil_serveur(profil_id):
    """Lit serveur_profil_<id>.json pour construire la liste distante des mods et infos de connexion."""
    pid = CORRESPONDANCE_NOM_PROFIL.get(str(profil_id or "").strip(), "")
    if not pid:
        return {
            "profil_id": "",
            "profil_nom": "",
            "port": 2302,
            "file_patching": False,
            "mot_de_passe": "",
            "chemin_config": "",
            "mods_workshop": [],
            "mods_locaux": [],
        }

    chemin = os.path.join(DOSSIER_SERVEUR_MULTI, f"serveur_profil_{pid}.json")
    if not os.path.isfile(chemin):
        return {
            "profil_id": pid,
            "profil_nom": LIBELLES_PROFILS.get(pid, pid),
            "port": 2312 if pid == "dev" else 2302,
            "file_patching": pid == "dev",
            "mot_de_passe": "",
            "chemin_config": "",
            "mods_workshop": [],
            "mods_locaux": [],
        }

    try:
        with open(chemin, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        data = {}

    etat_acf = {}
    try:
        bibliotheques = trouver_bibliotheques_steam()
        _, chemin_acf = trouver_workshop_arma3(bibliotheques)
        if chemin_acf and os.path.isfile(chemin_acf):
            etat_acf = lire_etat_acf_workshop(chemin_acf)
    except Exception:
        etat_acf = {}

    mods_ws = []
    for entree in data.get("mods_workshop", []):
        mod_id = _extraire_id_workshop(entree)
        if mod_id:
            info_acf = etat_acf.get(mod_id, {}) if isinstance(etat_acf, dict) else {}
            try:
                tu = int(info_acf.get("timeupdated") or 0)
            except (TypeError, ValueError):
                tu = 0
            try:
                tu_latest = int(info_acf.get("latest_timeupdated") or 0)
            except (TypeError, ValueError):
                tu_latest = 0
            mods_ws.append({
                "id": mod_id,
                "nom": "",
                "timeupdated_min": max(tu, tu_latest, 0),
                "obligatoire": True,
            })

    mods_locaux = [
        os.path.basename(os.path.dirname(os.path.dirname(str(p).rstrip("\\/"))))
        or os.path.basename(str(p))
        for p in data.get("mods_locaux", [])
        if isinstance(p, str) and p.strip()
    ]

    chemin_cfg = str(data.get("config", "") or "").strip()

    return {
        "profil_id": pid,
        "profil_nom": LIBELLES_PROFILS.get(pid, pid),
        "port": int(data.get("port", 2312 if pid == "dev" else 2302)),
        "file_patching": bool(data.get("file_patching", False)),
        "mot_de_passe": _lire_password_cfg(chemin_cfg),
        "chemin_config": chemin_cfg,
        "mods_workshop": mods_ws,
        "mods_locaux": mods_locaux,
    }


class PublieurStatutGOT:
    """Pousse le statut serveur vers Cloudflare uniquement lorsqu'il change."""

    def __init__(self, chemin_env=CHEMIN_ENV_LOCAL):
        self.chemin_env = chemin_env
        self._dernier_hash = None
        self._en_cours = False
        self._verrou = threading.Lock()
        self._cache_profils = {}
        self._ip_publique_cache = ""
        self._ip_publique_ts = 0.0

    def _lire_config(self):
        env_local = charger_env_local(self.chemin_env)
        url = os.environ.get("GOT_STATUT_URL") or env_local.get("GOT_STATUT_URL", "")
        token = os.environ.get("GOT_PUSH_TOKEN") or env_local.get("GOT_PUSH_TOKEN", "")
        hote_cfg = os.environ.get("GOT_HOTE_PUBLIC") or env_local.get("GOT_HOTE_PUBLIC", "")
        cle_connexion = charger_cle_connexion(self.chemin_env)
        return url.strip(), token.strip(), hote_cfg.strip(), cle_connexion

    def _profil_cache(self, profil_id):
        pid = CORRESPONDANCE_NOM_PROFIL.get(str(profil_id or "").strip(), "")
        if not pid:
            return charger_manifeste_profil_serveur("")
        chemin = os.path.join(DOSSIER_SERVEUR_MULTI, f"serveur_profil_{pid}.json")
        mtime = 0
        try:
            mtime = os.path.getmtime(chemin)
        except OSError:
            pass
        existant = self._cache_profils.get(pid)
        if existant and existant[0] == mtime:
            data = dict(existant[1])
            data["mot_de_passe"] = _lire_password_cfg(data.get("chemin_config", ""))
            return data
        data = charger_manifeste_profil_serveur(pid)
        self._cache_profils[pid] = (mtime, data)
        return data

    def _resoudre_hote_public(self, hote_explicite, hote_cfg):
        if hote_explicite:
            return hote_explicite
        if hote_cfg:
            return hote_cfg
        maintenant = time.monotonic()
        if self._ip_publique_cache and (maintenant - self._ip_publique_ts) < DUREE_CACHE_IP_S:
            return self._ip_publique_cache
        ip = _detecter_ip_publique()
        if ip:
            self._ip_publique_cache = ip
            self._ip_publique_ts = maintenant
        return self._ip_publique_cache

    def construire_payload(
        self,
        serveur_arma_actif,
        etat_mission_arma,
        profil_detecte,
        serveur_tfrs_actif,
        joueurs_arma,
        joueurs_tfar,
        message_info="",
        hote_public="",
        cle_connexion=b"",
        inclure_chiffrement=True,
        visible_launcher=True,
    ):
        """Construit le dict JSON envoyé à POST /api/statut (avec champs privés stockés côté Worker)."""
        info_profil = self._profil_cache(profil_detecte) if serveur_arma_actif else self._profil_cache("")
        if not serveur_arma_actif:
            etat = "hors_ligne"
        elif etat_mission_arma == "pret":
            etat = "en_ligne"
        else:
            etat = "demarrage"

        liste_arma = sorted(
            [str(nom) for nom in (joueurs_arma or {}).keys() if str(nom).strip()]
        )
        liste_tfar = sorted(
            [str(nom) for nom in (joueurs_tfar or {}).keys() if str(nom).strip()]
        )

        hote_net = str(hote_public or "").strip()
        port_net = info_profil["port"]
        mdp_net = str(info_profil.get("mot_de_passe") or "")

        bloc_connexion = None
        if serveur_arma_actif and cle_connexion:
            bloc_clair = {
                "hote_public": hote_net,
                "port": port_net,
                "mot_de_passe": mdp_net,
            }
            bloc_connexion = chiffrer_connexion(bloc_clair, cle_connexion) if inclure_chiffrement else bloc_clair

        return {
            "version_api": 3,
            "serveur_id": "local",
            "origine": "local",
            "etat": etat,
            "en_ligne": etat == "en_ligne",
            "visible_launcher": bool(visible_launcher),
            "profil_id": info_profil["profil_id"],
            "profil_nom": info_profil["profil_nom"],
            "port": port_net,
            "hote_public": hote_net,
            "mot_de_passe": mdp_net,
            "connexion_chiffree": bloc_connexion,
            "file_patching": info_profil["file_patching"],
            "mods_workshop": info_profil["mods_workshop"],
            "mods_locaux": info_profil["mods_locaux"],
            "joueurs_arma": liste_arma,
            "joueurs_tfar": liste_tfar,
            "tfrs_actif": bool(serveur_tfrs_actif),
            "message_info": str(message_info or "").strip(),
        }

    def publier_si_change(
        self,
        serveur_arma_actif,
        etat_mission_arma,
        profil_detecte,
        serveur_tfrs_actif,
        joueurs_arma,
        joueurs_tfar,
        message_info="",
        hote_public="",
        forcer=False,
        visible_launcher=True,
    ):
        """Publie en arrière-plan si le payload (clair) diffère du dernier envoyé."""
        url, token, hote_cfg, cle_connexion = self._lire_config()
        if not url or not token:
            return False

        hote_explicite = str(hote_public or "").strip()
        hote_pour_signature = hote_explicite or hote_cfg or self._ip_publique_cache

        payload_signature = self.construire_payload(
            serveur_arma_actif=serveur_arma_actif,
            etat_mission_arma=etat_mission_arma,
            profil_detecte=profil_detecte,
            serveur_tfrs_actif=serveur_tfrs_actif,
            joueurs_arma=joueurs_arma,
            joueurs_tfar=joueurs_tfar,
            message_info=message_info,
            hote_public=hote_pour_signature,
            cle_connexion=cle_connexion,
            inclure_chiffrement=False,
            visible_launcher=visible_launcher,
        )
        signature = json.dumps(payload_signature, sort_keys=True, ensure_ascii=False)

        with self._verrou:
            if not forcer and signature == self._dernier_hash:
                return False
            if self._en_cours:
                return False
            self._en_cours = True

        def _envoyer():
            succes = False
            sig_finale = signature
            try:
                hote_final = self._resoudre_hote_public(hote_explicite, hote_cfg) if serveur_arma_actif else ""
                payload_envoi = self.construire_payload(
                    serveur_arma_actif=serveur_arma_actif,
                    etat_mission_arma=etat_mission_arma,
                    profil_detecte=profil_detecte,
                    serveur_tfrs_actif=serveur_tfrs_actif,
                    joueurs_arma=joueurs_arma,
                    joueurs_tfar=joueurs_tfar,
                    message_info=message_info,
                    hote_public=hote_final,
                    cle_connexion=cle_connexion,
                    inclure_chiffrement=True,
                    visible_launcher=visible_launcher,
                )
                payload_sig_finale = self.construire_payload(
                    serveur_arma_actif=serveur_arma_actif,
                    etat_mission_arma=etat_mission_arma,
                    profil_detecte=profil_detecte,
                    serveur_tfrs_actif=serveur_tfrs_actif,
                    joueurs_arma=joueurs_arma,
                    joueurs_tfar=joueurs_tfar,
                    message_info=message_info,
                    hote_public=hote_final,
                    cle_connexion=cle_connexion,
                    inclure_chiffrement=False,
                    visible_launcher=visible_launcher,
                )
                sig_finale = json.dumps(payload_sig_finale, sort_keys=True, ensure_ascii=False)
                corps = json.dumps(payload_envoi, ensure_ascii=False).encode("utf-8")
                req = urllib.request.Request(
                    url,
                    data=corps,
                    method="POST",
                    headers={
                        "Content-Type": "application/json; charset=utf-8",
                        "Authorization": f"Bearer {token}",
                        "User-Agent": "GOT-PanneauServeur/1.1",
                    },
                )
                with urllib.request.urlopen(req, timeout=5) as resp:
                    succes = 200 <= resp.status < 300
            except (urllib.error.URLError, TimeoutError, OSError):
                succes = False
            finally:
                with self._verrou:
                    if succes:
                        self._dernier_hash = sig_finale
                    self._en_cours = False

        threading.Thread(target=_envoyer, daemon=True).start()
        return True


# ==================== ADMINISTRATION ACTIVATIONS & PUSH MAJ ====================

def _base_et_token_admin(chemin_env=CHEMIN_ENV_LOCAL):
    env_local = charger_env_local(chemin_env)
    url = (os.environ.get("GOT_STATUT_URL") or env_local.get("GOT_STATUT_URL", "")).strip()
    token = (os.environ.get("GOT_PUSH_TOKEN") or env_local.get("GOT_PUSH_TOKEN", "")).strip()
    if not url or not token:
        return "", ""
    from urllib.parse import urlsplit
    p = urlsplit(url)
    if not p.scheme or not p.netloc:
        return "", ""
    return f"{p.scheme}://{p.netloc}", token


def _appel_admin_json(route, method="GET", body=None, timeout=6.0):
    base, token = _base_et_token_admin()
    if not base or not token:
        return False, {"erreur": "Configuration Cloudflare (.env.local) manquante."}
    headers = {
        "Authorization": f"Bearer {token}",
        "User-Agent": "GOT-PanneauServeur/1.2",
    }
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json; charset=utf-8"
    req = urllib.request.Request(f"{base}{route}", data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            brut = resp.read().decode("utf-8", errors="replace")
            return True, json.loads(brut) if brut else {}
    except urllib.error.HTTPError as exc:
        try:
            brut = exc.read().decode("utf-8", errors="replace")
            return False, json.loads(brut) if brut else {"erreur": f"HTTP {exc.code}"}
        except Exception:
            return False, {"erreur": f"HTTP {exc.code}"}
    except Exception as exc:
        return False, {"erreur": str(exc)}


def lister_activations_admin():
    """Retourne (ok, liste_ou_erreur) depuis GET /api/admin/activations."""
    ok, data = _appel_admin_json("/api/admin/activations", method="GET")
    if ok and isinstance(data, dict) and data.get("ok"):
        return True, data.get("activations", [])
    return False, (data.get("erreur") if isinstance(data, dict) else "Erreur inconnue")


def decider_activation_admin(request_id, action):
    """Exécute valider / refuser / revoquer / bannir / debannir / supprimer sur une demande d'activation."""
    return _appel_admin_json(
        "/api/admin/activations/decider",
        method="POST",
        body={"request_id": str(request_id), "action": str(action)},
    )


def notifier_maj_launcher_admin(version, notes=""):
    """Diffuse instantanément une notification de MàJ launcher via WebSocket."""
    return _appel_admin_json(
        "/api/admin/notifier_maj",
        method="POST",
        body={"version": str(version).strip(), "notes": str(notes).strip()},
    )
