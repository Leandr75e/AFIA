"""Diagnostic calculé : causes des évolutions, points forts, points de vigilance, actions.

Tout ce qui est affirmé ici découle d'une règle écrite ci-dessous et de montants
lus dans les documents. Aucun modèle de langage : un modèle local de 7 milliards de
paramètres, essayé sur ces phrases, inversait des causes sans que cela se détecte.
"""
from dataclasses import dataclass

from . import plan_comptable as pc
from .calcul import formater

FORCE, VIGILANCE, FAIT = "force", "vigilance", "fait"
ACTIVITE, STRUCTURE = "activite", "structure"


@dataclass
class Constat:
    theme: str
    nature: str
    titre: str
    texte: str
    action: str = ""
    suivi: str = ""
    priorite: int = 3  # 1 = à traiter en premier


def eur(v) -> str:
    return formater(v, "€")


def ecart(v) -> str:
    return ("+" if v > 0 else "") + formater(v, "€")


def pct(v, signe=False) -> str:
    return (f"{v:+.1f} %" if signe else f"{v:.1f} %").replace(".", ",")


def _variation(n, n1):
    return None if n is None or n1 in (None, 0) else (n - n1) / abs(n1) * 100


def _postes(etats, cle):
    return {(s, p["nom"]): p[cle] for s in pc.SECTIONS for p in etats[s]}


def _somme(v, section, *noms):
    return sum(v.get((section, n), 0.0) for n in noms)


# ----- causes : chaque décomposition tombe exactement sur l'écart qu'elle explique -----
def effets_resultat(etats, ind) -> list:
    """(cause, effet sur le résultat net) entre N-1 et N ; la somme des effets égale la variation."""
    n, n1 = ind["n"], ind["n_1"]
    if n["resultat_net"] is None or n1["resultat_net"] is None:
        return []
    v, v1 = _postes(etats, "valeur_n"), _postes(etats, "valeur_n_1")
    d = lambda section, *noms: _somme(v, section, *noms) - _somme(v1, section, *noms)
    delta = lambda k: n[k] - n1[k]
    effets = [
        ("marge commerciale", delta("marge_commerciale")),
        ("production", delta("production_exercice")),
        ("matières consommées", -d(pc.CHARGES, "Achats de matières premières", "Variations de stocks (matières)")),
        ("autres achats et charges externes", -d(pc.CHARGES, "Autres achats et charges externes")),
        ("charges de personnel", -d(pc.CHARGES, "Salaires et traitements", "Charges sociales")),
        ("impôts et taxes", -d(pc.CHARGES, "Impôts, taxes et versements assimilés")),
        ("subventions d'exploitation", d(pc.PRODUITS, "Subventions d exploitation")),
        ("dotations nettes des reprises",
         d(pc.PRODUITS, "Reprises sur amortissements et provisions (exploitation)", "Transferts de charges (exploitation)")
         - d(pc.CHARGES, "Dotations aux amortissements sur immobilisations", "Dotations aux provisions sur immobilisations",
             "Dotations aux provisions sur actif circulant", "Dotations aux provisions pour risques et charges")),
    ]
    effets.append(("autres produits et charges d'exploitation", delta("resultat_exploitation") - sum(e for _, e in effets)))
    effets += [
        ("résultat financier", delta("rcai") - delta("resultat_exploitation")),
        ("résultat exceptionnel", delta("resultat_exceptionnel")),
        ("impôt sur les bénéfices et participation", delta("resultat_net") - delta("rcai") - delta("resultat_exceptionnel")),
    ]
    return [(nom, round(e, 2)) for nom, e in effets if abs(e) >= 0.5]


