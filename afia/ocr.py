"""Agent OCR : lit les pages scannées avec un modèle local spécialisé (glm-ocr via Ollama).

Le modèle transcrit ce qu'il voit ; le redressement de la page, son découpage en
blocs et la vérification qu'aucune partie n'a été sautée restent dans le code.
Ce découpage est nécessaire : sur une page entière, le modèle s'arrête souvent
après le premier tableau.
"""
import hashlib
import io
import re
import unicodedata
from html.parser import HTMLParser
from pathlib import Path

import fitz
import numpy as np
from PIL import Image

from . import liasse

TABLEAUX = "Table Recognition:"
TEXTE = "Text Recognition:"
RESOLUTION = 150


# ----- image -----
def _seuil(gris: np.ndarray) -> int:
    """Seuil d'Otsu entre l'encre et le fond."""
    histo = np.bincount(gris.ravel(), minlength=256).astype(float)
    poids = np.cumsum(histo)
    moment = np.cumsum(histo * np.arange(256))
    total, somme = poids[-1], moment[-1]
    with np.errstate(divide="ignore", invalid="ignore"):
        variance = (somme * poids - moment * total) ** 2 / (poids * (total - poids))
    return int(np.nanargmax(np.where(np.isfinite(variance), variance, np.nan)))


def _encre(image: Image.Image) -> np.ndarray:
    gris = np.asarray(image)
    if gris.std() < 4:  # page blanche
        return np.zeros(gris.shape, bool)
    return gris <= min(_seuil(gris), 200)


def redresser(image: Image.Image) -> Image.Image:
    """Corrige l'inclinaison d'un scan : l'angle retenu donne les lignes de texte les plus nettes."""
    petite = image.resize((600, max(1, round(image.height * 600 / image.width))))

    def nettete(angle):
        tournee = petite.rotate(angle, fillcolor=255, resample=Image.BILINEAR)
        return float(np.var(_encre(tournee).sum(axis=1)))

    meilleur = max(np.arange(-3, 3.01, 0.5), key=nettete)
    meilleur = max(np.arange(meilleur - 0.4, meilleur + 0.41, 0.1), key=nettete)
    if abs(meilleur) < 0.15:
        return image
    return image.rotate(float(meilleur), fillcolor=255, resample=Image.BICUBIC)


def _traits_verticaux(encre: np.ndarray, longueur: int) -> np.ndarray:
    """Pixels appartenant à un segment vertical d'au moins « longueur » pixels."""
    hauteur, largeur = encre.shape
    if hauteur < longueur:
        return np.zeros_like(encre)
    cumul = np.vstack([np.zeros((1, largeur), np.int32), np.cumsum(encre, axis=0, dtype=np.int32)])
    debuts = (cumul[longueur:] - cumul[:-longueur]) == longueur
    marques = np.zeros((hauteur + 1, largeur), np.int32)
    marques[:len(debuts)] += debuts
    marques[longueur:longueur + len(debuts)] -= debuts
    return np.cumsum(marques, axis=0)[:hauteur] > 0


def rangees_de_texte(encre: np.ndarray) -> list:
    """Intervalles verticaux (haut, bas) occupés par du texte, filets des tableaux retirés."""
    texte = encre & ~_traits_verticaux(encre, 60) & ~_traits_verticaux(encre.T, 90).T
    occupees = texte.sum(axis=1) > 2
    rangees, debut = [], None
    for y, pleine in enumerate(list(occupees) + [False]):
        if pleine and debut is None:
            debut = y
        elif not pleine and debut is not None:
            if rangees and debut - rangees[-1][1] <= 3:  # accents, points
                rangees[-1] = (rangees[-1][0], y)
            else:
                rangees.append((debut, y))
            debut = None
    return [(a, b) for a, b in rangees if b - a >= 7]


