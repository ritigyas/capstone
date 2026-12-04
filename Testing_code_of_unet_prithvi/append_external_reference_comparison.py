"""Append an external-source and model-comparison appendix to the Punjab case study."""
from pathlib import Path

from docx import Document
from docx.enum.table import WD_ALIGN_VERTICAL
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor


ROOT = Path(__file__).resolve().parent.parent
DOCX = ROOT / "outputs" / "Punjab_Flood_2025_Case_Study.docx"
NRSC_MAP = ROOT / "outputs" / "nrsc_reference_render" / "nrsc-1.png"

BLUE = "17365D"
LIGHT_BLUE = "EAF2F8"


def shade(cell, fill):
    tc_pr = cell._tc.get_or_add_tcPr()
    node = OxmlElement("w:shd")
    node.set(qn("w:fill"), fill)
    tc_pr.append(node)


def borders(table):
    table_pr = table._tbl.tblPr
    node = table_pr.first_child_found_in("w:tblBorders")
    if node is None:
        node = OxmlElement("w:tblBorders")
        table_pr.append(node)
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        element = node.find(qn("w:" + edge))
        if element is None:
            element = OxmlElement("w:" + edge)
            node.append(element)
        element.set(qn("w:val"), "single")
        element.set(qn("w:sz"), "4")
        element.set(qn("w:color"), "D9D9D9")


def cell_text(cell, value, bold=False, color=None, size=8.2):
    p = cell.paragraphs[0]
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(2)
    p.paragraph_format.space_after = Pt(2)
    run = p.add_run(value)
    run.bold = bold
    run.font.size = Pt(size)
    if color:
        run.font.color.rgb = RGBColor.from_string(color)
    cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER


def body(doc, text):
    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(7)
    p.paragraph_format.line_spacing = 1.12
    p.add_run(text)


def caption(doc, text):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_after = Pt(7)
    run = p.add_run(text)
    run.italic = True
    run.font.size = Pt(8.5)


