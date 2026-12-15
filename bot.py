import json
import os
import time
import urllib.parse
import requests

DISCORD_WEBHOOK = os.environ.get("DISCORD_WEBHOOK")
SEEN_FILE = "seen.json"

# ==============================================================================
# TA LISTE DE RECHERCHES (Modifiable très facilement quand tu veux)
# ==============================================================================
RECHERCHES = [
    {
        "nom": "UPC Méga-Dracaufeu X-ex (Flammes Fantasmagoriques)",
        "query": "UPC Dracaufeu Flammes Fantasmagoriques",
        "prix_max": 145,
        "mots_obligatoires": ["upc", "dracaufeu"],
    },
    {
        "nom": "UPC Sulfura-ex Team Rocket",
        "query": "UPC Sulfura",
        "prix_max": 160,
        "mots_obligatoires": ["upc", "sulfura"],
    },
    {
        "nom": "ETB Flammes Fantasmagoriques",
        "query": "ETB Flammes Fantasmagoriques",
        "prix_max": 70,
        "mots_obligatoires": ["etb", "flammes"],
    },
]

# Mots exclus pour éviter les faux positifs (boîtes vides, sleeves, cartes seules...)
MOTS_EXCLUS = [
    "vide", "empty", "sleeve", "protege", "protège", "booster seul",
    "code", "online", "proxy", "carte seule", "promo seule", "dés", "jeton",
    "livret", "classeur", "affiche", "poster", "acrylique", "protection"
]


def charger_vus():
    if os.path.exists(SEEN_FILE):
        with open(SEEN_FILE, "r", encoding="utf-8") as f:
            return set(json.load(f))
    return set()


def sauvegarder_vus(vus):
    # On garde les 1000 derniers IDs pour garder un fichier léger
    liste = list(vus)[-1000:]
    with open(SEEN_FILE, "w", encoding="utf-8") as f:
        json.dump(liste, f, indent=2)


def creer_session_vinted():
    session = requests.Session()
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "fr-FR,fr;q=0.9",
        "Referer": "https://www.vinted.fr/",
    })
    # Récupération automatique du cookie de session Vinted
    session.get("https://www.vinted.fr/", timeout=15)
    return session


def envoyer_discord(recherche, item, prix):
    if not DISCORD_WEBHOOK:
        print("ERREUR : Secret DISCORD_WEBHOOK manquant.")
        return

    titre = item.get("title", "Annonce Vinted")
    url = item.get("url", "")
    photo = item.get("photo", {}).get("url", "")
    vendeur = item.get("user", {}).get("login", "Inconnu")
    etat = item.get("status", "Non précisé")

    embed = {
        "title": f"🚨 {titre} — {prix:.2f} €",
        "url": url,
        "color": 3066993,  # Vert
        "fields": [
            {"name": "🎯 Recherche", "value": recherche["nom"], "inline": False},
            {"name": "💰 Prix trouvé", "value": f"**{prix:.2f} €** (Max : {recherche['prix_max']} €)", "inline": True},
            {"name": "📦 État", "value": etat, "inline": True},
            {"name": "👤 Vendeur", "value": vendeur, "inline": True},
        ],
        "footer": {"text": "Vinted Pokémon Sniper • Clique sur le titre pour ouvrir"},
    }
    if photo:
        embed["thumbnail"] = {"url": photo}

    requests.post(DISCORD_WEBHOOK, json={"embeds": [embed]}, timeout=10)


def scanner():
    vus = charger_vus()
    nouveaux_vus = set(vus)
    session = creer_session_vinted()

    for r in RECHERCHES:
        print(f"Scan : {r['nom']} (max {r['prix_max']} €)...")
        params = urllib.parse.urlencode({
            "search_text": r["query"],
            "price_to": r["prix_max"],
            "order": "newest_first",
            "per_page": 20,
            # status_ids[]=6 (Neuf avec étiquette) & 1 (Neuf sans étiquette)
            "status_ids[]": [6, 1],
        }, doseq=True)

        api_url = f"https://www.vinted.fr/api/v2/catalog/items?{params}"

        try:
            resp = session.get(api_url, timeout=15)
            if resp.status_code != 200:
                print(f"Erreur HTTP {resp.status_code} pour {r['nom']}")
                continue

            items = resp.json().get("items", [])
            for item in items:
                item_id = str(item.get("id"))
                if item_id in nouveaux_vus:
                    continue

                titre_min = item.get("title", "").lower()

                # Vérification des mots exclus (boîte vide, sleeve, etc.)
                if any(mot in titre_min for mot in MOTS_EXCLUS):
                    continue

                # Vérification que les mots clés essentiels sont dans le titre
                if not all(mot in titre_min for mot in r["mots_obligatoires"]):
                    continue

                prix = float(item.get("price", {}).get("amount", 9999))
                if prix <= r["prix_max"]:
                    print(f"  -> TROUVÉ : {item.get('title')} à {prix} €")
                    envoyer_discord(r, item, prix)
                    nouveaux_vus.add(item_id)
                    time.sleep(1)

        except Exception as e:
            print(f"Erreur sur {r['nom']} : {e}")

        time.sleep(2)

    sauvegarder_vus(nouveaux_vus)


if __name__ == "__main__":
    scanner()
