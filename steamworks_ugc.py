# -*- coding: utf-8 -*-
"""
Appel direct à l'API Steamworks UGC (ISteamUGC::DownloadItem) via steam_api64.dll
fournie avec Arma 3, afin de retélécharger / réparer un mod Workshop précis
directement dans Steam — sans ouvrir la page du mod ni valider tout le jeu.
"""

import ctypes
import os
import threading
import time

APP_ID_ARMA3 = "107410"

# Masques EItemState (Steamworks SDK)
ITEM_STATE_NONE = 0
ITEM_STATE_SUBSCRIBED = 1
ITEM_STATE_LEGACY_ITEM = 2
ITEM_STATE_INSTALLED = 4
ITEM_STATE_NEEDS_UPDATE = 8
ITEM_STATE_DOWNLOADING = 16
ITEM_STATE_DOWNLOAD_PENDING = 32

_VERROU_STEAMWORKS = threading.Lock()


def trouver_steam_api64(arma3_exe):
    """Retourne le chemin de steam_api64.dll à côté d'arma3_x64.exe."""
    if not arma3_exe:
        return ""
    candidat = os.path.join(os.path.dirname(arma3_exe), "steam_api64.dll")
    return candidat if os.path.isfile(candidat) else ""


def _configurer_signatures(lib):
    """Configure explicitement les signatures ctypes des fonctions Steamworks utilisées."""
    has_flat = hasattr(lib, "SteamAPI_InitFlat")
    if has_flat:
        lib.SteamAPI_InitFlat.argtypes = [ctypes.c_char_p]
        lib.SteamAPI_InitFlat.restype = ctypes.c_int
    elif hasattr(lib, "SteamAPI_Init"):
        lib.SteamAPI_Init.argtypes = []
        lib.SteamAPI_Init.restype = ctypes.c_bool

    lib.SteamAPI_Shutdown.argtypes = []
    lib.SteamAPI_Shutdown.restype = None

    lib.SteamAPI_RunCallbacks.argtypes = []
    lib.SteamAPI_RunCallbacks.restype = None

    # Prendre la version SteamUGC disponible la plus récente exportée par la DLL
    fn_ugc = None
    for nom in ("SteamAPI_SteamUGC_v020", "SteamAPI_SteamUGC_v019", "SteamAPI_SteamUGC_v018", "SteamAPI_SteamUGC_v017"):
        if hasattr(lib, nom):
            fn_ugc = getattr(lib, nom)
            fn_ugc.argtypes = []
            fn_ugc.restype = ctypes.c_void_p
            break

    lib.SteamAPI_ISteamUGC_GetItemState.argtypes = [ctypes.c_void_p, ctypes.c_uint64]
    lib.SteamAPI_ISteamUGC_GetItemState.restype = ctypes.c_uint32

    lib.SteamAPI_ISteamUGC_DownloadItem.argtypes = [
        ctypes.c_void_p,
        ctypes.c_uint64,
        ctypes.c_bool,
    ]
    lib.SteamAPI_ISteamUGC_DownloadItem.restype = ctypes.c_bool

    if hasattr(lib, "SteamAPI_ISteamUGC_SubscribeItem"):
        lib.SteamAPI_ISteamUGC_SubscribeItem.argtypes = [ctypes.c_void_p, ctypes.c_uint64]
        lib.SteamAPI_ISteamUGC_SubscribeItem.restype = ctypes.c_uint64

    if hasattr(lib, "SteamAPI_ISteamUGC_GetItemDownloadInfo"):
        lib.SteamAPI_ISteamUGC_GetItemDownloadInfo.argtypes = [
            ctypes.c_void_p,
            ctypes.c_uint64,
            ctypes.POINTER(ctypes.c_uint64),
            ctypes.POINTER(ctypes.c_uint64),
        ]
        lib.SteamAPI_ISteamUGC_GetItemDownloadInfo.restype = ctypes.c_bool

    if hasattr(lib, "SteamAPI_ISteamUGC_GetItemInstallInfo"):
        lib.SteamAPI_ISteamUGC_GetItemInstallInfo.argtypes = [
            ctypes.c_void_p,
            ctypes.c_uint64,
            ctypes.POINTER(ctypes.c_uint64),
            ctypes.c_char_p,
            ctypes.c_uint32,
            ctypes.POINTER(ctypes.c_uint32),
        ]
        lib.SteamAPI_ISteamUGC_GetItemInstallInfo.restype = ctypes.c_bool

    return has_flat, fn_ugc