def main():
    if not DOCX.is_file() or not NRSC_MAP.is_file():
        raise FileNotFoundError("Create the case-study document and render the NRSC map before running this appendix step.")
    doc = Document(DOCX)
    doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
    h = doc.add_paragraph(style="Heading 1")
    h.add_run("Appendix A External Source Comparison")
    body(doc, "Independent event reference. NRSC ISRO rapid mapping Map 2025 FL PB 05 31082025 identifies flood inundation or standing water in parts of Amritsar and Gurdaspur from RISAT 1A MRS data acquired on 31 August 2025 at 18:00 IST. It maps a spatially discontinuous but strongly river and channel associated pattern. The agency states that the product is preliminary rapid mapping and that no ground verification was conducted. It is therefore an independent satellite reference for qualitative corroboration, not field ground truth.")
    doc.add_picture(str(NRSC_MAP), width=Inches(6.45))
    caption(doc, "Figure A1. NRSC ISRO official flood-inundation rapid map for parts of Amritsar and Gurdaspur, based on RISAT 1A MRS data of 31 August 2025. Red indicates mapped flood inundation. Source: NRSC ISRO Map 2025 FL PB 05 31082025.")
    body(doc, "Qualitative comparison. The NRSC reference depicts inundation as clusters and linear features concentrated near river corridors, rather than a uniform district-wide surface. The supplied U-Net Sentinel 1 masks also emphasize connected channel and water-associated features in both districts. This is qualitative spatial concordance, especially in the overall morphology of the response. The Prithvi Sentinel 2 masks are much more extensive within their valid footprints; the Amritsar optical mask is broadly positive, and the Gurdaspur panel has a narrow valid-data strip. These patterns require cloud, nodata, threshold, and acquisition-date checks before they can be interpreted as inundation extent.")

    h = doc.add_paragraph(style="Heading 2")
    h.add_run("External evidence and permissible claim")
    table = doc.add_table(rows=1, cols=4)
    table.autofit = False
    widths = [1.25, 1.2, 2.1, 1.9]
    headers = ["Source", "Date and basis", "What it supports", "What it does not support"]
    for cell, text, width in zip(table.rows[0].cells, headers, widths):
        cell.width = Inches(width); shade(cell, BLUE); cell_text(cell, text, True, "FFFFFF", 8)
    rows = [
        ("NRSC ISRO map", "31 Aug 2025; RISAT 1A MRS", "External satellite confirmation of mapped inundation clusters and corridor pattern in parts of both districts.", "Field ground truth or numerical accuracy claim; map states no ground verification."),
        ("PIB release", "4 Sep 2025; government field visit", "Flood-affected locations and submerged agricultural fields in Amritsar and Gurdaspur event context.", "Pixel-level flood labels or mapped extent."),
        ("ICAR report", "Post-event agricultural assessment", "Gurdaspur agricultural impact and recovery context.", "A model reference mask or a metric denominator."),
    ]
    for i, row in enumerate(rows):
        cells = table.add_row().cells
        for cell, text, width in zip(cells, row, widths):
            cell.width = Inches(width)
            if i % 2 == 0: shade(cell, LIGHT_BLUE)
            cell_text(cell, text, size=7.8)
    borders(table)
    caption(doc, "Table A1. Evidence hierarchy for the external comparison. Only an aligned reference raster can support pixel metrics.")

    h = doc.add_paragraph(style="Heading 2")
    h.add_run("U Net and Prithvi comparison")
    table = doc.add_table(rows=1, cols=4)
    table.autofit = False
    widths = [1.35, 1.8, 1.8, 1.5]
    headers = ["Criterion", "U Net Sentinel 1", "Prithvi Sentinel 2", "Interpretation"]
    for cell, text, width in zip(table.rows[0].cells, headers, widths):
        cell.width = Inches(width); shade(cell, BLUE); cell_text(cell, text, True, "FFFFFF", 8)
    rows = [
        ("Reported flood share", "Amritsar 13.10%; Gurdaspur 12.32%; complete raster.", "Amritsar 80.87%; Gurdaspur 70.12%; valid Sentinel 2 footprint only.", "Do not compare percentages as model accuracy or district extent."),
        ("Spatial form", "Concentrated connected responses near channels and water-associated features.", "Broad positive response; Gurdaspur valid area is a narrow strip.", "U Net is qualitatively more consistent with NRSC corridor and cluster morphology."),
        ("Inter-model overlap", "14.46% of Amritsar U Net positive pixels and 3.16% of Gurdaspur pixels overlap Prithvi.", "Only 4.05% of Amritsar and 5.95% of Gurdaspur Prithvi positives overlap U Net.", "Direct binary-mask IoU: 3.27% Amritsar; 2.11% Gurdaspur. This is disagreement, not accuracy."),
        ("Recommended role", "Use as all-weather candidate screening layer pending external-reference scoring.", "Use as complementary optical evidence after valid footprint, cloud, and threshold calibration.", "Neither branch may be declared superior without a common dated reference label."),
    ]
    for i, row in enumerate(rows):
        cells = table.add_row().cells
        for cell, text, width in zip(cells, row, widths):
            cell.width = Inches(width)
            if i % 2 == 0: shade(cell, LIGHT_BLUE)
            cell_text(cell, text, size=7.75)
    borders(table)
    caption(doc, "Table A2. Model comparison and external-source interpretation.")
    body(doc, "Defensible result statement: The official NRSC rapid map independently corroborates that the 2025 event produced flood inundation in parts of Amritsar and Gurdaspur, with a clustered, corridor-associated spatial pattern. The U-Net Sentinel 1 outputs qualitatively resemble that morphology more closely than the supplied Prithvi Sentinel 2 outputs. This is an external qualitative comparison only. It must not be presented as a ground-truth validation, a model ranking, or an IoU or F1 result.")
    body(doc, "To obtain a numerical result, obtain the NRSC vector or raster flood layer, verify the original prediction CRS and timestamps, reconcile nodata and valid-footprint masks, resample both predictions to the reference grid with nearest-neighbour resampling, and then calculate TP, FP, FN, IoU, F1, precision, and recall separately for each district.")
    doc.save(DOCX)
    print(DOCX)


if __name__ == "__main__":
    main()