def effets_bfr(etats, ind) -> list:
    """(cause, effet sur le besoin en fonds de roulement) : positif = le besoin augmente."""
    if ind["n"]["besoin_en_fonds_de_roulement"] is None or ind["n_1"]["besoin_en_fonds_de_roulement"] is None:
        return []
    v, v1 = _postes(etats, "valeur_n"), _postes(etats, "valeur_n_1")
    d = lambda section, *noms: _somme(v, section, *noms) - _somme(v1, section, *noms)
    effets = [
        ("stocks", d(pc.ACTIF, "Stocks et en-cours")),
        ("créances clients", d(pc.ACTIF, "Créances clients")),
        ("autres créances et avances", d(pc.ACTIF, "Autres créances", "Avances et acomptes versés sur commandes",
                                        "Charges constatées d'avance")),
        ("dettes fournisseurs", -d(pc.PASSIF, "Dettes fournisseurs")),
        ("dettes fiscales et sociales", -d(pc.PASSIF, "Dettes fiscales et sociales")),
        ("autres dettes et produits d'avance", -d(pc.PASSIF, "Autres dettes", "Produits constatés d'avance")),
    ]
    return [(nom, round(e, 2)) for nom, e in effets if abs(e) >= 0.5]


def effets_tresorerie(etats, ind) -> list:
    """(cause, effet sur la trésorerie) entre les deux clôtures."""
    n, n1 = ind["n"], ind["n_1"]
    if n["tresorerie_nette"] is None or n1["tresorerie_nette"] is None:
        return []
    v, v1 = _postes(etats, "valeur_n"), _postes(etats, "valeur_n_1")
    d = lambda section, *noms: _somme(v, section, *noms) - _somme(v1, section, *noms)
    effets = [
        ("capitaux propres", n["capitaux_propres"] - n1["capitaux_propres"]),
        ("provisions", d(pc.PASSIF, "Provisions pour risques et charges")),
        ("emprunts et dettes financières", n["dettes_financieres"] - n1["dettes_financieres"]),
        ("investissements nets des amortissements", -d(pc.ACTIF, "Immobilisations incorporelles", "Immobilisations corporelles",
                                                       "Immobilisations financières")),
        ("besoin en fonds de roulement", n1["besoin_en_fonds_de_roulement"] - n["besoin_en_fonds_de_roulement"]),
    ]
    reste = n["tresorerie_nette"] - n1["tresorerie_nette"] - sum(e for _, e in effets)
    effets.append(("écart d'équilibre du bilan (à vérifier)", reste))
    return [(nom, round(e, 2)) for nom, e in effets if abs(e) >= 0.5]


# Chaque cause dite avec son sens : (quand l'effet est positif, quand il est négatif).
def _hausse_baisse(quoi):
    return f"la hausse {quoi}", f"la baisse {quoi}"


def _baisse_hausse(quoi):
    return f"la baisse {quoi}", f"la hausse {quoi}"


SENS_RESULTAT = {
    "marge commerciale": _hausse_baisse("de la marge commerciale"),
    "production": _hausse_baisse("de la production"),
    "matières consommées": _baisse_hausse("des matières consommées"),
    "autres achats et charges externes": _baisse_hausse("des autres achats et charges externes"),
    "charges de personnel": _baisse_hausse("des charges de personnel"),
    "impôts et taxes": _baisse_hausse("des impôts et taxes"),
    "subventions d'exploitation": _hausse_baisse("des subventions d'exploitation"),
    "dotations nettes des reprises": _baisse_hausse("des dotations nettes des reprises"),
    "autres produits et charges d'exploitation": ("les autres produits et charges d'exploitation",) * 2,
    "résultat financier": ("l'amélioration du résultat financier", "la dégradation du résultat financier"),
    "résultat exceptionnel": ("l'amélioration du résultat exceptionnel", "la dégradation du résultat exceptionnel"),
    "impôt sur les bénéfices et participation": _baisse_hausse("de l'impôt sur les bénéfices et de la participation"),
}
SENS_BFR = {
    "stocks": _hausse_baisse("des stocks"),
    "créances clients": _hausse_baisse("des créances clients"),
    "autres créances et avances": _hausse_baisse("des autres créances et avances"),
    "dettes fournisseurs": _baisse_hausse("des dettes fournisseurs"),
    "dettes fiscales et sociales": _baisse_hausse("des dettes fiscales et sociales"),
    "autres dettes et produits d'avance": _baisse_hausse("des autres dettes et produits d'avance"),
}
SENS_TRESORERIE = {
    "capitaux propres": _hausse_baisse("des capitaux propres"),
    "provisions": _hausse_baisse("des provisions"),
    "emprunts et dettes financières": _hausse_baisse("des dettes financières"),
    "investissements nets des amortissements": _baisse_hausse("des immobilisations nettes"),
    "besoin en fonds de roulement": _baisse_hausse("du besoin en fonds de roulement"),
    "écart d'équilibre du bilan (à vérifier)": ("un écart d'équilibre du bilan à vérifier",) * 2,
}


