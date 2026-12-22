"""Agents rédacteurs : la synthèse en quelques phrases et le commentaire sectoriel.

Les causes et les explications chiffrées sont écrites par le code (diagnostic.py).
Le texte du modèle est contrôlé : un chiffre absent de ce qu'on lui a donné, un
sens retourné, une cause, une comparaison ou un conseil ajoutés entraînent une
réécriture ; au second échec, il est abandonné.
"""
import re
from dataclasses import dataclass

from .verification import chiffres_non_verifies, valeurs_de

SYSTEME = """Tu es un analyste financier. Tu écris en français, dans un style clair et professionnel.
On te donne des constats déjà établis. Ton seul travail est de les mettre en phrases.
Règles absolues :
1. N'ajoute aucune cause, aucune explication, aucune comparaison, aucun conseil ni jugement absent des constats.
2. Recopie les chiffres tels quels. Ne calcule rien.
3. « N » désigne l'exercice analysé et « N-1 » le précédent : n'écris jamais d'année.
4. Garde le sens de chaque cause : une hausse reste une hausse, ce qui pénalise reste ce qui pénalise.
5. Paragraphes continus, sans titres ni listes. Tu ne parles ni de toi ni de la consigne."""


@dataclass
class Agent:
    nom: str
    titre: str
    mission: str
    mots: int


AGENTS = [
    Agent("synthese", "Synthèse", "Résume la situation de l'entreprise en un seul court paragraphe : l'avis, puis les "
          "points forts, puis les points de vigilance. N'explique rien : n'écris ni pourquoi ni grâce à quoi.", 110),
    Agent("secteur", "Positionnement sectoriel",
          "Commente la comparaison entre l'entreprise et les repères de son secteur, en reprenant exactement le sens "
          "indiqué (au-dessus, en dessous, proche). Dis en une phrase que les repères viennent d'une source externe "
          "non vérifiée.", 180),
]

# Termes qui trahissent un ajout du modèle quand les constats ne les contiennent pas.
INTERDITS = {
    "comparaison sans données": r"\b(secteur|sectorielle?s?|industrie\w*|moyenne|concurren\w+|march[ée]s?)\b",
    "conseil ajouté": r"\b(recommand\w+|il faudrait|il faut|il convient|devr(ait|aient)|nous conseillons)\b",
    "supposition": r"\b(probablement|sans doute|peut[- ]être|pourrait|pourraient|suggère\w*)\b",
    "cause ajoutée": r"\b(en raison|grâce|d(?:û|ue|us|ues) à|à cause|permet\w*|contribu\w+|expliqu\w+|entraîn\w+)",
}


def construire_matiere(entreprise, diagnostic, secteur_texte="") -> dict:
    """Ce que chaque agent a le droit de dire. Une matière vide : l'agent n'est pas lancé."""
    # Sans les causes : un résumé n'a rien à expliquer, et le modèle n'a rien à retourner.
    liste = lambda constats: "\n".join(f"- {c.titre.split(', porté par')[0]}" for c in constats[:4]) or "- aucun"
    synthese = ""
    if diagnostic["constats"]:
        synthese = (f"Entreprise : {entreprise.get('Nom') or 'non nommée'}\nAvis : {diagnostic['avis']}\n"
                    f"Points forts :\n{liste(diagnostic['forces'])}\n"
                    f"Points de vigilance :\n{liste(diagnostic['vigilances'])}")
    return {"synthese": synthese, "secteur": secteur_texte[:6000]}


# Grandeurs dont le modèle ne doit pas retourner le sens.
GRANDEURS = ("chiffre d'affaires", "marge commerciale", "production", "matières consommées", "achats",
             "charges de personnel", "impôts", "subventions", "dotations", "stocks", "créances clients", "autres créances",
             "dettes fournisseurs", "dettes fiscales", "autres dettes", "dettes financières", "capitaux propres",
             "provisions", "immobilisations", "besoin en fonds de roulement", "trésorerie", "résultat net")
MONTE = r"(?:hausse|augmentation|progression|croissance|accroissement|augmenté|progressé|grimpé)"
DESCEND = r"(?:baisse|diminution|réduction|recul|repli|diminué|baissé|reculé)"


