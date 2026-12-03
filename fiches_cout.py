# -*- coding: utf-8 -*-
"""
TABOO — Le cout de revient des plats de la carte 2026, recalcule hors d'Excel.

POURQUOI CE MODULE
------------------
Le cout des plats vivait dans couts_de_revient.csv, tire d'un ancien
fichier de calcul : une carte anterieure, des recettes partielles, et
35 % seulement du CA EAT recent couvert par un plat de meme nom.

Le controle de gestion tient desormais les fiches de la carte 2026 dans
son classeur (TABOO_CLASSEUR_MP) : l'onglet Recettes donne chaque
ingredient d'une portion, l'onglet Achats son prix unitaire, l'onglet
Fiches_cout le prix de vente. Mais ce sont des FORMULES, et openpyxl ne
lit pas leur resultat -- le classeur ayant ete reecrit par
41_controle_achats.py, Excel ne l'a pas recalcule. On refait donc ici,
ligne a ligne, les memes formules :

    prix unitaire (Achats M) = prix du lot / quantite du lot / (1 - perte)
        prix du lot = min, ou moyenne min-max
    prix par piece (Achats N) = prix du lot / pieces par lot / (1 - perte)
    ligne (Recettes)  = quantite x (prix par piece si l'unite est « pièce »,
                                    prix unitaire sinon)
    plat Small        = somme des lignes
    plat « Plat »     = Small + portion de frites + huile (Parametres)

et le statut de la fiche, comme la colonne O de Fiches_cout :
    incomplet   une ligne au moins sans article, sans prix ou sans quantite
                -- le cout est SOUS-estime, donc la marge SUR-estimee ;
    a valider   plus de la moitie du cout repose sur des quantites
                supposees (origine « Hypothèse »), ou un prix reste a
                confirmer (source « Estimation » ou « Ancien fichier ») ;
    complet     le reste.

LA VALIDATION
-------------
Une quantite sort des hypotheses quand son origine passe a « Validé
chef » (pesee en cuisine) ou « Validé direction » ; un prix, quand sa
source (colonne R d'Achats) passe a « Facture » ou « Validé direction ».
La direction peut valider sans pesee ni facture : c'est une decision, et
on la trace -- chaque fiche dit combien de ses lignes et de ses prix
reposent sur elle, et la page l'affiche.

LES PRIX ANCIENS
----------------
Une trentaine d'articles n'ont pas de prix dans l'onglet Achats. Pour
ceux qui portent EXACTEMENT le meme nom dans l'ancien fichier de calcul
(TABOO_COUTS_ANCIENS, facultatif), on prend ce prix, dans la meme unite
seulement, et la fiche le dit. Aucun rapprochement approximatif : un
« Lait » pris pour de la « Laitue » ferait un cout faux et credible.
"""

import re
import unicodedata

STATUTS = ("complet", "a_valider", "incomplet")

# Noms de caisse qui ne retombent pas sur un nom de fiche une fois les
# accents, la ponctuation et le pluriel retires. « variante » : la fiche
# est celle d'un plat voisin (une autre proteine) ; son cout est une
# approximation, et la page le dit.
ALIAS = {
    "CHAWARMABOEUF": ("Chawarma bœuf ou poulet", False),
    "CHAWARMAPOULET": ("Chawarma bœuf ou poulet", False),
    "RIZGRASAUBOEUF": ("Riz gras", False),
    "RIZGRASAUPOULET": ("Riz gras", True),
    "RIZGRASAUPOISSON": ("Riz gras", True),
    "NEMSAUPOULET": ("Nems poulet ou légumes", False),
    "NEMSAULEGUME": ("Nems poulet ou légumes", False),
    "NEMSAUXLEGUME": ("Nems poulet ou légumes", False),
    "SAMOUSSAAUPOULET": ("Samoussa poulet ou légumes", False),
    "SAMOUSSAAULEGUME": ("Samoussa poulet ou légumes", False),
    "SAMOUSSAAUXLEGUME": ("Samoussa poulet ou légumes", False),
    "STROGONOFF": ("Stroganoff", False),
    "ESCALOPEMILANESE": ("Escalope milanaise", False),
    "PHILLYSTEAK": ("Philly Steak Sandwich", False),
    "CRIPSYBURGER": ("Crispy Burger", False),
    "CHEESEBURGER": ("Cheese Burger", False),
    "RIZCANTONAISAUPOULET": ("Riz cantonais", False),
    "RIZCANTONAISAUBOEUF": ("Riz cantonais", True),
    "RIZCANTONAISAUPOISSON": ("Riz cantonais", True),
    "POMMESAUTEE": ("Pommes sautées", False),
    "ATTIEKE": ("Attiéké (accompagnement)", False),
    "PATATESDOUCE": ("Frites de patates douces", False),
    "HARICOTVERT": ("Haricots verts", False),
}


