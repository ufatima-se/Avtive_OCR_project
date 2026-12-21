import pytest

from app import create_app
from app.extensions import db
from app.models import StaffUser
from app.security import limiter
from app.services.chatbot import reset_index_cache

STAFF_EMAIL, STAFF_PASSWORD = "admin@avtive.app", "Str0ng!pass"


@pytest.fixture()
def app():
    application = create_app("testing")
    limiter.reset()
    reset_index_cache()
    yield application
    with application.app_context():
        db.session.remove()
        db.drop_all()


@pytest.fixture()
def client(app):
    return app.test_client()


@pytest.fixture()
def staff(app):
    with app.app_context():
        user = StaffUser(email=STAFF_EMAIL, name="Avtive Admin")
        user.set_password(STAFF_PASSWORD)
        db.session.add(user)
        db.session.commit()
    return STAFF_EMAIL, STAFF_PASSWORD


@pytest.fixture()
def admin_client(client, staff):
    client.post("/admin/login", data={"email": staff[0], "password": staff[1]})
    return client


def chat(client, session_id, text):
    res = client.post("/api/chat/message", json={"session_id": session_id, "message": text})
    assert res.status_code == 200, res.get_json()
    return res.get_json()["reply"]


@pytest.fixture()
def chat_session(client):
    res = client.post("/api/chat/session", json={})
    assert res.status_code == 201
    return res.get_json()["session_id"]
