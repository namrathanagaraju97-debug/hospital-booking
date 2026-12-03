from flask import Blueprint, render_template

main_bp = Blueprint("main", __name__)


@main_bp.route("/")
def index():
    return render_template("index.html")

@main_bp.route("/login-options")
def login_options():
    return render_template("login_options.html")