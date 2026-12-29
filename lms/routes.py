"""LMS (Learning Management System) routes."""

from flask import Blueprint, render_template, request, redirect, url_for, flash, jsonify, current_app, session
from flask_login import login_required, current_user, login_user, logout_user
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from datetime import datetime, timedelta
import logging
import os
import secrets
from db import db
from models import UserTable, UserWorks, MXWorks, MXWorkPacks, EmailMessage, DonePacks, ContactSubmission, Video, Interaction, AUnit, Quiz, MyWorkList, UserStreak, ParkedUnit, GPExercise
from lms.utils import parse_email_content, update_work_with_result
from lms.dashboard import MAX_LABEL_LENGTH, build_layout, dashboard_sections, write_layout

logger = logging.getLogger(__name__)

lms_bp = Blueprint("lms", __name__)


# ==================== AUTHENTICATION ==================== #

@lms_bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form['username'].strip().lower()
        password = request.form.get("password")
        # only allow login for users marked active
        user = UserTable.query.filter_by(username=username, is_active=True).first()

        if user and user.password_hash == password:
            login_user(user)
            flash("Login successful!", "success")

            if user.user_role == "student":
                return redirect(url_for("lms.student_home"))
            elif user.user_role == "teacher":
                return redirect(url_for("lms.teacher_home"))
            elif user.user_role == "admin":
                return redirect(url_for("lms.admin_home"))
            elif user.user_role == "admin_new":
                return redirect(url_for("lms.admin_home_new"))
            elif user.user_role == "student_new":
                return redirect(url_for("lms.student_home_new"))
            elif user.user_role == "new":
                return redirect(url_for("lms.student_home_inactive"))
            else:
                flash("Unknown role. Contact admin.", "danger")
        else:
            flash("Invalid credentials", "danger")
    return render_template("login.html")


@lms_bp.route("/logout")
@login_required
def logout():
    logout_user()
    flash("You have been logged out.", "info")
    return redirect(url_for("lms.login"))


# ==================== INDEX ==================== #

@lms_bp.route("/")
def index():
    return redirect(url_for("lms.login"))





# ==================== STUDENT HOME ==================== #

@lms_bp.route('/studenthome')
@login_required
def student_home():
    results = db.session.query(
        UserWorks.pack_id,
        UserWorks.pack_desc,
        UserWorks.work_name,
        UserWorks.work_link,
        UserWorks.username,
        UserWorks.work_id,
        UserWorks.work_views
    ).filter(
        UserWorks.username == current_user.username,
        UserWorks.work_status == 'Assigned'
    ).order_by(UserWorks.pack_desc, UserWorks.pack_id, UserWorks.work_rank).all()

    data = []
    pack_map = {}
    for pack_id, pack_desc, work_name, work_link, username, work_id, work_views in results:
        if pack_id not in pack_map:
            # Extract display name (substring after _ if present)
            display_desc = pack_desc.split('_', 1)[1] if '_' in pack_desc else pack_desc
            pack_entry = {
                "pack_id": pack_id, 
                "pack_desc": pack_desc,
                "display_desc": display_desc,
                "works": []
            }
            pack_map[pack_id] = pack_entry
            data.append(pack_entry)

        pack_map[pack_id]["works"].append({
            "work_name": work_name,
            "work_link": work_link,
            "username": username,
            "work_id": work_id,
            "work_views": work_views
        })

    # filter out packs where all work_names start with 'V' to avoid empty packs
    filtered_data = []
    for pack in data:
        work_names = [w["work_name"] for w in pack["works"]]
        if not all(name.startswith("V") for name in work_names):
            filtered_data.append(pack)

    return render_template(
        'student_home.html',
        full_name=current_user.full_name,
        grouped=filtered_data
    )


@lms_bp.route('/home')
@login_required
def student_home_inactive():
    """Home page for inactive students - shows assigned quizzes."""
    from models import UserQuiz, Quiz
    
    # Get all quizzes assigned to this user
    user_quizzes = db.session.query(UserQuiz, Quiz).join(
        Quiz, UserQuiz.quiz_id == Quiz.id
    ).filter(
        UserQuiz.user_id == current_user.id
    ).all()
    
    quizzes = []
    for user_quiz, quiz in user_quizzes:
        quizzes.append({
            'user_quiz_id': user_quiz.id,
            'quiz_id': quiz.id,
            'title': quiz.title,
            'status': user_quiz.status,
            'score': user_quiz.score,
            'result_summary': user_quiz.result_summary,
            'started_at': user_quiz.started_at,
            'completed_at': user_quiz.completed_at
        })
    
    return render_template(
        'student_home_inactive.html',
        full_name=current_user.full_name,
        quizzes=quizzes
    )


@lms_bp.route('/log_click', methods=['POST'])
def log_click():
    data = request.json
    username = data['username']
    pack_id = data['pack_id']
    work_id = data['work_id']

    db.session.execute(text("""
        UPDATE prod.user_works
        SET work_views = COALESCE(work_views, 0) + 1,
            last_updated = CURRENT_TIMESTAMP
        WHERE username = :u
          AND pack_id = :p
          AND work_id = :w
    """), {'u': username, 'p': int(pack_id), 'w': int(work_id)})

    db.session.commit()
    return jsonify(success=True)


@lms_bp.route('/refresh_all')
@login_required
def refresh_all():
    item_list = db.session.query(
        UserWorks.pack_id,
        UserWorks.pack_desc,
        UserWorks.work_name,
        UserWorks.work_link,
        UserWorks.username,
        UserWorks.work_id,
        UserWorks.work_views
    ).filter(
        UserWorks.username == current_user.username,
        UserWorks.work_status == 'Assigned'
    ).order_by(UserWorks.pack_desc, UserWorks.pack_id, UserWorks.work_rank).all()

    data = []
    pack_map = {}

    for pack_id, pack_desc, work_name, work_link, username, work_id, work_views in item_list:
        if pack_id not in pack_map:
            display_desc = pack_desc.split('_', 1)[1] if '_' in pack_desc else pack_desc
            pack_entry = {
                "pack_id": pack_id, 
                "pack_desc": pack_desc,
                "display_desc": display_desc,
                "works": []
            }
            pack_map[pack_id] = pack_entry
            data.append(pack_entry)
        pack_map[pack_id]["works"].append({
            "work_name": work_name,
            "work_link": work_link,
            "username": username,
            "work_id": work_id,
            "work_views": work_views
        })

    filtered_data = []
    for pack in data:
        work_names = [w["work_name"] for w in pack["works"]]
        if not all(name.startswith("V") for name in work_names):
            filtered_data.append(pack)
    return render_template('_cards.html', grouped=filtered_data)


@lms_bp.route('/student_cards')
@login_required
def student_cards():
    student = request.args.get('student')
    results = db.session.query(
        UserWorks.pack_id,
        UserWorks.pack_desc,
        UserWorks.work_name,
        UserWorks.work_link,
        UserWorks.username,
        UserWorks.work_id,
        UserWorks.work_views
    ).filter(
        UserWorks.username == student,
        UserWorks.work_status == 'Assigned'
    ).order_by(UserWorks.pack_desc, UserWorks.pack_id, UserWorks.work_rank).all()

    data = []
    pack_map = {}
    for pack_id, pack_desc, work_name, work_link, username, work_id, work_views in results:
        if pack_id not in pack_map:
            display_desc = pack_desc.split('_', 1)[1] if '_' in pack_desc else pack_desc
            pack_entry = {
                "pack_id": pack_id, 
                "pack_desc": pack_desc,
                "display_desc": display_desc,
                "works": []
            }
            pack_map[pack_id] = pack_entry
            data.append(pack_entry)
        pack_map[pack_id]["works"].append({
            "work_name": work_name,
            "work_link": work_link,
            "username": username,
            "work_id": work_id,
            "work_views": work_views
        })
    return render_template('_cards.html', grouped=data)


@lms_bp.route('/recent')
@login_required
def recent_submissions():
    page = request.args.get('page', 1, type=int)
    per_page = 20

    query = UserWorks.query.filter_by(
        username=current_user.username,
        work_status='Done'
    ).order_by(UserWorks.last_updated.desc())

    pagination = query.paginate(page=page, per_page=per_page, error_out=False)

    return render_template(
        'recent_submissions.html',
        full_name=current_user.full_name,
        submissions=pagination.items,
        pagination=pagination
    )


# ==================== TEACHER HOME ==================== #

@lms_bp.route("/teacherhome")
@login_required
def teacher_home():
    return render_template("teacher_home.html", name=current_user.full_name)


# ==================== ADMIN HOME & PACK MANAGEMENT ==================== #

@lms_bp.route('/admin_home')
@login_required
def admin_home():
    if current_user.user_role != 'admin':
        return "Forbidden", 403

    students = UserTable.query.filter_by(user_role='student', can_assign_work=True).all()

    broad_areas = db.session.query(MXWorkPacks.broad_area)\
                           .filter(MXWorkPacks.broad_area.isnot(None))\
                           .distinct()\
                           .order_by(MXWorkPacks.broad_area)\
                           .all()
    broad_areas = [area[0] for area in broad_areas if area[0]]

    all_packs = MXWorkPacks.query\
                          .filter(MXWorkPacks.broad_area.isnot(None))\
                          .order_by(MXWorkPacks.broad_area, MXWorkPacks.pack_desc)\
                          .all()

    return render_template(
        'admin_home.html',
        students=students,
        broad_areas=broad_areas,
        all_packs=all_packs
    )


@lms_bp.route("/packdetails/<int:pack_id>")
def pack_details(pack_id):
    sql = text("""
        SELECT p.pack_id, p.pack_desc, w.work_id, w.work_name, w.work_link
        FROM prod.mx_work_packs p
        JOIN LATERAL unnest(string_to_array(p.pack_contents, '|')) WITH ORDINALITY AS wid(work_id_text, ord) ON true
        JOIN prod.mx_works w ON w.work_id = wid.work_id_text::int
        WHERE p.pack_id = :pid
        ORDER BY wid.ord
    """)
    rows = db.session.execute(sql, {"pid": pack_id}).mappings().all()

    if not rows:
        return jsonify({"error": "Pack not found"}), 404

    return jsonify({
        "pack_id": rows[0]["pack_id"],
        "pack_desc": rows[0]["pack_desc"],
        "works": [
            {
                "work_id": r["work_id"],
                "work_name": r["work_name"],
                "work_link": r["work_link"]
            } for r in rows
        ]
    })


@lms_bp.route("/createpack", methods=["POST"])
def create_pack():
    pack_desc = request.form["pack_desc"]
    broad_area = request.form.get("broad_area") or request.form.get("broad_area_select")
    raw_ids = request.form["work_ids"]

    lines = [line.strip() for line in raw_ids.splitlines() if line.strip()]
    numeric_ids = []
    old_ids = []

    for item in lines:
        if item.isdigit():
            numeric_ids.append(int(item))
        else:
            old_ids.append(item)

    with db.engine.begin() as conn:
        result = conn.execute(
            text("SELECT old_work_id, work_id FROM prod.mx_works WHERE old_work_id = ANY(:oids)"),
            {"oids": old_ids}
        ).mappings().all()
        mapping = {row["old_work_id"]: row["work_id"] for row in result}

        missing = [oid for oid in old_ids if oid not in mapping]
        if missing:
            return f"❌ Missing old_work_ids: {', '.join(missing)}", 400

        ordered_work_ids = [
            int(item) if item.isdigit() else mapping[item]
            for item in lines
        ]
        pack_contents = "|".join(str(wid) for wid in ordered_work_ids)

        result = conn.execute(
            text("""
                INSERT INTO prod.mx_work_packs (pack_desc, broad_area, pack_contents, last_updated)
                VALUES (:desc, :area, :contents, CURRENT_TIMESTAMP)
                RETURNING pack_id, pack_desc
            """),
            {"desc": pack_desc, "area": broad_area, "contents": pack_contents}
        ).mappings().first()

        logger.info(f"✅ CREATED pack_id={result['pack_id']} | {result['pack_desc']}")

    return redirect(url_for("lms.admin_home"))


@lms_bp.route('/update_pack_works/<int:pack_id>', methods=['POST'])
@login_required
def update_pack_works(pack_id):
    data = request.get_json()
    work_ids = data.get('work_ids', [])
    pack_desc = data.get('pack_desc', '').strip()
    
    if not work_ids:
        return "No work IDs provided.", 400
    if not pack_desc:
        return "Pack description is required.", 400

    with db.engine.begin() as conn:
        old_ids = [wid for wid in work_ids if not str(wid).isdigit()]
        mapping = {}
        if old_ids:
            result = conn.execute(
                text("SELECT old_work_id, work_id FROM prod.mx_works WHERE old_work_id = ANY(:oids)"),
                {"oids": old_ids}
            ).mappings().all()
            mapping = {row["old_work_id"]: row["work_id"] for row in result}
            missing = [oid for oid in old_ids if oid not in mapping]
            if missing:
                return f"❌ Missing old_work_ids: {', '.join(missing)}", 400

        ordered_work_ids = [
            int(wid) if str(wid).isdigit() else mapping[wid]
            for wid in work_ids
        ]
        pack_contents = "|".join(str(wid) for wid in ordered_work_ids)

        conn.execute(
            text("""
                UPDATE prod.mx_work_packs
                SET pack_contents = :contents, pack_desc = :pack_desc, last_updated = CURRENT_TIMESTAMP
                WHERE pack_id = :pack_id
            """),
            {"contents": pack_contents, "pack_desc": pack_desc, "pack_id": pack_id}
        )
    return "OK"


