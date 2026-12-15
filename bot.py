import json
import os
import time
import urllib.parse
import requests
from playwright.sync_api import sync_playwright

DISCORD_WEBHOOK = os.environ.get("DISCORD_WEBHOOK")
SEEN_FILE = "seen.json"

# ==============================================================================
# SYNONYMES POUR ÉLARGIR LA DÉTECTION (UPC, ETB, BUNDLE)
# ==============================================================================
FORMAT_UPC = ["upc", "ultra premium", "ultrapremium"]
FORMAT_ETB = ["etb", "coffret dresseur", "elite trainer", "trainer box"]
FORMAT_BUNDLE = ["bundle", "6 boosters", "six boosters"]

# ==============================================================================
# TA LISTE COMPLÈTE DE RECHERCHES (14 items, 100 % FR, détection élargie)
# Chaque sous-liste dans "groupes_mots" exige qu'AU MOINS UN mot du groupe soit présent.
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
]

# Mots exclus : accessoires/boîtes vides + langues étrangères (focus 100 % FR)
MOTS_EXCLUS = [
    # Faux positifs & accessoires
    "vide", "empty", "sleeve", "protege", "protège", "booster seul",
    "code", "online", "proxy", "carte seule", "promo seule", "dés", "jeton",
    "livret", "classeur", "affiche", "poster", "acrylique", "protection",
    "boitier", "boîtier", "display case", "tapis", "playmat", "pin's", "pins",
    # Langues étrangères (on garde uniquement le Français)
    "english", "anglais", "anglaise", " us ", "(us)", "[us]", " uk ", "(uk)",
    "japonais", "japonaise", "jap", "jpn", "coreen", "coréen", "kr",
    "espagnol", "esp", "italien", "ita", "allemand", "ger", "deu", "chinois"
]


def charger_vus():
    if os.path.exists(SEEN_FILE):
        with open(SEEN_FILE, "r", encoding="utf-8") as f:
            return set(json.load(f))
    return set()


def sauvegarder_vus(vus):
    liste = list(vus)[-4000:]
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

    embed = {
        "title": f"🚨 [FR] {titre} — {prix:.2f} €",
        "url": url,
        "color": 3066993,
        "fields": [
            {"name": "🎯 Recherche", "value": recherche["nom"], "inline": False},
            {"name": "💰 Prix trouvé", "value": f"**{prix:.2f} €** (Max : {recherche['prix_max']} €)", "inline": True},
        ],
        "footer": {"text": "Vinted Pokémon Sniper FR • Neuf uniquement"},
    }
    if photo:
        embed["thumbnail"] = {"url": photo}

    requests.post(DISCORD_WEBHOOK, json={"embeds": [embed]}, timeout=10)


def envoyer_rapport_test(nb_annonces_analysees, nb_alertes):
    if not DISCORD_WEBHOOK:
        return
    requests.post(
        DISCORD_WEBHOOK,
        json={
            "content": f"✅ **Scan test terminé :** {nb_annonces_analysees} annonces analysées sur Vinted FR, **{nb_alertes}** bon(s) plan(s) envoyé(s)."
        },
        timeout=10,
    )


def scanner():
    vus = charger_vus()
    nouveaux_vus = set(vus)
    total_analysees = 0
    total_alertes = 0

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            locale="fr-FR",
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        )
        page = context.new_page()

        page.goto("https://www.vinted.fr/", wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(2000)
        try:
            page.locator("#onetrust-accept-btn-handler").click(timeout=3000)
        except Exception:
            pass

        for r in RECHERCHES:
            print(f"Scan : {r['nom']} (max {r['prix_max']} €)...")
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
                "price_to": r["prix_max"],
                "order": "newest_first",
                "status_ids[]": [6, 1],
            }, doseq=True)

            url_recherche = f"https://www.vinted.fr/catalog?{params}"

            try:
                page.goto(url_recherche, wait_until="domcontentloaded", timeout=30000)
                page.wait_for_timeout(4000)
            except Exception as e:
                print(f"  -> Info chargement : {e}")

            page.remove_listener("response", intercepter_reponse)

            if not items_interceptes:
                cartes = page.locator('[data-testid*="grid-item"]').all()
                print(f"  -> {len(cartes)} cartes détectées dans le DOM.")
                for carte in cartes:
                    try:
                        lien = carte.locator("a").first.get_attribute("href") or ""
                        texte = carte.inner_text()
                        lignes = [l.strip() for l in texte.split("\n") if l.strip()]
                        titre_dom = next((l for l in lignes if len(l) > 8 and "€" not in l), "")
                        prix_ligne = next((l for l in lignes if "€" in l), "")
                        if lien and titre_dom and prix_ligne:
                            prix_val = float(prix_ligne.replace("€", "").replace(",", ".").strip().split()[0])
                            item_id = lien.split("/items/")[-1].split("-")[0]
                            items_interceptes.append({
                                "id": item_id,
                                "title": titre_dom,
                                "price": {"amount": prix_val},
                                "url": lien,
                            })
                    except Exception:
                        pass
            else:
                print(f"  -> {len(items_interceptes)} annonces interceptées via le flux Vinted.")

            total_analysees += len(items_interceptes)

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

                if prix <= r["prix_max"]:
                    print(f"  -> BON PLAN FR TROUVÉ : {titre} à {prix} €")
                    envoyer_discord(r, titre, prix, item.get("url", ""), photo)
                    nouveaux_vus.add(item_id)
                    total_alertes += 1
                    time.sleep(1)

            time.sleep(2)

        browser.close()

    envoyer_rapport_test(total_analysees, total_alertes)
    sauvegarder_vus(nouveaux_vus)


if __name__ == "__main__":
    scanner()
