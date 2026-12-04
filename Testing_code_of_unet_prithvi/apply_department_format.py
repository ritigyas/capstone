from pathlib import Path
from docx import Document
from docx.shared import Inches, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

ROOT = Path(r"C:\Users\ritig\Desktop\capstone")
SOURCE = ROOT / "output" / "Post_Flood_Disaster_Management_Technical_Report_MidSem.docx"
TARGET = ROOT / "output" / "Post_Flood_Disaster_Management_Technical_Report_MidSem_Formatted.docx"

def set_run_font(run, size=None, bold=None):
    run.font.name = 'Times New Roman'
    rpr = run._element.get_or_add_rPr()
    fonts = rpr.rFonts
    if fonts is None:
        fonts = OxmlElement('w:rFonts'); rpr.insert(0, fonts)
    for attr in ('ascii','hAnsi','eastAsia','cs'):
        fonts.set(qn(f'w:{attr}'), 'Times New Roman')
    if size is not None: run.font.size = Pt(size)
    if bold is not None: run.bold = bold

def replace_text(p, old, new):
    if old in p.text:
        p.clear(); set_run_font(p.add_run(p.text.replace(old,new)))

def page_field(p):
    p.clear()
    begin=OxmlElement('w:fldChar'); begin.set(qn('w:fldCharType'),'begin')
    instr=OxmlElement('w:instrText'); instr.set(qn('xml:space'),'preserve'); instr.text=' PAGE '
    end=OxmlElement('w:fldChar'); end.set(qn('w:fldCharType'),'end')
    p._p.append(begin); p._p.append(instr); p._p.append(end)

def set_table_width(table, total=8309):
    """Rescale prior 6.5-in tables to the A4 page's 5.77-in usable width."""
    grid = table._tbl.tblGrid
    old = [int(col.get(qn('w:w'))) for col in grid.gridCol_lst]
    old_total = sum(old) or 1
    widths = [round(w * total / old_total) for w in old]
    widths[-1] += total - sum(widths)
    tblPr = table._tbl.tblPr
    tblW = tblPr.first_child_found_in('w:tblW')
    if tblW is None:
        tblW = OxmlElement('w:tblW'); tblPr.append(tblW)
    tblW.set(qn('w:w'), str(total)); tblW.set(qn('w:type'),'dxa')
    for col,w in zip(grid.gridCol_lst,widths): col.set(qn('w:w'),str(w))
    for row in table.rows:
        for cell,w in zip(row.cells,widths):
            tcW = cell._tc.get_or_add_tcPr().find(qn('w:tcW'))
            if tcW is not None:
                tcW.set(qn('w:w'),str(w)); tcW.set(qn('w:type'),'dxa')

doc = Document(SOURCE)
for sec in doc.sections:
    sec.page_width = Inches(8.27); sec.page_height = Inches(11.69)
    sec.top_margin = Inches(1); sec.bottom_margin = Inches(1); sec.right_margin = Inches(1); sec.left_margin = Inches(1.5)
    sec.header_distance = Inches(.5); sec.footer_distance = Inches(.5)
    # Department guideline requests bottom-centre pagination; remove non-required running header.
    sec.header.paragraphs[0].clear()
    fp = sec.footer.paragraphs[0]; fp.alignment = WD_ALIGN_PARAGRAPH.CENTER; page_field(fp)

# Global normal/body style.
normal = doc.styles['Normal']
normal.font.name = 'Times New Roman'; normal._element.rPr.rFonts.set(qn('w:ascii'),'Times New Roman'); normal._element.rPr.rFonts.set(qn('w:hAnsi'),'Times New Roman')
normal.font.size = Pt(12); normal.paragraph_format.line_spacing = 1.5; normal.paragraph_format.space_after = Pt(0)
for style_name, size in [('Heading 1',16),('Heading 2',14),('Heading 3',14)]:
    s=doc.styles[style_name]; s.font.name='Times New Roman'; s._element.rPr.rFonts.set(qn('w:ascii'),'Times New Roman'); s._element.rPr.rFonts.set(qn('w:hAnsi'),'Times New Roman'); s.font.size=Pt(size); s.font.bold=True; s.font.color.rgb=None
    s.font.color.rgb=RGBColor(0,0,0); s.paragraph_format.line_spacing=1.5; s.paragraph_format.space_before=Pt(12); s.paragraph_format.space_after=Pt(6)

