import json
import os
import re
import time
import urllib.parse
import requests
from playwright.sync_api import sync_playwright

DISCORD_WEBHOOK = os.environ.get("DISCORD_WEBHOOK")
RETAIL_SEEN_FILE = "retail_seen.json"

# ==============================================================================
# SYNONYMES DES FORMATS SCELLÉS
# ==============================================================================
FORMAT_UPC = ["upc", "ultra premium", "ultrapremium"]
FORMAT_ETB = ["etb", "coffret dresseur", "elite trainer", "trainer box"]
FORMAT_BUNDLE = ["bundle", "6 boosters", "six boosters"]

# ==============================================================================
# PRODUITS CIBLÉS EN RÉASSORT RETAIL (PRIX MAGASIN OFFICIEL UNIQUEMENT)
# ==============================================================================
PRODUITS_RETAIL = [
    # --- UPC (Prix Retail : ~149,99 € -> plafond 165 €) ---
    {
        "nom": "UPC Méga-Dracaufeu X-ex (Flammes Fantasmagoriques)",
        "query": "UPC Dracaufeu Pokemon",
        "prix_max": 165,
        "groupes_mots": [FORMAT_UPC, ["dracaufeu"]],
    },
    {
        "nom": "UPC Sulfura-ex Team Rocket",
        "query": "UPC Sulfura Pokemon",
        "prix_max": 165,
        "groupes_mots": [FORMAT_UPC, ["sulfura"]],
    },
    {
        "nom": "UPC Héros Transcendants",
        "query": "UPC Heros Transcendants",
        "prix_max": 165,
        "groupes_mots": [FORMAT_UPC, ["transcendant"]],
    },
    # --- ETB (Prix Retail : 59,99 € à 64,99 € -> plafond 68 €) ---
    {
        "nom": "ETB Flammes Fantasmagoriques (ME02)",
        "query": "ETB Flammes Fantasmagoriques",
        "prix_max": 68,
        "groupes_mots": [FORMAT_ETB, ["flammes", "fantasmagorique"]],
    },
    {
        "nom": "ETB Rivalités Destinées (EV10)",
        "query": "ETB Rivalites Destinees",
        "prix_max": 68,
        "groupes_mots": [FORMAT_ETB, ["rivalit"]],
    },
    {
        "nom": "ETB Méga-Évolution (ME01)",
        "query": "ETB Mega Evolution Pokemon",
        "prix_max": 68,
        "groupes_mots": [FORMAT_ETB, ["mega evolution", "mega-evolution"]],
    },
    {
        "nom": "ETB Évolutions Prismatiques (EV8.5)",
        "query": "ETB Evolutions Prismatiques",
        "prix_max": 68,
        "groupes_mots": [FORMAT_ETB, ["prismatiq"]],
    },
    {
        "nom": "ETB 30ᵉ Anniversaire (Pikachu)",
        "query": "ETB 30 ans Pokemon",
        "prix_max": 70,
        "groupes_mots": [FORMAT_ETB, ["30 ans", "30e", "anniversaire"]],
    },
    # --- BUNDLES (Prix Retail : 34,99 € -> plafond 42 €) ---
    {
        "nom": "Bundle Flammes Fantasmagoriques",
        "query": "Bundle Flammes Fantasmagoriques",
        "prix_max": 42,
        "groupes_mots": [FORMAT_BUNDLE, ["flammes", "fantasmagorique"]],
    },
    {
        "nom": "Bundle Rivalités Destinées",
        "query": "Bundle Rivalites Destinees",
        "prix_max": 42,
        "groupes_mots": [FORMAT_BUNDLE, ["rivalit"]],
    },
    {
        "nom": "Bundle Évolutions Prismatiques",
        "query": "Bundle Evolutions Prismatiques",
        "prix_max": 42,
        "groupes_mots": [FORMAT_BUNDLE, ["prismatiq"]],
    },
    {
        "nom": "Bundle Héros Transcendants",
        "query": "Bundle Heros Transcendants",
        "prix_max": 42,
        "groupes_mots": [FORMAT_BUNDLE, ["transcendant"]],
    },
]

# ==============================================================================
# ENSEIGNES RETAIL FRANÇAISES SURVEILLÉES (Pages de recherche officielles)
# ==============================================================================
ENSEIGNES = [
    {
        "nom": "Smyths Toys France",
        "url_recherche": "https://www.smythstoys.com/fr/fr-fr/search/?text={query}",
        "domaine": "https://www.smythstoys.com",
        "mots_indisponible": ["épuisé", "epuise", "indisponible", "rupture", "bientôt disponible", "bientot disponible"],
    },
    {
        "nom": "Cultura",
        "url_recherche": "https://www.cultura.com/catalogsearch/result/?q={query}",
        "domaine": "https://www.cultura.com",
        "mots_indisponible": ["épuisé", "epuise", "indisponible", "rupture", "temporairement indisponible"],
    },
    {
        "nom": "Fnac (Vendu par Fnac uniquement)",
        "url_recherche": "https://www.fnac.com/SearchResult/ResultList.aspx?Search={query}&sl",
        "domaine": "https://www.fnac.com",
        "mots_indisponible": ["indisponible", "épuisé", "epuise", "vendeurs partenaires", "marketplace"],
    },
    {
        "nom": "Micromania-Zing",
        "url_recherche": "https://www.micromania.fr/on/demandware.store/Sites-Micromania-Site/default/Search-Show?q={query}",
        "domaine": "https://www.micromania.fr",
        "mots_indisponible": ["épuisé", "epuise", "indisponible", "rupture de stock"],
    },
    {
        "nom": "King Jouet",
        "url_recherche": "https://www.king-jouet.com/recherche/resultat.htm?q={query}",
        "domaine": "https://www.king-jouet.com",
        "mots_indisponible": ["épuisé", "epuise", "indisponible", "rupture"],
    },
]

