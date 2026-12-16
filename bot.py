import json
import os
import re
import sys
import time
import urllib.parse
import requests
from playwright.sync_api import sync_playwright

DISCORD_WEBHOOK = os.environ.get("DISCORD_WEBHOOK")
DISCORD_WEBHOOK_LOGS = os.environ.get("DISCORD_WEBHOOK_LOGS")
SEEN_FILE = "seen.json"
STATS_FILE = "stats_session.json"
RATIO_PLANCHER = 0.50  # Anti-arnaque : ignore tout ce qui est à moins de 50 % du seuil max

# ==============================================================================
# SYNONYMES POUR ÉLARGIR LA DÉTECTION (UPC, ETB, BUNDLE)
# ==============================================================================
FORMAT_UPC = ["upc", "ultra premium", "ultrapremium"]
FORMAT_ETB = ["etb", "coffret dresseur", "elite trainer", "trainer box"]
FORMAT_BUNDLE = ["bundle", "6 boosters", "six boosters"]

# ==============================================================================
# TA LISTE DE RECHERCHES (14 ITEMS, ÉDITION FRANÇAISE UNIQUEMENT)
# ==============================================================================
RECHERCHES = [
    # --- UPC ---
    {
        "nom": "UPC Méga-Dracaufeu X-ex (Flammes Fantasmagoriques)",
        "query": "Dracaufeu",
        "prix_max": 180,
        "groupes_mots": [FORMAT_UPC, ["dracaufeu"]],
    },
    {
        "nom": "UPC Sulfura-ex Team Rocket",
        "query": "Sulfura",
        "prix_max": 220,
        "groupes_mots": [FORMAT_UPC, ["sulfura"]],
    },
    # --- ETB ---
    {
        "nom": "ETB Flammes Fantasmagoriques (ME02)",
        "query": "Flammes Fantasmagoriques",
        "prix_max": 85,
        "groupes_mots": [FORMAT_ETB, ["flammes", "fantasmagorique"]],
    },
    {
        "nom": "ETB Rivalités Destinées (EV10)",
        "query": "Rivalites Destinees",
        "prix_max": 115,
        "groupes_mots": [FORMAT_ETB, ["rivalit"]],
    },
    {
        "nom": "ETB Méga-Évolution (ME01 — Lucario / Gardevoir)",
        "query": "Mega Evolution Pokemon",
        "prix_max": 90,
        "groupes_mots": [FORMAT_ETB, ["mega evolution", "mega-evolution"]],
    },
    {
        "nom": "ETB Évolutions Prismatiques (EV8.5)",
        "query": "Evolutions Prismatiques",
        "prix_max": 105,
        "groupes_mots": [FORMAT_ETB, ["prismatiq"]],
    },
    {
        "nom": "ETB Héros Transcendants",
        "query": "Heros Transcendants",
        "prix_max": 110,
        "groupes_mots": [FORMAT_ETB, ["transcendant"]],
    },
    {
        "nom": "ETB 30ᵉ Anniversaire (Pikachu)",
        "query": "30 ans Pokemon",
        "prix_max": 125,
        "groupes_mots": [FORMAT_ETB, ["30 ans", "30e", "anniversaire"]],
    },
    # --- BUNDLES ---
    {
        "nom": "Bundle Rivalités Destinées (EV10 — 6 boosters)",
        "query": "Rivalites Destinees",
        "prix_max": 70,
        "groupes_mots": [FORMAT_BUNDLE, ["rivalit"]],
    },
    {
        "nom": "Bundle Évolutions Prismatiques (6 boosters)",
        "query": "Evolutions Prismatiques",
        "prix_max": 50,
        "groupes_mots": [FORMAT_BUNDLE, ["prismatiq"]],
    },
    {
        "nom": "Bundle Pokémon 151 (EV3.5 — 6 boosters)",
        "query": "Pokemon 151",
        "prix_max": 100,
        "groupes_mots": [FORMAT_BUNDLE, ["151"]],
    },
    {
        "nom": "Bundle Héros Transcendants (6 boosters)",
        "query": "Heros Transcendants",
        "prix_max": 50,
        "groupes_mots": [FORMAT_BUNDLE, ["transcendant"]],
    },
    {
        "nom": "Bundle Flammes Fantasmagoriques (6 boosters)",
        "query": "Flammes Fantasmagoriques",
        "prix_max": 45,
        "groupes_mots": [FORMAT_BUNDLE, ["flammes", "fantasmagorique"]],
    },
    {
        "nom": "Bundle 30ᵉ Anniversaire (6 boosters)",
        "query": "30 ans Pokemon",
        "prix_max": 50,
        "groupes_mots": [FORMAT_BUNDLE, ["30 ans", "30e", "anniversaire"]],
    },
]