@lms_bp.route('/assignwork', methods=['POST'])
@login_required
def assign_work():
    from sqlalchemy.sql import bindparam
    
    students = request.form.getlist('student')
    pack_id = int(request.form['package_id'])
    force = (request.form.get('force') == 'true')
    results = []

    for student in students:
        logger.info(f"Assigning pack_id={pack_id} to student={student}")

        fetch_ids_sql = text("""
            SELECT unnest(string_to_array(pack_contents, '|')) AS work_id
            FROM prod.mx_work_packs
            WHERE pack_id = :pack_id
        """)
        work_ids_raw = db.session.execute(fetch_ids_sql, {"pack_id": pack_id}).mappings().all()
        work_ids = []
        for r in work_ids_raw:
            s = (r['work_id'] or '').strip()
            if not s:
                continue
            try:
                work_ids.append(int(s))
            except ValueError:
                logger.warning(f"Non-integer work_id in pack {pack_id}: {s} (skipped)")
        work_ids = list(dict.fromkeys(work_ids))

        logger.info(f"Fetched work_ids for pack_id={pack_id}: {work_ids}")
        if not work_ids:
            results.append({
                "student": student,
                "conflict": True,
                "conflict_items": [],
                "can_assign": False,
                "message": f"❌ No valid work_ids found for package {pack_id}."
            })
            continue

        conflict_sql = text("""
            SELECT work_id, pack_id, work_name
            FROM prod.user_works
            WHERE username = :username
              AND work_id IN :work_ids
              AND pack_id != :pack_id
              AND COALESCE(work_name,'') NOT LIKE 'V%%'
        """).bindparams(bindparam("work_ids", expanding=True))

        conflicts = db.session.execute(
            conflict_sql, {"username": student, "work_ids": work_ids, "pack_id": pack_id}
        ).mappings().all()

        conflict_items = [{"id": str(row['work_id']), "name": row['work_name']} for row in conflicts]

        if conflicts and not force:
            results.append({
                "student": student,
                "conflict": True,
                "conflict_items": conflict_items,
                "can_assign": False,
                "message": f"Student {student}: {len(conflicts)} conflicts"
            })
            continue

        fetch_sql = text("""
            SELECT 
                m.pack_id,
                m.pack_desc,
                r.work_id,
                r.work_level,
                r.work_name,
                r.work_link,
                ROW_NUMBER() OVER () AS work_rank
            FROM prod.mx_works r
            JOIN (
                SELECT pack_id, pack_desc, unnest(string_to_array(pack_contents, '|')) AS work_id
                FROM prod.mx_work_packs
                WHERE pack_id = :pack_id
            ) m ON r.work_id = m.work_id::int
        """)
        works = db.session.execute(fetch_sql, {"pack_id": pack_id}).mappings().all()
        if not works:
            results.append({
                "student": student,
                "conflict": True,
                "conflict_items": [],
                "can_assign": False,
                "message": f"❌ No works found for package {pack_id}."
            })
            continue

        conflict_ids = {int(c['work_id']) for c in conflicts} if conflicts else set()

        insert_sql = text("""
            INSERT INTO prod.user_works (
                username, pack_id, work_id,
                work_level, work_name, work_link,
                work_rank, pack_desc,
                work_score, incorrect, work_views, work_status, last_updated
            ) VALUES (
                :username, :pack_id, :work_id,
                :work_level, :work_name, :work_link,
                :work_rank, :pack_desc,
                NULL, NULL, NULL, :work_status, CURRENT_TIMESTAMP
            )
            ON CONFLICT (username, pack_id, work_id) DO NOTHING;
        """)

        try:
            with db.engine.begin() as conn:
                for w in works:
                    status = 'Past' if int(w["work_id"]) in conflict_ids else 'Future'
                    conn.execute(insert_sql, {
                        "username": student,
                        "pack_id": int(w["pack_id"]),
                        "work_id": int(w["work_id"]),
                        "work_level": w["work_level"],
                        "work_name": w["work_name"],
                        "work_link": w["work_link"],
                        "work_rank": int(w["work_rank"]),
                        "pack_desc": w["pack_desc"],
                        "work_status": status
                    })
            results.append({
                "student": student,
                "conflict": False,
                "conflict_items": [],
                "can_assign": True,
                "message": f"✅ Assigned package {pack_id} to {student} "
                           f"({len(works)} works added; {len(conflict_ids)} Past, "
                           f"{len(works) - len(conflict_ids)} Future)"
            })
        except Exception as e:
            logger.exception("Assign failed")
            results.append({
                "student": student,
                "conflict": True,
                "conflict_items": [],
                "can_assign": False,
                "message": f"❌ Assign failed: {e}"
            })

    return jsonify(results=results)


@lms_bp.route('/mark_complete', methods=['POST'])
@login_required
def mark_complete():
    data = request.get_json()
    username = data.get('username')
    work_id = data.get('work_id')
    row = UserWorks.query.filter_by(username=username, work_id=int(work_id)).first()
    if row:
        row.work_status = "Done"
        row.work_score = "Complete"
        row.incorrect = "-"
        row.last_updated = datetime.utcnow()
        db.session.commit()
        return "OK"
    return "Not found", 404


@lms_bp.route('/mark_pack_done', methods=['POST'])
@login_required
def mark_pack_done():
    data = request.get_json()
    username = data.get('username')
    pack_id = int(data.get('pack_id'))
    
    existing = DonePacks.query.filter_by(username=username, pack_id=pack_id).first()
    if not existing:
        done_pack = DonePacks(username=username, pack_id=pack_id)
        db.session.add(done_pack)
        db.session.commit()
        return jsonify(success=True, message=f"Pack {pack_id} marked as done for {username}")
    else:
        return jsonify(success=True, message=f"Pack {pack_id} already marked as done for {username}")


@lms_bp.route('/restore_pack', methods=['POST'])
@login_required
def restore_pack():
    data = request.get_json()
    username = data.get('username')
    pack_id = int(data.get('pack_id'))
    
    done_pack = DonePacks.query.filter_by(username=username, pack_id=pack_id).first()
    if done_pack:
        db.session.delete(done_pack)
        db.session.commit()
        return jsonify(success=True, message=f"Pack {pack_id} restored for {username}")
    else:
        return jsonify(success=False, message=f"Pack {pack_id} was not found in done list for {username}")


@lms_bp.route('/update_work_status', methods=['POST'])
@login_required
def update_work_status():
    data = request.get_json()
    username = data.get('username')
    pack_id = int(data.get('pack_id'))
    work_id = int(data.get('work_id'))
    status = data.get('status')
    row = UserWorks.query.filter_by(username=username, pack_id=pack_id, work_id=work_id).first()
    if row:
        row.work_status = status
        db.session.commit()
        return jsonify(success=True)
    return jsonify(success=False, message="Work not found"), 404


@lms_bp.route('/check_pack_id/<int:pack_id>')
@login_required
def check_pack_id(pack_id):
    exists = db.session.query(MXWorkPacks.pack_id).filter_by(pack_id=pack_id).first() is not None
    return jsonify({'exists': exists})


@lms_bp.route('/fine_tune', methods=['GET'])
@login_required
def fine_tune():
    students = UserTable.query.filter_by(user_role='student', can_assign_work=True).all()
    selected_student = request.args.get('student')
    selected_status = request.args.getlist('status')
    if not selected_status:
        selected_status = ['Future', 'Assigned', 'Done', 'Past', 'X-Delete']

    logger.info(f"Selected student: {selected_student}")
    logger.info(f"Selected statuses: {selected_status}")

    packs = []
    done_packs = []
    results = []
    
    if selected_student:
        completed_pack_ids_query = db.session.query(DonePacks.pack_id).filter_by(username=selected_student)
        completed_pack_ids = completed_pack_ids_query.subquery()
        
        done_packs_info = db.session.query(
            DonePacks.pack_id,
            UserWorks.pack_desc
        ).join(
            UserWorks, DonePacks.pack_id == UserWorks.pack_id
        ).filter(
            DonePacks.username == selected_student
        ).distinct().all()
        
        done_packs = [{"pack_id": pack_id, "pack_desc": pack_desc} for pack_id, pack_desc in done_packs_info]
        
        results = db.session.query(
            UserWorks.pack_id,
            UserWorks.pack_desc,
            UserWorks.work_name,
            UserWorks.work_link,
            UserWorks.username,
            UserWorks.work_id,
            UserWorks.work_views,
            UserWorks.work_status,
            UserWorks.work_score
        ).filter(
            UserWorks.username == selected_student,
            UserWorks.work_status.in_(selected_status),
            ~UserWorks.pack_id.in_(completed_pack_ids)
        ).order_by(UserWorks.pack_id, UserWorks.work_rank).all()
        logger.info(f"Results found: {len(results)}")

        pack_map = {}
        for pack_id, pack_desc, work_name, work_link, username, work_id, work_views, work_status, work_score in results:
            if pack_id not in pack_map:
                pack_entry = {"pack_id": pack_id, "pack_desc": pack_desc, "works": []}
                pack_map[pack_id] = pack_entry
                packs.append(pack_entry)
            pack_map[pack_id]["works"].append({
                "work_name": work_name,
                "work_link": work_link,
                "username": username,
                "work_id": work_id,
                "work_views": work_views,
                "work_status": work_status,
                "pack_id": pack_id,
                "work_score": work_score
            })

    return render_template(
        'fine_tune.html',
        students=students,
        selected_student=selected_student,
        selected_status=selected_status,
        packs=packs,
        done_packs=done_packs
    )


@lms_bp.route('/pack_report')
@login_required
def pack_report():
    if current_user.user_role != 'admin':
        return "Forbidden", 403

    rows = db.session.execute(text("""
        SELECT pack_id, pack_desc, broad_area, work_rank, work_id, work_name, work_filename, work_link
        FROM prod.packs
        ORDER BY broad_area, pack_desc, pack_id, work_rank
    """)).mappings().all()

    area_map = {}
    for r in rows:
        area = r['broad_area'] or 'Uncategorized'
        pack_key = f"{r['pack_id']}-{r['pack_desc']}"
        if area not in area_map:
            area_map[area] = {}
        if pack_key not in area_map[area]:
            area_map[area][pack_key] = []
        area_map[area][pack_key].append({
            "work_id": r["work_id"],
            "work_name": r["work_name"],
            "work_filename": r["work_filename"],
            "work_link": r["work_link"],
            "work_rank": r["work_rank"]
        })

    return render_template('pack_report.html', area_map=area_map)


# ==================== EMAIL & CONTACT ==================== #

@lms_bp.route('/mailgun_webhook', methods=['POST'])
def mailgun_webhook():
    global last_result

    sender = request.form.get('sender', 'Unknown Sender')
    subject = request.form.get('subject', '(No Subject)')
    html_body = request.form.get('body-html', '')
    plain_body = request.form.get('body-plain', '(No Body)')

    result = parse_email_content(subject, html_body or plain_body)

    LOG_EMAILS = True
    if LOG_EMAILS:
        email = EmailMessage(sender=sender, subject=subject, body=plain_body, parsed=result)
        db.session.add(email)
        db.session.commit()

    update_work_with_result(result)

    return "Email processed", 200


@lms_bp.route('/emails')
@login_required
def emails():
    messages = EmailMessage.query.order_by(EmailMessage.id.desc()).limit(20).all()
    return render_template('emails.html', messages=messages, last_result=None)


@lms_bp.route('/contact', methods=['GET'])
def contact():
    return render_template('contact.html')


