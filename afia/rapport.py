"""Assemblage du rapport final en Markdown. Les tableaux viennent du code, les textes des agents."""
from datetime import date

from .agents import AGENTS
from .calcul import EQUILIBRES, RATIOS, SOLDES, tableau
from .secteur import tableau as tableau_secteur


def composer(entreprise, etats, controles, indicateurs, analyses, plan, modele, comparaison=()) -> str:
    nom = entreprise.get("Nom") or "Entreprise"
    infos = " · ".join(v for k, v in entreprise.items() if k != "Nom" and v)
    m = [f"# Analyse financière — {nom}", "", f"{infos + ' · ' if infos else ''}Rapport du {date.today():%d/%m/%Y}", ""]

    reussis = sum(c["ok"] for c in controles)
    m += ["## Fiabilité des données", "", f"{reussis} contrôle(s) satisfait(s) sur {len(controles)}.", "",
          "| Contrôle | Résultat | Détail |", "|---|---|---|"]
    m += [f"| {c['controle'].replace('|', ' ')} | {'✅' if c['ok'] else '⚠️'} | {c['detail'].replace('|', ' ')} |"
          for c in controles]
    for note in etats.get("notes_de_lecture", []):
        m += ["", f"> {note}"]
    modele_classes = [l for l in etats.get("lignes_lues", []) if l.get("classe_par_modele")]
    if modele_classes:
        m += ["", "Libellés rattachés par le modèle (à vérifier) : "
              + " ; ".join(f"« {l['libelle']} » → {l['poste']}" for l in modele_classes) + "."]

    m += ["", "## Chiffres clés"]
    for titre, cles in (("Soldes intermédiaires de gestion", SOLDES), ("Équilibres financiers", EQUILIBRES),
                        ("Ratios", RATIOS)):
        t = tableau(indicateurs, cles)
        if t.count("\n") > 1:
            m += ["", f"### {titre}", "", t]

    for agent in AGENTS:
        a = analyses.get(agent.nom)
        montrer_tableau = agent.nom == "secteur" and comparaison
        if not a and not montrer_tableau:
            continue
        m += ["", f"## {agent.titre}"]
        if montrer_tableau:
            m += ["", tableau_secteur(comparaison)]
        if not a:
            continue
        m += ["", a["texte"]]
        if a["non_verifies"]:
            m += ["", "> ⚠️ Chiffres cités ici mais absents des données, à ne pas reprendre sans vérification : "
                  + ", ".join(a["non_verifies"]) + "."]

    m += ["", "## Déroulé de l'analyse", ""]
    m += [f"- {ligne}" for ligne in plan]
    m += ["", f"Montants lus et calculés par le code. Textes rédigés par le modèle local {modele or '— (aucun)'}. "
          "Ce rapport est une aide à l'analyse, pas un avis d'expert-comptable.", ""]
    return "\n".join(m)
