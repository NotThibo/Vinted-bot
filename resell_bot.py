import json
import os
import time
import urllib.parse
import requests
from playwright.sync_api import sync_playwright

DISCORD_WEBHOOK = os.environ.get("DISCORD_WEBHOOK_RESELL") or os.environ.get("DISCORD_WEBHOOK")
RESELL_SEEN_FILE = "resell_seen.json"
RATIO_PLANCHER = 0.50     # Anti-arnaque : ignore tout ce qui est sous 50 % du seuil max
AGE_MAX_MINUTES = 20      # Ultra-frais : uniquement les annonces postées il y a moins de 20 min
AVIS_MIN_VENDEUR = 2      # Minimum 2 évaluations (exclut les comptes 0 ou 1 avis)
NOTE_MIN_VENDEUR = 4.6    # Note minimum 4,6 / 5

# ==============================================================================
# PRODUITS CIBLÉS (SEUILS AGRESSIFS + ANTI-BRUIT STRICT)
# ==============================================================================
MOTS_CONSOLE_PS5 = ["console", "slim", "825", "1to", "1 to", "2to", "pack", "boite", "boîte", "lecteur", "digital", "digitale"]

RECHERCHES_RESELL = [
    # --- CONSOLES PS5 (PRIX VRAIMENT BAS UNIQUEMENT) ---
    {
        "nom": "🎮 PS5 avec Lecteur Disque",
        "query": "Console PS5",
        "prix_max": 310,
        "etats": [6, 1, 2],
        "groupes_mots": [["ps5", "playstation 5"], MOTS_CONSOLE_PS5],
        "exclus_specifiques": [
            "digital", "digitale", "sans lecteur", "numerique", "numérique", "pro",
            "manette seule", "dualsense seule", "facade", "façade", "jeu", "jeux",
            "portal", "vr2", "vr", "casque", "pulse", "station", "chargeur", "support"
        ],
    },
    {
        "nom": "🎮 PS5 Digital Edition",
        "query": "Console PS5 Digital",
        "prix_max": 250,
        "etats": [6, 1, 2],
        "groupes_mots": [["ps5", "playstation 5"], ["digital", "digitale", "sans lecteur", "numerique"]],
        "exclus_specifiques": [
            "pro", "manette seule", "dualsense seule", "facade", "façade", "jeu", "jeux",
            "portal", "vr2", "vr", "casque", "pulse", "station", "chargeur", "support"
        ],
    },
    {
        "nom": "🎮 Manette PS5 DualSense (Neuve sous blister)",
        "query": "Manette PS5 DualSense neuve",
        "prix_max": 42,
        "etats": [6, 1],
        "groupes_mots": [["dualsense", "manette ps5"], ["neuf", "neuve", "blister", "scelle", "scellé", "jamais"]],
        "exclus_specifiques": ["edge", "coque", "stick", "cable", "câble", "station", "chargeur", "silicone"],
    },
    # --- NINTENDO SWITCH ---
    {
        "nom": "🎮 Nintendo Switch 2 (Console)",
        "query": "Console Nintendo Switch 2",
        "prix_max": 240,
        "etats": [6, 1, 2],
        "groupes_mots": [["switch 2"], ["console", "pack", "boite", "boîte", "mario", "joy"]],
        "exclus_specifiques": ["coque", "pochette", "verre", "sacoche", "joy-con", "joycon", "manette", "jeu", "dock"],
    },
    {
        "nom": "🎮 Nintendo Switch OLED (Console)",
        "query": "Console Switch OLED",
        "prix_max": 145,
        "etats": [6, 1, 2],
        "groupes_mots": [["switch"], ["oled"], ["console", "pack", "boite", "boîte", "zelda", "mario", "splatoon", "blanche"]],
        "exclus_specifiques": ["lite", "coque", "pochette", "verre", "sacoche", "joy-con", "joycon", "jeu", "dock"],
    },
    # --- AUDIO APPLE ---
    {
        "nom": "🎧 AirPods Pro 2 (Neufs sous blister)",
        "query": "AirPods Pro 2 neuf",
        "prix_max": 135,
        "etats": [6, 1],
        "groupes_mots": [["airpods pro"], ["neuf", "neufs", "blister", "scelle", "scellé"]],
        "exclus_specifiques": ["coque", "etui", "étui", "boitier seul", "boîtier seul", "ecouteur droit", "ecouteur gauche", "embout"],
    },
    # --- LEGO SCELÉS ---
    {
        "nom": "🧱 LEGO Star Wars / Technic / Icons (Gros sets neufs)",
        "query": "LEGO Star Wars neuf scelle",
        "prix_max": 115,
        "etats": [6, 1],
        "groupes_mots": [["lego"], ["star wars", "technic", "icons"]],
        "exclus_specifiques": ["notice", "minifig", "figurine seule", "vrac", "sans boite", "sans boîte", "porte cle"],
    },
    # --- TCG NEUF SCELLÉ UNIQUEMENT (PRIX AGRESSIFS) ---
    {
        "nom": "🏴‍☠️ Display One Piece TCG (Neuve scellée)",
        "query": "Display One Piece",
        "prix_max": 80,
        "etats": [6, 1],
        "groupes_mots": [["display", "booster box"], ["one piece"]],
        "exclus_specifiques": [
            "booster seul", "carte seule", "acrylique", "protection",
            "japonais", "jap", "jpn", "coreen", "coréen", "kr", "chinois"
        ],
    },
    {
        "nom": "⚔️ Display / Coffret League of Legends Riftbound (Neuf scellé)",
        "query": "Riftbound League of Legends",
        "prix_max": 75,
        "etats": [6, 1],
        "groupes_mots": [["riftbound", "league of legends"], ["display", "booster", "coffret", "box", "deck"]],
        "exclus_specifiques": [
            "booster seul", "carte seule", "figurine", "funko", "tapis", "playmat",
            "sleeve", "classeur", "japonais", "jap", "jpn", "chinois"
        ],
    },
]

