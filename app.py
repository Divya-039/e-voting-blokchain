import hashlib
import hmac
import os
import re
import sqlite3
from functools import wraps
from pathlib import Path

from flask import Flask, abort, current_app, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.middleware.proxy_fix import ProxyFix

from blockchain import ChainClient, ChainError


ROOT = Path(__file__).resolve().parent


def create_app(test_config=None, chain_client=None):
    app = Flask(__name__, instance_path=str(ROOT / "instance"))
    app.config.from_mapping(
        SECRET_KEY=os.environ.get("FLASK_SECRET_KEY", "local-demo-change-this-secret"),
        DATABASE=os.environ.get("DATABASE_PATH", str(ROOT / "instance" / "evoting.sqlite3")),
        DEMO_USERS=os.environ.get("SEED_DEMO_USERS", "1") == "1",
        DEMO_MODE=os.environ.get("DEMO_MODE", "0") == "1",
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "0") == "1",
    )
    if test_config:
        app.config.update(test_config)
    if not app.config["SECRET_KEY"] or (
        app.config["DEMO_MODE"]
        and app.config["SECRET_KEY"] == "local-demo-change-this-secret"
    ):
        raise RuntimeError("Set a random FLASK_SECRET_KEY before starting the application.")
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
    Path(app.config["DATABASE"]).parent.mkdir(parents=True, exist_ok=True)
    app.extensions["chain"] = chain_client or ChainClient(ROOT / "artifacts" / "election.json")
    init_db(app)
    if os.environ.get("SEED_DEMO_ELECTION", "0") == "1":
        seed_demo_election(app)

    @app.before_request
    def csrf_token():
        if "csrf_token" not in session:
            import secrets

            session["csrf_token"] = secrets.token_urlsafe(32)

    @app.before_request
    def enforce_csrf():
        if request.method == "POST":
            submitted = request.form.get("csrf_token", "")
            expected = session.get("csrf_token", "")
            if not expected or not hmac.compare_digest(submitted, expected):
                abort(400, description="Your form session expired. Reload the page and try again.")

    @app.teardown_appcontext
    def close_db(_error=None):
        db = g.pop("db", None)
        if db is not None:
            db.close()

    @app.get("/")
    def home():
        db = get_db()
        elections = db.execute(
            "SELECT id, title, description, status, starts_at, ends_at FROM elections "
            "WHERE status IN ('active', 'ended') ORDER BY id DESC"
        ).fetchall()
        return render_template("home.html", elections=elections)

    @app.get("/healthz")
    def health():
        return {"status": "ok"}, 200

    @app.route("/register", methods=["GET", "POST"])
    def register():
        if request.method == "POST":
            name = request.form.get("name", "").strip()
            email = request.form.get("email", "").strip().lower()
            voter_key = request.form.get("voter_key", "").strip()
            password = request.form.get("password", "")
            if (
                not name
                or len(name) > 80
                or len(email) > 254
                or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email)
            ):
                flash("Enter your name and a valid email address.", "error")
            elif not re.fullmatch(r"[A-Za-z0-9_-]{4,40}", voter_key):
                flash("Voter ID must be 4–40 letters, numbers, underscores, or hyphens.", "error")
            elif len(password) < 10:
                flash("Choose a password with at least 10 characters.", "error")
            else:
                try:
                    get_db().execute(
                        "INSERT INTO voters (name, email, voter_key, password_hash) VALUES (?, ?, ?, ?)",
                        (name, email, voter_key, generate_password_hash(password)),
                    )
                    get_db().commit()
                    flash("Registration complete. You can now sign in.", "success")
                    return redirect(url_for("login"))
                except sqlite3.IntegrityError:
                    get_db().rollback()
                    flash("That email address or voter ID is already registered.", "error")
        return render_template("register.html")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            email = request.form.get("email", "").strip().lower()
            password = request.form.get("password", "")
            db = get_db()
            admin = db.execute("SELECT * FROM admins WHERE email = ?", (email,)).fetchone()
            voter = db.execute("SELECT * FROM voters WHERE email = ?", (email,)).fetchone()
            account = admin or voter
            if account and check_password_hash(account["password_hash"], password):
                session.clear()
                session["user_id"] = account["id"]
                session["role"] = "admin" if admin else "voter"
                session["name"] = account["name"]
                return redirect(url_for("admin_dashboard" if admin else "voter_dashboard"))
            flash("Email or password is incorrect.", "error")
        return render_template("login.html")

    @app.post("/logout")
    def logout():
        session.clear()
        flash("You have been signed out.", "success")
        return redirect(url_for("home"))

    @app.get("/voter")
    @login_required("voter")
    def voter_dashboard():
        db = get_db()
        elections = db.execute(
            """
            SELECT e.*, c.id AS candidate_id, c.name AS candidate_name, c.symbol,
                   ve.has_voted
            FROM elections e
            LEFT JOIN candidates c ON c.election_id = e.id
            LEFT JOIN voter_elections ve ON ve.election_id = e.id AND ve.voter_id = ?
            WHERE e.status IN ('active', 'ended')
            ORDER BY e.id DESC, c.id
            """,
            (session["user_id"],),
        ).fetchall()
        grouped = {}
        for row in elections:
            item = grouped.setdefault(
                row["id"],
                {"election": row, "candidates": [], "has_voted": bool(row["has_voted"])},
            )
            if row["candidate_id"] is not None:
                item["candidates"].append(row)
        return render_template("voter_dashboard.html", elections=list(grouped.values()))

    @app.get("/elections/<int:election_id>/vote")
    @login_required("voter")
    def vote_page(election_id):
        db = get_db()
        election = db.execute("SELECT * FROM elections WHERE id = ?", (election_id,)).fetchone()
        if election is None:
            abort(404)
        candidates = db.execute(
            "SELECT * FROM candidates WHERE election_id = ? ORDER BY id", (election_id,)
        ).fetchall()
        status = db.execute(
            "SELECT has_voted FROM voter_elections WHERE voter_id = ? AND election_id = ?",
            (session["user_id"], election_id),
        ).fetchone()
        if election["status"] != "active":
            flash("This election is not accepting votes.", "error")
            return redirect(url_for("voter_dashboard"))
        if status and status["has_voted"]:
            flash("Our records show that you have already voted in this election.", "error")
            return redirect(url_for("confirmation", election_id=election_id))
        return render_template("vote.html", election=election, candidates=candidates)

    @app.post("/elections/<int:election_id>/vote")
    @login_required("voter")
    def cast_vote(election_id):
        candidate_id = request.form.get("candidate_id", type=int)
        db = get_db()
        try:
            db.execute("BEGIN IMMEDIATE")
            election = db.execute(
                "SELECT * FROM elections WHERE id = ? AND status = 'active'", (election_id,)
            ).fetchone()
            candidate = db.execute(
                "SELECT id FROM candidates WHERE id = ? AND election_id = ?",
                (candidate_id, election_id),
            ).fetchone()
            if election is None or candidate is None:
                db.rollback()
                flash("Select a valid candidate in an active election.", "error")
                return redirect(url_for("voter_dashboard"))
            db.execute(
                "INSERT OR IGNORE INTO voter_elections (voter_id, election_id, has_voted) VALUES (?, ?, 0)",
                (session["user_id"], election_id),
            )
            status = db.execute(
                "SELECT has_voted FROM voter_elections WHERE voter_id = ? AND election_id = ?",
                (session["user_id"], election_id),
            ).fetchone()
            if status["has_voted"]:
                db.rollback()
                flash("A ballot has already been recorded for you in this election.", "error")
                return redirect(url_for("confirmation", election_id=election_id))
            nullifier = make_nullifier(app, election_id, session["user_id"])
            tx_hash = app.extensions["chain"].cast_vote(election_id, candidate_id, nullifier)
            db.execute(
                "UPDATE voter_elections SET has_voted = 1, voted_at = CURRENT_TIMESTAMP "
                "WHERE voter_id = ? AND election_id = ?",
                (session["user_id"], election_id),
            )
            db.execute(
                "INSERT INTO ballots (election_id, candidate_id, tx_hash) VALUES (?, ?, ?)",
                (election_id, candidate_id, tx_hash),
            )
            db.commit()
            receipt_refs = dict(session.get("vote_receipts", {}))
            receipt_refs[str(election_id)] = tx_hash
            session["vote_receipts"] = receipt_refs
        except ChainError as exc:
            db.rollback()
            flash(f"Blockchain transaction failed: {exc}", "error")
            return redirect(url_for("vote_page", election_id=election_id))
        except sqlite3.Error:
            db.rollback()
            app.logger.exception("Could not save the ballot receipt")
            flash(
                "The local receipt could not be saved. Check the blockchain before retrying; "
                "the contract may already have accepted the ballot.",
                "error",
            )
            return redirect(url_for("vote_page", election_id=election_id))
        return redirect(url_for("confirmation", election_id=election_id))

    @app.get("/elections/<int:election_id>/confirmation")
    @login_required("voter")
    def confirmation(election_id):
        db = get_db()
        status = db.execute(
            "SELECT has_voted FROM voter_elections WHERE voter_id = ? AND election_id = ?",
            (session["user_id"], election_id),
        ).fetchone()
        if status is None or not status["has_voted"]:
            return redirect(url_for("voter_dashboard"))
        election = db.execute("SELECT * FROM elections WHERE id = ?", (election_id,)).fetchone()
        voted = db.execute(
            "SELECT voted_at FROM voter_elections WHERE voter_id = ? AND election_id = ?",
            (session["user_id"], election_id),
        ).fetchone()
        receipt_hash = session.get("vote_receipts", {}).get(str(election_id))
        return render_template(
            "confirmation.html",
            election=election,
            receipt_hash=receipt_hash,
            voted_at=voted["voted_at"] if voted else None,
        )

    @app.get("/elections/<int:election_id>/results")
    def results(election_id):
        db = get_db()
        election = db.execute("SELECT * FROM elections WHERE id = ?", (election_id,)).fetchone()
        if election is None:
            abort(404)
        candidates = db.execute(
            "SELECT id, name, symbol FROM candidates WHERE election_id = ? ORDER BY id",
            (election_id,),
        ).fetchall()
        try:
            counts = app.extensions["chain"].get_results(
                election_id, [candidate["id"] for candidate in candidates]
            )
            source = "Ethereum local blockchain"
        except ChainError as exc:
            app.logger.warning("Reading on-chain results failed: %s", exc)
            counts = {
                row["candidate_id"]: row["count"]
                for row in db.execute(
                    "SELECT candidate_id, COUNT(*) AS count FROM ballots "
                    "WHERE election_id = ? GROUP BY candidate_id",
                    (election_id,),
                ).fetchall()
            }
            source = "local receipt fallback (blockchain unavailable)"
            flash("Could not reach the chain; showing local receipt counts.", "error")
        results_data = [
            {"candidate": item, "votes": counts.get(item["id"], 0)} for item in candidates
        ]
        total_votes = sum(item["votes"] for item in results_data)
        top = max((item["votes"] for item in results_data), default=0)
        winners = [item["candidate"]["name"] for item in results_data if top and item["votes"] == top]
        winner = "Tie: " + ", ".join(winners) if len(winners) > 1 else (winners[0] if winners else "No votes yet")
        return render_template(
            "results.html",
            election=election,
            results=results_data,
            total_votes=total_votes,
            winner=winner,
            source=source,
        )

    @app.get("/admin")
    @login_required("admin")
    def admin_dashboard():
        db = get_db()
        elections = db.execute("SELECT * FROM elections ORDER BY id DESC").fetchall()
        candidates = db.execute(
            "SELECT c.*, e.title AS election_title, e.status AS election_status "
            "FROM candidates c JOIN elections e ON e.id = c.election_id ORDER BY c.id DESC"
        ).fetchall()
        voters = db.execute(
            "SELECT v.id, v.name, v.email, v.voter_key, v.created_at, "
            "COUNT(CASE WHEN ve.has_voted = 1 THEN 1 END) AS votes_cast "
            "FROM voters v LEFT JOIN voter_elections ve ON ve.voter_id = v.id "
            "GROUP BY v.id ORDER BY v.id DESC"
        ).fetchall()
        return render_template("admin_dashboard.html", elections=elections, candidates=candidates, voters=voters)

    @app.post("/admin/elections")
    @login_required("admin")
    def create_election():
        title = request.form.get("title", "").strip()
        description = request.form.get("description", "").strip()
        if not title or len(title) > 100 or len(description) > 500:
            flash("Election title is required (100 characters max); description is limited to 500.", "error")
        else:
            get_db().execute(
                "INSERT INTO elections (title, description, status) VALUES (?, ?, 'draft')",
                (title, description),
            )
            get_db().commit()
            flash("Draft election created. Add candidates before opening it.", "success")
        return redirect(url_for("admin_dashboard"))

    @app.post("/admin/elections/<int:election_id>/activate")
    @login_required("admin")
    def activate_election(election_id):
        db = get_db()
        election = db.execute("SELECT * FROM elections WHERE id = ?", (election_id,)).fetchone()
        candidates = db.execute(
            "SELECT id FROM candidates WHERE election_id = ? ORDER BY id", (election_id,)
        ).fetchall()
        if election is None or election["status"] != "draft" or len(candidates) < 2:
            flash("A draft election needs at least two candidates before it can open.", "error")
        else:
            try:
                app.extensions["chain"].create_election(
                    election_id, [candidate["id"] for candidate in candidates]
                )
                db.execute(
                    "UPDATE elections SET status = 'active', starts_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (election_id,),
                )
                db.commit()
                flash("Election opened on the blockchain.", "success")
            except ChainError as exc:
                db.rollback()
                flash(f"Could not open election on the blockchain: {exc}", "error")
        return redirect(url_for("admin_dashboard"))

    @app.post("/admin/elections/<int:election_id>/end")
    @login_required("admin")
    def end_election(election_id):
        db = get_db()
        election = db.execute("SELECT * FROM elections WHERE id = ?", (election_id,)).fetchone()
        if election is None or election["status"] != "active":
            flash("Only an active election can be ended.", "error")
        else:
            try:
                app.extensions["chain"].set_election_active(election_id, False)
                db.execute(
                    "UPDATE elections SET status = 'ended', ends_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (election_id,),
                )
                db.commit()
                flash("Election ended. Results are available to everyone.", "success")
            except ChainError as exc:
                db.rollback()
                flash(f"Could not end the election on the blockchain: {exc}", "error")
        return redirect(url_for("admin_dashboard"))

    @app.post("/admin/elections/<int:election_id>/delete")
    @login_required("admin")
    def delete_election(election_id):
        db = get_db()
        election = db.execute("SELECT status FROM elections WHERE id = ?", (election_id,)).fetchone()
        if election is None or election["status"] != "draft":
            flash("Only draft elections can be deleted.", "error")
        else:
            db.execute("DELETE FROM elections WHERE id = ?", (election_id,))
            db.commit()
            flash("Draft election deleted.", "success")
        return redirect(url_for("admin_dashboard"))

    @app.post("/admin/candidates")
    @login_required("admin")
    def create_candidate():
        election_id = request.form.get("election_id", type=int)
        name = request.form.get("name", "").strip()
        symbol = request.form.get("symbol", "").strip()
        manifesto = request.form.get("manifesto", "").strip()
        election = get_db().execute(
            "SELECT status FROM elections WHERE id = ?", (election_id,)
        ).fetchone()
        if not name or len(name) > 80 or not symbol or len(symbol) > 8 or len(manifesto) > 300:
            flash("Candidate name and a short symbol are required; check the field limits.", "error")
        elif election is None or election["status"] != "draft":
            flash("Candidates can only be added to a draft election.", "error")
        else:
            get_db().execute(
                "INSERT INTO candidates (election_id, name, symbol, manifesto) VALUES (?, ?, ?, ?)",
                (election_id, name, symbol, manifesto),
            )
            get_db().commit()
            flash("Candidate added.", "success")
        return redirect(url_for("admin_dashboard"))

    @app.post("/admin/candidates/<int:candidate_id>/edit")
    @login_required("admin")
    def edit_candidate(candidate_id):
        name = request.form.get("name", "").strip()
        symbol = request.form.get("symbol", "").strip()
        manifesto = request.form.get("manifesto", "").strip()
        db = get_db()
        candidate = db.execute(
            "SELECT c.id, e.status FROM candidates c JOIN elections e ON e.id = c.election_id "
            "WHERE c.id = ?",
            (candidate_id,),
        ).fetchone()
        if candidate is None or candidate["status"] != "draft":
            flash("Only candidates in draft elections can be edited.", "error")
        elif not name or len(name) > 80 or not symbol or len(symbol) > 8 or len(manifesto) > 300:
            flash("Candidate name and a short symbol are required; check the field limits.", "error")
        else:
            db.execute(
                "UPDATE candidates SET name = ?, symbol = ?, manifesto = ? WHERE id = ?",
                (name, symbol, manifesto, candidate_id),
            )
            db.commit()
            flash("Candidate updated.", "success")
        return redirect(url_for("admin_dashboard"))

    @app.post("/admin/candidates/<int:candidate_id>/delete")
    @login_required("admin")
    def delete_candidate(candidate_id):
        db = get_db()
        candidate = db.execute(
            "SELECT c.id, e.status FROM candidates c JOIN elections e ON e.id = c.election_id "
            "WHERE c.id = ?",
            (candidate_id,),
        ).fetchone()
        if candidate is None or candidate["status"] != "draft":
            flash("Only candidates in draft elections can be deleted.", "error")
        else:
            db.execute("DELETE FROM candidates WHERE id = ?", (candidate_id,))
            db.commit()
            flash("Candidate removed.", "success")
        return redirect(url_for("admin_dashboard"))

    @app.errorhandler(400)
    def bad_request(error):
        return render_template("error.html", code=400, message=error.description), 400

    @app.errorhandler(404)
    def not_found(_error):
        return render_template("error.html", code=404, message="The page or record was not found."), 404

    return app


