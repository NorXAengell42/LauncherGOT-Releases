# Launcher G.O.T — Arma 3

Launcher Windows simple et moderne pour rejoindre les serveurs **G.O.T** (**MilSim**, **Libération**, **DEV**), gérer ses mods Steam Workshop et lancer Arma 3 en un clic.

Le code source est entièrement public : chacun peut le lire, le vérifier ou **compiler son propre `LauncherGOT.exe`**.

---

## Option 1 — Télécharger le launcher prêt à l'emploi *(recommandé)*

1. **[Télécharger `LauncherGOT.exe` (dernière version)](https://github.com/NorXAengell42/LauncherGOT-Releases/releases/latest)**
2. Lancez **`LauncherGOT.exe`**.
3. Au premier lancement, cliquez sur **« Demander l’activation »** puis attendez la validation par l’administrateur.

*Aucune installation de Python n'est nécessaire (Windows 10/11 dispose déjà de WebView2).*

---

## Option 2 — Compiler vous-même `LauncherGOT.exe` *(2 étapes)*

Si vous préférez générer votre propre exécutable depuis le code source :

1. **[Télécharger le code source (ZIP direct)](https://github.com/NorXAengell42/LauncherGOT-Releases/archive/refs/heads/main.zip)** puis extrayez-le.
2. Double-cliquez sur **`COMPILER_EXE.bat`**.

Le script s'occupe de tout automatiquement :
- détecte **Python 3** (et propose de l'installer via Windows s'il manque),
- installe les dépendances dans un dossier temporaire isolé (sans modifier votre système),
- génère **`dist\LauncherGOT.exe`** + son empreinte **`dist\LauncherGOT.exe.sha256`**,
- **nettoie automatiquement** tous les fichiers temporaires de compilation (`build\`, `.venv_build\`, caches) à la fin pour laisser un dossier propre,
- ouvre le dossier **`dist\`**.

---

## Sécurité & vie privée (en toute transparence)

1. **Zéro mot de passe ou clé secrète dans le code** : ni le dépôt GitHub ni `LauncherGOT.exe` ne contiennent d'IP secrète, de mot de passe serveur ou de jeton d'administration.
2. **Toutes les communications sont chiffrées en HTTPS / WSS** : rien ne circule en clair sur le réseau.
3. **Ce qui est envoyé lors d'une demande d'activation** :
   - **En clair (dans le tunnel HTTPS)** : le nom de votre **profil Arma 3** (pour vous reconnaître) et la **version du launcher**, plus un identifiant aléatoire généré localement pour suivre votre demande.
   - **Haché en SHA-256 (irréversible)** : une empreinte calculée localement à partir du `MachineGuid` Windows et de l'UUID carte mère — **jamais vos numéros de série bruts**.
4. **Ce qui n'est jamais collecté ni envoyé** : aucun mot de passe Steam, aucun fichier personnel, aucun historique de navigation, aucune télémétrie ni publicité.
5. **Contrôle d'intégrité optionnel** (PowerShell) :
   ```powershell
   Get-FileHash .\dist\LauncherGOT.exe -Algorithm SHA256
   ```

---

## Journal des modifications
Consultable directement dans le launcher (**Paramètres → Journal des modifications**) ou dans [`CHANGELOG.md`](CHANGELOG.md).

---

## Organisation du projet
- `main.py` : point d'entrée de la fenêtre WebView2
- `pont_ui.py` : lien entre Python et l'interface web (`ui/`)
- `identite_appareil.py` : empreinte SHA-256 locale et demande d'activation
- `client_ws.py` : notifications et statut serveur en direct
- `detection_steam.py` / `presets_mods.py` / `dependances_steam.py` / `verification_maj.py` : gestion Steam et mods Workshop
- `lanceur_arma.py` : lancement d'Arma 3
- `auto_update.py` : mise à jour automatique via GitHub Releases
- `build_exe.py` / `COMPILER_EXE.bat` : compilation et nettoyage automatiques
