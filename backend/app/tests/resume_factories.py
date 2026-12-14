"""Build real PDF and DOCX files in memory for tests (no binary fixtures in git)."""

import copy
import io
from typing import Any

import docx
import pymupdf
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

SAMPLE_RESUME_LINES = [
    "Ada Lovelace",
    "Senior Software Engineer",
    "London, UK | ada@example.com | +44 20 7946 0958 | linkedin.com/in/ada-lovelace | github.com/adalovelace",
    "",
    "SUMMARY",
    "Backend engineer with 6 years of experience building data platforms in Python.",
    "",
    "SKILLS",
    "Languages: Python, TypeScript, SQL",
    "Frameworks: FastAPI, Django, React",
    "AI/ML: PyTorch, scikit-learn",
    "Databases: PostgreSQL, Redis",
    "Cloud & DevOps: AWS, Docker, Kubernetes",
    "",
    "EXPERIENCE",
    "Analytical Engines Ltd - Senior Software Engineer (Full-time)",
    "Jan 2021 - Present",
    "- Led migration of the billing service to FastAPI, reducing p95 latency by 40%.",
    "- Mentored 4 junior engineers.",
    "Difference Corp - Software Engineer",
    "Jun 2018 - Dec 2020",
    "- Built ETL pipelines in Python and PostgreSQL processing 2 million records per day.",
    "",
    "EDUCATION",
    "University of London - BSc Computer Science, 2014 - 2018, First Class Honours",
    "",
    "PROJECTS",
    "Notes Engine - Open-source note-taking API built with FastAPI and PostgreSQL.",
    "- Implemented full-text search.",
    "",
    "CERTIFICATIONS",
    "AWS Certified Solutions Architect - Associate, Amazon Web Services, 2022",
    "",
    "ACHIEVEMENTS",
    "- Winner, Hack London 2019",
]
SAMPLE_RESUME_TEXT = "\n".join(SAMPLE_RESUME_LINES)


def valid_llm_answer() -> dict[str, Any]:
    """A correct, fully grounded model answer for ``SAMPLE_RESUME_TEXT``."""
    return copy.deepcopy(
        {
            "full_name": "Ada Lovelace",
            "location": "London, UK",
            "headline": "Senior Software Engineer",
            "summary": "Backend engineer with 6 years of experience building data platforms in Python.",
            "skills": {
                "programming_languages": ["Python", "TypeScript", "SQL"],
                "frameworks": ["FastAPI", "Django", "React"],
                "ai_ml": ["PyTorch", "scikit-learn"],
                "databases": ["PostgreSQL", "Redis"],
                "cloud_devops": ["AWS", "Docker", "Kubernetes"],
                "tools_platforms": [],
                "other": [],
            },
            "work_experience": [
                {
                    "company": "Analytical Engines Ltd",
                    "job_title": "Senior Software Engineer",
                    "employment_type": "Full-time",
                    "start_date": "Jan 2021",
                    "end_date": "Present",
                    "responsibilities": ["Mentored 4 junior engineers."],
                    "achievements": [
                        "Led migration of the billing service to FastAPI, reducing p95 latency by 40%."
                    ],
                    "technologies": ["FastAPI"],
                },
                {
                    "company": "Difference Corp",
                    "job_title": "Software Engineer",
                    "employment_type": None,
                    "start_date": "2018-06",
                    "end_date": "12/2020",
                    "responsibilities": [
                        "Built ETL pipelines in Python and PostgreSQL processing 2 million records per day."
                    ],
                    "achievements": [],
                    "technologies": ["Python", "PostgreSQL"],
                },
            ],
            "education": [
                {
                    "institution": "University of London",
                    "degree": "BSc Computer Science",
                    "specialization": "Computer Science",
                    "start_year": 2014,
                    "graduation_year": "2018",
                    "grade": "First Class Honours",
                }
            ],
            "projects": [
                {
                    "name": "Notes Engine",
                    "description": "Open-source note-taking API built with FastAPI and PostgreSQL.",
                    "technologies": ["FastAPI", "PostgreSQL"],
                    "contributions": ["Implemented full-text search."],
                    "results": [],
                }
            ],
            "certifications": [
                {
                    "name": "AWS Certified Solutions Architect - Associate",
                    "issuer": "Amazon Web Services",
                    "date": "2022",
                }
            ],
            "achievements": ["Winner, Hack London 2019"],
        }
    )


def png_bytes(width: int = 300, height: int = 200) -> bytes:
    pixmap = pymupdf.Pixmap(pymupdf.csGRAY, pymupdf.IRect(0, 0, width, height), False)
    pixmap.clear_with(180)
    return pixmap.tobytes("png")


