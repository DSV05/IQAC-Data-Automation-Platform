"""Integration checks. IQAC_TEST_POSTGRES=1 creates and removes a disposable database."""
import io
import os
import subprocess
import uuid

import asyncpg
import httpx
import pytest
import pytest_asyncio
from openpyxl import Workbook, load_workbook
from reportlab.pdfgen.canvas import Canvas
from sqlalchemy import update
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.api.v1.endpoints import rag
from app.core.config import get_settings
from app.core.security import hash_password
from app.db.session import get_db
from app.main import create_app
from app.models.user import Department, User, UserRole

pytestmark = [pytest.mark.asyncio, pytest.mark.skipif(
    os.getenv("IQAC_TEST_POSTGRES") != "1", reason="requires a local PostgreSQL test server")]


@pytest_asyncio.fixture
async def platform(tmp_path, monkeypatch):
    settings = get_settings()
    url = make_url(settings.DATABASE_URL)
    name = "iqac_test_" + uuid.uuid4().hex
    control = await asyncpg.connect(url.set(drivername="postgresql").render_as_string(hide_password=False))
    await control.execute("CREATE DATABASE " + name)
    test_url = url.set(database=name)
    engine = create_async_engine(test_url)
    try:
        setup = await asyncpg.connect(test_url.set(drivername="postgresql").render_as_string(hide_password=False))
        try:
            await setup.execute('CREATE EXTENSION "uuid-ossp"; CREATE EXTENSION pg_trgm')
        finally:
            await setup.close()
        subprocess.run(["alembic", "upgrade", "head"], check=True, env={
            **os.environ, "DATABASE_URL": test_url.render_as_string(hide_password=False)})
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        app = create_app()

        # Services may commit mid-request; leave subsequent queries usable.
        async def request_session():
            async with sessions() as db:
                yield db
                await db.commit()

        app.dependency_overrides[get_db] = request_session
        monkeypatch.setattr(rag, "AsyncSessionLocal", sessions)
        for attr in ("UPLOAD_DIR", "EXCEL_TEMPLATE_DIR", "RAG_DOCS_DIR", "RAG_INDEX_DIR"):
            monkeypatch.setattr(settings, attr, str(tmp_path / attr))
        password = uuid.uuid4().hex + "Az9"
        hashed = hash_password(password)
        async with sessions.begin() as db:
            # The migrations seed departments. This scenario models one active department.
            await db.execute(update(Department).values(is_active=False))
            dept = Department(code="TEST", name="Integration department")
            db.add(dept)
            await db.flush()
            for role in UserRole:
                db.add(User(role=role, email=f"{role.value}@example.org", full_name=role.value,
                            department_id=dept.id, is_verified=True, hashed_password=hashed))
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test/api/v1/") as client:
            headers = {}
            for role in UserRole:
                login = await client.post("auth/login", json={"email": f"{role.value}@example.org", "password": password})
                login.raise_for_status()
                headers[role.value] = {"Authorization": "Bearer " + login.json()["access_token"]}
            yield client, headers, str(dept.id)
    finally:
        await engine.dispose()
        await control.execute("DROP DATABASE " + name + " WITH (FORCE)")
        await control.close()