MOTS_EXCLUS_RETAIL = [
    "vide", "protege", "protège", "acrylique", "classeur", "portfolio",
    "sleeve", "boitier", "boîtier", "occasion", "reconditionne"
]


def charger_vus():
    if os.path.exists(RETAIL_SEEN_FILE):
        with open(RETAIL_SEEN_FILE, "r", encoding="utf-8") as f:
            return set(json.load(f))
    return set()


def sauvegarder_vus(vus):
    liste = list(vus)[-2000:]
    with open(RETAIL_SEEN_FILE, "w", encoding="utf-8") as f:
        json.dump(liste, f, indent=2)


def normaliser_texte(texte):
    remplacements = {
        "é": "e", "è": "e", "ê": "e", "ë": "e",
        "à": "a", "â": "a", "î": "i", "ï": "i",
        "ô": "o", "ù": "u", "û": "u", "ç": "c",
    }
    t = f" {texte.lower()} "
    for k, v in remplacements.items():
        t = t.replace(k, v)
    return t


def correspond_criteres(titre_norm, groupes_mots):
    for groupe in groupes_mots:
        if not any(normaliser_texte(variante).strip() in titre_norm for variante in groupe):
            return False
    return True


def envoyer_discord_retail(enseigne, produit, titre, prix, url):
    if not DISCORD_WEBHOOK:
        return
    if url.startswith("/"):
        url = enseigne["domaine"] + url

    embed = {
        "title": f"🏪 [RÉASSORT RETAIL] {titre} — {prix:.2f} €",
        "url": url,
        "color": 15844367,  # Or / Jaune vif pour distinguer des alertes Vinted
        "fields": [
            {"name": "🏬 Enseigne", "value": f"**{enseigne['nom']}**", "inline": True},
            {"name": "💰 Prix magasin", "value": f"**{prix:.2f} €** (Max MSRP : {produit['prix_max']} €)", "inline": True},
            {"name": "🎯 Produit ciblé", "value": produit["nom"], "inline": False},
        ],
        "footer": {"text": "Retail Pokémon Sniper FR • Dépêche-toi avant la rupture !"},
    }
    requests.post(DISCORD_WEBHOOK, json={"embeds": [embed]}, timeout=10)


def scanner_retail():
    vus = charger_vus()
    nouveaux_vus = set(vus)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            locale="fr-FR",
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        )
        page = context.new_page()

        for produit in PRODUITS_RETAIL:
            q_encoded = urllib.parse.quote_plus(produit["query"])
            print(f"=== Recherche Retail : {produit['nom']} (max {produit['prix_max']} €) ===")

            for enseigne in ENSEIGNES:
                url_search = enseigne["url_recherche"].format(query=q_encoded)
                try:
                    page.goto(url_search, wait_until="domcontentloaded", timeout=25000)
                    page.wait_for_timeout(3000)

                    # Analyse de tous les liens produits contenant un prix sur la page
                    liens = page.locator("a[href]").all()
                    for lien_el in liens[:120]:
                        href = lien_el.get_attribute("href") or ""
                        if not href or href.startswith("#") or "javascript:" in href:
                            continue

                        # On remonte au conteneur parent de la carte produit
                        carte = lien_el.locator("xpath=ancestor::*[self::article or self::li or self::div][1]")
                        bloc_texte = carte.inner_text() if carte.count() > 0 else lien_el.inner_text()
                        if "€" not in bloc_texte or len(bloc_texte) > 600:
                            continue

                        bloc_norm = normaliser_texte(bloc_texte)

                        # Vérifie disponibilité (aucun mot d'indisponibilité)
                        if any(normaliser_texte(indispo).strip() in bloc_norm for indispo in enseigne["mots_indisponible"]):
                            continue

                        # Vérifie exclusions & correspondance produit
                        if any(normaliser_texte(ex).strip() in bloc_norm for ex in MOTS_EXCLUS_RETAIL):
                            continue
                        if not correspond_criteres(bloc_norm, produit["groupes_mots"]):
                            continue

                        # Extraction du prix
                        m_prix = re.search(r"(\d{2,3})[.,](\d{2})\s*€", bloc_texte)
                        if not m_prix:
                            continue
                        prix = float(f"{m_prix.group(1)}.{m_prix.group(2)}")

                        # Vérifie que le prix est bien le prix Retail (et pas > 15 € pour éviter les boosters seuls)
                        if 18 <= prix <= produit["prix_max"]:
                            cle_unique = f"{enseigne['nom']}|{href.split('?')[0]}|{prix}"
                            if cle_unique in nouveaux_vus:
                                continue

                            titre_propre = (
                                lien_el.get_attribute("title")
                                or lien_el.inner_text().strip().split("\n")[0]
                                or produit["nom"]
                            )[:120]

                            print(f"  -> DISPO CHEZ {enseigne['nom']} : {titre_propre} à {prix} € !")
                            envoyer_discord_retail(enseigne, produit, titre_propre, prix, href)
                            nouveaux_vus.add(cle_unique)
                            time.sleep(1)

                except Exception as e:
                    print(f"  -> {enseigne['nom']} : erreur/blocage ({str(e)[:60]})")

                time.sleep(1)

        browser.close()

    sauvegarder_vus(nouveaux_vus)


if __name__ == "__main__":
    scanner_retail()
