"""Build a transparent case-study report from the supplied Punjab result bundle."""
from pathlib import Path

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_ALIGN_VERTICAL
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor


ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "punjab_results"
RAW = RESULTS / "01_Raw_Prediction_GeoTIFF"
FIGS = RESULTS / "03_PNG_Visualizations"
OUT = ROOT / "outputs" / "Punjab_Flood_2025_Case_Study.docx"

BLUE = "17365D"
LIGHT_BLUE = "EAF2F8"
GREY = "D9E2F3"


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
        tag = "w:" + edge
        element = node.find(qn(tag))
        if element is None:
            element = OxmlElement(tag)
            node.append(element)
        element.set(qn("w:val"), "single")
        element.set(qn("w:sz"), "4")
        element.set(qn("w:color"), "D9D9D9")


def set_cell_text(cell, text, bold=False, color=None, size=9):
    p = cell.paragraphs[0]
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_after = Pt(2)
    p.paragraph_format.space_before = Pt(2)
    r = p.add_run(str(text))
    r.bold = bold
    r.font.size = Pt(size)
    if color:
        r.font.color.rgb = RGBColor.from_string(color)
    cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER


def add_caption(doc, text):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_after = Pt(8)
    r = p.add_run(text)
    r.italic = True
    r.font.size = Pt(8.5)


def add_body(doc, text):
    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(7)
    p.paragraph_format.line_spacing = 1.13
    p.add_run(text)
    return p


def add_heading(doc, text, level=1):
    p = doc.add_paragraph(style=f"Heading {level}")
    p.paragraph_format.space_before = Pt(13 if level == 1 else 8)
    p.paragraph_format.space_after = Pt(5)
    p.add_run(text)
    return p


