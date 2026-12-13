"""Regenerate the synthetic sample files in samples/ (all content is fictional)."""

from __future__ import annotations

import subprocess
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "samples"

SOP_PAGE1 = [
    ("h", "Acme Field Services - SOP-RET-004"),
    ("h", "Equipment Return Procedure"),
    ("p", "Purpose: this procedure describes how returned field equipment is received, inspected and either "
          "restocked, repaired or scrapped. It applies to all regional depots."),
    ("p", "Roles: Customer Service, Warehouse Clerk, Quality Inspector, Finance."),
    ("h", "Procedure"),
    ("s", "1. Customer Service: Receive the return request from the customer."),
    ("s", "2. Customer Service: Check whether the item is under warranty. If the item is not under warranty, "
          "send a repair quotation to the customer and end the process."),
    ("s", "3. Customer Service: Issue a return authorization number (RMA)."),
    ("s", "4. Warehouse Clerk: Receive the returned equipment and log the RMA in the inventory system."),
]
SOP_PAGE2 = [
    ("s", "5. Quality Inspector: Inspect the returned equipment for damage and function."),
    ("s", "6. Quality Inspector: Decide whether the unit is repairable. If the unit is repairable, send it to the "
          "repair workshop and return to step 5 after repair. Otherwise, scrap the unit and record the disposal."),
    ("s", "7. Finance: Issue a credit note to the customer."),
    ("s", "8. Customer Service: Notify the customer that the return is closed."),
    ("p", "Note: steps 5 and 6 must be completed within 3 working days of receipt."),
]


def make_pdf(path: Path) -> None:
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer

    ss = getSampleStyleSheet()
    story = []
    for page in (SOP_PAGE1, SOP_PAGE2):
        for kind, text in page:
            style = ss["Heading2"] if kind == "h" else ss["BodyText"]
            story += [Paragraph(text, style), Spacer(1, 6)]
        story.append(PageBreak())
    SimpleDocTemplate(str(path), pagesize=A4, title="Equipment Return SOP").build(story[:-1])


def make_docx(path: Path) -> None:
    import docx

    d = docx.Document()
    d.add_heading("Purchase Request Approval", level=1)
    d.add_paragraph("This guideline covers internal purchase requests for goods and services.")
    for line in [
        "1. Requester: Submit a purchase request in the procurement portal.",
        "2. Line Manager: Review the request for business need. If the request is rejected, notify the requester and end the process.",
        "3. Procurement: Check whether the amount exceeds 10,000 EUR. If it exceeds 10,000 EUR, obtain three supplier quotes. Otherwise, select the preferred supplier.",
        "4. Procurement: Create the purchase order.",
        "5. Finance: Commit the budget for the purchase order.",
        "6. Requester: Confirm receipt of the goods or services.",
    ]:
        d.add_paragraph(line)
    d.save(str(path))


def make_csv(path: Path) -> None:
    path.write_text(
        "Step,Activity,Role,Next\n"
        "1,Receive customer order,Sales,2\n"
        "2,Is the item in stock?,Warehouse,3 (yes); 5 (no)\n"
        "3,Pick and pack items,Warehouse,4\n"
        "4,Ship order and send tracking number,Logistics,end\n"
        "5,Place backorder with supplier,Purchasing,6\n"
        "6,Inform customer about delay,Sales,3\n",
        encoding="utf-8",
    )


def make_txt(path: Path) -> None:
    path.write_text(
        "Employee onboarding checklist (HR)\n\n"
        "- HR: Send the offer letter and collect the signed contract.\n"
        "- IT: Create user accounts and prepare the laptop.\n"
        "- Facilities: Issue the access badge.\n"
        "- Manager: Hold the first-day welcome meeting.\n"
        "- HR: Schedule the 30-day check-in.\n",
        encoding="utf-8",
    )


def make_png(path: Path) -> None:
    dot = (
        'digraph G { rankdir=TB; node [fontname="Helvetica", shape=box, style=rounded];'
        'a [label="Start", shape=oval]; b [label="Receive incident ticket"]; c [label="Is it critical?", shape=diamond];'
        'd [label="Page on-call engineer"]; e [label="Add to support queue"]; f [label="Resolve and close ticket"]; g [label="End", shape=oval];'
        'a->b->c; c->d [label="yes"]; c->e [label="no"]; d->f; e->f; f->g; }'
    )
    path.write_bytes(subprocess.run(["dot", "-Tpng", "-Gdpi=110"], input=dot.encode(), capture_output=True, check=True).stdout)


