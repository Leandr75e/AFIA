"""Référentiel des postes standard et reconnaissance déterministe des libellés.

Les noms des postes sont ceux utilisés par le moteur de calcul. Un libellé non
reconnu ici est soumis au modèle de langage, qui choisit un poste dans cette
liste : il ne voit jamais les montants.
"""
import re
import unicodedata

ACTIF = "bilan_actif"
PASSIF = "bilan_passif"
CHARGES = "compte_resultat_charge"
PRODUITS = "compte_resultat_produit"
SECTIONS = (ACTIF, PASSIF, CHARGES, PRODUITS)

# Poste standard -> expressions régulières sur le libellé normalisé (sans accents, en minuscules).
# L'ordre compte : la première expression qui correspond l'emporte.
REFERENTIEL = {
    ACTIF: {
        "Avances et acomptes versés sur commandes": [r"^avances et acomptes verses"],
        "Immobilisations incorporelles": [r"immo\w*\.? incorp", r"frais d ?etablissement", r"frais de recherche", r"brevets", r"licences", r"logiciels", r"fonds commercial"],
        "Immobilisations corporelles": [r"immo\w*\.? corp", r"^terrains", r"^constructions", r"installations techniques", r"materiel", r"outillage", r"^mobilier"],
        "Immobilisations financières": [r"immo\w*\.? fin", r"^participations", r"titres immobilises", r"autres titres", r"^prets", r"creances rattachees"],
        "Stocks et en-cours": [r"^stocks?\b", r"en ?cours de production", r"matieres premieres", r"approvisionnements", r"produits intermediaires", r"^marchandises"],
        "Créances clients": [r"creances clients", r"^clients"],
        "Autres créances": [r"autres creances", r"creances diverses", r"^creances$", r"capital souscrit.*appele"],
        "Valeurs mobilières de placement": [r"valeurs mobilieres", r"^vmp", r"^actions propres", r"instruments financiers", r"jetons"],
        "Disponibilités": [r"disponibilites", r"^banques?\b", r"^caisse", r"comptes? bancaires?", r"^tresorerie"],
        "Charges constatées d'avance": [r"charges constatees d ?avance", r"charges a repartir"],
    },
    PASSIF: {
        "Capital social": [r"^capital"],
        "Primes liées au capital": [r"^primes?\b"],
        "Réserve légale": [r"reserve legale"],
        "Autres réserves": [r"reserves?", r"ecarts? de reevaluation", r"ecarts? d ?equivalence"],
        "Report à nouveau": [r"report a nouveau"],
        "Résultat de l'exercice": [r"resultat (de l ?|net)", r"resultat de lexercice", r"^resultat$"],
        "Subventions d'investissement": [r"subventions? d ?investissement"],
        "Provisions pour risques et charges": [r"provisions?"],
        "Emprunts et dettes assimilées": [r"emprunts?", r"dettes financieres", r"concours bancaires", r"decouvert"],
        "Dettes fournisseurs": [r"fournisseurs"],
        "Dettes fiscales et sociales": [r"dettes? (fiscales?|sociales?)", r"urssaf", r"etat.*impots"],
        "Autres dettes": [r"autres dettes", r"dettes diverses", r"dettes sur immobilisations", r"avances et acomptes recu", r"instruments financiers", r"ecarts? de conversion"],
        "Produits constatés d'avance": [r"produits constates d ?avance"],
    },
    CHARGES: {
        "Variations de stocks (marchandises)": [r"variations? (de |des )?stocks? ?\(?marchandises"],
        "Variations de stocks (matières)": [r"variations? (de |des )?stocks?"],
        "Achats de marchandises": [r"achats? (de )?marchandises", r"cout d ?achat"],
        "Achats de matières premières": [r"achats? (de )?(matieres|mat prem|approvisionnements)"],
        "Autres achats et charges externes": [r"autres achats", r"charges externes", r"cons[ou]m+ations? intermediaires"],
        "Impôts sur les bénéfices": [r"impots? sur les (benefices|societes)"],
        "Impôts, taxes et versements assimilés": [r"^impots", r"taxes"],
        "Salaires et traitements": [r"salaires", r"traitements", r"remunerations", r"charges de personnel"],
        "Charges sociales": [r"charges sociales", r"cotisations sociales"],
        "Dotations exceptionnelles aux amortissements et provisions": [r"dotations? exceptionnelles?"],
        "Dotations aux provisions sur actif circulant": [r"(dotations?|depreciations?).*actif circulant", r"actif circulant.*(dotations?|depreciations?)"],
        "Dotations aux provisions pour risques et charges": [r"(dotations?|provisions?).*risques", r"risques.*dotations?"],
        "Dotations aux provisions sur immobilisations": [r"dotations?.*(provisions?|depreciations?).*immobilisations", r"immobilisations.*dotations.*depreciations?"],
        "Dotations aux amortissements sur immobilisations": [r"amortissements? derogatoires?$^", r"dotations?.*amortissements?", r"^dotations? aux amort"],
        "Amortissements dérogatoires": [r"amortissements? derogatoires?"],
        "Charges nettes sur cessions de valeurs mobilières de placement": [r"charges nettes sur cessions"],
        "Valeurs comptables des immobilisations cédées": [r"valeurs? comptables?.*(?<!financieres )cede"],
        "Charges financières": [r"charges financieres", r"interets et charges", r"differences negatives de change", r"dotations financieres", r"interets et charges assimilees", r"immobilisations financieres cede"],
        "Charges exceptionnelles sur opérations en capital": [r"exceptionnelles?.*capital"],
        "Charges exceptionnelles sur opérations de gestion": [r"charges exceptionnelles", r"exceptionnelles?.*gestion"],
        "Participation des salariés aux résultats": [r"participation des salaries"],
        "Autres charges": [r"autres charges"],
    },
    PRODUITS: {
        "Ventes de marchandises": [r"ventes? (de )?marchandises", r"^ventes$"],
        "Production vendue (services)": [r"(production vendue|prestations?).*services(?!.*biens)", r"^prestations"],
        "Production vendue (biens)": [r"production vendue"],
        "Production stockée": [r"production stockee"],
        "Production immobilisée": [r"production immobilisee"],
        "Produits des cessions d'immobilisations": [r"cessions? d ?immobilisations(?! financ)"],
        "Subventions d exploitation": [r"subventions? d ?exploitation"],
        "Reprises exceptionnelles sur amortissements et provisions": [r"reprises? exceptionnelles?"],
        "Reprises sur provisions (financières)": [r"reprises?.*financier"],
        "Reprises sur amortissements et provisions (exploitation)": [r"reprises?"],
        "Transferts de charges (exploitation)": [r"transferts? de charges"],
        "Quote-part de résultat sur opérations faites en commun": [r"quote ?part"],
        "Produits nets sur cessions de valeurs mobilières de placement": [r"produits nets sur cessions"],
        "Produits financiers": [r"produits financiers", r"interets et produits", r"differences positives de change", r"produits de participation", r"^de participation", r"autres valeurs mobilieres", r"autres interets", r"cessions? d ?immobilisations financieres"],
        "Produits exceptionnels sur opérations en capital": [r"exceptionnels?.*capital"],
        "Produits exceptionnels sur opérations de gestion": [r"produits exceptionnels", r"exceptionnels?.*gestion"],
        "Autres produits": [r"autres produits"],
    },
}

