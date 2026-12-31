# -*- coding: utf-8 -*-
"""
Récupération, mise en cache et analyse des dépendances Steam Workshop
et des images d'aperçu pour les mods Arma 3 du Launcher G.O.T.
"""

from html import unescape
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

DOSSIER_LAUNCHER = os.path.dirname(os.path.abspath(__file__))
CHEMIN_CACHE_DEPENDANCES = os.path.join(DOSSIER_LAUNCHER, "dependances_cache.json")
DOSSIER_IMAGES_MODS = os.path.join(DOSSIER_LAUNCHER, "images_mods")

URL_WORKSHOP_BASE = "https://steamcommunity.com/sharedfiles/filedetails/?id="
TTL_CACHE_SECONDES = 24 * 3600
USER_AGENT_STANDARD = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

_VERROU_CACHE = threading.RLock()
_EXTENSIONS_IMAGES_AUTORISEES = (".jpg", ".jpeg", ".png", ".webp", ".gif")

_MOTIF_DEBUT_REQUIRED = re.compile(
    r'<div\b[^>]*\bid=["\']RequiredItems["\'][^>]*>',
    re.IGNORECASE,
)
_MOTIF_BALISE_DIV = re.compile(r"<(/?)div\b[^>]*>", re.IGNORECASE)
_MOTIF_LIEN_REQUIRED = re.compile(
    r'<a\b[^>]*\bhref=["\'][^"\']*filedetails/\?id=(\d+)[^"\']*["\'][^>]*>(.*?)</a>',
    re.IGNORECASE | re.DOTALL,
)
_MOTIF_NOM_REQUIRED = re.compile(
    r'<div\b[^>]*\bclass=["\'][^"\']*\brequiredItem\b[^"\']*["\'][^>]*>(.*?)</div>',
    re.IGNORECASE | re.DOTALL,
)
_MOTIF_BALISES_HTML = re.compile(r"<[^>]+>")

_MOTIFS_IMAGES_META = (
    re.compile(
        r'<meta\b[^>]*\bproperty=["\']og:image["\'][^>]*\bcontent=["\']([^"\']+)["\']',
        re.IGNORECASE,
    ),
    re.compile(
        r'<meta\b[^>]*\bcontent=["\']([^"\']+)["\'][^>]*\bproperty=["\']og:image["\']',
        re.IGNORECASE,
    ),
    re.compile(
        r'<link\b[^>]*\brel=["\']image_src["\'][^>]*\bhref=["\']([^"\']+)["\']',
        re.IGNORECASE,
    ),
    re.compile(
        r'<link\b[^>]*\bhref=["\']([^"\']+)["\'][^>]*\brel=["\']image_src["\']',
        re.IGNORECASE,
    ),
    re.compile(
        r'<img\b[^>]*\bid=["\']previewImageMain["\'][^>]*\bsrc=["\']([^"\']+)["\']',
        re.IGNORECASE,
    ),
    re.compile(
        r'<img\b[^>]*\bsrc=["\']([^"\']+)["\'][^>]*\bid=["\']previewImageMain["\']',
        re.IGNORECASE,
    ),
)


def _lire_fichier_cache():
    """Charge le dictionnaire complet depuis dependances_cache.json."""
    if not os.path.isfile(CHEMIN_CACHE_DEPENDANCES):
        return {}
    try:
        with open(CHEMIN_CACHE_DEPENDANCES, "r", encoding="utf-8") as f:
            donnees = json.load(f)
        return donnees if isinstance(donnees, dict) else {}
    except Exception:
        return {}


def _ecrire_fichier_cache(cache):
    """Écrit dependances_cache.json de façon atomique en UTF-8 sans BOM."""
    try:
        dossier = os.path.dirname(os.path.abspath(CHEMIN_CACHE_DEPENDANCES))
        if dossier:
            os.makedirs(dossier, exist_ok=True)
        chemin_tmp = CHEMIN_CACHE_DEPENDANCES + ".tmp"
        with open(chemin_tmp, "w", encoding="utf-8") as f:
            json.dump(cache, f, indent=2, ensure_ascii=False)
        os.replace(chemin_tmp, CHEMIN_CACHE_DEPENDANCES)
        return True
    except OSError:
        return False


def _normaliser_entree_cache(mod_id_str, entree):
    """Normalise une entrée de cache en structure stricte."""
    deps_propres = []
    vus = set()
    for dep in entree.get("dependances") or []:
        if not isinstance(dep, dict):
            continue
        dep_id = str(dep.get("id") or "").strip()
        if not dep_id or not dep_id.isdigit() or dep_id in vus:
            continue
        vus.add(dep_id)
        dep_nom = str(dep.get("nom") or f"Mod {dep_id}").strip() or f"Mod {dep_id}"
        deps_propres.append({"id": dep_id, "nom": dep_nom})

    try:
        maj_cache = float(entree.get("maj_cache") or 0.0)
    except (TypeError, ValueError):
        maj_cache = 0.0

    return {
        "id": mod_id_str,
        "dependances": deps_propres,
        "image_url": str(entree.get("image_url") or "").strip(),
        "maj_cache": maj_cache,
        "ok": bool(entree.get("ok", False)),
    }


