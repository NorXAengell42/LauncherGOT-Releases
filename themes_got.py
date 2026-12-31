# -*- coding: utf-8 -*-
"""
Palettes de couleurs sobres (DA Arma 3 / G.O.T) partagées entre
le Launcher G.O.T (main.py) et le panneau serveur (panneau_serveur.py).
"""

THEME_DEFAUT = "acier"

THEMES_GOT = {
    "acier": {
        "libelle": "Acier NATO (défaut)",
        "fond": "#14171B",
        "carte": "#1A1F25",
        "carte_alt": "#21272F",
        "bordure": "#343D48",
        "bordure_vive": "#4E5D6E",
        "texte": "#E2E5E9",
        "texte_secondaire": "#969EA8",
        "accent": "#5E7E99",
        "accent_survol": "#7397B5",
        "vert": "#6EA36A",
        "vert_fonce": "#3E6240",
        "rouge": "#A9443E",
        "rouge_fonce": "#752E2A",
        "orange": "#C8A24B",
        "bouton_neutre": "#21272F",
        "bouton_survol": "#2B333E",
    },
    "sable": {
        "libelle": "Arma 3 Sable / Acier",
        "fond": "#15171A",
        "carte": "#1B1E22",
        "carte_alt": "#22262B",
        "bordure": "#363C44",
        "bordure_vive": "#525A66",
        "texte": "#E2E5E9",
        "texte_secondaire": "#969EA8",
        "accent": "#B89558",
        "accent_survol": "#CFA968",
        "vert": "#6EA36A",
        "vert_fonce": "#3E6240",
        "rouge": "#A9443E",
        "rouge_fonce": "#752E2A",
        "orange": "#C8A24B",
        "bouton_neutre": "#22262B",
        "bouton_survol": "#2A2F36",
    },
    "olive": {
        "libelle": "Arma 3 Olive",
        "fond": "#161815",
        "carte": "#1D201B",
        "carte_alt": "#252922",
        "bordure": "#394035",
        "bordure_vive": "#55604E",
        "texte": "#E2E5E9",
        "texte_secondaire": "#9AA195",
        "accent": "#7F8E5D",
        "accent_survol": "#96A770",
        "vert": "#6EA36A",
        "vert_fonce": "#475E3E",
        "rouge": "#A9443E",
        "rouge_fonce": "#752E2A",
        "orange": "#C8A24B",
        "bouton_neutre": "#252922",
        "bouton_survol": "#2E332A",
    },
    "got": {
        "libelle": "G.O.T Noir & Rouge Sobre",
        "fond": "#111113",
        "carte": "#18181B",
        "carte_alt": "#202024",
        "bordure": "#33333A",
        "bordure_vive": "#503436",
        "texte": "#E2E5E9",
        "texte_secondaire": "#96969E",
        "accent": "#9E2F2A",
        "accent_survol": "#B83A34",
        "vert": "#6EA36A",
        "vert_fonce": "#3E6240",
        "rouge": "#B83A34",
        "rouge_fonce": "#752622",
        "orange": "#C8A24B",
        "bouton_neutre": "#202024",
        "bouton_survol": "#2A2A30",
    },
}


def obtenir_theme(cle):
    """Retourne le dictionnaire palette pour la clé donnée (repli sur Acier NATO)."""
    cle_propre = str(cle or "").strip().lower()
    if cle_propre not in THEMES_GOT:
        cle_propre = THEME_DEFAUT
    return dict(THEMES_GOT[cle_propre])


def options_themes():
    """Retourne la liste ordonnée des couples (clé, libellé)."""
    return [(cle, donnees["libelle"]) for cle, donnees in THEMES_GOT.items()]
