"""Main Flask application entry point."""

import os
import logging
from flask import Flask
from flask_login import LoginManager
from flask import send_from_directory

# Import configuration and database
from config import SECRET_KEY, DATABASE_URL, PACKAGE_DATA_PATH, LATEX_RENDERER, QIMAGE_PATH, DASHBOARD_LAYOUT_PATH
from db import db
from models import UserTable

# Import blueprints
from lms import lms_bp
from qb import qb_bp, question_bp
from qb.upload_jobs import upload_jobs_bp
from gp.routes import gp_bp

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='[%(asctime)s] %(levelname)s in %(module)s: %(message)s'
)
logger = logging.getLogger(__name__)

# ================== CREATE & CONFIGURE APP ================== #

app = Flask(__name__)
app.secret_key = SECRET_KEY

# Configure SQLAlchemy
app.config["SQLALCHEMY_DATABASE_URI"] = DATABASE_URL
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["SQLALCHEMY_ENGINE_OPTIONS"] = {
    "pool_pre_ping": True,        # test connection before use; discard if dead
    "pool_recycle": 1800,         # recycle connections after 30 min
    "pool_reset_on_return": "rollback",  # rollback any open transaction when connection returns to pool
}
app.config["LATEX_RENDERER"] = LATEX_RENDERER
app.config["DASHBOARD_LAYOUT_PATH"] = DASHBOARD_LAYOUT_PATH

# Initialize database
db.init_app(app)


@app.teardown_appcontext
def shutdown_session(exception=None):
    if exception:
        db.session.rollback()
    db.session.remove()

# ================== FLASK-LOGIN SETUP ================== #

login_manager = LoginManager(app)
login_manager.login_view = "lms.login"


@login_manager.user_loader
def load_user(user_id):
    return db.session.get(UserTable, int(user_id))


# ================== REGISTER BLUEPRINTS ================== #

# ==================== direct path for testing ==================== #

from flask import send_from_directory, redirect

@app.route('/pkg/<pkg_name>')
def serve_pkg_redirect(pkg_name):
    return redirect(f'/pkg/{pkg_name}/')

@app.route('/pkg/<pkg_name>/')
def serve_pkg(pkg_name):
    return send_from_directory(os.path.join(PACKAGE_DATA_PATH, pkg_name), 'index.html')

@app.route('/pkg/<pkg_name>/<path:filename>')
def serve_pkg_files(pkg_name, filename):
    return send_from_directory(os.path.join(PACKAGE_DATA_PATH, pkg_name), filename)


@app.route('/qimage/<filename>')
def serve_qimage(filename):
    # Question images are re-fetched on every preview during authoring; cache them client-side.
    return send_from_directory(QIMAGE_PATH, filename, max_age=86400)


# LMS Blueprint (Learning Management System)
app.register_blueprint(lms_bp)

# Question Blueprint
app.register_blueprint(question_bp)

# QB Blueprint (Question Bank / Quiz Management)
app.register_blueprint(qb_bp)
app.register_blueprint(upload_jobs_bp)
app.register_blueprint(gp_bp)

from lms.reports import init_report_features

init_report_features(app)

# ================== RUN ================== #

if __name__ == "__main__":
    app.run(debug=True)