def cle(s):
    """Majuscules, sans accents, sans espaces ni ponctuation, sans « s » final."""
    s = unicodedata.normalize("NFKD", str(s or ""))
    s = "".join(c for c in s if not unicodedata.combining(c)).upper()
    s = s.replace("Œ", "OE").replace("œ", "OE")
    return re.sub(r"[^A-Z0-9]", "", s).rstrip("S")


def _nombre(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


A_CONFIRMER = ("Estimation", "Ancien fichier")


def _prix_achats(ws):
    """Article -> (prix unitaire, prix par piece, unite, source), formules H, M, N de Achats."""
    prix = {}
    for r in range(6, ws.max_row + 1):
        nom = ws.cell(r, 2).value
        if not nom:
            continue
        unite, pmin, pmax, lot, pieces, perte = (ws.cell(r, c).value for c in (5, 6, 7, 10, 11, 12))
        lot_prix = None if not _nombre(pmin) else (pmin + pmax) / 2 if _nombre(pmax) else pmin
        perte = perte if _nombre(perte) else 0
        pu = lot_prix / lot / (1 - perte) if lot_prix is not None and _nombre(lot) and lot else None
        if lot_prix is not None and _nombre(pieces) and pieces:
            pp = lot_prix / pieces / (1 - perte)
        else:
            pp = pu if unite == "unité" else None
        source = str(ws.cell(r, 18).value or "").strip()
        prix[str(nom).strip()] = (pu, pp, unite, source)
    return prix


def _prix_anciens(chemin):
    """Nom normalise -> (prix par unite, unite), onglet Ingrédients de l'ancien fichier."""
    if not chemin:
        return {}
    import openpyxl
    wb = openpyxl.load_workbook(chemin, read_only=True, data_only=True)
    if "Ingrédients" not in wb.sheetnames:
        return {}
    anciens = {}
    for ligne in wb["Ingrédients"].iter_rows(min_row=3, values_only=True):
        nom, montant, qte, unite = (list(ligne) + [None] * 4)[:4]
        if nom and _nombre(montant) and _nombre(qte) and qte:
            anciens.setdefault(cle(nom), (montant / qte, str(unite or "").strip()))
    return anciens


def calculer(classeur, ancien=None):
    """Les fiches de cout de la carte, calculees depuis le classeur du controle de gestion."""
    import openpyxl
    wb = openpyxl.load_workbook(classeur)
    prix = _prix_achats(wb["Achats"])
    anciens = _prix_anciens(ancien)

    p = wb["Parametres"]
    param = {p.cell(r, 1).value: p.cell(r, 2).value for r in range(1, p.max_row + 1)}
    tva = next((v for k, v in param.items() if k and str(k).startswith("Taux de TVA")), 0.18)
    frites_g = next((v for k, v in param.items() if k and str(k).startswith("Frites ajout")), 200)
    huile_cl = next((v for k, v in param.items() if k and str(k).startswith("Huile de friture")), 6)
    alerte = next((v for k, v in param.items() if k and str(k).startswith("Seuil d'alerte (")), 0.35)
    conforme = next((v for k, v in param.items() if k and str(k).startswith("Seuil conforme")), 0.30)

    # Une ligne de recette, avec son prix -- celui d'Achats, sinon l'ancien.
    lignes = {}
    prix_anciens_utilises = set()
    sans_prix = {}
    rec = wb["Recettes"]
    for r in range(6, rec.max_row + 1):
        produit = rec.cell(r, 2).value
        if not produit:
            continue
        ingredient, article, qte, unite, origine = (rec.cell(r, c).value for c in (3, 4, 5, 6, 9))
        article = str(article).strip() if article else None
        pu, pp, _, source_achats = prix.get(article, (None,) * 4) if article else (None,) * 4
        p_ligne = pp if unite == "pièce" else pu
        source_prix = (("a_confirmer" if source_achats in A_CONFIRMER else
                        "direction" if source_achats == "Validé direction" else "achats")
                       if _nombre(p_ligne) else None)
        if article and not _nombre(p_ligne) and unite != "pièce":
            a = anciens.get(cle(article))
            if a and a[1] == unite:
                p_ligne, source_prix = a[0], "ancien"
                prix_anciens_utilises.add(article)
        if not article:
            etat = "Article non lié"
        elif not _nombre(p_ligne):
            etat = "Prix manquant"
            sans_prix.setdefault(article, set()).add(str(produit).strip())
        elif not _nombre(qte):
            etat = "Quantité manquante"
        elif source_prix in ("a_confirmer", "ancien"):
            etat = "Prix à confirmer"
        else:
            etat = "OK"
        cout = qte * p_ligne if _nombre(qte) and _nombre(p_ligne) else 0.0
        lignes.setdefault(str(produit).strip(), []).append({
            "ingredient": ingredient, "article": article, "cout": cout, "etat": etat,
            "hypothese": origine == "Hypothèse", "ancien": source_prix == "ancien",
            "a_confirmer": source_prix in ("a_confirmer", "ancien"),
            "dir_qte": origine == "Validé direction", "dir_prix": source_prix == "direction"})

    frite = prix.get("Frite", (None,))[0]
    huile = prix.get("Huile", (None,))[0]
    supplement_plat = (frites_g * frite if _nombre(frite) else 0) + (huile_cl * huile if _nombre(huile) else 0)

    fiches = []
    f = wb["Fiches_cout"]
    for r in range(7, f.max_row + 1):
        produit = f.cell(r, 2).value
        if not produit:
            continue
        produit = str(produit).strip()
        prix_small, prix_plat = f.cell(r, 3).value, f.cell(r, 4).value
        ls = lignes.get(produit, [])
        cout = sum(l["cout"] for l in ls)
        a_completer = [l for l in ls if l["etat"] not in ("OK", "Prix à confirmer")]
        part_hyp = sum(l["cout"] for l in ls if l["hypothese"]) / cout if cout else None
        anciens_fiche = sorted({l["article"] for l in ls if l["ancien"]})
        a_confirmer = sorted({l["article"] for l in ls if l["a_confirmer"]})
        if a_completer or not ls:
            statut = "incomplet"
        elif (part_hyp or 0) > 0.5 or a_confirmer:
            statut = "a_valider"
        else:
            statut = "complet"
        fiches.append({
            "cat": f.cell(r, 1).value, "fiche": produit,
            "pv": prix_small if _nombre(prix_small) else None,
            "pvp": prix_plat if _nombre(prix_plat) else None,
            "cs": round(cout, 2),
            "cp": round(cout + supplement_plat, 2) if _nombre(prix_plat) else None,
            "lignes": len(ls), "st": statut,
            "hyp": round(part_hyp, 3) if part_hyp is not None else None,
            "manque": [{"i": l["ingredient"], "a": l["article"], "e": l["etat"]} for l in a_completer],
            "anciens": anciens_fiche,
            "confirmer": a_confirmer,
            # Ce qui repose sur la validation de la direction, sans pesee ni
            # facture : nombre de quantites, et articles dont le prix.
            "dq": sum(1 for l in ls if l["dir_qte"]),
            "dp": sorted({l["article"] for l in ls if l["dir_prix"]}),
        })

    return {
        "parametres": {"tva": tva, "frites_g": frites_g, "huile_cl": huile_cl,
                       "seuil_alerte": alerte, "seuil_conforme": conforme},
        "fiches": fiches,
        "sans_prix": [{"a": a, "plats": sorted(p)} for a, p in sorted(sans_prix.items())],
        "prix_anciens": sorted(prix_anciens_utilises),
    }


def apparier(article, fiches):
    """Le nom de caisse d'un plat -> (fiche, version « plat » ?, variante ?) ou None."""
    par_cle = {cle(f["fiche"]): f for f in fiches}
    nom = str(article or "").strip()
    plat = bool(re.search(r"\s+PLAT$", nom, re.I))
    base = cle(re.sub(r"\s+PLAT$", "", nom, flags=re.I))
    if base in par_cle:
        return par_cle[base], plat, False
    if base in ALIAS:
        nom_fiche, variante = ALIAS[base]
        f = par_cle.get(cle(nom_fiche))
        if f:
            return f, plat, variante
    return None
