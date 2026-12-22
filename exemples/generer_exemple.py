"""Génère le bilan et le compte de résultat d'une entreprise FICTIVE pour essayer AFIA."""
from pathlib import Path

import fitz

ICI = Path(__file__).parent

ACTIF = [  # libellé, brut, amortissements, net N, net N-1
    ("Immobilisations incorporelles", 12000, 7000, 5000, 6500),
    ("Immobilisations corporelles", 240000, 96000, 144000, 128000),
    ("Immobilisations financières", 6000, 0, 6000, 6000),
    ("Stocks et en-cours", 38000, 0, 38000, 31000),
    ("Créances clients", 72000, 2000, 70000, 55000),
    ("Autres créances", 9000, 0, 9000, 8000),
    ("Disponibilités", 41000, 0, 41000, 47500),
    ("Charges constatées d'avance", 3000, 0, 3000, 2500),
]
PASSIF = [
    ("Capital social", 50000, 50000), ("Réserve légale", 5000, 5000), ("Autres réserves", 61000, 46800),
    ("Résultat de l'exercice", 28500, 14200), ("Emprunts auprès des établissements de crédit", 80000, 86000),
    ("Dettes fournisseurs", 48000, 43000), ("Dettes fiscales et sociales", 41000, 38000), ("Autres dettes", 2500, 1500),
]
PRODUITS = [
    ("Ventes de marchandises", 60000, 55000), ("Production vendue (biens)", 520000, 470000),
    ("Subventions d'exploitation", 4000, 2000), ("Autres produits", 1000, 800), ("Produits financiers", 500, 700),
    ("Produits exceptionnels sur opérations de gestion", 1500, 300),
]
CHARGES = [
    ("Achats de marchandises", 38000, 35000), ("Variation de stocks (marchandises)", -2000, 1000),
    ("Achats de matières premières", 170000, 152000), ("Variation de stocks (matières premières)", -5000, -1000),
    ("Autres achats et charges externes", 60000, 57000),
    ("Loyer de l'atelier et électricité", 24000, 22000),  # libellé libre : à classer par le modèle
    ("Impôts, taxes et versements assimilés", 8000, 7500), ("Salaires et traitements", 165000, 152000),
    ("Charges sociales", 66000, 61000), ("Dotations aux amortissements", 22000, 19000), ("Autres charges", 1500, 1200),
    ("Charges financières", 4200, 4800), ("Charges exceptionnelles sur opérations de gestion", 800, 500),
    ("Impôts sur les bénéfices", 6000, 2600),
]


def nombre(v):
    return f"{v:,}".replace(",", " ")


class Feuille:
    def __init__(self, doc, titre, colonnes):
        self.page = doc.new_page()
        self.colonnes, self.y = colonnes, 60
        self.page.insert_text((50, self.y), titre, fontsize=14, fontname="hebo")
        self.y += 30

    def ligne(self, libelle, valeurs=(), gras=False):
        police = "hebo" if gras else "helv"
        self.page.insert_text((50, self.y), libelle, fontsize=9, fontname=police)
        for x, v in zip(self.colonnes, valeurs):
            t = v if isinstance(v, str) else nombre(v)
            self.page.insert_text((x - fitz.get_text_length(t, police, 9), self.y), t, fontsize=9, fontname=police)
        self.y += 18


def creer(chemin=ICI / "menuiserie_fictive.pdf", actif=ACTIF):
    doc = fitz.open()
    b = Feuille(doc, "Menuiserie Exemple SARL (fictive) - Bilan au 31/12/N", [330, 410, 480, 550])
    b.ligne("ACTIF", ("Brut", "Amort.", "Net N", "Net N-1"), True)
    for libelle, *v in actif:
        b.ligne(libelle, v)
    b.ligne("Total actif", [sum(l[i] for l in actif) for i in (1, 2, 3, 4)], True)
    b.y += 20
    b.colonnes = [480, 550]
    b.ligne("PASSIF", ("N", "N-1"), True)
    for libelle, *v in PASSIF:
        b.ligne(libelle, v)
    b.ligne("Total passif", [sum(l[i] for l in PASSIF) for i in (1, 2)], True)

    c = Feuille(doc, "Compte de résultat", [480, 550])
    c.ligne("PRODUITS", ("N", "N-1"), True)
    for libelle, *v in PRODUITS:
        c.ligne(libelle, v)
    c.y += 10
    c.ligne("CHARGES", gras=True)
    for libelle, *v in CHARGES:
        c.ligne(libelle, v)
    doc.save(chemin)
    return chemin


if __name__ == "__main__":
    print(creer())