def _initialiser_steamworks(arma3_exe):
    """
    Initialise SteamAPI + ISteamUGC et retourne (lib, ugc, ancien_app_id, ancien_game_id, erreur).
    L'appelant doit impérativement appeler _fermer_steamworks() dans un bloc finally.
    """
    dll_path = trouver_steam_api64(arma3_exe)
    if not dll_path:
        return None, None, None, None, "steam_api64.dll introuvable dans le dossier d’Arma 3."

    ancien_app_id = os.environ.get("SteamAppId")
    ancien_game_id = os.environ.get("SteamGameId")
    os.environ["SteamAppId"] = APP_ID_ARMA3
    os.environ["SteamGameId"] = APP_ID_ARMA3

    try:
        lib = ctypes.CDLL(dll_path)
    except OSError as exc:
        _restaurer_env_steam(ancien_app_id, ancien_game_id)
        return None, None, None, None, f"Erreur de chargement Steamworks : {exc}"

    has_flat, fn_ugc = _configurer_signatures(lib)
    if fn_ugc is None:
        _restaurer_env_steam(ancien_app_id, ancien_game_id)
        return None, None, None, None, "Interface SteamUGC incompatible dans steam_api64.dll."

    if has_flat:
        err_buf = ctypes.create_string_buffer(1024)
        code_init = lib.SteamAPI_InitFlat(err_buf)
        if code_init != 0:
            detail = err_buf.value.decode("utf-8", errors="replace").strip()
            _restaurer_env_steam(ancien_app_id, ancien_game_id)
            return (
                None,
                None,
                None,
                None,
                f"Impossible de joindre Steam ({detail or f'code {code_init}'}). "
                "Vérifie que Steam est ouvert et connecté.",
            )
    else:
        if not lib.SteamAPI_Init():
            _restaurer_env_steam(ancien_app_id, ancien_game_id)
            return (
                None,
                None,
                None,
                None,
                "Impossible de joindre Steam. Vérifie que Steam est ouvert et connecté.",
            )

    ugc = fn_ugc()
    if not ugc:
        _fermer_steamworks(lib, ancien_app_id, ancien_game_id)
        return None, None, None, None, "Interface ISteamUGC indisponible."

    return lib, ugc, ancien_app_id, ancien_game_id, ""


def _restaurer_env_steam(ancien_app_id, ancien_game_id):
    if ancien_app_id is None:
        os.environ.pop("SteamAppId", None)
    else:
        os.environ["SteamAppId"] = ancien_app_id
    if ancien_game_id is None:
        os.environ.pop("SteamGameId", None)
    else:
        os.environ["SteamGameId"] = ancien_game_id


def _fermer_steamworks(lib, ancien_app_id, ancien_game_id):
    if lib is not None:
        try:
            lib.SteamAPI_Shutdown()
        except Exception:
            pass
    _restaurer_env_steam(ancien_app_id, ancien_game_id)


def _lire_infos_installation(lib, ugc_ptr, mod_id_u64):
    """Retourne (taille_disque, timestamp_unix) si GetItemInstallInfo réussit."""
    if not hasattr(lib, "SteamAPI_ISteamUGC_GetItemInstallInfo"):
        return 0, 0
    taille = ctypes.c_uint64(0)
    dossier = ctypes.create_string_buffer(1024)
    timestamp = ctypes.c_uint32(0)
    try:
        ok = lib.SteamAPI_ISteamUGC_GetItemInstallInfo(
            ugc_ptr, mod_id_u64, ctypes.byref(taille), dossier, 1024, ctypes.byref(timestamp)
        )
        if ok:
            return int(taille.value), int(timestamp.value)
    except Exception:
        pass
    return 0, 0


def _lire_etat_item_steamworks(lib, ugc, mod_id_str):
    """Lit GetItemState et GetItemInstallInfo pour un ID Workshop numérique validé."""
    mod_id_u64 = ctypes.c_uint64(int(mod_id_str))
    etat = int(lib.SteamAPI_ISteamUGC_GetItemState(ugc, mod_id_u64))
    taille_steam, timestamp_steam = _lire_infos_installation(lib, ugc, mod_id_u64)
    return {
        "etat": etat,
        "abonne": bool(etat & ITEM_STATE_SUBSCRIBED),
        "installe": bool(etat & ITEM_STATE_INSTALLED),
        "maj_requise": bool(etat & ITEM_STATE_NEEDS_UPDATE),
        "en_telechargement": bool(etat & ITEM_STATE_DOWNLOADING),
        "en_attente": bool(etat & ITEM_STATE_DOWNLOAD_PENDING),
        "taille_steam": taille_steam,
        "timestamp_steam": timestamp_steam,
    }


