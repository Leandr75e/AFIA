"""Liasse fiscale du régime normal (formulaires 2050 à 2053) : lecture par les codes de cases.

Chaque montant du formulaire officiel se trouve à droite d'un code normalisé
(FA, DI, BX…). C'est bien plus sûr que de reconnaître les libellés : aucun
modèle de langage n'intervient ici.
"""
import re

from . import plan_comptable as pc

BRUT_NET, SIMPLE = "brut_net", "simple"
TOLERANCE_LIGNE = 6.5  # points : demi-hauteur d'une ligne du formulaire


def _table(section, *entrees):
    return {code: (section, poste, libelle) for code, poste, libelle in entrees}


# Actif : code de la colonne « brut » -> (code de la colonne amortissements, poste, libellé)
_ACTIF = (
    ("AA", None, "Autres créances", "Capital souscrit non appelé"),
    ("AB", "AC", "Immobilisations incorporelles", "Frais d'établissement"),
    ("CX", "CQ", "Immobilisations incorporelles", "Frais de développement"),
    ("AF", "AG", "Immobilisations incorporelles", "Concessions, brevets et droits similaires"),
    ("AH", "AI", "Immobilisations incorporelles", "Fonds commercial"),
    ("AJ", "AK", "Immobilisations incorporelles", "Autres immobilisations incorporelles"),
    ("AL", "AM", "Immobilisations incorporelles", "Immobilisations incorporelles en cours"),
    ("AN", "AO", "Immobilisations corporelles", "Terrains"),
    ("AP", "AQ", "Immobilisations corporelles", "Constructions"),
    ("AR", "AS", "Immobilisations corporelles", "Installations techniques, matériel et outillage"),
    ("AT", "AU", "Immobilisations corporelles", "Autres immobilisations corporelles"),
    ("AV", "AW", "Immobilisations corporelles", "Immobilisations corporelles en cours"),
    ("AX", "AY", "Immobilisations corporelles", "Avances et acomptes sur immobilisations"),
    ("CS", "CT", "Immobilisations financières", "Participations"),
    ("CU", "CV", "Immobilisations financières", "Titres de l'activité de portefeuille"),
    ("BB", "BC", "Immobilisations financières", "Créances rattachées à des participations"),
    ("BD", "BE", "Immobilisations financières", "Autres titres immobilisés"),
    ("BF", "BG", "Immobilisations financières", "Prêts"),
    ("BH", "BI", "Immobilisations financières", "Autres immobilisations financières"),
    ("BL", "BM", "Stocks et en-cours", "Matières premières et approvisionnements"),
    ("BN", "BO", "Stocks et en-cours", "En-cours de production de biens"),
    ("BP", "BQ", "Stocks et en-cours", "En-cours de production de services"),
    ("BR", "BS", "Stocks et en-cours", "Produits intermédiaires et finis"),
    ("BT", "BU", "Stocks et en-cours", "Stocks de marchandises"),
    ("BV", "BW", "Avances et acomptes versés sur commandes", "Avances et acomptes versés"),
    ("BX", "BY", "Créances clients", "Clients et comptes rattachés"),
    ("BZ", "CA", "Autres créances", "Autres créances"),
    ("CB", "CC", "Autres créances", "Capital appelé, non versé"),
    ("CD", "CE", "Valeurs mobilières de placement", "Valeurs mobilières de placement"),
    ("CF", "CG", "Disponibilités", "Disponibilités"),
    ("CH", "CI", "Charges constatées d'avance", "Charges constatées d'avance"),
    ("CW", None, "Charges constatées d'avance", "Frais d'émission d'emprunt"),
    ("CM", None, "Charges constatées d'avance", "Primes de remboursement des emprunts"),
    ("CN", None, "Charges constatées d'avance", "Écarts de conversion actif"),
)