def make_text_pdf(
    lines: list[str] | None = None,
    *,
    pages: int = 1,
    links: list[str] | None = None,
    page_lines: list[list[str]] | None = None,
) -> bytes:
    """A PDF with a real text layer. ``page_lines`` sets each page's lines explicitly."""
    document = pymupdf.open()
    contents = page_lines or [lines or SAMPLE_RESUME_LINES] * pages
    for page_text in contents:
        page = document.new_page()
        page.insert_text((50, 50), "\n".join(page_text), fontsize=9)
        for index, uri in enumerate(links or []):
            rect = pymupdf.Rect(50, 700 + index * 12, 200, 710 + index * 12)
            page.insert_link({"kind": pymupdf.LINK_URI, "from": rect, "uri": uri})
    data = document.tobytes()
    document.close()
    return data


def make_image_pdf(pages: int = 1, caption: str | None = None) -> bytes:
    """A "scanned" PDF: each page is an image with no text layer."""
    document = pymupdf.open()
    image = png_bytes()
    for _ in range(pages):
        page = document.new_page()
        page.insert_image(pymupdf.Rect(40, 40, 560, 760), stream=image)
        if caption:
            page.insert_text((50, 780), caption, fontsize=8)
    data = document.tobytes()
    document.close()
    return data


def make_blank_pdf() -> bytes:
    document = pymupdf.open()
    document.new_page()
    data = document.tobytes()
    document.close()
    return data


def make_encrypted_pdf() -> bytes:
    document = pymupdf.open()
    document.new_page().insert_text((50, 50), "Secret resume")
    data = document.tobytes(
        encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="owner-pass", user_pw="user-pass"
    )
    document.close()
    return data


def _add_hyperlink(paragraph: Any, url: str, text: str) -> None:
    rel_id = paragraph.part.relate_to(url, RT.HYPERLINK, is_external=True)
    hyperlink = OxmlElement("w:hyperlink")
    hyperlink.set(qn("r:id"), rel_id)
    run = OxmlElement("w:r")
    text_element = OxmlElement("w:t")
    text_element.text = text
    run.append(text_element)
    hyperlink.append(run)
    paragraph._p.append(hyperlink)


def make_docx(
    *,
    header: str | None = "Ada Lovelace | ada@example.com | +44 20 7946 0958",
    with_table: bool = True,
    linkedin_link: bool = True,
    body_lines: list[str] | None = None,
) -> bytes:
    """A realistic DOCX: header contact line, headings, bullets, a skills table, a hyperlink."""
    document = docx.Document()
    if header:
        document.sections[0].header.paragraphs[0].text = header
    if body_lines is not None:
        for line in body_lines:
            document.add_paragraph(line)
    else:
        document.add_paragraph("Senior Software Engineer")
        contact = document.add_paragraph("London, UK | ")
        if linkedin_link:
            _add_hyperlink(contact, "https://www.linkedin.com/in/ada-lovelace", "LinkedIn")
        document.add_heading("Summary", level=1)
        document.add_paragraph(
            "Backend engineer with 6 years of experience building data platforms in Python."
        )
        document.add_heading("Skills", level=1)
        if with_table:
            table = document.add_table(rows=2, cols=2)
            table.cell(0, 0).text = "Languages"
            table.cell(0, 1).text = "Python, TypeScript, SQL"
            table.cell(1, 0).text = "Databases"
            table.cell(1, 1).text = "PostgreSQL, Redis"
        document.add_heading("Experience", level=1)
        document.add_paragraph("Analytical Engines Ltd - Senior Software Engineer (Full-time)")
        document.add_paragraph("Jan 2021 - Present")
        document.add_paragraph(
            "Led migration of the billing service to FastAPI, reducing p95 latency by 40%.",
            style="List Bullet",
        )
        document.add_paragraph("\u2022 Mentored 4 junior engineers.")
        document.add_heading("Education", level=1)
        document.add_paragraph("University of London - BSc Computer Science, 2014 - 2018")
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def make_image_only_docx() -> bytes:
    document = docx.Document()
    document.add_picture(io.BytesIO(png_bytes()))
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def make_empty_docx() -> bytes:
    buffer = io.BytesIO()
    docx.Document().save(buffer)
    return buffer.getvalue()


def make_zip_without_word_document() -> bytes:
    import zipfile

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("readme.txt", "not a word document")
    return buffer.getvalue()


def make_macro_docx() -> bytes:
    """A DOCX whose content types declare a macro-enabled main part."""
    import zipfile

    source = zipfile.ZipFile(io.BytesIO(make_docx()))
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for item in source.infolist():
            content = source.read(item.filename)
            if item.filename == "[Content_Types].xml":
                content = content.replace(
                    b"wordprocessingml.document.main+xml",
                    b"ms-word.document.macroEnabled.main+xml",
                )
            archive.writestr(item, content)
    return buffer.getvalue()
