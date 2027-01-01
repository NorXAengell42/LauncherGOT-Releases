# Journal des modifications — Launcher G.O.T

Retrouvez ici, de façon claire et concise, l'évolution du **Launcher G.O.T**.

---

## v3.2.17-web — 1er janvier 2027
*Onglet Paramètres rééquilibré et nettoyage propre des fichiers temporaires.*

### Améliorations
- **Onglet Paramètres rééquilibré (`ui/index.html`, `ui/style.css`)** : panneau pleine largeur (`max-width: 860px`) avec grille alignée libellé / sélecteur et barre d'actions structurée.
- **Barre d'état simplifiée (`ui/index.html`)** : retrait des boutons *Changelog* et *GitHub* en bas à droite (toujours accessibles dans *Paramètres*).
- **Nettoyage `%TEMP%` lors des mises à jour (`auto_update.py`)** : suppression de `%TEMP%\got_maj.log` après une mise à jour réussie et suppression de `LauncherGOT.new.exe` en cas d'échec après 20 tentatives.

---

## v3.2.16-web — 1er janvier 2027
*Onglet Paramètres épuré à l'essentiel.*

### Améliorations
- **Paramètres simplifiés (`ui/index.html`, `ui/app.js`)** : conservation uniquement des trois réglages utiles au joueur (**Profil Arma 3**, **Thème visuel**, **Comportement après lancement**) ainsi que les boutons d'action (*Logs RPT*, *Changelog*, *Vérifier MàJ*, *Code GitHub*).
- **Options techniques automatisées et masquées (`pont_ui.py`)** : `mimalloc` est appliqué automatiquement s'il est installé (repli automatique sur l'allocateur par défaut d'Arma 3 sinon), et les options internes (`-noPause`, `-hugePages`, `-enableHT`, réseau, serveur par défaut, exécutable, notifications sonores) restent gérées en interne sans encombrer l'interface.

---

## v3.2.15-web — 1er janvier 2027
*Verrouillage total avant validation, interface épurée et renommage propre des serveurs.*

### Améliorations
- **Verrouillage avant activation (`ui/index.html`, `ui/style.css`, `ui/app.js`, `pont_ui.py`)** : tant que l'appareil n'est pas validé par un administrateur, un écran bloquant recouvre le launcher et intègre le sélecteur de profil Arma 3 pour soumettre la demande. Déverrouillage automatique en direct via WebSocket dès la validation.
- **Bannière « Prochaine mission » masquée quand MilSim est en ligne (`pont_ui.py`, `ui/app.js`)** : évite les doublons lorsqu'un serveur MilSim est actif.
- **Modale des mods manquants simplifiée (`ui/index.html`, `ui/app.js`)** : retrait du bouton *Téléchargements Steam*.
- **Renommage des serveurs (`pont_ui.py`, `publication_statut.py`)** : libellés unifiés `G.O.T — MilSim`, `G.O.T — Libération` et `G.O.T — DEV`.

---

## v3.2.14-web — 1er janvier 2027
*Détection en direct de l'état réel de Steam.*

### Correctifs
- **Détection en direct de l'état Steam (`lanceur_arma.py`, `ui/app.js`)** : vérification Win32 sans sous-processus (`CreateToolhelp32Snapshot`) + lecture de `ActiveProcess` (`actif` / `connexion` / `fermé`), et mise à jour immédiate du badge dans l'interface dès que Steam s'ouvre, se connecte ou se ferme (y compris quand la WebSocket est connectée).
- **Inclusion complète du module `lanceur_arma.py`** : alignement avec `etat_steam` appelé par `pont_ui.py`.

---

## v3.2.13-web — 1er janvier 2027
*Persistance du profil Arma 3 entre mises à jour et correctif de la modale « Installer les manquants ».*

