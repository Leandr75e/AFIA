"""Soldes intermédiaires de gestion, équilibres financiers et ratios.

Un indicateur vaut None quand il ne peut pas être calculé (donnée absente ou
dénominateur nul) : jamais 0 par défaut.
"""
from . import plan_comptable as pc
from .controles import disponibilite

LIBELLES = {
    "chiffre_affaires": ("Chiffre d'affaires", "€"),
    "marge_commerciale": ("Marge commerciale", "€"),
    "production_exercice": ("Production de l'exercice", "€"),
    "valeur_ajoutee": ("Valeur ajoutée", "€"),
    "ebe": ("Excédent brut d'exploitation", "€"),
    "resultat_exploitation": ("Résultat d'exploitation", "€"),
    "resultat_financier": ("Résultat financier", "€"),
    "rcai": ("Résultat courant avant impôts", "€"),
    "resultat_exceptionnel": ("Résultat exceptionnel", "€"),
    "resultat_net": ("Résultat net", "€"),
    "caf": ("Capacité d'autofinancement", "€"),
    "capitaux_propres": ("Capitaux propres", "€"),
    "dettes_financieres": ("Dettes financières", "€"),
    "total_bilan": ("Total du bilan", "€"),
    "fonds_de_roulement": ("Fonds de roulement net global", "€"),
    "besoin_en_fonds_de_roulement": ("Besoin en fonds de roulement", "€"),
    "tresorerie_nette": ("Trésorerie nette", "€"),
    "marge_nette_pct": ("Marge nette", "%"),
    "taux_marge_commerciale_pct": ("Taux de marge commerciale", "%"),
    "taux_valeur_ajoutee_pct": ("Taux de valeur ajoutée", "%"),
    "taux_marge_ebe_pct": ("Taux de marge d'EBE", "%"),
    "rentabilite_financiere_pct": ("Rentabilité financière (ROE)", "%"),
    "rentabilite_economique_pct": ("Rentabilité économique", "%"),
    "rentabilite_actif_pct": ("Rentabilité de l'actif (ROA)", "%"),
    "autonomie_financiere_pct": ("Autonomie financière", "%"),
    "endettement": ("Dettes totales / capitaux propres", "x"),
    "dettes_financieres_sur_capitaux_propres": ("Dettes financières / capitaux propres", "x"),
    "gearing": ("Gearing (dette financière nette / capitaux propres)", "x"),
    "capacite_remboursement_annees": ("Dettes financières / CAF", "ans"),
    "liquidite_generale": ("Liquidité générale", "x"),
    "liquidite_reduite": ("Liquidité réduite", "x"),
    "liquidite_immediate": ("Liquidité immédiate", "x"),
    "rotation_actif": ("Rotation de l'actif", "x"),
    "delai_clients_jours": ("Délai clients (hors correction de TVA)", "jours"),
    "delai_fournisseurs_jours": ("Délai fournisseurs (hors correction de TVA)", "jours"),
    "charges_personnel_sur_va_pct": ("Part de la valeur ajoutée absorbée par les charges de personnel", "%"),
    "vetuste_immobilisations_pct": ("Vétusté des immobilisations", "%"),
}
SOLDES = ["chiffre_affaires", "marge_commerciale", "production_exercice", "valeur_ajoutee", "ebe",
          "resultat_exploitation", "resultat_financier", "rcai", "resultat_exceptionnel", "resultat_net", "caf"]
EQUILIBRES = ["capitaux_propres", "dettes_financieres", "total_bilan", "fonds_de_roulement",
              "besoin_en_fonds_de_roulement", "tresorerie_nette"]
RATIOS = [k for k in LIBELLES if k not in SOLDES and k not in EQUILIBRES]


def _div(a, b, facteur=1.0, chiffres=2):
    if a is None or b is None or b == 0:
        return None
    return round(a / b * facteur, chiffres)


