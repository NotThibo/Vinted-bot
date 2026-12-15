import json
import os
import re
import time
import urllib.parse
from curl_cffi import requests

DISCORD_WEBHOOK = os.environ.get("DISCORD_WEBHOOK")
SEEN_FILE = "seen.json"

# ==============================================================================
# TA LISTE DE RECHERCHES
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
    liste = list(vus)[-1000:]
    with open(SEEN_FILE, "w", encoding="utf-8") as f:
        json.dump(liste, f, indent=2)


def envoyer_discord_test():
    if DISCORD_WEBHOOK:
        requests.post(
            DISCORD_WEBHOOK,
            json={"content": "✅ **Bot Vinted Pokémon connecté et opérationnel !** Je surveille tes recherches toutes les 10 minutes."},
            timeout=10,
        )


def envoyer_discord(recherche, item, prix):
    if not DISCORD_WEBHOOK:
        print("ERREUR : Secret DISCORD_WEBHOOK manquant.")
        return

    titre = item.get("title", "Annonce Vinted")
    url = item.get("url", "")
    if url.startswith("/"):
        url = "https://www.vinted.fr" + url
    photo = item.get("photo", {}).get("url", "") if isinstance(item.get("photo"), dict) else ""
    vendeur = item.get("user", {}).get("login", "Inconnu") if isinstance(item.get("user"), dict) else "Inconnu"
    etat = item.get("status", "Neuf")

    embed = {
        "title": f"🚨 {titre} — {prix:.2f} €",
        "url": url,
        "color": 3066993,
        "fields": [
            {"name": "🎯 Recherche", "value": recherche["nom"], "inline": False},
            {"name": "💰 Prix trouvé", "value": f"**{prix:.2f} €** (Max : {recherche['prix_max']} €)", "inline": True},
            {"name": "📦 État", "value": str(etat), "inline": True},
            {"name": "👤 Vendeur", "value": str(vendeur), "inline": True},
        ],
        "footer": {"text": "Vinted Pokémon Sniper • Clique sur le titre pour ouvrir"},
    }
    if photo:
        embed["thumbnail"] = {"url": photo}

    requests.post(DISCORD_WEBHOOK, json={"embeds": [embed]}, timeout=10)


def extraire_items_depuis_html(html):
    """Extrait les annonces JSON embarquées dans le code Next.js/HTML de Vinted."""
    items = []
    # Recherche des objets contenant "id", "title", "price" et "url" dans le payload HTML
    blocs = re.findall(r'\{"id":(\d+),"title":"(.*?)".*?"price":\{"amount":"([\d.]+)".*?"url":"(.*?)"', html)
    for item_id, titre, montant, url in blocs:
        try:
            titre_decode = json.loads(f'"{titre}"')
        except Exception:
            titre_decode = titre
        items.append({
            "id": item_id,
            "title": titre_decode,
            "price": {"amount": montant},
            "url": url.replace("\\/", "/"),
        })
    return items


def scanner():
    premiere_fois = not os.path.exists(SEEN_FILE)
    vus = charger_vus()
    nouveaux_vus = set(vus)

    session = requests.Session(impersonate="chrome")
    session.headers.update({
        "Accept-Language": "fr-FR,fr;q=0.9",
        "Referer": "https://www.vinted.fr/",
    })

    # Initialisation de la session Vinted
    home = session.get("https://www.vinted.fr/", timeout=20)
    print(f"Connexion accueil Vinted : HTTP {home.status_code}")

    if premiere_fois:
        envoyer_discord_test()

    for r in RECHERCHES:
        print(f"Scan : {r['nom']} (max {r['prix_max']} €)...")
        params = urllib.parse.urlencode({
            "search_text": r["query"],
            "price_to": r["prix_max"],
            "order": "newest_first",
            "status_ids[]": [6, 1],
        }, doseq=True)

        # On interroge la vraie page catalogue web de Vinted
        web_url = f"https://www.vinted.fr/catalog?{params}"

        try:
            resp = session.get(web_url, timeout=20)
            if resp.status_code != 200:
                print(f"  -> Erreur HTTP {resp.status_code} pour {r['nom']}")
                continue

            items = extraire_items_depuis_html(resp.text)
            print(f"  -> {len(items)} annonces analysées sur la page.")

            for item in items:
                item_id = str(item.get("id"))
                if item_id in nouveaux_vus:
                    continue

                titre_min = item.get("title", "").lower()

                if any(mot in titre_min for mot in MOTS_EXCLUS):
                    continue

                if not all(mot in titre_min for mot in r["mots_obligatoires"]):
                    continue

                prix = float(item.get("price", {}).get("amount", 9999))
                if prix <= r["prix_max"]:
                    print(f"  -> TROUVÉ : {item.get('title')} à {prix} €")
                    envoyer_discord(r, item, prix)
                    nouveaux_vus.add(item_id)
                    time.sleep(1)

        except Exception as e:
            print(f"  -> Exception sur {r['nom']} : {e}")

        time.sleep(3)

    sauvegarder_vus(nouveaux_vus)


if __name__ == "__main__":
    scanner()
