"""Tests for Part 17 (instant answers from circulars), attachments and the CSV export.
Run from the backend folder: python -m pytest -q

The API tests run with the semantic matcher off (see conftest.py), so answers use TF-IDF here.
"""
import base64
import csv
import io
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import answers  # noqa: E402
import app as app_module  # noqa: E402
from conftest import sign_in  # noqa: E402

TIMETABLE = "aai/academics/academics-concerns/time-table"
STUDENT, OTHER_STUDENT = "12300001", "12300002"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
b64 = lambda data: base64.b64encode(data).decode()  # noqa: E731


def tiny_pdf(text: str) -> bytes:
    """A one-page PDF with `text` on it, with a correct cross-reference table."""
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R"
        b" /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offsets = b"%PDF-1.4\n", []
    for i, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return out


# ---------------------------------------------------------------- Part 17: instant answers

def test_questions_and_problems_are_told_apart():
    assert answers.is_question("How do I download my fee receipt?")
    assert answers.is_question("what is the last date to pay the fee")
    assert answers.is_question("duty leave kaise apply kare")
    assert not answers.is_question("fan not working in my room")
    assert not answers.is_question("tap leaking in washroom of BH-4")


def test_circular_files_are_split_into_passages():
    docs = answers.load_files()
    assert docs and all(d["sample"] for d in docs if d["id"].startswith("file:sample-"))
    assert "README" not in {d["title"] for d in docs}
    parts = answers.split_passages("## One\nFirst part. " + "Long sentence here. " * 60 + "\n\n## Two\nSecond.")
    assert parts[0][0] == "One" and parts[-1] == ("Two", "Second.")
    assert all(len(p) <= answers.PASSAGE_CHARS + 40 for _, p in parts)


def test_answers_a_question_but_not_a_complaint(anon):
    r = anon.post("/api/answers", json={"description": "How do I download my fee receipt?"}).json()
    assert r["question"] and r["method"] == "tfidf"
    assert r["answers"] and r["answers"][0]["heading"] == "Downloading a fee receipt"
    assert r["answers"][0]["sample"] is True and r["answers"][0]["source"]
    r = anon.post("/api/answers", json={"description": "fan not working in my room since yesterday"}).json()
    assert not r["question"] and r["answers"] == []


def test_feedback_is_counted_on_the_dashboard(client):
    hit = client.post("/api/answers", json={"description": "how to get library no dues certificate"}).json()["answers"][0]
    assert client.post("/api/answers/feedback", json={"circular_id": hit["circular_id"], "helpful": True}).json() == {"saved": True}
    client.post("/api/answers/feedback", json={"circular_id": hit["circular_id"], "helpful": False})
    assert client.post("/api/answers/feedback", json={"circular_id": "file:nope", "helpful": True}).status_code == 400
    assert client.get("/api/stats").json()["instant_answers"] == {"helpful": 1, "not_helpful": 1}


def test_admin_adds_and_removes_circulars(client, anon):
    staff = sign_in(anon, "TRIAGE")
    body = {"title": "Convocation registration", "source": "Registrar, test",
            "text": "## Convocation registration\nRegister for the convocation in UMS before the closing date. "
                    "Gowns are collected from the convocation desk on the day before the ceremony."}
    assert anon.post("/api/circulars", json=body, headers=staff).status_code == 403
    added = client.post("/api/circulars", json=body).json()
    assert added["id"].startswith("db:") and added["passages"] == 1 and added["sample"] is False
    hit = client.post("/api/answers", json={"description": "how do I register for convocation?"}).json()["answers"]
    assert hit and hit[0]["circular_id"] == added["id"]
    assert any(c["id"] == added["id"] for c in anon.get("/api/circulars", headers=staff).json())

    assert client.post("/api/circulars", json={"title": "Too short", "text": "Hi."}).status_code == 400
    assert client.delete("/api/circulars/file:sample-library").status_code == 400
    assert client.delete(f"/api/circulars/{added['id']}").json() == {"ok": True}
    assert client.delete(f"/api/circulars/{added['id']}").status_code == 404
    assert all(c["id"] != added["id"] for c in client.get("/api/circulars").json())