def login_required(role):
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if session.get("role") != role:
                flash("Please sign in with the appropriate account to continue.", "error")
                return redirect(url_for("login"))
            return view(*args, **kwargs)

        return wrapped

    return decorator


def make_nullifier(app, election_id, voter_id):
    secret = app.config["SECRET_KEY"].encode("utf-8")
    message = f"election:{election_id}:voter:{voter_id}".encode("utf-8")
    return "0x" + hmac.new(secret, message, hashlib.sha256).hexdigest()


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"], timeout=10)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def init_db(app):
    db = sqlite3.connect(app.config["DATABASE"])
    db.execute("PRAGMA foreign_keys = ON")
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS admins (
            id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS voters (
            id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE,
            voter_key TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS elections (
            id INTEGER PRIMARY KEY, title TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL CHECK(status IN ('draft', 'active', 'ended')),
            starts_at TEXT, ends_at TEXT
        );
        CREATE TABLE IF NOT EXISTS candidates (
            id INTEGER PRIMARY KEY, election_id INTEGER NOT NULL REFERENCES elections(id) ON DELETE CASCADE,
            name TEXT NOT NULL, symbol TEXT NOT NULL, manifesto TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS voter_elections (
            voter_id INTEGER NOT NULL REFERENCES voters(id) ON DELETE CASCADE,
            election_id INTEGER NOT NULL REFERENCES elections(id) ON DELETE CASCADE,
            has_voted INTEGER NOT NULL DEFAULT 0 CHECK(has_voted IN (0, 1)),
            voted_at TEXT,
            PRIMARY KEY(voter_id, election_id)
        );
        CREATE TABLE IF NOT EXISTS ballots (
            id INTEGER PRIMARY KEY, election_id INTEGER NOT NULL REFERENCES elections(id),
            candidate_id INTEGER NOT NULL REFERENCES candidates(id),
            tx_hash TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        """
    )
    voter_election_columns = {
        column[1] for column in db.execute("PRAGMA table_info(voter_elections)")
    }
    if "voted_at" not in voter_election_columns:
        db.execute("ALTER TABLE voter_elections ADD COLUMN voted_at TEXT")
    if app.config["DEMO_USERS"]:
        db.execute(
            "INSERT OR IGNORE INTO admins (name, email, password_hash) VALUES (?, ?, ?)",
            ("Demo Administrator", "admin@example.com", generate_password_hash("Admin123!")),
        )
        voter_hash = generate_password_hash("Voter123!")
        db.executemany(
            "INSERT OR IGNORE INTO voters (name, email, voter_key, password_hash) "
            "VALUES (?, ?, ?, ?)",
            [
                ("Demo Voter", "voter@example.com", "DEMO-VOTER-01", voter_hash),
                ("Demo Voter Two", "voter2@example.com", "DEMO-VOTER-02", voter_hash),
                ("Demo Voter Three", "voter3@example.com", "DEMO-VOTER-03", voter_hash),
            ],
        )
    db.commit()
    db.close()


def seed_demo_election(app):
    election_title = "Student Council Demo Election"
    db = sqlite3.connect(app.config["DATABASE"], timeout=10)
    db.row_factory = sqlite3.Row
    try:
        election = db.execute(
            "SELECT id, status FROM elections WHERE title = ? ORDER BY id LIMIT 1",
            (election_title,),
        ).fetchone()
        if election is None:
            cursor = db.execute(
                "INSERT INTO elections (title, description, status) VALUES (?, ?, 'draft')",
                (election_title, "Sample election ready for a complete voter walkthrough."),
            )
            election_id = cursor.lastrowid
        else:
            election_id = election["id"]
        candidates = db.execute(
            "SELECT id FROM candidates WHERE election_id = ? ORDER BY id", (election_id,)
        ).fetchall()
        if not candidates:
            db.executemany(
                "INSERT INTO candidates (election_id, name, symbol, manifesto) VALUES (?, ?, ?, ?)",
                [
                    (election_id, "Aarav Sharma", "★", "A more welcoming and connected campus."),
                    (election_id, "Maya Patel", "◆", "Student-led clubs, events, and support."),
                    (election_id, "Rohan Mehta", "◉", "Clear communication and practical change."),
                ],
            )
            candidates = db.execute(
                "SELECT id FROM candidates WHERE election_id = ? ORDER BY id", (election_id,)
            ).fetchall()
        db.commit()
        if election is None or election["status"] == "draft":
            app.extensions["chain"].create_election(
                election_id, [candidate["id"] for candidate in candidates]
            )
            db.execute(
                "UPDATE elections SET status = 'active', starts_at = CURRENT_TIMESTAMP WHERE id = ?",
                (election_id,),
            )
            db.commit()
    except Exception:
        db.rollback()
        app.logger.exception("Could not prepare the demo election")
        raise
    finally:
        db.close()


if __name__ == "__main__":
    create_app().run(host="127.0.0.1", port=5000, debug=os.environ.get("FLASK_DEBUG") == "1")
