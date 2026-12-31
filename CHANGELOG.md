# Journal des modifications — Launcher G.O.T

## v3.2.0-web — 2026-12-31
- **Activation en ligne par appareil** : retrait complet de toute clé partagée dans l'exécutable ; chaque ordinateur envoie une demande d'activation (profil Arma 3 + empreinte matérielle SHA-256) validable depuis le panneau serveur.
- **Sécurité côté serveur** : l'adresse IP, le port et le mot de passe du serveur Arma 3 ne sont transmis qu'à un appareil explicitement approuvé via un jeton personnel unique.
- **Notifications push en direct** : suppression de la boucle périodique de vérification de mise à jour ; les alertes de nouvelle version et les changements d'activation arrivent instantanément par WebSocket en veille.
- **Bouton Code GitHub** : accès direct au dépôt public (code source et releases) depuis **Paramètres**.

## v3.1.0-web — 2026-12-31
- Interface sans bordure Windows (`frameless`) avec barre de titre intégrée au thème (réduire, agrandir/restaurer, fermer).
- Épuration UX de l'onglet **Serveurs** : suppression du bloc technique *Connexion* (`HMAC-CTR`, `filePatching`, champ mot de passe), suppression des mentions `WebSocket` et `!Workshop : jonctions`, plus d'espace dédié aux mods requis et aux joueurs connectés.
- Bannière serveur simplifiée : nom, mission/carte, joueurs connectés, ping et bouton d'actualisation.
- Bouton principal intelligent : affiche clairement `HORS LIGNE`, `DÉMARRAGE…`, `MODS MANQUANTS (X)`, `MÀJ REQUISE (X)` ou `REJOINDRE`.
- Vérification pré-lancement des mods : si un mod manque ou n'est pas à jour au clic sur **Rejoindre**, le launcher ouvre automatiquement la fiche Steam Workshop et les téléchargements Steam pour déclencher la mise à jour.
- Onglet **Mods & Presets** : suppression des boutons `Tout` / `Aucun`, icône discrète de vérification MàJ, stabilité complète de la mise en page (zéro décalage au clic).
- Ouverture instantanée de l'accordéon mod avec les infos locales, puis chargement asynchrone de l'aperçu, de la description et des dépendances Workshop en cache.
- Correction du bip sonore déclenché par erreur au premier chargement du statut serveur.
- Auto-mise à jour renforcée : vérification automatique au démarrage (installation + redémarrage automatique en version `.exe`) et bannière interactive en direct lorsqu'une mise à jour sort pendant l'utilisation.
- Ajout du **Journal des modifications** dans **Paramètres**.

## v3.0.0-web — 2026-12-31
- Migration complète vers l'interface WebView2 (`pywebview`) fidèle à la maquette biseautée.
- Intégration des textures Arma 3 (`library_hero.jpg`, `a3_debrief_bg.png`, `a3_dlc_bg.png`, `a3_mods_bg.png`).
- 4 thèmes sobres dynamiques : **Acier NATO** (défaut), **Sable / Acier**, **Olive**, **G.O.T Noir & Rouge**.
- Installation et mise à jour automatiques de `mimalloc` dans `Arma 3\Dll\`.

## v2.4.0-proto
- Activation par défaut de `-noSplash`, `-skipIntro`, `-world=empty`, `-noPause`, `-hugePages`, `-enableHT` avec infobulles détaillées.
- Préparation de la compilation autonome `LauncherGOT.exe` (PyInstaller) avec vérification SHA-256.