@lms_bp.route('/contact_submit', methods=['POST'])
def contact_submit():
    data = request.get_json(silent=True) or request.form or {}
    your_name = (data.get('your_name') or '').strip()
    phone = (data.get('phone') or '').strip()
    email = (data.get('email') or '').strip()
    child_name = (data.get('child_name') or '').strip()
    grade = (data.get('grade') or '').strip()
    subject = (data.get('subject') or '').strip()
    about = (data.get('about') or '').strip()

    safe = lambda s: (s or '').replace('|', ' ')
    parts = [safe(your_name), safe(phone), safe(email), safe(child_name), safe(grade), safe(subject), safe(about)]
    content = '|'.join(parts)

    ip = request.headers.get('X-Forwarded-For', request.remote_addr)

    cs = ContactSubmission(content=content, ip_address=ip)
    db.session.add(cs)
    db.session.commit()

    cutoff = datetime.utcnow() - timedelta(hours=1)
    recent_count = ContactSubmission.query.filter(
        ContactSubmission.ip_address == ip,
        ContactSubmission.created_at >= cutoff
    ).count()

    if recent_count > 3:
        logger.info(f"Rate limit reached for IP={ip} recent_count={recent_count}")
        return jsonify(success=True, sms_sent=False, message='Rate limit reached; submission saved.')

    TW_SID = os.getenv('TWILIO_ACCOUNT_SID')
    TW_TOKEN = os.getenv('TWILIO_AUTH_TOKEN')
    TW_FROM = os.getenv('TWILIO_FROM_NUMBER')
    TO_NUMBER = os.getenv('CONTACT_TARGET_NUMBER', '+14165600611')

    if not (TW_SID and TW_TOKEN and TW_FROM):
        logger.warning('Twilio credentials not configured; skipping SMS send')
        return jsonify(success=True, sms_sent=False, message='Submission saved; SMS not sent (no credentials).')

    try:
        from twilio.rest import Client
        preview = content if len(content) <= 300 else content[:300] + '...'
        logger.info(f"Attempting to send contact SMS from={TW_FROM} to={TO_NUMBER} ip={ip} content_preview={preview}")
        client = Client(TW_SID, TW_TOKEN)
        sms = client.messages.create(body=content, from_=TW_FROM, to=TO_NUMBER)
        cs.sms_sent = True
        cs.sms_sent_at = datetime.utcnow()
        db.session.commit()
        try:
            sid = getattr(sms, 'sid', None)
            status = getattr(sms, 'status', None)
            logger.info(f"Sent contact SMS sid={sid} status={status} for ip={ip}")
        except Exception:
            logger.info(f"Sent contact SMS (no response attributes) for ip={ip}")
        return jsonify(success=True, sms_sent=True)
    except Exception as e:
        try:
            from twilio.base.exceptions import TwilioRestException
            if isinstance(e, TwilioRestException):
                logger.error(f"Twilio error when sending SMS: status={getattr(e, 'status', None)} code={getattr(e, 'code', None)} msg={str(e)}")
            else:
                logger.exception('Failed to send contact SMS')
        except Exception:
            logger.exception('Failed to send contact SMS (error inspecting exception)')
        return jsonify(success=True, sms_sent=False, error=str(e))


@lms_bp.route('/_debug/twilio_status', methods=['GET'])
def _debug_twilio_status():
    keys = ['TWILIO_ACCOUNT_SID', 'TWILIO_AUTH_TOKEN', 'TWILIO_FROM_NUMBER', 'CONTACT_TARGET_NUMBER']
    missing = [k for k in keys if not os.getenv(k)]
    return jsonify(twilio_configured=(len(missing) == 0), missing=missing)


@lms_bp.route('/check_assignment_conflicts', methods=['POST'])
@login_required
def check_assignment_conflicts():
    data = request.get_json()
    student = data.get('student')
    pack_id = int(data.get('pack_id'))
    
    pack_works = db.session.execute(
        text("""
            SELECT mw.work_id, mw.work_name 
            FROM prod.mx_works mw
            JOIN (
                SELECT UNNEST(string_to_array(pack_contents, '|'))::int as work_id 
                FROM prod.mx_work_packs 
                WHERE pack_id = :pack_id
            ) pw ON mw.work_id = pw.work_id
        """), 
        {"pack_id": pack_id}
    ).mappings().all()
    
    conflicts = []
    
    for work in pack_works:
        if work['work_name'].startswith('V-'):
            continue
            
        existing = db.session.execute(
            text("""
                SELECT pack_id FROM prod.user_works 
                WHERE username = :student 
                AND work_id = :work_id 
                AND pack_id != :pack_id
            """),
            {"student": student, "work_id": work['work_id'], "pack_id": pack_id}
        ).mappings().first()
        
        if existing:
            conflicts.append({
                "work_id": work['work_id'],
                "work_name": work['work_name'],
                "existing_pack_id": existing['pack_id']
            })
    
    return jsonify({"conflicts": conflicts})


@lms_bp.route('/process_assignment', methods=['POST'])
@login_required
def process_assignment():
    import json
    
    student = request.form.get('student')
    pack_id = int(request.form.get('package_id'))
    mode = request.form.get('assignment_mode', 'normal')
    conflicts_json = request.form.get('conflicts', '[]')
    
    try:
        conflicts = json.loads(conflicts_json) if conflicts_json else []
        conflict_work_ids = [c['workId'] for c in conflicts]
        
        pack_info = db.session.execute(
            text("""
                SELECT pack_desc FROM prod.mx_work_packs 
                WHERE pack_id = :pack_id
            """),
            {"pack_id": pack_id}
        ).mappings().first()
        
        if not pack_info:
            return jsonify({
                "success": False,
                "message": f"❌ Pack {pack_id} not found"
            })
        
        pack_works = db.session.execute(
            text("""
                SELECT mw.work_id, mw.work_name, mw.work_link, mw.work_level,
                       ROW_NUMBER() OVER() as work_rank
                FROM prod.mx_works mw
                JOIN (
                    SELECT UNNEST(string_to_array(pack_contents, '|'))::int as work_id
                    FROM prod.mx_work_packs 
                    WHERE pack_id = :pack_id
                ) pw ON mw.work_id = pw.work_id
            """), 
            {"pack_id": pack_id}
        ).mappings().all()
        
        existing_works = db.session.execute(
            text("""
                SELECT work_id FROM prod.user_works 
                WHERE username = :student AND pack_id = :pack_id
            """),
            {"student": student, "pack_id": pack_id}
        ).mappings().all()
        
        existing_work_ids = [w['work_id'] for w in existing_works]
        
        for work in pack_works:
            work_id = work['work_id']
            
            if work_id in existing_work_ids:
                continue
                
            if mode == 'accept_dupes' and work_id in conflict_work_ids:
                status = 'Past'
            elif mode == 'reject_dupes' and work_id in conflict_work_ids:
                continue
            else:
                status = 'Future'
            
            db.session.execute(
                text("""
                    INSERT INTO prod.user_works 
                    (username, pack_id, work_id, work_level, work_name, work_link, 
                     work_rank, pack_desc, work_score, incorrect, work_views, 
                     work_status, last_updated)
                    VALUES (:username, :pack_id, :work_id, :work_level, :work_name, 
                            :work_link, :work_rank, :pack_desc, NULL, NULL, NULL, 
                            :status, CURRENT_TIMESTAMP)
                """),
                {
                    "username": student,
                    "pack_id": pack_id,
                    "work_id": work_id,
                    "work_level": work['work_level'],
                    "work_name": work['work_name'],
                    "work_link": work['work_link'],
                    "work_rank": work['work_rank'],
                    "pack_desc": pack_info['pack_desc'],
                    "status": status
                }
            )
        
        db.session.commit()
        
        return jsonify({
            "success": True,
            "message": f"✅ Pack {pack_id} processed for {student} (mode: {mode})"
        })
        
    except Exception as e:
        db.session.rollback()
        logger.error(f"Error processing assignment: {e}")
        return jsonify({
            "success": False,
            "message": f"❌ Error processing pack {pack_id} for {student}: {str(e)}"
        })


# ==================== NEW LMS (admin_new / student_new) ==================== #

@lms_bp.route('/admin-new')
@login_required
def admin_home_new():
    if current_user.user_role not in ('admin', 'admin_new'):
        return "Forbidden", 403
    if current_user.user_role == 'admin_new':
        session.setdefault('create_user_csrf', secrets.token_urlsafe(32))
    sections = dashboard_sections(current_app.config.get('DASHBOARD_LAYOUT_PATH', ''),
                                  current_user.user_role == 'admin_new')
    return render_template("admin_new.html", create_user_csrf=session.get('create_user_csrf'),
                           sections=sections, max_label_length=MAX_LABEL_LENGTH)


def _valid_csrf(data):
    expected = session.get('create_user_csrf')
    supplied = data.get('csrf_token')
    return (isinstance(expected, str) and isinstance(supplied, str)
            and supplied.isascii() and secrets.compare_digest(expected, supplied))


@lms_bp.route('/admin-new/layout', methods=['POST'])
@login_required
def save_dashboard_layout():
    if not current_user.is_active or current_user.user_role != 'admin_new':
        return jsonify(ok=False, error='Forbidden'), 403
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify(ok=False, error='Expected a JSON object.'), 400
    if not _valid_csrf(data):
        return jsonify(ok=False, error='Invalid request token. Reload the page and try again.'), 403
    try:
        write_layout(current_app.config['DASHBOARD_LAYOUT_PATH'], build_layout(data))
    except ValueError as exc:
        return jsonify(ok=False, error=str(exc)), 400
    except OSError:
        logger.exception('Could not save the dashboard layout')
        return jsonify(ok=False, error='Could not save the layout.'), 500
    return jsonify(ok=True)


@lms_bp.route('/admin-new/users', methods=['POST'])
@login_required
def create_user():
    if not current_user.is_active or current_user.user_role != 'admin_new':
        return jsonify(ok=False, error='Forbidden'), 403

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify(ok=False, error='Expected a JSON object.'), 400
    if not _valid_csrf(data):
        return jsonify(ok=False, error='Invalid request token. Reload the page and try again.'), 403

    values = {}
    for field in ('username', 'password_hash', 'user_role', 'full_name', 'student_level', 'hint'):
        value = data.get(field)
        if not isinstance(value, str):
            return jsonify(ok=False, error=f'{field} must be a string.'), 400
        values[field] = value if field == 'password_hash' else value.strip()
    for field in ('username', 'password_hash', 'user_role', 'full_name'):
        if not values[field].strip():
            return jsonify(ok=False, error=f'{field} is required.'), 400
    values['username'] = values['username'].lower()

    try:
        if UserTable.query.filter_by(username=values['username']).first():
            return jsonify(ok=False, error='Username already exists.'), 409
        db.session.add(UserTable(**values, is_active=True))
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        logger.exception('Could not create user')
        return jsonify(ok=False, error='Could not create user. Please try again.'), 500
    return jsonify(ok=True), 201


