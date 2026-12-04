from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
from lxml import etree

path = Path(r"C:\Users\ritig\Desktop\capstone\output\Post_Flood_Disaster_Management_Technical_Report_MidSem_Formatted.docx")
ns = {'wp':'http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing'}
with ZipFile(path, 'r') as source:
    files = {name: source.read(name) for name in source.namelist()}
root = etree.fromstring(files['word/document.xml'])
for prop in root.xpath('.//wp:docPr', namespaces=ns):
    if prop.get('name') == 'Picture 1':
        prop.set('descr', 'Architecture diagram showing satellite and terrain inputs, AI inference, geospatial impact assessment, road intelligence, and operational planning.')
files['word/document.xml'] = etree.tostring(root, xml_declaration=True, encoding='UTF-8', standalone=True)
with ZipFile(path, 'w', ZIP_DEFLATED) as target:
    for name, data in files.items(): target.writestr(name, data)
print(path)
