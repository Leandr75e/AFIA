"""Lecture d'un bilan et d'un compte de résultat en PDF.

Principe : les montants sont lus par le code, à partir de la position des mots
sur la page. Le modèle de langage n'intervient que pour classer un libellé que
le référentiel ne reconnaît pas, et il ne voit jamais les montants.
"""
import json
import re
from dataclasses import dataclass, field
from typing import Optional

import fitz  # PyMuPDF

from . import liasse
from . import plan_comptable as pc
from .ocr import page_scannee

NOMBRE = re.compile(r"^\(?[-−]?(\d{1,3}(?:[\s  .]\d{3})+|\d+)(?:,\d+)?\)?\s?€?$")
COLLE = re.compile(r"^(.*?[^\d\s][.:])(\d[\d\s]*)$")  # ex. « incorp.5000 »
ENTETES = (
    ("brut", re.compile(r"^brut$")),
    ("amort", re.compile(r"^amort")),
    ("n1", re.compile(r"n ?1\b|precedent")),
    ("n", re.compile(r"^(net( n)?|n|exercice n( \d{4})?|montant n)$")),
)


@dataclass
class Cellule:
    texte: str
    x0: float
    x1: float
    y: float = 0.0

    @property
    def centre(self):
        return (self.x0 + self.x1) / 2


@dataclass
class Ligne:
    libelle: str
    valeurs: list = field(default_factory=list)  # [(montant, Cellule)]
    x: float = 0.0
    page: int = 0


def lire_montant(texte: str) -> Optional[float]:
    t = texte.strip().replace("€", "").strip()
    if not NOMBRE.match(t):
        return None
    negatif = t.startswith("(") or t.startswith(("-", "−"))
    t = re.sub(r"[()\s  −-]", "", t)
    if "," in t:
        t = t.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(\.\d{3})+", t):
        t = t.replace(".", "")
    v = float(t)
    return -v if negatif else v


def _rangees(page):
    """Regroupe les mots en rangées visuelles."""
    mots = sorted(page.get_text("words"), key=lambda w: ((w[1] + w[3]) / 2, w[0]))
    rangees, courant, y = [], [], None
    for w in mots:
        milieu, hauteur = (w[1] + w[3]) / 2, w[3] - w[1]
        if y is None or abs(milieu - y) <= hauteur * 0.45:
            courant.append(w)
            y = milieu if y is None else y
        else:
            rangees.append(sorted(courant, key=lambda m: m[0]))
            courant, y = [w], milieu
    if courant:
        rangees.append(sorted(courant, key=lambda m: m[0]))
    return rangees


_RENVOI = re.compile(r"\([1-9]\)")


def _cellules(rangee):
    """Fusionne les mots d'une rangée en cellules (libellés et montants)."""
    # « Capital [dont versé 400 000] » : ce qui est entre crochets appartient au libellé.
    groupes, ouvert = [], False
    for w in rangee:
        if ouvert:
            g = groupes[-1]
            groupes[-1] = (g[0], g[1], w[2], g[3], f"{g[4]} {w[4]}")
        else:
            groupes.append(tuple(w[:5]))
        texte = groupes[-1][4]
        ouvert = texte.count("[") > texte.count("]")
    rangee = groupes
    morceaux = []
    for x0, y0, x1, y1, texte, *_ in rangee:
        if "|" in texte:  # séparateur de colonnes écrit en toutes lettres : ne rien fusionner à travers
            morceaux.append(None)
            texte = texte.strip("|")
            if not texte:
                continue
        m = COLLE.match(texte)
        if _RENVOI.fullmatch(texte):  # « (2) » après un libellé : un renvoi de bas de page, pas -2 €
            continue
        if m and lire_montant(m.group(2)) is not None:
            coupe = x0 + (x1 - x0) * len(m.group(1)) / len(texte)
            morceaux.append((x0, coupe, m.group(1), y1 - y0))
            morceaux.append((coupe + 0.01, x1, m.group(2), 0))  # hauteur 0 : ne pas refusionner
        else:
            morceaux.append((x0, x1, texte, y1 - y0))
    cellules = []
    coupure = False
    for morceau in morceaux:
        if morceau is None:
            coupure = True
            continue
        x0, x1, texte, h = morceau
        if coupure:
            h, coupure = 0, False
        if cellules and h:
            prec = cellules[-1]
            ecart = x0 - prec.x1
            chiffre = bool(re.fullmatch(r"[\d,().€−-]+", texte))
            prec_chiffre = lire_montant(prec.texte) is not None
            if ecart < h * 0.55 and ((chiffre and prec_chiffre and re.fullmatch(r"\d{3}(,\d+)?\)?", texte))
                                     or (not chiffre and not prec_chiffre)):
                cellules[-1] = Cellule(f"{prec.texte} {texte}", prec.x0, x1)
                continue
            # une année dans un titre (« Compte de résultat 2024 ») n'est pas un montant
            if ecart < h * 0.6 and not prec_chiffre and re.fullmatch(r"\(?(19|20)\d\d\)?", texte):
                cellules[-1] = Cellule(f"{prec.texte} {texte}", prec.x0, x1)
                continue
            # un chiffre qui suit un mot dans la même phrase (ex. « Emprunts à 2 ans »)
            if ecart < h * 0.35 and not prec_chiffre and chiffre and len(texte) < 3:
                cellules[-1] = Cellule(f"{prec.texte} {texte}", prec.x0, x1)
                continue
        cellules.append(Cellule(texte, x0, x1))
    return cellules


