# Launcher G.O.T — Arma 3 (Prototype V1)

Launcher Python autonome (zéro dépendance externe) conçu pour remplacer le launcher officiel Bohemia sur nos serveurs **DEV**, **Milsim** et **Libération** (sans BattlEye).

## Fonctionnalités
1. **Détection automatique du serveur actif** via requêtes Steam A2S (`A2S_INFO` + `A2S_PLAYER`) sur les ports `2302` (`Milsim` / `Libération`) et `2312` (`DEV`).
2. **Sélection automatique du bon profil** (`DEV`, `Milsim`, `Libération`) et chargement exact de sa liste de mods depuis `serveur_multi/serveur_profil_*.json`.
3. **Détection Steam & Arma 3 automatique** via le registre Windows, `libraryfolders.vdf` et `appworkshop_107410.acf`.
4. **Contrôle avant lancement** : signale les mods `Prêt`, `MàJ attente` ou `Manquant`. Double-clic sur un mod pour ouvrir sa page Steam Workshop.
5. **Lancement direct** de `arma3_x64.exe` (démarre Steam si arrêté) avec `-noBattlEye`, `-connect`, `-port`, `-password`, `-mod=...` (sans le launcher Bohemia).
6. **Sécurité mot de passe** : aucun mot de passe n'est écrit en dur dans le code. Il est saisi une fois et stocké uniquement dans `config_joueur.json` (exclu par `.gitignore`).

## Fichiers
- `main.py` : interface graphique Tkinter
- `detection_steam.py` : détection Steam, Arma 3, bibliothèques et parser VDF/ACF
- `requete_a2s.py` : client UDP `A2S_INFO` / `A2S_PLAYER`
- `manifeste.py` : lecture des profils serveur, correspondance A2S et vérification des mods
- `lanceur_arma.py` : démarrage Steam + lancement direct `arma3_x64.exe`
- `config_joueur.py` : gestion locale de `config_joueur.json`

## Lancement
```bash
python main.py
```
