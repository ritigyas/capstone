from pathlib import Path
from docx import Document
from docx.shared import Inches, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_CELL_VERTICAL_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.text import WD_LINE_SPACING
from docx.enum.section import WD_ORIENT
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(r"C:\Users\ritig\Desktop\capstone")
OUT = ROOT / "output" / "Post_Flood_Disaster_Management_Technical_Report_MidSem.docx"
ASSETS = ROOT / "tmp" / "report_assets"
ASSETS.mkdir(parents=True, exist_ok=True)

BLUE = "1F4D78"; LIGHT = "E8EEF5"; DARK = "0B2545"; GREY = "F2F4F7"

def shade(cell, fill):
    tcPr = cell._tc.get_or_add_tcPr(); shd = OxmlElement('w:shd'); shd.set(qn('w:fill'), fill); tcPr.append(shd)
def set_cell_margin(cell, top=80, start=120, bottom=80, end=120):
    tc = cell._tc; tcPr = tc.get_or_add_tcPr(); tcMar = tcPr.first_child_found_in('w:tcMar')
    if tcMar is None: tcMar = OxmlElement('w:tcMar'); tcPr.append(tcMar)
    for m, v in [('top',top),('start',start),('bottom',bottom),('end',end)]:
        node = tcMar.find(qn('w:'+m))
        if node is None: node = OxmlElement('w:'+m); tcMar.append(node)
        node.set(qn('w:w'), str(v)); node.set(qn('w:type'),'dxa')
def set_repeat_table_header(row):
    trPr = row._tr.get_or_add_trPr(); elm = OxmlElement('w:tblHeader'); elm.set(qn('w:val'), 'true'); trPr.append(elm)
def set_table_geometry(table, widths):
    table.autofit = False; table.alignment = WD_TABLE_ALIGNMENT.LEFT
    tblPr = table._tbl.tblPr
    tblW = tblPr.first_child_found_in('w:tblW')
    if tblW is None: tblW = OxmlElement('w:tblW'); tblPr.append(tblW)
    tblW.set(qn('w:w'), str(sum(widths))); tblW.set(qn('w:type'), 'dxa')
    ind = OxmlElement('w:tblInd'); ind.set(qn('w:w'), '120'); ind.set(qn('w:type'), 'dxa'); tblPr.append(ind)
    grid = table._tbl.tblGrid
    for i, w in enumerate(widths):
        grid.gridCol_lst[i].set(qn('w:w'), str(w))
    for row in table.rows:
        for i, cell in enumerate(row.cells):
            tcPr = cell._tc.get_or_add_tcPr(); tcW = tcPr.find(qn('w:tcW'))
            if tcW is None: tcW = OxmlElement('w:tcW'); tcPr.append(tcW)
            tcW.set(qn('w:w'), str(widths[i])); tcW.set(qn('w:type'),'dxa')
            set_cell_margin(cell); cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
def set_font(run, size=None, bold=None, color=None, italic=None):
    run.font.name='Calibri'; run._element.rPr.rFonts.set(qn('w:ascii'),'Calibri'); run._element.rPr.rFonts.set(qn('w:hAnsi'),'Calibri')
    if size: run.font.size=Pt(size)
    if bold is not None: run.bold=bold
    if color: run.font.color.rgb=RGBColor.from_string(color)
    if italic is not None: run.italic=italic
def add_page_field(p):
    p.add_run('Page '); fldChar1=OxmlElement('w:fldChar'); fldChar1.set(qn('w:fldCharType'),'begin')
    instrText=OxmlElement('w:instrText'); instrText.set(qn('xml:space'),'preserve'); instrText.text=' PAGE '
    fldChar2=OxmlElement('w:fldChar'); fldChar2.set(qn('w:fldCharType'),'end')
    p._p.append(fldChar1); p._p.append(instrText); p._p.append(fldChar2)
