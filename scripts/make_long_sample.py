"""Build samples/engineering_change_procedure.pdf: a fictional 9-page procedure with numbered section headings,
numbered steps, tables and hyphenated words. Needs LibreOffice (soffice). Run from the repo folder:
    python scripts/make_long_sample.py
"""

import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt

OUT = Path(__file__).resolve().parents[1] / "samples" / "engineering_change_procedure.pdf"
SECTIONS = ["Change request intake", "Impact analysis", "Change review board", "Implementation planning",
            "Release and effectivity", "Verification and closure"]
ROLES = ["Change Coordinator", "Design Engineer", "Manufacturing Engineer", "Quality Engineer", "Configuration Manager",
         "Purchasing Specialist", "Change Review Board"]
OBJECTS = ["engineering change request", "drawing revision", "bill of materials update", "supplier deviation", "tooling change",
           "work instruction update", "inspection plan change", "software baseline", "packaging specification",
           "material substitution", "routing change", "label artwork", "test procedure", "service manual update",
           "spare parts list", "control plan", "FMEA update", "first article inspection report", "PPAP submission",
           "assembly sequence", "torque specification", "surface finish requirement", "weld procedure", "cable harness layout",
           "firmware release note", "safety data sheet", "customer notification", "obsolescence notice", "cost rollup",
           "effectivity date"]
FILLER = ("The responsible person documents all relevant information in the product lifecycle management system, including "
          "affected part numbers, drawings, bills of materials, supplier documentation, manufacturing instructions and "
          "inspection characteristics, so that downstream organisations can understand the reasoning behind the decision "
          "without additional clarification meetings.")
FILLER = re.sub(r"([a-z]{4})(?=[a-z]{3})", lambda m: m.group(1) + "­", FILLER)  # soft hyphens, like Word


def para(d, text):
    p = d.add_paragraph(text)
    p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY


def main() -> None:
    d = Document()
    hyph = OxmlElement("w:autoHyphenation")
    hyph.set(qn("w:val"), "true")
    d.settings.element.append(hyph)
    d.styles["Normal"].font.size = Pt(11)
    d.add_heading("Engineering Change Management Procedure (ECM-SOP-014)", 0)
    d.add_paragraph("Document owner: PLM Office. Revision C. Applies to all product engineering, manufacturing engineering "
                    "and quality departments at all production sites. All names are fictional.")
    n = 1
    for s_no, sec in enumerate(SECTIONS, start=1):
        d.add_heading(f"{s_no}. {sec}", 1)
        para(d, FILLER * 3)
        for k in range(5):
            role, obj = ROLES[(n * 3) % len(ROLES)], OBJECTS[(n - 1) % len(OBJECTS)]
            if k == 2:
                para(d, f"{n}. The {role} checks whether the {obj} affects form, fit or function. If it does, the part number "
                        f"must be revised and the request goes to the Change Review Board. Otherwise, the revision level is "
                        f"incremented and the process continues with step {n + 1}.")
            else:
                para(d, f"{n}. The {role} reviews the {obj} for completeness, verifies that the affected configuration items, "
                        "inter­change­ability assess­ment and preliminary cost estimate are attached, and records "
                        "the outcome in the change object.")
            n += 1
        t = d.add_table(rows=3, cols=3)
        t.style = "Table Grid"
        rows = [["Role", "Responsibility", "System"], [ROLES[0], "Coordinates the request", "PLM"],
                [ROLES[1], "Updates CAD and drawings", "CAD/PDM"]]
        for i, row in enumerate(rows):
            for j, v in enumerate(row):
                t.cell(i, j).text = v
        for _ in range(4):
            para(d, FILLER)
    d.add_paragraph(f"{n}. The Configuration Manager closes the change notice once all affected items are released.")
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "ecm_sop.docx"
        d.save(src)
        subprocess.run(["soffice", "--headless", "--convert-to", "pdf", "--outdir", tmp, str(src)], check=True,
                       capture_output=True)
        shutil.copy(Path(tmp) / "ecm_sop.pdf", OUT)
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
