import sys
from pathlib import Path
from textwrap import wrap

from reportlab.pdfgen import canvas

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from fixtures import DOCUMENTS, HEADER


def generate(directory):
    directory.mkdir(exist_ok=True, parents=True)
    for name, (title, clause, _) in DOCUMENTS.items():
        pdf = canvas.Canvas(str(directory / name), invariant=True)
        for page in (1, 2):
            pdf.setFont("Helvetica-Bold", 12)
            pdf.drawString(60, 780, "GOVLEX PODERES  /  DADOS SIMULADOS • SEM VALIDADE JURÍDICA")
            pdf.setFont("Helvetica-Bold", 21)
            pdf.drawString(60, 730, title)
            pdf.setFont("Helvetica", 13)
            pdf.drawString(60, 702, HEADER)
            text = clause if page == 2 else "Exemplo sintético para o hackathon. Consulte a cláusula na página 2."
            for i, line in enumerate(wrap(text, 77)):
                pdf.drawString(60, 651 - 21 * i, line)
            pdf.drawRightString(530, 65, f"{page} / 2")
            pdf.showPage()
        pdf.save()


if __name__ == "__main__":
    generate(Path(sys.argv[1] if len(sys.argv) > 1 else "demo-docs"))