def _annee(etats, cle, dispo):
    v = {(s, p["nom"]): p[cle] for s in pc.SECTIONS for p in etats[s]}
    a = lambda nom: v[(pc.ACTIF, nom)]
    p = lambda nom: v[(pc.PASSIF, nom)]
    c = lambda nom: v[(pc.CHARGES, nom)]
    r = lambda nom: v[(pc.PRODUITS, nom)]
    out = dict.fromkeys(LIBELLES)

    if dispo["resultat"]:
        ventes = r("Ventes de marchandises")
        vendue = r("Production vendue (biens)") + r("Production vendue (services)")
        ca = ventes + vendue
        marge = ventes - c("Achats de marchandises") - c("Variations de stocks (marchandises)")
        production = vendue + r("Production stockée") + r("Production immobilisée")
        va = marge + production - c("Achats de matières premières") - c("Variations de stocks (matières)") \
            - c("Autres achats et charges externes")
        personnel = c("Salaires et traitements") + c("Charges sociales")
        ebe = va + r("Subventions d exploitation") - c("Impôts, taxes et versements assimilés") - personnel
        dotations = c("Dotations aux amortissements sur immobilisations") + c("Dotations aux provisions sur immobilisations") \
            + c("Dotations aux provisions sur actif circulant") + c("Dotations aux provisions pour risques et charges")
        reprises = r("Reprises sur amortissements et provisions (exploitation)")
        # Depuis la réforme du PCG (2025), les cessions d'immobilisations courantes passent en exploitation.
        cessions, cedees = r("Produits des cessions d'immobilisations"), c("Valeurs comptables des immobilisations cédées")
        rex = ebe + reprises + r("Transferts de charges (exploitation)") + r("Autres produits") + cessions \
            - dotations - c("Autres charges") - cedees
        rfin = r("Produits financiers") + r("Reprises sur provisions (financières)") \
            + r("Produits nets sur cessions de valeurs mobilières de placement") - c("Charges financières") \
            - c("Charges nettes sur cessions de valeurs mobilières de placement")
        rcai = rex + rfin + r("Quote-part de résultat sur opérations faites en commun")
        dot_exc = c("Dotations exceptionnelles aux amortissements et provisions") + c("Amortissements dérogatoires")
        rexc = r("Produits exceptionnels sur opérations de gestion") + r("Produits exceptionnels sur opérations en capital") \
            + r("Reprises exceptionnelles sur amortissements et provisions") - dot_exc \
            - c("Charges exceptionnelles sur opérations de gestion") - c("Charges exceptionnelles sur opérations en capital")
        net = rcai + rexc - c("Participation des salariés aux résultats") - c("Impôt sur les bénéfices")
        # CAF (méthode additive) : on retire ce qui n'est ni encaissé ni décaissé, et les cessions.
        caf = net + dotations + dot_exc - reprises - r("Reprises sur provisions (financières)") \
            - r("Reprises exceptionnelles sur amortissements et provisions") \
            - r("Produits exceptionnels sur opérations en capital") + c("Charges exceptionnelles sur opérations en capital") \
            - cessions + cedees
        out.update(chiffre_affaires=ca, marge_commerciale=marge, production_exercice=production, valeur_ajoutee=va,
                   ebe=ebe, resultat_exploitation=rex, resultat_financier=rfin, rcai=rcai,
                   resultat_exceptionnel=rexc, resultat_net=net, caf=caf,
                   marge_nette_pct=_div(net, ca, 100), taux_marge_commerciale_pct=_div(marge, ventes, 100),
                   taux_valeur_ajoutee_pct=_div(va, ca, 100), taux_marge_ebe_pct=_div(ebe, ca, 100),
                   charges_personnel_sur_va_pct=_div(personnel, va, 100) if va > 0 else None)

    if dispo["bilan"]:
        cp = sum(p(n) for n in ("Capital social", "Primes liées au capital", "Réserve légale", "Autres réserves",
                                "Report à nouveau", "Résultat de l'exercice", "Subventions d'investissement"))
        dettes_fin = p("Emprunts et dettes assimilées")
        dettes_exp = p("Dettes fournisseurs") + p("Dettes fiscales et sociales") + p("Autres dettes") + p("Produits constatés d'avance")
        immo = a("Immobilisations incorporelles") + a("Immobilisations corporelles") + a("Immobilisations financières")
        stocks = a("Stocks et en-cours")
        treso = a("Disponibilités") + a("Valeurs mobilières de placement")
        exploitation = stocks + a("Avances et acomptes versés sur commandes") + a("Créances clients") \
            + a("Autres créances") + a("Charges constatées d'avance")
        circulant = exploitation + treso
        total = immo + circulant
        fr = cp + p("Provisions pour risques et charges") + dettes_fin - immo
        bfr = exploitation - dettes_exp
        out.update(capitaux_propres=cp, dettes_financieres=dettes_fin, total_bilan=total, fonds_de_roulement=fr,
                   besoin_en_fonds_de_roulement=bfr, tresorerie_nette=treso,
                   autonomie_financiere_pct=_div(cp, total, 100),
                   endettement=_div(dettes_fin + dettes_exp, cp) if cp > 0 else None,
                   gearing=_div(dettes_fin - treso, cp) if cp > 0 else None,
                   dettes_financieres_sur_capitaux_propres=_div(dettes_fin, cp) if cp > 0 else None,
                   liquidite_generale=_div(circulant, dettes_exp),
                   liquidite_reduite=_div(circulant - stocks, dettes_exp),
                   liquidite_immediate=_div(treso, dettes_exp))
        if dispo["resultat"]:
            achats = c("Achats de marchandises") + c("Achats de matières premières") + c("Autres achats et charges externes")
            out.update(rentabilite_financiere_pct=_div(out["resultat_net"], cp, 100) if cp > 0 else None,
                       rentabilite_economique_pct=_div(out["resultat_exploitation"], cp + dettes_fin, 100),
                       rentabilite_actif_pct=_div(out["resultat_net"], total, 100),
                       rotation_actif=_div(out["chiffre_affaires"], total),
                       capacite_remboursement_annees=_div(dettes_fin, out["caf"]) if (out["caf"] or 0) > 0 else None,
                       delai_clients_jours=_div(a("Créances clients"), out["chiffre_affaires"], 365, 0),
                       delai_fournisseurs_jours=_div(p("Dettes fournisseurs"), achats, 365, 0))
    return out


