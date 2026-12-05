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
     "GovLex Poderes conecta o documento certo ao ato certo, na data certa.",
     ("APTO   Os poderes foram demonstrados no acervo.",
      "REVISÃO   Há conflito ou falta evidência indispensável.",
      "BLOQUEAR   O ato ou o valor excede os poderes documentados."),
     "O motor decide. A IA consulta o motor e explica. O jurídico mantém a decisão final."),
    ("03 / O FLUXO", "Cada conclusão volta à fonte.",
     "PDF  >  fatos com proveniência  >  regras de vigência  >  IA com evidência",
     ("S3 versionado + Lambda capturam o PDF e o texto por página.",
      "DynamoDB liga empresa, minuta, procuração e administração vigente.",
      "Bedrock consulta a ferramenta check_signing_authority em execução."),
     "Cada evidência aponta para o PDF, página, trecho, SHA-256 e momento de coleta."),
    ("04 / A PROVA", "Um PDF muda o resultado.",
     "Mesmo contrato de R$ 400 mil, mesma Helena, outra administração vigente.",
     ("ANTES   APTO: a procuração P-017 cobre até R$ 500 mil.",
      "DEPOIS   PEDIR REVISÃO: Lia substitui Raul; abra a alteração na página 2.",
      "CONTROLES   R$ 600 mil é bloqueado; sem procuração, há lacuna."),
     "Limitação: a troca do administrador não revoga a procuração por si só. Revisão é humana."),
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
