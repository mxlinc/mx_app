"""Check, preview and upload a Guided Practice (GP) document for the /mx-create-gp skill.

Run from the repository root with the project venv:

    .\\venv\\Scripts\\python.exe .github\\skills\\mx-create-gp\\gp_tool.py check   gp_drafts\\my-gp.json
    .\\venv\\Scripts\\python.exe .github\\skills\\mx-create-gp\\gp_tool.py preview gp_drafts\\my-gp.json
    .\\venv\\Scripts\\python.exe .github\\skills\\mx-create-gp\\gp_tool.py upload  gp_drafts\\my-gp.json
    .\\venv\\Scripts\\python.exe .github\\skills\\mx-create-gp\\gp_tool.py try     gp_drafts\\my-gp.json Q03 as_fraction 10/8
    .\\venv\\Scripts\\python.exe .github\\skills\\mx-create-gp\\gp_tool.py play    gp_drafts\\my-gp.json
    .\\venv\\Scripts\\python.exe .github\\skills\\mx-create-gp\\gp_tool.py long-division gp_drafts\\division.json 36/2 72/3

``long-division`` writes a guided GP from the numbers. ``play`` opens a GP in the real student player
on this computer with a temporary in-memory database: nothing is saved and no other database is used.

``upload`` needs MX_APP_URL (for example https://mx-app.onrender.com) and MX_GP_UPLOAD_TOKEN
(an upload token created by an admin_new user). The submission ID is derived from the document
hash, so re-running an upload of the same document never creates a duplicate GP.
"""

import argparse
import hashlib
import html
import json
import os
import re
import sys
import urllib.error
import urllib.request
import uuid
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT))

from gp.grading import evaluate_try  # noqa: E402
from gp.validation import validate_document  # noqa: E402

SUBMISSION_NAMESPACE = uuid.UUID('6f1d7a52-3d0e-4f43-9b7a-6c7c2f0e9a11')


def load(path):
    with open(path, encoding='utf-8') as handle:
        return json.load(handle)


def as_submission(input_def, answer):
    """Turn an authored answer into what a student would type, to self-grade the key."""
    text = str(answer)
    if input_def['type'] == 'fraction':
        n, d = text.split('/')
        return {'n': n, 'd': d}
    if input_def['type'] == 'mixed':
        w, fraction = text.split(' ')
        n, d = fraction.split('/')
        return {'w': w, 'n': n, 'd': d}
    return text


def _fmt(issue):
    return f"{issue['question'] or 'document'} > {issue['path']}: {issue['message']}"


def check(doc, expect_questions):
    """Return (errors, warnings) as printable strings."""
    result = validate_document(doc)
    errors = [_fmt(e) for e in result.errors]
    warnings = [_fmt(w) for w in result.warnings]
    if errors:
        return errors, warnings
    if expect_questions and len(doc['questions']) != expect_questions:
        errors.append(f'document: expected {expect_questions} questions, found {len(doc["questions"])}.')
    for question in doc['questions']:
        for input_def in question['inputs']:
            for answer in input_def['answers']:
                outcome = evaluate_try(input_def, as_submission(input_def, answer), 1)
                if outcome['status'] != 'correct':
                    errors.append(f"{question['id']} > {input_def['id']}: answer {answer!r} does not grade as "
                                  f"correct ({outcome.get('guidance') or outcome['status']}).")
    return errors, warnings


def try_value(doc, question_id, input_id, value):
    """Grade one value as a first try, to test hints. Fractions as n/d, mixed numbers as 'w n/d'."""
    question = next((q for q in doc['questions'] if q['id'] == question_id), None)
    input_def = next((i for i in question['inputs'] if i['id'] == input_id), None) if question else None
    if not input_def:
        raise SystemExit(f'No input {question_id} > {input_id}.')
    raw = as_submission(input_def, value) if input_def['type'] in ('fraction', 'mixed') else value
    result = evaluate_try(input_def, raw, 1)
    result.pop('grade', None)
    return result