def _role_entete(texte: str) -> Optional[str]:
    n = pc.normaliser(re.sub(r"\(.*?\)", "", texte))
    for role, motif in ENTETES:
        if motif.search(n):
            return role
    return None


def _colonne(cellule: Cellule, entetes):
    def distance(e):
        c = e[1]
        return min(abs(cellule.x0 - c.x0), abs(cellule.x1 - c.x1), abs(cellule.centre - c.centre))
    role, c = min(entetes, key=distance)
    return role if distance((role, c)) < 60 else None


def _lignes_a_barres(texte: str, num: int):
    """Tableau écrit avec des « | » dans le texte : libellé | N | N-1, lignes parfois recollées."""
    montant = re.compile(r"^\(?-?(?:\d{1,3}(?:\s\d{3})+|\d+)(?:,\d+)?\)?(?=\s|$)")
    sortie, courante = [], None
    for segment in texte.replace("\n", " ").split("|"):
        reste = segment.strip()
        m = montant.match(reste)
        if m:
            if courante:
                courante.valeurs.append((lire_montant(m.group()), None))
            reste = reste[m.end():].strip()
        if reste:
            if courante:
                sortie.append(("ligne", courante, num))
            courante = Ligne(reste, [], 0.0, num)
    if courante:
        sortie.append(("ligne", courante, num))
    return sortie


def _documents(chemins) -> list:
    if isinstance(chemins, (str, bytes)) or not hasattr(chemins, "__iter__"):
        chemins = [chemins]
    return [list(fitz.open(chemin)) for chemin in chemins]


def ouvrir(chemins) -> list:
    """Les pages de tous les documents, dans l'ordre."""
    return [page for pages in _documents(chemins) for page in pages]


def _mots(page) -> list:
    """Un mot par cellule, avec sa hauteur sur la page : pour la lecture par codes."""
    return [[Cellule(w[4], w[0], w[2], (w[1] + w[3]) / 2) for w in r] for r in _rangees(page)]


def _montants_de_zone(cellules) -> list:
    """Les montants d'une case, « 12 000 » écrit en deux mots compris."""
    mots = [(c.x0, c.y - 5, c.x1, c.y + 5, c.texte) for c in sorted(cellules, key=lambda c: c.x0)]
    return [(v, c.centre) for c in _cellules(mots) if (v := lire_montant(c.texte)) is not None]


def _page_de_liasse(rangees, texte=None):
    """(lignes, totaux) si la page est une page de liasse 2050-2053, sinon None."""
    if texte is None:
        codes = liasse.codes_de_page(rangees)
    else:  # transcription OCR : chaque rangée commence par son code
        codes = [r[0] for r in rangees]
    if not codes:
        return None
    cellules = [c for r in rangees for c in r]
    return liasse.lignes_et_totaux(liasse.lire(cellules, codes, _montants_de_zone))


