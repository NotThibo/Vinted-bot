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
RATIO_PLANCHER = 0.40  # Anti-arnaque : ignore tout ce qui est à moins de 40 % du seuil max

# ==============================================================================
# SYNONYMES POUR ÉLARGIR LA DÉTECTION (UPC, ETB, BUNDLE)
# ==============================================================================
FORMAT_UPC = ["upc", "ultra premium", "ultrapremium"]
FORMAT_ETB = ["etb", "coffret dresseur", "elite trainer", "trainer box"]
FORMAT_BUNDLE = ["bundle", "6 boosters", "six boosters"]

# ==============================================================================
# TA LISTE DE RECHERCHES (13 ITEMS, ÉDITION FRANÇAISE UNIQUEMENT)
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

# Mots exclus (allégés pour ne plus bloquer les vraies annonces françaises)
MOTS_EXCLUS = [
    # Cartes à l'unité & gradation
    "carte", "cartes", "card", "cards", "promo", "promos",
    "psa", "pca", "ccc", "bgs", "cgc", "sgc", "gradee", "gradée",
    "mint", "near mint", "holo", "reverse", "full art", "alt art",
    "sar", "sir", "rainbow", "secrete", "secretes",
    # Boîtes vides & accessoires
    "vide", "empty", "sleeve", "sleeves", "protege", "protège", "booster seul",
    "code", "codes", "online", "proxy", "jeton", "jetons",
    "livret", "classeur", "affiche", "poster", "acrylique", "protection",
    "boitier", "boîtier", "display case", "tapis", "playmat", "pin's", "pins",
    "coffret vide", "boite vide",
    # Autres séries non recherchées
    "chaos ascendant", "equilibre parfait", "regne delta",
    "nuit noire", "couronne stellaire", "etincelles deferlantes",
    "fable nebuleuse", "mascarade crepusculaire", "forces temporelles",
    "faille paradoxe", "flammes obsidiennes", "evolution a paldea",
    "zenith supreme", "tempete argentee", "origine perdue",
    "astres radieux", "stars etincelantes", "poing de fusion", "evolution celeste",
    "regne de glace", "styles de combat", "destinees radieuses", "voltage eclatant",
    "la voie du maitre", "tenebres embrasees", "clash des rebelles",
    # Langues étrangères (sans les mots français "en", "de", "it", "es", "des")
    "english", "anglais", "anglaise", "eng",
    "version anglaise", "version us", "version uk",
    "japonais", "japonaise", "jap", "jpn", "jp",
    "coreen", "coréen", "coreenne", "coréenne", "kor",
    "espagnol", "espagnole", "esp", "spanish",
    "italien", "italienne", "ita", "italian",
    "allemand", "allemande", "ger", "deu", "german", "deutsch",
    "neerlandais", "néerlandais", "dutch",
    "chinois", "chinese"
]

