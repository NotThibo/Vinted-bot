import json
import os
import re
import time
import urllib.parse
import requests
from playwright.sync_api import sync_playwright

DISCORD_WEBHOOK = os.environ.get("DISCORD_WEBHOOK")
SEEN_FILE = "seen.json"
RATIO_PLANCHER = 0.50  # Anti-arnaque : ignore tout ce qui est à moins de 50 % du seuil max

# ==============================================================================
# SYNONYMES POUR ÉLARGIR LA DÉTECTION (UPC, ETB, BUNDLE)
# ==============================================================================
FORMAT_UPC = ["upc", "ultra premium", "ultrapremium"]
FORMAT_ETB = ["etb", "coffret dresseur", "elite trainer", "trainer box"]
FORMAT_BUNDLE = ["bundle", "6 boosters", "six boosters"]

# ==============================================================================
# TA NOUVELLE LISTE DE RECHERCHES (14 ITEMS, ÉDITION FRANÇAISE UNIQUEMENT)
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

    # Analyse des mots du titre (avec gestion des négations)
    if any(m in titre_norm for m in MOTS_CONFIANCE):
        score += 10
        raisons.append("mention scellé/neuf")
    if a_mot_risque_affirmatif(titre_norm):
        score -= 50
        risque_detecte = True
        raisons.append("🚨 reconditionné / ouvert / ambigu détecté")

    # Analyse du vendeur (si données API disponibles)
    user = item.get("user") if isinstance(item.get("user"), dict) else {}
    nb_avis = user.get("feedback_count")
    note_vendeur = user.get("feedback_reputation")  # entre 0.0 et 1.0 sur Vinted
    vendeur_nom = user.get("login", "Inconnu")

    if nb_avis is not None:
        if nb_avis == 0:
            score -= 25
            vendeur_txt = f"{vendeur_nom} (🆕 0 avis)"
            raisons.append("nouveau vendeur (0 avis)")
        elif nb_avis >= 10 and (note_vendeur is None or note_vendeur >= 0.9):
            score += 15
            note_sur_5 = f"{note_vendeur * 5:.1f}★" if note_vendeur is not None else "OK"
            vendeur_txt = f"{vendeur_nom} ({nb_avis} avis • {note_sur_5})"
        else:
            note_sur_5 = f"{note_vendeur * 5:.1f}★" if note_vendeur is not None else "?"
            vendeur_txt = f"{vendeur_nom} ({nb_avis} avis • {note_sur_5})"
    else:
        vendeur_txt = "Non précisé (mode secours)"

    # Analyse de l'état indiqué sur Vinted
    statut_vinted = item.get("status", "")
    if "étiquette" in str(statut_vinted).lower() and "avec" in str(statut_vinted).lower():
        score += 5

    # Prix anormalement bas (< 60 % du prix max) = vigilance supplémentaire
    if remise_pct >= 40 and (nb_avis is None or nb_avis < 5):
        score -= 10
        raisons.append("prix très bas + peu d'avis")

    score = max(10, min(100, score))

    # --- 2. Choix de la couleur et du badge ---
    if risque_detecte or score < 60:
        couleur = 15105570  # Orange (#E67E22) — À vérifier
        badge = "⚠️ À VÉRIFIER (Reconditionné / Ouvert / Vigilance)"
    elif remise_pct >= 35:
        couleur = 10181046  # Violet (#9B59B6) — Pépite / Erreur de prix
        badge = "🚨 PÉPITE / ERREUR DE PRIX"
    elif remise_pct >= 20:
        couleur = 3066993   # Vert (#2ECC71) — Grosse affaire
        badge = "🔥 GROSSE AFFAIRE"
    elif remise_pct >= 5:
        couleur = 3447003   # Bleu (#3498DB) — Bonne offre
        badge = "✅ BONNE OFFRE"
    else:
        couleur = 9807270   # Gris (#95A5A6) — Au prix cible
        badge = "📌 AU PRIX CIBLE"

    return {
        "remise_pct": remise_pct,
        "economie_eur": economie_eur,
        "score": score,
        "couleur": couleur,
        "badge": badge,
        "vendeur_txt": vendeur_txt,
        "raisons": raisons,
    }


def envoyer_discord(recherche, titre, prix, url, photo="", item=None):
    if not DISCORD_WEBHOOK:
        return
    if item is None:
        item = {}
    if url.startswith("/"):
        url = "https://www.vinted.fr" + url

    titre_norm = normaliser_texte(titre)
    analyse = evaluer_offre(recherche, titre_norm, prix, item)

    prix_estime_ttc = prix * 1.05 + 5.20
    seuil_revente_urssaf = prix_estime_ttc * 1.14  # Seuil +14 % pour couvrir les charges

    alertes_txt = ""
    if analyse["raisons"]:
        alertes_txt = f"\n🔎 *Points relevés : {', '.join(analyse['raisons'])}*"

    embed = {
        "title": f"{analyse['badge']} | {titre} — {prix:.2f} €",
        "url": url,
        "color": analyse["couleur"],
        "description": (
            f"🛡️ **Indice de fiabilité : {analyse['score']}/100** • "
            f"📉 **Remise : -{analyse['remise_pct']:.0f} %** (-{analyse['economie_eur']:.2f} €)"
            f"{alertes_txt}"
        ),
        "fields": [
            {"name": "🎯 Recherche", "value": recherche["nom"], "inline": False},
            {
                "name": "💰 Prix affiché",
                "value": f"**{prix:.2f} €** (Max : {recherche['prix_max']} €)",
                "inline": True,
            },
            
            {
                "name": "Cout livre estime",
                "value": f"~**{prix_estime_ttc:.2f} EUR** *(Revente min : {seuil_revente_urssaf:.2f} EUR)*",
                "inline": True,
            },
            {
            "name": "Vendeur",
            "value": analyse["vendeur_txt"],
            "inline": False,
        },
    ],
    "footer": {"text": "Vinted Pokémon Sniper • Édition Française uniquement"},
}