_PASSIF = _table(
    pc.PASSIF,
    ("DA", "Capital social", "Capital social"),
    ("DB", "Primes liées au capital", "Primes d'émission, de fusion, d'apport"),
    ("DC", "Autres réserves", "Écarts de réévaluation"),
    ("DD", "Réserve légale", "Réserve légale"),
    ("DE", "Autres réserves", "Réserves statutaires"),
    ("DF", "Autres réserves", "Réserves réglementées"),
    ("DG", "Autres réserves", "Autres réserves"),
    ("DH", "Report à nouveau", "Report à nouveau"),
    ("DI", "Résultat de l'exercice", "Résultat de l'exercice"),
    ("DJ", "Subventions d'investissement", "Subventions d'investissement"),
    ("DK", "Autres réserves", "Provisions réglementées"),
    ("DM", "Emprunts et dettes assimilées", "Titres participatifs"),
    ("DN", "Emprunts et dettes assimilées", "Avances conditionnées"),
    ("DP", "Provisions pour risques et charges", "Provisions pour risques"),
    ("DQ", "Provisions pour risques et charges", "Provisions pour charges"),
    ("DS", "Emprunts et dettes assimilées", "Emprunts obligataires convertibles"),
    ("DT", "Emprunts et dettes assimilées", "Autres emprunts obligataires"),
    ("DU", "Emprunts et dettes assimilées", "Emprunts auprès des établissements de crédit"),
    ("DV", "Emprunts et dettes assimilées", "Emprunts et dettes financières divers"),
    ("D1", "Autres dettes", "Instruments financiers à terme"),
    ("DW", "Autres dettes", "Avances et acomptes reçus"),
    ("DX", "Dettes fournisseurs", "Dettes fournisseurs"),
    ("DY", "Dettes fiscales et sociales", "Dettes fiscales et sociales"),
    ("DZ", "Autres dettes", "Dettes sur immobilisations"),
    ("EA", "Autres dettes", "Autres dettes"),
    ("EB", "Produits constatés d'avance", "Produits constatés d'avance"),
    ("ED", "Autres dettes", "Écarts de conversion passif"),
)

_RESULTAT = {
    **_table(
        pc.PRODUITS,
        ("FC", "Ventes de marchandises", "Ventes de marchandises"),
        ("FF", "Production vendue (biens)", "Production vendue de biens"),
        ("FI", "Production vendue (services)", "Production vendue de services"),
        ("FM", "Production stockée", "Production stockée"),
        ("FN", "Production immobilisée", "Production immobilisée"),
        ("FO", "Subventions d exploitation", "Subventions d'exploitation"),
        ("FP", "Reprises sur amortissements et provisions (exploitation)", "Reprises sur amortissements et provisions"),
        ("F1", "Produits des cessions d'immobilisations", "Produits des cessions d'immobilisations"),
        ("FQ", "Autres produits", "Autres produits"),
        ("GH", "Quote-part de résultat sur opérations faites en commun", "Bénéfice attribué"),
        ("GJ", "Produits financiers", "Produits financiers de participations"),
        ("GK", "Produits financiers", "Produits des autres valeurs mobilières"),
        ("GL", "Produits financiers", "Autres intérêts et produits assimilés"),
        ("GM", "Reprises sur provisions (financières)", "Reprises financières"),
        ("GN", "Produits financiers", "Différences positives de change"),
        ("GO", "Produits nets sur cessions de valeurs mobilières de placement", "Produits nets sur cessions de VMP"),
        ("G2", "Produits financiers", "Cessions d'immobilisations financières"),
        ("HA", "Produits exceptionnels sur opérations de gestion", "Produits exceptionnels de gestion"),
        ("HB", "Produits exceptionnels sur opérations en capital", "Produits exceptionnels en capital"),
        ("HC", "Reprises exceptionnelles sur amortissements et provisions", "Reprises exceptionnelles"),
        ("HD", "Produits exceptionnels sur opérations de gestion", "Produits exceptionnels"),
    ),
    **_table(
        pc.CHARGES,
        ("FS", "Achats de marchandises", "Achats de marchandises"),
        ("FT", "Variations de stocks (marchandises)", "Variation de stock (marchandises)"),
        ("FU", "Achats de matières premières", "Achats de matières premières"),
        ("FV", "Variations de stocks (matières)", "Variation de stock (matières premières)"),
        ("FW", "Autres achats et charges externes", "Autres achats et charges externes"),
        ("FX", "Impôts, taxes et versements assimilés", "Impôts, taxes et versements assimilés"),
        ("FY", "Salaires et traitements", "Salaires et traitements"),
        ("FZ", "Charges sociales", "Cotisations sociales"),
        ("GA", "Dotations aux amortissements sur immobilisations", "Dotations aux amortissements"),
        ("GB", "Dotations aux provisions sur immobilisations", "Dotations aux dépréciations des immobilisations"),
        ("GC", "Dotations aux provisions sur actif circulant", "Dotations aux dépréciations de l'actif circulant"),
        ("GD", "Dotations aux provisions pour risques et charges", "Dotations aux provisions pour risques"),
        ("G1", "Valeurs comptables des immobilisations cédées", "Valeurs comptables des immobilisations cédées"),
        ("GE", "Autres charges", "Autres charges"),
        ("GI", "Autres charges", "Perte supportée"),
        ("GQ", "Charges financières", "Dotations financières"),
        ("GR", "Charges financières", "Intérêts et charges assimilées"),
        ("GS", "Charges financières", "Différences négatives de change"),
        ("G3", "Charges financières", "Immobilisations financières cédées"),
        ("GT", "Charges nettes sur cessions de valeurs mobilières de placement", "Charges nettes sur cessions de VMP"),
        ("HE", "Charges exceptionnelles sur opérations de gestion", "Charges exceptionnelles de gestion"),
        ("HF", "Charges exceptionnelles sur opérations en capital", "Charges exceptionnelles en capital"),
        ("HG", "Dotations exceptionnelles aux amortissements et provisions", "Dotations exceptionnelles"),
        ("HH", "Charges exceptionnelles sur opérations de gestion", "Charges exceptionnelles"),
        ("HJ", "Participation des salariés aux résultats", "Participation des salariés"),
        ("HK", "Impôt sur les bénéfices", "Impôts sur les bénéfices"),
    ),
}
# Total d'une rubrique des anciens millésimes : ignoré quand son détail est rempli.
_DETAILLES = {"HD": ("HA", "HB", "HC"), "HH": ("HE", "HF", "HG")}

