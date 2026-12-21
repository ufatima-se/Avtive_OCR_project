"""Avtive web prototype — application factory."""
from __future__ import annotations

import os
from datetime import datetime, timedelta
from pathlib import Path

import click
from flask import Flask, jsonify, render_template, request
from markupsafe import Markup

from .config import CONFIGS
from .extensions import db
from .security import apply_security_headers, csrf_token, verify_csrf


def create_app(config_name: str | None = None) -> Flask:
    config_name = config_name or os.environ.get("FLASK_ENV_NAME", "development")
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_object(CONFIGS[config_name])
    Path(app.instance_path).mkdir(parents=True, exist_ok=True)

    db.init_app(app)

    from .blueprints.admin import bp as admin_bp
    from .blueprints.api import bp as api_bp
    from .blueprints.public import bp as public_bp

    app.register_blueprint(public_bp)
    app.register_blueprint(api_bp, url_prefix="/api")
    app.register_blueprint(admin_bp, url_prefix="/admin")

    app.before_request(verify_csrf)
    app.after_request(apply_security_headers)
    app.jinja_env.globals["csrf_token"] = csrf_token
    app.jinja_env.globals["icon"] = _icon
    app.jinja_env.filters["pkt"] = _to_pkt
    app.jinja_env.filters["dict_without_page"] = lambda d: {k: v for k, v in d.items() if k != "page"}

    @app.context_processor
    def inject_contact():
        return {
            "contact": {
                "phone": app.config["CONTACT_PHONE"],
                "whatsapp": app.config["CONTACT_WHATSAPP"],
                "email": app.config["CONTACT_EMAIL"],
            }
        }

    _register_error_handlers(app)
    _register_cli(app)

    with app.app_context():
        db.create_all()
        from .services.chatbot.knowledge import seed_knowledge_base
        seed_knowledge_base()

    return app


def _to_pkt(value: datetime | None, fmt: str = "%d-%m-%Y %H:%M") -> str:
    """Stored timestamps are UTC; users see Pakistan Standard Time (UTC+5)."""
    return (value + timedelta(hours=5)).strftime(fmt) if value else ""


def _icon(name: str, cls: str = "icon") -> Markup:
    """Inline SVG sprite reference (sprite lives in templates/partials/icons.html)."""
    return Markup('<svg class="{}" aria-hidden="true" focusable="false"><use href="#i-{}"></use></svg>').format(cls, name)


def _register_error_handlers(app: Flask) -> None:
    def wants_json() -> bool:
        return request.path.startswith("/api/")

    @app.errorhandler(404)
    def not_found(_e):
        if wants_json():
            return jsonify(error="Not found"), 404
        return render_template("errors/error.html", code=404, message="We couldn't find that page."), 404

    @app.errorhandler(413)
    def too_large(_e):
        return jsonify(error="The file is too large. The maximum size is 8 MB."), 413

    @app.errorhandler(400)
    def bad_request(e):
        if wants_json():
            return jsonify(error=getattr(e, "description", "Bad request")), 400
        return render_template("errors/error.html", code=400, message="Your session expired. Please go back and try again."), 400

    @app.errorhandler(500)
    def server_error(_e):
        if wants_json():
            return jsonify(error="Something went wrong on our side. Please try again."), 500
        return render_template("errors/error.html", code=500, message="Something went wrong on our side."), 500


def _register_cli(app: Flask) -> None:
    @app.cli.command("create-staff")
    @click.option("--email", prompt=True)
    @click.option("--name", prompt=True)
    @click.password_option()
    def create_staff(email: str, name: str, password: str) -> None:
        """Create an Avtive staff account for the admin console."""
        from .models import StaffUser
        from .services.validation import validate_password

        problem = validate_password(password)
        if problem:
            raise click.ClickException(problem)
        if StaffUser.query.filter_by(email=email.lower()).first():
            raise click.ClickException("A staff account with this email already exists.")
        user = StaffUser(email=email.lower(), name=name)
        user.set_password(password)
        db.session.add(user)
        db.session.commit()
        click.echo(f"Staff account created for {email}.")

    @app.cli.command("reset-knowledge-base")
    def reset_kb() -> None:
        """Reload chatbot answers from knowledge_base.json (overwrites staff edits)."""
        from .services.chatbot.knowledge import seed_knowledge_base
        n = seed_knowledge_base(force=True)
        click.echo(f"Loaded {n} knowledge-base entries.")