def _principaux(effets, sens, hausse, baisse, combien=4) -> str:
    """« Ce qui le fait monter : la hausse des stocks (7 000 €). Ce qui le fait baisser : ... »"""
    grands = sorted(effets, key=lambda e: -abs(e[1]))[:combien]
    phrases = []
    for titre, positif in ((hausse, True), (baisse, False)):
        causes = [f"{sens[nom][0 if positif else 1]} ({eur(abs(e))})" for nom, e in grands if (e > 0) == positif]
        if causes:
            phrases.append(f"{titre} : {', '.join(causes)}.")
    return " ".join(phrases)


# ----- règles -----
ACTIONS_BFR = {
    "créances clients": ("Relancer les factures échues et demander des acomptes à la commande.", "Créances clients et délai clients"),
    "stocks": ("Identifier les stocks qui tournent peu et ajuster les réapprovisionnements.", "Montant des stocks"),
    "autres créances et avances": ("Vérifier les créances diverses (TVA, acomptes) et leur date d'encaissement.", "Autres créances"),
    "dettes fournisseurs": ("Revoir les conditions de paiement avec les principaux fournisseurs, dans le cadre légal.",
                            "Délai fournisseurs"),
    "dettes fiscales et sociales": ("Anticiper l'échéancier fiscal et social dans le plan de trésorerie.",
                                    "Dettes fiscales et sociales"),
    "autres dettes et produits d'avance": ("Suivre les échéances des dettes diverses.", "Autres dettes"),
}
POIDS = (
    ("Les matières et marchandises consommées pèsent", "Renégocier les achats et mesurer les pertes de matière.",
     ((pc.CHARGES, "Achats de matières premières"), (pc.CHARGES, "Variations de stocks (matières)"),
      (pc.CHARGES, "Achats de marchandises"), (pc.CHARGES, "Variations de stocks (marchandises)"))),
    ("Les autres achats et charges externes pèsent", "Passer en revue les contrats (loyers, énergie, sous-traitance, assurances).",
     ((pc.CHARGES, "Autres achats et charges externes"),)),
    ("Les charges de personnel pèsent", "Rapprocher l'évolution de la masse salariale de celle de l'activité.",
     ((pc.CHARGES, "Salaires et traitements"), (pc.CHARGES, "Charges sociales"))),
)