def _lignes_de_page(cellules_par_rangee, num, sortie):
    for cellules in cellules_par_rangee:
        roles = [(r, c) for c in cellules if (r := _role_entete(c.texte))]
        if len(roles) >= 2 and all(lire_montant(c.texte) is None for c in cellules):
            # « Net 2024 | Net 2023 », les dates sur la rangée du dessous : la seconde colonne est N-1.
            nets = [i for i, (r, _) in enumerate(roles) if r == "n"]
            if len(nets) == 2 and not any(r == "n1" for r, _ in roles):
                roles[nets[1]] = ("n1", roles[nets[1]][1])
            sortie.append(("entetes", roles, num))
            for c in cellules:
                if not _role_entete(c.texte):
                    sortie.append(("titre", c.texte, num))
            continue
        courante = None
        for c in cellules:
            v = lire_montant(c.texte)
            if v is None:
                if courante:
                    sortie.append(("ligne", courante, num))
                courante = Ligne(c.texte, [], c.x0, num)
            elif courante:
                courante.valeurs.append((v, c))
            elif sortie and sortie[-1][0] == "ligne" and not sortie[-1][1].valeurs:
                # libellé sur deux lignes : les montants, centrés, forment leur propre rangée
                courante = sortie.pop()[1]
                courante.valeurs.append((v, c))
        if courante:
            sortie.append(("ligne", courante, num))


_TITRE_ETAT = re.compile(r"(bilan (actif|passif)|compte de resultat)( suite)?( \d \d)?")


def _pages_d_etats(pages):
    """Les pages titrées « Bilan actif », « Bilan passif » et « Compte de résultat » d'un long document.

    Un rapport complet répète les mêmes montants dans ses synthèses, ses tableaux
    analytiques et ses annexes : les lire tous les additionnerait. None si les trois
    états ne sont pas tous titrés, ou si le document contient une liasse fiscale.
    """
    retenues, trouves = set(), set()
    for i, page in enumerate(pages):
        if liasse.codes_de_page(_mots(page)):
            return None
        if len(re.findall(r"\d{3}", page.get_text())) < 8:  # un sommaire, pas un état chiffré
            continue
        for rangee in _rangees(page):
            titre = pc.normaliser(" ".join(w[4] for w in rangee)).replace("(", "").replace(")", "")
            m = _TITRE_ETAT.fullmatch(titre)
            if m:
                retenues.add(i)
                trouves.add(m.group(2) or "resultat")
    return retenues if trouves == {"actif", "passif", "resultat"} else None


def lire_lignes(chemins, ocr=None, pages_ocr=None, pages_etats=None):
    """Retourne les lignes (libellé + montants) dans l'ordre de lecture, avec leurs titres de section.

    ocr : agent OCR, utilisé pour les pages qu'il juge nécessaires ; leurs numéros
    sont ajoutés à pages_ocr. Dans un document qui contient une liasse fiscale,
    seules les pages 2050 à 2053 sont lues (les annexes répètent les mêmes montants).
    """
    sortie, num = [], -1
    for pages in _documents(chemins):
        texte_libre, formulaire = [], []
        retenues = _pages_d_etats(pages)
        for i, page in enumerate(pages):
            num += 1
            if retenues is not None:
                if i not in retenues:
                    continue
                if pages_etats is not None:
                    pages_etats.append(num + 1)
            if ocr and ocr.necessaire(page):
                lu = ocr.lire(page, num)
                if pages_ocr is not None:
                    pages_ocr.append(num + 1)
                if isinstance(lu, str) and liasse.est_un_texte_de_liasse(lu):
                    cases = [[Cellule(*c) for c in r] for r in liasse.rangees_du_texte(lu)]
                    formulaire.append(("liasse", _page_de_liasse(cases, texte=lu), num))
                    continue
                if isinstance(lu, str):
                    texte_libre += _lignes_a_barres(lu, num)
                    continue
                # mêmes traitements que pour le texte : la colonne du tableau tient lieu de position
                rangees = [[Cellule(t, col * 100.0, (col + larg - 1) * 100.0 + 90, i * 100.0) for t, col, larg in r]
                           for i, r in enumerate(lu)]
                pour_codes = rangees
            else:
                texte = page.get_text()
                if texte.count("|") >= 15:
                    texte_libre += _lignes_a_barres(texte, num)
                    continue
                rangees = [_cellules(r) for r in _rangees(page)]
                pour_codes = _mots(page)
            lu_liasse = _page_de_liasse(pour_codes)
            if lu_liasse is None:
                _lignes_de_page(rangees, num, texte_libre)
            else:
                formulaire.append(("liasse", lu_liasse, num))
        sortie += formulaire or texte_libre
    return sortie


