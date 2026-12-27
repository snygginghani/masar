from __future__ import annotations

import asyncio
import json
import sqlite3
from io import BytesIO
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from masar_app import app as app_module
from pypdf import PdfReader


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir()
    monkeypatch.setattr(app_module, "DATA_DIR", tmp_path)
    monkeypatch.setattr(app_module, "UPLOAD_DIR", upload_dir)
    monkeypatch.setattr(app_module, "DB_PATH", tmp_path / "test.db")
    app_module.runtime_secrets["ai_provider"] = "openrouter"
    app_module.runtime_secrets["openrouter_key"] = ""
    app_module.runtime_secrets["openai_key"] = ""
    app_module.runtime_secrets["ollama"] = {
        "base_url": "http://127.0.0.1:11434",
        "model": "qwen3.5:4b",
        "search_api_key": "",
        "searxng_url": "",
        "connected": False,
        "models": [],
    }
    app_module.runtime_secrets["smtp"] = {}
    app_module.init_db()
    return TestClient(app_module.app)


def profile_payload() -> dict:
    return {
        "full_name": "Dana Haddad",
        "email": "dana@example.com",
        "phone": "+962 7 9000 0000",
        "city": "Amman",
        "country": "Jordan",
        "university": "University of Jordan",
        "degree": "BSc Computer Science",
        "graduation": "June 2027",
        "preferred_roles": ["Data science intern"],
        "disciplines": ["Computer science", "Data science"],
        "search_locations": ["Amman"],
        "skills": ["Python", "SQL", "pandas"],
        "workplace": ["On-site", "Hybrid"],
        "ai_consent": True,
    }


def test_profile_cv_and_demo_safety(client: TestClient) -> None:
    assert client.get("/api/health").json()["status"] == "ok"
    assert client.put("/api/profile", json=profile_payload()).status_code == 200

    cv = b"Dana Haddad\nComputer Science student\nPython, SQL, pandas\nBuilt a classification project."
    response = client.post("/api/cv", files={"file": ("Dana-CV.txt", cv, "text/plain")})
    assert response.status_code == 200
    assert response.json()["characters"] > 40

    assert client.post("/api/jobs/demo", json={}).status_code == 200
    state = client.get("/api/state").json()
    assert state["profile"]["cv_ready"] is True
    assert len(state["jobs"]) == 3
    assert all(job["demo"] for job in state["jobs"])

    demo_id = state["jobs"][0]["id"]
    blocked = client.patch(f"/api/jobs/{demo_id}/selection", json={"selected": True})
    assert blocked.status_code == 409


@pytest.fixture()
def real_job(client: TestClient) -> str:
    client.put("/api/profile", json=profile_payload())
    client.post(
        "/api/cv",
        files={
            "file": (
                "Dana-CV.txt",
                b"Dana Haddad\nPython and SQL student with data analysis projects and strong communication.",
                "text/plain",
            )
        },
    )
    with sqlite3.connect(app_module.DB_PATH) as connection:
        connection.execute(
            """INSERT INTO jobs
            (id,title,company,location,workplace,employment_type,summary,requirements,url,source,
             contact_email,posted_date,match_score,match_reasons,gaps,selected,demo,verified,discovered_at)
            VALUES ('real-1','Data Intern','Example Co','Amman, Jordan','Hybrid','Internship',
                    'Analyze data','[\"Python\"]','https://example.com/job','Example Co',
                    'careers@example.com','Today',88,'[\"Python\"]','[]',0,0,1,'2026-08-29T00:00:00Z')"""
        )

    return "real-1"


@pytest.fixture()
def approved_draft(client, real_job, monkeypatch):
    client.patch(f"/api/jobs/{real_job}/selection", json={"selected": True})
    result = client.post("/api/applications/prepare", json={"job_ids": [real_job]})
    draft = result.json()["application_ids"][0]
    assert client.patch(f"/api/applications/{draft}", json={"approved": True}).is_success
    monkeypatch.setitem(app_module.runtime_secrets, "smtp", {"password": "test"})
    return draft


