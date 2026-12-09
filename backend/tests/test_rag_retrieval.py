import os
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings

from app.utils import rag_vectorstore as store
from app.utils.pdf_extractor import extract_pages


class ReportEmbeddings(Embeddings):
    """Deliberately rank similar reports ahead of the selected report."""

    def embed_documents(self, texts):
        return [[float("47" in text), 0.0] for text in texts]

    def embed_query(self, text):
        return [0.0, 0.0]


@pytest.mark.asyncio
async def test_selected_report_survives_competing_reports(tmp_path, monkeypatch):
    monkeypatch.setattr(store.settings, "RAG_INDEX_DIR", str(tmp_path))
    monkeypatch.setattr(store, "get_embeddings", ReportEmbeddings)
    question = "How many scholarships were awarded?"
    passages = [
        Document(page_content="Scholarships awarded: 52",
                 metadata={"document_id": "other", "page": page})
        for page in range(1, 31)
    ]
    passages.append(Document(page_content="Scholarships awarded: 47",
                             metadata={"document_id": "selected", "page": 7}))
    await store.add_documents(passages)
    matches = await store.similarity_search(question, 5, "selected")
    assert [(doc.page_content, doc.metadata["page"]) for doc, _ in matches] == [
        ("Scholarships awarded: 47", 7)
    ]
    assert await store.similarity_search(question, 5, "missing") == []
    assert len(await store.similarity_search(question, 5)) == 5


@pytest.mark.asyncio
@pytest.mark.parametrize("scope", [None, "annual"])
async def test_acronym_and_joined_table_label_recover_low_semantic_match(tmp_path, monkeypatch, scope):
    monkeypatch.setattr(store.settings, "RAG_INDEX_DIR", str(tmp_path))
    monkeypatch.setattr(store, "get_embeddings", ReportEmbeddings)
    passages = [Document(page_content="Activities of the IQAC committee",
                         metadata={"document_id": "annual", "page": i}) for i in range(20, 40)]
    passages.append(Document(page_content="IQAC / CIQA\ncoordinatorAlex Smith, office 47",
                             metadata={"document_id": "annual", "page": 10}))
    await store.add_documents(passages)
    matches = await store.similarity_search("Who was the IQAC / CIQA coordinator in the document?", 5, scope)
    assert any(doc.metadata["page"] == 10 for doc, _ in matches)


@pytest.mark.asyncio
async def test_exact_table_label_beats_related_fields(tmp_path, monkeypatch):
    monkeypatch.setattr(store.settings, "RAG_INDEX_DIR", str(tmp_path))
    monkeypatch.setattr(store, "get_embeddings", ReportEmbeddings)
    target = "Nature of University\nNature of University State Private University\nType of University\nType of University Unitary"
    documents = [Document(page_content="University campus type and recognition details",
                          metadata={"page": i}) for i in range(11, 21)]
    documents.append(Document(page_content=target + "\nOffice 47", metadata={"page": 10}))
    await store.add_documents(documents)
    for label, value in [("Type", "Unitary"), ("Nature", "State Private University")]:
        question = f"What is the {label} of University find and give me the answer from the document"
        [(passage, _)] = await store.similarity_search(question, 1)
        assert passage.metadata["page"] == 10
        assert store.matching_field_row(question, passage.page_content) == f"{label} of University {value}"


@pytest.fixture
def mixed_pdf(tmp_path):
    from PIL import Image, ImageDraw, ImageFont
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen.canvas import Canvas

    path = tmp_path / "annual-report.pdf"
    pdf = Canvas(str(path))
    pdf.drawString(65, 700, "Annual scholarship report")
    pdf.showPage()
    scan = Image.new("RGB", (1100, 200), "white")
    ImageDraw.Draw(scan).text(
        (25, 65), "Scholarships awarded: 47", fill="black",
        font=ImageFont.load_default(size=55),
    )
    pdf.drawImage(ImageReader(scan), 40, 500, width=500, height=100)
    pdf.save()
    return path


def test_reads_scanned_page_after_text_cover(mixed_pdf):
    cover, results = extract_pages(mixed_pdf)
    assert "Annual scholarship report" in cover
    assert "Scholarships awarded: 47" in results