def _section_depuis_titre(titre: str, section: Optional[str], zone: Optional[str]):
    n = pc.normaliser(titre)
    if re.match(r"^actif\b", n):
        return pc.ACTIF, "bilan"
    if re.match(r"^(passif|capitaux propres)\b", n) and "total" not in n:
        return pc.PASSIF, "bilan"
    if re.match(r"^compte de resultat", n):
        return pc.PRODUITS, "resultat"
    if zone == "resultat":
        if re.match(r"^(chiffre d affaires et )?produits\b", n) and "constates" not in n:
            return pc.PRODUITS, zone
        if re.match(r"^charges\b", n) and "constatees" not in n and "sociales" not in n:
            return pc.CHARGES, zone
    return section, zone


def _affecter(ligne: Ligne, entetes, section):
    """Répartit les montants d'une ligne entre brut, amortissements, N et N-1."""
    montants = [v for v, _ in ligne.valeurs]
    r = {}
    if entetes and all(c is not None for _, c in ligne.valeurs):
        for v, c in ligne.valeurs:
            role = _colonne(c, entetes)
            if role and role not in r:
                r[role] = v
    if len(r) != len(montants):  # en-têtes absents ou ambigus : règle par nombre de colonnes
        cles = {1: ["n"], 2: ["n", "n1"], 3: ["brut", "amort", "n"], 4: ["brut", "amort", "n", "n1"]}
        r = dict(zip(cles.get(len(montants), ["brut", "amort", "n", "n1"]), montants))
    if "n" not in r and "brut" in r:
        r["n"] = r["brut"] - r.get("amort", 0)
    return r


def extraire(chemins, classer=None, ocr=None) -> dict:
    """Construit les états financiers standardisés.

    classer(libelles_par_section) -> {(section, libellé): poste | None} : appelé pour
    les seuls libellés inconnus du référentiel.
    """
    section, zone, rubrique = None, None, ""
    entetes_page, derniers = {}, []
    lignes, totaux = [], []
    pages_ocr, pages_etats = [], []
    for nature, contenu, page in lire_lignes(chemins, ocr, pages_ocr, pages_etats):
        if nature == "liasse":
            lignes += contenu[0]
            totaux += contenu[1]
            continue
        if nature == "entetes":
            entetes_page[page] = contenu
            derniers = contenu
            for _, c in contenu:
                section, zone = _section_depuis_titre(c.texte, section, zone)
            continue
        if nature == "titre":
            section, zone = _section_depuis_titre(contenu, section, zone)
            continue
        ligne = contenu
        nouvelle, nouvelle_zone = _section_depuis_titre(ligne.libelle, section, zone)
        if not ligne.valeurs:
            if not ligne.libelle[:1].islower():  # sinon : suite d'un libellé, pas un titre
                section, zone, rubrique = nouvelle, nouvelle_zone, ligne.libelle
            continue
        section, zone = nouvelle, nouvelle_zone
        entetes = entetes_page.get(page, derniers)
        # deux tableaux côte à côte : ne garder que les en-têtes situés entre ce libellé et le suivant
        dernier = ligne.valeurs[-1][1]
        proches = [e for e in entetes if e[1].x0 > ligne.x and e[1].x0 < dernier.x1 + 40] if dernier else []
        valeurs = _affecter(ligne, proches, section)
        section_ligne = _section_ligne(ligne.libelle, section, zone, rubrique)
        if section_ligne is None:
            continue
        nom = pc.normaliser(ligne.libelle)
        if nom.startswith("dont "):  # « Dont à plus d'un an » : détail d'un montant déjà compté
            continue
        if pc.TOTAUX.search(nom) or (zone == "resultat" and nom.startswith("resultat")):
            totaux.append({"libelle": ligne.libelle, "section": section_ligne, **valeurs})
            continue
        lignes.append({"montants": [v for v, _ in ligne.valeurs],
                       "libelle": ligne.libelle, "section": section_ligne, "rubrique": rubrique,
                       "poste": pc.reconnaitre(ligne.libelle, section_ligne, rubrique), **valeurs})

    inconnus = [l for l in lignes if not l["poste"] and abs(l.get("n", 0)) + abs(l.get("n1", 0)) > 0
                and not re.match(r"^chiffre d ?affaires", pc.normaliser(l["libelle"]))]
    if inconnus and classer:
        choix = classer([(l["section"], l["libelle"]) for l in inconnus])
        for l in inconnus:
            p = choix.get((l["section"], l["libelle"]))
            if p in pc.postes(l["section"]):
                l["poste"], l["classe_par_modele"] = p, True
    notes = _arbitrer_colonnes_actif(lignes, totaux)
    if any(l["libelle"].endswith(")") and l.get("montants") == [] for l in lignes):
        notes.append("Liasse fiscale reconnue : montants lus case par case grâce aux codes du formulaire "
                     "(pages 2050 à 2053 ; les annexes ne sont pas lues).")
    if pages_etats:
        notes.append(f"Seules les pages titrées bilan et compte de résultat ont été lues : "
                     f"{', '.join(map(str, pages_etats))}.")
    etats = assembler(lignes, totaux)
    etats["pages_ocr"] = pages_ocr
    if pages_ocr:
        notes.append(f"Page(s) {', '.join(map(str, pages_ocr))} lue(s) par OCR : montants transcrits par un "
                     "modèle, à comparer avec l'original.")
    ignorees = [str(i + 1) for i, p in enumerate(ouvrir(chemins)) if page_scannee(p) and i + 1 not in pages_ocr]
    if ignorees:
        notes.append(f"Page(s) {', '.join(ignorees)} sans texte et non lue(s) : OCR désactivé ou indisponible.")
    etats["notes_de_lecture"] = notes
    return etats