async def test_department_reporting_cycle(platform):
    client, roles, dept = platform
    operator, coordinator, admin = (roles[r] for r in ("data_entry_operator", "department_coordinator", "iqac_admin"))
    year = "2025-26"
    report = {"report_type": "aishe", "academic_year": year, "final": True}
    assert (await client.post("reports/generate", params=report, headers=admin)).status_code == 400
    assert (await client.post("reports/generate", params=report, headers=coordinator)).status_code == 403
    for role, header in roles.items():
        is_admin = role in ("iqac_admin", "super_admin")
        can_export = is_admin or role == "department_coordinator"
        permissions = {
            "auth/me": True, "reports/types": True, "workflow/submissions": True,
            "uploads": role != "viewer", "validation/run": role != "viewer",
            "validation/export": can_export, "auth/users": is_admin, "audit": is_admin,
        }
        for path, allowed in permissions.items():
            response = await client.get(path, headers=header, params={"academic_year": year})
            assert response.status_code == (200 if allowed else 403), (role, path)
    label_url = "custom-columns/faculty/headers"
    assert (await client.put(label_url, json={"full_name": "Lecturer"}, headers=admin)).status_code == 200
    assert (await client.get(label_url, headers=operator)).json()["full_name"] == "Lecturer"
    assert (await client.put(label_url, json={"full_name":"Record ID"}, headers=admin)).status_code == 422
    csv = ("employee_id,Lecturer,gender,designation,qualification,employment_type,experience_teaching,department\n"
           "E1,Test Lecturer,male,professor,phd,permanent,5,TEST\n")
    upload = dict(data={"academic_year": year, "entity_type": "faculty"}, files={"file": ("sample.csv", csv)})
    preview = await client.post("uploads/preview", headers=operator, **upload)
    assert preview.json()["inserted_rows"] == 1
    assert preview.json()["preview_rows"] == [{"row": 2, "action": "Insert", "detail": "New record"}]
    assert (await client.get("uploads", headers=operator)).json()["total"] == 0
    job = (await client.post("uploads", headers=operator, **upload)).json()
    assert job["inserted_rows"] == 1
    audit = await client.get("audit", params={"upload_job_id": job["job_id"]}, headers=admin)
    assert audit.json()["total"] == 1
    assert (await client.delete("uploads/clear", headers=operator)).status_code == 403
    assert (await client.get("uploads/" + job["job_id"], headers=roles["viewer"])).status_code == 404
    query = {"question": "Active faculty by department", "academic_year": year}
    answer = (await client.post("ai-search/query", json=query, headers=roles["viewer"])).json()
    assert answer["rows"] == [{"department": "Integration department", "count": 1}]
    readiness = (await client.get("dashboard/readiness", params={"academic_year": year}, headers=operator)).json()
    assert readiness[0]["counts"] == {"faculty": 1, "students": 0, "research": 0}
    assert (await client.post("notifications/run-checks", headers=admin)).status_code == 200
    invalid = Workbook()
    invalid.active["C4"] = "{{unknown_field}}"
    invalid_file = io.BytesIO()
    invalid.save(invalid_file)
    invalid_template = (await client.post("excel-templates", headers=coordinator,
        data={"title":"Invalid template","report_type":"aishe"},
        files={"file":("invalid.xlsx",invalid_file.getvalue())})).json()
    rejected = await client.post(f"excel-templates/{invalid_template['id']}/activate", headers=coordinator)
    assert rejected.status_code == 400 and "Sheet!C4" in rejected.json()["detail"]
    template = Workbook()
    template.active["A1"] = "{{academic_year}}"
    buffer = io.BytesIO()
    template.save(buffer)
    item = (await client.post("excel-templates", headers=coordinator, data={"title":"Template","report_type":"aishe"},
                              files={"file":("example.xlsx",buffer.getvalue())})).json()
    assert (await client.post(f"excel-templates/{item['id']}/activate", headers=coordinator)).status_code == 200
    submission = (await client.post("workflow/submissions/submit", headers=coordinator,
                                    json={"department_id":dept,"academic_year":year})).json()
    url = "workflow/submissions/" + submission["id"]
    assert (await client.post(url+"/review", headers=admin, json={"decision":"approve"})).status_code == 200
    assert (await client.post(url+"/lock", headers=admin)).status_code == 200
    assert (await client.post("uploads", headers=operator, **upload)).status_code == 409
    final = await client.post("reports/generate", params=report, headers=admin)
    assert final.status_code == 200, final.text[:200]
    assert load_workbook(io.BytesIO(final.content)).active["A1"].value == year
    log = (await client.get("reports/history", headers=admin)).json()[0]
    assert log["provenance"]["template"] == item["id"]
    assert log["provenance"]["submissions"][submission["id"]] == submission["version"]
    stored = await client.get("reports/history/"+log["id"]+"/download", headers=admin)
    assert stored.content == final.content