def calculer(etats) -> dict:
    """Retourne {"n": {...}, "n_1": {...}} avec les clés de LIBELLES."""
    dispo = disponibilite(etats)
    res = {"n": _annee(etats, "valeur_n", dispo["n"]), "n_1": _annee(etats, "valeur_n_1", dispo["n_1"])}
    # La vétusté n'existe que pour N : le document ne donne pas le brut de N-1.
    immo = [p for p in etats[pc.ACTIF] if p["nom"].startswith("Immobilisations") and p["nom"] != "Immobilisations financières"]
    brut, amort = sum(p["valeur_brut_n"] for p in immo), sum(p["amortissement_n"] for p in immo)
    res["n"]["vetuste_immobilisations_pct"] = _div(amort, brut, 100) if amort else None
    return res


def formater(valeur, unite) -> str:
    if valeur is None:
        return "n.d."
    if unite == "€":
        return f"{valeur:,.0f} €".replace(",", " ")
    if unite == "jours":
        return f"{valeur:.0f} j"
    texte = f"{valeur:.2f}".replace(".", ",")
    return {"%": f"{texte} %", "x": f"{texte} x", "ans": f"{texte} ans"}[unite]


def tableau(indicateurs, cles) -> str:
    """Tableau Markdown N / N-1 ; les lignes vides sont omises."""
    lignes = ["| Indicateur | N | N-1 | Variation |", "|---|---:|---:|---:|"]
    for k in cles:
        nom, unite = LIBELLES[k]
        n, n1 = indicateurs["n"].get(k), indicateurs["n_1"].get(k)
        if n is None and n1 is None:
            continue
        var = "—"
        if n is not None and n1 not in (None, 0):
            var = f"{(n - n1) / abs(n1) * 100:+.1f} %".replace(".", ",")
        lignes.append(f"| {nom} | {formater(n, unite)} | {formater(n1, unite)} | {var} |")
    return "\n".join(lignes)
