"""Cross-user authorization checks.

Each test signs in as one user, then makes sure another user (or a guest)
can't see or change their data.
"""

from app import db
from app.models import Completion, Favorite, User


def login(app, client, username):
    with app.app_context():
        user = User(username=username)
        user.set_password("password")
        db.session.add(user)
        db.session.commit()
        user_id = user.id
    client.post("/login", data={"username": username, "password": "password"})
    return user_id


def test_cannot_reuse_another_users_completion_token(app, client):
    login(app, client, "cook1")
    client.post("/recipes/1/cook/save", data={"token": "shared"})
    client.post("/logout")
    cook2_id = login(app, client, "cook2")
    response = client.post("/recipes/1/cook/save", data={"token": "shared"})
    assert response.status_code == 403
    with app.app_context():
        assert Completion.query.filter_by(user_id=cook2_id).count() == 0


def test_guest_cannot_favorite(app, client):
    response = client.post("/recipes/1/favorite")
    assert "/login" in response.headers["Location"]
    with app.app_context():
        assert Favorite.query.count() == 0


def test_cooking_history_is_private(app, client):
    login(app, client, "cook1")
    client.post("/recipes/1/cook/save", data={"token": "a"})
    client.post("/logout")
    login(app, client, "cook2")
    history = client.get("/profile").get_data(as_text=True).split("Cooking history")[1]
    assert "Simple Scrambled Eggs" not in history
    assert "You haven't finished a recipe yet" in history