def _extraire_bloc_required_items(html_texte):
    """Extrait le contenu HTML complet du conteneur id='RequiredItems'."""
    match_debut = _MOTIF_DEBUT_REQUIRED.search(html_texte)
    if not match_debut:
        return ""

    profondeur = 1
    pos_contenu = match_debut.end()
    for balise in _MOTIF_BALISE_DIV.finditer(html_texte, pos_contenu):
        est_fermante = balise.group(1) == "/"
        profondeur += -1 if est_fermante else 1
        if profondeur == 0:
            return html_texte[pos_contenu : balise.start()]
    return html_texte[pos_contenu : pos_contenu + 16384]


def _parser_dependances_html(html_texte, mod_id_str):
    """Parse les Required Items depuis la page Steam Workshop."""
    bloc = _extraire_bloc_required_items(html_texte)
    if not bloc:
        return []

    dependances = []
    vus = set()
    for dep_id, contenu_lien in _MOTIF_LIEN_REQUIRED.findall(bloc):
        dep_id_propre = str(dep_id or "").strip()
        if not dep_id_propre or dep_id_propre == mod_id_str or dep_id_propre in vus:
            continue

        match_nom = _MOTIF_NOM_REQUIRED.search(contenu_lien)
        brut_nom = match_nom.group(1) if match_nom else contenu_lien
        texte_sans_balises = _MOTIF_BALISES_HTML.sub(" ", brut_nom)
        nom_propre = " ".join(unescape(texte_sans_balises).split())
        if not nom_propre:
            nom_propre = f"Mod {dep_id_propre}"

        vus.add(dep_id_propre)
        dependances.append({"id": dep_id_propre, "nom": nom_propre})

    return dependances


def _parser_image_url_html(html_texte):
    """Extrait l'URL de l'image d'aperçu (og:image, image_src ou previewImageMain)."""
    for motif in _MOTIFS_IMAGES_META:
        match = motif.search(html_texte)
        if not match:
            continue
        url = unescape(match.group(1) or "").strip()
        if url.startswith(("https://", "http://")):
            return url
    return ""


def _requete_http_workshop(url, timeout=10):
    """Effectue une requête HTTP GET avec en-têtes navigateur standard."""
    requete = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT_STANDARD,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "fr-FR,fr;q=0.9,en;q=0.8",
        },
    )
    with urllib.request.urlopen(requete, timeout=timeout) as reponse:
        return reponse.read(), reponse.headers


def lire_cache_dependances(mod_id, ttl=TTL_CACHE_SECONDES):
    """
    Lit instantanément le cache local sans appel réseau.
    Retourne None si l'entrée est absente, invalide ou expirée.
    """
    mod_id_str = str(mod_id or "").strip()
    if not mod_id_str:
        return None

    with _VERROU_CACHE:
        cache = _lire_fichier_cache()
        brut = cache.get(mod_id_str)

    if not isinstance(brut, dict):
        return None

    entree = _normaliser_entree_cache(mod_id_str, brut)
    if not entree["ok"] or entree["maj_cache"] <= 0:
        return None

    if ttl is not None and (time.time() - entree["maj_cache"]) > float(ttl):
        return None

    return entree


def recuperer_infos_workshop(mod_id, forcer=False, timeout=10):
    """
    Récupère les dépendances Required Items et l'image d'aperçu d'un mod
    Steam Workshop (avec cache local 24h), puis sauvegarde dans le cache.
    Retourne {"id": str, "dependances": [...], "image_url": str, "maj_cache": float, "ok": bool}.
    """
    mod_id_str = str(mod_id or "").strip()
    if not mod_id_str.isdigit():
        return {
            "id": mod_id_str,
            "dependances": [],
            "image_url": "",
            "maj_cache": time.time(),
            "ok": False,
        }

    if not forcer:
        en_cache = lire_cache_dependances(mod_id_str)
        if en_cache is not None:
            return en_cache

    url = f"{URL_WORKSHOP_BASE}{mod_id_str}"
    dependances = []
    image_url = ""
    ok = False

    try:
        brut, _entetes = _requete_http_workshop(url, timeout=timeout)
        html_texte = brut.decode("utf-8", errors="replace")
        if html_texte:
            dependances = _parser_dependances_html(html_texte, mod_id_str)
            image_url = _parser_image_url_html(html_texte)
            ok = True
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError, ValueError):
        ok = False
    except Exception:
        ok = False

    resultat = {
        "id": mod_id_str,
        "dependances": dependances,
        "image_url": image_url,
        "maj_cache": time.time(),
        "ok": ok,
    }

    with _VERROU_CACHE:
        cache = _lire_fichier_cache()
        cache[mod_id_str] = resultat
        _ecrire_fichier_cache(cache)

    return resultat


