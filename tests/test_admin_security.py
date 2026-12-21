"""Staff console access control, knowledge-base editing and web security controls."""
import re

from app import create_app
from app.extensions import db
from app.models import AuditLog
from app.security import limiter
from tests.conftest import chat


def test_console_requires_login(client):
    res = client.get("/admin/")
    assert res.status_code == 302 and "/admin/login" in res.headers["Location"]


def test_wrong_password_is_generic_and_audited(client, app, staff):
    res = client.post("/admin/login", data={"email": staff[0], "password": "wrong"})
    assert b"Email or password is incorrect." in res.data
    with app.app_context():
        assert AuditLog.query.filter_by(event="login_failed").count() == 1


def test_account_locks_after_five_failures(client, staff):
    for _ in range(5):
        client.post("/admin/login", data={"email": staff[0], "password": "wrong"})
    res = client.post("/admin/login", data={"email": staff[0], "password": staff[1]})
    assert b"locked" in res.data


def test_dashboard_and_pages_render(admin_client):
    for url in ["/admin/", "/admin/waitlist", "/admin/conversations", "/admin/unanswered", "/admin/knowledge",
                "/admin/knowledge/new", "/admin/audit"]:
        assert admin_client.get(url).status_code == 200, url


def test_open_redirect_is_blocked(client, staff):
    res = client.post("/admin/login?next=https://evil.example", data={"email": staff[0], "password": staff[1]})
    assert res.headers["Location"].endswith("/admin/")


def test_csv_export_neutralises_formulas(admin_client, client):
    client.post("/api/waitlist", json={"name": "Mal Lory", "email": "m@x.com", "role": "Other", "phone": "+92 300 1234567"})
    csv = admin_client.get("/admin/waitlist.csv").data.decode()
    assert "'+92 300 1234567" in csv


def test_new_answer_is_used_immediately(admin_client, client):
    sid = client.post("/api/chat/session", json={}).get_json()["session_id"]
    assert chat(client, sid, "do you have an office in karachi")["intent"] == "fallback"
    res = admin_client.post("/admin/knowledge/new", data={
        "title": "Office locations", "patterns": "where is your office\ndo you have an office in karachi\noffice address",
        "answer": "Avtive is based at NSTP, NUST, Islamabad.", "quick_replies": "Talk to a human", "action": ""})
    assert res.status_code == 302
    assert chat(client, sid, "do you have an office in karachi")["intent"] == "office_locations"


def test_answer_validation(admin_client):
    res = admin_client.post("/admin/knowledge/new", data={"title": "", "patterns": "one", "answer": "short"})
    assert res.status_code == 200 and b"Add at least two example questions" in res.data


def test_logout(admin_client):
    admin_client.post("/admin/logout")
    assert admin_client.get("/admin/").status_code == 302


def test_security_headers(client):
    headers = client.get("/").headers
    assert "default-src 'self'" in headers["Content-Security-Policy"]
    assert headers["X-Frame-Options"] == "DENY"
    assert headers["X-Content-Type-Options"] == "nosniff"


def test_csrf_is_enforced_outside_tests():
    app = create_app("testing")
    app.config["TESTING"] = False
    c = app.test_client()
    assert c.post("/api/waitlist", json={}).status_code == 400
    token = re.search(r'name="csrf-token" content="([^"]+)"', c.get("/").data.decode()).group(1)
    res = c.post("/api/waitlist", json={"name": "Ali Raza", "email": "ali@x.com", "role": "Student"},
                 headers={"X-CSRF-Token": token})
    assert res.status_code == 201
    with app.app_context():
        db.drop_all()


def test_rate_limit(app, client):
    app.config["RATE_LIMIT_CHAT"] = 3
    limiter.reset()
    codes = [client.post("/api/chat/session", json={}).status_code for _ in range(4)]
    assert codes == [201, 201, 201, 429]
