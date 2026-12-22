"""Assemblage du rapport en Markdown : le diagnostic et les tableaux viennent du code."""
from datetime import date

from .calcul import EQUILIBRES, RATIOS, SOLDES, tableau
from .diagnostic import ecart
from .secteur import tableau as tableau_secteur


def _tableau_effets(titre: str, colonne: str, total: str, effets) -> list:
    if not effets:
        return []
    lignes = ["", f"### {titre}", "", f"| Cause | {colonne} |", "|---|---:|"]
    lignes += [f"| {nom[0].upper() + nom[1:]} | {ecart(e)} |" for nom, e in sorted(effets, key=lambda e: -abs(e[1]))]
    lignes.append(f"| **{total}** | **{ecart(round(sum(e for _, e in effets), 2))}** |")
    return lignes


def composer(entreprise, etats, controles, indicateurs, diagnostic, analyses, plan, modele, comparaison=()) -> str:
    nom = entreprise.get("Nom") or "Entreprise"
    infos = " · ".join(v for k, v in entreprise.items() if k != "Nom" and v)
    m = [f"# Analyse financière — {nom}", "", f"{infos + ' · ' if infos else ''}Rapport du {date.today():%d/%m/%Y}"]
    texte = lambda agent: (analyses.get(agent) or {}).get("texte", "")

    m += ["", "## Synthèse", "", f"**{diagnostic['avis']}**"]
    if texte("synthese"):
        m += ["", texte("synthese")]
    for titre, constats in (("Points forts", diagnostic["forces"]), ("Points de vigilance", diagnostic["vigilances"])):
        if constats:
            m += ["", f"### {titre}", ""] + [f"- {c.titre}" for c in constats]
    if diagnostic["recommandations"]:
        m += ["", "### Actions recommandées, par priorité", ""]
        m += [f"{i}. {c.action} *({c.titre} ; à suivre : {c.suivi})*"
              for i, c in enumerate(diagnostic["recommandations"], 1)]

    effets = diagnostic["effets"]
    paragraphes = lambda theme: [x for c in diagnostic["constats"] if c.theme == theme for x in ("", c.texte)]
    if paragraphes("activite"):
        m += ["", "## Activité et rentabilité", *paragraphes("activite")]
        m += _tableau_effets("Ce qui a fait varier le résultat net", "Effet sur le résultat",
                             "Variation du résultat net", effets["resultat"])
    if paragraphes("structure"):
        m += ["", "## Structure financière et trésorerie", *paragraphes("structure")]
        m += _tableau_effets("Ce qui a fait varier le besoin en fonds de roulement", "Effet sur le besoin",
                             "Variation du besoin", effets["bfr"])
        m += _tableau_effets("Ce qui a fait varier la trésorerie", "Effet sur la trésorerie",
                             "Variation de la trésorerie", effets["tresorerie"])
    if comparaison or texte("secteur"):
        m += ["", "## Positionnement sectoriel"]
        if comparaison:
            m += ["", tableau_secteur(comparaison), "", "Repères fournis par l'utilisateur, non vérifiés par AFIA."]
        if texte("secteur"):
            m += ["", texte("secteur")]

    m += ["", "## Chiffres clés"]
    for titre, cles in (("Soldes intermédiaires de gestion", SOLDES), ("Équilibres financiers", EQUILIBRES),
                        ("Ratios", RATIOS)):
        t = tableau(indicateurs, cles)
        if t.count("\n") > 1:
            m += ["", f"### {titre}", "", t]

    reussis = sum(c["ok"] for c in controles)
    m += ["", "## Fiabilité des données", "", f"{reussis} contrôle(s) satisfait(s) sur {len(controles)}.", "",
          "| Contrôle | Résultat | Détail |", "|---|---|---|"]
    m += [f"| {c['controle'].replace('|', ' ')} | {'✅' if c['ok'] else '⚠️'} | {c['detail'].replace('|', ' ')} |"
          for c in controles]
    for note in etats.get("notes_de_lecture", []):
        m += ["", f"> {note}"]
    modele_classes = [l for l in etats.get("lignes_lues", []) if l.get("classe_par_modele")]
    if modele_classes:
        m += ["", "Libellés rattachés par le modèle (à vérifier) : "
              + " ; ".join(f"« {l['libelle']} » → {l['poste']}" for l in modele_classes) + "."]

    m += ["", "## Déroulé de l'analyse", ""]
    m += [f"- {ligne}" for ligne in plan]
    redaction = (f"Le modèle local {modele} n'a rédigé que le texte résumé ou le commentaire sectoriel."
                 if modele else "Aucun texte de ce rapport n'a été rédigé par un modèle.")
    m += ["", "Montants lus et calculés par le code ; causes, points forts, points de vigilance et actions établis par "
          f"des règles écrites. {redaction} Ce rapport est une aide à l'analyse, pas un avis d'expert-comptable.", ""]
    return "\n".join(m)
