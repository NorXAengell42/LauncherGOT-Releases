# -*- coding: utf-8 -*-
"""
Client léger UDP pour interroger un serveur Arma 3 via le protocole Steam A2S
(A2S_INFO + A2S_PLAYER). Gère automatiquement le challenge Valve (0x41).
"""

import socket
import struct
import time

EN_TETE_A2S = b"\xff\xff\xff\xff"
REQUETE_INFO = EN_TETE_A2S + b"TSource Engine Query\x00"
REQUETE_PLAYER = EN_TETE_A2S + b"U"


def _lire_chaine_z(tampon, offset):
    """Lit une chaîne terminée par NUL dans un tampon binaire."""
    fin = tampon.find(b"\x00", offset)
    if fin == -1:
        return "", len(tampon)
    texte = tampon[offset:fin].decode("utf-8", errors="replace").strip()
    return texte, fin + 1


def formater_duree(secondes):
    """Formate une durée en secondes en texte court (ex: 1h 12m, 4m, 30s)."""
    secs = max(0, int(secondes))
    heures, reste = divmod(secs, 3600)
    minutes, secs = divmod(reste, 60)
    if heures > 0:
        return f"{heures}h {minutes:02d}m"
    if minutes > 0:
        return f"{minutes}m"
    return f"{secs}s"


def interroger_info_a2s(hote, port_query, timeout=0.65):
    """
    Envoie A2S_INFO vers (hote, port_query).
    Retourne un dict {en_ligne, nom, carte, jeu, mission, joueurs, max_joueurs,
    protege_mdp, ping_ms} ou None si injoignable.
    """
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.settimeout(timeout)
            cible = (hote, int(port_query))
            t0 = time.perf_counter()
            sock.sendto(REQUETE_INFO, cible)
            donnees, _ = sock.recvfrom(4096)

            if len(donnees) >= 9 and donnees[:5] == EN_TETE_A2S + b"A":
                challenge = donnees[5:9]
                sock.sendto(REQUETE_INFO + challenge, cible)
                donnees, _ = sock.recvfrom(4096)

            ping_ms = round((time.perf_counter() - t0) * 1000.0)
            if len(donnees) < 7 or donnees[:5] != EN_TETE_A2S + b"I":
                return None

            offset = 6  # saute en-tête (4) + 'I' (1) + protocole (1)
            nom, offset = _lire_chaine_z(donnees, offset)
            carte, offset = _lire_chaine_z(donnees, offset)
            _dossier, offset = _lire_chaine_z(donnees, offset)
            jeu, offset = _lire_chaine_z(donnees, offset)

            if offset + 7 > len(donnees):
                return None

            offset += 2  # app_id uint16
            joueurs = donnees[offset]
            max_joueurs = donnees[offset + 1]
            _bots = donnees[offset + 2]
            offset += 3

            _type_serveur = donnees[offset:offset + 1]
            _os = donnees[offset + 1:offset + 2]
            visibilite = donnees[offset + 2]
            _vac = donnees[offset + 3]
            offset += 4

            _version, _offset_fin = _lire_chaine_z(donnees, offset)

            return {
                "en_ligne": True,
                "hote": hote,
                "port_query": int(port_query),
                "port_jeu": int(port_query) - 1,
                "nom": nom,
                "carte": carte,
                "mission": jeu,
                "joueurs": joueurs,
                "max_joueurs": max_joueurs,
                "protege_mdp": visibilite == 1,
                "ping_ms": ping_ms,
            }
    except Exception:
        return None


def interroger_joueurs_a2s(hote, port_query, timeout=0.65):
    """Retourne un dict {nom_joueur: duree_formatee} via A2S_PLAYER, ou None."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.settimeout(timeout)
            cible = (hote, int(port_query))
            sock.sendto(REQUETE_PLAYER + b"\xff\xff\xff\xff", cible)
            donnees, _ = sock.recvfrom(4096)

            if len(donnees) >= 9 and donnees[:5] == EN_TETE_A2S + b"A":
                challenge = donnees[5:9]
                sock.sendto(REQUETE_PLAYER + challenge, cible)
                donnees, _ = sock.recvfrom(4096)

            if len(donnees) < 6 or donnees[:5] != EN_TETE_A2S + b"D":
                return None

            nb_joueurs = donnees[5]
            offset = 6
            joueurs = {}
            for _ in range(nb_joueurs):
                if offset >= len(donnees):
                    break
                offset += 1  # index
                nom, offset = _lire_chaine_z(donnees, offset)
                if offset + 8 > len(donnees):
                    break
                _score, duree = struct.unpack_from("<if", donnees, offset)
                offset += 8
                if nom:
                    joueurs[nom] = formater_duree(duree)
            return joueurs
    except Exception:
        return None
