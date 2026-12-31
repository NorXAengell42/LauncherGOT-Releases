# -*- coding: utf-8 -*-
"""
Identité matérielle stable (hashée SHA-256 localement) et gestion de
l'activation en ligne de l'appareil auprès du Worker Cloudflare G.O.T.
Aucune donnée personnelle brute (ni UUID, ni MachineGuid, ni MAC) ne quitte le PC.
"""

import hashlib
import json
import os
import secrets
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

try:
    import winreg
except ImportError:
    winreg = None

_CACHE_EMPREINTE = None


def _dossier_donnees_appareil():
    if getattr(sys, "frozen", False):
        base = os.environ.get("LOCALAPPDATA") or os.path.dirname(sys.executable)
        dossier = os.path.join(base, "LauncherGOT")
        os.makedirs(dossier, exist_ok=True)
        return dossier
    return os.path.dirname(os.path.abspath(__file__))


def chemin_etat_appareil():
    return os.path.join(_dossier_donnees_appareil(), "appareil_local.json")


def _url_base_api(url_statut):
    brut = str(url_statut or "").strip()
    if not brut:
        return ""
    p = urllib.parse.urlsplit(brut)
    if not p.scheme or not p.netloc:
        return ""
    return f"{p.scheme}://{p.netloc}"


def _lire_machine_guid():
    if winreg is None:
        return ""
    try:
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"SOFTWARE\Microsoft\Cryptography",
            0,
            winreg.KEY_READ | winreg.KEY_WOW64_64KEY,
        ) as cle:
            val, _ = winreg.QueryValueEx(cle, "MachineGuid")
            return str(val or "").strip()
    except OSError:
        return ""


def _lire_uuid_carte_mere():
    try:
        creationflags = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW
        res = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                "(Get-CimInstance -ClassName Win32_ComputerSystemProduct).UUID",
            ],
            capture_output=True,
            text=True,
            timeout=5,
            creationflags=creationflags,
        )
        if res.returncode == 0:
            uuid_str = (res.stdout or "").strip()
            if uuid_str and uuid_str.upper() not in (
                "FFFFFFFF-FFFF-FFFF-FFFF-FFFFFFFFFFFF",
                "00000000-0000-0000-0000-000000000000",
            ):
                return uuid_str
    except Exception:
        pass
    return ""


def calculer_empreinte_materielle():
    """
    Retourne (empreinte_sha256_hex, code_court) à partir de :
    - HKLM\\SOFTWARE\\Microsoft\\Cryptography\\MachineGuid (change à la réinstallation Windows)
    - Win32_ComputerSystemProduct.UUID (change au changement de carte mère/PC)
    Ne dépend ni de l'IP ni de l'adresse MAC (stable Wi-Fi / Ethernet / VPN).
    """
    global _CACHE_EMPREINTE
    if _CACHE_EMPREINTE is not None:
        return _CACHE_EMPREINTE

    guid = _lire_machine_guid()
    uuid_bios = _lire_uuid_carte_mere()
    brut = f"GOT-HW-v1|{guid}|{uuid_bios}"
    if not guid and not uuid_bios:
        brut = f"GOT-HW-FALLBACK-v1|{os.environ.get('COMPUTERNAME', 'PC')}"
    hash_hex = hashlib.sha256(brut.encode("utf-8")).hexdigest()
    code_court = f"{hash_hex[:4].upper()}-{hash_hex[4:8].upper()}"
    _CACHE_EMPREINTE = (hash_hex, code_court)
    return _CACHE_EMPREINTE