def _activite(etats, ind, out):
    n, n1 = ind["n"], ind["n_1"]
    ca, ca1, net, net1, ebe = n["chiffre_affaires"], n1["chiffre_affaires"], n["resultat_net"], n1["resultat_net"], n["ebe"]
    if net is None:
        return
    var = _variation(ca, ca1)
    if var is not None:
        texte = f"Le chiffre d'affaires passe de {eur(ca1)} à {eur(ca)} ({pct(var, True)})."
        if var >= 2:
            out.append(Constat(ACTIVITE, FORCE, f"Chiffre d'affaires en hausse de {pct(var)}", texte))
        elif var <= -2:
            out.append(Constat(ACTIVITE, VIGILANCE, f"Chiffre d'affaires en baisse de {pct(abs(var))}", texte,
                               "Identifier les clients, produits ou chantiers à l'origine de la baisse.",
                               "Chiffre d'affaires mensuel", 2))
        else:
            out.append(Constat(ACTIVITE, FAIT, "Chiffre d'affaires stable", texte))

    effets = effets_resultat(etats, ind)
    if effets:
        texte = (f"Le résultat net passe de {eur(net1)} à {eur(net)} ({ecart(net - net1)}). "
                 + _principaux(effets, SENS_RESULTAT, "Ce qui a amélioré le résultat", "Ce qui l'a pénalisé"))
        nature = FORCE if net > 0 and net >= net1 else FAIT if net >= net1 else VIGILANCE
        titre = f"Résultat net en {'hausse' if net >= net1 else 'baisse'}, à {eur(net)}"
        action = "Agir sur les effets défavorables les plus lourds." if nature == VIGILANCE else ""
        out.append(Constat(ACTIVITE, nature, titre, texte, action, "Résultat net", 2))
    if net < 0:
        out.append(Constat(ACTIVITE, VIGILANCE, "Exercice déficitaire", f"L'exercice se solde par une perte de {eur(abs(net))}.",
                           "Établir un plan de retour à l'équilibre et un prévisionnel de trésorerie.", "Résultat mensuel", 1))

    if ebe is not None and ca:
        taux, taux1 = n["taux_marge_ebe_pct"], n1["taux_marge_ebe_pct"]
        compare = f", contre {pct(taux1)} en N-1" if taux1 is not None else ""
        texte = f"L'excédent brut d'exploitation est de {eur(ebe)}, soit {pct(taux)} du chiffre d'affaires{compare}."
        if ebe <= 0:
            out.append(Constat(ACTIVITE, VIGILANCE, "L'exploitation ne dégage pas d'excédent", texte,
                               "Revoir en priorité les prix de vente et la structure de coûts.", "Excédent brut d'exploitation", 1))
        elif taux1 is not None and taux - taux1 >= 1:
            out.append(Constat(ACTIVITE, FORCE, f"Marge d'exploitation en progrès ({pct(taux)})", texte))
        elif taux1 is not None and taux1 - taux >= 1:
            out.append(Constat(ACTIVITE, VIGILANCE, f"Marge d'exploitation en recul ({pct(taux)})", texte,
                               "Identifier les charges qui progressent plus vite que les ventes.", "Taux de marge d'EBE", 2))
        else:
            out.append(Constat(ACTIVITE, FAIT, f"Marge d'exploitation de {pct(taux)}", texte))

    if ca and ca1:
        v, v1 = _postes(etats, "valeur_n"), _postes(etats, "valeur_n_1")
        for debut, action, cles in POIDS:
            poids, poids1 = sum(v.get(c, 0) for c in cles) / ca * 100, sum(v1.get(c, 0) for c in cles) / ca1 * 100
            if not poids and not poids1:
                continue
            texte = f"{debut} {pct(poids)} du chiffre d'affaires, contre {pct(poids1)} en N-1."
            if poids - poids1 >= 1:
                titre = debut.replace(" pèsent", " pèsent davantage")
                out.append(Constat(ACTIVITE, VIGILANCE, titre, texte, action, "Poids dans le chiffre d'affaires", 3))
            elif poids1 - poids >= 1:
                out.append(Constat(ACTIVITE, FORCE, debut.replace(" pèsent", " pèsent moins"), texte))

    exceptionnel = n["resultat_exceptionnel"]
    if net > 0 and exceptionnel and exceptionnel > 0.3 * net:
        out.append(Constat(ACTIVITE, VIGILANCE, "Résultat porté par l'exceptionnel",
                           f"Le résultat exceptionnel de {eur(exceptionnel)} compte pour beaucoup dans le résultat net de {eur(net)}.",
                           "Juger la rentabilité sur le résultat courant, hors éléments non récurrents.",
                           "Résultat courant avant impôts", 3))
    financier = n["resultat_financier"]
    if ebe and ebe > 0 and financier is not None and -financier > 0.25 * ebe:
        out.append(Constat(ACTIVITE, VIGILANCE, "Poids élevé des frais financiers",
                           f"Le résultat financier de {eur(financier)} absorbe une part importante de l'excédent brut d'exploitation de {eur(ebe)}.",
                           "Renégocier les conditions de financement.", "Charges financières", 2))