def _arbitrer_colonnes_actif(lignes, totaux):
    """Actif à deux colonnes : (N, N-1) ou (brut, amortissements) ? L'équilibre du bilan tranche."""
    actif = [l for l in lignes if l["section"] == pc.ACTIF and l["poste"]]
    a_deux = [l for l in actif if len(l["montants"]) == 2]
    if len(a_deux) <= len(actif) / 2:
        return []
    cibles = [sum(l.get("n", 0) for l in lignes if l["section"] == pc.PASSIF and l["poste"])]
    cibles += [t["n"] for t in totaux if t.get("n") and t["section"] == pc.PASSIF
               and re.search(r"total( general)?( du)? passif|total general", pc.normaliser(t["libelle"]))]
    cibles = [c for c in cibles if c]
    actuel = sum(l.get("n", 0) for l in actif)
    autre = sum(l["montants"][0] - l["montants"][1] if len(l["montants"]) == 2 else l.get("n", 0) for l in actif)
    proche = lambda x: any(abs(x - c) <= max(1.0, abs(c) * 0.001) for c in cibles)
    if proche(actuel) or not proche(autre):
        return []
    for l in a_deux:
        brut, amort = l["montants"]
        l.update(brut=brut, amort=amort, n=brut - amort)
        l.pop("n1", None)
    return ["Actif à deux colonnes lu comme brut / amortissements (et non N / N-1) : "
            "seule cette lecture équilibre le bilan. L'actif N-1 n'est donc pas disponible."]


def _section_ligne(libelle, section, zone, rubrique):
    """Dans des tableaux côte à côte ou un compte de résultat sans titres, déduit la section du libellé."""
    candidats = [pc.ACTIF, pc.PASSIF] if zone == "bilan" else [pc.PRODUITS, pc.CHARGES] if zone == "resultat" else list(pc.SECTIONS)
    if section in candidats and pc.reconnaitre(libelle, section, rubrique):
        return section
    for s in candidats:
        if pc.reconnaitre(libelle, s, rubrique):
            return s
    if zone is None:  # titre absent : libellé reconnu dans n'importe quelle section
        for s in pc.SECTIONS:
            if pc.reconnaitre(libelle, s, rubrique):
                return s
    return section