@lms_bp.route('/student-new')
@login_required
def student_home_new():
    if current_user.user_role not in ('student_new', 'new'):
        return "Forbidden", 403

    from collections import defaultdict

    username = current_user.username

    # ── 1. Fetch ALL work rows for this student ────────────────────────────
    all_rows = MyWorkList.query.filter_by(user=username).all()

    # Per-unit quiz progress (all statuses, for progress bar)
    from collections import defaultdict as _dd
    q_progress = _dd(lambda: {'total': 0, 'done': 0})
    for _r in all_rows:
        if _r.item_code.startswith('Q-') and _r.status in ('assigned', 'done'):
            q_progress[_r.au_name]['total'] += 1
            if _r.status == 'done':
                q_progress[_r.au_name]['done'] += 1

    # Achievement stats
    total_done      = sum(1 for _r in all_rows if _r.status == 'done')
    total_remaining = sum(1 for _r in all_rows if _r.status == 'assigned' and _r.item_code.startswith('Q-'))
    streak_row = UserStreak.query.get(current_user.id)
    stats = {'done': total_done, 'remaining': total_remaining, 'streak': streak_row.streak if streak_row else 0}

    if not all_rows:
        return render_template("student_new.html", units=[],
                               student_name=current_user.full_name or username,
                               stats=stats)

    # Keep only assigned items (quizzes, videos, and interactions)
    work_rows = [r for r in all_rows if r.status == 'assigned']

    # ── 2. Determine au_name ordering from a_unit table ────────────────────
    au_names = list({row.au_name for row in work_rows})
    unit_rows = (AUnit.query
                 .filter(AUnit.au_name.in_(au_names))
                 .order_by(AUnit.au_id)
                 .all())

    ordered_au_names = [u.au_name for u in unit_rows]
    for name in au_names:
        if name not in ordered_au_names:
            ordered_au_names.append(name)

    # Map au_name → item-code position from au_content
    au_content_order = {}
    for unit in unit_rows:
        codes = [c.strip() for c in (unit.au_content or '').split('|') if c.strip()]
        au_content_order[unit.au_name] = {code: i for i, code in enumerate(codes)}

    # ── 3. Group and sort work rows ────────────────────────────────────────
    work_by_unit = defaultdict(list)
    for row in work_rows:
        work_by_unit[row.au_name].append(row)

    for au_name in work_by_unit:
        order = au_content_order.get(au_name, {})
        work_by_unit[au_name].sort(key=lambda r: order.get(r.item_code, 9999))

    # ── 4. Build item lookup maps ──────────────────────────────────────────
    q_codes = {r.item_code for rows in work_by_unit.values() for r in rows if r.item_code.startswith('Q-')}
    v_codes = {r.item_code for rows in work_by_unit.values() for r in rows if r.item_code.startswith('V-')}
    i_codes = {r.item_code for rows in work_by_unit.values() for r in rows if r.item_code.startswith('I-')}

    quiz_titles  = {}
    quiz_ids     = {}
    quiz_total_q = {}
    if q_codes:
        for q in Quiz.query.filter(Quiz.quiz_code.in_(q_codes)).all():
            quiz_titles[q.quiz_code]  = q.title
            quiz_ids[q.quiz_code]     = q.id
            quiz_total_q[q.quiz_code] = q.question_count or 0

    video_names = {}
    if v_codes:
        for v in Video.query.filter(Video.lesson_code.in_(v_codes)).all():
            video_names[v.lesson_code] = v.display_name

    interaction_names = {}
    if i_codes:
        for i in Interaction.query.filter(Interaction.lesson_code.in_(i_codes)).all():
            interaction_names[i.lesson_code] = i.display_name

    gp_codes = {r.item_code for rows in work_by_unit.values() for r in rows if r.item_code.startswith('GP-')}
    gp_info = {}
    if gp_codes:
        from gp.attempts import current_attempt
        from models import GPVersion
        for exercise in GPExercise.query.filter(GPExercise.code.in_(gp_codes)).all():
            attempt = current_attempt(current_user.id, exercise.id)
            version = db.session.get(GPVersion, attempt.version_id if attempt else exercise.published_version_id) \
                if (attempt or exercise.published_version_id) else None
            gp_info[exercise.code] = {
                'title': version.document['title'] if version else exercise.title,
                'total': len(version.document['questions']) if version else 0,
                'current': attempt.state['question_index'] + 1 if attempt and attempt.status == 'in_progress' else None,
                'completed': bool(attempt and attempt.status == 'completed'),
            }

    # ── 5. Assemble template-ready structure ───────────────────────────────
    # Only show a unit if it has at least one assigned quiz or GP; videos ride along.
    units = []
    for au_name in ordered_au_names:
        rows = work_by_unit.get(au_name, [])
        if not rows:
            continue
        has_assigned_activity = any(
            (r.item_code.startswith('Q-') or r.item_code.startswith('GP-')) and r.status == 'assigned'
            for r in rows
        )
        if not has_assigned_activity:
            continue
        items = []
        for row in rows:
            if row.item_code.startswith('GP-'):
                info = gp_info.get(row.item_code)
                if not info or info['completed']:
                    continue
                items.append({
                    'code':    row.item_code,
                    'type':    'gp',
                    'name':    info['title'],
                    'url':     url_for('gp.gp_execute', gp=row.item_code),
                    'views':   row.views or 0,
                    'current': info['current'],
                    'total':   info['total'],
                })
            elif row.item_code.startswith('Q-'):
                items.append({
                    'code':    row.item_code,
                    'type':    'quiz',
                    'name':    quiz_titles.get(row.item_code, row.item_code),
                    'url':     None,
                    'quiz_id': quiz_ids.get(row.item_code),
                    'views':   row.views or 0,
                    'answered': row.questions_answered or 0,
                    'total_q': quiz_total_q.get(row.item_code, 0),
                })
            elif row.item_code.startswith('V-'):
                items.append({
                    'code':  row.item_code,
                    'type':  'video',
                    'name':  video_names.get(row.item_code, row.item_code),
                    'url':   row.item_detail,
                    'views': row.views or 0,
                })
            elif row.item_code.startswith('I-'):
                items.append({
                    'code':  row.item_code,
                    'type':  'interaction',
                    'name':  interaction_names.get(row.item_code, row.item_code),
                    'url':   row.item_detail,
                    'views': row.views or 0,
                })
            else:
                items.append({'code': row.item_code, 'type': 'unknown',
                              'name': row.item_code, 'url': None, 'views': row.views or 0})
        prog = q_progress[au_name]
        units.append({'au_name': au_name, 'work_items': items,
                      'done_q': prog['done'], 'total_q': prog['total']})

    return render_template("student_new.html", units=units,
                           student_name=current_user.full_name or username,
                           user_id=current_user.id,
                           stats=stats)


@lms_bp.route('/student-new/mark-viewed', methods=['POST'])
@login_required
def student_mark_viewed():
    if current_user.user_role not in ('student_new', 'new'):
        return jsonify(ok=False), 403
    item_code = (request.get_json(silent=True) or {}).get('item_code', '')
    if not item_code:
        return jsonify(ok=False), 400
    row = MyWorkList.query.filter_by(user=current_user.username, item_code=item_code).first()
    if row:
        row.views = (row.views or 0) + 1
        db.session.commit()
    return jsonify(ok=True)


@lms_bp.route('/student-new/submissions')
@login_required
def student_submissions():
    if current_user.user_role not in ('student_new', 'new'):
        return "Forbidden", 403

    username = current_user.username

    done_rows = (MyWorkList.query
                 .filter_by(user=username, status='done')
                 .filter(db.or_(MyWorkList.item_code.like('Q-%'), MyWorkList.item_code.like('GP-%')))
                 .order_by(MyWorkList.last_updated.desc())
                 .all())

    q_codes = [r.item_code for r in done_rows if r.item_code.startswith('Q-')]
    quiz_titles = {}
    quiz_ids    = {}
    if q_codes:
        for q in Quiz.query.filter(Quiz.quiz_code.in_(q_codes)).all():
            quiz_titles[q.quiz_code] = q.title
            quiz_ids[q.quiz_code]    = q.id

    # A GP appears only when its attempt really completed (not when an admin marked it done).
    completed_gp = {}
    gp_codes = [r.item_code for r in done_rows if r.item_code.startswith('GP-')]
    if gp_codes:
        from gp.attempts import current_attempt
        for exercise in GPExercise.query.filter(GPExercise.code.in_(gp_codes)).all():
            attempt = current_attempt(current_user.id, exercise.id)
            if attempt and attempt.status == 'completed':
                completed_gp[exercise.code] = exercise.title

    submissions = []
    for r in done_rows:
        if r.item_code.startswith('GP-'):
            if r.item_code not in completed_gp:
                continue
            submissions.append({'code': r.item_code, 'name': completed_gp[r.item_code], 'au_name': r.au_name,
                                'score': 'Complete', 'incorrect': 'Complete', 'quiz_id': None, 'type': 'gp'})
            continue
        submissions.append({
            'code':      r.item_code,
            'name':      quiz_titles.get(r.item_code, r.item_code),
            'au_name':   r.au_name,
            'score':     r.score or '—',
            'incorrect': r.incorrect or '—',
            'quiz_id':   quiz_ids.get(r.item_code),
            'type':      'quiz',
        })

    return render_template("student_submissions.html",
                           submissions=submissions,
                           user_id=current_user.id,
                           student_name=current_user.full_name or username)


# ==================== VIDEOS ==================== #

@lms_bp.route('/videos/list')
@login_required
def lesson_list():
    if current_user.user_role not in ('admin', 'admin_new'):
        return "Forbidden", 403
    videos = Video.query.order_by(Video.broad_area, Video.display_name).all()
    # Compute used_codes: all V-xxxx codes appearing in any unit's au_content
    all_contents = AUnit.query.with_entities(AUnit.au_content).all()
    used_codes = set()
    for (content,) in all_contents:
        if content:
            for code in content.split('|'):
                code = code.strip()
                if code.startswith('V-'):
                    used_codes.add(code)
    # Group by broad_area
    from collections import defaultdict
    grouped = defaultdict(list)
    for video in videos:
        grouped[video.broad_area or 'Uncategorised'].append(video)
    # Sort keys, put Uncategorised last
    areas = sorted(grouped.keys(), key=lambda k: (k == 'Uncategorised', k))
    broad_areas = sorted(set(v.broad_area for v in videos if v.broad_area))
    return render_template("lesson_list.html", grouped=grouped, areas=areas, broad_areas=broad_areas, used_codes=used_codes)


@lms_bp.route('/videos/create', methods=['POST'])
@login_required
def videos_create():
    if current_user.user_role not in ('admin', 'admin_new'):
        return jsonify({'ok': False, 'error': 'Forbidden'}), 403
    data         = request.get_json(force=True)
    file_name    = (data.get('file_name') or '').strip()
    display_name = (data.get('display_name') or '').strip()
    broad_area   = (data.get('broad_area') or '').strip()
    if not file_name or not display_name:
        return jsonify({'ok': False, 'error': 'file_name and display_name are required'}), 400
    video = Video(
        file_name=file_name,
        display_name=display_name,
        broad_area=broad_area or None
    )
    db.session.add(video)
    db.session.flush()  # assigns video.id from SERIAL before commit
    video.lesson_code = f'V-{video.id:04d}'
    db.session.commit()
    return jsonify({'ok': True, 'id': video.id, 'lesson_code': video.lesson_code})


@lms_bp.route('/videos/update-details', methods=['POST'])
@login_required
def videos_update_details():
    if current_user.user_role not in ('admin', 'admin_new'):
        return jsonify({'ok': False, 'error': 'Forbidden'}), 403
    data     = request.get_json(force=True)
    video_id = data.get('id')
    details  = (data.get('details') or '').strip()
    if not video_id:
        return jsonify({'ok': False, 'error': 'id is required'}), 400
    video = Video.query.get(video_id)
    if not video:
        return jsonify({'ok': False, 'error': 'Video not found'}), 404
    video.details = details or None
    db.session.commit()
    return jsonify({'ok': True})


@lms_bp.route('/videos/update', methods=['POST'])
@login_required
def videos_update():
    """Save metadata and notes together; filename edits also update assigned playback URLs."""
    if current_user.user_role not in ('admin', 'admin_new'):
        return jsonify({'ok': False, 'error': 'Forbidden'}), 403
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({'ok': False, 'error': 'A JSON object is required'}), 400
    video_id = data.get('id')
    if type(video_id) is not int or video_id <= 0:
        return jsonify({'ok': False, 'error': 'A positive integer id is required'}), 400
    fields = {}
    for field, limit in (('file_name', 255), ('display_name', 255),
                         ('broad_area', 100), ('details', None)):
        value = data.get(field)
        if not isinstance(value, str):
            return jsonify({'ok': False, 'error': f'{field} must be a string'}), 400
        value = value.strip()
        if field in ('file_name', 'display_name') and not value:
            return jsonify({'ok': False, 'error': f'{field} is required'}), 400
        if limit is not None and len(value) > limit:
            return jsonify({'ok': False, 'error': f'{field} must be at most {limit} characters'}), 400
        fields[field] = value

    try:
        video = db.session.get(Video, video_id)
        if not video:
            return jsonify({'ok': False, 'error': 'Video not found'}), 404
        if video.file_name != fields['file_name'] and video.lesson_code:
            playback_url = f"https://mx-app-mm.onrender.com/packages/advanced/{fields['file_name']}"
            MyWorkList.query.filter_by(item_code=video.lesson_code).update(
                {'item_detail': playback_url}, synchronize_session='fetch'
            )
        video.file_name = fields['file_name']
        video.display_name = fields['display_name']
        video.broad_area = fields['broad_area'] or None
        video.details = fields['details'] or None
        video.last_updated = db.func.now()
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        logger.exception('Failed to update video %s', video_id)
        return jsonify({'ok': False, 'error': 'Unable to save the video. Please try again.'}), 500
    return jsonify({'ok': True})


@lms_bp.route('/videos/delete', methods=['POST'])
@login_required
def videos_delete():
    """Delete an unreferenced catalogue record, never the hosted video file."""
    if current_user.user_role not in ('admin', 'admin_new'):
        return jsonify({'ok': False, 'error': 'Forbidden'}), 403
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({'ok': False, 'error': 'A JSON object is required'}), 400
    video_id = data.get('id')
    if type(video_id) is not int or video_id <= 0:
        return jsonify({'ok': False, 'error': 'A positive integer id is required'}), 400

    try:
        video = db.session.get(Video, video_id)
        if not video:
            return jsonify({'ok': False, 'error': 'Video not found'}), 404
        unit_count = 0
        assignment_count = 0
        if video.lesson_code:
            unit_count = sum(
                video.lesson_code in {code.strip() for code in (content or '').split('|')}
                for (content,) in AUnit.query.with_entities(AUnit.au_content).all()
            )
            assignment_count = MyWorkList.query.filter_by(item_code=video.lesson_code).count()
        if unit_count or assignment_count:
            return jsonify({
                'ok': False,
                'error': (
                    f'Cannot delete this video: it is referenced by {unit_count} unit(s) '
                    f'and {assignment_count} student work-list entry/entries. '
                    'Remove those references before deleting.'
                ),
            }), 409
        db.session.delete(video)
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        logger.exception('Failed to delete video %s', video_id)
        return jsonify({'ok': False, 'error': 'Unable to delete the video. Please try again.'}), 500
    return jsonify({'ok': True})