def make_blueprint(pdf_path: Path, png_path: Path) -> None:
    """Synthetic inspection-cell floor plan: stations, conveyors and material-flow arrows."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.pdfgen import canvas

    W, H = landscape(A4)
    c = canvas.Canvas(str(pdf_path), pagesize=(W, H))
    c.setTitle("Inspection cell layout IC-2 (synthetic)")
    blue, line = colors.HexColor("#0B3D91"), colors.HexColor("#E8F0FF")
    c.setFillColor(blue)
    c.rect(0, 0, W, H, fill=1, stroke=0)
    c.setStrokeColor(colors.HexColor("#2F5DB3"))
    c.setLineWidth(0.3)
    for x in range(0, int(W), 20):
        c.line(x, 0, x, H)
    for y in range(0, int(H), 20):
        c.line(0, y, W, y)
    c.setStrokeColor(line)
    c.setFillColor(line)
    c.setLineWidth(2)
    c.rect(30, 30, W - 60, H - 60)  # building outline
    c.setFont("Helvetica-Bold", 16)
    c.drawString(45, H - 58, "INSPECTION CELL IC-2  -  FLOOR LAYOUT")
    c.setFont("Helvetica", 9)
    c.drawString(45, H - 72, "Synthetic drawing for ProcessAI Studio demos. Not to scale.")

    stations = {
        1: (70, 330, "1  RECEIVING DOCK", "Unload pallets, scan delivery note"),
        2: (250, 330, "2  VISUAL INSPECTION", "Check surface defects"),
        3: (430, 330, "3  CMM MEASUREMENT", "Measure critical dimensions"),
        4: (610, 400, "4  PACKING", "Label and pack passed parts"),
        5: (610, 200, "5  REWORK BENCH", "Repair failed parts"),
        6: (430, 110, "6  QUARANTINE CAGE", "Hold scrap for MRB review"),
    }
    c.setLineWidth(1.5)
    for _n, (x, y, title, sub) in stations.items():
        c.setFillColor(blue)
        c.rect(x, y, 150, 80, fill=1, stroke=1)
        c.setFillColor(line)
        c.setFont("Helvetica-Bold", 10)
        c.drawString(x + 8, y + 58, title)
        c.setFont("Helvetica", 8)
        c.drawString(x + 8, y + 42, sub)

    def arrow(x1, y1, x2, y2, label="", dx=4, dy=5):
        import math
        c.setLineWidth(2)
        c.line(x1, y1, x2, y2)
        ang = math.atan2(y2 - y1, x2 - x1)
        for d in (2.6, -2.6):
            c.line(x2, y2, x2 - 10 * math.cos(ang + d / 6), y2 - 10 * math.sin(ang + d / 6))
        if label:
            c.setFont("Helvetica-Oblique", 8)
            c.drawString((x1 + x2) / 2 + dx, (y1 + y2) / 2 + dy, label)

    arrow(220, 370, 250, 370)
    arrow(400, 370, 430, 370)
    arrow(580, 390, 610, 440, "PASS", dx=-30, dy=4)
    arrow(540, 330, 610, 260, "FAIL", dx=8, dy=0)
    arrow(610, 220, 400, 335, "after rework, back to 2")
    arrow(640, 200, 584, 160, "SCRAP", dx=6, dy=-2)
    arrow(685, 480, 685, 520, "to shipping", dx=8, dy=-4)
    c.setFillColor(line)
    c.circle(685, 525, 3, fill=1)
    # title block / notes
    c.setLineWidth(1)
    c.rect(W - 260, 40, 220, 110)
    c.setFont("Helvetica-Bold", 9)
    c.drawString(W - 252, 135, "NOTES")
    c.setFont("Helvetica", 7.5)
    for i, t in enumerate([
        "Arrows show MATERIAL FLOW of parts (conveyors C1, C2).",
        "Gate after station 3: PASS to packing, FAIL to rework.",
        "Unrepairable parts go to quarantine (6).",
        "Drawing IC-2 rev B  |  Scale: none  |  Sheet 1/1",
    ]):
        c.drawString(W - 252, 120 - i * 14, t)
    c.save()

    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(str(pdf_path))
    pdf[0].render(scale=1.6).to_pil().save(png_path)
    pdf.close()


def make_scanned(src_pdf: Path, path: Path) -> None:
    """A 'scanned' copy of the SOP: pages rendered to slightly tilted, grey, noisy images with no text layer."""
    import random

    import pypdfium2 as pdfium
    from PIL import Image, ImageFilter

    rng = random.Random(7)
    pages = []
    for page in pdfium.PdfDocument(str(src_pdf)):
        im = page.render(scale=200 / 72).to_pil().convert("L")
        im = im.rotate(0.6, resample=Image.BICUBIC, expand=False, fillcolor=255).filter(ImageFilter.GaussianBlur(0.6))
        px = im.load()
        for _ in range(im.width * im.height // 400):  # speckle noise
            px[rng.randrange(im.width), rng.randrange(im.height)] = rng.choice((0, 90, 170))
        pages.append(im.point(lambda v: min(255, int(v * 0.93 + 12))).convert("RGB"))
    pages[0].save(path, "PDF", resolution=200, save_all=True, append_images=pages[1:])


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    make_pdf(OUT / "equipment_return_sop.pdf")
    make_docx(OUT / "purchase_request_policy.docx")
    make_csv(OUT / "order_fulfilment_routes.csv")
    make_txt(OUT / "employee_onboarding.txt")
    make_png(OUT / "incident_triage_flowchart.png")
    make_blueprint(OUT / "inspection_cell_blueprint.pdf", OUT / "inspection_cell_blueprint.png")
    make_scanned(OUT / "equipment_return_sop.pdf", OUT / "equipment_return_sop_scanned.pdf")
    print("samples written to", OUT)