def add_architecture():
    img = Image.new('RGB', (1980, 920), 'white'); draw = ImageDraw.Draw(img)
    try:
        font_title = ImageFont.truetype('C:/Windows/Fonts/calibrib.ttf', 46)
        font = ImageFont.truetype('C:/Windows/Fonts/calibri.ttf', 28)
    except OSError:
        font_title = font = ImageFont.load_default()
    draw.text((990, 35), 'Verified project pipeline architecture', anchor='ma', fill='#0B2545', font=font_title)
    boxes=[(60,300,420,470,'Satellite & terrain inputs\nSentinel-1, Sentinel-2, DEM'),(560,300,920,470,'AI inference\nU-Net + Prithvi fusion'),(1060,300,1420,470,'Geospatial impact\nclusters, population, depth'),(1560,300,1920,470,'Road intelligence\npruning + accessibility'),(760,650,1220,830,'Operational planning\npriority, CVRP, mission sheets')]
    for x1,y1,x2,y2,t in boxes:
        draw.rounded_rectangle((x1,y1,x2,y2), radius=20, fill='#E8EEF5', outline='#1F4D78', width=5)
        draw.multiline_text(((x1+x2)//2,(y1+y2)//2), t, anchor='mm', align='center', spacing=6, fill='#0B2545', font=font)
    for a,b in [((420,385),(560,385)),((920,385),(1060,385)),((1420,385),(1560,385)),((1740,470),(1220,650)),((1240,470),(1080,650)),((740,470),(900,650))]:
        draw.line((a,b), fill='#1F4D78', width=5)
        dx,dy=b[0]-a[0],b[1]-a[1]; import math; L=math.hypot(dx,dy); ux,uy=dx/L,dy/L; px,py=-uy,ux
        tip=b; p1=(b[0]-28*ux+15*px,b[1]-28*uy+15*py); p2=(b[0]-28*ux-15*px,b[1]-28*uy-15*py); draw.polygon([tip,p1,p2], fill='#1F4D78')
    img.save(ASSETS/'architecture.png')
def add_heading(doc, text, level=1):
    p=doc.add_paragraph(style=f'Heading {level}'); p.paragraph_format.keep_with_next=True; r=p.add_run(text); set_font(r); return p
def para(doc, text='', bold_lead=None):
    p=doc.add_paragraph(style='Normal'); p.paragraph_format.alignment=WD_ALIGN_PARAGRAPH.JUSTIFY
    if bold_lead and text.startswith(bold_lead):
        r=p.add_run(bold_lead); set_font(r,bold=True); r=p.add_run(text[len(bold_lead):]); set_font(r)
    else: set_font(p.add_run(text))
    return p
def bullet(doc, text):
    p=doc.add_paragraph(style='List Bullet'); p.paragraph_format.space_after=Pt(4); set_font(p.add_run(text)); return p
def caption(doc, text):
    p=doc.add_paragraph(); p.alignment=WD_ALIGN_PARAGRAPH.CENTER; p.paragraph_format.space_before=Pt(3); p.paragraph_format.space_after=Pt(8); r=p.add_run(text); set_font(r,10,bold=True); return p
def table(doc, headers, rows, widths):
    t=doc.add_table(rows=1, cols=len(headers)); t.style='Table Grid'; set_table_geometry(t,widths)
    for i,h in enumerate(headers):
        c=t.rows[0].cells[i]; shade(c,LIGHT); r=c.paragraphs[0].add_run(str(h)); set_font(r,9,bold=True,color=DARK)
    set_repeat_table_header(t.rows[0])
    for vals in rows:
        cells=t.add_row().cells
        for i,val in enumerate(vals):
            r=cells[i].paragraphs[0].add_run(str(val)); set_font(r,9)
    doc.add_paragraph().paragraph_format.space_after=Pt(2)
    return t
def page(doc): doc.add_page_break()

add_architecture()
doc=Document()
sec=doc.sections[0]; sec.top_margin=Inches(1); sec.bottom_margin=Inches(1); sec.left_margin=Inches(1); sec.right_margin=Inches(1); sec.header_distance=Inches(.492); sec.footer_distance=Inches(.492)
styles=doc.styles
normal=styles['Normal']; normal.font.name='Calibri'; normal._element.rPr.rFonts.set(qn('w:ascii'),'Calibri'); normal._element.rPr.rFonts.set(qn('w:hAnsi'),'Calibri'); normal.font.size=Pt(11); normal.paragraph_format.space_after=Pt(8); normal.paragraph_format.line_spacing=1.333
for name,size,color,before,after in [('Heading 1',16,BLUE,18,10),('Heading 2',13,BLUE,12,6),('Heading 3',12,BLUE,8,4)]:
    s=styles[name]; s.font.name='Calibri'; s._element.rPr.rFonts.set(qn('w:ascii'),'Calibri'); s._element.rPr.rFonts.set(qn('w:hAnsi'),'Calibri'); s.font.size=Pt(size); s.font.bold=True; s.font.color.rgb=RGBColor.from_string(color); s.paragraph_format.space_before=Pt(before); s.paragraph_format.space_after=Pt(after)
for section in doc.sections:
    hp=section.header.paragraphs[0]; hp.alignment=WD_ALIGN_PARAGRAPH.RIGHT; r=hp.add_run('Post-Flood Disaster Management | Technical Report'); set_font(r,9,color='666666')
    fp=section.footer.paragraphs[0]; fp.alignment=WD_ALIGN_PARAGRAPH.CENTER; add_page_field(fp)

# Cover
for _ in range(5): doc.add_paragraph()
p=doc.add_paragraph(); p.alignment=WD_ALIGN_PARAGRAPH.CENTER; r=p.add_run('SAR-BASED FLOOD DETECTION AND\nPOST-FLOOD DISASTER MANAGEMENT'); set_font(r,20,bold=True,color=DARK)
p=doc.add_paragraph(); p.alignment=WD_ALIGN_PARAGRAPH.CENTER; r=p.add_run('Capstone Project Report\nMID SEMESTER EVALUATION'); set_font(r,15,bold=True,color=BLUE)
for _ in range(3): doc.add_paragraph()
for text in ['Submitted by:', '[University Roll Number]  [Student Name]', '[University Roll Number]  [Student Name]', '[University Roll Number]  [Student Name]', '', 'BE Third Year, CoE/CoSE', 'CPG No: [To be filled]', '', 'Under the Mentorship of', '[Faculty Mentor Name], [Designation]', '[Co-Mentor Name, if applicable], [Designation]']:
    p=doc.add_paragraph(); p.alignment=WD_ALIGN_PARAGRAPH.CENTER; set_font(p.add_run(text),11,bold=('Submitted' in text or 'Mentorship' in text))
for _ in range(4): doc.add_paragraph()
p=doc.add_paragraph(); p.alignment=WD_ALIGN_PARAGRAPH.CENTER; set_font(p.add_run('Computer Science and Engineering Department\nThapar Institute of Engineering and Technology, Patiala\nAugust 2026'),12,bold=True,color=DARK)
page(doc)

add_heading(doc,'ABSTRACT',1)
para(doc,'This technical report presents the mid-semester status of an AI-enabled post-flood disaster management system for flood detection, impact assessment, and emergency route planning. The project combines Sentinel-1 synthetic aperture radar (SAR), Sentinel-2 multispectral imagery, terrain information, population rasters, road-network data, and optimization methods to support faster, evidence-based response after a flood. The research reference proposes complementary U-Net and IBM-NASA Prithvi segmentation models; the repository contains training scripts and a Django service layer that operationalizes U-Net/Prithvi inference, probability fusion, flood-mask generation, flood-cluster extraction, population impact estimation, DEM-based depth estimation, road pruning, priority scoring, capacitated vehicle routing, and mission-sheet generation.')
para(doc,'Code verification was performed by reviewing the active modules and running a Python compilation check over the code and Django project; the compilation check passed. The report therefore treats the above modules as implemented code components. In contrast, claims requiring trained weights, field data, live APIs, or end-to-end case-study runs are identified as validation targets, not asserted as completed deployment results. The intended outcome is a command-support workflow that turns satellite observations into ranked affected areas and feasible, safer relief routes.')
para(doc,'Keywords: flood detection, SAR, Sentinel-2, Prithvi, U-Net, geospatial analytics, humanitarian logistics, vehicle routing, disaster management.')
page(doc)

add_heading(doc,'DECLARATION',1)
para(doc,'We hereby declare that the design principles, technical work, and prototype description in the project entitled “SAR-Based Flood Detection and Post-Flood Disaster Management” are an authentic record of our work carried out in the Computer Science and Engineering Department, TIET, Patiala, under the guidance of [Mentor Name] during the sixth semester. Content derived from the supplied research paper and cited literature has been acknowledged in the references.')
table(doc,['Roll No.','Name','Signature'],[['[Roll No.]','[Student Name]',''],['[Roll No.]','[Student Name]',''],['[Roll No.]','[Student Name]','']], [2200,4500,2660])
para(doc,'Date: [To be filled]')
page(doc)
add_heading(doc,'ACKNOWLEDGEMENT',1)
para(doc,'We sincerely thank our faculty mentor(s), [Mentor Name] and [Co-Mentor Name, if applicable], for their guidance, technical feedback, and encouragement throughout this project. We also thank the Head of the Computer Science and Engineering Department, the faculty and staff of TIET, and our peers and families for their support. Their suggestions have helped us connect research in satellite-based flood mapping with a practical decision-support prototype.')
page(doc)

add_heading(doc,'TABLE OF CONTENTS',1)
for item in ['Abstract','Declaration','Acknowledgement','List of Figures','List of Tables','List of Abbreviations','1. Introduction','2. Requirement Analysis','3. Methodology Adopted','4. Design Specifications','5. Conclusions and Future Scope','Appendix A: References','Appendix B: Plagiarism Report (to be attached)']:
    p=doc.add_paragraph(); p.paragraph_format.left_indent=Inches(.25); set_font(p.add_run(item),11)
page(doc)
add_heading(doc,'LIST OF FIGURES',1)
table(doc,['Figure No.','Caption'],[['Figure 1','Verified project pipeline architecture']], [1800,7560])
add_heading(doc,'LIST OF TABLES',1)
table(doc,['Table No.','Caption'],[['Table 1','Research gaps addressed by the project'],['Table 2','Functional requirements'],['Table 3','Technology and implementation evidence'],['Table 4','Risk analysis'],['Table 5','Priority-scoring features'],['Table 6','Validation metrics and interpretation']], [1800,7560])
add_heading(doc,'LIST OF ABBREVIATIONS',1)
table(doc,['Abbreviation','Meaning'],[['AI','Artificial Intelligence'],['CVRP','Capacitated Vehicle Routing Problem'],['DEM','Digital Elevation Model'],['FwDET','Floodwater Depth Estimation Tool'],['GIS','Geographic Information System'],['OSM','OpenStreetMap'],['SAR','Synthetic Aperture Radar'],['SRS','Software Requirements Specification'],['U-Net','Convolutional encoder-decoder segmentation architecture']], [2000,7360])
page(doc)

add_heading(doc,'CHAPTER 1: INTRODUCTION',1)
add_heading(doc,'1.1 Project Overview',2)
para(doc,'Flood emergencies demand rapid answers to three connected questions: where is the water, who is affected, and how can responders reach them safely? The proposed system addresses these questions as a single post-flood decision-support pipeline. It accepts Sentinel-1 SAR and Sentinel-2 raster inputs, infers inundation probabilities with complementary models, fuses them into a binary flood mask, creates flood polygons, estimates impact, removes unsafe road links, ranks affected clusters, and prepares vehicle routes and mission information.')
para(doc,'The design is motivated by the supplied research paper, “SAR-Based Flood Detection and Impact Assessment: An Integrated Multi-Source Geospatial Framework.” It identifies the 2025 Punjab flood context, especially the Gurdaspur-Amritsar operational area, as a representative case study. This report does not restate the paper’s model-derived regional totals as independently verified facts; they remain reference-study estimates pending reproduction from configured datasets and model artifacts.')
add_heading(doc,'1.2 Need Analysis',2)
para(doc,'Conventional field surveys are slow and risky during active flooding. Optical satellite imagery may be cloud-obscured exactly when it is most needed. A practical response system must combine all-weather observations, demographic context, terrain, and road accessibility. An inundation map alone cannot prioritize limited rescue resources. The project therefore emphasizes operational outputs: cluster-wise impact, transparent priority scores, safe-network constraints, and vehicle plans.')
add_heading(doc,'1.3 Research Gaps',2)
table(doc,['Gap','Project response'],[
['Flood maps treated as the final product','The pipeline continues from mask generation to clusters, population impact, depth/severity, road accessibility, priority, and routing.'],
['Single-sensor dependence','The code supports U-Net Sentinel-1 and Prithvi Sentinel-2 inference with configurable probability fusion.'],
['Cloud-limited optical observations','SAR is included as the all-weather input stream; multispectral imagery supplies complementary land-cover context.'],
['Unclear depth semantics','The depth module explicitly labels DEM/FwDET metric depth versus a HAND-based relative proxy.'],
['Road accessibility omitted from prioritization','Road flood fractions, passability, isolation, and road inaccessibility are calculated before prioritization.'],
['Distance-only logistics','The routing layer uses vehicle capacity and priority penalties, so service ordering can reflect humanitarian urgency.'],
], [2800,6560])
caption(doc,'TABLE 1: Research gaps addressed by the project')
add_heading(doc,'1.4 Problem Definition and Scope',2)
para(doc,'Problem definition: develop a reproducible software pipeline that converts georeferenced flood observations into interpretable impact and logistics outputs for post-flood response. The scope includes raster-based flood segmentation, vector clustering, population-overlay analysis, terrain-informed depth/severity estimation, OSM-derived road assessment, priority scoring, and capacitated routing. It excludes real-time agency dispatch integration, authoritative casualty reporting, and replacement of expert incident-command decisions.')
add_heading(doc,'1.5 Assumptions and Constraints',2)
bullet(doc,'Input rasters are available, georeferenced, and aligned or can be reprojected to a common grid.')
bullet(doc,'Model weights, terrain rasters, population rasters, and road data must be present at the configured locations before a full event run.')
bullet(doc,'Road flood fraction is a planning indicator; final passability must be confirmed through operational intelligence.')
bullet(doc,'FwDET-style depth is an estimated terrain-derived quantity, not a direct satellite measurement.')
bullet(doc,'Priority weights and thresholds are policy parameters and should be reviewed with disaster-management stakeholders.')
add_heading(doc,'1.6 Standards',2)
para(doc,'The implementation follows interoperable geospatial conventions where applicable: GeoTIFF for raster outputs, EPSG-labelled coordinate reference systems, GeoJSON/Shapely-compatible vector operations, RESTful API patterns through Django REST Framework, and reproducible Python configuration files. The report uses the department’s prescribed mid-semester structure.')
add_heading(doc,'1.7 Approved Objectives',2)
bullet(doc,'Detect flood extent from Sentinel-1 and Sentinel-2 imagery using deep-learning models.')
bullet(doc,'Estimate flood-cluster area, population exposure, depth/severity, and temporal expansion where sequential events are available.')
bullet(doc,'Identify inaccessible roads and generate priority-aware relief routes under vehicle-capacity constraints.')
bullet(doc,'Expose the workflow through maintainable APIs suitable for a command dashboard or future front end.')
add_heading(doc,'1.8 Methodology',2)
para(doc,'The methodology is experimental and systems-oriented. It integrates deep-learning segmentation with GIS overlays and graph optimization, then evaluates each stage with measurable outputs: segmentation metrics, cluster impact statistics, road-pruning status, and route feasibility.')
add_heading(doc,'1.9 Project Outcomes and Deliverables',2)
para(doc,'Current deliverables include Python model code, configuration files, a Django backend with REST endpoints, data utilities, geospatial processing modules, road/priority/routing modules, and this technical report. A fully validated operational deployment remains a future deliverable because it depends on trained-weight availability, data access, and scenario-level tests.')
add_heading(doc,'1.10 Novelty of Work',2)
para(doc,'The contribution is the integration of segmentation, terrain-aware severity, demographic impact, road accessibility, and priority-aware routing in one traceable service layer. A particularly important implementation detail is the explicit distinction between DEM-based depth in metres and a HAND-derived relative proxy, preventing these different quantities from being reported interchangeably.')
page(doc)

add_heading(doc,'CHAPTER 2: REQUIREMENT ANALYSIS',1)
add_heading(doc,'2.1 Literature Survey',2)
para(doc,'The supplied research paper surveys satellite flood mapping, deep-learning segmentation, graph-based transport modelling, and humanitarian optimization. Sentinel-1 SAR supports observations under cloud cover; U-Net provides pixel-level encoder-decoder segmentation; Prithvi transfers geospatial foundation-model representations to flood mapping; OSMnx/NetworkX support road-network construction; and OR-Tools supports vehicle-routing optimization. The project architecture converts these complementary techniques into modular services.')
add_heading(doc,'2.1.1 Theory Associated With the Problem Area',3)
para(doc,'Semantic segmentation estimates a probability of the flood class for each raster pixel. A threshold converts the fused probability map into a binary mask. Connected components become flood clusters. A population grid is overlaid with each cluster to estimate exposure. For depth, the code identifies flood-boundary pixels and uses the elevation of the nearest boundary as an estimated local water-surface elevation; depth is the non-negative difference from the local DEM elevation. For accessibility, roads intersecting flood geometry receive flood fractions and become passable or impassable under configurable rules.')
add_heading(doc,'2.1.2 Existing Systems and Solutions',3)
para(doc,'Existing approaches frequently stop at flood extent or focus solely on evacuation routing. The literature shows the value of automated SAR mapping, benchmark datasets such as Sen1Floods11, OSM-derived transport graphs, and multi-criteria humanitarian aid models. The project uses these ideas as components of one post-flood workflow.')
add_heading(doc,'2.1.3 Research Findings for Existing Literature',3)
para(doc,'The research paper reports a reference Prithvi held-out test mIoU of 0.8556, flood IoU of 0.7552, and flood F1-score of 0.8605. These are research-paper results used for context; they have not been re-executed from this workspace in the present report. The repository does include a Prithvi training script that logs mIoU, accuracy, flood F1, and flood IoU, enabling reproducible evaluation once data and weights are supplied.')
add_heading(doc,'2.1.4 Problem Identified',3)
para(doc,'Response planners need connected, auditable outputs rather than separate maps and spreadsheets. The central problem is to turn heterogeneous observations into ranked relief decisions while preserving the limitations of inputs and uncertainty of model estimates.')
add_heading(doc,'2.1.5 Survey of Tools and Technologies Used',3)
table(doc,['Technology','Purpose','Repository evidence'],[
['PyTorch','Training and inference for U-Net and Prithvi models','code/scripts/train_unet.py; code/scripts/train_prithvi.py; v343/inference/services.py'],
['Django + DRF','REST API, persistence, and operational endpoints','v343/api/views.py; v343/api/urls.py; v343/core/models.py'],
['Rasterio / GeoPandas / Shapely','Raster alignment, vectorisation, spatial overlay','v343/geospatial/*; v343/roads/pruning.py'],
['SciPy','Boundary and distance-transform operations for depth estimation','v343/geospatial/depth.py'],
['NetworkX / OSMnx','Road graph construction and safe-path analysis','v343/roads/pruning.py; v343/roads/graph.py'],
['Google OR-Tools','Capacitated vehicle-routing solver','v343/routing/optimizer.py'],
], [1800,2500,5060])
caption(doc,'TABLE 2: Technology and implementation evidence')
add_heading(doc,'2.2 Software Requirements Specification',2)
add_heading(doc,'2.2.1 Introduction',3)
para(doc,'Purpose: define the functional and quality requirements for a post-flood command-support backend. Intended audience: project team, faculty evaluators, and future system integrators. Reading suggestion: begin with functional requirements, then review architecture and validation sections.')
add_heading(doc,'2.2.2 Overall Description',3)
para(doc,'The product is a backend-centered geospatial decision-support system. It persists flood events, rasters, clusters, road segments, relief demand, vehicles, route plans, and mission sheets. It can later be consumed by a web dashboard without changing the analytical core.')
table(doc,['ID','Functional requirement','Acceptance evidence'],[
['FR-01','Accept Sentinel-1, Sentinel-2, event name, and acquisition time for detection.','run_detection validates required paths and acquisition time.'],
['FR-02','Generate and persist a fused flood mask and event record.','run_full_flood_detection writes GeoTIFF; FloodRaster is created.'],
['FR-03','Extract flood clusters and calculate cluster-specific impact.','Polygonisation and cluster footprint masking exist in the API workflow.'],
['FR-04','Estimate depth with clear method provenance.','depth_method reports dem_fwdet or hand_proxy.'],
['FR-05','Prune unsafe roads and estimate isolation/accessibility.','Road pruning and compute_cluster_accessibility modules are present.'],
['FR-06','Calculate transparent priority levels.','Weighted feature normalisation and LOW/MODERATE/HIGH/CRITICAL mapping exist.'],
['FR-07','Create capacity-constrained routes and mission sheets.','CVRP solver and MissionSheet endpoint are implemented.'],
], [900,3900,4560])
caption(doc,'TABLE 3: Functional requirements')
add_heading(doc,'2.2.3 External Interface Requirements',3)
para(doc,'User interface: a dashboard can call REST endpoints for events, clusters, roads, vehicles, routes, and mission sheets. Hardware interface: a CPU/GPU-capable host and accessible geospatial storage are required. Software interface: Python, Django/DRF, PyTorch, raster libraries, scientific libraries, and OR-Tools; dataset paths and model weights are configured through settings.')
add_heading(doc,'2.2.4 Other Non-functional Requirements',3)
bullet(doc,'Performance: inference and routing should complete within operationally acceptable time for the chosen area and hardware; benchmark this during full scenario tests.')
bullet(doc,'Safety: outputs guide rather than replace incident-command judgement; route passability requires verification.')
bullet(doc,'Security: protect operational rasters, infrastructure information, and any sensitive population data through access control and environment-specific configuration.')
bullet(doc,'Maintainability: modules separate inference, geospatial processing, road logic, priority logic, routing, and APIs.')
add_heading(doc,'2.3 Cost Analysis',2)
para(doc,'The prototype relies largely on open-source software and public Earth-observation datasets. Major deployment costs will be compute (especially GPU inference/training), cloud/object storage for rasters, geospatial data preparation, operational dashboard hosting, and expert validation. A costed deployment plan should be prepared after target area, update frequency, and response-agency integration are finalized.')
add_heading(doc,'2.4 Risk Analysis',2)
table(doc,['Risk','Impact','Mitigation'],[
['Missing/incompatible weights or data','End-to-end inference unavailable','Version artifacts; validate input bands and raster grids before processing.'],
['Cloud/sensor uncertainty','Incorrect flood delineation','Fuse sensors when available; retain probability/confidence and conduct validation.'],
['Depth overinterpretation','Unsafe planning assumptions','Expose FwDET versus HAND provenance and avoid treating proxy as metres.'],
['Road data staleness','Unsafe route recommendation','Use live/local checks and label routes as planning outputs.'],
['Priority-weight bias','Inequitable allocation','Make ranges and weights reviewable; involve domain experts.'],
], [2500,3300,3560])
caption(doc,'TABLE 4: Risk analysis')
page(doc)

add_heading(doc,'CHAPTER 3: METHODOLOGY ADOPTED',1)
add_heading(doc,'3.1 Investigative Techniques',2)
para(doc,'The project uses experimental investigation because it tests hypotheses about segmentation accuracy, geospatial integration, and routing feasibility through controlled data processing and quantitative metrics. It also uses descriptive investigation: the system transforms a flood scene into descriptive products such as inundation clusters, estimated affected population, passability fractions, and priority categories. Comparative analysis is planned for evaluating the U-Net Sentinel-1 baseline against the Prithvi Sentinel-2 configuration, while clearly accounting for differences in sensor modality and training history.')
add_heading(doc,'3.2 Proposed Solution',2)
para(doc,'Step 1: ingest aligned Sentinel-1 and Sentinel-2 imagery. Step 2: run U-Net and Prithvi inference and fuse probabilities using configurable weights. Step 3: threshold the fused array and write a GeoTIFF flood mask. Step 4: polygonize the mask into clusters and calculate area. Step 5: overlay population, terrain, and road data to compute impact features. Step 6: normalise features and score cluster urgency. Step 7: prune impassable roads and solve a capacity-constrained routing problem. Step 8: persist route plans and mission instructions for downstream visualization.')
doc.add_picture(str(ASSETS/'architecture.png'), width=Inches(6.35)); doc.paragraphs[-1].alignment=WD_ALIGN_PARAGRAPH.CENTER
caption(doc,'FIGURE 1: Verified project pipeline architecture')
para(doc,'Figure 1 summarises the modules verified in the repository. The arrow from road intelligence, geospatial impact, and AI inference to operational planning is important: priority and routing depend on features generated by earlier stages, rather than a simple shortest-distance calculation.')
add_heading(doc,'3.3 Work Breakdown Structure',2)
table(doc,['Module','Work product','Mid-semester status'],[
['Data and model preparation','Dataset utilities, U-Net/Prithvi models, YAML configurations','Code present; full training/run needs datasets and weights.'],
['Detection service','Inference, fusion, thresholding, GeoTIFF mask output','Implemented in Django inference service.'],
['Impact assessment','Clusters, population overlay, depth and expansion','Implemented API paths; requires configured rasters/events.'],
['Road intelligence','Intersection, dynamic pruning, safe graph, accessibility','Implemented modules; needs road/flood data run.'],
['Decision optimisation','Priority scoring, CVRP/VRPTW, mission sheets','Implemented modules/API; scenario validation pending.'],
['Documentation and evaluation','Technical report, metrics, test plan','This report prepared; compilation check passed.'],
], [1800,4000,3560])
caption(doc,'TABLE 5: Work breakdown structure and status')
add_heading(doc,'3.4 Tools and Technology',2)
para(doc,'The project uses Python for machine learning and geospatial computation, PyTorch for neural models, Rasterio for raster IO, GeoPandas/Shapely for vector geometry, SciPy for distance transforms, Django/DRF for services, and OR-Tools for route optimization. The supplied README describes a seven-channel exploratory stack comprising Sentinel-1 VV/VH, Sentinel-2 B3/B4/B8/B11, and SRTM DEM; the service implementation separately expects two Sentinel-1 bands and six Sentinel-2 bands. This interface difference should be reconciled and documented before final deployment.')
page(doc)

add_heading(doc,'CHAPTER 4: DESIGN SPECIFICATIONS',1)
add_heading(doc,'4.1 System Architecture',2)
para(doc,'The backend has a layered design. The inference layer loads and caches the U-Net and Prithvi models, reads rasters, normalises values, creates probabilities, fuses them, and writes a mask. The geospatial layer turns the mask into clusters and calculates population, terrain, and temporal features. The road layer intersects network links with flood areas, applies passability rules including bridge/tunnel handling, and builds a safe NetworkX graph. The decision layer scores clusters and solves vehicle-routing problems. The API layer coordinates these services and persists the operational data model.')
add_heading(doc,'4.2 Design-Level Diagrams',2)
para(doc,'The project uses a data-flow design represented in Figure 1. Core persistent entities are FloodEvent, FloodRaster, FloodCluster, PopulationSnapshot, RoadSegment, ReliefDemand, Vehicle, RoutePlan, and MissionSheet. A FloodEvent may link to a previous event to calculate temporal expansion. FloodCluster records preserve method provenance for depth, population source, and priority level.')
add_heading(doc,'4.3 User Interface Diagrams',2)
para(doc,'A full frontend snapshot was not found in the repository; therefore no UI screenshot is claimed. The current design exposes REST resources registered for events, rasters, clusters, population snapshots, road segments, relief demands, vehicles, route plans, and mission sheets. A future dashboard should render a map, cluster details, priority list, passable/impassable roads, route plan, and an explicit warning when accessibility features are still default values.')
add_heading(doc,'4.4 Snapshots of Working Prototype',2)
para(doc,'Repository verification confirms source-level implementation and successful Python compilation. It does not confirm a live run because the workspace does not include model checkpoints, production rasters, a configured database, or a running dashboard session. The following code-level evidence is therefore reported honestly as prototype status:')
bullet(doc,'The run_detection API requires Sentinel-1 path, Sentinel-2 path, and acquisition time, validates their existence, invokes full detection, creates an event, persists a fused raster, and polygonizes flood clusters.')
bullet(doc,'The calculate_impact endpoint clips the event raster to the selected cluster polygon before population and severity calculations, preventing all clusters from inheriting identical event-wide values.')
bullet(doc,'The depth module returns either dem_fwdet or hand_proxy and marks the latter as a relative, non-metric fallback.')
bullet(doc,'The priority endpoint warns if roads have not been synchronised/pruned, so default access values are not silently mistaken for computed access intelligence.')
bullet(doc,'The routing optimizer uses OR-Tools capacity dimensions and returns vehicle route sequences; mission-sheet generation records instructions and resource allocation.')
add_heading(doc,'4.5 Priority Model',2)
para(doc,'The priority score combines normalized affected population, population density, flood severity, expansion rate, isolation, and road inaccessibility. The reference research paper specifies weights 0.25, 0.10, 0.20, 0.15, 0.20, and 0.10 respectively; the backend obtains its default weights from settings, enabling policy adjustment without rewriting the scoring algorithm. The code assigns LOW, MODERATE, HIGH, or CRITICAL based on configurable thresholds.')
table(doc,['Feature','Operational interpretation','Evidence/provenance'],[
['Affected population','Estimated people inside the flood cluster','Population raster aligned to flood grid.'],
['Population density','Exposure concentration','Population estimate divided by cluster area.'],
['Flood severity','Depth-derived severity or transparent proxy','DEM/FwDET preferred; HAND fallback labelled.'],
['Expansion rate','Change in cluster area per hour','Requires linked earlier FloodEvent.'],
['Isolation','Distance to nearest passable road','Normalised against buffer distance.'],
['Road inaccessibility','Share of nearby road length that is impassable','Flood-intersection and pruning result.'],
], [2100,3900,3360])
caption(doc,'TABLE 6: Priority-scoring features')
page(doc)

add_heading(doc,'CHAPTER 5: CONCLUSIONS AND FUTURE SCOPE',1)
add_heading(doc,'5.1 Work Accomplished',2)
para(doc,'At mid-semester, the project has an integrated codebase that covers the approved technical direction: flood-model training scripts, inference and fusion, flood cluster generation, impact computation, road pruning, accessibility analysis, priority scoring, vehicle-routing optimisation, and mission-sheet creation. A compileall check of the Python code and Django project passed. The code is modular enough to support incremental validation of each stage.')
add_heading(doc,'5.2 Conclusions',2)
para(doc,'The project moves beyond a flood-map-only prototype by treating flood response as a connected decision problem. Its strongest design choices are modular data provenance, explicit distinction between metric depth and a relative proxy, cluster-specific masking during impact assessment, and a warning when road-access features have not yet been computed. The current evidence demonstrates implementation readiness; operational effectiveness must next be demonstrated with reproducible datasets, trained weights, and end-to-end scenarios.')
add_heading(doc,'5.3 Environmental, Economic, and Social Benefits',2)
para(doc,'Environmental benefits may include more targeted deployment of vehicles and relief supplies, reducing unnecessary travel. Economic benefits may arise from faster damage triage and more efficient allocation of limited response resources. Social benefits include prioritising isolated and highly exposed communities through transparent features rather than relying on distance alone. These are expected benefits and should be evaluated with response partners before making impact claims.')
add_heading(doc,'5.4 Future Work Plan',2)
bullet(doc,'Package versioned checkpoints, test rasters, and configuration manifests so the full pipeline can be reproduced.')
bullet(doc,'Run held-out segmentation evaluation and report confidence intervals, class balance, spatial split methodology, and sensor-specific comparisons.')
bullet(doc,'Conduct end-to-end Punjab scenario tests with road-pruning baselines and priority-aware routing comparisons.')
bullet(doc,'Reconcile the README seven-channel stack with the inference service’s stated Sentinel-1 and Sentinel-2 band requirements.')
bullet(doc,'Add a dashboard with provenance labels, confidence layers, data-quality warnings, and human approval before dispatch.')
bullet(doc,'Validate road passability and priority weights with emergency-management stakeholders and local domain knowledge.')
page(doc)

add_heading(doc,'APPENDIX A: REFERENCES',1)
refs=[
'[1] A. Twele, W. Cao, S. Plank, and S. Martinis, “Sentinel-1-based Flood Mapping: A Fully Automated Processing Chain,” International Journal of Remote Sensing, vol. 37, no. 13, pp. 2990-3004, 2016.',
'[2] D. Bonafilia, B. Tellman, T. Anderson, and E. Issenberg, “Sen1Floods11: A Georeferenced Dataset to Train and Test Deep Learning Flood Algorithms for Sentinel-1,” CVPR Workshops, 2020.',
'[3] G. Boeing, “OSMnx: New Methods for Acquiring, Constructing, Analyzing, and Visualizing Complex Street Networks,” Computers, Environment and Urban Systems, vol. 65, pp. 126-139, 2017.',
'[4] B. Vitoriano, M. T. Ortuño, G. Tirado, and J. Montero, “A Multi-Criteria Optimization Model for Humanitarian Aid Distribution,” Journal of Global Optimization, vol. 51, pp. 189-208, 2011.',
'[5] J. Jakubik et al., “Foundation Models for Generalist Geospatial Artificial Intelligence,” arXiv:2310.18660, 2023.',
'[6] W. Li et al., “Assessment of a New GeoAI Foundation Model for Flood Inundation Mapping,” ACM SIGSPATIAL Workshop on AI for Geographic Knowledge Discovery, 2023.',
'[7] Supplied research reference: “SAR-Based Flood Detection and Impact Assessment: An Integrated Multi-Source Geospatial Framework,” project research paper, accessed August 2026.',
'[8] Repository source reviewed: Post-Flood Disaster Management codebase, C:\\Users\\ritig\\Desktop\\capstone, accessed August 2026.'
]
for x in refs: para(doc,x)
add_heading(doc,'APPENDIX B: PLAGIARISM REPORT',1)
para(doc,'Attach the approved plagiarism/similarity report here before final departmental submission.')

doc.core_properties.title='Post-Flood Disaster Management - Mid Semester Technical Report'
doc.core_properties.subject='Capstone technical report'
doc.core_properties.author='[Student Team]'
doc.save(OUT)
print(OUT)