_PLACEHOLDER = re.compile(r'\{\{\s*([A-Za-z0-9_]+)(?:\s*/\s*([A-Za-z0-9_]+))?\s*\}\}')
_MATH = re.compile(r'\$\$[\s\S]+?\$\$|\$[^$]+?\$')


def sentence_lines(text):
    """Mirror of GPRenderer.sentenceLines: one sentence per line, math untouched."""
    math = []

    def mask(match):
        math.append(match.group(0))
        return f'\x00{len(math) - 1}\x00'

    masked = re.sub(r'([.?!])[ \t]+(?=[A-Z("\'\x00])', '\\1\n', _MATH.sub(mask, text))
    return re.sub(r'\x00(\d+)\x00', lambda m: math[int(m.group(1))], masked)


def _box(label):
    return ('<span style="display:inline-block;min-width:3em;padding:0 .3em;border:2px solid #e33;'
            f'border-radius:4px;font:10px sans-serif;background:#fff3f3">{html.escape(label)}</span>')


def preview(doc, out_path):
    """Write an HTML page showing each question with overlay boxes, regions and inline inputs outlined."""
    result = validate_document(doc)
    parts = ['<!DOCTYPE html><meta charset="utf-8"><title>GP preview</title>',
             '<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/katex@0.16.11/dist/katex.min.css">',
             '<body style="font-family:system-ui;max-width:900px;margin:auto;line-height:1.6">'
             '<style>p{white-space:pre-line}</style>']
    for index, question in enumerate(doc['questions']):
        parts.append(f'<hr><h3>{html.escape(question["id"])}</h3><p><b>{html.escape(sentence_lines(question["instruction"]))}</b></p>')
        inputs = {i['id']: i for i in question['inputs']}
        svg = result.svgs.get(index)
        if 'visual' in question and not svg:
            parts.append('<p><em>The diagram has errors; run check.</em></p>')
        if svg:
            match = re.search(r'viewBox="([^"]+)"', svg)
            vx, vy, vw, vh = [float(v) for v in match.group(1).split()]
            sized_svg = svg.replace('<svg ', '<svg width="100%" height="100%" ', 1)
            parts.append(f'<div style="position:relative;width:{vw * 1.5:.0f}px;max-width:100%;aspect-ratio:{vw}/{vh}">'
                         f'<div style="position:absolute;inset:0">{sized_svg}</div>')
            for input_def in question['inputs']:
                rects = [(input_def['id'], input_def['overlay'])] if 'overlay' in input_def else []
                rects += [(f"{input_def['id']}:{o['id']}", o['region']) for o in input_def.get('options', []) if 'region' in o]
                for label, rect in rects:
                    style = (f'position:absolute;left:{(rect["x"] - vx) / vw * 100}%;top:{(rect["y"] - vy) / vh * 100}%;'
                             f'width:{rect["width"] / vw * 100}%;height:{rect["height"] / vh * 100}%;'
                             'border:2px solid #e33;background:rgba(255,200,200,.35);box-sizing:border-box;font:10px sans-serif')
                    parts.append(f'<div title="{html.escape(label)}" style="{style}">{html.escape(label)}</div>')
            parts.append('</div>')
        if 'steps' in question:
            asks = ''.join(f'<li>{html.escape(s["ask"])} <small>[{html.escape(", ".join(s["inputs"]))}]</small></li>'
                           for s in question['steps'])
            parts.append(f'<ol style="white-space:pre-line">{asks}</ol>')
        for line in question.get('content', []):
            rendered, last = [], 0
            for match in _PLACEHOLDER.finditer(line):
                rendered.append(html.escape(sentence_lines(line[last:match.start()])))
                first, second = match.group(1), match.group(2)
                if second is not None:
                    top = _box(first) if not first.isdigit() else html.escape(first)
                    bottom = _box(second) if not second.isdigit() else html.escape(second)
                    rendered.append('<span style="display:inline-flex;flex-direction:column;align-items:center;'
                                    f'vertical-align:middle">{top}<span style="border-top:2px solid #000;'
                                    f'width:100%"></span>{bottom}</span>')
                    last = match.end()
                    continue
                input_def = inputs.get(first)
                if input_def and input_def['type'] == 'choice':
                    rendered.append(' '.join(_box(f"{o['id']}: {o['label']}") for o in input_def['options']))
                else:
                    rendered.append(_box(f"{match.group(1)} ({input_def['type'] if input_def else '?'})"))
                last = match.end()
            rendered.append(html.escape(sentence_lines(line[last:])))
            parts.append(f'<p>{"".join(rendered)}</p>')
    parts.append('<script src="https://cdn.jsdelivr.net/npm/katex@0.16.11/dist/katex.min.js"></script>'
                 '<script src="https://cdn.jsdelivr.net/npm/katex@0.16.11/dist/contrib/auto-render.min.js"></script>'
                 '<script>renderMathInElement(document.body,{delimiters:[{left:"$$",right:"$$",display:true},'
                 '{left:"$",right:"$",display:false}],throwOnError:false});</script>')
    Path(out_path).write_text(''.join(parts), encoding='utf-8')
    return out_path