MOTS_EXCLUS_GLOBAUX = [
    "vide", "empty", "boite seule", "boîte seule", "carton seul",
    "hs", "pour pieces", "pour pièces", "en panne", "casse", "cassé",
    "fissure", "fissuré", "raye", "rayé", "defaut", "défaut", "reconditionne"
]


def charger_vus():
    if os.path.exists(RESELL_SEEN_FILE):
        try:
            with open(RESELL_SEEN_FILE, "r", encoding="utf-8") as f:
                contenu = f.read().strip()
                if contenu:
                    return set(json.loads(contenu))
        except Exception:
            pass
    return set()


def sauvegarder_vus(vus):
    liste = list(vus)[-4000:]
    with open(RESELL_SEEN_FILE, "w", encoding="utf-8") as f:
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


def est_annonce_fraiche_et_fiable(item, maintenant_ts):
    # 1. Exige un timestamp valide et récent (< 20 minutes)
    ts = item.get("created_at_ts")
    if not ts and isinstance(item.get("photo"), dict):
        ts = item["photo"].get("high_resolution", {}).get("timestamp")
    if not ts:
        return False, ""

    try:
        age_secondes = maintenant_ts - float(ts)
        if age_secondes > AGE_MAX_MINUTES * 60:
            return False, ""
    except Exception:
        return False, ""

    # 2. Exige un vendeur avec >= 2 avis et note >= 4.6/5
    user = item.get("user")
    if not isinstance(user, dict):
        return False, ""

    nb_avis = int(user.get("feedback_count") or 0)
    reputation = user.get("feedback_reputation")
    if nb_avis < AVIS_MIN_VENDEUR or reputation is None:
        return False, ""

    note_sur_5 = round(float(reputation) * 5, 1)
    if note_sur_5 < NOTE_MIN_VENDEUR:
        return False, ""

    minutes = max(1, int(age_secondes // 60))
    return True, f"⭐ {note_sur_5}/5 ({nb_avis} avis) • il y a {minutes} min"


def envoyer_discord(recherche, titre, prix, url, photo="", info_vendeur=""):
    if not DISCORD_WEBHOOK:
        return
    if url.startswith("/"):
        url = "https://www.vinted.fr" + url

    prix_estime_ttc = prix * 1.05 + 5.50

    embed = {
        "title": f"💎 [PÉPITE] {titre} — {prix:.2f} €",
        "url": url,
        "color": 3447003,
        "fields": [
            {"name": "🎯 Catégorie", "value": recherche["nom"], "inline": False},
            {"name": "💰 Prix affiché", "value": f"**{prix:.2f} €** (Max : {recherche['prix_max']} €)", "inline": True},
            {"name": "🧾 Coût livré estimé", "value": f"~**{prix_estime_ttc:.2f} €**", "inline": True},
            {"name": "👤 Vendeur & Fraîcheur", "value": info_vendeur, "inline": False},
        ],
        "footer": {"text": f"Vinted Resell Sniper • < {AGE_MAX_MINUTES} min • ≥ {NOTE_MIN_VENDEUR}/5"},
    }
    if photo:
        embed["thumbnail"] = {"url": photo}

    requests.post(DISCORD_WEBHOOK, json={"embeds": [embed]}, timeout=10)


def scanner():
    vus = charger_vus()
    nouveaux_vus = set(vus)
    maintenant_ts = time.time()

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

        for r in RECHERCHES_RESELL:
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
                "status_ids[]": r["etats"],
            }, doseq=True)

            url_recherche = f"https://www.vinted.fr/catalog?{params}"

            try:
                page.goto(url_recherche, wait_until="domcontentloaded", timeout=30000)
                page.wait_for_timeout(3000)
            except Exception as e:
                print(f"  -> Info chargement : {e}")

            page.remove_listener("response", intercepter_reponse)

            for item in items_interceptes:
                item_id = str(item.get("id"))
                if item_id in nouveaux_vus:
                    continue

                nouveaux_vus.add(item_id)

                ok, info_vendeur = est_annonce_fraiche_et_fiable(item, maintenant_ts)
                if not ok:
                    continue

                titre = item.get("title", "")
                titre_norm = normaliser_texte(titre)

                tous_exclus = MOTS_EXCLUS_GLOBAUX + r.get("exclus_specifiques", [])
                if any(normaliser_texte(mot).strip() in titre_norm for mot in tous_exclus):
                    continue
                if not correspond_criteres(titre_norm, r["groupes_mots"]):
                    continue

                prix_raw = item.get("price", {})
                prix = float(prix_raw.get("amount", 9999)) if isinstance(prix_raw, dict) else float(prix_raw)
                photo = item.get("photo", {}).get("url", "") if isinstance(item.get("photo"), dict) else ""

                if prix_min <= prix <= r["prix_max"]:
                    print(f"  -> PÉPITE TROUVÉE : {titre} à {prix} € ({info_vendeur})")
                    envoyer_discord(r, titre, prix, item.get("url", ""), photo, info_vendeur)
                    time.sleep(1)

            time.sleep(1.5)

        browser.close()

    sauvegarder_vus(nouveaux_vus)


if __name__ == "__main__":
    scanner()
