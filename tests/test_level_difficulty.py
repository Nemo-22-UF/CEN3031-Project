import pytest
from app import db
from app.models import Recipe, RecipeIngredient, Ingredient, CookingStep, Tag, User, RecipeProgress, Completion

@pytest.fixture
def setup(app, client):
    app.config["TEST_UNLOCK_DIFFICULTY"]= True
    with app.app_context():
        user= User(username= "level_test")
        user.set_password("password")
        db.session.add(user)
        db.session.flush()
        user_id=user.id
        def recipe( name,steps):
            recipe= Recipe(base_servings=1, name=name)
            recipe.steps= [CookingStep(step_number=i, instruction=f"Step {i}") for i in range(1, steps+1)]
            db.session.add(recipe)
            db.session.flush()
            return recipe.id
        beginner=[ recipe(f"Beginner {i}", 2) for i in range(4)]
        home_cook=[ recipe(f"Home Cook {i}", 5) for i in range(4)]
        chef=[ recipe(f"Chef ", 9)]
        db.session.commit()
    client.post("/login", data={"username": "level_test", "password": "password"})
    return user_id, beginner, home_cook, chef

def stars(app, user_id, recipe_ids, stars):
    with app.app_context():
        for recipe_id, score in zip(recipe_ids, stars):
            progress= RecipeProgress.query.filter_by( user_id= user_id, recipe_id=recipe_id). first()
            if progress is None:
                progress= RecipeProgress(user_id= user_id, recipe_id= recipe_id)
                db.session.add(progress)
            progress.stars=max(progress.stars or 0, score)
            progress.status= "finished"
        db.session.commit()

def test_beginner_levels(client, setup):
    user_id, beginner, home_cook, chef= setup
    response= client.get(f"/recipes/{beginner[0]}")
    assert response.status_code==200


def test_home_cook_levels(client, setup):
    user_id, beginner, home_cook, chef= setup
    response= client.get(f"/recipes/{home_cook[0]}")
    assert response.status_code==403


def test_chef_levels(client, setup):
    user_id, beginner, home_cook, chef= setup
    response= client.get(f"/recipes/{chef[0]}")
    assert response.status_code==403

def test_unlock_home_cook(app, client, setup):
    user_id, beginner, home_cook, chef= setup
    stars(app, user_id, beginner, [3,3,1,3])
    response= client.get(f"/recipes/{home_cook[0]}")
    assert response.status_code==200

def test_unlock_chef(app, client, setup):
    user_id, beginner, home_cook, chef= setup
    stars(app, user_id, beginner, [3,3,1,3])
    stars(app, user_id, home_cook, [3,3,1,3])
    response= client.get(f"/recipes/{chef[0]}")
    assert response.status_code==200
def test_lock(client, setup):
    user_id, beginner, home_cook, chef= setup
    response= client.get(f"/recipes/{home_cook[0]}/cook")
    assert response.status_code==403
    

def test_locked_tier_names_the_tier_to_cook(client, setup):
    html = client.get("/recipes").get_data(as_text=True)
    assert "Home Cook Recipes" in html
    assert "Earn 10 more stars from Beginner recipes" in html
    assert "Level 2-" not in html