# « Autres » seul : le poste dépend de la rubrique qui précède dans le document.
AUTRES_PAR_RUBRIQUE = {
    r"immo\w* incorp": "Immobilisations incorporelles",
    r"immo\w* corp": "Immobilisations corporelles",
    r"immo\w* fin": "Immobilisations financières",
    r"stocks": "Stocks et en-cours",
    r"creances": "Autres créances",
    r"dettes": "Autres dettes",
    r"reserves": "Autres réserves",
}

# Libellés qui ne se comprennent qu'avec la rubrique qui précède : (section, libellé, rubrique, poste).
SELON_RUBRIQUE = [
    (PRODUITS, r"^sur operations de gestion", r"", "Produits exceptionnels sur opérations de gestion"),
    (PRODUITS, r"^sur operations en capital", r"", "Produits exceptionnels sur opérations en capital"),
    (PRODUITS, r"^reprises", r"exceptionnel", "Reprises exceptionnelles sur amortissements et provisions"),
    (PRODUITS, r"^reprises", r"financier", "Reprises sur provisions (financières)"),
    (CHARGES, r"^sur operations de gestion", r"", "Charges exceptionnelles sur opérations de gestion"),
    (CHARGES, r"^sur operations en capital", r"", "Charges exceptionnelles sur opérations en capital"),
    (CHARGES, r"^dotations", r"exceptionnel", "Dotations exceptionnelles aux amortissements et provisions"),
    (ACTIF, r"^(autres|avances et acomptes)$", r"immo\w* incorp", "Immobilisations incorporelles"),
    (ACTIF, r"^(autres|avances et acomptes)$", r"immo\w* corp|installations|terrains|constructions", "Immobilisations corporelles"),
    (ACTIF, r"^autres( titres)?$", r"valeurs mobilieres|actions propres", "Valeurs mobilières de placement"),
]

# Lignes de total ou de sous-total : jamais additionnées, gardées pour les contrôles.
TOTAUX = re.compile(r"^(sous ?)?total|chiffre d ?affaires net|^resultat (d ?exploitation|financier|courant|exceptionnel|avant)|"
                    r"^(actif|passif) (immobilise|circulant) total|capitaux propres total|^capitaux propres$|^(benefice|perte)\b")


def normaliser(texte: str) -> str:
    t = unicodedata.normalize("NFKD", texte).encode("ascii", "ignore").decode().lower()
    t = re.sub(r"\[.*?\]|\(dont.*?\)", " ", t)
    t = re.sub(r"[’'`\-_/.:,;*]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def reconnaitre(libelle: str, section: str, rubrique: str = ""):
    """Retourne le poste standard, ou None si le libellé est inconnu."""
    n = normaliser(libelle)
    for s, motif, motif_rubrique, poste in SELON_RUBRIQUE:
        if s == section and re.search(motif, n) and re.search(motif_rubrique, normaliser(rubrique)):
            return poste
    if n in ("autres", "autre", "divers"):
        r = normaliser(rubrique)
        for motif, poste in AUTRES_PAR_RUBRIQUE.items():
            if re.search(motif, r) and poste in REFERENTIEL.get(section, {}):
                return poste
        return None
    for poste, motifs in REFERENTIEL.get(section, {}).items():
        if any(re.search(m, n) for m in motifs):
            return "Impôt sur les bénéfices" if poste == "Impôts sur les bénéfices" else poste
    return None


def postes(section: str):
    return ["Impôt sur les bénéfices" if p == "Impôts sur les bénéfices" else p for p in REFERENTIEL[section]]