# Mots exclus : boîtes vides, accessoires, lots et produits en langue étrangère
MOTS_EXCLUS = [
    "vide", "empty", "sleeve", "protege", "protège", "booster seul",
    "code", "online", "proxy", "carte seule", "promo seule", "dés", "jeton",
    "livret", "classeur", "affiche", "poster", "acrylique", "protection",
    "boitier", "boîtier", "display case", "tapis", "playmat", "pin's", "pins",
    "lot", "lots",
    "english", "anglais", "anglaise", "eng", "en",
    "us", "uk", "version anglaise", "version us",
    "japonais", "japonaise", "jap", "jpn", "jp",
    "coreen", "coréen", "coreenne", "coréenne", "kr", "kor",
    "espagnol", "espagnole", "esp", "es", "spanish",
    "italien", "italienne", "ita", "it", "italian",
    "allemand", "allemande", "ger", "deu", "de", "german", "deutsch",
    "neerlandais", "néerlandais", "nl", "dutch",
    "chinois", "cn", "chinese"
]

# Mots qui appliquent un gros malus (-50 pts) sans bloquer l'envoi
MOTS_RISQUE = [
    "reconditionn", "boite ouverte", "coffret ouvert", "ouvert",
    "deball", "abim", "incomplet", "sans booster", "occasion"
]
MOTS_CONFIANCE = ["scell", "neuf", "blister", "usine", "jamais ouvert"]


def charger_vus():
    if os.path.exists(SEEN_FILE):
        try:
            with open(SEEN_FILE, "r", encoding="utf-8") as f:
                contenu = f.read().strip()
                if contenu:
                    return set(json.loads(contenu))
        except Exception:
            pass
    return set()


def sauvegarder_vus(vus):
    liste = list(vus)[-5000:]
    with open(SEEN_FILE, "w", encoding="utf-8") as f:
        json.dump(liste, f, indent=2)


def normaliser_texte(texte):
    remplacements = {
        "é": "e", "è": "e", "ê": "e", "ë": "e",
        "à": "a", "â": "a", "î": "i", "ï": "i",
        "ô": "o", "ù": "u", "û": "u", "ç": "c",
    }
    t = re.sub(r"[^a-z0-9éèêëàâîïôùûüç-]+", " ", texte.lower())
    for k, v in remplacements.items():
        t = t.replace(k, v)
    return f" {t.strip()} "


def contient_mot_exclu(titre_norm):
    for mot in MOTS_EXCLUS:
        mot_norm = normaliser_texte(mot).strip()
        if mot_norm and f" {mot_norm} " in titre_norm:
            return True
    return False


def correspond_criteres(titre_norm, groupes_mots):
    for groupe in groupes_mots:
        if not any(normaliser_texte(variante).strip() in titre_norm for variante in groupe):
            return False
    return True


def a_mot_risque_affirmatif(titre_norm):
    """Détecte un mot à risque uniquement s'il n'est pas précédé d'une négation."""
    negations = ("non", "pas", "jamais", "ni", "sans", "aucun")
    for mot in MOTS_RISQUE:
        for match in re.finditer(rf"(?:\b([a-z0-9-]+)\s+)?\b{re.escape(mot)}[a-z]*\b", titre_norm):
            mot_precedent = match.group(1) or ""
            if mot_precedent not in negations:
                return True
    return False


def evaluer_offre(recherche, titre_norm, prix, item):
    """Calcule la remise, l'indice de fiabilité (/100), le badge et la couleur Discord."""
    prix_max = recherche["prix_max"]
    remise_pct = max(0.0, ((prix_max - prix) / prix_max) * 100)
    economie_eur = max(0.0, prix_max - prix)

    # --- 1. Indice de fiabilité (base 75/100) ---
    score = 75
    raisons = []
    risque_detecte = False

    if any(m in titre_norm for m in MOTS_CONFI
