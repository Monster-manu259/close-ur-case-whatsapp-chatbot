"""
Offline API integration test — no API calls, no network.

Drives the real HTTP surface (POST /generate/zip -> GET /status/{job_id}) with
BaseAgent.call_llm stubbed, so the endpoint contract, the background job
runner, and the job store are all exercised end to end for free.

Run with:  python -m tests.api_offline_test
"""

from __future__ import annotations

import io
import os
import sys
import zipfile

from src.agents.base_agent import BaseAgent
from tests.pipeline_offline_test import fake_call_llm

# A tiny synthetic project: FastAPI routes + a SQLAlchemy model, so the
# Planner must switch Database Design ON and AI/ML Models OFF.
SAMPLE_PROJECT = {
    "requirements.txt": "fastapi==0.115.0\nsqlalchemy==2.0.30\nuvicorn==0.30.0\n",
    "main.py": (
        "from fastapi import FastAPI\n"
        "from models import Order\n\n"
        "app = FastAPI()\n\n"
        "@app.get('/orders')\n"
        "def list_orders():\n"
        "    return []\n"
    ),
    "models.py": (
        "from sqlalchemy import Column, Integer, String\n"
        "from sqlalchemy.orm import declarative_base\n\n"
        "Base = declarative_base()\n\n"
        "class Order(Base):\n"
        "    __tablename__ = 'orders'\n"
        "    id = Column(Integer, primary_key=True)\n"
        "    customer = Column(String)\n"
    ),
}


def build_sample_zip() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, body in SAMPLE_PROJECT.items():
            archive.writestr(f"sample-project/{name}", body)
    return buffer.getvalue()


def main() -> int:
    BaseAgent.call_llm = fake_call_llm  # type: ignore[method-assign]

    from fastapi.testclient import TestClient

    from main import app

    failures: list[str] = []

    def check(label: str, condition: bool, detail: str = "") -> None:
        if condition:
            print(f"  PASS  {label}")
        else:
            failures.append(label)
            print(f"  FAIL  {label} {detail}")

    with TestClient(app) as client:
        print("\n--- Unknown job ---")
        missing = client.get("/status/does-not-exist")
        check("unknown job returns 404", missing.status_code == 404,
              f"(got {missing.status_code})")

        print("\n--- Bad upload ---")
        bad = client.post(
            "/generate/zip",
            files={"file": ("notes.txt", b"not a zip", "text/plain")},
        )
        check("non-zip upload rejected with 400", bad.status_code == 400,
              f"(got {bad.status_code})")

        print("\n--- Queue a real run ---")
        # TestClient runs BackgroundTasks before returning, so by the time this
        # POST responds the pipeline has already finished.
        response = client.post(
            "/generate/zip",
            files={"file": ("sample-project.zip", build_sample_zip(), "application/zip")},
        )
        check("run accepted with 202", response.status_code == 202,
              f"(got {response.status_code}: {response.text[:200]})")
        if response.status_code != 202:
            return 1

        body = response.json()
        job_id = body["job_id"]
        check("job_id returned", bool(job_id))
        check("status_url points at the status endpoint",
              body["status_url"] == f"/status/{job_id}")

        print("\n--- Poll status ---")
        status_response = client.get(f"/status/{job_id}")
        check("status returns 200", status_response.status_code == 200,
              f"(got {status_response.status_code})")
        job = status_response.json()
        check("job completed", job["status"] == "completed",
              f"(status={job['status']}, error={job.get('error')})")

        if job["status"] != "completed":
            return 1

        result = job["result"]
        plan = result["section_plan"]["sections"]

        print("\n--- Planner decisions on the sample project ---")
        check("Database Design switched ON (SQLAlchemy present)",
              plan["database_design"] is True)
        check("AI/ML Models switched OFF (no ML libraries)",
              plan["ai_ml_models"] is False)
        check("API Documentation ON (FastAPI routes present)",
              plan["api_documentation"] is True)

        print("\n--- Result payload ---")
        check("document produced", bool(result["final_document"]))
        check("document written to disk",
              bool(result["document_path"]) and os.path.exists(result["document_path"]),
              f"(path={result['document_path']})")
        check("13 sections generated (14 minus skipped AI/ML)",
              result["counts"]["total"] == 13,
              f"(got {result['counts']['total']})")
        check("no section skipped silently",
              "ai_ml_models" not in result["sections"])
        doc = result["final_document"]
        check("AI/ML heading absent from document", "14. AI/ML Models" not in doc)
        check("Database Design heading present", "13. Database Design" in doc)

        print("\n--- Download endpoint ---")
        pdf = client.get(f"/download/{job_id}")
        check("PDF downloads with 200", pdf.status_code == 200,
              f"(got {pdf.status_code})")
        check("PDF has the right content type",
              pdf.headers.get("content-type") == "application/pdf",
              f"(got {pdf.headers.get('content-type')})")
        check("PDF body is a real PDF", pdf.content[:5] == b"%PDF-",
              f"(starts with {pdf.content[:8]!r})")

        md = client.get(f"/download/{job_id}", params={"format": "md"})
        check("Markdown downloads with 200", md.status_code == 200,
              f"(got {md.status_code})")
        check("Markdown body matches the generated document",
              md.text.strip() == result["final_document"].strip())

        missing_dl = client.get("/download/does-not-exist")
        check("download of unknown job returns 404",
              missing_dl.status_code == 404, f"(got {missing_dl.status_code})")

        print(f"\nDocument path: {result['document_path']}")
        print(f"PDF path: {result['pdf_path']}")
        print(f"PDF bytes served: {len(pdf.content)}")
        print(f"Section counts: {result['counts']}")

    if failures:
        print(f"\n{len(failures)} CHECK(S) FAILED")
        return 1
    print("\nALL CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