### Correctifs
- **Persistance de la configuration joueur (`config_joueur.py`)** : en version compilée (`.exe`), `config_joueur.json` est désormais stocké dans `%LOCALAPPDATA%\LauncherGOT\` (et non plus dans le dossier temporaire PyInstaller `_MEI*`). Le profil Arma 3 sélectionné, le thème, la position de fenêtre et les réglages sont ainsi conservés après chaque redémarrage et mise à jour (avec migration automatique si un fichier existait à côté de l'`.exe`).
- **Bouton « Installer les manquants » (`pont_ui.py`)** : correction de la clé passée à `verifier_mods_profil()` (`mods_workshop` au lieu de `mods`), qui provoquait l'affichage erroné *« Tous les mods sont à jour »* alors que des mods manquaient.
- **Détection en direct de l'état Steam (`lanceur_arma.py`, `pont_ui.py`, `app.js`)** : vérification Win32 sans sous-processus (`CreateToolhelp32Snapshot`) + suivi réel de la session `ActiveProcess`, et mise à jour automatique du badge dès que Steam s'ouvre, se connecte ou se ferme (y compris quand la WebSocket est connectée).
- **Vérification d'intégrité native GitHub (`auto_update.py`)** : lecture directe du `digest` SHA-256 fourni par l'API GitHub Releases (plus besoin d'un fichier `.sha256` séparé à côté de `LauncherGOT.exe`).

---

## v3.2.12-web — 1er janvier 2027
*Filtrage des serveurs en ligne, presets épurés et modale guidée unifiée pour la prochaine mission.*

### Améliorations
- **Modale guidée unifiée pour « Prochaine mission »** : le bouton *Installer les manquants* ouvre désormais le même encart interactif que *Rejoindre* (chaque mod est une ligne directe qui ouvre Steam Workshop, suit l'état abonnement/téléchargement/prêt et se retire automatiquement une fois prêt).
- **Serveurs hors ligne masqués** : seuls les serveurs réellement en ligne sont affichés dans le launcher afin d'éviter toute confusion.
- **Sélecteur de presets épuré** : suppression de l'option vide *« — Choisir un preset — »*.

### Correctifs
- **Surveillant de téléchargement Steam** : correction d'une référence manquante (`anciens_ids`) dans la boucle de détection locale des mods ajoutés.

---

## v3.2.11-web — 1er janvier 2027
*Fiabilisation de la vérification de version des mods Workshop via Steamworks et manifeste serveur.*

### Correctifs
- **Vérification groupée via Steamworks (`steamworks_ugc.py` / `manifeste.py`)** : ajout de `obtenir_etats_mods_via_steamworks` qui interroge tous les mods requis en une seule initialisation SteamAPI, éliminant les faux blocages de mise à jour dus à un fichier `appworkshop_107410.acf` désynchronisé lors du lancement (`rejoindre_serveur()`).
- **Horodatage minimal publié par le serveur (`publication_statut.py`)** : `charger_manifeste_profil_serveur` renseigne désormais `timeupdated_min` à partir du `appworkshop_107410.acf` local du serveur, comparé côté client avec `max(tu_local, timestamp_steam)` (repli ACF conservé si Steamworks est indisponible).

### Interface
- **Identité visuelle G.O.T** : intégration du logo officiel G.O.T détouré à fond transparent (`got_logo.png` dans la barre de titre et la barre latérale, `got_logo.ico` pour la fenêtre, la barre des tâches et l'exécutable `LauncherGOT.exe`).

---

## v3.2.10-web — 1er janvier 2027
*Diagnostic enrichi via Steamworks (`ISteamUGC::GetItemState`), date de MAJ lisible et version du mod.*

### Améliorations
- **État exact même pour les mods privés ou non listés** : `verification_mod.py` interroge désormais directement le client Steam via `steamworks_ugc.obtenir_etat_mod_via_steamworks` (`ISteamUGC::GetItemState` + `GetItemInstallInfo`) et affiche clairement *« À jour selon Steam »* ou *« Mise à jour requise selon Steam »*, sans faux avertissement lorsque l'API publique ne liste pas le mod.
- **Date de mise à jour & version du mod lisibles** : affichage de la date de dernière mise à jour (`JJ/MM/AAAA à HH:MM`) à côté du manifeste ainsi que du champ `version` lu depuis `mod.cpp` / `meta.cpp` lorsqu'il est renseigné.

---

## v3.2.9-web — 1er janvier 2027
*Réparation / retéléchargement direct par mod via Steamworks UGC (comme le launcher officiel Arma 3).*

### Correctifs
- **Retéléchargement direct d'un mod sans redirection web (`Réparer`)** : ajout du module `steamworks_ugc.py` qui appelle directement `ISteamUGC::DownloadItem` via `steam_api64.dll` (fournie avec Arma 3). Force Steam à récupérer immédiatement le nouveau manifeste / retélécharger le mod ciblé sans ouvrir la page du mod ni lancer de `steam://validate/107410` global.
- **Suivi en direct & rafraîchissement automatique** : progression en pourcentage dans la barre de statut, libération systématique de `SteamAPI_Shutdown()` et relance automatique de la vérification d'intégrité dès que le téléchargement se termine.

---

## v3.2.8-web — 1er janvier 2027
*Vérification d'intégrité et réparation Steam par mod dans « Mods & Presets ».*

### Améliorations
- **Diagnostic complet d'un mod (`Vérifier`)** : nouveau module `verification_mod.py` qui contrôle le dossier local, les fichiers `meta.cpp` / `mod.cpp`, les `.pbo` (dont la détection des `.pbo` vides), la présence des signatures `.bisign`, la cohérence taille disque vs `appworkshop_107410.acf`, le décalage `manifest` / `latest_manifest` et l'API Steam Workshop. Affichage inline détaillé dans l'accordéon du mod.
- **Réparation guidée Steam (`Réparer`)** : déclenche la validation officielle Steam (`steam://validate/107410`) avec ouverture des téléchargements Steam (ou de la fiche Workshop si le mod est absent localement) et active la surveillance locale conditionnelle pour rafraîchir automatiquement l'état du launcher dès la fin du téléchargement.