# ==================== INTERACTIONS ==================== #

@lms_bp.route('/interactions/list')
@login_required
def interactions_list():
    if current_user.user_role not in ('admin', 'admin_new'):
        return "Forbidden", 403
    interactions = Interaction.query.order_by(Interaction.broad_area, Interaction.display_name).all()
    from collections import defaultdict
    grouped = defaultdict(list)
    for item in interactions:
        grouped[item.broad_area or 'Uncategorised'].append(item)
    areas = sorted(grouped.keys(), key=lambda k: (k == 'Uncategorised', k))
    broad_areas = sorted(set(i.broad_area for i in interactions if i.broad_area))
    return render_template("interaction_list.html", grouped=grouped, areas=areas, broad_areas=broad_areas)


@lms_bp.route('/interactions/create', methods=['POST'])
@login_required
def interactions_create():
    if current_user.user_role not in ('admin', 'admin_new'):
        return jsonify({'ok': False, 'error': 'Forbidden'}), 403
    data         = request.get_json(force=True)
    file_name    = (data.get('file_name') or '').strip()
    display_name = (data.get('display_name') or '').strip()
    broad_area   = (data.get('broad_area') or '').strip()
    if not file_name or not display_name:
        return jsonify({'ok': False, 'error': 'file_name and display_name are required'}), 400
    interaction = Interaction(
        file_name=file_name,
        display_name=display_name,
        broad_area=broad_area or None
    )
    db.session.add(interaction)
    db.session.flush()  # assigns interaction.id from SERIAL before commit
    interaction.lesson_code = f'I-{interaction.id:04d}'
    db.session.commit()
    return jsonify({'ok': True, 'id': interaction.id, 'lesson_code': interaction.lesson_code})


@lms_bp.route('/interactions/update-details', methods=['POST'])
@login_required
def interactions_update_details():
    if current_user.user_role not in ('admin', 'admin_new'):
        return jsonify({'ok': False, 'error': 'Forbidden'}), 403
    data           = request.get_json(force=True)
    interaction_id = data.get('id')
    details        = (data.get('details') or '').strip()
    if not interaction_id:
        return jsonify({'ok': False, 'error': 'id is required'}), 400
    interaction = Interaction.query.get(interaction_id)
    if not interaction:
        return jsonify({'ok': False, 'error': 'Interaction not found'}), 404
    interaction.details = details or None
    db.session.commit()
    return jsonify({'ok': True})


# ==================== ASSIGNMENT UNITS ==================== #

@lms_bp.route('/units/options', methods=['GET'])
@login_required
def units_options():
    if current_user.user_role not in ('admin', 'admin_new'):
        return jsonify({'ok': False}), 403
    areas  = sorted(set(r.au_area  for r in AUnit.query.with_entities(AUnit.au_area).distinct()  if r.au_area))
    topics = sorted(set(r.au_topic for r in AUnit.query.with_entities(AUnit.au_topic).distinct() if r.au_topic))
    levels = sorted(set(r.au_level for r in AUnit.query.with_entities(AUnit.au_level).distinct() if r.au_level))
    return jsonify({'ok': True, 'areas': areas, 'topics': topics, 'levels': levels})


@lms_bp.route('/units/create', methods=['POST'])
@login_required
def units_create():
    if current_user.user_role not in ('admin', 'admin_new'):
        return jsonify({'ok': False, 'error': 'Forbidden'}), 403
    data = request.get_json(force=True)
    au_name  = (data.get('au_name') or '').strip()
    au_area  = (data.get('au_area') or '').strip()
    au_topic = (data.get('au_topic') or '').strip()
    au_level = (data.get('au_level') or '').strip()[:2]
    if not au_name:
        return jsonify({'ok': False, 'error': 'au_name is required'}), 400
    unit = AUnit(
        au_name=au_name,
        au_area=au_area or None,
        au_topic=au_topic or None,
        au_level=au_level or None,
        au_content=None,
    )
    db.session.add(unit)
    db.session.commit()

    # Auto-park the new unit for every active, assignable student
    active_students = UserTable.query.filter(
        UserTable.user_role == 'student_new',
        UserTable.can_assign_work == True,
    ).all()
    for s in active_students:
        db.session.add(ParkedUnit(student_id=s.id, unit_id=unit.au_id))
    if active_students:
        db.session.commit()

    return jsonify({'ok': True, 'au_id': unit.au_id})


@lms_bp.route('/units/by-area', methods=['GET'])
@login_required
def units_by_area():
    if current_user.user_role not in ('admin', 'admin_new'):
        return jsonify({'ok': False}), 403
    area = request.args.get('area', '').strip()
    q = AUnit.query.filter_by(au_area=area).order_by(AUnit.au_name).all() if area else []
    units = [{'au_id': u.au_id, 'au_name': u.au_name, 'au_content': u.au_content or ''} for u in q]
    return jsonify({'ok': True, 'units': units})


@lms_bp.route('/units/add-videos', methods=['POST'])
@login_required
def units_add_videos():
    if current_user.user_role not in ('admin', 'admin_new'):
        return jsonify({'ok': False, 'error': 'Forbidden'}), 403
    data   = request.get_json(force=True)
    au_id  = data.get('au_id')
    codes  = [c.strip() for c in (data.get('codes') or []) if c.strip()]
    if not au_id or not codes:
        return jsonify({'ok': False, 'error': 'au_id and codes are required'}), 400
    unit = AUnit.query.get(au_id)
    if not unit:
        return jsonify({'ok': False, 'error': 'Unit not found'}), 404
    existing = [c for c in (unit.au_content or '').split('|') if c]
    existing_set = set(existing)
    new_codes = [c for c in codes if c not in existing_set]
    unit.au_content = '|'.join(existing + new_codes)
    db.session.commit()
    return jsonify({'ok': True, 'au_content': unit.au_content})


@lms_bp.route('/units/add-interactions', methods=['POST'])
@login_required
def units_add_interactions():
    if current_user.user_role not in ('admin', 'admin_new'):
        return jsonify({'ok': False, 'error': 'Forbidden'}), 403
    data   = request.get_json(force=True)
    au_id  = data.get('au_id')
    codes  = [c.strip() for c in (data.get('codes') or []) if c.strip()]
    if not au_id or not codes:
        return jsonify({'ok': False, 'error': 'au_id and codes are required'}), 400
    unit = AUnit.query.get(au_id)
    if not unit:
        return jsonify({'ok': False, 'error': 'Unit not found'}), 404
    existing = [c for c in (unit.au_content or '').split('|') if c]
    existing_set = set(existing)
    new_codes = [c for c in codes if c not in existing_set]
    unit.au_content = '|'.join(existing + new_codes)
    db.session.commit()
    return jsonify({'ok': True, 'au_content': unit.au_content})


@lms_bp.route('/units/list')
@login_required
def units_list():
    if current_user.user_role not in ('admin', 'admin_new'):
        return "Forbidden", 403
    units = AUnit.query.order_by(AUnit.au_area, AUnit.au_name).all()
    from collections import defaultdict
    grouped = defaultdict(list)
    for u in units:
        grouped[u.au_area or 'Uncategorised'].append(u)
    areas = sorted(grouped.keys(), key=lambda k: (k == 'Uncategorised', k))
    return render_template('units_list.html', grouped=grouped, areas=areas)


@lms_bp.route('/units/<int:au_id>/content', methods=['GET'])
@login_required
def units_content(au_id):
    if current_user.user_role not in ('admin', 'admin_new'):
        return jsonify({'ok': False}), 403
    unit = AUnit.query.get(au_id)
    if not unit:
        return jsonify({'ok': False, 'error': 'Not found'}), 404
    codes = [c for c in (unit.au_content or '').split('|') if c]
    # Build lookup maps
    video_map = {
        v.lesson_code: {'name': v.display_name, 'file_name': v.file_name}
        for v in Video.query.filter(Video.lesson_code.in_(codes)).all()
    }
    quiz_map = {}
    for q in Quiz.query.filter(Quiz.quiz_code.in_(codes)).all():
        parts = [p.strip() for p in (q.question_ids or '').split(',') if p.strip()]
        quiz_map[q.quiz_code] = {
            'title': q.title,
            'quiz_id': q.id,
            'first_question_id': int(parts[0]) if parts else None,
        }
    interaction_map = {
        i.lesson_code: {'name': i.display_name, 'file_name': i.file_name}
        for i in Interaction.query.filter(Interaction.lesson_code.in_(codes)).all()
    }
    gp_map = {g.code: g.title for g in GPExercise.query.filter(GPExercise.code.in_(codes)).all()}
    items = []
    for code in codes:
        if code.startswith('GP-'):
            items.append({
                'code': code, 'name': gp_map.get(code, code),
                'found': code in gp_map, 'type': 'gp',
            })
        elif code.startswith('V-'):
            info  = video_map.get(code)
            found = info is not None
            items.append({
                'code': code, 'name': info['name'] if info else code,
                'found': found, 'type': 'video',
                'file_name': info['file_name'] if info else None,
            })
        elif code.startswith('Q-'):
            info  = quiz_map.get(code)
            found = info is not None
            items.append({
                'code': code, 'name': info['title'] if info else code,
                'found': found, 'type': 'quiz',
                'quiz_id': info['quiz_id'] if info else None,
                'first_question_id': info['first_question_id'] if info else None,
            })
        elif code.startswith('I-'):
            info  = interaction_map.get(code)
            found = info is not None
            items.append({
                'code': code, 'name': info['name'] if info else code,
                'found': found, 'type': 'interaction',
                'file_name': info['file_name'] if info else None,
            })
        else:
            items.append({'code': code, 'name': code, 'found': False, 'type': 'unknown'})
    return jsonify({'ok': True, 'au_name': unit.au_name, 'items': items})


@lms_bp.route('/units/<int:au_id>/save-content', methods=['POST'])
@login_required
def units_save_content(au_id):
    if current_user.user_role not in ('admin', 'admin_new'):
        return jsonify({'ok': False, 'error': 'Forbidden'}), 403
    unit = AUnit.query.get(au_id)
    if not unit:
        return jsonify({'ok': False, 'error': 'Not found'}), 404
    data  = request.get_json(force=True)
    codes = [c.strip() for c in (data.get('codes') or []) if c.strip()]
    unit.au_content = '|'.join(codes)
    db.session.commit()
    return jsonify({'ok': True, 'au_content': unit.au_content})


@lms_bp.route('/units/<int:au_id>/move-items', methods=['POST'])
@login_required
def units_move_items(au_id):
    """Move items to the end of another unit; codes already there are skipped but still leave the source.

    `source_codes` (optional) is the source unit's current, possibly unsaved, order and is saved too.
    """
    if current_user.user_role not in ('admin', 'admin_new'):
        return jsonify({'ok': False, 'error': 'Forbidden'}), 403
    unit = AUnit.query.get(au_id)
    if not unit:
        return jsonify({'ok': False, 'error': 'Not found'}), 404
    data = request.get_json(force=True) or {}
    try:
        target_id = int(data.get('target_au_id'))
    except (TypeError, ValueError):
        return jsonify({'ok': False, 'error': 'target_au_id is required'}), 400
    if target_id == au_id:
        return jsonify({'ok': False, 'error': 'Target unit must be different'}), 400
    target = AUnit.query.get(target_id)
    if not target:
        return jsonify({'ok': False, 'error': 'Target unit not found'}), 404

    codes = list(dict.fromkeys(c.strip() for c in (data.get('codes') or []) if c and c.strip()))
    if not codes:
        return jsonify({'ok': False, 'error': 'codes are required'}), 400
    if 'source_codes' in data:
        source = [c.strip() for c in (data.get('source_codes') or []) if c and c.strip()]
    else:
        source = [c for c in (unit.au_content or '').split('|') if c]
    missing = [c for c in codes if c not in source]
    if missing:
        return jsonify({'ok': False, 'error': f'Not in this unit: {", ".join(missing)}'}), 400

    move_set = set(codes)
    existing = [c for c in (target.au_content or '').split('|') if c]
    existing_set = set(existing)
    added = [c for c in codes if c not in existing_set]
    try:
        unit.au_content = '|'.join(c for c in source if c not in move_set)
        target.au_content = '|'.join(existing + added)
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        logger.exception(e)
        return jsonify({'ok': False, 'error': str(e)}), 500
    logger.info('Unit items moved: %s -> %s codes=%s by admin=%s',
                au_id, target_id, codes, current_user.username)
    return jsonify({
        'ok': True,
        'au_content': unit.au_content,
        'moved': added,
        'skipped': [c for c in codes if c in existing_set],
    })