def _extension_depuis_reponse(image_url, entetes):
    """Détermine l'extension image locale depuis l'URL ou le Content-Type."""
    chemin_url = urlsplit(image_url).path
    ext = os.path.splitext(chemin_url)[1].lower()
    if ext in _EXTENSIONS_IMAGES_AUTORISEES:
        return ext

    content_type = ""
    if entetes is not None:
        content_type = str(entetes.get("Content-Type") or "").split(";")[0].strip().lower()
    correspondance = {
        "image/jpeg": ".jpg",
        "image/jpg": ".jpg",
        "image/png": ".png",
        "image/webp": ".webp",
        "image/gif": ".gif",
    }
    return correspondance.get(content_type, ".jpg")


def _trouver_image_locale(mod_id_str):
    """Retourne le chemin local d'une image déjà en cache disque, ou ''."""
    if not os.path.isdir(DOSSIER_IMAGES_MODS):
        return ""
    for ext in _EXTENSIONS_IMAGES_AUTORISEES:
        chemin = os.path.join(DOSSIER_IMAGES_MODS, f"{mod_id_str}{ext}")
        try:
            if os.path.isfile(chemin) and os.path.getsize(chemin) > 0:
                return chemin
        except OSError:
            continue
    return ""


def telecharger_image_mod(mod_id, image_url, timeout=10):
    """
    Télécharge l'image d'aperçu d'un mod dans images_mods/<mod_id>.<ext>
    avec cache disque persistant. Retourne le chemin local ou ''.
    """
    mod_id_str = str(mod_id or "").strip()
    if not mod_id_str.isdigit():
        return ""

    existant = _trouver_image_locale(mod_id_str)
    if existant:
        return existant

    url_propre = str(image_url or "").strip()
    if not url_propre.startswith(("https://", "http://")):
        return ""

    try:
        requete = urllib.request.Request(
            url_propre,
            headers={"User-Agent": USER_AGENT_STANDARD, "Accept": "image/*,*/*;q=0.8"},
        )
        with urllib.request.urlopen(requete, timeout=timeout) as reponse:
            donnees = reponse.read()
            entetes = reponse.headers
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError, ValueError):
        return ""
    except Exception:
        return ""

    if not donnees:
        return ""

    content_type = str(entetes.get("Content-Type") or "").lower() if entetes else ""
    if content_type.startswith("text/"):
        return ""

    ext = _extension_depuis_reponse(url_propre, entetes)
    chemin_cible = os.path.join(DOSSIER_IMAGES_MODS, f"{mod_id_str}{ext}")
    chemin_tmp = chemin_cible + ".tmp"

    try:
        os.makedirs(DOSSIER_IMAGES_MODS, exist_ok=True)
        with open(chemin_tmp, "wb") as f:
            f.write(donnees)
        os.replace(chemin_tmp, chemin_cible)
        return chemin_cible
    except OSError:
        if os.path.isfile(chemin_tmp):
            try:
                os.remove(chemin_tmp)
            except OSError:
                pass
        return ""


def analyser_dependances_selection(ids_actifs, ids_installes):
    """
    Analyse à partir du cache uniquement les dépendances manquantes pour
    la sélection courante. Ne réalise aucun appel réseau.

    Retourne :
    {
        "manquantes_installes": [(dep_id, dep_nom, [parents]), ...],
        "manquantes_non_installes": [(dep_id, dep_nom, [parents]), ...],
    }
    """
    actifs_ordonnes = []
    vus_actifs = set()
    for mid in ids_actifs or ():
        mid_str = str(mid or "").strip()
        if mid_str and mid_str not in vus_actifs:
            vus_actifs.add(mid_str)
            actifs_ordonnes.append(mid_str)

    set_installes = {
        str(mid or "").strip() for mid in (ids_installes or ()) if str(mid or "").strip()
    }

    manquantes_par_id = {}
    for parent_id in actifs_ordonnes:
        entree = lire_cache_dependances(parent_id)
        if not entree:
            continue
        for dep in entree.get("dependances") or []:
            dep_id = str(dep.get("id") or "").strip()
            if not dep_id or dep_id in vus_actifs:
                continue
            dep_nom = str(dep.get("nom") or f"Mod {dep_id}").strip() or f"Mod {dep_id}"
            groupe = manquantes_par_id.get(dep_id)
            if groupe is None:
                manquantes_par_id[dep_id] = {"nom": dep_nom, "parents": [parent_id]}
            else:
                if parent_id not in groupe["parents"]:
                    groupe["parents"].append(parent_id)

    manquantes_installes = []
    manquantes_non_installes = []
    for dep_id, infos in manquantes_par_id.items():
        element = (dep_id, infos["nom"], list(infos["parents"]))
        if dep_id in set_installes:
            manquantes_installes.append(element)
        else:
            manquantes_non_installes.append(element)

    return {
        "manquantes_installes": manquantes_installes,
        "manquantes_non_installes": manquantes_non_installes,
    }