def upload(doc):
    base_url = os.environ.get('MX_APP_URL', '').rstrip('/')
    token = os.environ.get('MX_GP_UPLOAD_TOKEN', '')
    if not base_url or not token:
        raise SystemExit('Set MX_APP_URL and MX_GP_UPLOAD_TOKEN before uploading.')
    digest = hashlib.sha256(json.dumps(doc, sort_keys=True, separators=(',', ':')).encode('utf-8')).hexdigest()
    submission_id = str(uuid.uuid5(SUBMISSION_NAMESPACE, digest))
    body = json.dumps({'submission_id': submission_id, 'document': doc}).encode('utf-8')
    request = urllib.request.Request(f'{base_url}/api/gp-uploads', data=body, method='POST', headers={
        'Content-Type': 'application/json', 'Authorization': f'Bearer {token}',
    })
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return response.status, json.loads(response.read().decode('utf-8'))
    except urllib.error.HTTPError as exc:
        try:
            return exc.code, json.loads(exc.read().decode('utf-8'))
        except ValueError:
            return exc.code, {'error': {'message': exc.reason}}


def play(doc, port):
    """Serve the real student player for this document from a temporary in-memory database."""
    from flask import Flask, abort, redirect, request
    from flask_login import LoginManager, login_user
    from sqlalchemy.pool import StaticPool

    from db import db
    from gp import service
    from gp.routes import gp_bp
    from lms import lms_bp
    from models import AUnit, GPAttempt, GPExercise, GPResponse, MyWorkList, UserTable
    from qb import qb_bp, question_bp

    app = Flask(__name__, template_folder=str(REPO_ROOT / 'templates'), static_folder=str(REPO_ROOT / 'static'))
    app.config.update(
        SECRET_KEY=uuid.uuid4().hex, SQLALCHEMY_DATABASE_URI='sqlite://', TEMPLATES_AUTO_RELOAD=True,
        SESSION_COOKIE_NAME=f'gp_play_{port}', SEND_FILE_MAX_AGE_DEFAULT=0,
        SQLALCHEMY_ENGINE_OPTIONS={'poolclass': StaticPool, 'connect_args': {'check_same_thread': False},
                                   'execution_options': {'schema_translate_map': {GPExercise.__table__.schema: None}}},
    )
    db.init_app(app)
    login_manager = LoginManager(app)
    login_manager.user_loader(lambda user_id: db.session.get(UserTable, int(user_id)))
    # A page left open from an earlier run is signed out; start it again instead of showing an error.
    login_manager.unauthorized_handler(lambda: redirect('/play') if request.method == 'GET' else abort(401))
    for blueprint in (gp_bp, lms_bp, qb_bp, question_bp):
        app.register_blueprint(blueprint)

    with app.app_context():
        db.metadata.create_all(db.engine)
        admin = UserTable(username='reviewer', user_role='admin_new')
        student = UserTable(username='student', user_role='student_new', full_name='Practice Student')
        db.session.add_all([admin, student])
        db.session.commit()
        exercise, _ = service.create_exercise(doc, admin)
        service.publish(exercise, admin)
        code = exercise.code
        db.session.add_all([
            AUnit(au_name='Review', au_content=code),
            MyWorkList(user='student', au_name='Review', item_code=code, status='assigned', user_id=student.id),
        ])
        db.session.commit()
        student_id, admin_id, exercise_id = student.id, admin.id, exercise.id

    @app.get('/play')
    def start():
        """Start again from question 1 as the student."""
        GPResponse.query.delete()
        GPAttempt.query.filter_by(exercise_id=exercise_id).delete()
        MyWorkList.query.filter_by(item_code=code).update({'status': 'assigned'})
        db.session.commit()
        login_user(db.session.get(UserTable, student_id))
        return redirect(f'/gp/execute?gp={code}')

    @app.get('/play/report')
    def report():
        """What an admin sees for the current attempt."""
        login_user(db.session.get(UserTable, admin_id))
        return redirect(f'/gp/admin/attempts?student={student_id}&gp={code}')

    print(f'Play:   http://127.0.0.1:{port}/play         (starts again from question 1)')
    print(f'Report: http://127.0.0.1:{port}/play/report  (the admin view of that attempt)')
    print('Press Ctrl+C to stop. Nothing is saved.', flush=True)
    app.run(host='127.0.0.1', port=port, threaded=False, debug=False, use_reloader=False)


