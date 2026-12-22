"""Vérification des chiffres cités par un modèle de langage.

Chaque montant ou pourcentage écrit dans une analyse doit exister dans le
dossier remis à l'agent (à l'arrondi près). Sinon il est signalé.
"""
import re

NOMBRE = re.compile(
    r"(?<![\w,.\-−])([-−+]?)(\d{1,3}(?:[\s  ]\d{3})+|\d+)([.,]\d+)?"
    r"\s?(%|k€|K€|M€|€|milliards?|millions?|milliers?|mille)?(?![\w])"
)
FACTEURS = {"k€": 1e3, "mille": 1e3, "millier": 1e3, "milliers": 1e3, "M€": 1e6, "million": 1e6,
            "millions": 1e6, "milliard": 1e9, "milliards": 1e9}


def nombres(texte: str):
    """Liste de (valeur absolue, précision, unité, texte d'origine)."""
    sortie = []
    for m in NOMBRE.finditer(texte):
        _, entier, decimales, unite = m.groups()
        facteur = FACTEURS.get((unite or "").replace("K€", "k€"), 1)
        valeur = float(re.sub(r"\s", "", entier) + (decimales or "").replace(",", "."))
        precision = 0.5 * 10 ** -(len(decimales) - 1 if decimales else 0)
        sortie.append((valeur * facteur, precision * facteur, unite or "", m.group().strip()))
    return sortie


def categorie(unite: str) -> str:
    """Un pourcentage ne peut pas être justifié par un montant, ni l'inverse."""
    if unite == "%":
        return "pct"
    return "eur" if unite else "nu"


def a_verifier(valeur, unite) -> bool:
    """Les rangs et durées (« 6 à 24 mois ») ne sont pas des données ; les années, si."""
    return bool(unite) or valeur >= 1000


def chiffres_non_verifies(texte: str, valeurs_connues) -> list:
    """valeurs_connues : couples (catégorie, valeur) issus de valeurs_de."""
    connues = list(valeurs_connues)
    suspects = []
    for valeur, precision, unite, brut in nombres(texte):
        if not a_verifier(valeur, unite):
            continue
        cat = categorie(unite)
        annee = not unite and 1990 <= valeur <= 2100
        tolerance = 0 if annee else max(precision, valeur * 0.005)
        trouve = any(abs(valeur - c) <= tolerance for k, c in connues if cat == "nu" or k in (cat, "nu"))
        if not trouve and brut not in suspects:
            suspects.append(brut)
    return suspects


def valeurs_de(texte: str) -> set:
    return {(categorie(unite), v) for v, _, unite, _ in nombres(texte)}
