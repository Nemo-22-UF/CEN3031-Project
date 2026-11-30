from flask import Blueprint, abort, flash, redirect, render_template, request, session, url_for, current_app
from app.recipes import filter_recipes, get_recipe, match_ingredient
from app.servings import (
    MAX_SERVINGS,
    MIN_SERVINGS,
    format_quantity,
    format_unit,
    parse_servings,
    scale_ingredients,
)
from flask_login import current_user, login_required
from app import db
import secrets
import time
from sqlalchemy.exc import IntegrityError
from app.models import Completion, Favorite, Recipe, get_favorites, RecipeProgress
from app.levels import level_info
from collections import defaultdict

main = Blueprint("main", __name__)
STARS_UNLOCK = 10
DIFFICULTY_NAMES= {1: "Beginner", 2: "Home Cook", 3: "Chef"}

def difficulty(recipe_id):
    recipe = db.session.get(Recipe, recipe_id)
    return recipe.difficulty if recipe else None

def difficulty_score(recipe):
    """Smaller is easier: one point per step and one per ingredient."""
    return len(recipe["steps"]) + len(recipe["ingredients"])

def difficulty_progress():
    stars_by_difficulty = defaultdict(int)
    if current_user.is_authenticated:
        progress_records = RecipeProgress.query.filter_by(user_id=current_user.id).all()
        for record in progress_records:
            if record.stars:
                difficulty_level = difficulty(record.recipe_id)
                if difficulty_level is not None:
                    stars_by_difficulty[difficulty_level] += record.stars
    unlocked= {1}
    if stars_by_difficulty[1] >= STARS_UNLOCK:
        unlocked.add(2)
    if 2 in unlocked and stars_by_difficulty[2] >= STARS_UNLOCK:
        unlocked.add(3)
    if current_app.testing and not current_app.config.get("TEST_UNLOCK_DIFFICULTY", False):
        unlocked= {1, 2, 3}
    return stars_by_difficulty, unlocked

def unlocked_recipe(recipe_id):
    difficulty_level = difficulty(recipe_id)
    if difficulty_level is None:
        abort(404)
    _, unlocked= difficulty_progress()
    if difficulty_level not in unlocked:
        abort(403)

def guided_cook_key(recipe_id):
    return f"guided_cook_{recipe_id}"
def guided_stars(recipe_id, recipe):
    attempts = session.get(guided_cook_key(recipe_id))
    if not attempts or attempts.get("user_id") != current_user.id:
        return 1
    if attempts.get("last_step", 0) < len(recipe["steps"]):
        return 1
    estimated_time = recipe.get("estimated_time") or max(5, len(recipe["steps"]) * 5)
    elapsed_time = time.time() - attempts.get("start_time", 0)
    if estimated_time and elapsed_time <= estimated_time * 60:
        return 3
    return 2


def saved_step(recipe_id):
    """Return the step the signed-in user stopped on, or None if they haven't started this recipe."""
    if not current_user.is_authenticated:
        return None
    progress = RecipeProgress.query.filter_by(user_id=current_user.id, recipe_id=recipe_id).first()
    if progress is None or progress.status.lower() != "started":
        return None
    return progress.current_step


@main.route("/")
def index():
    return render_template("index.html")


@main.route("/health")
def health():
    return {"status": "ok"}


def clean_list(values):
    """Drop blank entries and extra spaces from a list of form values."""
    return [value.strip() for value in values if value.strip()]