def write_long_division(problems, title, path):
    from gp.generators import long_division_document
    try:
        pairs = [tuple(int(part) for part in re.split(r'[/÷]', problem)) for problem in problems]
        if not pairs or any(len(pair) != 2 for pair in pairs):
            raise ValueError('Give each problem as dividend/divisor, for example 72/3.')
        doc = long_division_document(pairs, title)
    except ValueError as exc:
        raise SystemExit(f'Cannot generate: {exc}')
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(doc, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return doc


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('command', choices=['check', 'preview', 'upload', 'try', 'play', 'long-division'])
    parser.add_argument('path')
    parser.add_argument('target', nargs='*', help='For try: QUESTION_ID INPUT_ID VALUE (e.g. Q03 as_fraction 10/8). '
                             'For long-division: problems such as 72/3.')
    parser.add_argument('--title', default='Long division: two-digit numbers', help='For long-division: the GP title.')
    parser.add_argument('--port', type=int, default=5055, help='For play: the local port. Default 5055.')
    parser.add_argument('--expect-questions', type=int, default=10,
                        help='Required question count (0 to skip). Default 10.')
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding='utf-8')
    if args.command == 'long-division':
        doc = write_long_division(args.target, args.title, args.path)
        print(f'Written to {args.path}: {len(doc["questions"])} questions.')
        return 0
    doc = load(args.path)

    if args.command == 'try':
        if len(args.target) != 3:
            parser.error('try needs QUESTION_ID INPUT_ID VALUE')
        print(json.dumps(try_value(doc, *args.target), ensure_ascii=False))
        return 0

    if args.command == 'preview':
        out = preview(doc, str(Path(args.path).with_suffix('.preview.html')))
        print(f'Preview written to {out}')
        return 0

    errors, warnings = check(doc, 0 if args.command == 'play' else args.expect_questions)
    for warning in warnings:
        print(f'WARNING {warning}')
    for error in errors:
        print(f'ERROR   {error}')
    if errors:
        print(f'FAILED: {len(errors)} error(s).')
        return 1
    print(f'OK: {len(doc["questions"])} questions, {len(warnings)} warning(s).')
    if args.command == 'check':
        return 0
    if args.command == 'play':
        play(doc, args.port)
        return 0

    status, data = upload(doc)
    if status in (200, 201):
        print(f"UPLOADED {data['gp_code']} as a draft ({'new' if status == 201 else 'already uploaded'}): "
              f"{os.environ['MX_APP_URL'].rstrip('/')}{data['edit_url']}")
        return 0
    print(f'UPLOAD FAILED ({status}): {data.get("error", {}).get("message", data)}')
    for error in data.get('errors', []):
        print(f"ERROR   {error.get('question') or 'document'} > {error['path']}: {error['message']}")
    return 1


if __name__ == '__main__':
    sys.exit(main())
