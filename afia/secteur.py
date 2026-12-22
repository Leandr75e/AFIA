"""Données sectorielles : lecture d'un fichier fourni, ou préparation de la recherche.

AFIA n'invente pas de repères de marché. S'ils ne sont pas fournis, le
coordinateur écrit la demande de recherche à soumettre à l'outil de son choix.
"""
import json
import re
import unicodedata
from pathlib import Path

from .calcul import LIBELLES, formater

# Indicateur d'AFIA -> noms sous lesquels il peut apparaître dans un fichier de repères.
ALIAS = {
    "marge_nette_pct": ("marge_nette",),
    "taux_marge_commerciale_pct": ("taux_marge_commerciale", "marge_commerciale"),
    "taux_marge_ebe_pct": ("taux_marge_ebe", "marge_ebe", "ebitda_margin", "marge_ebitda"),
    "taux_valeur_ajoutee_pct": ("taux_valeur_ajoutee", "taux_va"),
    "rentabilite_financiere_pct": ("roe", "rentabilite_financiere"),
    "rentabilite_actif_pct": ("roa", "rentabilite_actif"),
    "autonomie_financiere_pct": ("autonomie_financiere",),
    "dettes_financieres_sur_capitaux_propres": ("debt_to_equity", "dettes_sur_capitaux_propres"),
    "gearing": ("gearing",),
    "liquidite_generale": ("liquidite_generale", "current_ratio"),
    "liquidite_reduite": ("liquidite_reduite", "quick_ratio"),
    "liquidite_immediate": ("liquidite_immediate", "cash_ratio"),
    "delai_clients_jours": ("delai_clients_jours", "delai_clients", "delais_clients"),
    "delai_fournisseurs_jours": ("delai_fournisseurs_jours", "delai_fournisseurs", "delais_fournisseurs"),
}


def _cle(texte: str) -> str:
    t = unicodedata.normalize("NFKD", texte).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "_", t).strip("_")


def _feuilles(noeud):
    if isinstance(noeud, dict):
        for k, v in noeud.items():
            if isinstance(v, (dict, list)):
                yield from _feuilles(v)
            else:
                yield _cle(k), v
    elif isinstance(noeud, list):
        for v in noeud:
            yield from _feuilles(v)


def _fourchette(valeur, unite):
    """« 3–7 % », « 1,4 x », 45 -> (bas, haut) ; None si illisible."""
    if isinstance(valeur, (int, float)):
        nombres, texte = [float(valeur)], ""
    else:
        texte = str(valeur).split(":")[0]
        nombres = [float(n.replace(",", ".")) for n in re.findall(r"(?<![\w.,])\d+(?:[.,]\d+)?", texte)][:2]
    if not nombres:
        return None
    if unite == "%" and "%" not in texte and max(nombres) <= 1:
        nombres = [n * 100 for n in nombres]
    return min(nombres), max(nombres)


def comparer(texte_secteur: str, indicateurs) -> list:
    """Lignes (indicateur, valeur de l'entreprise, repère, position). Le sens est calculé ici, pas par le modèle."""
    try:
        feuilles = list(_feuilles(json.loads(texte_secteur)))
    except ValueError:
        return []
    lignes = []
    for indicateur, alias in ALIAS.items():
        valeur = indicateurs["n"].get(indicateur)
        if valeur is None:
            continue
        nom, unite = LIBELLES[indicateur]
        for cle, brut in feuilles:
            bornes = _fourchette(brut, unite) if cle in alias and brut is not None else None
            if not bornes:
                continue
            bas, haut = bornes
            repere = formater(bas, unite) if bas == haut else f"{formater(bas, unite)} à {formater(haut, unite)}"
            if bas * 0.95 <= valeur <= haut * 1.05:
                position = "dans la fourchette" if bas != haut else "proche du repère"
            else:
                position = "au-dessus" if valeur > haut else "en dessous"
            lignes.append((nom, formater(valeur, unite), repere, position))
            break
    return lignes


def tableau(lignes) -> str:
    return "\n".join(["| Indicateur | Entreprise (N) | Repère du secteur | Position |", "|---|---:|---:|---|"]
                     + [f"| {' | '.join(l)} |" for l in lignes])


def lire(chemin) -> str:
    texte = Path(chemin).read_text(encoding="utf-8", errors="replace")
    try:
        return json.dumps(json.loads(texte), ensure_ascii=False, indent=1)
    except ValueError:
        return texte


def demande_de_recherche(secteur: str, ville: str, taille: str) -> str:
    cles = ", ".join(f'"{a[0]}"' for a in ALIAS.values())
    return f"""Réalise une analyse sectorielle du secteur « {secteur or 'à préciser'} », zone « {ville or 'France'} »,
pour des entreprises de type {taille or 'TPE/PME'}.

Réponds uniquement en JSON, avec ces clés :
- "ratios_financiers_moyens" : un objet avec les clés {cles} (valeurs du type "8 %", "1,4 x", "45 jours",
  ou une fourchette "3 à 7 %") ;
- "sante_du_secteur" : croissance sur 3 à 5 ans, défaillances, saisonnalité ;
- "concurrence_et_innovation" ;
- "problematiques" ;
- "sources" : la source de chaque chiffre (organisme, année, lien).

Données récentes uniquement. Si un chiffre n'est pas disponible, mets null au lieu de l'estimer.
Enregistre la réponse dans un fichier .json puis relance AFIA avec --donnees-secteur <fichier>.
"""