# Format paragraphs and upgrade IEEE in-text citations where source material is discussed.
additions = {
    'The design is motivated by the supplied research paper, “SAR-Based Flood Detection and Impact Assessment: An Integrated Multi-Source Geospatial Framework.”': 'The design is motivated by the supplied research paper, “SAR-Based Flood Detection and Impact Assessment: An Integrated Multi-Source Geospatial Framework” [7].',
    'The repository contains training scripts and a Django service layer that operationalizes U-Net/Prithvi inference, probability fusion, flood-mask generation, flood-cluster extraction, population impact estimation, DEM-based depth estimation, road pruning, priority scoring, capacitated vehicle routing, and mission-sheet generation.': 'The repository contains training scripts and a Django service layer that operationalizes U-Net/Prithvi inference, probability fusion, flood-mask generation, flood-cluster extraction, population impact estimation, DEM-based depth estimation, road pruning, priority scoring, capacitated vehicle routing, and mission-sheet generation [8].',
    'Sentinel-1 SAR supports observations under cloud cover; U-Net provides pixel-level encoder-decoder segmentation; Prithvi transfers geospatial foundation-model representations to flood mapping; OSMnx/NetworkX support road-network construction; and OR-Tools supports vehicle-routing optimization.': 'Sentinel-1 SAR supports observations under cloud cover [1]; U-Net benchmark practice is supported by Sen1Floods11 [2]; Prithvi transfers geospatial foundation-model representations to flood mapping [5], [6]; OSMnx/NetworkX support road-network construction [3]; and humanitarian optimisation motivates priority-aware routing [4].',
    'The research paper reports a reference Prithvi held-out test mIoU of 0.8556, flood IoU of 0.7552, and flood F1-score of 0.8605.': 'The supplied research paper reports a reference Prithvi held-out test mIoU of 0.8556, flood IoU of 0.7552, and flood F1-score of 0.8605 [7].',
}
for p in doc.paragraphs:
    old = p.text
    # Keep the final Word file ASCII-safe across Word/PDF renderers.
    old = old.replace('“','"').replace('”','"').replace('’',"'").replace('�','"')
    for needle, replacement in additions.items():
        if needle in old:
            old = old.replace(needle, replacement)
    if 'Code verification was performed by reviewing the active modules' in old and '[8]' not in old:
        old = old.replace('The report therefore treats the above modules as implemented code components.',
                          'The report therefore treats the above modules as implemented code components [8].')
    if old != p.text:
        p.clear(); set_run_font(p.add_run(old))
    is_caption = p.text.startswith('TABLE ') or p.text.startswith('FIGURE ')
    is_reference = p.text.startswith('[') and len(p.text) > 3 and p.text[1].isdigit()
    if is_caption:
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER; p.paragraph_format.line_spacing = 1.0; p.paragraph_format.space_before=Pt(3); p.paragraph_format.space_after=Pt(3)
    elif is_reference:
        p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY; p.paragraph_format.line_spacing = 1.0; p.paragraph_format.space_after=Pt(12); p.paragraph_format.left_indent=Inches(.25); p.paragraph_format.first_line_indent=Inches(-.25)
    elif p.style.name == 'Normal':
        p.paragraph_format.line_spacing = 1.5; p.paragraph_format.space_after=Pt(0)
        if len(p.text.strip()) > 50: p.alignment=WD_ALIGN_PARAGRAPH.JUSTIFY
    for r in p.runs:
        set_run_font(r, 10 if is_caption else (12 if not p.style.name.startswith('Heading') else None))

# Tables: 10-point Times New Roman throughout; compact single-spaced content as requested.
for tbl in doc.tables:
    set_table_width(tbl)
    for row in tbl.rows:
        for cell in row.cells:
            for p in cell.paragraphs:
                p.paragraph_format.line_spacing=1.0; p.paragraph_format.space_after=Pt(0)
                for r in p.runs: set_run_font(r,10)

# Keep references two blank single-spaced lines below its heading.
for i,p in enumerate(doc.paragraphs):
    if p.text.strip() == 'APPENDIX A: REFERENCES':
        p.paragraph_format.space_after=Pt(24)
        break

doc.core_properties.title='Post-Flood Disaster Management - Mid Semester Technical Report (Department Formatted)'
doc.save(TARGET)
print(TARGET)
