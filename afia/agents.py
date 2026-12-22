"""Agents analystes : rédaction par le modèle, chiffres vérifiés par le code."""
from dataclasses import dataclass

from . import plan_comptable as pc
from .calcul import EQUILIBRES, LIBELLES, RATIOS, SOLDES, formater
from .verification import chiffres_non_verifies, valeurs_de

SYSTEME = """Tu es un analyste financier senior. Tu écris en français, dans un style clair et professionnel.
Règles absolues :
1. Tu ne cites que des chiffres présents dans le dossier, recopiés tels quels. Tu ne calcules rien et tu n'inventes rien.
2. Une donnée marquée n.d. ou absente n'existe pas : ne la commente pas et ne la suppose pas.
3. Tu interprètes (ce que cela signifie, pourquoi c'est un point fort ou faible) au lieu de réciter les tableaux.
   Quand le dossier indique « évolution favorable » ou « défavorable », respecte ce sens.
4. « N » désigne l'exercice analysé et « N-1 » le précédent : écris-les ainsi, n'écris jamais d'année.
5. Tu ne parles ni de toi ni de la consigne."""


@dataclass
class Agent:
    nom: str
    titre: str
    mission: str
    blocs: tuple          # parties du dossier que l'agent reçoit
    mots: int = 300


AGENTS = [
    Agent("activite", "Activité et rentabilité",
          "Analyse l'activité et la rentabilité : chiffre d'affaires, marges, poids des charges, résultat et évolution. "
          "Paragraphes continus, sans titres ni listes.", ("entreprise", "fiabilite", "soldes", "resultat")),
    Agent("structure", "Structure financière et trésorerie",
          "Analyse la structure financière : solidité des capitaux propres, endettement, fonds de roulement, besoin en "
          "fonds de roulement, trésorerie, liquidité et délais de paiement. Paragraphes continus, sans titres ni listes.",
          ("entreprise", "fiabilite", "equilibres", "ratios", "bilan")),
    Agent("secteur", "Positionnement sectoriel",
          "Commente la comparaison entre l'entreprise et les repères de son secteur. Reprends exactement le sens "
          "indiqué (au-dessus, en dessous, proche) et n'ajoute aucun repère absent de la liste. Dis en une phrase que "
          "les repères viennent d'une source externe non vérifiée. Paragraphes continus, sans titres ni listes.",
          ("entreprise", "secteur"), 220),
    Agent("synthese", "Diagnostic et recommandations",
          "À partir des analyses précédentes, écris deux parties titrées « ### Diagnostic » (forces, faiblesses, points "
          "d'alerte, avis global) et « ### Recommandations » (3 à 5 actions classées par priorité, chacune avec l'indicateur "
          "à suivre). Ne fixe pas d'objectif chiffré qui ne figure pas dans le dossier.",
          ("entreprise", "fiabilite", "soldes", "ratios", "analyses"), 450),
]


def _montant(v):
    return formater(v, "€")


def _variation(n, n1) -> str:
    """Écrite dans le dossier pour que le modèle n'ait jamais à la calculer."""
    if n is None or n1 in (None, 0):
        return ""
    return f" ; variation {(n - n1) / abs(n1) * 100:+.1f} %".replace(".", ",")


# Le code dit dans quel sens une évolution est bonne : un petit modèle se trompe souvent là-dessus.
HAUSSE_FAVORABLE = {"chiffre_affaires", "marge_commerciale", "production_exercice", "valeur_ajoutee", "ebe",
                    "resultat_exploitation", "resultat_financier", "rcai", "resultat_net", "caf", "capitaux_propres",
                    "fonds_de_roulement", "tresorerie_nette", "marge_nette_pct", "taux_marge_commerciale_pct",
                    "taux_valeur_ajoutee_pct", "taux_marge_ebe_pct", "rentabilite_financiere_pct",
                    "rentabilite_economique_pct", "rentabilite_actif_pct", "autonomie_financiere_pct",
                    "liquidite_generale", "liquidite_reduite", "liquidite_immediate", "rotation_actif"}
BAISSE_FAVORABLE = {"dettes_financieres", "besoin_en_fonds_de_roulement", "endettement", "gearing",
                    "dettes_financieres_sur_capitaux_propres", "capacite_remboursement_annees", "delai_clients_jours",
                    "charges_personnel_sur_va_pct"}