---

## v3.2.7-web — 31 décembre 2026
*Correctif réel du déplacement/redimensionnement sans bordure et presets G.O.T intégrés (Zeus inclus dans le noyau).*

### Correctifs
- **Déplacement & redimensionnement de la fenêtre réellement fonctionnels** : remplacement des messages Windows bloqués sur le thread secondaire / ignorés par `FormBorderStyle.None` par un suivi curseur natif `GetCursorPos` + `SetWindowPos` (bords, coins et zones neutres de toute l'interface, compatible WebView2 et DPI).
- **Zones interactives** : mise à jour de l'exclusion pour `.guide-row` et suppression du conflit avec `pywebview-drag-region`.

### Améliorations
- **Presets G.O.T intégrés dans « Mods & Presets »** : ajout par défaut de **Noyau G.O.T (Zeus inclus)** (34 mods, incluant *Zeus Enhanced*, *ZET*, *ZEC* et *ZEI*), **Pack GM / Édition (Eden)** (2 mods : *3den Enhanced* et *SplinePlacer*) et **Noyau G.O.T + Pack GM (Eden)** (36 mods).
- **Fusion rapide de presets** : nouveau bouton **+ Ajouter** pour combiner un preset (ex. *Pack GM*) par-dessus la sélection actuelle.

---

## v3.2.6-web — 31 décembre 2026
*Détection des mods déjà abonnés/en téléchargement, cache des infos Workshop et liste directe par ligne.*

### Améliorations
- **Détection réelle des abonnements et téléchargements Steam** : le launcher lit désormais `subscribedby` dans `appworkshop_107410.acf` ainsi que les dossiers `downloads/107410` et `temp/107410` pour distinguer **Non abonné**, **Abonné · en attente**, **Téléchargement…** et **MàJ attente**. Le bouton principal affiche **TÉLÉCHARGEMENT (N)** lorsqu’aucun mod ne manque d’abonnement.
- **Infos Steam Workshop mises en cache** : ajout d’un cache local (`infos_workshop_cache.json`, API officielle batch) pour afficher le vrai nom, la taille, la miniature et un résumé court au lieu de `Mod #ID`.
- **Modale « Mods à récupérer » simplifiée** : suppression du gros bandeau en haut ; chaque ligne est un bandeau autonome cliquable qui ouvre directement sa fiche Steam Workshop, met à jour son état en direct et se retire automatiquement dès que le mod est prêt.

---

## v3.2.5-web — 31 décembre 2026
*Confirmation du profil Arma 3, fenêtre librement déplaçable/redimensionnable et liste des mods manquants épurée.*

### Améliorations
- **Confirmation du profil Arma 3** : avant d’envoyer une demande d’activation, une fenêtre permet de choisir/confirmer quel profil Arma 3 transmettre (ou d’annuler pour en créer un nouveau). Aucune autre donnée personnelle n’est envoyée.
- **Modale guidée mods manquants / MàJ** : les mods détectés comme prêts sont désormais retirés automatiquement de la liste affichée, et la sélection passe toute seule au suivant (avec barre de progression globale).
- **Mods serveur triés** : les mods manquants ou à mettre à jour s’affichent en priorité tout en haut de la liste.
- **Fenêtre librement déplaçable et redimensionnable** : déplacement possible depuis les zones neutres de l’interface et poignées de redimensionnement natives sur les 4 bords et 4 coins.
- **Surveillance locale conditionnelle** : lorsqu’un joueur clique pour récupérer un mod manquant, le launcher surveille sa fin de téléchargement et débloque automatiquement **REJOINDRE** (zéro vérification H24).

### Correctifs
- **Onglet Paramètres** : le bas des formulaires n’est plus tronqué (`overflow` corrigé et hauteur par défaut portée à `800 px`).

---

## v3.2.4-web — 31 décembre 2026
*Assistant guidé « un par un » pour l'abonnement aux mods manquants.*

### Améliorations
- **Modale guidée mods manquants / MàJ** : au lieu d'ouvrir plusieurs pages Steam Workshop d'un coup, le launcher ouvre une fenêtre dédiée avec barre de progression, carte du mod courant (*Ouvrir dans Steam* / *Passer au suivant*), bouton *Téléchargements Steam* et détection automatique dès qu'un mod est installé en local.

---

## v3.2.3-web — 31 décembre 2026
*Fiabilisation de l'auto-mise à jour (.exe) et sauvegarde de la fenêtre.*

### Correctifs
- **Auto-mise à jour sans erreur DLL (`_MEI*`)** : nettoyage de l'environnement PyInstaller (`_MEIPASS2`, entrées `_MEI` du `PATH` et `PYINSTALLER_RESET_ENVIRONMENT=1`) avant la relance du launcher, afin d'éviter la popup d'erreur DLL (`python313.dll`) lors du remplacement automatique.
- **Remplacement fiabilisé** : boucle de réessai (`move /y`, jusqu'à 20 tentatives espacées via `ping` sans dépendance stdin) et journal `%TEMP%\got_maj.log` en cas de blocage.

### Améliorations
- **Mémorisation de la fenêtre** : sauvegarde et restauration automatiques de la position, de la taille et de l'état agrandi au redémarrage.

---

## v3.2.2-web — 31 décembre 2026
*Bandeau de mise à jour beaucoup plus visible et nettoyage du serveur local inactif.*

### Améliorations
- **Bandeau de mise à jour renforcé** : affichage ambre à fort contraste avec indicateur animé et libellé explicite indiquant le téléchargement, l'installation SHA-256 et le redémarrage automatiques.

### Correctifs
- **Serveurs affichés** : le serveur local inactif est désormais masqué tant qu'il n'est pas démarré, ne laissant visibles que les deux serveurs VPS (*Groupe d'Opération Terrestre* et *Libération RX*).

---

## v3.2.1-web — 31 décembre 2026
*Correctifs d'interface, noms de serveurs réels et suppression des sons système.*

### Améliorations
- **Noms de serveurs exacts** : affichage du vrai nom du serveur (au lieu d'un libellé générique *Serveur G.O.T*).
- **Liste des mods serveur mieux espacée** : ajout d'une marge à droite dans l'encart des mods requis pour éviter le chevauchement avec la barre de défilement.

### Correctifs
- **Suppression complète des sons système** : plus aucun bip Windows au chargement ou lors d'un changement d'état du serveur.
- **Mises à jour et sécurité** : intégration des derniers correctifs d'activation et d'affichage du changelog.

---

## v3.2.0-web — 31 décembre 2026
*Activation sécurisée par appareil & accès direct au code source.*

### Sécurité
- **Activation individuelle par PC** : plus aucune clé partagée dans le launcher. Au premier lancement, chaque joueur clique sur **Demander l'activation** pour que son appareil soit validé par un administrateur.
- **Accès protégé au serveur** : l'adresse IP, le port et le mot de passe du serveur Arma 3 ne sont transmis qu'aux appareils approuvés.

### Nouveautés
- **Alertes en direct** : dès qu'une mise à jour sort ou qu'un appareil est validé, la notification arrive instantanément (sans vérification en boucle).
- **Bouton Code GitHub** : lien direct vers le code source et les téléchargements depuis **Paramètres**.

---

## v3.1.0-web — 31 décembre 2026
*Interface épurée, lancement plus intelligent et mises à jour automatiques.*

### Améliorations
- **Fenêtre moderne sans bordure** : barre de titre intégrée aux couleurs du thème (réduire, agrandir, fermer).
- **Onglet Serveurs simplifié** : moins de jargon technique, plus de place pour les **mods requis** et les **joueurs connectés**.
- **Bouton principal clair** : affiche directement l'état (`HORS LIGNE`, `DÉMARRAGE…`, `MODS MANQUANTS`, `MÀJ REQUISE` ou `REJOINDRE`).
- **Mods vérifiés avant le lancement** : si un mod manque ou n'est pas à jour au clic sur **Rejoindre**, Steam s'ouvre directement sur la bonne fiche Workshop.
- **Onglet Mods & Presets plus fluide** : affichage immédiat des infos locales, puis chargement en arrière-plan des images, descriptions et dépendances.
- **Journal des modifications intégré** : consultable à tout moment depuis **Paramètres**.

### Correctifs
- Correction du bip sonore joué par erreur au premier chargement du statut serveur.
- Mise à jour automatique fiabilisée au démarrage de la version `.exe`.

---

## v3.0.0-web — 31 décembre 2026
*Nouvelle interface complète.*

### Nouveautés
- Passage à l'interface moderne **WebView2** (intégrée à Windows 10/11).
- Ajout de **4 thèmes visuels** : *Acier NATO* (par défaut), *Sable / Acier*, *Olive* et *G.O.T Noir & Rouge*.
- Fonds visuels inspirés d'Arma 3.
- Gestion automatique et optionnelle de **mimalloc** pour optimiser les performances en jeu.

---

## v2.4.0-proto
*Premières bases de la version autonome.*

### Nouveautés
- Options de lancement optimisées activées par défaut (`-noSplash`, `-skipIntro`, `-world=empty`, `-noPause`, `-hugePages`, `-enableHT`).
- Compilation autonome de `LauncherGOT.exe` avec fichier de contrôle **SHA-256**.
