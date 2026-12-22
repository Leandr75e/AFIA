"""Graphiques en cascade : d'où l'on part, ce qui a joué, où l'on arrive."""


def cascade(diagnostic, indicateurs, cle: str) -> list:
    """Barres d'une cascade pour "resultat" ou "tresorerie" : (libellé, bas, haut, nature).

    nature : "total", "favorable" ou "defavorable". Liste vide sans exercice précédent.
    """
    indicateur = {"resultat": "resultat_net", "tresorerie": "tresorerie_nette"}[cle]
    effets = diagnostic["effets"][cle]
    n, n1 = indicateurs["n"][indicateur], indicateurs["n_1"][indicateur]
    if not effets or n is None or n1 is None:
        return []
    effets = sorted(effets, key=lambda e: -abs(e[1]))
    garde, reste = effets[:6], round(sum(e for _, e in effets[6:]), 2)
    if reste:
        garde.append(("autres causes", reste))
    barres, niveau = [("N-1", min(0, n1), max(0, n1), "total")], n1
    for nom, effet in garde:
        barres.append((nom[0].upper() + nom[1:], min(niveau, niveau + effet), max(niveau, niveau + effet),
                       "favorable" if effet > 0 else "defavorable"))
        niveau += effet
    barres.append(("N", min(0, n), max(0, n), "total"))
    return barres
