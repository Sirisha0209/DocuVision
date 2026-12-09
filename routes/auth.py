import re

from flask import Blueprint, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from database import DATABASE_INTEGRITY_ERRORS, get_db_connection
from security import is_safe_redirect_target


auth_bp = Blueprint("auth", __name__)
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@auth_bp.route("/register", methods=("GET", "POST"))
def register():
    if g.current_user:
        return redirect(url_for("dashboard.index"))
    if request.method == "GET":
        return render_template("register.html")

    full_name = request.form.get("full_name", "").strip()
    email = request.form.get("email", "").strip().lower()
    password = request.form.get("password", "")
    confirm_password = request.form.get("confirm_password", "")

    if not full_name or len(full_name) > 120:
        flash("Enter your name (up to 120 characters).", "error")
        return render_template("register.html")
    if len(email) > 254 or not EMAIL_PATTERN.fullmatch(email):
        flash("Enter a valid email address.", "error")
        return render_template("register.html")
    if len(password) < 8 or len(password) > 128:
        flash("Choose a password between 8 and 128 characters.", "error")
        return render_template("register.html")
    if password != confirm_password:
        flash("The passwords do not match.", "error")
        return render_template("register.html")

    try:
        with get_db_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute("SELECT id FROM users WHERE email = ?", (email,))
                if cursor.fetchone():
                    flash("An account with that email already exists. Try signing in.", "error")
                    return render_template("register.html")

                cursor.execute(
                    """
                    INSERT INTO users (full_name, email, password_hash)
                    VALUES (?, ?, ?) RETURNING id
                    """,
                    (full_name, email, generate_password_hash(password)),
                )
                user_id = cursor.fetchone()["id"]
            connection.commit()
    except DATABASE_INTEGRITY_ERRORS:
        flash("An account with that email already exists. Try signing in.", "error")
        return render_template("register.html")

    session.clear()
    session["user_id"] = user_id
    session.permanent = True
    flash("Your account is ready. Welcome to Docuvision.", "success")
    return redirect(url_for("dashboard.index"))


@auth_bp.route("/login", methods=("GET", "POST"))
def login():
    if g.current_user:
        return redirect(url_for("dashboard.index"))
    if request.method == "GET":
        return render_template("login.html", next_target=request.args.get("next", ""))

    email = request.form.get("email", "").strip().lower()
    password = request.form.get("password", "")
    next_target = request.form.get("next", "")

    if len(email) > 254 or not email or not password:
        flash("Enter your email and password.", "error")
        return render_template("login.html", next_target=next_target)

    with get_db_connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT id, password_hash FROM users WHERE email = ?",
                (email,),
            )
            user = cursor.fetchone()

    if not user or not check_password_hash(user["password_hash"], password):
        flash("Email or password is incorrect.", "error")
        return render_template("login.html", next_target=next_target)

    session.clear()
    session["user_id"] = user["id"]
    session.permanent = request.form.get("remember") == "on"
    if is_safe_redirect_target(next_target):
        return redirect(next_target)
    return redirect(url_for("dashboard.index"))


@auth_bp.post("/logout")
def logout():
    session.clear()
    flash("You have been signed out.", "success")
    return redirect(url_for("landing"))


@auth_bp.get("/forgot-password")
def forgot_password():
    return render_template("forgot_password.html")