def _sens(k, n, n1) -> str:
    if n is None or n1 is None or n == n1 or k not in HAUSSE_FAVORABLE | BAISSE_FAVORABLE:
        return ""
    return " (évolution favorable)" if (n > n1) == (k in HAUSSE_FAVORABLE) else " (évolution défavorable)"


def _indicateurs(ind, cles):
    lignes = []
    for k in cles:
        nom, unite = LIBELLES[k]
        n, n1 = ind["n"].get(k), ind["n_1"].get(k)
        if n is None and n1 is None:
            continue
        lignes.append(f"{nom} : N = {formater(n, unite)} ; N-1 = {formater(n1, unite)}{_variation(n, n1)}{_sens(k, n, n1)}")
    return "\n".join(lignes)


def _postes(etats, sections):
    return "\n".join(f"{p['nom']} : N = {_montant(p['valeur_n'])} ; N-1 = {_montant(p['valeur_n_1'])}"
                     f"{_variation(p['valeur_n'], p['valeur_n_1'])}"
                     for s in sections for p in etats[s] if p["valeur_n"] or p["valeur_n_1"])


def construire_blocs(entreprise, etats, controles, indicateurs, secteur_texte="") -> dict:
    ecarts = [f"- {c['controle']} : {c['detail']}" for c in controles if not c["ok"]]
    fiabilite = ("Tous les contrôles de cohérence sont satisfaits." if not ecarts else
                 "ATTENTION, incohérences dans les documents (à signaler au lecteur) :\n" + "\n".join(ecarts))
    if etats.get("notes_de_lecture"):
        fiabilite += "\n" + "\n".join(etats["notes_de_lecture"])
    return {
        "entreprise": "\n".join(f"{k} : {v}" for k, v in entreprise.items() if v),
        "fiabilite": fiabilite,
        "soldes": _indicateurs(indicateurs, SOLDES),
        "equilibres": _indicateurs(indicateurs, EQUILIBRES),
        "ratios": _indicateurs(indicateurs, RATIOS),
        "resultat": _postes(etats, (pc.PRODUITS, pc.CHARGES)),
        "bilan": _postes(etats, (pc.ACTIF, pc.PASSIF)),
        "secteur": secteur_texte[:9000],
        "analyses": "",
    }


def applicable(agent, blocs) -> bool:
    """Un agent n'est lancé que s'il a de la matière."""
    if agent.nom == "activite":
        return bool(blocs["soldes"])
    if agent.nom == "structure":
        return bool(blocs["equilibres"])
    if agent.nom == "secteur":
        return bool(blocs["secteur"])
    return True


def dossier(agent, blocs) -> str:
    return "\n\n".join(f"### {b.upper()}\n{blocs[b]}" for b in agent.blocs if blocs.get(b))


def differences(indicateurs) -> set:
    """Les écarts N − N-1 sont des chiffres légitimes même s'ils ne sont pas écrits dans le dossier."""
    out = set()
    for k, n in indicateurs["n"].items():
        n1 = indicateurs["n_1"].get(k)
        if n is not None and n1 is not None:
            unite = LIBELLES[k][1]
            out.add(("eur" if unite == "€" else "pct" if unite == "%" else "nu", abs(round(n - n1, 2))))
    return out


def rediger(agent, blocs, llm, connues, *, essais=2, journal=lambda *a, **k: None) -> dict:
    """Rédige, vérifie les chiffres, et fait corriger une fois si nécessaire."""
    contenu = dossier(agent, blocs)
    connues = set(connues) | valeurs_de(contenu)
    consigne = f"Dossier :\n\n{contenu}\n\nMission : {agent.mission}\nLongueur : environ {agent.mots} mots."
    meilleur = None
    for essai in range(1, essais + 1):
        texte = llm.generer(consigne, systeme=SYSTEME, modele=llm.config.analyste,
                            temperature=0.3 if essai == 1 else 0.1, num_predict=agent.mots * 3)
        suspects = chiffres_non_verifies(texte, connues)
        journal(agent.nom, essai=essai, chiffres_non_verifies=suspects)
        if meilleur is None or len(suspects) < len(meilleur["non_verifies"]):
            meilleur = {"texte": texte, "non_verifies": suspects, "essais": essai}
        if not suspects:
            break
        consigne += ("\n\nTa version précédente citait des chiffres absents du dossier : " + ", ".join(suspects)
                     + ". Réécris l'analyse sans ces chiffres.")
    meilleur["essais"] = essai
    return meilleur