def _sens(texte: str, grandeur: str) -> set:
    """Les sens (+1, -1) donnés à une grandeur : « hausse des stocks », « les stocks ont baissé »."""
    trouves = set()
    for mot, signe in ((MONTE, 1), (DESCEND, -1)):
        avant = rf"\b{mot}\s+(?:de\s+la\s+|de\s+l['’]|des\s+|du\s+|de\s+)(?:autres\s+)?{grandeur}"
        apres = rf"\b{grandeur}\s+(?:a|ont|est\s+en|sont\s+en|en)\s+{mot}"
        if re.search(avant, texte, re.IGNORECASE) or re.search(apres, texte, re.IGNORECASE):
            trouves.add(signe)
    return trouves


def _passages(matiere: str, grandeur: str) -> set:
    """Sens d'une grandeur dite « passe de A à B » dans les constats."""
    nombre = r"(-?[\d\s\u00a0\u202f]+)"
    m = re.search(rf"{grandeur}\s+passe de {nombre}€\s+à\s+{nombre}€", matiere, re.IGNORECASE)
    if not m:
        return set()
    a, b = (float(re.sub(r"[^\d-]", "", g)) for g in m.groups())
    return {1} if b > a else {-1} if b < a else set()


def _variations(texte: str) -> set:
    """Les « baisse de 6 500 € » et « hausse de 10,5 % » : (sens, valeur). Un niveau dit comme un écart est faux."""
    monte, descend = rf"(?:{MONTE}|amélior\w+)", rf"(?:{DESCEND}|dégrad\w+)"
    motif = rf"\b({monte}|{descend})\s+de\s+(\d[\d\s\u00a0\u202f]*(?:,\d+)?)\s*(€|%)"
    return {(1 if re.fullmatch(monte, mot, re.IGNORECASE) else -1, re.sub(r"\s", "", valeur) + unite)
            for mot, valeur, unite in re.findall(motif, texte, re.IGNORECASE)}


def defauts(texte: str, matiere: str) -> list:
    """Ce qui, dans le texte du modèle, ne vient pas de la matière fournie."""
    trouves = [f"chiffre absent : {c}" for c in chiffres_non_verifies(texte, valeurs_de(matiere))]
    for nom, motif in INTERDITS.items():
        for m in re.finditer(motif, texte, re.IGNORECASE):
            if not re.search(re.escape(m.group()), matiere, re.IGNORECASE):
                trouves.append(f"{nom} : « {m.group()} »")
                break
    for grandeur in GRANDEURS:
        attendu = _sens(matiere, grandeur) | _passages(matiere, grandeur)
        inverses = _sens(texte, grandeur) - attendu
        if attendu and inverses:
            trouves.append(f"sens inversé sur « {grandeur} »")
    trouves += [f"variation absente : {valeur}" for _, valeur in sorted(_variations(texte) - _variations(matiere))]
    if not texte.strip():
        trouves.append("texte vide")
    return trouves


def rediger(agent, matiere: str, llm, *, essais=2, journal=lambda *a, **k: None) -> dict:
    consigne = f"Constats :\n{matiere}\n\nMission : {agent.mission}\nLongueur : {agent.mots} mots au maximum."
    for essai in range(1, essais + 1):
        texte = llm.generer(consigne, systeme=SYSTEME, modele=llm.config.analyste,
                            temperature=0.2 if essai == 1 else 0.0, num_predict=agent.mots * 3)
        texte = re.sub(r"(?m)^\s*(#{1,4}\s.*|[-*]\s+)", "", texte).replace("**", "").strip()
        rejets = defauts(texte, matiere)
        journal(agent.nom, essai=essai, rejets=rejets)
        if not rejets:
            return {"texte": texte, "essais": essai, "secours": False, "rejets": []}
        consigne += ("\n\nTa version précédente a été refusée (" + " ; ".join(rejets)
                     + "). Réécris en te limitant strictement aux constats.")
    return {"texte": "", "essais": essais, "secours": True, "rejets": rejets}