@lms_bp.route('/units/<int:au_id>/update', methods=['POST'])
@login_required
def units_update(au_id):
    if current_user.user_role not in ('admin', 'admin_new'):
        return jsonify({'ok': False, 'error': 'Forbidden'}), 403
    unit = AUnit.query.get(au_id)
    if not unit:
        return jsonify({'ok': False, 'error': 'Not found'}), 404
    data     = request.get_json(force=True)
    new_name = (data.get('au_name') or '').strip()
    new_area = (data.get('au_area') or '').strip()
    new_topic = (data.get('au_topic') or '').strip()
    new_level = (data.get('au_level') or '').strip()[:2]
    if not new_name:
        return jsonify({'ok': False, 'error': 'Unit name is required'}), 400
    try:
        if new_name != unit.au_name:
            # Keep MyWorkList in sync — au_name is a plain string, not a FK
            MyWorkList.query.filter_by(au_name=unit.au_name).update({'au_name': new_name})
        unit.au_name  = new_name
        unit.au_area  = new_area or None
        unit.au_topic = new_topic or None
        unit.au_level = new_level or None
        db.session.commit()
        logger.info('Unit updated: au_id=%s name=%r area=%r by admin=%s',
                    au_id, new_name, new_area, current_user.username)
        return jsonify({'ok': True, 'au_id': unit.au_id})
    except Exception as e:
        db.session.rollback()
        logger.exception(e)
        return jsonify({'ok': False, 'error': str(e)}), 500


# ==================== UNIT ASSIGNMENT ==================== #

@lms_bp.route('/unit/assign')
@login_required
def unit_assign_page():
    if current_user.user_role not in ('admin', 'admin_new'):
        return redirect(url_for('lms.admin_home_new'))
    return render_template('unit_assign.html')


@lms_bp.route('/unit/api/users', methods=['GET'])
@login_required
def unit_assign_users():
    """Students eligible for unit assignment (role = student_new)."""
    if current_user.user_role not in ('admin', 'admin_new'):
        return jsonify({'ok': False, 'error': 'Forbidden'}), 403
    users = (UserTable.query
             .filter_by(user_role='student_new')
             .order_by(UserTable.full_name)
             .all())
    return jsonify({'ok': True, 'users': [
        {'id': u.id, 'full_name': u.full_name or u.username, 'username': u.username}
        for u in users
    ]})


@lms_bp.route('/unit/api/units', methods=['GET'])
@login_required
def unit_assign_list():
    """All assignment units for the assignment picker."""
    if current_user.user_role not in ('admin', 'admin_new'):
        return jsonify({'ok': False, 'error': 'Forbidden'}), 403
    units = AUnit.query.order_by(AUnit.au_area, AUnit.au_name).all()
    return jsonify({'ok': True, 'units': [
        {
            'au_id':      u.au_id,
            'au_name':    u.au_name,
            'au_area':    u.au_area  or '—',
            'au_topic':   u.au_topic or '',
            'au_level':   u.au_level or '',
            'item_count': len([c for c in (u.au_content or '').split('|') if c]),
        }
        for u in units
    ]})


# ── Shared helper ────────────────────────────────────────────────────────────

def _assign_unit_to_student(student, unit):
    """Insert my_work_list rows for every item in `unit` that the student doesn't already have.

    Skips any item code already present (any status).
    Does NOT commit — caller is responsible for db.session.commit().
    Returns count of new rows added.
    """
    codes = [c.strip() for c in (unit.au_content or '').split('|') if c.strip()]
    if not codes:
        return 0

    video_codes       = {c for c in codes if c.startswith('V-')}
    interaction_codes = {c for c in codes if c.startswith('I-')}

    video_detail = {}
    if video_codes:
        for v in Video.query.filter(Video.lesson_code.in_(video_codes)).all():
            video_detail[v.lesson_code] = f'https://mx-app-mm.onrender.com/packages/advanced/{v.file_name}'

    interaction_detail = {}
    if interaction_codes:
        for i in Interaction.query.filter(Interaction.lesson_code.in_(interaction_codes)).all():
            interaction_detail[i.lesson_code] = f'/static/interactions/{i.file_name}'

    created = 0
    for code in codes:
        exists = MyWorkList.query.filter_by(
            user=student.username, au_name=unit.au_name, item_code=code
        ).first()
        if exists:
            continue

        if code.startswith('V-'):
            detail = video_detail.get(code)
        elif code.startswith('I-'):
            detail = interaction_detail.get(code)
        else:
            detail = None

        db.session.add(MyWorkList(
            user=student.username,
            au_name=unit.au_name,
            item_code=code,
            item_detail=detail,
            views=0,
            status='future',
            user_id=student.id,
        ))
        created += 1
    return created


@lms_bp.route('/unit/api/assign', methods=['POST'])
@login_required
def unit_assign_submit():
    """Batch-assign selected units to selected students.

    Creates one my_work_list row per item code per student.
    Silently skips rows where (user, au_name, item_code) already exists.
    """
    import json as _json
    if current_user.user_role not in ('admin', 'admin_new'):
        return jsonify({'ok': False, 'error': 'Forbidden'}), 403

    data     = request.get_json(force=True)
    user_ids = data.get('user_ids', [])
    au_ids   = data.get('au_ids',   [])

    if not user_ids or not au_ids:
        return jsonify({'ok': False, 'error': 'user_ids and au_ids are required'}), 400

    # Pre-fetch records
    users = {u.id: u for u in UserTable.query.filter(UserTable.id.in_(user_ids)).all()}
    units = {u.au_id: u for u in AUnit.query.filter(AUnit.au_id.in_(au_ids)).all()}

    # Collect all item codes across selected units
    all_codes = set()
    for unit in units.values():
        for c in (unit.au_content or '').split('|'):
            if c.strip():
                all_codes.add(c.strip())

    quiz_codes        = {c for c in all_codes if c.startswith('Q-')}
    video_codes       = {c for c in all_codes if c.startswith('V-')}
    interaction_codes = {c for c in all_codes if c.startswith('I-')}

    # item_detail stores the URL for videos and interactions.
    # Quizzes are served via Quiz.questions_json at execution time — no copy needed.
    video_detail = {}
    for v in Video.query.filter(Video.lesson_code.in_(video_codes)).all():
        video_detail[v.lesson_code] = f'https://mx-app-mm.onrender.com/packages/advanced/{v.file_name}'

    interaction_detail = {}
    for i in Interaction.query.filter(Interaction.lesson_code.in_(interaction_codes)).all():
        interaction_detail[i.lesson_code] = f'/static/interactions/{i.file_name}'

    created = 0
    skipped = 0

    try:
        for user_id in user_ids:
            user = users.get(user_id)
            if not user:
                continue
            username = user.username

            for au_id in au_ids:
                unit = units.get(au_id)
                if not unit:
                    continue
                codes = [c.strip() for c in (unit.au_content or '').split('|') if c.strip()]

                for code in codes:
                    exists = MyWorkList.query.filter_by(
                        user=username, au_name=unit.au_name, item_code=code
                    ).first()
                    if exists:
                        skipped += 1
                        continue

                    if code.startswith('V-'):
                        detail = video_detail.get(code)
                    elif code.startswith('I-'):
                        detail = interaction_detail.get(code)
                    else:
                        detail = None

                    db.session.add(MyWorkList(
                        user=username,
                        au_name=unit.au_name,
                        item_code=code,
                        item_detail=detail,
                        views=0,
                        status='future',
                        user_id=user_id,
                    ))
                    created += 1

        db.session.commit()
        msg = f'Assigned {created} item(s).'
        if skipped:
            msg += f' Skipped {skipped} already-assigned item(s).'
        logger.info('Unit assignment: created=%s skipped=%s by admin=%s', created, skipped, current_user.username)
        return jsonify({'ok': True, 'created': created, 'skipped': skipped, 'message': msg})

    except Exception as e:
        db.session.rollback()
        logger.exception(e)
        return jsonify({'ok': False, 'error': str(e)}), 500


# ==================== FINE TUNE (NEW SYSTEM) ==================== #

@lms_bp.route('/unit/assign-finetune', methods=['GET'])
@login_required
def unit_finetune_page():
    if current_user.user_role not in ('admin', 'admin_new'):
        return "Forbidden", 403
    students = (UserTable.query
                .filter(UserTable.user_role == 'student_new',
                        UserTable.can_assign_work == True)
                .order_by(UserTable.full_name)
                .all())
    return render_template('unit_finetune.html', students=students)


@lms_bp.route('/unit/api/finetune-work', methods=['GET'])
@login_required
def unit_finetune_work():
    if current_user.user_role not in ('admin', 'admin_new'):
        return jsonify({'ok': False, 'error': 'Forbidden'}), 403

    student_id = request.args.get('student_id', type=int)
    if not student_id:
        return jsonify({'ok': False, 'error': 'student_id required'}), 400

    student = UserTable.query.get(student_id)
    if not student:
        return jsonify({'ok': False, 'error': 'Student not found'}), 404

    # ── Parked units for this student ──────────────────────────────────────
    parked_rows = ParkedUnit.query.filter_by(student_id=student_id).all()
    parked_unit_ids = {pr.unit_id for pr in parked_rows}
    parked_id_to_row = {pr.unit_id: pr for pr in parked_rows}

    parked_au_names = set()
    parked_unit_meta = {}  # unit_id -> AUnit object
    if parked_unit_ids:
        for u in AUnit.query.filter(AUnit.au_id.in_(parked_unit_ids)).all():
            parked_au_names.add(u.au_name)
            parked_unit_meta[u.au_id] = u

    # ── my_work_list rows ─────────────────────────────────────────────────
    all_rows = MyWorkList.query.filter_by(user=student.username).all()

    from collections import defaultdict
    rows_by_unit = defaultdict(list)
    for row in all_rows:
        rows_by_unit[row.au_name].append(row)

    # ── Name lookups (only for active units) ─────────────────────────────
    active_rows = [r for r in all_rows if r.au_name not in parked_au_names]
    q_codes = {r.item_code for r in active_rows if r.item_code.startswith('Q-')}
    v_codes = {r.item_code for r in active_rows if r.item_code.startswith('V-')}

    quiz_info = {}
    if q_codes:
        for q in Quiz.query.filter(Quiz.quiz_code.in_(q_codes)).all():
            quiz_info[q.quiz_code] = {'title': q.title, 'quiz_id': q.id}

    video_info = {}
    if v_codes:
        for v in Video.query.filter(Video.lesson_code.in_(v_codes)).all():
            video_info[v.lesson_code] = v.display_name

    gp_rows_info = {}
    gp_codes_active = {r.item_code for r in active_rows if r.item_code.startswith('GP-')}
    if gp_codes_active:
        from gp.attempts import current_attempt, progress_label, result_label
        from models import GPVersion
        for exercise in GPExercise.query.filter(GPExercise.code.in_(gp_codes_active)).all():
            attempt = current_attempt(student.id, exercise.id)
            version_id = attempt.version_id if attempt else exercise.published_version_id
            version = db.session.get(GPVersion, version_id) if version_id else None
            total = len(version.document['questions']) if version else 0
            gp_rows_info[exercise.code] = {
                'title': exercise.title,
                'link': f'/gp/{exercise.code}/preview?version={version.version}' if version else None,
                'detail_link': f'/gp/admin/attempts?student={student.id}&gp={exercise.code}',
                'score': result_label(attempt, version.document) if attempt else None,
                'progress': progress_label(attempt, total),
                'can_reset': attempt is not None,
            }

    # ── Active units (not parked) ─────────────────────────────────────────
    active_au_names = [name for name in rows_by_unit if name not in parked_au_names]
    unit_rows_for_active = (AUnit.query
                            .filter(AUnit.au_name.in_(active_au_names))
                            .order_by(AUnit.au_id)
                            .all()) if active_au_names else []
    ordered_active_names = [u.au_name for u in unit_rows_for_active]
    for name in active_au_names:
        if name not in ordered_active_names:
            ordered_active_names.append(name)

    au_name_to_id = {u.au_name: u.au_id for u in unit_rows_for_active}
    au_content_order = {}
    for unit in unit_rows_for_active:
        codes = [c.strip() for c in (unit.au_content or '').split('|') if c.strip()]
        au_content_order[unit.au_name] = {code: i for i, code in enumerate(codes)}

    all_units = AUnit.query.order_by(AUnit.au_id).all()
    units_by_name = {unit.au_name: unit for unit in all_units}
    content_codes_by_unit_id = {
        unit.au_id: {code.strip() for code in (unit.au_content or '').split('|') if code.strip()}
        for unit in all_units
    }
    units_by_content_code = {}
    for unit in all_units:
        for code in content_codes_by_unit_id[unit.au_id]:
            units_by_content_code.setdefault(code, []).append(unit)

    repair_items = []
    for row in all_rows:
        stored_unit = units_by_name.get(row.au_name)
        if stored_unit is None:
            reason = 'unit_not_found'
        elif row.item_code not in content_codes_by_unit_id[stored_unit.au_id]:
            reason = 'item_not_in_unit'
        else:
            continue
        repair_items.append({
            'row_id': row.id,
            'item_code': row.item_code,
            'stored_unit_name': row.au_name,
            'reason': reason,
            'candidates': [
                {'au_id': unit.au_id, 'au_name': unit.au_name}
                for unit in units_by_content_code.get(row.item_code, [])
            ],
        })

    units = []
    for au_name in ordered_active_names:
        rows = rows_by_unit.get(au_name, [])
        if not rows:
            continue
        order = au_content_order.get(au_name, {})
        rows.sort(key=lambda r: order.get(r.item_code, 9999))

        items = []
        for row in rows:
            if row.item_code.startswith('Q-'):
                info = quiz_info.get(row.item_code, {})
                items.append({
                    'id': row.id,
                    'item_code': row.item_code,
                    'type': 'quiz',
                    'display_name': info.get('title', row.item_code),
                    'link': f"/quiz/{info['quiz_id']}/preview" if info.get('quiz_id') else None,
                    'status': row.status or 'assigned',
                    'score': row.score,
                    'incorrect': row.incorrect,
                    'views': row.views or 0,
                    'questions_answered': row.questions_answered or 0,
                })
            elif row.item_code.startswith('V-'):
                items.append({
                    'id': row.id,
                    'item_code': row.item_code,
                    'type': 'video',
                    'display_name': video_info.get(row.item_code, row.item_code),
                    'link': row.item_detail,
                    'status': row.status or 'assigned',
                    'score': None,
                    'incorrect': None,
                    'views': row.views or 0,
                    'questions_answered': 0,
                })
            elif row.item_code.startswith('GP-'):
                info = gp_rows_info.get(row.item_code, {})
                items.append({
                    'id': row.id,
                    'item_code': row.item_code,
                    'type': 'gp',
                    'display_name': info.get('title', row.item_code),
                    'link': info.get('link'),
                    'detail_link': info.get('detail_link'),
                    'status': row.status or 'assigned',
                    'score': info.get('score'),
                    'progress': info.get('progress'),
                    'can_reset': info.get('can_reset', False),
                    'incorrect': None,
                    'views': row.views or 0,
                    'questions_answered': 0,
                })
            else:
                items.append({
                    'id': row.id,
                    'item_code': row.item_code,
                    'type': 'other',
                    'display_name': row.item_code,
                    'link': None,
                    'status': row.status or 'assigned',
                    'score': None,
                    'incorrect': None,
                    'views': row.views or 0,
                    'questions_answered': 0,
                })
        units.append({
            'au_name': au_name,
            'au_id': au_name_to_id.get(au_name),
            'items': items
        })

    # ── Build parked_units response ───────────────────────────────────────
    parked_units_result = []
    completed_quiz_codes = {row.item_code for row in all_rows
                            if row.item_code.startswith('Q-') and row.status == 'done'}
    for pr in sorted(parked_rows, key=lambda x: x.parked_at or datetime.min):
        meta = parked_unit_meta.get(pr.unit_id)
        au_name = meta.au_name if meta else f'Unit {pr.unit_id}'
        unit_wl_rows = rows_by_unit.get(au_name, [])
        quiz_wl = [r for r in unit_wl_rows if r.item_code.startswith('Q-')]
        done_count   = sum(1 for r in quiz_wl if r.status == 'done')
        future_count = sum(1 for r in quiz_wl if r.status == 'future')
        quiz_codes = {code for code in content_codes_by_unit_id.get(pr.unit_id, set())
                      if code.startswith('Q-')}
        parked_units_result.append({
            'unit_id':      pr.unit_id,
            'au_name':      au_name,
            'parked_at':    pr.parked_at.strftime('%Y-%m-%d') if pr.parked_at else None,
            'done_count':   done_count,
            'future_count': future_count,
            'quiz_done_count': len(quiz_codes & completed_quiz_codes),
            'quiz_total_count': len(quiz_codes),
            'is_hidden':    pr.is_hidden,
        })

    return jsonify({
        'ok': True,
        'units': units,
        'parked_units': parked_units_result,
        'repair_items': repair_items,
    })