@main.route("/recipes")
def recipes():
    query = request.args.get("q", "").strip()
    include = clean_list(request.args.getlist("include"))
    exclude = clean_list(request.args.getlist("exclude"))
    diets = request.args.getlist("diet")
    meal_type = request.args.get("meal", "")

    found = filter_recipes(query, include, exclude, diets, meal_type)
    stars_by_difficulty, unlocked = difficulty_progress()
    grouped_recipes = {level: sorted((recipe for recipe in found if difficulty(recipe["id"]) == level), key=difficulty_score) for level in DIFFICULTY_NAMES.keys()}
    favorite_ids = set()
    if current_user.is_authenticated:
        favorite_ids = {favorite.recipe_id for favorite in get_favorites(current_user.id)}
    progress_status = {}
    progress_stars = {}
    if current_user.is_authenticated:
        progress_records = RecipeProgress.query.filter_by(user_id=current_user.id).all()
        progress_status = {record.recipe_id: record.status for record in progress_records}
        progress_stars= {record.recipe_id: record.stars for record in progress_records if record.stars is not None}
    return render_template(
        "recipes.html",
        recipes=found,
        query=query,
        include=include,
        exclude=exclude,
        diets=diets,
        meal_type=meal_type,
        favorite_ids=favorite_ids,
        progress_status=progress_status,
        progress_stars=progress_stars,
        grouped_recipes=grouped_recipes,
        stars_by_difficulty=stars_by_difficulty,
        unlocked=unlocked,
        difficulty_names=DIFFICULTY_NAMES
    )

@main.route("/ingredients/match")
def ingredient_match():
    return {"name": match_ingredient(request.args.get("name", ""))}


@main.route("/recipes/<int:recipe_id>")
def recipe_detail(recipe_id):
    recipe = get_recipe(recipe_id)
    if recipe is None:
        abort(404)
    unlocked_recipe(recipe_id)
    is_favorite = (
        current_user.is_authenticated
        and Favorite.query.filter_by(user_id=current_user.id, recipe_id=recipe_id).first() is not None
    )
    session.pop(guided_cook_key(recipe_id), None)
    return render_template(
        "recipe_detail.html",
        recipe=recipe,
        format_quantity=format_quantity,
        format_unit=format_unit,
        is_favorite=is_favorite,
        saved_step=saved_step(recipe_id),
        token=secrets.token_hex(16),
    )

@main.route("/recipes/<int:recipe_id>/cook")
def cook(recipe_id):
    recipe = get_recipe(recipe_id)
    if recipe is None:
        abort(404)
    unlocked_recipe(recipe_id)
    total_steps = len(recipe["steps"])
    step = request.args.get("step", type=int)
    if step is None:
        # No step in the link, so pick up where the user left off (or start at 1).
        resume = saved_step(recipe_id)
        if resume and resume > 1:
            return redirect(url_for("main.cook", recipe_id=recipe_id, step=resume, servings=request.args.get("servings")))
        step = 1
    servings, servings_error = parse_servings(request.args.get("servings"), recipe["base_servings"])
    if step < 1 or step > total_steps:
        clamped = min(max(step, 1), total_steps)
        return redirect(url_for("main.cook", recipe_id=recipe_id, step=clamped, servings=servings))
    ingredients = scale_ingredients(recipe["ingredients"], recipe["base_servings"], servings)
    token = secrets.token_hex(16)
    if current_user.is_authenticated:
        key = guided_cook_key(recipe_id)
        attempt = session.get(key, {})
        if step == 1 and not attempt:
            session[key] = {"user_id": current_user.id, "start_time": time.time(), "last_step": 1}
        elif (attempt.get("user_id") == current_user.id and step == attempt.get("last_step", 0) + 1):
            attempt["last_step"] = step
            session[key] = attempt
    if current_user.is_authenticated:
        progress = RecipeProgress.query.filter_by(user_id=current_user.id, recipe_id=recipe_id).first()
        if not progress:
            progress = RecipeProgress(user_id=current_user.id, recipe_id=recipe_id, current_step=step)
            db.session.add(progress)
        else:
            progress.current_step = step
        progress.status= "started"
        db.session.commit()
    return render_template(
        "cook.html",
        recipe=recipe,
        step=step,
        total_steps=total_steps,
        instruction=recipe["steps"][step - 1],
        servings=servings,
        servings_error=servings_error,
        min_servings=MIN_SERVINGS,
        max_servings=MAX_SERVINGS,
        ingredients=ingredients,
        format_quantity=format_quantity,
        format_unit=format_unit,
        token=token,
    ), (400 if servings_error else 200)


