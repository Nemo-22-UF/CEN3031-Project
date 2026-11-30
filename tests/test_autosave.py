"""Autosave guided cooking progress (#51)."""

from app import db
from app.models import RecipeProgress, User


def log_in(app, client, username="cook"):
    with app.app_context():
        user = User(username=username)
        user.set_password("secret123")
        db.session.add(user)
        db.session.commit()
    client.post("/login", data={"username": username, "password": "secret123"})


def test_cook_mode_resumes_at_saved_step(app, client):
    log_in(app, client)
    client.get("/recipes/1/cook?step=3")
    response = client.get("/recipes/1/cook")
    assert response.status_code == 302
    assert "step=3" in response.headers["Location"]


def test_start_over_goes_back_to_step_one(app, client):
    log_in(app, client)
    client.get("/recipes/1/cook?step=4")
    html = client.get("/recipes/1/cook?step=4").get_data(as_text=True)
    assert "Start over" in html
    client.get("/recipes/1/cook?step=1")
    assert client.get("/recipes/1/cook").status_code == 200


def test_started_recipes_show_continue(app, client):
    log_in(app, client)
    assert "Start cooking" in client.get("/recipes/1").get_data(as_text=True)
    client.get("/recipes/1/cook?step=2")
    assert "Continue cooking (step 2)" in client.get("/recipes/1").get_data(as_text=True)
    assert "Continue cooking →" in client.get("/recipes").get_data(as_text=True)


def test_finished_recipe_and_guests_start_at_step_one(app, client):
    assert "Step 1 of 6" in client.get("/recipes/1/cook").get_data(as_text=True)
    log_in(app, client)
    client.get("/recipes/1/cook?step=6")
    with app.app_context():
        RecipeProgress.query.one().status = "finished"
        db.session.commit()
    response = client.get("/recipes/1/cook")
    assert response.status_code == 200
    assert "Step 1 of 6" in response.get_data(as_text=True)


def test_only_my_progress(app, client):
    log_in(app, client, "cook1")
    client.get("/recipes/1/cook?step=3")
    client.post("/logout")
    log_in(app, client, "cook2")
    assert client.get("/recipes/1/cook").status_code == 200
    assert "Continue cooking" not in client.get("/recipes/1").get_data(as_text=True)