def test_reads_interior_rows_of_scanned_grid(tmp_path):
    import re
    from PIL import Image, ImageDraw, ImageFont
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen.canvas import Canvas

    image = Image.new("RGB", (1100, 800), "white")
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=34)
    columns = (70, 380, 700, 1000)
    rows = [("Plant", "Units Shipped", "Employees"), ("Pune", "540", "146"),
            ("Jaipur", "310", "98"), ("Coimbatore", "415", "117"), ("Total", "1265", "361")]
    for i, row in enumerate(rows):
        for x, value in zip(columns, row):
            draw.text((x + 12, 212 + i * 72), value, fill="black", font=font)
    for x in columns:
        draw.line((x, 200, x, 560), fill="black", width=4)
    for y in range(200, 561, 72):
        draw.line((70, y, 1000, y), fill="black", width=4)
    path = tmp_path / "scanned-grid.pdf"
    pdf = Canvas(str(path), pagesize=image.size)
    pdf.drawImage(ImageReader(image), 0, 0, *image.size)
    pdf.save()
    [text] = extract_pages(path)
    assert re.search(r"Jaipur\s+310\s+98", text)


@pytest.mark.asyncio
async def test_plant_shipments_retain_column_labels(tmp_path, monkeypatch):
    from reportlab.pdfgen.canvas import Canvas
    from app.services.rag import RAGIngestionService

    path = tmp_path / "operations.pdf"
    pdf = Canvas(str(path))
    pdf.drawString(50, 740, "The company shipped 1,265 units during the quarter.")
    for i, row in enumerate([
        ("Plant", "Units Shipped", "Revenue", "Employees"),
        ("Pune", "540", "812.50", "146"),
        ("Jaipur", "310", "455.20", "98"),
        ("Coimbatore", "415", "603.75", "117"),
        ("Total", "1265", "1871.45", "361"),
    ]):
        for x, cell in zip([50, 170, 285, 410], row):
            pdf.drawString(x, 690 - 20 * i, cell)
    pdf.save()

    report = SimpleNamespace(id="operations", title="Operations", original_filename=path.name,
                             doc_type=SimpleNamespace(value="other"))
    chunks = RAGIngestionService(None)._split_into_chunks(extract_pages(path), report)
    monkeypatch.setattr(store.settings, "RAG_INDEX_DIR", str(tmp_path / "index"))
    monkeypatch.setattr(store, "get_embeddings", ReportEmbeddings)
    await store.add_documents(chunks)
    [(passage, _)] = await store.similarity_search("How many units did Jaipur ship?", 1, report.id)
    assert "Plant: Jaipur | Units Shipped: 310" in passage.page_content
    assert passage.metadata["page"] == 1


@pytest.mark.skipif(os.getenv("RAG_TEST_LOCAL_MODEL") != "1", reason="requires running Ollama")
@pytest.mark.asyncio
async def test_local_model_answers_from_scanned_page(mixed_pdf, tmp_path, monkeypatch):
    from app.services.rag import RAGChatService, RAGIngestionService
    from app.models.rag import RAGDocumentStatus
    import app.main  # Register ORM relationships as in the running API.

    assert store.settings.AI_PROVIDER == "ollama"
    monkeypatch.setattr(store.settings, "RAG_INDEX_DIR", str(tmp_path / "index"))
    monkeypatch.setattr(store.settings, "RAG_DOCS_DIR", str(tmp_path))
    doc = SimpleNamespace(id=uuid.uuid4(), stored_filename=mixed_pdf.name,
                          original_filename=mixed_pdf.name, title="Annual report",
                          doc_type=SimpleNamespace(value="annual_report"))
    db = AsyncMock()
    db.get.return_value = doc
    db.add = Mock()
    await RAGIngestionService(db).ingest(doc.id)
    assert doc.status == RAGDocumentStatus.READY, doc.error_message
    chat = RAGChatService(db)
    user_id = uuid.uuid4()
    reply = await chat.ask(user_id, "How many scholarships were awarded?", doc.id)
    assert reply["status"] == "success", reply["error_message"]
    assert "47" in reply["answer"]
    assert any(source["page"] == 2 and f"[Source {i}]" in reply["answer"]
               for i, source in enumerate(reply["sources"], 1))
    missing = await chat.ask(user_id, "What was the name of the scholarship recipient?", doc.id)
    assert missing["status"] == "success", missing["error_message"]
    assert any(word in missing["answer"].lower() for word in
               ("not", "isn't", "doesn't", "cannot", "can't", "couldn't", "no information"))
