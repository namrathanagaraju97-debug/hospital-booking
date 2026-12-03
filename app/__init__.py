from flask_mail import Mail
from flask import Flask, render_template
from flask_wtf.csrf import CSRFProtect

from config import Config
from . import db

csrf = CSRFProtect()
mail = Mail()


def create_app():
    app = Flask(__name__)
    app.config.from_object(Config)

    csrf.init_app(app)   # every POST form must carry a CSRF token
    db.init_app(app)
    mail.init_app(app)

    from .main import main_bp
    from .auth import auth_bp
    from .doctors import doctors_bp
    from .booking import booking_bp
    from .guest import guest_bp
    from .doctor_portal import doctor_bp
    from .admin import admin_bp
    app.register_blueprint(main_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(doctors_bp)
    app.register_blueprint(booking_bp)
    app.register_blueprint(guest_bp)
    app.register_blueprint(doctor_bp)
    app.register_blueprint(admin_bp)
    
    @app.errorhandler(404)
    def not_found(e):
        return render_template("base.html", error_page="Page not found."), 404

    @app.errorhandler(500)
    def server_error(e):
        return render_template("base.html",
                               error_page="Something went wrong. Please try again."), 500

    return app