def _structure(etats, ind, out):
    n, n1 = ind["n"], ind["n_1"]
    cp = n["capitaux_propres"]
    if cp is None:
        return
    capital = _postes(etats, "valeur_n").get((pc.PASSIF, "Capital social"), 0)
    if cp <= 0:
        out.append(Constat(STRUCTURE, VIGILANCE, "Capitaux propres négatifs", f"Les capitaux propres sont de {eur(cp)}.",
                           "Voir sans attendre avec l'expert-comptable la recapitalisation et les obligations légales.",
                           "Capitaux propres", 1))
    elif capital and cp < capital / 2:
        out.append(Constat(STRUCTURE, VIGILANCE, "Capitaux propres inférieurs à la moitié du capital",
                           f"Les capitaux propres ({eur(cp)}) sont inférieurs à la moitié du capital social ({eur(capital)}).",
                           "La loi peut imposer de consulter les associés : à vérifier avec l'expert-comptable.",
                           "Capitaux propres", 1))
    autonomie = n["autonomie_financiere_pct"]
    if autonomie is not None and cp > 0:
        texte = f"Les capitaux propres représentent {pct(autonomie)} du total du bilan."
        if autonomie >= 35:
            out.append(Constat(STRUCTURE, FORCE, f"Autonomie financière solide ({pct(autonomie)})", texte))
        elif autonomie < 20:
            out.append(Constat(STRUCTURE, VIGILANCE, f"Autonomie financière faible ({pct(autonomie)})", texte,
                               "Renforcer les fonds propres (mise en réserve du résultat, apport).", "Autonomie financière", 2))
        else:
            out.append(Constat(STRUCTURE, FAIT, f"Autonomie financière de {pct(autonomie)}", texte))

    treso, treso1 = n["tresorerie_nette"], n1["tresorerie_nette"]
    effets = effets_tresorerie(etats, ind)
    if effets:
        texte = (f"La trésorerie passe de {eur(treso1)} à {eur(treso)} ({ecart(treso - treso1)}). "
                 + _principaux(effets, SENS_TRESORERIE, "Ce qui l'a alimentée", "Ce qui l'a consommée"))
        if (n["resultat_net"] or 0) > 0 and treso < treso1:
            texte = "L'entreprise est bénéficiaire, mais sa trésorerie recule. " + texte
        var = _variation(treso, treso1)
        if var is not None and var <= -10:
            out.append(Constat(STRUCTURE, VIGILANCE, f"Trésorerie en baisse, à {eur(treso)}", texte,
                               "Tenir un prévisionnel de trésorerie sur les prochains mois.", "Solde de trésorerie", 2))
        else:
            out.append(Constat(STRUCTURE, FORCE if treso > treso1 else FAIT, f"Trésorerie de {eur(treso)}", texte))
    if treso is not None and treso <= 0:
        out.append(Constat(STRUCTURE, VIGILANCE, "Aucune trésorerie disponible", f"La trésorerie à la clôture est de {eur(treso)}.",
                           "Sécuriser un financement court terme et un suivi hebdomadaire.", "Solde de trésorerie", 1))

    bfr, bfr1 = n["besoin_en_fonds_de_roulement"], n1["besoin_en_fonds_de_roulement"]
    effets = effets_bfr(etats, ind)
    if effets and bfr > bfr1:
        causes = _principaux(effets, SENS_BFR, "Ce qui augmente le besoin", "Ce qui le réduit")
        texte = f"Le besoin en fonds de roulement passe de {eur(bfr1)} à {eur(bfr)} ({ecart(bfr - bfr1)}). {causes}"
        cause = max(effets, key=lambda e: e[1])[0]
        action, suivi = ACTIONS_BFR[cause]
        if cause in ("créances clients", "stocks"):
            texte += " Cet argent est engagé dans l'activité mais pas encore encaissé."
        activite = _variation(n["chiffre_affaires"], n1["chiffre_affaires"]) or 0
        croissance = _variation(bfr, bfr1)
        if croissance is None or croissance > activite + 10:
            out.append(Constat(STRUCTURE, VIGILANCE, f"Besoin en fonds de roulement en hausse, porté par {SENS_BFR[cause][0]}",
                               texte, action, suivi, 2))
        else:
            out.append(Constat(STRUCTURE, FAIT, "Besoin en fonds de roulement en hausse avec l'activité", texte))
    elif effets and bfr < bfr1:
        out.append(Constat(STRUCTURE, FORCE, "Besoin en fonds de roulement en baisse",
                           f"Le besoin en fonds de roulement passe de {eur(bfr1)} à {eur(bfr)} ({ecart(bfr - bfr1)}). "
                           + _principaux(effets, SENS_BFR, "Ce qui augmente le besoin", "Ce qui le réduit")))

    liquidite = n["liquidite_generale"]
    if liquidite is not None:
        texte = f"La liquidité générale est de {formater(liquidite, 'x')}."
        if liquidite < 1:
            out.append(Constat(STRUCTURE, VIGILANCE, "Les dettes à court terme dépassent l'actif circulant", texte,
                               "Rééchelonner les dettes ou renforcer les ressources stables.", "Liquidité générale", 1))
        elif liquidite >= 1.5:
            out.append(Constat(STRUCTURE, FORCE, f"Liquidité confortable ({formater(liquidite, 'x')})", texte))

    dettes, caf, annees = n["dettes_financieres"], n["caf"], n["capacite_remboursement_annees"]
    if dettes and caf is not None:
        if caf <= 0:
            out.append(Constat(STRUCTURE, VIGILANCE, "La capacité d'autofinancement ne couvre pas la dette",
                               f"La capacité d'autofinancement est de {eur(caf)} pour {eur(dettes)} de dettes financières.",
                               "Revoir l'échéancier de la dette avec la banque.", "Capacité d'autofinancement", 1))
        elif annees is not None:
            texte = (f"La capacité d'autofinancement de l'exercice est de {eur(caf)} : à ce rythme, les dettes "
                     f"financières de {eur(dettes)} seraient remboursées en {formater(annees, 'ans')}.")
            if annees > 4:
                out.append(Constat(STRUCTURE, VIGILANCE, "Dette lourde au regard de l'autofinancement", texte,
                                   "Limiter le nouvel endettement et améliorer l'autofinancement.",
                                   "Dettes financières / CAF", 2))
            elif annees <= 3:
                out.append(Constat(STRUCTURE, FORCE, f"Dette remboursable en {formater(annees, 'ans')}", texte))

    for cle, qui, action, suivi in (
            ("delai_clients_jours", "clients", "Durcir le suivi des encaissements et facturer plus tôt.", "Délai clients"),
            ("delai_fournisseurs_jours", "fournisseurs", "Vérifier l'absence de factures en retard.", "Délai fournisseurs")):
        jours = n[cle]
        # 60 jours est le plafond légal ; le ratio est calculé sur des montants hors TVA au dénominateur, d'où la marge.
        if jours is not None and jours > 72:
            out.append(Constat(STRUCTURE, VIGILANCE, f"Délai {qui} très long ({formater(jours, 'jours')})",
                               f"Le délai {qui} estimé est de {formater(jours, 'jours')} (hors correction de TVA), "
                               "au-delà du plafond légal de 60 jours.", action, suivi, 2))
    vetuste = n["vetuste_immobilisations_pct"]
    if vetuste is not None and vetuste > 70:
        out.append(Constat(STRUCTURE, VIGILANCE, "Outil de production ancien",
                           f"Les immobilisations sont amorties à {pct(vetuste)}.",
                           "Chiffrer les renouvellements à prévoir et leur financement.", "Vétusté des immobilisations", 3))


def diagnostiquer(etats, indicateurs, controles=()) -> dict:
    constats = []
    _activite(etats, indicateurs, constats)
    _structure(etats, indicateurs, constats)
    ecarts = sum(not c["ok"] for c in controles)
    vigilances = sorted((c for c in constats if c.nature == VIGILANCE), key=lambda c: c.priorite)
    forces = [c for c in constats if c.nature == FORCE]
    if not constats:
        avis = "Données insuffisantes pour un avis."
    elif any(c.priorite == 1 for c in vigilances):
        avis = "Situation à traiter en priorité."
    elif len(vigilances) > len(forces):
        avis = "Situation à surveiller."
    else:
        avis = "Situation globalement saine sur les indicateurs calculés."
    if ecarts:
        avis += f" Attention : {ecarts} contrôle(s) de cohérence en écart, conclusions à vérifier."
    return {
        "avis": avis,
        "constats": constats,
        "forces": forces,
        "vigilances": vigilances,
        "recommandations": [c for c in vigilances if c.action][:5],
        "effets": {"resultat": effets_resultat(etats, indicateurs), "bfr": effets_bfr(etats, indicateurs),
                   "tresorerie": effets_tresorerie(etats, indicateurs)},
    }