# Totaux écrits sur le formulaire : ils servent à contrôler la lecture.
_TOTAUX = {
    "CO": ("Total général actif", pc.ACTIF), "EE": ("Total général passif", pc.PASSIF),
    "FR": ("Total des produits d'exploitation", pc.PRODUITS), "GF": ("Total des charges d'exploitation", pc.CHARGES),
    "GP": ("Total des produits financiers", pc.PRODUITS), "GU": ("Total des charges financières", pc.CHARGES),
}

# Autres codes du formulaire : ils n'apportent rien mais bornent la case voisine.
_AUTRES = ("AC BJ BK BL CJ CK 1A CP CR DL DO DR EC EF EG EH EI EJ EK B1 1B 1C 1D 1E FA FB FD FE FG FH FJ FK FL "
           "GG GV GW HI HL HM HN HO HY 1G HP HQ 1H 1J 1K HX RC RD A2 A3 A4 A5 A8 HS").split()

_AMORT = {a for _, a, _, _ in _ACTIF if a} | {"1A"}
CODES = (set(_PASSIF) | set(_RESULTAT) | set(_TOTAUX) | set(_AUTRES) | _AMORT | {b for b, _, _, _ in _ACTIF})


_CODE_EN_FIN = re.compile(r"(?:^|\s)([A-Z][A-Z0-9]|1[A-K])(?:\s+([-−]?\(?\d[\d \u00a0\u202f]*\)?))?$")
_MONTANT_SEUL = re.compile(r"[-−]?\(?\d[\d \u00a0\u202f]*\)?")


def rangees_du_texte(texte: str) -> list:
    """Transcription OCR d'une page de liasse -> rangées (texte, x0, x1, y), une par case.

    Sur ces formulaires quadrillés, la lecture en texte simple du modèle OCR rend
    « code puis montants » et perd bien moins de chiffres que sa lecture en tableaux.
    """
    rangees, courante = [], None
    for ligne in texte.splitlines():
        ligne = ligne.strip()
        if courante and _MONTANT_SEUL.fullmatch(ligne):
            courante.append((ligne, 0.0, 0.0, courante[0][3]))
            continue
        m = _CODE_EN_FIN.search(ligne)
        if not m or m.group(1) not in CODES:
            courante = None
            continue
        y = 100.0 * len(rangees)
        courante = [(m.group(1), 0.0, 10.0, y)]
        if m.group(2):
            courante.append((m.group(2), 0.0, 0.0, y))
        rangees.append(courante)
    # Les montants sont calés à droite : un montant seul est dans la colonne « net », pas « amortissements ».
    for r in rangees:
        for i in range(1, len(r)):
            x = 400.0 - 100.0 * (len(r) - i)
            r[i] = (r[i][0], x, x + 50, r[i][3])
    return rangees


def est_un_texte_de_liasse(texte: str) -> bool:
    cases = sum(r[0][0] not in _AUTRES for r in rangees_du_texte(texte))
    numero = any(f"205{i}" in texte for i in range(4))  # le modèle ne transcrit pas toujours l'en-tête
    return cases >= (4 if numero else 15)


def codes_de_page(rangees) -> list:
    """Les codes de cases d'une page de liasse (liste vide si la page n'en est pas une).

    rangees : listes de cellules (texte, x0, x1, y). Un code n'est retenu que s'il est
    aligné avec d'autres : « DE » au milieu d'une phrase n'est pas une case.
    """
    candidats = [c for r in rangees for c in r if c.texte in CODES]
    alignes = [c for c in candidats if sum(abs(c.centre - d.centre) < 8 for d in candidats) >= 3]
    texte = " ".join(c.texte for r in rangees for c in r)
    numero = any(f"205{i}" in texte for i in range(4))
    return alignes if len(alignes) >= (4 if numero else 15) else []


