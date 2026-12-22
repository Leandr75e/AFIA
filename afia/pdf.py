"""Version PDF du rapport, mise en page avec PyMuPDF (aucune autre dépendance)."""
import html
import io
import re

import fitz

from .calcul import formater
from .graphiques import cascade

BLEU, VERT, ROUGE, GRIS = (0.12, 0.37, 0.55), (0.18, 0.55, 0.34), (0.75, 0.25, 0.22), (0.45, 0.45, 0.48)
COULEURS = {"total": BLEU, "favorable": VERT, "defavorable": ROUGE}
# Titre d'un tableau -> graphique placé juste après.
GRAPHIQUES = {"Ce qui a fait varier le résultat net": "resultat", "Ce qui a fait varier la trésorerie": "tresorerie"}

STYLE = """
body { font-family: sans-serif; font-size: 9.5pt; line-height: 1.35; color: #1d1d1f; }
h1 { font-size: 18pt; color: #1f5f8b; margin-bottom: 2pt; }
h2 { font-size: 13pt; color: #1f5f8b; margin-top: 14pt; margin-bottom: 4pt; border-bottom: 1px solid #1f5f8b; }
h3 { font-size: 10.5pt; margin-top: 8pt; margin-bottom: 3pt; }
p { margin-top: 3pt; margin-bottom: 4pt; }
li { margin-bottom: 2pt; }
table { width: 100%; border-collapse: collapse; margin-top: 3pt; margin-bottom: 6pt; font-size: 8.5pt; }
th { text-align: left; padding: 2pt 4pt; border-bottom: 1px solid #1f5f8b; }
td { padding: 2pt 4pt; border-bottom: 0.5px solid #d6d6da; }
.droite { text-align: right; }
.note { color: #5f5f66; font-size: 8.5pt; }
"""


def image_cascade(barres) -> bytes:
    """Dessine la cascade et la renvoie en PNG."""
    largeur, hauteur, gauche, bas_axe, haut_axe = 520.0, 230.0, 8.0, 180.0, 22.0
    doc = fitz.open()
    page = doc.new_page(width=largeur, height=hauteur)
    police = fitz.Font("helv")
    mini = min(0, min(b for _, b, _, _ in barres))
    maxi = max(0, max(h for _, _, h, _ in barres)) or 1
    y = lambda v: bas_axe - (v - mini) / (maxi - mini or 1) * (bas_axe - haut_axe)
    pas = (largeur - 2 * gauche) / len(barres)
    texte = fitz.TextWriter(page.rect)

    def centrer(contenu, milieu, ligne, taille):
        texte.append((milieu - police.text_length(contenu, taille) / 2, ligne), contenu, font=police, fontsize=taille)

    page.draw_line((gauche, y(0)), (largeur - gauche, y(0)), color=GRIS, width=0.5)
    for i, (nom, bas, haut, nature) in enumerate(barres):
        x = gauche + i * pas
        page.draw_rect(fitz.Rect(x + pas * 0.14, y(haut), x + pas * 0.86, max(y(bas), y(haut) + 0.8)),
                       color=None, fill=COULEURS[nature])
        montant = haut - bas if nature != "total" else (haut or bas)
        signe = {"favorable": "+", "defavorable": "-"}.get(nature, "")
        centrer(signe + formater(montant, "€"), x + pas / 2, y(haut) - 3, 6.5)
        mots, lignes = nom.split(), [""]
        for mot in mots:  # libellé sur quelques lignes courtes
            essai = f"{lignes[-1]} {mot}".strip()
            if police.text_length(essai, 6.3) > pas - 3 and lignes[-1]:
                lignes.append(mot)
            else:
                lignes[-1] = essai
        for j, ligne in enumerate(lignes[:4]):
            centrer(ligne, x + pas / 2, bas_axe + 11 + j * 8, 6.3)
    texte.write_text(page)
    return page.get_pixmap(dpi=220).tobytes("png")


def _en_ligne(texte: str) -> str:
    texte = html.escape(texte, quote=False)
    texte = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", texte)
    return re.sub(r"\*(\(.+?\))\*", r"<i>\1</i>", texte)


def en_html(markdown: str, images=()) -> str:
    """Convertit le Markdown produit par rapport.py (titres, listes, tableaux, paragraphes)."""
    sorties, lignes, i, a_placer = [], markdown.split("\n"), 0, ""
    while i < len(lignes):
        ligne = lignes[i]
        if ligne.startswith("|"):
            bloc = []
            while i < len(lignes) and lignes[i].startswith("|"):
                bloc.append([c.strip() for c in lignes[i].strip("|").split("|")])
                i += 1
            entete, alignement, corps = bloc[0], bloc[1], bloc[2:]
            classe = [' class="droite"' if a.endswith(":") else "" for a in alignement]
            rang = lambda cellules, balise: "<tr>" + "".join(
                f"<{balise}{classe[k]}>{_en_ligne({'✅': 'OK', '⚠️': 'Écart'}.get(c, c))}</{balise}>"
                for k, c in enumerate(cellules)) + "</tr>"
            sorties.append("<table>" + rang(entete, "th") + "".join(rang(r, "td") for r in corps) + "</table>" + a_placer)
            a_placer = ""
            continue
        m = re.match(r"^(#{1,3}) (.*)", ligne)
        if m:
            niveau = len(m.group(1))
            sorties.append(f"<h{niveau}>{_en_ligne(m.group(2))}</h{niveau}>")
            if m.group(2) in images:  # après le tableau, pour ne pas séparer celui-ci de son titre
                a_placer = f'<img src="{images[m.group(2)]}" width="515">'
        elif re.match(r"^(- |\d+\. )", ligne):
            balise = "ul" if ligne.startswith("- ") else "ol"
            motif = r"^- " if balise == "ul" else r"^\d+\. "
            elements = []
            while i < len(lignes) and re.match(motif, lignes[i]):
                elements.append(f"<li>{_en_ligne(re.sub(motif, '', lignes[i]))}</li>")
                i += 1
            sorties.append(f"<{balise}>{''.join(elements)}</{balise}>")
            continue
        elif ligne.startswith("> "):
            sorties.append(f'<p class="note">{_en_ligne(ligne[2:])}</p>')
        elif ligne.strip():
            sorties.append(f"<p>{_en_ligne(ligne)}</p>")
        i += 1
    return "".join(sorties)


def en_pdf(markdown: str, chemin, diagnostic=None, indicateurs=None):
    """Écrit le rapport en PDF A4, avec les graphiques quand l'exercice précédent est connu."""
    archive, images = fitz.Archive(), {}
    if diagnostic:
        for titre, cle in GRAPHIQUES.items():
            barres = cascade(diagnostic, indicateurs, cle)
            if barres:
                archive.add(image_cascade(barres), f"{cle}.png")
                images[titre] = f"{cle}.png"
    histoire = fitz.Story(html=f"<body>{en_html(markdown, images)}</body>", user_css=STYLE, archive=archive)
    page = fitz.paper_rect("a4")
    zone = page + (40, 40, -40, -46)
    tampon = io.BytesIO()
    plume = fitz.DocumentWriter(tampon)
    suite = True
    while suite:
        surface = plume.begin_page(page)
        suite, _ = histoire.place(zone)
        histoire.draw(surface)
        plume.end_page()
    plume.close()
    doc = fitz.open("pdf", tampon.getvalue())
    for numero, p in enumerate(doc, 1):
        p.insert_text((page.width - 70, page.height - 22), f"{numero} / {len(doc)}", fontsize=7.5, color=GRIS)
    doc.save(chemin, garbage=3, deflate=True)
    return chemin