def charger_etat_appareil():
    chemin = chemin_etat_appareil()
    if not os.path.isfile(chemin):
        return {}
    try:
        with open(chemin, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def sauvegarder_etat_appareil(etat):
    chemin = chemin_etat_appareil()
    try:
        with open(chemin, "w", encoding="utf-8") as f:
            json.dump(etat, f, indent=2, ensure_ascii=False)
        return True
    except OSError:
        return False


def _requete_json(url, method="GET", body=None, headers=None, timeout=6.0):
    entetes = {"User-Agent": "LauncherGOT/3.2"}
    if headers:
        entetes.update(headers)
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        entetes["Content-Type"] = "application/json; charset=utf-8"
    req = urllib.request.Request(url, data=data, headers=entetes, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            brut = resp.read().decode("utf-8", errors="replace")
            return resp.status, json.loads(brut) if brut else {}
    except urllib.error.HTTPError as exc:
        try:
            brut = exc.read().decode("utf-8", errors="replace")
            charge = json.loads(brut) if brut else {}
        except Exception:
            charge = {}
        return exc.code, charge
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        return 0, {"ok": False, "erreur": str(exc)}


def demander_activation(url_statut, profil_arma, version_launcher=""):
    """Envoie (ou réouvre) une demande d'activation au Worker Cloudflare."""
    base = _url_base_api(url_statut)
    if not base:
        return {"ok": False, "statut": "non_configure", "erreur": "URL serveur invalide"}

    empreinte_hash, empreinte_courte = calculer_empreinte_materielle()
    etat = charger_etat_appareil()
    secret_demande = str(etat.get("secret_demande") or "").strip()
    if len(secret_demande) < 24:
        secret_demande = secrets.token_hex(24)

    code, data = _requete_json(
        f"{base}/api/activation/demander",
        method="POST",
        body={
            "profil_arma": str(profil_arma or "Inconnu").strip() or "Inconnu",
            "empreinte_hash": empreinte_hash,
            "empreinte_courte": empreinte_courte,
            "version_launcher": str(version_launcher or "").strip(),
            "secret_demande": secret_demande,
        },
    )
    if code in (200, 201) and isinstance(data, dict) and data.get("ok"):
        etat["request_id"] = data.get("request_id", "")
        etat["secret_demande"] = secret_demande
        etat["empreinte_hash"] = empreinte_hash
        etat["empreinte_courte"] = data.get("empreinte_courte", empreinte_courte)
        etat["statut"] = data.get("statut", "en_attente")
        if etat["statut"] != "approuve":
            etat["jeton_appareil"] = ""
        sauvegarder_etat_appareil(etat)
        return {
            "ok": True,
            "statut": etat["statut"],
            "request_id": etat["request_id"],
            "empreinte_courte": etat["empreinte_courte"],
            "retry_after": int(data.get("retry_after") or 0),
            "message": data.get("message", "Demande envoyée. En attente de validation."),
        }
    if code == 403 and isinstance(data, dict) and data.get("statut") == "banni":
        etat["statut"] = "banni"
        etat["jeton_appareil"] = ""
        etat["empreinte_courte"] = data.get("empreinte_courte", empreinte_courte)
        sauvegarder_etat_appareil(etat)
        return {
            "ok": False,
            "statut": "banni",
            "empreinte_courte": etat["empreinte_courte"],
            "retry_after": 0,
            "erreur": data.get("erreur") or "Cet appareil a été banni par un administrateur.",
        }
    return {
        "ok": False,
        "statut": (data.get("statut") if isinstance(data, dict) else None) or etat.get("statut", "non_active"),
        "empreinte_courte": empreinte_courte,
        "retry_after": int((data.get("retry_after") if isinstance(data, dict) else 0) or 0),
        "erreur": (data.get("erreur") if isinstance(data, dict) else "") or f"Erreur HTTP {code}",
    }


def verifier_statut_activation(url_statut):
    """
    Vérifie l'état de l'activation auprès du Worker.
    Récupère automatiquement le jeton_appareil unique dès que l'admin valide.
    """
    base = _url_base_api(url_statut)
    empreinte_hash, empreinte_courte = calculer_empreinte_materielle()
    etat = charger_etat_appareil()
    request_id = str(etat.get("request_id") or "").strip()
    secret_demande = str(etat.get("secret_demande") or "").strip()

    if not request_id or not secret_demande:
        return {
            "ok": True,
            "statut": "non_active",
            "empreinte_courte": empreinte_courte,
            "a_jeton": False,
        }

    # Si l'empreinte a changé (changement de PC / réinstallation Windows), on rebloque immédiatement
    ancienne_emp = str(etat.get("empreinte_hash") or "").strip()
    if ancienne_emp and ancienne_emp != empreinte_hash:
        etat["statut"] = "non_active"
        etat["jeton_appareil"] = ""
        etat["request_id"] = ""
        etat["secret_demande"] = ""
        etat["empreinte_hash"] = empreinte_hash
        etat["empreinte_courte"] = empreinte_courte
        sauvegarder_etat_appareil(etat)
        return {
            "ok": True,
            "statut": "non_active",
            "empreinte_courte": empreinte_courte,
            "a_jeton": False,
            "message": "Matériel modifié : une nouvelle activation est requise.",
        }

    if not base:
        return {
            "ok": False,
            "statut": etat.get("statut", "non_active"),
            "empreinte_courte": empreinte_courte,
            "a_jeton": bool(etat.get("jeton_appareil")),
        }

    code, data = _requete_json(
        f"{base}/api/activation/statut",
        method="GET",
        headers={
            "X-Request-Id": request_id,
            "X-Request-Secret": secret_demande,
        },
    )
    if code == 200 and isinstance(data, dict) and data.get("ok"):
        statut = data.get("statut", "non_active")
        etat["statut"] = statut
        etat["empreinte_courte"] = data.get("empreinte_courte", empreinte_courte)
        jeton_recu = str(data.get("jeton_appareil") or "").strip()
        if jeton_recu:
            etat["jeton_appareil"] = jeton_recu
        elif statut in ("refuse", "revoque", "banni"):
            etat["jeton_appareil"] = ""
        sauvegarder_etat_appareil(etat)
        return {
            "ok": True,
            "statut": statut,
            "request_id": request_id,
            "empreinte_courte": etat["empreinte_courte"],
            "a_jeton": bool(etat.get("jeton_appareil")),
        }
    if code in (401, 403, 404):
        etat["statut"] = "non_active"
        etat["jeton_appareil"] = ""
        sauvegarder_etat_appareil(etat)
        return {
            "ok": True,
            "statut": "non_active",
            "empreinte_courte": empreinte_courte,
            "a_jeton": False,
        }
    return {
        "ok": False,
        "statut": etat.get("statut", "non_active"),
        "empreinte_courte": empreinte_courte,
        "a_jeton": bool(etat.get("jeton_appareil")),
        "erreur": (data.get("erreur") if isinstance(data, dict) else "") or f"Erreur HTTP {code}",
    }


def recuperer_connexion_serveur(url_statut, serveur_id):
    """
    Récupère les informations privées de connexion (hote_public, port, mot_de_passe)
    uniquement si l'appareil est activé côté serveur.
    """
    base = _url_base_api(url_statut)
    etat = charger_etat_appareil()
    jeton = str(etat.get("jeton_appareil") or "").strip()
    empreinte_hash, _ = calculer_empreinte_materielle()
    if not base or not jeton:
        return None, 401, "Appareil non activé."

    sid = urllib.parse.quote(str(serveur_id or "").strip())
    code, data = _requete_json(
        f"{base}/api/connexion?serveur={sid}",
        method="GET",
        headers={
            "Authorization": f"Bearer {jeton}",
            "X-Empreinte-Hash": empreinte_hash,
        },
    )
    if code == 200 and isinstance(data, dict) and data.get("ok"):
        return (
            {
                "hote_public": str(data.get("hote_public") or "").strip(),
                "port": int(data.get("port") or 2302),
                "mot_de_passe": str(data.get("mot_de_passe") or ""),
                "file_patching": bool(data.get("file_patching")),
                "source": "worker_authentifie",
            },
            200,
            "",
        )
    if code == 403:
        etat["statut"] = "revoque"
        etat["jeton_appareil"] = ""
        sauvegarder_etat_appareil(etat)
    return None, code, (data.get("erreur") if isinstance(data, dict) else "") or f"HTTP {code}"