def assembler(lignes, totaux) -> dict:
    etats = {s: {p: {"nom": p, "valeur_n": 0.0, "valeur_n_1": 0.0} for p in pc.postes(s)} for s in pc.SECTIONS}
    for p in etats[pc.ACTIF].values():
        p.update(valeur_brut_n=0.0, amortissement_n=0.0)

    # « Chiffre d'affaires » global : utilisé seulement si le détail des ventes est absent.
    detail = any(l["poste"] in ("Ventes de marchandises", "Production vendue (biens)", "Production vendue (services)")
                 for l in lignes)
    # « Variation de stock » sans précision : marchandises si l'entreprise n'achète pas de matières.
    matieres = any(l["poste"] == "Achats de matières premières" for l in lignes)
    for l in lignes:
        if l["poste"] == "Variations de stocks (matières)" and not matieres \
                and "matieres" not in pc.normaliser(l["libelle"]):
            l["poste"] = "Variations de stocks (marchandises)"
    non_classes = []
    for l in lignes:
        if not l["poste"] and re.match(r"^chiffre d ?affaires", pc.normaliser(l["libelle"])) and not detail:
            l["section"], l["poste"] = pc.PRODUITS, "Ventes de marchandises"
        if not l["poste"]:
            if abs(l.get("n", 0)) + abs(l.get("n1", 0)) > 0:
                non_classes.append(l)
            continue
        cible = etats[l["section"]][l["poste"]]
        cible["valeur_n"] += l.get("n", 0.0)
        cible["valeur_n_1"] += l.get("n1", 0.0)
        if l["section"] == pc.ACTIF:
            cible["valeur_brut_n"] += l.get("brut", l.get("n", 0.0))
            cible["amortissement_n"] += l.get("amort", 0.0)

    resultat = {s: list(etats[s].values()) for s in pc.SECTIONS}
    resultat["lignes_lues"] = lignes
    resultat["non_classes"] = non_classes
    resultat["totaux_du_document"] = totaux
    return resultat


def classeur_llm(llm):
    """Fabrique la fonction de classement des libellés inconnus (le modèle ne voit que les libellés).

    Un appel par libellé, réponse réduite à un numéro : un petit modèle se trompe
    beaucoup moins qu'avec une liste à traiter d'un coup.
    """
    def classer(couples):
        choix = {}
        for section, libelle in dict.fromkeys(couples):
            postes = pc.postes(section)
            prompt = (
                f"Tu es expert-comptable (plan comptable général français). Dans la partie « {NOMS_SECTIONS[section]} », "
                f"à quel poste appartient la ligne « {libelle} » ?\n\n"
                + "\n".join(f"{i}. {p}{AIDES.get(p, '')}" for i, p in enumerate(postes, 1))
                + "\n0. Aucun : c'est un total, un titre ou une ligne sans rapport.\n\n"
                'Réponds en JSON : {"numero": <numéro du poste>}'
            )
            try:
                numero = int(json.loads(llm.generer(prompt, format_json=True, temperature=0.0, num_predict=30))["numero"])
            except (ValueError, KeyError, TypeError):
                continue
            if 1 <= numero <= len(postes):
                choix[(section, libelle)] = postes[numero - 1]
        return choix
    return classer


NOMS_SECTIONS = {pc.ACTIF: "actif du bilan", pc.PASSIF: "passif du bilan",
                 pc.CHARGES: "charges du compte de résultat", pc.PRODUITS: "produits du compte de résultat"}
AIDES = {
    "Autres achats et charges externes": " (loyers, énergie, assurances, honoraires, entretien, transport, publicité…)",
    "Impôts, taxes et versements assimilés": " (CFE, taxe foncière… hors impôt sur les bénéfices)",
    "Charges financières": " (intérêts, agios)",
    "Immobilisations corporelles": " (bâtiments, machines, véhicules, mobilier, informatique)",
    "Immobilisations financières": " (titres, prêts, dépôts et cautionnements)",
    "Autres créances": " (TVA à récupérer, acomptes d'impôt, sommes à recevoir)",
    "Autres dettes": " (comptes courants d'associés, dettes diverses)",
    "Dettes fiscales et sociales": " (TVA, URSSAF, impôts dus)",
}
