"""Smoke test: one new user walks through the main features in a single pass.

Each step uses the real pages, forms, and main features of the app to test
if there are any failures somewhere in the core flow.
"""

import re


def test_new_user_can_find_cook_and_finish_a_recipe(client):
    # 1. Home page.
    response = client.get("/")
    assert response.status_code == 200
    assert "/register" in response.get_data(as_text=True)

    # 2. Sign up.
    response = client.post(
        "/register",
        data={"username": "smoke", "password": "smokepass1", "confirm": "smokepass1"},
        follow_redirects=True,
    )
    assert "Welcome, smoke!" in response.get_data(as_text=True)

    # 3. Search and filter together find the recipe.
    html = client.get("/recipes?q=toast&diet=vegan").get_data(as_text=True)
    assert "Avocado Toast" in html
    assert "Simple Scrambled Eggs" not in html

    # 4. The recipe page shows its steps.
    html = client.get("/recipes/3").get_data(as_text=True)
    assert "Mash the avocado" in html

    # 5. Favorite it, and it shows on the favorites page.
    client.post("/recipes/3/favorite")
    assert "Avocado Toast" in client.get("/favorites").get_data(as_text=True)

    # 6. Cook it for 2 servings, stepping through every step.
    for step in range(1, 5):
        response = client.get(f"/recipes/3/cook?step={step}&servings=2")
        assert response.status_code == 200
        html = response.get_data(as_text=True)
        assert f"Step {step} of 4" in html
        assert "Ingredients for 2 servings" in html

    # 7. Finish cooking with the token from the last step's form.
    token = re.search(r'name="token" value="([^"]+)"', html).group(1)
    response = client.post("/recipes/3/cook/save", data={"token": token}, follow_redirects=True)
    html = response.get_data(as_text=True)
    assert "You made Avocado Toast!" in html
    assert "+25 XP" in html

    # 8. The profile counts the cook and shows the XP.
    html = client.get("/profile").get_data(as_text=True)
    assert "time cooked" in html
    assert "25 XP" in html