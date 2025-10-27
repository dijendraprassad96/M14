import os
from flask import Flask, render_template, redirect, url_for, flash, request, send_from_directory, abort
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, login_user, login_required, logout_user, current_user, UserMixin
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
from datetime import datetime
from markdown import markdown
import subprocess

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
UPLOAD_FOLDER = os.path.join(BASE_DIR, "static", "uploads")
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "change_this_secret")
app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///" + os.path.join(BASE_DIR, "data.db")
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["ALLOWED_EXTENSIONS"] = {"png","jpg","jpeg","gif"}

db = SQLAlchemy(app)
login_manager = LoginManager(app)
login_manager.login_view = "login"

ADMIN_USERNAME = "tanmoy"
ADMIN_PASSWORD = "king"

class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=True)
    password_hash = db.Column(db.String(200), nullable=False)
    is_admin = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    def set_password(self, password):
        self.password_hash = generate_password_hash(password)
    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

class Movie(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    slug = db.Column(db.String(220), unique=True, nullable=False)
    synopsis = db.Column(db.Text, nullable=True)
    poster = db.Column(db.String(300), nullable=True)
    category = db.Column(db.String(100), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    reviews = db.relationship("Review", backref="movie", cascade="all, delete-orphan")
    def avg_rating(self):
        if not self.reviews:
            return None
        total = sum(r.rating for r in self.reviews)
        return round(total / len(self.reviews), 2)

class Review(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    movie_id = db.Column(db.Integer, db.ForeignKey("movie.id"), nullable=False)
    content = db.Column(db.Text, nullable=False)
    rating = db.Column(db.Integer, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    user = db.relationship("User", backref="reviews")

@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))

def slugify(s):
    import re
    s = re.sub(r'[^a-zA-Z0-9\s-]', '', s).strip().lower()
    return "-".join(s.split())

def allowed_file(filename):
    return "." in filename and filename.rsplit(".",1)[1].lower() in app.config["ALLOWED_EXTENSIONS"]

def commit_git(message):
    try:
        subprocess.run(["git","add","."], cwd=BASE_DIR, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        subprocess.run(["git","commit","-m", message], cwd=BASE_DIR, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        remote = os.environ.get("GIT_REMOTE")
        if remote:
            subprocess.run(["git","push",remote,"main"], cwd=BASE_DIR, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except Exception:
        pass

@app.route("/")
def index():
    q = request.args.get("q","").strip()
    category = request.args.get("category","").strip()
    movies = Movie.query.order_by(Movie.created_at.desc())
    if q:
        movies = movies.filter(Movie.title.ilike(f"%{q}%"))
    if category:
        movies = movies.filter(Movie.category==category)
    movies = movies.all()
    categories = db.session.query(Movie.category).distinct().all()
    categories = [c[0] for c in categories if c[0]]
    return render_template("index.html", movies=movies, categories=categories, q=q, category=category)

@app.route("/movie/<slug>")
def movie_detail(slug):
    movie = Movie.query.filter_by(slug=slug).first_or_404()
    return render_template("movie.html", movie=movie, markdown=markdown)

@app.route("/uploads/<filename>")
def uploaded_file(filename):
    return send_from_directory(app.config["UPLOAD_FOLDER"], filename)

@app.route("/register", methods=["GET","POST"])
def register():
    if request.method=="POST":
        username = request.form.get("username").strip()
        email = request.form.get("email","").strip() or None
        password = request.form.get("password","")
        if not username or not password:
            flash("Username and password required","danger"); return redirect(url_for("register"))
        if User.query.filter_by(username=username).first():
            flash("Username already taken","danger"); return redirect(url_for("register"))
        u = User(username=username,email=email,is_admin=False)
        u.set_password(password)
        db.session.add(u); db.session.commit()
        flash("Account created. You can now login.","success"); return redirect(url_for("login"))
    return render_template("register.html")

@app.route("/login", methods=["GET","POST"])
def login():
    if request.method=="POST":
        username = request.form.get("username","").strip()
        password = request.form.get("password","")
        if username==ADMIN_USERNAME and password==ADMIN_PASSWORD:
            admin = User.query.filter_by(username=ADMIN_USERNAME).first()
            if not admin:
                admin = User(username=ADMIN_USERNAME,is_admin=True)
                admin.set_password(ADMIN_PASSWORD); db.session.add(admin); db.session.commit()
            login_user(admin); flash("Logged in as admin","success"); return redirect(url_for("admin_dashboard"))
        user = User.query.filter_by(username=username).first()
        if user and user.check_password(password):
            login_user(user); flash("Logged in","success"); return redirect(url_for("index"))
        flash("Invalid credentials","danger")
    return render_template("login.html")

@app.route("/logout")
@login_required
def logout():
    logout_user(); flash("Logged out","info"); return redirect(url_for("index"))

@app.route("/movie/<slug>/review", methods=["POST"])
@login_required
def add_review(slug):
    movie = Movie.query.filter_by(slug=slug).first_or_404()
    content = request.form.get("content","").strip()
    rating = int(request.form.get("rating",5))
    if not content or rating<1 or rating>10:
        flash("Invalid review","danger"); return redirect(url_for("movie_detail", slug=slug))
    r = Review(user_id=current_user.id, movie_id=movie.id, content=content, rating=rating)
    db.session.add(r); db.session.commit()
    commit_git(f"Add review by {current_user.username} for {movie.title}")
    flash("Review added","success")
    return redirect(url_for("movie_detail", slug=slug))

from functools import wraps
def admin_required(f):
    @wraps(f)
    def wrapped(*args, **kwargs):
        if not current_user.is_authenticated or not current_user.is_admin:
            flash("Admin access required","danger"); return redirect(url_for("login"))
        return f(*args, **kwargs)
    return wrapped

@app.route("/admin")
@login_required
@admin_required
def admin_dashboard():
    movies = Movie.query.order_by(Movie.created_at.desc()).all()
    users = User.query.order_by(User.created_at.desc()).all()
    reviews = Review.query.order_by(Review.created_at.desc()).limit(20).all()
    stats = {"movies": len(movies), "users": len(users), "reviews": Review.query.count()}
    return render_template("admin/dashboard.html", movies=movies, users=users, reviews=reviews, stats=stats)

@app.route("/admin/movie/new", methods=["GET","POST"])
@login_required
@admin_required
def admin_new_movie():
    if request.method=="POST":
        title = request.form.get("title","").strip()
        synopsis = request.form.get("synopsis","").strip()
        category = request.form.get("category","").strip() or None
        poster = None
        file = request.files.get("poster")
        if file and allowed_file(file.filename):
            fn = secure_filename(file.filename)
            fname = f"{int(datetime.utcnow().timestamp())}_{fn}"
            path = os.path.join(app.config["UPLOAD_FOLDER"], fname)
            file.save(path); poster = fname
        slug = slugify(title)
        movie = Movie(title=title, synopsis=synopsis, poster=poster, slug=slug, category=category)
        db.session.add(movie); db.session.commit()
        commit_git(f"Add movie: {title}")
        flash("Movie added","success"); return redirect(url_for("admin_dashboard"))
    return render_template("admin/new_movie.html")

@app.route("/admin/movie/edit/<int:movie_id>", methods=["GET","POST"])
@login_required
@admin_required
def admin_edit_movie(movie_id):
    movie = Movie.query.get_or_404(movie_id)
    if request.method=="POST":
        movie.title = request.form.get("title","").strip()
        movie.synopsis = request.form.get("synopsis","").strip()
        movie.category = request.form.get("category","").strip() or None
        file = request.files.get("poster")
        if file and allowed_file(file.filename):
            fn = secure_filename(file.filename)
            fname = f"{int(datetime.utcnow().timestamp())}_{fn}"
            path = os.path.join(app.config["UPLOAD_FOLDER"], fname)
            file.save(path); movie.poster = fname
        db.session.commit()
        commit_git(f"Edit movie: {movie.title}")
        flash("Movie updated","success"); return redirect(url_for("admin_dashboard"))
    return render_template("admin/edit_movie.html", movie=movie)

@app.route("/admin/movie/delete/<int:movie_id>", methods=["POST"])
@login_required
@admin_required
def admin_delete_movie(movie_id):
    movie = Movie.query.get_or_404(movie_id)
    db.session.delete(movie); db.session.commit()
    commit_git(f"Delete movie: {movie.title}")
    flash("Movie deleted","success"); return redirect(url_for("admin_dashboard"))

@app.cli.command("initdb")
def initdb():
    db.create_all()
    admin = User.query.filter_by(username=ADMIN_USERNAME).first()
    if not admin:
        admin = User(username=ADMIN_USERNAME,is_admin=True)
        admin.set_password(ADMIN_PASSWORD); db.session.add(admin); db.session.commit()
    if Movie.query.count()==0:
        m = Movie(title="The Shawshank Redemption", slug="the-shawshank-redemption", synopsis="Two imprisoned men bond over a number of years...", category="Drama")
        db.session.add(m); db.session.commit()
    print("Initialized database and sample data.")

if __name__=="__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT",5000)), debug=True)
