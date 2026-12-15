import json
import os
import re
import time
import urllib.parse
import requests
from playwright.sync_api import sync_playwright

DISCORD_WEBHOOK = os.environ.get("DISCORD_WEBHOOK")
SEEN_FILE = "seen.json"
RATIO_PLANCHER = 0.50  # Ignore tout item à moins de 50 % du seuil max (anti-arnaque / boîtes vides)

# ==============================================================================
# SYNONYMES POUR ÉLARGIR LA DÉTECTION (UPC, ETB, BUNDLE, LOTS)
# ==============================================================================
FORMAT_UPC = ["upc", "ultra premium", "ultrapremium"]
FORMAT_ETB = ["etb", "coffret dresseur", "elite trainer", "trainer box"]
FORMAT_BUNDLE = ["bundle", "6 boosters", "six boosters"]
FORMAT_LOT = ["lot ", "lots ", "pack de 2", "x2", "x3", "duo "]

# ==============================================================================
# TA LISTE COMPLÈTE DE RECHERCHES (14 items unitaires + 3 recherches de LOTS)
# ==============================================================================
RECHERCHES = [
    # --- UPC ---
    {
        "nom": "UPC Méga-Dracaufeu X-ex (Flammes Fantasmagoriques)",
        "query": "Dracaufeu",
        "prix_max": 170,
        "groupes_mots": [FORMAT_UPC, ["dracaufeu"]],
    },
    {
        "nom": "UPC Sulfura-ex Team Rocket",
        "query": "Sulfura",
        "prix_max": 190,
        "groupes_mots": [FORMAT_UPC, ["sulfura"]],
    },
    {
        "nom": "UPC Héros Transcendants",
        "query": "Heros Transcendants",
        "prix_max": 215,
        "groupes_mots": [FORMAT_UPC, ["transcendant"]],
    },
    # --- ETB ---
    {
        "nom": "ETB Flammes Fantasmagoriques (ME02)",
        "query": "Flammes Fantasmagoriques",
        "prix_max": 90,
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
        "prix_max": 165,
        "groupes_mots": [FORMAT_ETB, ["prismatiq"]],
    },
    {
        "nom": "ETB 30ᵉ Anniversaire (Pikachu)",
        "query": "30 ans Pokemon",
        "prix_max": 165,
        "groupes_mots": [FORMAT_ETB, ["30 ans", "30e", "anniversaire"]],
    },
    {
        "nom": "ETB Pokémon 151 (EV3.5 — Ronflex)",
        "query": "Pokemon 151",
        "prix_max": 195,
        "groupes_mots": [FORMAT_ETB, ["151"]],
    },
    # --- BUNDLES ---
    {
        "nom": "Bundle Rivalités Destinées (EV10 — 6 boosters)",
        "query": "Rivalites Destinees",
        "prix_max": 65,
        "groupes_mots": [FORMAT_BUNDLE, ["rivalit"]],
    },
    {
        "nom": "Bundle Évolutions Prismatiques (6 boosters)",
        "query": "Evolutions Prismatiques",
        "prix_max": 75,
        "groupes_mots": [FORMAT_BUNDLE, ["prismatiq"]],
    },
    {
        "nom": "Bundle 151 (EV3.5 — 6 boosters)",
        "query": "Pokemon 151",
        "prix_max": 95,
        "groupes_mots": [FORMAT_BUNDLE, ["151"]],
    },
    {
        "nom": "Bundle Héros Transcendants (6 boosters)",
        "query": "Heros Transcendants",
        "prix_max": 60,
        "groupes_mots": [FORMAT_BUNDLE, ["transcendant"]],
    },
    {
        "nom": "Bundle Flammes Fantasmagoriques (6 boosters)",
        "query": "Flammes Fantasmagoriques",
        "prix_max": 50,
        "groupes_mots": [FORMAT_BUNDLE, ["flammes", "fantasmagorique"]],
    },
    # --- LOTS SCELLÉS ---
    {
        "nom": "📦 LOT d'ETB Pokémon",
        "query": "Lot ETB Pokemon",
        "prix_max": 210,
        "groupes_mots": [FORMAT_LOT, FORMAT_ETB, ["pokemon"]],
        "est_lot": True,
    },
    {
        "nom": "📦 LOT de Bundles Pokémon",
        "query": "Lot Bundle Pokemon",
        "prix_max": 125,
        "groupes_mots": [FORMAT_LOT, FORMAT_BUNDLE, ["pokemon"]],
        "est_lot": True,
    },
    {
        "nom": "📦 LOT UPC / Coffrets Pokémon",
        "query": "Lot UPC Pokemon",
        "prix_max": 340,
        "groupes_mots": [FORMAT_LOT, FORMAT_UPC],
        "est_lot": True,
    },
]

# Mots exclus : accessoires/boîtes vides + langues étrangères (focus 100 % FR)
MOTS_EXCLUS = [
    "vide", "empty", "sleeve", "protege", "protège", "booster seul",
    "code", "online", "proxy", "carte seule", "promo seule", "dés", "jeton",
    "livret", "classeur", "affiche", "poster", "acrylique", "protection",
    "boitier", "boîtier", "display case", "tapis", "playmat", "pin's", "pins",
    "english", "anglais", "anglaise", " us ", "(us)", "[us]", " uk ", "(uk)",
    "japonais", "japonaise", "jap", "jpn", "coreen", "coréen", "kr",
    "espagnol", "esp", "italien", "ita", "allemand", "ger", "deu", "chinois"
]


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
    t = f" {texte.lower()} "
    for k, v in remplacements.items():
        t = t.replace(k, v)
    return t