def test_deselect_requires_fresh_approval(client, real_job, approved_draft):
    selection = f"/api/jobs/{real_job}/selection"
    assert client.patch(selection, json={"selected": False}).is_success
    assert client.patch(f"/api/applications/{approved_draft}", json={"approved": True}).status_code == 409
    assert client.patch(selection, json={"selected": True}).is_success
    assert not client.get("/api/state").json()["applications"][0]["approved"]


def test_edit_requires_separate_approval(client, approved_draft):
    url = f"/api/applications/{approved_draft}"
    assert client.patch(url, json={"body": "Changed", "approved": True}).status_code == 422
    assert client.patch(url, json={"body": "Changed"}).is_success
    assert not client.get("/api/state").json()["applications"][0]["approved"]


def test_overlapping_sends_and_sent_edits(client, approved_draft, monkeypatch):
    payload = {"application_ids": [approved_draft], "confirm_send": True}
    url = f"/api/applications/{approved_draft}"
    calls = []

    def deliver(application, profile):
        calls.append(application["id"])
        if len(calls) == 1:
            assert client.post("/api/applications/send", json=payload).json()["sent"] == []
            assert client.patch(url, json={"subject": "Changed"}).status_code == 409

    monkeypatch.setattr(app_module, "send_one_email", deliver)
    assert client.post("/api/applications/send", json=payload).json()["sent"] == [approved_draft]
    assert calls == [approved_draft]
    assert client.patch(url, json={"subject": "Changed"}).status_code == 409


def test_late_draft_cannot_overwrite_sent_email(client, real_job, approved_draft, monkeypatch):
    async def delayed_draft(*args):
        payload = {"application_ids": [approved_draft], "confirm_send": True}
        assert client.post("/api/applications/send", json=payload).json()["sent"] == [approved_draft]
        return "Late subject", "Late body"

    monkeypatch.setattr(app_module, "generate_draft", delayed_draft)
    monkeypatch.setattr(app_module, "send_one_email", lambda *args: None)
    result = client.post("/api/applications/prepare", json={"job_ids": [real_job]})
    assert result.json()["count"] == 0
    assert client.get("/api/state").json()["applications"][0]["status"] == "sent"


def test_retry_after_smtp_error(client, approved_draft, monkeypatch):
    payload = {"application_ids": [approved_draft], "confirm_send": True}

    def offline(*args):
        raise OSError("Offline")

    monkeypatch.setattr(app_module, "send_one_email", offline)
    assert client.post("/api/applications/send", json=payload).json()["failed"]
    monkeypatch.setattr(app_module, "send_one_email", lambda *args: None)
    assert client.post("/api/applications/send", json=payload).json()["sent"] == [approved_draft]


def test_approval_gates_for_real_job(client: TestClient, real_job: str) -> None:
    # Preparation ignores jobs that were not explicitly selected.
    result = client.post("/api/applications/prepare", json={"job_ids": ["real-1"]})
    assert result.json()["count"] == 0

    client.patch("/api/jobs/real-1/selection", json={"selected": True})
    result = client.post("/api/applications/prepare", json={"job_ids": ["real-1"]})
    assert result.status_code == 200
    assert result.json()["count"] == 1

    state = client.get("/api/state").json()
    application = state["applications"][0]
    assert application["approved"] is False
    assert application["status"] == "draft"

    client.patch(f"/api/applications/{application['id']}", json={"approved": True})
    send = client.post(
        "/api/applications/send",
        json={"application_ids": [application["id"]], "confirm_send": True},
    )
    assert send.status_code == 409
    assert "Connect your email" in send.json()["detail"]


def test_url_verifier_rejects_local_addresses() -> None:
    assert asyncio.run(app_module.verify_url("http://127.0.0.1:8765/api/health")) is False
    assert asyncio.run(app_module.verify_url("http://localhost:8765")) is False