def test_circular_from_a_pdf(client):
    pdf = tiny_pdf("Scholarship forms are submitted to the scholarship cell before the deadline each semester.")
    added = client.post("/api/circulars", json={"title": "Scholarship forms", "filename": "notice.pdf",
                                                "content_base64": b64(pdf)}).json()
    assert added["passages"] == 1
    text = next(c for c in client.get("/api/circulars").json() if c["id"] == added["id"])["text"]
    assert "scholarship cell" in text
    bad = client.post("/api/circulars", json={"title": "Bad", "filename": "x.docx", "content_base64": b64(b"PK..")})
    assert bad.status_code == 400 and ".pdf" in bad.json()["detail"]


# ---------------------------------------------------------------- attachments

def test_student_attaches_a_file_and_the_desk_downloads_it(anon):
    student, other = sign_in(anon, STUDENT), sign_in(anon, OTHER_STUDENT)
    r = anon.post("/api/requests", json={"description": "timetable clash", "topic_id": TIMETABLE}, headers=student).json()
    staff = sign_in(anon, r["desk"])
    a = anon.post(f"/api/requests/{r['id']}/attachments", json={"filename": "../../clash.png", "content_base64": b64(PNG)},
                  headers=student).json()
    assert a["filename"] == "clash.png" and a["size"] == len(PNG) and a["content_type"] == "image/png"

    got = anon.get(f"/api/attachments/{a['id']}", headers=staff)
    assert got.status_code == 200 and got.content == PNG
    assert got.headers["content-type"] == "image/png" and got.headers["x-content-type-options"] == "nosniff"
    assert "attachment" in got.headers["content-disposition"]
    assert anon.get(f"/api/attachments/{a['id']}", headers=other).status_code == 404
    assert anon.get(f"/api/attachments/{a['id']}").status_code == 401
    mine = anon.get("/api/my/requests", headers=student).json()
    assert [x["filename"] for x in mine[0]["attachments"]] == ["clash.png"]


def test_attachments_are_checked(anon):
    student = sign_in(anon, STUDENT)
    r = anon.post("/api/requests", json={"description": "timetable clash", "topic_id": TIMETABLE}, headers=student).json()
    url = f"/api/requests/{r['id']}/attachments"
    send = lambda name, data: anon.post(url, json={"filename": name, "content_base64": b64(data)}, headers=student)  # noqa: E731
    assert send("evil.html", b"<script>").status_code == 400          # not an allowed type
    assert send("fake.png", b"<script>alert(1)</script>").status_code == 400  # says PNG, is not
    assert send("big.pdf", b"%PDF-" + b"0" * (2 * 2**20)).status_code == 413
    assert anon.post(url, json={"filename": "x.png", "content_base64": "not base64!"}, headers=student).status_code == 400
    for i in range(5):
        assert send(f"p{i}.png", PNG).status_code == 200
    assert send("p6.png", PNG).status_code == 409                     # at most five
    other_desk = next(d for d in app_module.DESK_LABELS if d not in (r["desk"], "TRIAGE"))
    assert anon.post(url, json={"filename": "y.png", "content_base64": b64(PNG)},
                     headers=sign_in(anon, other_desk)).status_code == 404


# ---------------------------------------------------------------- export

def test_export_has_no_personal_details(client, anon):
    student = sign_in(anon, STUDENT)
    r = anon.post("/api/requests", json={"subject": "Secret subject", "description": "timetable clash, my phone 9876543210",
                                         "topic_id": TIMETABLE}, headers=student).json()
    client.post(f"/api/requests/{r['id']}/resolve", json={"desk": r["desk"], "note": "done"})
    res = client.get("/api/export/requests.csv")
    assert res.status_code == 200 and res.headers["content-type"].startswith("text/csv")
    rows = list(csv.DictReader(io.StringIO(res.text)))
    assert len(rows) == 1 and rows[0]["id"] == r["id"] and rows[0]["status"] == "resolved"
    assert rows[0]["first_desk"] == r["desk"] and rows[0]["hours_to_resolve"] != ""
    assert "Secret" not in res.text and "9876543210" not in res.text and STUDENT not in res.text
    # Staff get only requests that have been at their desk.
    other_desk = next(d for d in app_module.DESK_LABELS if d not in (r["desk"], "TRIAGE"))
    rows = list(csv.DictReader(io.StringIO(anon.get("/api/export/requests.csv", headers=sign_in(anon, other_desk)).text)))
    assert rows == []
    assert anon.get("/api/export/requests.csv", headers=student).status_code == 403
