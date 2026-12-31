# -*- coding: utf-8 -*-
"""
Client WebSocket événementiel pour recevoir les mises à jour de statut
en temps réel depuis le Worker Cloudflare sans bloquer l'interface Tkinter.
Gère l'absence éventuelle du module `websockets` sans erreur fatale.
"""

import asyncio
import contextlib
import json
import threading

try:
    import websockets
except ImportError:
    websockets = None

BACKOFF_RECONNEXION_SEC = (2, 5, 15, 30)
INTERVALLE_PING_SEC = 25.0
TIMEOUT_OUVERTURE_SEC = 10.0


def websockets_disponible():
    """Indique si la bibliothèque `websockets` est importable."""
    return websockets is not None


class ClientStatutWS:
    """
    Client WebSocket asynchrone exécuté dans un thread daemon dédié.
    Reçoit les messages JSON {"type": "statut", "donnees": {...}} et notifie
    les changements d'état ("connexion", "connecte", "deconnecte", "indisponible").
    """

    def __init__(
        self,
        url_ws,
        callback_statut,
        callback_etat_ws=None,
        callback_maj=None,
        callback_activation=None,
    ):
        """Initialise le client WebSocket sans démarrer la connexion."""
        self.url_ws = str(url_ws or "").strip()
        self.callback_statut = callback_statut
        self.callback_etat_ws = callback_etat_ws
        self.callback_maj = callback_maj
        self.callback_activation = callback_activation

        self._stop_event = threading.Event()
        self._thread = None
        self._loop = None
        self._async_stop = None
        self._connecte = False

    @property
    def est_connecte(self):
        """Retourne True si la session WebSocket est actuellement connectée."""
        return self._connecte

    def _notifier_etat(self, etat):
        """Notifie l'état WebSocket au callback sans propager d'exception."""
        if self.callback_etat_ws is None:
            return
        try:
            self.callback_etat_ws(etat)
        except Exception:
            pass

    def _notifier_statut(self, donnees):
        """Transmet les données de statut reçues au callback applicatif."""
        if self.callback_statut is None:
            return
        try:
            self.callback_statut(donnees)
        except Exception:
            pass

    def demarrer(self):
        """Démarre le thread WebSocket en arrière-plan. Retourne False si indisponible."""
        if websockets is None or not self.url_ws:
            self._notifier_etat("indisponible")
            return False

        if self._thread is not None and self._thread.is_alive():
            return True

        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._executer_boucle,
            name="ClientStatutWS",
            daemon=True,
        )
        self._thread.start()
        return True

    def arreter(self, timeout=2.0):
        """Demande l'arrêt propre de la connexion et attend la fin du thread."""
        self._stop_event.set()
        loop = self._loop
        async_stop = self._async_stop
        if loop is not None and async_stop is not None and not loop.is_closed():
            try:
                loop.call_soon_threadsafe(async_stop.set)
            except RuntimeError:
                pass

        if (
            self._thread is not None
            and self._thread.is_alive()
            and self._thread is not threading.current_thread()
        ):
            self._thread.join(timeout=timeout)
        self._connecte = False

    def _executer_boucle(self):
        """Point d'entrée du thread : crée et exécute la boucle asyncio."""
        loop = asyncio.new_event_loop()
        self._loop = loop
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(self._boucle_connexion())
        except Exception:
            pass
        finally:
            self._connecte = False
            with contextlib.suppress(Exception):
                taches = asyncio.all_tasks(loop)
                for tache in taches:
                    tache.cancel()
                if taches:
                    loop.run_until_complete(
                        asyncio.gather(*taches, return_exceptions=True)
                    )
            with contextlib.suppress(Exception):
                loop.close()
            self._loop = None
            self._async_stop = None

    def _traiter_message(self, message):
        """Analyse un message reçu et déclenche callback_statut si valide."""
        if isinstance(message, bytes):
            try:
                message = message.decode("utf-8")
            except UnicodeDecodeError:
                return

        if not isinstance(message, str):
            return

        texte = message.strip()
        if not texte or texte.lower() == "pong":
            return

        try:
            charge = json.loads(texte)
        except json.JSONDecodeError:
            return

        if not isinstance(charge, dict):
            return

        if charge.get("type") == "statut" and isinstance(charge.get("donnees"), dict):
            self._notifier_statut(charge["donnees"])
        elif charge.get("type") == "maj_launcher" and self.callback_maj is not None:
            try:
                self.callback_maj(charge)
            except Exception:
                pass
        elif charge.get("type") == "activation_maj" and self.callback_activation is not None:
            try:
                self.callback_activation(charge)
            except Exception:
                pass

    async def _ecouter_socket(self, ws):
        """Écoute les messages entrants avec keepalive ping et arrêt interruptible."""
        tache_stop = asyncio.create_task(self._async_stop.wait())
        tache_recv = asyncio.create_task(ws.recv())
        try:
            while not self._stop_event.is_set() and not self._async_stop.is_set():
                terminees, _ = await asyncio.wait(
                    {tache_recv, tache_stop},
                    timeout=INTERVALLE_PING_SEC,
                    return_when=asyncio.FIRST_COMPLETED,
                )
                if tache_stop in terminees:
                    break

                if tache_recv in terminees:
                    message = tache_recv.result()
                    self._traiter_message(message)
                    tache_recv = asyncio.create_task(ws.recv())
                else:
                    # Envoi d'un ping applicatif en cas d'inactivité prolongée
                    await ws.send("ping")
        finally:
            for tache in (tache_recv, tache_stop):
                if not tache.done():
                    tache.cancel()
                    with contextlib.suppress(asyncio.CancelledError, Exception):
                        await tache

    async def _boucle_connexion(self):
        """Gère la connexion et la reconnexion automatique avec backoff progressif."""
        self._async_stop = asyncio.Event()
        if self._stop_event.is_set():
            return

        index_backoff = 0
        while not self._stop_event.is_set() and not self._async_stop.is_set():
            self._notifier_etat("connexion")
            etait_connecte = False
            try:
                async with websockets.connect(
                    self.url_ws,
                    open_timeout=TIMEOUT_OUVERTURE_SEC,
                    close_timeout=2.0,
                ) as ws:
                    if self._stop_event.is_set() or self._async_stop.is_set():
                        break
                    etait_connecte = True
                    self._connecte = True
                    index_backoff = 0
                    self._notifier_etat("connecte")
                    await self._ecouter_socket(ws)
            except asyncio.CancelledError:
                break
            except Exception:
                pass
            finally:
                self._connecte = False
                if etait_connecte or not self._stop_event.is_set():
                    self._notifier_etat("deconnecte")

            if self._stop_event.is_set() or self._async_stop.is_set():
                break

            delai = BACKOFF_RECONNEXION_SEC[
                min(index_backoff, len(BACKOFF_RECONNEXION_SEC) - 1)
            ]
            index_backoff += 1
            try:
                await asyncio.wait_for(self._async_stop.wait(), timeout=delai)
            except asyncio.TimeoutError:
                continue