def test_job_parser_accepts_structured_object_and_content_parts() -> None:
    content = [
        {"type": "text", "text": '```json\n{"jobs":[{"title":"AI Intern"}]}\n```'},
    ]
    assert app_module.extract_json_array(content) == [{"title": "AI Intern"}]


def test_prepare_opportunity_enforces_quality_rules() -> None:
    base = {
        "company": "Example AI",
        "title": "Senior AI Engineer",
        "location": "Amman, Jordan",
        "url": "https://example.com/jobs/ai",
        "confidence_score": 90,
    }
    assert app_module.prepare_opportunity(base, "open_roles", career_level="early") is None
    assert app_module.prepare_opportunity(base, "open_roles")["employment_type"] == "Not stated"

    outreach = app_module.prepare_opportunity(
        {
            **base,
            "title": "Company profile",
            "url": "https://example.com/about",
            "contact_email": "careers@example.com",
            "match_score": "88",
        },
        "company_outreach",
    )
    assert outreach is not None
    assert outreach["opportunity_kind"] == "outreach"
    assert outreach["title"] == "Career Inquiry"
    assert outreach["contact_email"] == "careers@example.com"


def test_three_track_discovery_deduplicates_and_verifies_contacts(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    client.put("/api/profile", json=profile_payload())
    client.post(
        "/api/cv",
        files={
            "file": (
                "Dana-CV.txt",
                b"Dana Haddad\nAI student with Python, SQL, machine learning and data analysis projects.",
                "text/plain",
            )
        },
    )

    async def fake_research(**kwargs):
        if kwargs["track"] == "open_roles":
            return ([{
                "title": "AI Intern",
                "company": "Alpha AI",
                "location": "Amman, Jordan",
                "url": "https://alpha.example/jobs/ai-intern",
                "source": "Alpha careers",
                "match_score": 91,
                "confidence_score": 94,
                "requirements": ["Python"],
                "match_reasons": ["Python projects"],
            }], 5)
        return ([
            {
                "company": "Alpha AI",
                "location": "Amman, Jordan",
                "url": "https://alpha.example/about",
                "summary": "AI company",
                "match_score": 87,
                "confidence_score": 90,
            },
            {
                "company": "Beta Data",
                "location": "Amman, Jordan",
                "url": "https://beta.example/careers",
                "summary": "Data engineering consultancy",
                "contact_email": "jobs@beta.example",
                "match_score": 84,
                "confidence_score": 89,
            },
        ], 6)

    async def fake_inspect(url: str, contact_email: str = ""):
        return {"reachable": True, "email_present": False}

    monkeypatch.setattr(app_module, "research_opportunity_track", fake_research)
    monkeypatch.setattr(app_module, "inspect_source", fake_inspect)
    response = client.post(
        "/api/jobs/discover",
        json={
            "keywords": "AI, data science",
            "location": "Amman, Jordan",
            "max_results": 6,
            "include_outreach": True,
        },
    )
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["openings"] == 1
    assert result["outreach"] == 1
    assert result["sources_scanned"] == 17

    jobs = client.get("/api/state").json()["jobs"]
    assert len(jobs) == 2
    assert {job["opportunity_kind"] for job in jobs} == {"opening", "outreach"}
    beta = next(job for job in jobs if job["company"] == "Beta Data")
    assert beta["contact_email"] == ""
    assert beta["confidence_score"] == 82
    assert any("could not be confirmed" in gap for gap in beta["gaps"])


def test_location_quality_rule_uses_runtime_search_target() -> None:
    item = {
        "company": "Atelier Exemple",
        "title": "Architecture Intern",
        "location": "Paris, France",
        "url": "https://example.fr/careers/intern",
        "confidence_score": 91,
    }
    assert app_module.prepare_opportunity(item, "open_roles", "Paris", "France") is not None
    assert app_module.prepare_opportunity(item, "open_roles", "Berlin", "Germany") is None


def test_company_key_collapses_descriptive_and_legal_suffixes() -> None:
    assert app_module.company_key("Zain Jordan (Zain Careers)") == app_module.company_key("Zain Jordan")
    assert app_module.company_key("Example Labs, LLC") == app_module.company_key("Example Labs")


def test_ai_dispatch_uses_selected_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    async def fake_openai(*args, **kwargs):
        calls.append("openai")
        return {"content": "ok"}

    monkeypatch.setattr(app_module, "openai_chat", fake_openai)
    app_module.runtime_secrets["ai_provider"] = "openai"
    result = asyncio.run(app_module.ai_chat([{"role": "user", "content": "hello"}]))
    assert result["content"] == "ok"
    assert calls == ["openai"]


def test_system_capabilities_has_actionable_recommendation(client: TestClient) -> None:
    response = client.get("/api/system/capabilities")
    assert response.status_code == 200
    data = response.json()
    assert data["memory_gb"] >= 0
    assert data["recommendation"]["model"].startswith("qwen3.5:")
    assert data["recommendation"]["download_size"]


def test_public_contact_enrichment_keeps_only_verified_professional_contacts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    jobs = [{
        "company": "Example Labs",
        "url": "https://example.com/careers",
        "official_domain": "example.com",
        "contact_email": "",
        "contact_name": "",
        "contact_role": "",
        "public_contacts": [],
    }]

    async def fake_research(*args, **kwargs):
        return ([
            {
                "company": "Example Labs, LLC",
                "name": "Dana Recruiter",
                "role": "Talent Acquisition Partner",
                "email": "dana@example.com",
                "url": "https://example.com/team/dana",
                "source": "Example team page",
            },
            {
                "company": "Example Labs",
                "name": "Pat Engineer",
                "role": "Software Engineer",
                "email": "pat@gmail.com",
                "url": "https://example.com/team/pat",
                "source": "Example team page",
            },
        ], 2)

    async def fake_inspect(url: str, email: str = "", name: str = "", company: str = ""):
        return {
            "reachable": True,
            "email_present": email == "dana@example.com",
            "name_present": name == "Dana Recruiter",
            "hr_signal": True,
            "company_present": company == "Example Labs",
        }

    monkeypatch.setattr(app_module, "research_public_contacts", fake_research)
    monkeypatch.setattr(app_module, "inspect_source", fake_inspect)
    count, sources = asyncio.run(
        app_module.enrich_public_contacts(jobs, field="Biology", location="Paris", country="France")
    )
    assert count == 1
    assert sources == 2
    assert jobs[0]["public_contacts"][0]["email"] == "dana@example.com"
    assert jobs[0]["public_contacts"][0]["source_type"] == "official_company_page"
    assert jobs[0]["contact_name"] == "Dana Recruiter"
    assert all(contact["email"] != "pat@gmail.com" for contact in jobs[0]["public_contacts"])


def test_public_contact_research_uses_small_company_batches(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    batch_sizes: list[int] = []
    jobs = [
        {
            "company": f"Company {index}",
            "url": f"https://company{index}.example/careers",
            "official_domain": f"company{index}.example",
            "public_contacts": [],
        }
        for index in range(9)
    ]

    async def fake_batch(batch, **kwargs):
        batch_sizes.append(len(batch))
        company = batch[0]["company"]
        return ([{
            "company": company,
            "name": f"Recruiter at {company}",
            "role": "Recruiter",
            "email": "",
            "url": f"https://linkedin.com/in/recruiter-{company.lower().replace(' ', '-')}",
            "source": "LinkedIn",
            "source_type": "linkedin_profile",
        }], 2)

    monkeypatch.setattr(app_module, "research_public_contacts_batch", fake_batch)
    contacts, sources = asyncio.run(
        app_module.research_public_contacts(
            jobs, field="Data Science", location="Amman", country="Jordan"
        )
    )
    assert sorted(batch_sizes) == [1, 4, 4]
    assert len(contacts) == 3
    assert sources == 6


def test_public_contact_source_type_is_inferred_from_verified_url() -> None:
    job = {"official_domain": "example.com"}
    assert app_module.public_contact_source_type(
        "https://www.linkedin.com/in/dana-recruiter", job
    ) == "linkedin_profile"
    assert app_module.public_contact_source_type(
        "https://linkedin.com/posts/dana_hiring-activity-123", job
    ) == "linkedin_post"
    assert app_module.public_contact_source_type(
        "https://careers.example.com/people", job
    ) == "official_company_page"


def test_cv_review_export_and_stale_source_guard(client: TestClient) -> None:
    client.put("/api/profile", json=profile_payload())
    source = b"Dana Haddad\ndana@example.com\nEDUCATION\nBSc Computer Science\nEXPERIENCE\nBuilt data science tools for 500 students.\nSKILLS\nPython, SQL\nPROJECTS\nDeveloped reporting tools with 23 tests."
    client.post("/api/cv", files={"file": ("cv.txt", source, "text/plain")})
    result = client.post("/api/cv/review", json={"use_ai": False})
    assert result.status_code == 200
    review = result.json()["review"]
    assert review["score"] == sum(item["score"] for item in review["criteria"])
    assert review["rewrite_mode"] == "original"
    edited = review["document"]
    edited["sections"] = [{"heading": "Experience", "body": "## Analyst\n- Built reporting tools for 500 students.\n- Escaped <script> & content."}]
    assert client.put("/api/cv/review/document", json={"source_hash":review["source_hash"], "document":edited}).status_code == 200
    pdf = client.get("/api/cv/review/pdf?download=true")
    assert pdf.status_code == 200
    assert "attachment" in pdf.headers["content-disposition"]
    parsed = PdfReader(BytesIO(pdf.content))
    text = "".join(page.extract_text() for page in parsed.pages)
    assert "500 students" in text and "<script>" in text
    assert client.post("/api/cv/review/use", json={"source_hash":review["source_hash"],"confirmed":False}).status_code == 422
    # A profile change invalidates the review, export, saved edits and adoption.
    updated = profile_payload(); updated["preferred_roles"] = ["Design intern"]
    client.put("/api/profile", json=updated)
    assert client.get("/api/state").json()["cv_review"]["stale"] is True
    assert client.get("/api/cv/review/pdf").status_code == 409
    assert client.put("/api/cv/review/document", json={"source_hash":review["source_hash"],"document":edited}).status_code == 409
    assert client.post("/api/cv/review/use", json={"source_hash":review["source_hash"],"confirmed":True}).status_code == 409


def test_cv_rewrite_consent_and_evidence_validation(client: TestClient, monkeypatch) -> None:
    profile = profile_payload(); profile["ai_consent"] = False
    client.put("/api/profile", json=profile)
    source = b"Dana Haddad built data tools for 500 students using Python and SQL."
    client.post("/api/cv", files={"file":("cv.txt",source,"text/plain")})
    app_module.runtime_secrets["openrouter_key"] = "test-only-key"
    assert client.post("/api/cv/review",json={"use_ai":True}).status_code == 409
    profile["ai_consent"] = True
    client.put("/api/profile",json=profile)
    client.post("/api/cv/review",json={"use_ai":False})
    original = client.get("/api/state").json()["cv_review"]
    async def unsupported(*args, **kwargs):
        return {"content":json.dumps({"name":"Dana Haddad","sections":[{"heading":"Experience","body":"Built a rocket.","evidence":"This quote was invented by the model."}]})}
    monkeypatch.setattr(app_module,"ai_chat",unsupported)
    assert client.post("/api/cv/review",json={"use_ai":True}).status_code == 502
    assert client.get("/api/state").json()["cv_review"]["document"] == original["document"]


def test_adopt_cv_preserves_original_and_clear_removes_versions(client: TestClient) -> None:
    client.put("/api/profile",json=profile_payload())
    client.post("/api/cv",files={"file":("cv.txt",b"Dana Haddad built data tools for 500 students using Python and SQL.","text/plain")})
    original_files = set(app_module.UPLOAD_DIR.iterdir())
    review = client.post("/api/cv/review",json={"use_ai":False}).json()["review"]
    response = client.post("/api/cv/review/use",json={"source_hash":review["source_hash"],"confirmed":True})
    assert response.status_code == 200
    assert original_files.issubset(set(app_module.UPLOAD_DIR.iterdir()))
    assert response.json()["profile"]["cv_filename"] == "Masar-CV.pdf"
    client.delete("/api/data")
    assert client.get("/api/state").json()["cv_review"] is None
    assert not list(app_module.UPLOAD_DIR.iterdir())


def test_cv_rewrite_valid_evidence_and_edited_label(client: TestClient, monkeypatch) -> None:
    client.put("/api/profile", json=profile_payload())
    source = "Dana Haddad built data tools for 500 students using Python and SQL."
    client.post("/api/cv", files={"file": ("cv.txt", source.encode(), "text/plain")})
    app_module.runtime_secrets["openrouter_key"] = "test-only-key"
    async def supported(*args, **kwargs):
        return {"content": json.dumps({"name": "Dana Haddad", "sections": [{"heading": "Projects", "body": "- Built data tools for 500 students using Python and SQL.", "evidence": source}]})}
    monkeypatch.setattr(app_module, "ai_chat", supported)
    result = client.post("/api/cv/review", json={"use_ai": True})
    assert result.status_code == 200
    review = result.json()["review"]
    assert review["rewrite_mode"] == "assisted"
    review["document"]["headline"] = "Data science student"
    edited = client.put("/api/cv/review/document", json={"source_hash": review["source_hash"], "document": review["document"]})
    assert edited.json()["review"]["rewrite_mode"] == "edited"
    repeated = client.post("/api/cv/review", json={"use_ai": False}).json()["review"]
    assert repeated["document"]["headline"] == "Data science student"
    assert repeated["rewrite_mode"] == "edited"
    assert client.get("/api/cv/review/pdf").content.startswith(b"%PDF")


def test_profile_extraction_requires_consent_and_does_not_save(client, monkeypatch):
    client.put("/api/profile", json=profile_payload())
    client.post("/api/cv", files={"file": ("cv.txt", b"Dana Haddad has built Python and SQL tools for 500 students.", "text/plain")})
    original = client.get("/api/state").json()["profile"]
    assert client.post("/api/profile/extract", json={}).status_code == 422
    assert client.post("/api/profile/extract", json={"consent": True}).status_code == 409
    async def fake_extraction(*args):
        return {"suggestions": [{"field": "full_name", "value": "Dana Haddad"}], "model": {}, "rejected_fields": []}
    monkeypatch.setattr(app_module, "extract_profile", fake_extraction)
    result = client.post("/api/profile/extract", json={"consent": True})
    assert result.status_code == 200
    assert result.json()["source_hash"] == client.get("/api/profile/extraction-source").json()["source_hash"]
    assert client.get("/api/state").json()["profile"] == original
    async def changing_source(*args):
        with app_module.db() as connection:
            connection.execute("UPDATE profile SET cv_text='New CV text' WHERE id=1")
        return {"suggestions": []}
    monkeypatch.setattr(app_module, "extract_profile", changing_source)
    assert client.post("/api/profile/extract", json={"consent": True}).status_code == 409


@pytest.mark.parametrize("port", [465, 587])
def test_smtp_verification_transport(monkeypatch, port):
    from unittest.mock import MagicMock
    plain, secure = MagicMock(), MagicMock()
    monkeypatch.setattr(app_module.smtplib, "SMTP", plain)
    monkeypatch.setattr(app_module.smtplib, "SMTP_SSL", secure)
    app_module.verify_smtp_credentials(dict(host="smtp.gmail.com", port=port,
                                           username="test@example.org", password="test"))
    selected, unused = (secure, plain) if port == 465 else (plain, secure)
    unused.assert_not_called()
    server = selected.return_value.__enter__.return_value
    assert server.starttls.call_count == (port == 587)
    server.login.assert_called_once_with("test@example.org", "test")
    server.send_message.assert_not_called()


def test_cv_first_preview_and_save(client, monkeypatch):
    cv = {"file": ("sample.txt", b"Example Person, student designer, example@company.org, github.com/example")}
    async def no_provider(*args):
        pytest.fail("Local preview must not send CV text")
    monkeypatch.setattr(app_module, "extract_profile", no_provider)
    result = client.post("/api/cv/preview", files=cv).json()
    assert {row["field"] for row in result["suggestions"]} == {"portfolio", "email"}
    assert not list(app_module.UPLOAD_DIR.iterdir())
    assert client.get("/api/state").json()["profile"] is None
    saved = client.post("/api/cv", files=cv, data={"profile": json.dumps(profile_payload())})
    assert saved.json()["profile"]["cv_ready"]
    before = client.get("/api/state").json()["profile"]
    assert client.post("/api/cv/preview", files=cv).is_success
    assert client.post("/api/cv", files=cv, data={"profile":"{}"}).status_code == 422
    assert client.get("/api/state").json()["profile"] == before


def test_bulk_email_check(client, monkeypatch):
    client.post("/api/jobs/demo")
    assert client.post("/api/jobs/check-emails").json()["results"] == []
    url = "https://example.org/careers"
    with app_module.db() as database:
        database.execute("UPDATE jobs SET demo=0,url=?,contact_email=?,public_contacts=? WHERE id=(SELECT id FROM jobs LIMIT 1)",
                         (url, "jobs@example.org", json.dumps([dict(email="hr@example.org",url=url)])))
    calls = []
    async def mock_source(page):
        calls.append(page)
        return {"published": app_module.published_emails("xjobs@example.org HR@example.org"), "reachable":True}
    monkeypatch.setattr(app_module, "inspect_source", mock_source)
    data = client.post("/api/jobs/check-emails").json()
    assert calls == [url]
    assert {item["email"]:item["status"] for item in data["results"]} == {
        "jobs@example.org":"missing", "hr@example.org":"published"}


def test_cv_only_no_identity_or_preferences(client, monkeypatch):
    cv = {"file": ("design.txt", b"Design coursework and prototyping experience with Figma and Sketch.")}
    result = client.post("/api/cv/start", files=cv).json()
    assert result["facts"] == {}
    assert client.post("/api/cv/start", files=cv).status_code == 409
    assert client.get("/api/state").json()["profile"]["data"] == {}
    calls = []
    async def track(**kwargs):
        calls.append(kwargs)
        return [], 0
    monkeypatch.setattr(app_module, "research_opportunity_track", track)
    request = {"cv_only": True, "cv_version": result["version"]}
    assert client.post("/api/jobs/discover", json=request).status_code == 200
    assert len(calls) == 3
    assert all(not c["profile"] and c["location"] == "Remote" and "Figma" in c["cv_text"] for c in calls)
    client.put("/api/profile", json=profile_payload())
    assert client.post("/api/jobs/discover", json=request).status_code == 409
    saved = client.post("/api/cv/start").json()
    assert saved["facts"] == {}
    assert client.get("/api/state").json()["profile"]["data"]["full_name"] == "Dana Haddad"
    assert client.post("/api/jobs/discover", json={**request, "cv_version":saved["version"]}).is_success
    assert calls[-1]["profile"] == {}