def main():
    OUT.parent.mkdir(parents=True, exist_ok=True)
    doc = Document()
    section = doc.sections[0]
    section.top_margin, section.bottom_margin = Inches(.68), Inches(.65)
    section.left_margin, section.right_margin = Inches(.75), Inches(.75)

    normal = doc.styles["Normal"]
    normal.font.name, normal.font.size = "Aptos", Pt(10)
    normal._element.rPr.rFonts.set(qn("w:ascii"), "Aptos")
    normal._element.rPr.rFonts.set(qn("w:hAnsi"), "Aptos")
    for style_name in ("Title", "Heading 1", "Heading 2"):
        style = doc.styles[style_name]
        style.font.name = "Aptos Display" if style_name == "Title" else "Aptos"
        style.font.color.rgb = RGBColor(0, 0, 0)
    doc.styles["Title"].font.size = Pt(22)
    doc.styles["Heading 1"].font.size = Pt(14)
    doc.styles["Heading 2"].font.size = Pt(11.5)

    title = doc.add_paragraph(style="Title")
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title.add_run("Punjab Flood 2025 Case Study")
    sub = doc.add_paragraph()
    sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
    sub.paragraph_format.space_after = Pt(14)
    r = sub.add_run("External inference analysis for Amritsar and Gurdaspur using U Net Sentinel 1 and Prithvi Sentinel 2 outputs")
    r.italic, r.font.size = True, Pt(11)

    add_heading(doc, "Abstract")
    add_body(doc, "This case study audits four supplied flood prediction products for Amritsar and Gurdaspur during the 2025 Punjab flood: U Net applied to Sentinel 1 SAR and Prithvi applied to Sentinel 2 imagery. The U Net result sheets report flood shares of 13.10% for Amritsar and 12.32% for Gurdaspur, measured over the complete raster. The Prithvi sheets report 80.87% and 70.12%, respectively, measured only over the valid Sentinel 2 footprint. The scenes show river corridor and water body responses in the SAR results, while the optical outputs are much more extensive and are affected by differing valid coverage, especially in Gurdaspur. No independent reference mask, field survey, or NRSC raster label is present in the supplied bundle. Consequently, this report does not claim IoU, F1, precision, recall, or ground truth accuracy. The results are useful as an external qualitative inference case study and as a diagnostic of model disagreement, not as a validated district inundation estimate.")
    add_body(doc, "The most defensible operational implication is to use the outputs as a screening layer: prioritize SAR-detected riverine corridors for rapid review, inspect optical high-response zones against independent imagery, and complete a georeferenced comparison against the NRSC ISRO 31 August 2025 inundation map or field-validated labels before using the masks for impact totals or response allocation.")

    add_heading(doc, "1 Study context and evidence base")
    add_body(doc, "The analysis concerns the August to September 2025 Punjab flood context. Government reporting documented flood impacts in both districts, including visits to flood-affected locations in Amritsar and Gurdaspur and reports of submerged agricultural fields. ICAR later identified Gurdaspur among the most severely affected districts and reported major agricultural inundation and silt deposition. These reports establish the event context; they are not pixel-level labels for the supplied prediction rasters.")
    add_body(doc, "The case study uses the supplied punjab_results package. It contains four single-band georeferenced binary prediction GeoTIFFs, four RGB overlay GeoTIFFs, and four report-ready PNG panels. The raw predictions share a nominal 10 m grid in EPSG 32644 within each district-model pair. The package does not contain a raster named as ground truth, reference, NRSC, label, or field survey. It also does not record the acquisition timestamp, cloud mask, training checkpoint, decision threshold, or an independent validation layer.")

    add_heading(doc, "2 Methods and validation boundary")
    add_body(doc, "The supplied binary masks were reviewed with their accompanying Sentinel 1 and Sentinel 2 visualization panels. Reported flood shares were transcribed from test_results.txt. A secondary inter-model overlay diagnostic was calculated by treating positive values in the two supplied masks as flood and comparing their co-located pixels. This is a measure of model agreement only. It is not a comparison with truth, because both inputs are model predictions and they have different sensors, valid footprints, and likely acquisition conditions.")
    add_body(doc, "A quantitative ground truth evaluation would require a dated, independently produced flood reference mapped to a binary GeoTIFF or vector layer, alignment to a common CRS and grid, an explicit overlap mask, and a declared handling of nodata. The standard metrics would then be flood IoU = TP divided by TP plus FP plus FN, and F1 = 2TP divided by 2TP plus FP plus FN. This study deliberately does not manufacture those metrics from two predictions.")

    add_heading(doc, "3 Prediction results")
    table = doc.add_table(rows=1, cols=5)
    table.autofit = False
    widths = [1.05, 1.00, 1.15, 1.25, 2.05]
    for cell, text, width in zip(table.rows[0].cells, ["District", "Model", "Sensor", "Reported flood share", "Denominator and interpretation"], widths):
        cell.width = Inches(width); shade(cell, BLUE); set_cell_text(cell, text, True, "FFFFFF", 8.5)
    rows = [
        ("Amritsar", "U Net", "Sentinel 1", "13.10%", "Complete raster; directly interpretable as a scene-level share."),
        ("Gurdaspur", "U Net", "Sentinel 1", "12.32%", "Complete raster; directly interpretable as a scene-level share."),
        ("Amritsar", "Prithvi", "Sentinel 2", "80.87%", "Valid optical footprint only; not comparable to the complete-raster U Net percentage."),
        ("Gurdaspur", "Prithvi", "Sentinel 2", "70.12%", "Valid optical footprint only; visible narrow coverage strongly limits scene-wide interpretation."),
    ]
    for idx, row in enumerate(rows):
        cells = table.add_row().cells
        for cell, text, width in zip(cells, row, widths):
            cell.width = Inches(width)
            if idx % 2 == 0: shade(cell, LIGHT_BLUE)
            set_cell_text(cell, text, size=8.3)
    borders(table)
    add_caption(doc, "Table 1. Reported prediction shares from the supplied result sheet. Denominators differ between sensor branches.")
    add_body(doc, "The U Net panels show concentrated responses along visually evident river or channel corridors in both districts. In Amritsar, the dominant response follows a sinuous northern corridor; in Gurdaspur, it is concentrated around the channel network and a large eastern water-connected feature. These spatially coherent patterns are plausible locations for flood-water screening, but they do not distinguish seasonal water, wet soil, shadow, radar geometry, or flood water without external evidence.")
    add_body(doc, "The Prithvi panels contain substantially broader positive regions. For Amritsar, the overlay covers most of the valid optical footprint. For Gurdaspur, the valid optical data occupy only a narrow vertical strip within a large scene frame; the 70.12% value therefore cannot be interpreted as 70.12% of Gurdaspur or of the full raster. The sharp difference in coverage and prevalence is a domain or preprocessing warning that must be resolved before a sensor-fusion conclusion is made.")

    add_heading(doc, "4 Inter model agreement diagnostic")
    table = doc.add_table(rows=1, cols=6)
    table.autofit = False
    widths = [1.0, 1.05, 1.05, 1.1, 1.1, 1.2]
    headers = ["District", "Shared flood pixels", "Union flood pixels", "Agreement IoU", "U Net flood covered by Prithvi", "Prithvi flood covered by U Net"]
    for cell, text, width in zip(table.rows[0].cells, headers, widths):
        cell.width = Inches(width); shade(cell, BLUE); set_cell_text(cell, text, True, "FFFFFF", 7.8)
    agreement = [
        ("Amritsar", "1,250,922", "38,307,044", "3.27%", "14.46%", "4.05%"),
        ("Gurdaspur", "289,744", "13,741,512", "2.11%", "3.16%", "5.95%"),
    ]
    for idx, row in enumerate(agreement):
        cells = table.add_row().cells
        for cell, text, width in zip(cells, row, widths):
            cell.width = Inches(width)
            if idx % 2 == 0: shade(cell, LIGHT_BLUE)
            set_cell_text(cell, text, size=8.1)
    borders(table)
    add_caption(doc, "Table 2. Inter-model binary-mask overlap, calculated from the supplied co-located rasters. This is not ground truth validation.")
    add_body(doc, "The two models overlap very little when their supplied positive masks are compared directly: 3.27% agreement IoU in Amritsar and 2.11% in Gurdaspur. Low agreement is expected when SAR and optical data differ in acquisition date, sensitivity, cloud and nodata masking, preprocessing, or classification threshold. The result shows that the branches should not be averaged or used interchangeably without calibration. It does not identify which model is correct.")

    add_heading(doc, "5 Visual case study figures")
    figure_list = [
        ("Amritsar UNet S1", FIGS / "Amritsar_UNet_S1_Result.png", "SAR-based input, binary response, and overlay. The response follows a prominent northern channel corridor."),
        ("Amritsar Prithvi S2", FIGS / "Amritsar_Prithvi_S2_Result.png", "Optical input, binary response, and overlay. Widespread response requires independent checking before it is interpreted as inundation extent."),
        ("Gurdaspur UNet S1", FIGS / "Gurdaspur_UNet_S1_Result.png", "SAR-based response is spatially concentrated near channel and water-connected features."),
        ("Gurdaspur Prithvi S2", FIGS / "Gurdaspur_Prithvi_S2_Result.png", "The valid Sentinel 2 footprint is visibly narrow, so its percentage is coverage-conditional."),
    ]
    for title_text, image_path, caption in figure_list:
        add_heading(doc, title_text, 2)
        doc.add_picture(str(image_path), width=Inches(6.45))
        add_caption(doc, f"Figure {figure_list.index((title_text, image_path, caption)) + 2}. {caption}")

    add_heading(doc, "6 Impact interpretation")
    add_body(doc, "The model outputs are relevant to impact assessment because they identify corridors and locations that can be cross-checked against settlements, roads, cropland, and emergency reports. The event context supports this use: official reporting describes flooded fields and crop loss in the Amritsar and Gurdaspur area, while ICAR documents extensive agricultural impacts in Gurdaspur. However, no population, road, crop, damage, or facility layer was supplied with this bundle. The present masks therefore cannot support claims about people affected, roads cut, crop area lost, or rescue priority at pixel, village, or district level.")
    add_body(doc, "For operational use, the U Net SAR outputs offer a practical all-weather candidate layer for riverine inspection. The Prithvi outputs may provide complementary optical evidence where clouds and valid-data coverage permit, but the broad positive fractions and the Gurdaspur coverage strip indicate that cloud, nodata, band scaling, and threshold checks are mandatory. Impact analysis should be restricted to flood areas confirmed by an independent reference or high-confidence sensor agreement after those checks.")

    add_heading(doc, "7 Limitations and validation plan")
    limitations = [
        "No independent ground-truth or reference inundation raster was supplied. Numerical accuracy metrics are not reported.",
        "No acquisition times are available, so temporal mismatch between Sentinel 1, Sentinel 2, and the reference event cannot be assessed.",
        "The Prithvi shares use a valid-footprint denominator whereas U Net shares use the complete raster; direct percentage comparison is invalid.",
        "The Gurdaspur Sentinel 2 visualization exposes a narrow valid strip, making district-scale interpretation especially unsafe.",
        "The supplied CRS metadata use EPSG 32644 with unexpected negative easting coordinates. The geolocation should be verified against the original export before external overlay.",
    ]
    for item in limitations:
        p = doc.add_paragraph(style="List Bullet")
        p.paragraph_format.space_after = Pt(3)
        p.add_run(item)
    add_body(doc, "Recommended validation procedure: (1) obtain the official NRSC ISRO 31 August 2025 Punjab inundation product as a georeferenced layer, or digitize its flood polygons with documented uncertainty; (2) export model masks with confirmed source CRS, bounds, dates, and nodata semantics; (3) reproject predictions to the reference grid using nearest-neighbour resampling; (4) score only common valid pixels; (5) report IoU, F1, precision, recall, confusion counts, date mismatch, and a TP FP FN overlay separately for each district; and (6) compare results with field reports where available. This will convert the current external inference case study into a reproducible external-reference evaluation.")

    add_heading(doc, "8 Conclusion")
    add_body(doc, "The supplied results demonstrate that both model branches produce spatially structured flood-response masks for Amritsar and Gurdaspur, with SAR outputs emphasizing channel-associated features and optical outputs producing much more extensive positive areas. The models disagree strongly, and their reported percentages have incompatible denominators. The evidence supports qualitative use and investigation, not a ground-truth accuracy claim or district impact quantification. An aligned NRSC ISRO reference layer and verified original georeferencing are the next essential inputs for a defensible accuracy comparison.")

    add_heading(doc, "References")
    refs = [
        "National Remote Sensing Centre. 2025. Flood Inundation Areas in Parts of Kapurthala, Amritsar and Gurdaspur Districts, Punjab State. RISAT 1A MRS, 31 August 2025. Map 2025 FL PB 05 31082025. https://ndem.nrsc.gov.in/documents/Disaster_Document/2025/PB/pbflood50dsc31082025_1800hrs/pbflood50dsc31082025_1800hrs_map.pdf",
        "Press Information Bureau, Government of India. 2025. Union Agriculture Minister Shri Shivraj Singh Chouhan visits flood affected areas of Punjab. Release 2163906, 4 September 2025. https://www.pib.gov.in/PressReleasePage.aspx?PRID=2163906",
        "Indian Council of Agricultural Research. 2025. Silted Lands United Hands Farmers Unite to Rebuild Flood Affected Agriculture in Punjab. https://icar.gov.in/en/silted-lands-united-hands-farmers-unite-rebuild-flood-affected-agriculture-punjab",
        "Project result bundle. 2026. punjab_results: raw prediction GeoTIFFs, visual overlays, and test_results.txt supplied for this analysis.",
    ]
    for ref in refs:
        p = doc.add_paragraph()
        p.paragraph_format.left_indent = Inches(.22)
        p.paragraph_format.first_line_indent = Inches(-.22)
        p.paragraph_format.space_after = Pt(4)
        r = p.add_run(ref)
        r.font.size = Pt(8.7)

    footer = section.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    footer.add_run("Punjab Flood 2025 Case Study | External inference analysis")
    footer.runs[0].font.size = Pt(8)
    doc.save(OUT)
    print(OUT)


if __name__ == "__main__":
    main()
