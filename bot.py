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


def envoyer_discord(recherche, item, prix):
    if not DISCORD_WEBHOOK:
        return

    titre = item.get("title", "Annonce Vinted")
    url = item.get("url", "")
    if url.startswith("/"):
        url = "https://www.vinted.fr" + url
    photo = item.get("photo", {}).get("url", "") if isinstance(item.get("photo"), dict) else ""

    embed = {
        "title": f"🚨 {titre} — {prix:.2f} €",
        "url": url,
        "color": 3066993,
        "fields": [
            {"name": "🎯 Recherche", "value": recherche["nom"], "inline": False},
            {"name": "💰 Prix trouvé", "value": f"**{prix:.2f} €** (Max : {recherche['prix_max']} €)", "inline": True},
        ],
        "footer": {"text": "Vinted Pokémon Sniper • Clique sur le titre pour ouvrir"},
    }
    if photo:
        embed["thumbnail"] = {"url": photo}

    requests.post(DISCORD_WEBHOOK, json={"embeds": [embed]}, timeout=10)


def extraire_items_depuis_html(html):
    items = []
    # Déséchappement des guillemets Next.js (\" -> ")
    clean_html = html.replace('\\"', '"')

    # Recherche de tous les liens d'articles /items/123456-titre et leur prix associé
    liens = re.findall(r'href="(/items/(\d+)-[^"]+)"', clean_html)
    vus_local = set()

    for chemin, item_id in liens:
        if item_id in vus_local:
            continue
        vus_local.add(item_id)

        # On regarde autour de l'ID dans le HTML pour extraire titre et prix
        pos = clean_html.find(f"/items/{item_id}")
        extrait = clean_html[max(0, pos - 600):pos + 800]

        m_titre = re.search(r'"title":"([^"]{4,150})"', extrait)
        m_prix = re.search(r'"amount":"([\d.]+)"', extrait) or re.search(r'(\d+[.,]\d{2})\s*€', extrait)

        if m_titre and m_prix:
            titre = m_titre.group(1)
            prix_str = m_prix.group(1).replace(",", ".")
            items.append({
                "id": item_id,
                "title": titre,
                "price": {"amount": prix_str},
                "url": "https://www.vinted.fr" + chemin,
            })

    return items


def scanner():
    vus = charger_vus()
    nouveaux_vus = set(vus)

    session = requests.Session(impersonate="chrome")
    session.headers.update({
        "Accept-Language": "fr-FR,fr;q=0.9",
        "Referer": "https://www.vinted.fr/",
    })

    home = session.get("https://www.vinted.fr/", timeout=20)
    print(f"Connexion accueil Vinted : HTTP {home.status_code}")

    for r in RECHERCHES:
        print(f"Scan : {r['nom']} (max {r['prix_max']} €)...")
        params = urllib.parse.urlencode({
            "search_text": r["query"],
            "price_to": r["prix_max"],
            "order": "newest_first",
            "status_ids[]": [6, 1],
        }, doseq=True)

        web_url = f"https://www.vinted.fr/catalog?{params}"

        try:
            resp = session.get(web_url, timeout=20)
            print(f"  -> Statut page catalogue : HTTP {resp.status_code}")
            if resp.status_code != 200:
                continue

            items = extraire_items_depuis_html(resp.text)
            print(f"  -> {len(items)} annonces trouvées sur la page.")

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
                    print(f"  -> PÉPITE TROUVÉE : {item.get('title')} à {prix} €")
                    envoyer_discord(r, item, prix)
                    nouveaux_vus.add(item_id)
                    time.sleep(1)

        except Exception as e:
            print(f"  -> Exception : {e}")

        time.sleep(3)

    sauvegarder_vus(nouveaux_vus)


if __name__ == "__main__":
    scanner()