def obtenir_etat_mod_via_steamworks(arma3_exe, mod_id):
    """
    Interroge directement le client Steam via ISteamUGC::GetItemState et
    GetItemInstallInfo — fonctionne même pour les mods privés ou non listés.

    Retourne :
      {
        "ok": bool,
        "id": str,
        "etat": int,
        "abonne": bool,
        "installe": bool,
        "maj_requise": bool,
        "en_telechargement": bool,
        "en_attente": bool,
        "taille_steam": int,
        "timestamp_steam": int,
        "message": str,
      }
    """
    propre = str(mod_id or "").strip().lstrip("@")
    if not propre.isdigit():
        return {"ok": False, "id": propre, "message": "ID Workshop invalide."}

    with _VERROU_STEAMWORKS:
        lib, ugc, ancien_app_id, ancien_game_id, erreur = _initialiser_steamworks(arma3_exe)
        if erreur:
            return {"ok": False, "id": propre, "message": erreur}
        try:
            lib.SteamAPI_RunCallbacks()
            infos = _lire_etat_item_steamworks(lib, ugc, propre)
            return {
                "ok": True,
                "id": propre,
                **infos,
                "message": "État récupéré depuis Steamworks.",
            }
        except Exception as exc:
            return {"ok": False, "id": propre, "message": f"Erreur Steamworks : {exc}"}
        finally:
            _fermer_steamworks(lib, ancien_app_id, ancien_game_id)


def obtenir_etats_mods_via_steamworks(arma3_exe, mod_ids):
    """
    Interroge le client Steam en une seule initialisation SteamAPI pour une liste
    d'IDs Workshop via ISteamUGC::GetItemState et GetItemInstallInfo.

    Retourne :
      {
        "ok": bool,
        "etats": {
          mod_id: {
            "etat": int,
            "abonne": bool,
            "installe": bool,
            "maj_requise": bool,
            "en_telechargement": bool,
            "en_attente": bool,
            "taille_steam": int,
            "timestamp_steam": int,
          }
        },
        "message": str,
      }
    """
    ids_propres = []
    vus = set()
    for mod_id in mod_ids or []:
        propre = str(mod_id or "").strip().lstrip("@")
        if propre.isdigit() and propre not in vus:
            vus.add(propre)
            ids_propres.append(propre)

    if not ids_propres:
        return {
            "ok": True,
            "etats": {},
            "message": "Aucun ID Workshop valide à interroger.",
        }

    with _VERROU_STEAMWORKS:
        lib, ugc, ancien_app_id, ancien_game_id, erreur = _initialiser_steamworks(arma3_exe)
        if erreur:
            return {"ok": False, "etats": {}, "message": erreur}
        try:
            lib.SteamAPI_RunCallbacks()
            etats = {
                propre: _lire_etat_item_steamworks(lib, ugc, propre)
                for propre in ids_propres
            }
            return {
                "ok": True,
                "etats": etats,
                "message": "États récupérés depuis Steamworks.",
            }
        except Exception as exc:
            return {"ok": False, "etats": {}, "message": f"Erreur Steamworks : {exc}"}
        finally:
            _fermer_steamworks(lib, ancien_app_id, ancien_game_id)


def _lire_progression_dl(lib, ugc_ptr, mod_id_u64):
    """Retourne (octets_telecharges, octets_total) si disponibles."""
    if not hasattr(lib, "SteamAPI_ISteamUGC_GetItemDownloadInfo"):
        return 0, 0
    recu = ctypes.c_uint64(0)
    total = ctypes.c_uint64(0)
    try:
        ok = lib.SteamAPI_ISteamUGC_GetItemDownloadInfo(
            ugc_ptr, mod_id_u64, ctypes.byref(recu), ctypes.byref(total)
        )
        if ok:
            return int(recu.value), int(total.value)
    except Exception:
        pass
    return 0, 0


