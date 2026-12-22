"""Contrôles de cohérence : ce que les montants extraits doivent vérifier.

Aucun modèle de langage ici : uniquement des identités comptables.
"""
import re

from . import plan_comptable as pc

TOLERANCE = 5.0  # les comptes réels arrondissent ligne par ligne
ECART_REDHIBITOIRE = 0.02  # écart actif / passif au-delà duquel l'analyse s'arrête


def somme(etats, section, cle="valeur_n", postes=None):
    return sum(p[cle] for p in etats[section] if postes is None or p["nom"] in postes)


def disponibilite(etats):
    """Quelles parties sont réellement présentes (évite de calculer sur des zéros)."""
    a = lambda s, c: any(p[c] for p in etats[s])
    return {
        "n": {"bilan": a(pc.ACTIF, "valeur_n") and a(pc.PASSIF, "valeur_n"),
              "resultat": a(pc.PRODUITS, "valeur_n") or a(pc.CHARGES, "valeur_n")},
        "n_1": {"bilan": a(pc.ACTIF, "valeur_n_1") and a(pc.PASSIF, "valeur_n_1"),
                "resultat": a(pc.PRODUITS, "valeur_n_1") or a(pc.CHARGES, "valeur_n_1")},
    }


def controler(etats) -> list:
    dispo = disponibilite(etats)
    sorties = []

    def ajouter(nom, ok, detail, gravite="alerte"):
        sorties.append({"controle": nom, "ok": bool(ok), "detail": detail, "gravite": "ok" if ok else gravite})

    if not any(dispo[a][p] for a in dispo for p in dispo[a]):
        ajouter("Lecture des états", False, "Aucun montant exploitable n'a été lu dans le document "
                "(PDF scanné sans couche texte, ou mise en page non reconnue).", "bloquant")
        return sorties

    # Un bilan lu à moitié ou très déséquilibré : mieux vaut ne rien conclure que conclure sur du faux.
    a, p = somme(etats, pc.ACTIF), somme(etats, pc.PASSIF)
    if (a or p) and (a <= 0 or p <= 0 or abs(a - p) > ECART_REDHIBITOIRE * max(a, p)):
        actif, passif = (f"{v:,.0f} €".replace(",", " ") for v in (a, p))
        ajouter("Bilan exploitable", False,
                f"Le bilan lu ne s'équilibre pas (actif {actif}, passif {passif}) : les montants ne sont pas "
                "fiables et aucun diagnostic n'est produit. Fournissez seulement les pages du bilan et du compte "
                "de résultat.", "bloquant")

    for annee, cle, libelle in (("n", "valeur_n", "N"), ("n_1", "valeur_n_1", "N-1")):
        if dispo[annee]["bilan"]:
            a, p = somme(etats, pc.ACTIF, cle), somme(etats, pc.PASSIF, cle)
            ajouter(f"Équilibre du bilan {libelle}", abs(a - p) <= TOLERANCE,
                    f"actif {a:,.0f} € / passif {p:,.0f} € (écart {a - p:,.0f} €)".replace(",", " "))
        if dispo[annee]["bilan"] and dispo[annee]["resultat"]:
            calcule = somme(etats, pc.PRODUITS, cle) - somme(etats, pc.CHARGES, cle)
            inscrit = somme(etats, pc.PASSIF, cle, {"Résultat de l'exercice"})
            ajouter(f"Résultat {libelle} : compte de résultat contre bilan", abs(calcule - inscrit) <= TOLERANCE,
                    f"produits − charges = {calcule:,.0f} € / résultat au passif = {inscrit:,.0f} €".replace(",", " "))

    # Totaux écrits dans le document contre la somme des lignes lues.
    groupes = (
        (r"^total des produits d ?exploitation", pc.PRODUITS, ("Ventes", "Production", "Subventions", "Reprises sur amortissements",
                                                              "Transferts", "Autres produits",
                                                              "Produits des cessions")),
        (r"^total des produits financiers", pc.PRODUITS, ("Produits financiers", "Reprises sur provisions", "Produits nets")),
        (r"^total des produits exceptionnels", pc.PRODUITS, ("Produits exceptionnels", "Reprises exceptionnelles")),
        (r"^total des charges d ?exploitation", pc.CHARGES, ("Achats", "Variations", "Autres achats", "Impôts, taxes", "Salaires",
                                                             "Charges sociales", "Dotations aux", "Autres charges",
                                                             "Valeurs comptables")),
        (r"^total des charges financieres", pc.CHARGES, ("Charges financières", "Charges nettes")),
        (r"^total des charges exceptionnelles", pc.CHARGES, ("Charges exceptionnelles", "Dotations exceptionnelles",
                                                             "Amortissements dérogatoires")),
    )
    groupes += ((r"^total general actif", pc.ACTIF, ("",)), (r"^total general passif", pc.PASSIF, ("",)))
    for total in etats.get("totaux_du_document", []):
        nom = pc.normaliser(total["libelle"])
        for motif, section, prefixes in groupes:
            if re.search(motif, nom) and "n" in total:
                lu = sum(p["valeur_n"] for p in etats[section] if p["nom"].startswith(prefixes))
                ajouter(f"Total « {total['libelle'].strip(' |')} »", abs(lu - total["n"]) <= TOLERANCE,
                        f"écrit dans le document : {total['n']:,.0f} € / somme des lignes : {lu:,.0f} €".replace(",", " "))

    oublis = [l for l in etats.get("non_classes", []) if abs(l.get("n", 0)) > TOLERANCE]
    ajouter("Lignes classées", not oublis,
            "toutes les lignes chiffrées sont rattachées à un poste" if not oublis else
            "non rattachées : " + "; ".join(f"{l['libelle'].strip(' |')} ({l.get('n', 0):,.0f} €)".replace(",", " ") for l in oublis[:8]))
    return sorties


def bloquant(controles) -> bool:
    return any(c["gravite"] == "bloquant" for c in controles)