@pytest.mark.skipif(os.getenv("IQAC_TEST_MODEL") != "1", reason="requires a configured embedding and chat model")
async def test_index_and_answer_from_pdf(platform, monkeypatch):
    client, roles, _ = platform
    pdf = io.BytesIO()
    canvas = Canvas(pdf)
    canvas.drawString(50, 700, "The fictional IQAC reference number for the archive is 731942.")
    canvas.save()
    from unittest.mock import AsyncMock
    from app.utils import rag_vectorstore
    with monkeypatch.context() as transient:
        transient.setattr(rag_vectorstore, "add_documents", AsyncMock(side_effect=ConnectionError("Provider offline")))
        uploaded = await client.post("rag/documents", headers=roles["department_coordinator"],
                                     data={"title":"Synthetic archive"}, files={"file":("archive.pdf",pdf.getvalue())})
    uploaded.raise_for_status()
    doc = (await client.get("rag/documents", headers=roles["viewer"])).json()[0]
    assert doc["status"] == "failed"
    retry = "rag/documents/" + doc["id"] + "/retry"
    assert (await client.post(retry, headers=roles["viewer"])).status_code == 403
    assert (await client.post(retry, headers=roles["department_coordinator"])).status_code == 202
    doc = (await client.get("rag/documents", headers=roles["viewer"])).json()[0]
    assert doc["status"] == "ready", doc.get("error_message")
    response = await client.post("rag/chat", headers=roles["viewer"], json={
        "document_id":doc["id"], "question":"What is the IQAC reference number for the archive?"})
    answer = response.json()
    assert "731942" in (answer["answer"] or ""), answer.get("error_message")
    assert any(source["page"] == 1 and source["document_id"] == doc["id"] for source in answer["sources"])
    counted = await client.post("ai-search/query", headers=roles["viewer"], json={
        "question": "How many faculty records are there in the faculty table? Return just the total count."})
    result = counted.json()
    assert result["status"] == "success", result.get("error_message")
    assert list(result["rows"][0].values()) == [0]


async def test_search_each_category_with_nullable_fields(platform):
    client, roles, dept = platform
    word = "searchfixture"
    examples = {
        "faculty": dict(employee_id="E1", full_name=word, gender="male", designation="professor",
                        qualification="phd", employment_type="permanent"),
        "students": dict(enrollment_no=word, full_name=word, gender="male", level="ug", duration_years=4,
                         year_of_admission=2025, current_year=1),
        "research": dict(title=word, authors=word, publication_year=2025, category="journal"),
        "patents": dict(title=word, application_number=word, inventors=word),
        "placements": dict(student_name=word, gender="female"),
        "mous": dict(partner_name=word, partner_type="academic"),
        "events": dict(title=word, event_type="conference"),
        "awards": dict(title=word, awarding_body=word, recipient_name=word, recipient_type="faculty"),
        "sdg": dict(title=word, activity_type=word, sdg_primary=1),
        "energy": dict(remarks=word),
        "water": dict(remarks=word),
        "waste": dict(remarks=word, waste_type="solid"),
        "funded_projects": dict(title=word, principal_investigator=word, funding_agency="dst"),
        "higher_studies": dict(student_name=word, gender="female", admitted_program=word, admitted_institute=word),
        "consultancy": dict(title=word, client_name=word, faculty_names=word),
    }
    for category, fields in examples.items():
        written = await client.post("master/"+category, headers=roles["super_admin"],
                                    json={**fields, "academic_year":"2025-26", "department_id":dept})
        assert written.status_code == 201, (category, written.text[:200])
        found = await client.get("global-search/", headers=roles["viewer"], params={
            "q":word, "categories":category, "academic_year":"2025-26"})
        assert found.json()["category_counts"] == {category: 1}, category
        assert found.json()["results"][0]["id"] == written.json()["id"]
    all_results = await client.get("global-search/", headers=roles["viewer"], params={"q":word})
    assert all_results.json()["total"] == len(examples)