def blocs(rangees: list) -> list:
    """Sépare les rangées aux grands espaces (entre deux tableaux, ou titre et tableau)."""
    if len(rangees) < 2:
        return [rangees] if rangees else []
    ecarts = [suivante[0] - prec[1] for prec, suivante in zip(rangees, rangees[1:])]
    habituel = float(np.median(ecarts))
    hauteur = float(np.median([b - a for a, b in rangees]))
    limite = max(2.2 * habituel, 1.2 * hauteur)
    resultat = [[rangees[0]]]
    for ecart, rangee in zip(ecarts, rangees[1:]):
        if ecart > limite:
            resultat.append([])
        resultat[-1].append(rangee)
    return resultat


# ----- texte rendu par le modèle -----
def _propre(texte: str) -> str:
    t = re.sub(r"\s+", " ", texte.replace("$", "").replace("**", "")).strip()
    return "" if t in ("-", "–", "—", "−") else t


class _Sortie(HTMLParser):
    """Rangées (texte, colonne, largeur) d'une réponse du modèle : tableaux HTML ou texte simple."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rangees, self.rangee, self.cellule, self.colonne, self.libre = [], None, None, 0, ""

    def _vider_texte(self):
        for ligne in self.libre.splitlines():
            morceaux = ligne.strip().strip("|").split("|") if "|" in ligne else re.split(r"\s{2,}", ligne.strip())
            cellules = [(_propre(m), i, 1) for i, m in enumerate(morceaux)]
            cellules = [c for c in cellules if c[0] and not set(c[0]) <= set("-: #")]
            if cellules:
                self.rangees.append(cellules)
        self.libre = ""

    def handle_starttag(self, balise, attributs):
        if balise == "tr":
            self._vider_texte()
            self.rangee, self.colonne = [], 0
        elif balise in ("td", "th") and self.rangee is not None:
            largeur = dict(attributs).get("colspan") or "1"
            self.cellule = ["", self.colonne, int(largeur) if largeur.isdigit() else 1]
        elif balise == "br" and self.cellule is not None:
            self.cellule[0] += " "

    def handle_endtag(self, balise):
        if balise in ("td", "th") and self.cellule is not None:
            texte, colonne, largeur = self.cellule
            if _propre(texte):
                self.rangee.append((_propre(texte), colonne, largeur))
            self.colonne, self.cellule = colonne + largeur, None
        elif balise == "tr" and self.rangee is not None:
            if self.rangee:
                self.rangees.append(self.rangee)
            self.rangee = None

    def handle_data(self, donnees):
        if self.cellule is not None:
            self.cellule[0] += donnees
        elif self.rangee is None:
            self.libre += donnees


def lire_reponse(reponse: str) -> list:
    analyseur = _Sortie()
    analyseur.feed(reponse)
    analyseur.close()
    analyseur._vider_texte()
    if analyseur.rangee:  # réponse coupée au milieu d'une rangée
        analyseur.rangees.append(analyseur.rangee)
    return analyseur.rangees


def _cle(texte: str) -> str:
    return re.sub(r"[^a-z0-9]", "", unicodedata.normalize("NFKD", texte.lower()))


def completer(rangees: list, lignes: list) -> list:
    """Remet ce que la lecture en tableaux a perdu : titres (« PASSIF »…) et lignes hors tableau.

    lignes : la même page lue en texte simple. Un titre, ou une ligne à « | », absent
    des tableaux est inséré avant la rangée qui le suit dans ce texte.
    """
    presentes = {_cle(c[0]) for r in rangees for c in r}
    resultat, attente, position = [], [], 0
    for ligne in lignes:
        cle = _cle(ligne)
        if not cle:
            continue
        suivante = next((i for i in range(position, min(position + 12, len(rangees)))
                         if len(_cle(rangees[i][0][0])) >= 3 and cle.startswith(_cle(rangees[i][0][0]))), None)
        if suivante is not None:
            resultat += rangees[position:suivante] + attente + [rangees[suivante]]
            attente, position = [], suivante + 1
        elif "|" in ligne:
            morceaux = [_propre(m) for m in ligne.strip(" |•-*").split("|")]
            if _cle(morceaux[0]) not in presentes:
                attente.append([(m, i, 1) for i, m in enumerate(morceaux) if m])
        elif cle not in presentes and len(ligne) < 80 and not re.search(r"\d[\s)€]*$", ligne.strip()):
            attente.append([(ligne.strip(" #*"), 0, 1)])
    return resultat + attente + rangees[position:]


class AgentOCR:
    def __init__(self, llm, modele: str, mode: str = "auto", cache=None, suivi=None):
        self.llm, self.modele, self.mode = llm, modele, mode
        self.cache = Path(cache) if cache else None
        self.suivi = suivi or (lambda message: None)

    def necessaire(self, page) -> bool:
        """En mode automatique : la page est une image (ou un dessin) sans texte chiffré."""
        if self.mode != "auto":
            return self.mode == "toujours"
        return page_scannee(page)

    def lire(self, page, numero: int = 0):
        """Rangées (texte, colonne, largeur) de la page, ou son texte brut si elle est écrite avec des « | »."""
        rendu = page.get_pixmap(dpi=RESOLUTION, colorspace="gray")
        image = redresser(Image.frombytes("L", (rendu.width, rendu.height), rendu.samples))
        rangees = rangees_de_texte(_encre(image))
        if not rangees:
            return []
        self.suivi(f"OCR page {numero + 1}, texte")
        texte = self._demander(image, TEXTE)
        # Tableau écrit avec des barres, ou formulaire de liasse : la lecture en texte suffit.
        if texte.count("|") >= 15 or liasse.est_un_texte_de_liasse(texte):
            return texte
        resultat = []
        groupes = blocs(rangees)
        for i, bloc in enumerate(groupes, 1):
            self.suivi(f"OCR page {numero + 1}, bloc {i}/{len(groupes)}")
            resultat += self._lire_bloc(image, bloc)
        return completer(resultat, texte.splitlines()) if resultat else []

    def _lire_bloc(self, image, rangees, profondeur: int = 0) -> list:
        haut, bas = max(0, rangees[0][0] - 12), min(image.height, rangees[-1][1] + 12)
        lues = lire_reponse(self._demander(image.crop((0, haut, image.width, bas)), TABLEAUX))
        # Trop peu de rangées rendues : un tableau a été sauté, on coupe le bloc en deux.
        if len(rangees) < 4 or profondeur >= 3 or len(lues) >= 0.7 * len(rangees) - 1:
            return lues
        ecarts = [rangees[i + 1][0] - rangees[i][1] for i in range(len(rangees) - 1)]
        milieu = len(ecarts) / 2
        coupe = max(range(len(ecarts)), key=lambda i: (ecarts[i], -abs(i - milieu))) + 1
        return (self._lire_bloc(image, rangees[:coupe], profondeur + 1)
                + self._lire_bloc(image, rangees[coupe:], profondeur + 1))

    def _demander(self, image, consigne: str) -> str:
        tampon = io.BytesIO()
        image.save(tampon, "PNG")
        png = tampon.getvalue()
        fichier = None
        if self.cache:
            cle = hashlib.sha256(png + self.modele.encode() + consigne.encode()).hexdigest()
            fichier = self.cache / f"{cle[:32]}.txt"
            if fichier.exists():
                return fichier.read_text(encoding="utf-8")
        reponse = self.llm.generer(consigne, modele=self.modele, images=[png], temperature=0.0, num_predict=4096)
        if fichier:
            fichier.parent.mkdir(parents=True, exist_ok=True)
            fichier.write_text(reponse, encoding="utf-8")
        return reponse


def page_scannee(page) -> bool:
    chiffres = sum(any(c.isdigit() for c in mot[4]) for mot in page.get_text("words"))
    if chiffres < 5:
        return bool(page.get_images() or len(page.get_drawings()) > 30)
    # Un tableau collé en image sous un en-tête de page : peu de texte, une grande image.
    surface = sum(fitz.Rect(i["bbox"]).get_area() for i in page.get_image_info())
    return surface > 0.4 * page.rect.get_area() and len(page.get_text()) < 400