@lms_bp.route('/unit/api/repair-unit-membership', methods=['POST'])
@login_required
def unit_repair_membership():
    """Relink mismatched student work rows to explicitly selected current units."""
    if current_user.user_role not in ('admin', 'admin_new'):
        return jsonify({'ok': False, 'error': 'Forbidden'}), 403

    data = request.get_json(silent=True) or {}
    student_id = data.get('student_id')
    repairs = data.get('repairs')
    if not student_id or not isinstance(repairs, list) or not repairs:
        return jsonify({'ok': False, 'error': 'student_id and one or more repairs are required'}), 400

    student = UserTable.query.get(student_id)
    if not student:
        return jsonify({'ok': False, 'error': 'Student not found'}), 404

    row_ids = []
    target_unit_ids = []
    for repair in repairs:
        if not isinstance(repair, dict):
            return jsonify({'ok': False, 'error': 'Invalid repair selection'}), 400
        row_id = repair.get('row_id')
        target_au_id = repair.get('target_au_id')
        if not isinstance(row_id, int) or not isinstance(target_au_id, int):
            return jsonify({'ok': False, 'error': 'Invalid repair selection'}), 400
        row_ids.append(row_id)
        target_unit_ids.append(target_au_id)
    if len(row_ids) != len(set(row_ids)):
        return jsonify({'ok': False, 'error': 'Each assignment can be repaired only once'}), 400

    rows_by_id = {
        row.id: row
        for row in MyWorkList.query.filter(
            MyWorkList.user == student.username,
            MyWorkList.id.in_(row_ids),
        ).all()
    }
    if len(rows_by_id) != len(row_ids):
        return jsonify({'ok': False, 'error': 'A selected assignment no longer belongs to this student'}), 409

    all_units = AUnit.query.order_by(AUnit.au_id).all()
    units_by_id = {unit.au_id: unit for unit in all_units}
    units_by_name = {unit.au_name: unit for unit in all_units}
    content_codes_by_unit_id = {
        unit.au_id: {code.strip() for code in (unit.au_content or '').split('|') if code.strip()}
        for unit in all_units
    }

    relinked = []
    for repair in repairs:
        row = rows_by_id[repair['row_id']]
        target = units_by_id.get(repair['target_au_id'])
        stored_unit = units_by_name.get(row.au_name)
        mismatched = (
            stored_unit is None
            or row.item_code not in content_codes_by_unit_id[stored_unit.au_id]
        )
        if not mismatched:
            return jsonify({'ok': False, 'error': 'An assignment is no longer eligible for repair'}), 409
        if target is None or row.item_code not in content_codes_by_unit_id[target.au_id]:
            return jsonify({'ok': False, 'error': 'A selected target unit no longer contains this item'}), 409
        row.au_name = target.au_name
        relinked.append({'row_id': row.id, 'au_name': target.au_name})

    try:
        db.session.commit()
        logger.info(
            'Fine Tune unit repair: student=%s rows=%s admin=%s',
            student.username, [item['row_id'] for item in relinked], current_user.username,
        )
        return jsonify({'ok': True, 'relinked': relinked})
    except Exception as e:
        db.session.rollback()
        logger.exception(e)
        return jsonify({'ok': False, 'error': str(e)}), 500


@lms_bp.route('/unit/api/sync-unit', methods=['POST'])
@login_required
def unit_sync():
    """Legacy Sync endpoint retained to prevent an unsafe immediate write."""
    if current_user.user_role not in ('admin', 'admin_new'):
        return jsonify({'ok': False, 'error': 'Forbidden'}), 403

    return jsonify({
        'ok': False,
        'error': 'Sync now requires preview and confirmation.',
    }), 409


def _sync_item_details(codes):
    """Return assignment URLs and display metadata for the supplied item codes."""
    code_set = set(codes)
    video_codes = {code for code in code_set if code.startswith('V-')}
    interaction_codes = {code for code in code_set if code.startswith('I-')}
    quiz_codes = {code for code in code_set if code.startswith('Q-')}
    gp_codes = {code for code in code_set if code.startswith('GP-')}

    details = {code: None for code in code_set}
    metadata = {
        code: {
            'type': 'quiz' if code.startswith('Q-') else
                    'video' if code.startswith('V-') else
                    'interaction' if code.startswith('I-') else
                    'gp' if code.startswith('GP-') else 'other',
            'display_name': code,
        }
        for code in code_set
    }

    if video_codes:
        for video in Video.query.filter(Video.lesson_code.in_(video_codes)).all():
            details[video.lesson_code] = f'https://mx-app-mm.onrender.com/packages/advanced/{video.file_name}'
            metadata[video.lesson_code]['display_name'] = video.display_name

    if interaction_codes:
        for interaction in Interaction.query.filter(Interaction.lesson_code.in_(interaction_codes)).all():
            details[interaction.lesson_code] = f'/static/interactions/{interaction.file_name}'
            metadata[interaction.lesson_code]['display_name'] = interaction.display_name

    if quiz_codes:
        for quiz in Quiz.query.filter(Quiz.quiz_code.in_(quiz_codes)).all():
            metadata[quiz.quiz_code]['display_name'] = quiz.title

    if gp_codes:
        for exercise in GPExercise.query.filter(GPExercise.code.in_(gp_codes)).all():
            details[exercise.code] = f'/gp/execute?gp={exercise.code}'
            metadata[exercise.code]['display_name'] = exercise.title

    return details, metadata


def _sync_row_summary(row):
    """Serialize the assignment details needed for a Fine Tune sync review."""
    return {
        'id': row.id,
        'au_name': row.au_name,
        'status': row.status,
        'score': row.score,
        'views': row.views or 0,
        'questions_answered': row.questions_answered or 0,
    }


def _sync_preview_for_student(student, unit):
    """Classify one student's current work against one target assignment unit."""
    target_codes = []
    seen_codes = set()
    for code in (unit.au_content or '').split('|'):
        code = code.strip()
        if code and code not in seen_codes:
            target_codes.append(code)
            seen_codes.add(code)

    work_rows = MyWorkList.query.filter_by(user=student.username).all()
    rows_by_code = {}
    for row in work_rows:
        rows_by_code.setdefault(row.item_code, []).append(row)

    _, metadata = _sync_item_details(target_codes)
    items = []
    for code in target_codes:
        matching_rows = rows_by_code.get(code, [])
        target_rows = [row for row in matching_rows if row.au_name == unit.au_name]
        source_rows = [row for row in matching_rows if row.au_name != unit.au_name]
        item = {
            'item_code': code,
            **metadata[code],
            'source_rows': [_sync_row_summary(row) for row in source_rows],
        }
        if target_rows:
            item['action'] = 'already_in_target'
        elif not source_rows:
            item['action'] = 'create'
        elif len(source_rows) == 1:
            item['action'] = 'move'
            item['selected_row_id'] = source_rows[0].id
        else:
            item['action'] = 'choose_source'
        items.append(item)

    return items


@lms_bp.route('/unit/api/sync-unit-preview', methods=['POST'])
@login_required
def unit_sync_preview():
    """Preview a safe, single-student reconciliation of one assignment unit."""
    if current_user.user_role not in ('admin', 'admin_new'):
        return jsonify({'ok': False, 'error': 'Forbidden'}), 403

    data = request.get_json(silent=True) or {}
    student_id = data.get('student_id')
    au_id = data.get('au_id')

    if not student_id or not au_id:
        return jsonify({'ok': False, 'error': 'student_id and au_id required'}), 400

    student = UserTable.query.get(student_id)
    if not student:
        return jsonify({'ok': False, 'error': 'Student not found'}), 404

    unit = AUnit.query.get(au_id)
    if not unit:
        return jsonify({'ok': False, 'error': 'Unit not found in database'}), 404

    items = _sync_preview_for_student(student, unit)
    summary = {
        'already_in_target': sum(item['action'] == 'already_in_target' for item in items),
        'move': sum(item['action'] == 'move' for item in items),
        'create': sum(item['action'] == 'create' for item in items),
        'choose_source': sum(item['action'] == 'choose_source' for item in items),
    }
    return jsonify({
        'ok': True,
        'student_id': student.id,
        'au_id': unit.au_id,
        'au_name': unit.au_name,
        'items': items,
        'summary': summary,
    })