def lire(cellules, codes, montant):
    """Lit les cases d'une page.

    cellules : toutes les cellules (texte, x0, x1, y) ; codes : celles de codes_de_page ;
    montant : fonction qui regroupe les chiffres d'une zone et renvoie [(valeur, x centre)].
    Retourne {code: [(valeur, x), …]}.
    """
    cases = {}
    for code in codes:
        meme_ligne = [c for c in cellules if abs(c.y - code.y) <= TOLERANCE_LIGNE]
        fin = min((c.x0 for c in codes if abs(c.y - code.y) <= TOLERANCE_LIGNE and c.x0 > code.x0 + 1), default=1e9)
        zone = [c for c in meme_ligne if c.x0 >= code.x1 - 1 and c.x1 <= fin + 1]
        valeurs = montant(zone)
        if valeurs and code.texte not in cases:
            cases[code.texte] = valeurs
    return cases


def _colonne_apprise(cases, rang, codes):
    """Position habituelle de la colonne `rang` d'après les lignes où toutes les colonnes sont remplies."""
    # Trois montants (amortissements, net, N-1) ne laissent aucun doute sur les colonnes ; à défaut, deux.
    xs = ([cases[c][rang][1] for c in codes if c in cases and len(cases[c]) == 3]
          or [cases[c][rang][1] for c in codes if c in cases and len(cases[c]) == 2])
    return sorted(xs)[len(xs) // 2] if xs else None


def _net(brut, apres, colonnes):
    """(amortissements, net, net N-1) à partir des montants qui suivent le code « amortissements »."""
    x_amort, x_net = colonnes
    v = [m for m, _ in apres]
    if len(v) >= 3:
        return v[0], v[1], v[2]
    if len(v) == 2:
        if brut is not None and abs(v[0] - brut) <= 1:
            x = apres[0][1]
            if x_amort is not None and x_net is not None and abs(x - x_amort) < abs(x - x_net):
                return brut, 0.0, v[1]  # totalement amorti : amortissements puis N-1, net laissé vide
            return 0.0, v[0], v[1]  # pas d'amortissement : net puis N-1
        return v[0], v[1], None
    if len(v) == 1:
        x = apres[0][1]
        dans_amort = x_amort is not None and x_net is not None and abs(x - x_amort) < abs(x - x_net)
        if brut is not None and dans_amort and abs(v[0] - brut) <= 1:  # totalement amorti, net laissé vide
            return brut, 0.0, None
        return (brut - v[0] if brut is not None else 0.0), v[0], None
    return (0.0, brut, None) if brut is not None else (0.0, None, None)


def lignes_et_totaux(cases) -> tuple:
    """Transforme les cases lues en lignes comptables et en totaux de contrôle."""
    lignes, totaux = [], []

    def ajouter(code, section, poste, libelle, valeurs):
        lignes.append({"libelle": f"{libelle} ({code})", "section": section, "poste": poste, "rubrique": "",
                       "montants": [], **{k: v for k, v in valeurs.items() if v is not None}})

    colonnes = tuple(_colonne_apprise(cases, i, _AMORT) for i in (0, 1))
    for brut_code, amort_code, poste, libelle in _ACTIF:
        brut = cases[brut_code][0][0] if brut_code in cases else None
        apres = cases.get(amort_code, []) if amort_code else cases.get(brut_code, [])[1:]
        if brut is None and not apres:
            continue
        if amort_code:
            amort, net, n1 = _net(brut, apres, colonnes)
        else:  # pas de colonne amortissements : brut puis net
            amort, net, n1 = 0.0, (apres[0][0] if apres else brut), None
        ajouter(brut_code, pc.ACTIF, poste, libelle,
                {"brut": brut if brut is not None else (net or 0) + amort, "amort": amort, "n": net or 0.0, "n1": n1})

    table = {**_PASSIF, **_RESULTAT}
    colonnes_n = tuple(_colonne_apprise(cases, i, table) for i in (0, 1))
    for code, (section, poste, libelle) in table.items():
        if code not in cases or any(d in cases for d in _DETAILLES.get(code, ())):
            continue
        valeurs = cases[code]
        n, n1 = (valeurs[0][0], valeurs[1][0]) if len(valeurs) >= 2 else (valeurs[0][0], None)
        x_n, x_n1 = colonnes_n
        if len(valeurs) == 1 and x_n1 is not None and abs(valeurs[0][1] - x_n1) < abs(valeurs[0][1] - x_n):
            n, n1 = 0.0, valeurs[0][0]
        ajouter(code, section, poste, libelle, {"n": n, "n1": n1})

    for code, (libelle, section) in _TOTAUX.items():
        if code == "CO" and "1A" in cases:  # actif : brut (CO), puis amortissements et net (1A)
            _, net, _ = _net(cases["CO"][0][0] if "CO" in cases else None, cases["1A"], colonnes)
            totaux.append({"libelle": libelle, "section": section, "n": net})
        elif code != "CO" and code in cases:
            totaux.append({"libelle": libelle, "section": section, "n": cases[code][0][0]})
    return lignes, [t for t in totaux if t["n"] is not None]
