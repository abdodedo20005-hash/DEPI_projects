from tests.conftest import PASSWORD


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_login_ok_and_me(client, login):
    h = login("hr")
    r = client.get("/auth/me", headers=h)
    assert r.status_code == 200 and r.json()["role"] == "hr"


def test_login_wrong_password(client):
    r = client.post("/auth/login", data={"username": "hr@tawzeef.example.com", "password": "nope-nope-1"})
    assert r.status_code == 401


def test_no_token_is_401(client):
    assert client.get("/auth/me").status_code == 401
    assert client.get("/hr/ping").status_code == 401


def test_garbage_token_is_401(client):
    assert client.get("/auth/me", headers={"Authorization": "Bearer abc.def.ghi"}).status_code == 401


def test_register_always_creates_candidate(client):
    r = client.post("/auth/register", json={"email": "new@example.com", "password": PASSWORD,
                                            "full_name": "New Person", "role": "admin"})
    assert r.status_code == 201 and r.json()["role"] == "candidate"
    assert client.post("/auth/register", json={"email": "new@example.com", "password": PASSWORD,
                                               "full_name": "New Person"}).status_code == 409


def test_register_validates_input(client):
    assert client.post("/auth/register", json={"email": "bad", "password": PASSWORD, "full_name": "Xx"}).status_code == 422
    assert client.post("/auth/register", json={"email": "a@b.co", "password": "short", "full_name": "Xx"}).status_code == 422