def correspond_criteres(titre_norm, groupes_mots):
    for groupe in groupes_mots:
        if not any(normaliser_texte(variante).strip() in titre_norm for variante in groupe):
            return False
    return True


def envoyer_discord(recherche, titre, prix, url, photo=""):
    if not DISCORD_WEBHOOK:
        return
    if url.startswith("/"):
        url = "https://www.vinted.fr" + url

    couleur = 10181046 if recherche.get("est_lot") else 3066993
    prefixe = "📦 [LOT FR]" if recherche.get("est_lot") else "🚨 [FR]"
    prix_estime_ttc = prix * 1.05 + 5.20  # Estimation protection acheteurs (~5%) + port (~4.50€) + 0.70€

    embed = {
        "title": f"{prefixe} {titre} — {prix:.2f} €",
        "url": url,
        "color": couleur,
        "fields": [
            {"name": "🎯 Recherche", "value": recherche["nom"], "inline": False},
            {"name": "💰 Prix affiché", "value": f"**{prix:.2f} €** (Max : {recherche['prix_max']} €)", "inline": True},
            {"name": "🧾 Coût livré estimé", "value": f"~**{prix_estime_ttc:.2f} €**", "inline": True},
        ],
        "footer": {"text": "Vinted Pokémon Sniper FR • Filtre anti-arnaque (-50%) actif"},
    }
    if photo:
        embed["thumbnail"] = {"url": photo}

    requests.post(DISCORD_WEBHOOK, json={"embeds": [embed]}, timeout=10)


def scanner():
    vus = charger_vus()
    nouveaux_vus = set(vus)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            locale="fr-FR",
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        )
        page = context.new_page()

        page.goto("https://www.vinted.fr/", wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(1500)
        try:
            page.locator("#onetrust-accept-btn-handler").click(timeout=2500)
        except Exception:
            pass

        for r in RECHERCHES:
            prix_min = round(r["prix_max"] * RATIO_PLANCHER, 2)
            print(f"Scan : {r['nom']} ({prix_min} € – {r['prix_max']} €)...")
            items_interceptes = []

            def intercepter_reponse(response):
                if "/catalog/items" in response.url and response.status == 200:
                    try:
                        data = response.json()
                        if "items" in data:
                            items_interceptes.extend(data["items"])
                    except Exception:
                        pass

            page.on("response", intercepter_reponse)

            params = urllib.parse.urlencode({
                "search_text": r["query"],
                "price_from": int(prix_min),
                "price_to": r["prix_max"],
                "order": "newest_first",
                "status_ids[]": [6, 1],
            }, doseq=True)

            url_recherche = f"https://www.vinted.fr/catalog?{params}"

            try:
                page.goto(url_recherche, wait_until="domcontentloaded", timeout=30000)
                page.wait_for_timeout(3000)
            except Exception as e:
                print(f"  -> Info chargement : {e}")

            page.remove_listener("response", intercepter_reponse)

            if not items_interceptes:
                cartes = page.locator('[data-testid*="grid-item"]').all()
                print(f"  -> {len(cartes)} cartes détectées dans le DOM.")
                for carte in cartes:
                    try:
                        lien_el = carte.locator('a[href*="/items/"]').first
                        lien = lien_el.get_attribute("href") or ""
                        if not lien:
                            continue

                        titre_dom = (
                            lien_el.get_attribute("title")
                            or (carte.locator("img").first.get_attribute("alt") if carte.locator("img").count() > 0 else "")
                            or ""
                        )
                        if not titre_dom and "/items/" in lien:
                            slug = lien.split("/items/")[-1].split("?")[0]
                            titre_dom = re.sub(r"^\d+-", "", slug).replace("-", " ")

                        texte = carte.inner_text()
                        m_prix = re.search(r"(\d+[.,]\d{2})\s*€", texte)
                        photo_dom = carte.locator("img").first.get_attribute("src") if carte.locator("img").count() > 0 else ""

                        if titre_dom and m_prix:
                            prix_val = float(m_prix.group(1).replace(",", "."))
                            item_id = lien.split("/items/")[-1].split("-")[0]
                            items_interceptes.append({
                                "id": item_id,
                                "title": titre_dom,
                                "price": {"amount": prix_val},
                                "url": lien,
                                "photo": {"url": photo_dom},
                            })
                    except Exception:
                        pass
            else:
                print(f"  -> {len(items_interceptes)} annonces interceptées via le flux Vinted.")

            for item in items_interceptes:
                item_id = str(item.get("id"))
                if item_id in nouveaux_vus:
                    continue

                titre = item.get("title", "")
                titre_norm = normaliser_texte(titre)

                if any(normaliser_texte(mot).strip() in titre_norm for mot in MOTS_EXCLUS):
                    continue
                if not correspond_criteres(titre_norm, r["groupes_mots"]):
                    continue

                prix_raw = item.get("price", {})
                prix = float(prix_raw.get("amount", 9999)) if isinstance(prix_raw, dict) else float(prix_raw)
                photo = item.get("photo", {}).get("url", "") if isinstance(item.get("photo"), dict) else ""

                if prix_min <= prix <= r["prix_max"]:
                    print(f"  -> BON PLAN FR TROUVÉ : {titre} à {prix} €")
                    envoyer_discord(r, titre, prix, item.get("url", ""), photo)
                    nouveaux_vus.add(item_id)
                    time.sleep(1)

            time.sleep(1.5)

        browser.close()

    sauvegarder_vus(nouveaux_vus)


if __name__ == "__main__":
    scanner()