@lms_bp.route('/unit/api/sync-unit-commit', methods=['POST'])
@login_required
def unit_sync_commit():
    """Apply confirmed moves and new work rows for one student and one unit."""
    if current_user.user_role not in ('admin', 'admin_new'):
        return jsonify({'ok': False, 'error': 'Forbidden'}), 403

    data = request.get_json(silent=True) or {}
    student_id = data.get('student_id')
    au_id = data.get('au_id')
    requested_move_ids = data.get('move_row_ids') or []
    requested_create_codes = data.get('create_codes') or []
    activate_parked = data.get('activate_parked', False)

    if not student_id or not au_id:
        return jsonify({'ok': False, 'error': 'student_id and au_id required'}), 400
    if not isinstance(requested_move_ids, list) or not isinstance(requested_create_codes, list):
        return jsonify({'ok': False, 'error': 'Invalid sync selection'}), 400
    if not isinstance(activate_parked, bool):
        return jsonify({'ok': False, 'error': 'Invalid activation selection'}), 400

    student = UserTable.query.get(student_id)
    if not student:
        return jsonify({'ok': False, 'error': 'Student not found'}), 404

    unit = AUnit.query.get(au_id)
    if not unit:
        return jsonify({'ok': False, 'error': 'Unit not found in database'}), 404

    park_row = None
    if activate_parked:
        park_row = ParkedUnit.query.filter_by(student_id=student.id, unit_id=unit.au_id).first()
        if not park_row:
            return jsonify({'ok': False, 'error': 'Unit is no longer parked for this student.'}), 409

    preview_items = _sync_preview_for_student(student, unit)
    items_by_code = {item['item_code']: item for item in preview_items}
    requested_move_ids = {row_id for row_id in requested_move_ids if isinstance(row_id, int)}
    requested_create_codes = {code for code in requested_create_codes if isinstance(code, str)}

    row_by_id = {
        row.id: row
        for row in MyWorkList.query.filter_by(user=student.username).all()
    }
    move_rows = []
    moved_codes = set()
    for row_id in requested_move_ids:
        row = row_by_id.get(row_id)
        if not row:
            return jsonify({'ok': False, 'error': 'A selected assignment no longer belongs to this student.'}), 409
        item = items_by_code.get(row.item_code)
        if not item or item['action'] == 'already_in_target' or row.au_name == unit.au_name:
            return jsonify({'ok': False, 'error': 'A selected assignment is no longer eligible to move.'}), 409
        if row.item_code in moved_codes:
            return jsonify({'ok': False, 'error': 'Select only one source assignment per item.'}), 400
        moved_codes.add(row.item_code)
        move_rows.append(row)

    valid_create_codes = {
        code for code, item in items_by_code.items()
        if item['action'] == 'create'
    }
    if not requested_create_codes.issubset(valid_create_codes):
        return jsonify({'ok': False, 'error': 'A selected new item is no longer eligible to add.'}), 409

    details, _ = _sync_item_details(requested_create_codes)
    try:
        for row in move_rows:
            row.au_name = unit.au_name

        for code in requested_create_codes:
            db.session.add(MyWorkList(
                user=student.username,
                au_name=unit.au_name,
                item_code=code,
                item_detail=details.get(code),
                views=0,
                status='future',
                user_id=student.id,
            ))
        if park_row:
            db.session.delete(park_row)
        db.session.commit()
        logger.info(
            'Safe sync unit: au_id=%s student=%s activated=%s moved_rows=%s created_codes=%s admin=%s',
            au_id, student.username, [row.id for row in move_rows],
            activate_parked, sorted(requested_create_codes), current_user.username,
        )
        return jsonify({
            'ok': True,
            'moved': len(move_rows),
            'created': len(requested_create_codes),
            'activated': activate_parked,
            'message': (
                f"{'Activated the unit; ' if activate_parked else ''}moved {len(move_rows)} item(s); "
                f'added {len(requested_create_codes)} new item(s) as Future.'
            ),
        })
    except Exception as e:
        db.session.rollback()
        logger.exception(e)
        return jsonify({'ok': False, 'error': str(e)}), 500


@lms_bp.route('/unit/api/finetune-status', methods=['POST'])
@login_required
def unit_finetune_status():
    if current_user.user_role not in ('admin', 'admin_new'):
        return jsonify({'ok': False, 'error': 'Forbidden'}), 403

    data = request.get_json(silent=True) or {}
    row_id = data.get('row_id')
    new_status = data.get('status', '').lower()

    if not row_id:
        return jsonify({'ok': False, 'error': 'row_id required'}), 400
    if new_status not in ('assigned', 'done', 'future', 'expired'):
        return jsonify({'ok': False, 'error': 'Invalid status'}), 400

    row = MyWorkList.query.get(row_id)
    if not row:
        return jsonify({'ok': False, 'error': 'Row not found'}), 404

    row.status = new_status
    row.last_updated = datetime.utcnow()
    db.session.commit()
    logger.info('Finetune status: row_id=%s status=%s by admin=%s', row_id, new_status, current_user.username)
    return jsonify({'ok': True})


@lms_bp.route('/unit/api/park', methods=['POST'])
@login_required
def unit_park():
    """Park an active unit for a student — collapses it on the fine-tune page.

    No my_work_list rows are touched. This is purely a display-state change.
    """
    if current_user.user_role not in ('admin', 'admin_new'):
        return jsonify({'ok': False, 'error': 'Forbidden'}), 403

    data       = request.get_json(silent=True) or {}
    student_id = data.get('student_id')
    unit_id    = data.get('unit_id')

    if not student_id or not unit_id:
        return jsonify({'ok': False, 'error': 'student_id and unit_id required'}), 400

    student = UserTable.query.get(student_id)
    if not student:
        return jsonify({'ok': False, 'error': 'Student not found'}), 404

    unit = AUnit.query.get(unit_id)
    if not unit:
        return jsonify({'ok': False, 'error': 'Unit not found'}), 404

    # Idempotent — ignore if already parked (unique constraint would fire)
    existing = ParkedUnit.query.filter_by(student_id=student_id, unit_id=unit_id).first()
    if existing:
        return jsonify({'ok': True, 'already_parked': True})

    db.session.add(ParkedUnit(student_id=student_id, unit_id=unit_id))
    db.session.commit()
    logger.info('Park unit: unit_id=%s student=%s by admin=%s', unit_id, student.username, current_user.username)
    return jsonify({'ok': True})


@lms_bp.route('/unit/api/parked-visibility', methods=['POST'])
@login_required
def unit_parked_visibility():
    """Hide or restore a parked unit without changing its assignments."""
    if current_user.user_role not in ('admin', 'admin_new'):
        return jsonify({'ok': False, 'error': 'Forbidden'}), 403

    data = request.get_json(silent=True) or {}
    student_id = data.get('student_id')
    unit_id = data.get('unit_id')
    hidden = data.get('hidden')
    if not student_id or not unit_id or not isinstance(hidden, bool):
        return jsonify({'ok': False, 'error': 'student_id, unit_id and boolean hidden are required'}), 400

    parked = ParkedUnit.query.filter_by(student_id=student_id, unit_id=unit_id).first()
    if not parked:
        return jsonify({'ok': False, 'error': 'Unit is not parked for this student.'}), 404

    parked.is_hidden = hidden
    db.session.commit()
    logger.info('Parked unit visibility: unit_id=%s student_id=%s hidden=%s by admin=%s',
                unit_id, student_id, hidden, current_user.username)
    return jsonify({'ok': True})


@lms_bp.route('/unit/api/activate-parked', methods=['POST'])
@login_required
def unit_activate_parked():
    """Legacy activation endpoint retained to prevent an unsafe immediate write."""
    if current_user.user_role not in ('admin', 'admin_new'):
        return jsonify({'ok': False, 'error': 'Forbidden'}), 403
    return jsonify({
        'ok': False,
        'error': 'Activation now requires preview and confirmation.',
    }), 409


@lms_bp.route('/unit/api/admin/backfill-parking', methods=['POST'])
@login_required
def backfill_parking():
    """One-time backfill: park all existing units for every student who has no work rows for them.

    Units that a student already has my_work_list rows for remain active (not parked).
    Safe to re-run — skips pairs already in parked_units.
    """
    if current_user.user_role not in ('admin', 'admin_new'):
        return jsonify({'ok': False, 'error': 'Forbidden'}), 403

    students  = UserTable.query.filter(
        UserTable.user_role == 'student_new',
        UserTable.can_assign_work == True,
    ).all()
    all_units = AUnit.query.all()

    existing_pairs = {(p.student_id, p.unit_id) for p in ParkedUnit.query.all()}

    # Pairs that already have work rows (units already active for those students)
    from sqlalchemy import distinct
    assigned_pairs = {
        (r.user, r.au_name)
        for r in db.session.query(MyWorkList.user, MyWorkList.au_name).distinct().all()
    }
    username_map = {s.username: s.id for s in students}

    created = 0
    for student in students:
        for unit in all_units:
            if (student.id, unit.au_id) in existing_pairs:
                continue  # already parked
            if (student.username, unit.au_name) in assigned_pairs:
                continue  # already has work rows → stays active
            db.session.add(ParkedUnit(student_id=student.id, unit_id=unit.au_id))
            created += 1

    db.session.commit()
    logger.info('Backfill parking: created=%s by admin=%s', created, current_user.username)
    return jsonify({'ok': True, 'created': created})


@lms_bp.route('/student-new/preview/<int:user_id>', methods=['GET'])
@login_required
def student_preview(user_id):
    if current_user.user_role not in ('admin', 'admin_new'):
        return "Forbidden", 403

    from collections import defaultdict

    student = UserTable.query.get(user_id)
    if not student:
        return "Student not found", 404

    username = student.username
    all_rows = MyWorkList.query.filter_by(user=username).all()

    q_progress = defaultdict(lambda: {'total': 0, 'done': 0})
    for r in all_rows:
        if r.item_code.startswith('Q-') and r.status in ('assigned', 'done'):
            q_progress[r.au_name]['total'] += 1
            if r.status == 'done':
                q_progress[r.au_name]['done'] += 1

    total_done = sum(1 for r in all_rows if r.status == 'done')
    total_remaining = sum(1 for r in all_rows if r.status == 'assigned' and r.item_code.startswith('Q-'))
    streak_row = UserStreak.query.get(user_id)
    stats = {'done': total_done, 'remaining': total_remaining, 'streak': streak_row.streak if streak_row else 0}
    preview_banner = f"Preview — viewing as: {student.full_name or username}"

    if not all_rows:
        return render_template("student_new.html", units=[],
                               student_name=student.full_name or username,
                               stats=stats, preview_banner=preview_banner)

    # Preview shows only what the student sees: assigned items only
    work_rows = [r for r in all_rows if r.status == 'assigned']

    au_names = list({row.au_name for row in work_rows})
    unit_rows = (AUnit.query
                 .filter(AUnit.au_name.in_(au_names))
                 .order_by(AUnit.au_id)
                 .all())
    ordered_au_names = [u.au_name for u in unit_rows]
    for name in au_names:
        if name not in ordered_au_names:
            ordered_au_names.append(name)

    au_content_order = {}
    for unit in unit_rows:
        codes = [c.strip() for c in (unit.au_content or '').split('|') if c.strip()]
        au_content_order[unit.au_name] = {code: i for i, code in enumerate(codes)}

    work_by_unit = defaultdict(list)
    for row in work_rows:
        work_by_unit[row.au_name].append(row)
    for au_name in work_by_unit:
        order = au_content_order.get(au_name, {})
        work_by_unit[au_name].sort(key=lambda r: order.get(r.item_code, 9999))

    q_codes = {r.item_code for rows in work_by_unit.values() for r in rows if r.item_code.startswith('Q-')}
    v_codes = {r.item_code for rows in work_by_unit.values() for r in rows if r.item_code.startswith('V-')}

    quiz_titles, quiz_ids, quiz_total_q = {}, {}, {}
    if q_codes:
        for q in Quiz.query.filter(Quiz.quiz_code.in_(q_codes)).all():
            quiz_titles[q.quiz_code] = q.title
            quiz_ids[q.quiz_code] = q.id
            quiz_total_q[q.quiz_code] = q.question_count or 0

    video_names = {}
    if v_codes:
        for v in Video.query.filter(Video.lesson_code.in_(v_codes)).all():
            video_names[v.lesson_code] = v.display_name

    units = []
    for au_name in ordered_au_names:
        rows = work_by_unit.get(au_name, [])
        if not rows:
            continue
        items = []
        for row in rows:
            if row.item_code.startswith('Q-'):
                items.append({'code': row.item_code, 'type': 'quiz',
                              'name': quiz_titles.get(row.item_code, row.item_code),
                              'url': None, 'quiz_id': quiz_ids.get(row.item_code),
                              'views': row.views or 0,
                              'answered': row.questions_answered or 0,
                              'total_q': quiz_total_q.get(row.item_code, 0)})
            elif row.item_code.startswith('V-'):
                items.append({'code': row.item_code, 'type': 'video',
                              'name': video_names.get(row.item_code, row.item_code),
                              'url': row.item_detail, 'views': row.views or 0})
            else:
                items.append({'code': row.item_code, 'type': 'unknown',
                              'name': row.item_code, 'url': None, 'views': row.views or 0})
        prog = q_progress[au_name]
        units.append({'au_name': au_name, 'work_items': items,
                      'done_q': prog['done'], 'total_q': prog['total']})

    return render_template("student_new.html", units=units,
                           student_name=student.full_name or username,
                           user_id=user_id, stats=stats,
                           preview_banner=preview_banner)
