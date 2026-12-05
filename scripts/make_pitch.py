from pathlib import Path
from textwrap import wrap

from reportlab import rl_config
from reportlab.lib.colors import HexColor
from reportlab.pdfgen.canvas import Canvas

SLIDES = [
    ("01 / A DOR", "Quem pode assinar isto?",
     "Às 16h50, o jurídico tem a minuta pronta e ainda precisa cruzar três PDFs.",
     ("Contrato social: quem podia outorgar?", "Procuração: qual ato, limite e vigência?",
      "Minuta: quem assina, quanto e quando?"),
     "Errar pode significar enviar uma minuta sem poderes demonstrados ou refazer o trâmite."),
    ("02 / A SOLUÇÃO", "Verifique antes de enviar.",
     "Abra um dossiê por CNPJ. Anexe os próprios PDFs e valide a extração.",
     ("APTO   Os poderes foram demonstrados no acervo confirmado.",
      "REVISÃO   Há conflito, documento pendente ou falta evidência.",
      "BLOQUEAR   O ato ou o valor excede os poderes documentados."),
     "Só fatos confirmados pelo jurídico entram no motor. A IA consulta a decisão e explica."),
    ("03 / O FLUXO", "Cada conclusão volta à fonte.",
     "PDFs + QSA público  >  revisão humana  >  regras  >  linha do tempo e laudo",
     ("Bedrock sugere tipo, CNPJ e fatos; o analista confere a cláusula na página.",
      "O motor cruza poderes e vigência. Divergências com o QSA pedem revisão.",
      "O laudo registra veredito, fonte, hash, data e revisor."),
     "O QSA é uma fotografia cadastral, não uma prova isolada de representação."),
    ("04 / A PROVA", "Um PDF muda o resultado.",
     "Novos PDFs entram no dossiê; só um documento revisado altera os fatos da decisão.",
     ("ANTES   APTO: a minuta de R$ 540 mil está no limite de R$ 720 mil.",
      "DEPOIS   PEDIR REVISÃO: a alteração confirmada substitui o outorgante.",
      "PROVA   Abra a cláusula, confira a linha do tempo e baixe o laudo."),
     "Limitação: a troca de administrador não revoga a procuração por si só."),
]


def build(path):
    rl_config.useA85 = 0
    pdf = Canvas(str(path), pagesize=(960, 540), invariant=True)
    pdf.setTitle("GovLex Poderes — pitch da equipe GovFlex")
    for tag, title, intro, points, note in SLIDES:
        pdf.setFillColor(HexColor("#241c29"))
        pdf.rect(0, 0, 960, 540, stroke=0, fill=1)
        pdf.setFillColor(HexColor("#ffadc4"))
        pdf.setFont("Helvetica-Bold", 13)
        pdf.drawString(55, 482, tag)
        pdf.setFillColor(HexColor("#fff8fb"))
        pdf.setFont("Times-Roman", 55)
        pdf.drawString(53, 404, title)
        pdf.setFont("Helvetica", 18)
        for i, line in enumerate(wrap(intro, 82)):
            pdf.drawString(56, 356 - 23 * i, line)
        for i, point in enumerate(points):
            y = 272 - 50 * i
            pdf.setFillColor(HexColor("#493247"))
            pdf.roundRect(55, y - 12, 850, 38, 7, stroke=0, fill=1)
            pdf.setFillColor(HexColor("#fff8fb"))
            pdf.setFont("Helvetica", 17)
            pdf.drawString(70, y, point)
        pdf.setFont("Helvetica", 14)
        pdf.setFillColor(HexColor("#ffadc4"))
        for i, line in enumerate(wrap(note, 100)):
            pdf.drawString(55, 96 - 18 * i, line)
        pdf.setStrokeColor(HexColor("#584054"))
        pdf.line(55, 53, 905, 53)
        pdf.setFont("Helvetica-Bold", 11)
        pdf.drawString(55, 30, "GOVLEX PODERES  /  EQUIPE GOVFLEX")
        pdf.drawRightString(905, 30, "SANFRAN iLAB  /  DADOS SIMULADOS")
        pdf.showPage()
    pdf.save()


if __name__ == "__main__":
    build(Path("docs/pitch.pdf"))
