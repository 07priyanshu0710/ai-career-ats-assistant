import io
import pytest
import fitz
import docx
from app.services.parsers.factory import ParserFactory
from app.services.parsers.pdf import PDFParser
from app.services.parsers.docx import DocxParser

@pytest.fixture
def sample_pdf_bytes() -> bytes:
    """
    Dynamically generates a simple PDF in memory using PyMuPDF.
    """
    doc = fitz.open()
    page = doc.new_page()
    # Insert text block 1
    page.insert_text((50, 50), "Johnathan Developer")
    # Insert text block 2
    page.insert_text((50, 100), "Senior Software Engineer")
    pdf_bytes = doc.write()
    doc.close()
    return pdf_bytes

@pytest.fixture
def sample_docx_bytes() -> bytes:
    """
    Dynamically generates a simple DOCX in memory using python-docx.
    """
    doc = docx.Document()
    doc.add_paragraph("Johnathan Developer")
    doc.add_paragraph("Senior Software Engineer")
    
    # Add a table
    table = doc.add_table(rows=1, cols=2)
    table.rows[0].cells[0].text = "Skills"
    table.rows[0].cells[1].text = "Python, SQL"
    
    stream = io.BytesIO()
    doc.save(stream)
    return stream.getvalue()

def test_parser_factory_resolution():
    # Test resolving PDF parser
    pdf_parser = ParserFactory.get_parser("resume.pdf")
    assert isinstance(pdf_parser, PDFParser)

    # Test resolving DOCX parser
    docx_parser = ParserFactory.get_parser("cv.docx")
    assert isinstance(docx_parser, DocxParser)
    
    # Test casing
    assert isinstance(ParserFactory.get_parser("CV.DOCX"), DocxParser)

    # Test unsupported formats
    with pytest.raises(ValueError):
        ParserFactory.get_parser("resume.txt")

def test_pdf_parser_extraction(sample_pdf_bytes):
    parser = PDFParser()
    text = parser.extract_text(sample_pdf_bytes)
    assert "Johnathan Developer" in text
    assert "Senior Software Engineer" in text

def test_docx_parser_extraction(sample_docx_bytes):
    parser = DocxParser()
    text = parser.extract_text(sample_docx_bytes)
    assert "Johnathan Developer" in text
    assert "Senior Software Engineer" in text
    assert "Skills" in text
    assert "Python, SQL" in text

def test_empty_bytes_parsing():
    pdf_parser = PDFParser()
    docx_parser = DocxParser()
    assert pdf_parser.extract_text(b"") == ""
    assert docx_parser.extract_text(b"") == ""

def test_pdf_embedded_link_extraction():
    doc = fitz.open()
    page = doc.new_page()
    rect = fitz.Rect(50, 50, 200, 70)
    page.insert_text((50, 50), "LinkedIn Profile")
    link = {"kind": fitz.LINK_URI, "from": rect, "uri": "https://linkedin.com/in/johnathan-dev"}
    page.insert_link(link)
    pdf_bytes = doc.write()
    doc.close()

    parser = PDFParser()
    text = parser.extract_text(pdf_bytes)
    assert "LinkedIn Profile" in text
    assert "https://linkedin.com/in/johnathan-dev" in text

def test_docx_embedded_link_extraction():
    doc = docx.Document()
    p = doc.add_paragraph("Check out my ")
    part = p.part
    r_id = part.relate_to("https://github.com/johnathan-dev", docx.opc.constants.RELATIONSHIP_TYPE.HYPERLINK, is_external=True)
    
    hyperlink = docx.oxml.OxmlElement('w:hyperlink')
    hyperlink.set(docx.oxml.ns.qn('r:id'), r_id)
    
    new_run = docx.oxml.OxmlElement('w:r')
    new_text = docx.oxml.OxmlElement('w:t')
    new_text.text = "GitHub Profile"
    new_run.append(new_text)
    hyperlink.append(new_run)
    p._p.append(hyperlink)

    stream = io.BytesIO()
    doc.save(stream)

    parser = DocxParser()
    text = parser.extract_text(stream.getvalue())
    assert "GitHub Profile" in text
    assert "https://github.com/johnathan-dev" in text