# Spam / parrainages bancaires (vérifiés dans le TITRE et la DESCRIPTION)
MOTS_SPAM_DESCRIPTION = [
    "boursorama", "boursobank", "bourso", "parrainage", "parrain",
    "filleul", "fortuneo", "bforbank", "hello bank", "revolut",
    "n26", "monabanq", "banque en ligne", "prime bancaire"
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
    t = re.sub(r"[^a-z0-9éèêëàâîïôùûüç/-]+", " ", texte.lower())
    for k, v in remplacements.items():
        t = t.replace(k, v)
    return f" {t.strip()} "


def est_carte_a_lunite(titre_norm):
    """Détecte uniquement les vrais numéros de cartes (ex: 229/182, 045/197)."""
    if re.search(r"\b\d{1,3}/\d{1,3}\b", titre_norm):
        return True
    return False


def contient_spam_parrainage(texte):
    """Vérifie la présence de mots-clés Boursobank / parrainage dans le titre ou la description."""
    if not texte:
        return False
    texte_norm = normaliser_texte(str(texte))
    for mot in MOTS_SPAM_DESCRIPTION:
        mot_norm = normaliser_texte(mot).strip()
        if mot_norm and mot_norm in texte_norm:
            return True
    return False


def contient_mot_exclu(titre_norm):
    if est_carte_a_lunite(titre_norm):
        return True
    titre_sans_slash = titre_norm.replace("/", " ")
    for mot in MOTS_EXCLUS:
        mot_norm = normaliser_texte(mot).strip()
        if mot_norm and f" {mot_norm} " in titre_sans_slash:
            return True
    return False


def correspond_criteres(titre_norm, groupes_mots):
    titre_sans_slash = titre_norm.replace("/", " ")
    for groupe in groupes_mots:
        if not any(normaliser_texte(variante).strip() in titre_sans_slash for variante in groupe):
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

    score = 75
    raisons = []
    risque_detecte = False

    if any(m in titre_norm for m in MOTS_CONFIANCE):
        score += 10
        raisons.append("mention scellé/neuf")
    if a_mot_risque_affirmatif(titre_norm):
        score -= 50
        risque_detecte = True
        raisons.append("🚨 reconditionné / ouvert / ambigu détecté")

    user = item.get("user") if isinstance(item.get("user"), dict) else {}
    nb_avis = user.get("feedback_count")
    note_vendeur = user.get("feedback_reputation")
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

    statut_vinted = item.get("status", "")
    if "étiquette" in str(statut_vinted).lower() and "avec" in str(statut_vinted).lower():
        score += 5

    if remise_pct >= 40 and (nb_avis is None or nb_avis < 5):
        score -= 10
        raisons.append("prix très bas + peu d'avis")

    score = max(10, min(100, score))

    if risque_detecte or score < 60:
        couleur = 15105570  # Orange (#E67E22)
        badge = "⚠️ À VÉRIFIER (Reconditionné / Ouvert / Vigilance)"
    elif remise_pct >= 35:
        couleur = 10181046  # Violet (#9B59B6)
        badge = "🚨 PÉPITE / ERREUR DE PRIX"
    elif remise_pct >= 20:
        couleur = 3066993   # Vert (#2ECC71)
        badge = "🔥 GROSSE AFFAIRE"
    elif remise_pct >= 5:
        couleur = 3447003   # Bleu (#3498DB)
        badge = "✅ BONNE OFFRE"
    else:
        couleur = 9807270   # Gris (#95A5A6)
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
    seuil_revente_urssaf = prix_estime_ttc * 1.14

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
    if photo:
        embed["thumbnail"] = {"url": photo}

    requests.post(DISCORD_WEBHOOK, json={"embeds": [embed]}, timeout=10)


def maj_stats_session(annonces_brutes, deja_vues, exclues_mots, hors_criteres, envoyees):
    stats = {
        "passages": 0,
        "annonces_brutes": 0,
        "deja_vues": 0,
        "exclues_mots": 0,
        "hors_criteres": 0,
        "envoyees": 0,
    }
    if os.path.exists(STATS_FILE):
        try:
            with open(STATS_FILE, "r", encoding="utf-8") as f:
                stats.update(json.load(f))
        except Exception:
            pass

    stats["passages"] += 1
    stats["annonces_brutes"] += annonces_brutes
    stats["deja_vues"] += deja_vues
    stats["exclues_mots"] += exclues_mots
    stats["hors_criteres"] += hors_criteres
    stats["envoyees"] += envoyees

    with open(STATS_FILE, "w", encoding="utf-8") as f:
        json.dump(stats, f)


def envoyer_bilan_discord():
    """Envoie le récapitulatif de la session (20 min) dans le salon muet et remet le compteur à zéro."""
    if not DISCORD_WEBHOOK_LOGS or not os.path.exists(STATS_FILE):
        return
    try:
        with open(STATS_FILE, "r", encoding="utf-8") as f:
            stats = json.load(f)
        os.remove(STATS_FILE)
    except Exception:
        return

    statut = "✅ Bot opérationnel" if stats["annonces_brutes"] > 0 else "🚨 0 annonce vue (blocage Vinted possible)"

    embed = {
        "title": f"📊 Bilan de session Vinted ({stats['passages']} passages)",
        "color": 3066993 if stats["annonces_brutes"] > 0 else 15158332,
        "description": f"**Statut :** {statut}",
        "fields": [
            {"name": "👀 Annonces vues", "value": f"**{stats['annonces_brutes']}**", "inline": True},
            {"name": "📨 Alertes envoyées", "value": f"**{stats['envoyees']}**", "inline": True},
            {"name": "♻️ Déjà connues", "value": f"{stats['deja_vues']}", "inline": True},
            {"name": "🚫 Mots exclus", "value": f"{stats['exclues_mots']}", "inline": True},
            {"name": "🎯 Hors critères", "value": f"{stats['hors_criteres']}", "inline": True},
        ],
        "footer": {"text": "Vinted Pokémon Sniper • Rapport automatique de fin de cycle"},
    }
    requests.post(DISCORD_WEBHOOK_LOGS, json={"embeds": [embed]}, timeout=10)


def scanner():
    vus = charger_vus()
    nouveaux_vus = set(vus)

    c_brutes = 0
    c_deja_vues = 0
    c_exclues_mots = 0
    c_hors_criteres = 0
    c_envoyees = 0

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
            print(f"Scan : {r['nom']} ({prix_min} - {r['prix_max']} EUR)...", flush=True)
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
                print(f"  -> Info chargement : {e}", flush=True)

            page.remove_listener("response", intercepter_reponse)

            if not items_interceptes:
                cartes = page.locator('[data-testid*="grid-item"]').all()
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

            print(f"  -> {len(items_interceptes)} annonce(s) detectee(s)", flush=True)
            c_brutes += len(items_interceptes)

            for item in items_interceptes:
                item_id = str(item.get("id"))
                if item_id in nouveaux_vus:
                    c_deja_vues += 1
                    continue

                titre = item.get("title", "")
                description = item.get("description", "") or ""
                titre_norm = normaliser_texte(titre)

                if contient_spam_parrainage(titre) or contient_spam_parrainage(description):
                    c_exclues_mots += 1
                    continue

                if contient_mot_exclu(titre_norm):
                    c_exclues_mots += 1
                    continue

                if not correspond_criteres(titre_norm, r["groupes_mots"]):
                    c_hors_criteres += 1
                    continue

                prix_raw = item.get("price", {})
                prix = float(prix_raw.get("amount", 9999)) if isinstance(prix_raw, dict) else float(prix_raw)
                photo = item.get("photo", {}).get("url", "") if isinstance(item.get("photo"), dict) else ""

                if prix_min <= prix <= r["prix_max"]:
                    print(f"  -> BON PLAN TROUVE : {titre} a {prix} EUR", flush=True)
                    envoyer_discord(r, titre, prix, item.get("url", ""), photo, item=item)
                    nouveaux_vus.add(item_id)
                    c_envoyees += 1
                    time.sleep(1)

            time.sleep(1.5)

        browser.close()

    sauvegarder_vus(nouveaux_vus)
    maj_stats_session(c_brutes, c_deja_vues, c_exclues_mots, c_hors_criteres, c_envoyees)
    print(
        f"=== Bilan passage : {c_brutes} vues | {c_deja_vues} deja vues | "
        f"{c_exclues_mots} exclues (mots) | {c_hors_criteres} hors criteres | {c_envoyees} envoyees ===",
        flush=True,
    )


if __name__ == "__main__":
    if "--bilan" in sys.argv:
        envoyer_bilan_discord()
    else:
        scanner()