def reparer_mod_via_steamworks(
    arma3_exe,
    mod_id,
    high_priority=True,
    attendre_sec=12.0,
    on_progres=None,
):
    """
    Déclenche le retéléchargement / la réparation d'un mod Workshop via Steamworks
    (ISteamUGC::DownloadItem), exactement comme le bouton Réparer du launcher Arma 3.

    - Ne redirige jamais vers la page web du mod.
    - Ne lance jamais steam://validate/107410 (aucune vérif globale du jeu).
    - Libère systématiquement SteamAPI_Shutdown() dans finally.

    Retourne un dictionnaire :
      {
        "ok": bool,
        "id": str,
        "statut": "termine" | "en_cours" | "demande" | "erreur",
        "etat_initial": int,
        "etat_final": int,
        "octets_recus": int,
        "octets_total": int,
        "message": str,
      }
    """
    propre = str(mod_id or "").strip().lstrip("@")
    if not propre.isdigit():
        return {
            "ok": False,
            "id": propre,
            "statut": "erreur",
            "message": "ID Workshop invalide.",
        }

    mod_id_u64 = ctypes.c_uint64(int(propre))

    with _VERROU_STEAMWORKS:
        lib, ugc, ancien_app_id, ancien_game_id, erreur = _initialiser_steamworks(arma3_exe)
        if erreur:
            return {
                "ok": False,
                "id": propre,
                "statut": "erreur",
                "message": erreur,
            }
        try:
            etat_init = int(lib.SteamAPI_ISteamUGC_GetItemState(ugc, mod_id_u64))

            # S'abonner silencieusement si le mod n'est pas encore abonné (sans ouvrir de page web)
            if not (etat_init & ITEM_STATE_SUBSCRIBED) and hasattr(
                lib, "SteamAPI_ISteamUGC_SubscribeItem"
            ):
                lib.SteamAPI_ISteamUGC_SubscribeItem(ugc, mod_id_u64)

            demande_ok = bool(
                lib.SteamAPI_ISteamUGC_DownloadItem(ugc, mod_id_u64, bool(high_priority))
            )
            if not demande_ok:
                return {
                    "ok": False,
                    "id": propre,
                    "statut": "erreur",
                    "etat_initial": etat_init,
                    "etat_final": etat_init,
                    "octets_recus": 0,
                    "octets_total": 0,
                    "message": "Steam a refusé la demande de retéléchargement pour ce mod.",
                }

            # Pompe les callbacks brièvement pour suivre les petits téléchargements et laisser
            # Steam démarrer proprement la file sur les gros mods.
            debut = time.monotonic()
            etat_courant = etat_init
            recu, total = 0, 0
            a_vu_dl = False
            while time.monotonic() - debut < max(0.5, float(attendre_sec)):
                lib.SteamAPI_RunCallbacks()
                etat_courant = int(lib.SteamAPI_ISteamUGC_GetItemState(ugc, mod_id_u64))
                en_dl = bool(
                    etat_courant & (ITEM_STATE_DOWNLOADING | ITEM_STATE_DOWNLOAD_PENDING)
                )
                besoin_maj = bool(etat_courant & ITEM_STATE_NEEDS_UPDATE)
                installe = bool(etat_courant & ITEM_STATE_INSTALLED)

                if en_dl:
                    a_vu_dl = True
                    recu, total = _lire_progression_dl(lib, ugc, mod_id_u64)
                    if on_progres:
                        try:
                            on_progres(recu, total, etat_courant)
                        except Exception:
                            pass
                elif installe and not besoin_maj and (a_vu_dl or (time.monotonic() - debut >= 1.5)):
                    break

                time.sleep(0.25)

            en_dl_final = bool(
                etat_courant & (ITEM_STATE_DOWNLOADING | ITEM_STATE_DOWNLOAD_PENDING)
            )
            besoin_maj_final = bool(etat_courant & ITEM_STATE_NEEDS_UPDATE)
            if en_dl_final:
                statut = "en_cours"
                message = "Téléchargement Steam en cours — mise à jour automatique dès la fin."
            elif a_vu_dl and not besoin_maj_final:
                statut = "termine"
                message = "Mod retéléchargé et vérifié par Steam."
            elif not besoin_maj_final:
                statut = "demande"
                message = "Demande envoyée à Steam (vérification / retéléchargement du mod lancé)."
            else:
                statut = "en_cours"
                message = "Steam traite la mise à jour du mod en arrière-plan."

            return {
                "ok": True,
                "id": propre,
                "statut": statut,
                "etat_initial": etat_init,
                "etat_final": etat_courant,
                "octets_recus": recu,
                "octets_total": total,
                "message": message,
            }
        except Exception as exc:
            return {
                "ok": False,
                "id": propre,
                "statut": "erreur",
                "message": f"Erreur Steamworks : {exc}",
            }
        finally:
            _fermer_steamworks(lib, ancien_app_id, ancien_game_id)
