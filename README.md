# Launcher G.O.T — Arma 3

Launcher Windows moderne (WebView2) conçu pour rejoindre facilement les serveurs **G.O.T** (**DEV**, **MilSim**, **Libération**), gérer ses mods Steam Workshop et lancer Arma 3 en direct.

Le code source est intégralement public et lisible : vous pouvez l'inspecter, le faire auditer (humain ou IA) et **compiler vous-même l'exécutable** en quelques clics.

---

## Option 1 — Télécharger le launcher prêt à l'emploi
1. Ouvrez la page **[Releases](https://github.com/NorXAengell42/LauncherGOT-Releases/releases/latest)**.
2. Téléchargez **`LauncherGOT.exe`** (et éventuellement `LauncherGOT.exe.sha256` pour vérifier son intégrité).
3. Lancez **`LauncherGOT.exe`** :
   - Au premier lancement, cliquez sur **« Demander l’activation »** pour que votre appareil soit validé par l’administrateur.
   - Aucune installation de Python n’est nécessaire (WebView2 est intégré à Windows 10/11).

---

## Option 2 — Compiler votre propre `LauncherGOT.exe` (3 clics)
Si vous préférez ne pas lancer un exécutable précompilé, vous pouvez générer exactement le même **`LauncherGOT.exe`** depuis le code source :

1. En haut de cette page GitHub, cliquez sur le bouton vert **`<> Code`**, puis **`Download ZIP`**.
2. Extrayez (dézippez) l’archive dans un dossier de votre choix.
3. Double-cliquez sur **`COMPILER_EXE.bat`**.

Le script s’occupe automatiquement de tout :
- vérifie la présence de **Python 3** (et propose de l’installer via `winget` s’il est absent),
- crée un environnement isolé **`.venv_build`** (ne modifie pas votre système),
- installe les dépendances listées dans [`requirements.txt`](requirements.txt) (`pywebview`, `websockets`, `pyinstaller`),
- compile **`dist\LauncherGOT.exe`** + son fichier de contrôle **`dist\LauncherGOT.exe.sha256`**,
- ouvre automatiquement le dossier **`dist\`** à la fin.

> [!NOTE]
> Vérification manuelle du SHA-256 sous PowerShell :
> ```powershell
> Get-FileHash .\dist\LauncherGOT.exe -Algorithm SHA256
> ```

---

## Transparence, sécurité & vie privée
1. **Zéro secret embarqué** : aucune clé privée, aucun mot de passe serveur et aucun jeton d’administration ne figure dans ce dépôt ni dans l’exécutable.
2. **Activation par appareil** : l’accès à l’adresse IP, au port et au mot de passe du serveur Arma 3 n’est délivré côté serveur qu’après validation explicite de l’appareil.
3. **Empreinte hachée localement** : seuls des identifiants Windows standards (`MachineGuid` + UUID système) **hachés en SHA-256** quittent le PC — jamais vos numéros de série en clair.
4. **Journal des modifications** : consultable directement dans le launcher (**Changelog** en bas à droite ou dans **Paramètres**) ainsi que dans [`CHANGELOG.md`](CHANGELOG.md).

---

## Fichiers principaux
- `main.py` : point d’entrée (`pywebview` / WebView2, fenêtre sans bordure)
- `pont_ui.py` : passerelle Python ↔ interface web (`ui/`)
- `ui/` : interface HTML / CSS / JavaScript et textures
- `identite_appareil.py` : génération locale de l’empreinte SHA-256 et flux d’activation
- `client_ws.py` : client WebSocket (statut serveur, activation et alertes de mise à jour en direct)
- `detection_steam.py` : détection Steam, Arma 3, bibliothèques et fichiers ACF/VDF
- `manifeste.py` / `requete_a2s.py` : profils serveur et requêtes Steam A2S
- `lanceur_arma.py` : lancement direct d’`arma3_x64.exe`
- `presets_mods.py` / `dependances_steam.py` / `verification_maj.py` / `jonctions_workshop.py` : gestion complète des mods Workshop
- `auto_update.py` : mise à jour automatique via GitHub Releases
- `gestion_mimalloc.py` : gestion optionnelle de `mimalloc` dans `Arma 3\Dll\`
- `build_exe.py` / `COMPILER_EXE.bat` / `requirements.txt` : compilation locale de `LauncherGOT.exe`
