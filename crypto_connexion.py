# -*- coding: utf-8 -*-
"""
Chiffrement authentifié des informations de connexion serveur (hote_public, port, mot_de_passe)
pour éviter toute exposition en clair sur l'API publique Cloudflare.

Implémentation pure bibliothèque standard Python (zéro dépendance externe) :
- Clé maîtresse 256 bits (64 caractères hexadécimaux ou base64url)
- Dérivation de deux sous-clés indépendantes (chiffrement / authentification) via HMAC-SHA256
- Chiffrement par flot CTR basé sur HMAC-SHA256 (nonce aléatoire 128 bits par message)
- Authentification Encrypt-then-MAC (HMAC-SHA256, comparaison en temps constant)

Note : la clé GOT_CONNEXION_KEY ne doit jamais être commitée dans un dépôt Git public.
Elle est lue depuis :
  1. variable d'environnement GOT_CONNEXION_KEY
  2. fichier local outils/launcher_got/.env.local (ignoré par Git)
  3. module optionnel outils/launcher_got/cle_build.py (injecté uniquement au build .exe, ignoré par Git)
"""

import base64
import hashlib
import hmac
import json
import os
import secrets
import struct

DOSSIER_LAUNCHER = os.path.dirname(os.path.abspath(__file__))
CHEMIN_ENV_LOCAL = os.path.join(DOSSIER_LAUNCHER, ".env.local")
ALGORITHME = "HMAC-SHA256-CTR-ETM"
VERSION_ENVELOPPE = 1


def _lire_cle_env_local(chemin=CHEMIN_ENV_LOCAL):
    if not os.path.isfile(chemin):
        return ""
    try:
        with open(chemin, "r", encoding="utf-8") as f:
            for ligne_brute in f:
                ligne = ligne_brute.strip()
                if not ligne or ligne.startswith("#") or "=" not in ligne:
                    continue
                cle, valeur = ligne.split("=", 1)
                if cle.strip() == "GOT_CONNEXION_KEY":
                    return valeur.strip()
    except OSError:
        return ""
    return ""


def _lire_cle_build():
    """Lit une clé éventuellement injectée au moment du build .exe (hors Git)."""
    try:
        import cle_build  # type: ignore
        return str(getattr(cle_build, "GOT_CONNEXION_KEY", "") or "").strip()
    except Exception:
        return ""


def charger_cle_connexion(chemin_env=CHEMIN_ENV_LOCAL):
    """Retourne la clé brute en bytes (32 octets), ou b'' si absente/invalide."""
    brut = (
        os.environ.get("GOT_CONNEXION_KEY", "").strip()
        or _lire_cle_env_local(chemin_env)
        or _lire_cle_build()
    )
    if not brut:
        return b""
    try:
        if len(brut) == 64:
            return bytes.fromhex(brut)
        padding = "=" * (-len(brut) % 4)
        decode = base64.urlsafe_b64decode(brut + padding)
        if len(decode) >= 16:
            return hashlib.sha256(decode).digest() if len(decode) != 32 else decode
    except (ValueError, TypeError):
        pass
    return hashlib.sha256(brut.encode("utf-8")).digest()


def generer_cle_hex():
    """Génère une nouvelle clé aléatoire de 256 bits en hexadécimal (64 car.)."""
    return secrets.token_hex(32)


def _deriver_sous_cles(cle_maitre):
    cle_enc = hmac.new(cle_maitre, b"GOT-ENC-v1", hashlib.sha256).digest()
    cle_mac = hmac.new(cle_maitre, b"GOT-MAC-v1", hashlib.sha256).digest()
    return cle_enc, cle_mac


def _flux_masque(cle_enc, nonce, taille):
    blocs = []
    compteur = 0
    restant = taille
    while restant > 0:
        entree = nonce + struct.pack(">Q", compteur)
        bloc = hmac.new(cle_enc, entree, hashlib.sha256).digest()
        blocs.append(bloc)
        compteur += 1
        restant -= len(bloc)
    return b"".join(blocs)[:taille]


def chiffrer_connexion(donnees, cle_maitre):
    """
    Chiffre un dict (hote_public, port, mot_de_passe) en enveloppe JSON-compatible.
    Retourne None si la clé est absente ou si donnees n'est pas un dict.
    """
    if not cle_maitre or not isinstance(donnees, dict):
        return None
    cle_enc, cle_mac = _deriver_sous_cles(cle_maitre)
    nonce = secrets.token_bytes(16)
    clair = json.dumps(donnees, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    masque = _flux_masque(cle_enc, nonce, len(clair))
    chiffre = bytes(a ^ b for a, b in zip(clair, masque))
    tag = hmac.new(cle_mac, nonce + chiffre, hashlib.sha256).digest()
    return {
        "v": VERSION_ENVELOPPE,
        "alg": ALGORITHME,
        "nonce": base64.urlsafe_b64encode(nonce).decode("ascii").rstrip("="),
        "data": base64.urlsafe_b64encode(chiffre).decode("ascii").rstrip("="),
        "tag": base64.urlsafe_b64encode(tag).decode("ascii").rstrip("="),
    }


def _b64_decode(texte):
    padding = "=" * (-len(texte) % 4)
    return base64.urlsafe_b64decode(texte + padding)


def dechiffrer_connexion(enveloppe, cle_maitre):
    """
    Déchiffre et authentifie une enveloppe produite par chiffrer_connexion().
    Retourne (dict_donnees, "") en cas de succès, ou (None, raison_erreur).
    """
    if not isinstance(enveloppe, dict) or not enveloppe:
        return None, "Aucune donnée chiffrée"
    if not cle_maitre:
        return None, "Clé GOT_CONNEXION_KEY absente"
    try:
        if int(enveloppe.get("v", 0)) != VERSION_ENVELOPPE:
            return None, "Version d'enveloppe non supportée"
        if enveloppe.get("alg") != ALGORITHME:
            return None, "Algorithme non supporté"
        nonce = _b64_decode(str(enveloppe["nonce"]))
        chiffre = _b64_decode(str(enveloppe["data"]))
        tag_recu = _b64_decode(str(enveloppe["tag"]))
    except Exception:
        return None, "Enveloppe chiffrée invalide"

    cle_enc, cle_mac = _deriver_sous_cles(cle_maitre)
    tag_attendu = hmac.new(cle_mac, nonce + chiffre, hashlib.sha256).digest()
    if not hmac.compare_digest(tag_recu, tag_attendu):
        return None, "Intégrité invalide (clé incorrecte ou message altéré)"

    masque = _flux_masque(cle_enc, nonce, len(chiffre))
    clair = bytes(a ^ b for a, b in zip(chiffre, masque))
    try:
        donnees = json.loads(clair.decode("utf-8"))
        if not isinstance(donnees, dict):
            return None, "Contenu déchiffré invalide"
        return donnees, ""
    except Exception:
        return None, "JSON déchiffré illisible"