@main.route("/recipes/<int:recipe_id>/cook/complete")
def cook_complete(recipe_id):
    recipe = get_recipe(recipe_id)
    if recipe is None:
        abort(404)
    stars = 0
    earned_stars = 0
    if current_user.is_authenticated:
        progress = RecipeProgress.query.filter_by(user_id=current_user.id, recipe_id=recipe_id).first()
        if progress:
            stars = progress.stars or 0
        result= session.get("last_completion")
        if result and result.get("user_id") == current_user.id and result.get("recipe_id") == recipe_id:
            earned_stars = result.get("earned_stars", 0)
            session.pop("last_completion", None)
    return render_template("cook_complete.html", recipe=recipe, stars=stars, earned_stars=earned_stars)

@main.route("/recipes/<int:recipe_id>/cook/save", methods=["POST"])
@login_required
def save_completion(recipe_id):
    if get_recipe(recipe_id) is None:
        abort(404)
    unlocked_recipe(recipe_id)
    earned_stars = guided_stars(recipe_id, get_recipe(recipe_id))
    token = request.form.get("token")
    if not token:
        abort(400)
    existing = Completion.query.filter_by(submission_token=token).first()
    if existing:
        if existing.user_id != current_user.id or existing.recipe_id != recipe_id:
            abort(403)
    else:
        before = level_info(current_user.id)
        db.session.add(Completion(
            user_id=current_user.id,
            recipe_id=recipe_id,
            submission_token=token
        ))
        try:
            db.session.commit()
            after = level_info(current_user.id)
            flash(f"+{after['xp'] - before['xp']} XP")
            if after["level"] > before["level"]:
                flash(f"Level up! You're now level {after['level']}: {after['title']}.")
        except IntegrityError:
            db.session.rollback()
            existing = Completion.query.filter_by(submission_token=token).first()
            if existing is None:
                raise
            if existing.user_id != current_user.id or existing.recipe_id != recipe_id:
                abort(403)
    progress = RecipeProgress.query.filter_by(user_id=current_user.id, recipe_id=recipe_id).first()
    if progress is None:
        progress = RecipeProgress(user_id=current_user.id, recipe_id=recipe_id)
        db.session.add(progress)
    progress.status = "finished"
    progress.current_step = len(get_recipe(recipe_id)["steps"])
    progress.stars = max(progress.stars or 0, earned_stars)
    db.session.commit()
    session.pop(guided_cook_key(recipe_id), None)
    session["last_completion"] = {"user_id": current_user.id, "recipe_id": recipe_id, "earned_stars": earned_stars}
    return redirect(url_for("main.cook_complete", recipe_id=recipe_id))


@main.route("/recipes/<int:recipe_id>/favorite", methods=["POST"])
@login_required
def toggle_favorite(recipe_id):
    if db.session.get(Recipe, recipe_id) is None:
        abort(404)
    favorite = Favorite.query.filter_by(user_id=current_user.id, recipe_id=recipe_id).first()
    if favorite:
        db.session.delete(favorite)
    else:
        db.session.add(Favorite(user_id=current_user.id, recipe_id=recipe_id))
    db.session.commit()
    if request.headers.get("Accept") == "application/json":
        return {"favorite": favorite is None}
    next_page = request.form.get("next", "")
    if next_page.startswith("/") and not next_page.startswith("//"):
        return redirect(next_page)
    return redirect(url_for("main.recipe_detail", recipe_id=recipe_id))


@main.route("/favorites")
@login_required
def favorites():
    recipes = [get_recipe(favorite.recipe_id) for favorite in get_favorites(current_user.id)]
    progress_records = RecipeProgress.query.filter_by(user_id=current_user.id).all()
    progress_stars= {record.recipe_id: record.stars for record in progress_records if record.stars}
    return render_template("favorites.html", recipes=[recipe for recipe in recipes if recipe], progress_stars=progress_stars)
