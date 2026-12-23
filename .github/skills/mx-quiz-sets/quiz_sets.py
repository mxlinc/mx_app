"""Preview and create approved quiz sets without changing question metadata."""

import argparse
import json
import sys
from pathlib import Path
from urllib.parse import urlsplit

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT))


def split_sizes(count):
    if count == 0:
        return []
    if count == 5:
        return [5]
    if count < 10:
        return None
    sets, remainder = divmod(count, 5)
    sizes = [5] * sets
    sizes[-2] += remainder // 2
    sizes[-1] += remainder - remainder // 2
    return sizes


def unused_ids():
    from models import QBank, Quiz

    used = set()
    for row in Quiz.query.with_entities(Quiz.question_ids).all():
        for raw in (row.question_ids or '').split(','):
            raw = raw.strip()
            if raw:
                if not raw.isdecimal() or int(raw) <= 0:
                    raise ValueError('A quiz has malformed question IDs; inventory cannot be trusted.')
                used.add(int(raw))
    return [row.id for row in QBank.query.with_entities(QBank.id).order_by(QBank.id).all()
            if row.id not in used]


def group_ids(ids, sizes):
    if (not ids or ids != sorted(set(ids)) or any(i <= 0 for i in ids)
            or not sizes or any(s < 1 or s > 7 for s in sizes) or sum(sizes) != len(ids)):
        raise ValueError('IDs must be unique, positive and ordered; sizes must cover them once (1-7 each).')
    groups = []
    offset = 0
    for size in sizes:
        groups.append(ids[offset:offset + size])
        offset += size
    return groups


def create_sets(title, ids, sizes):
    from db import db
    from models import Quiz
    from qb.db_utils import quiz_code
    from qb.quizzes import build_questions_json
    from sqlalchemy import text

    if not title.strip() or len(title) > 300:
        raise ValueError('A nonempty title of at most 300 characters is required.')
    groups = group_ids(ids, sizes)
    created_ids = []
    with db.session.begin():
        if db.engine.dialect.name == 'postgresql':
            db.session.execute(text('SELECT pg_advisory_xact_lock(1836609539)'))
        if unused_ids() != ids:
            raise ValueError('Unused inventory changed. Preview and obtain approval again; nothing created.')
        for group in groups:
            prepared = build_questions_json(group)
            if [q['id'] for q in prepared] != group:
                raise ValueError('Prepared questions do not match the approved group; nothing created.')
            quiz = Quiz(
                title=title, description='', topic='', subtopic='', level='',
                status='draft', question_ids=','.join(map(str, group)),
                questions_json=prepared,
            )
            db.session.add(quiz)
            db.session.flush()
            quiz.quiz_code = quiz_code(quiz.id)
            created_ids.append(quiz.id)

    db.session.expire_all()
    quizzes = Quiz.query.filter(Quiz.id.in_(created_ids)).order_by(Quiz.id).all()
    if len(quizzes) != len(groups):
        raise RuntimeError('Post-commit verification failed. Inspect the database before retrying.')
    for quiz, group in zip(quizzes, groups):
        if (quiz.title != title or quiz.status != 'draft'
                or any(getattr(quiz, field) != '' for field in ('description', 'topic', 'subtopic', 'level'))
                or quiz.quiz_code != quiz_code(quiz.id)
                or quiz.question_ids != ','.join(map(str, group))
                or [q['id'] for q in (quiz.questions_json or [])] != group):
            raise RuntimeError('Post-commit verification failed. Inspect the database before retrying.')
    remaining = unused_ids()
    if set(ids).intersection(remaining):
        raise RuntimeError('Approved questions remain unused. Inspect the database before retrying.')
    return {
        'verified': True, 'title': title, 'assigned': len(ids),
        'quizzes': [{'id': q.id, 'code': q.quiz_code, 'size': q.question_count}
                    for q in quizzes],
        'remaining_unused': len(remaining),
    }


def integers(value):
    try:
        return [int(part.strip()) for part in value.split(',')]
    except ValueError as exc:
        raise argparse.ArgumentTypeError('Expected comma-separated integers.') from exc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('preview')
    create = sub.add_parser('create')
    create.add_argument('--title', required=True)
    create.add_argument('--ids', type=integers, required=True)
    create.add_argument('--sizes', type=integers, required=True)
    args = parser.parse_args()

    from dotenv import load_dotenv
    load_dotenv(REPO_ROOT / '.env')
    from app import app
    from config import CURRENT_SCHEMA, DATABASE_URL

    with app.app_context():
        if args.command == 'preview':
            ids = unused_ids()
            sizes = split_sizes(len(ids))
            result = {
                'host': urlsplit(DATABASE_URL).hostname, 'schema': CURRENT_SCHEMA,
                'count': len(ids), 'ids': ids,
                'groups': group_ids(ids, sizes) if sizes else ([] if not ids else None),
            }
        else:
            result = create_sets(args.title, args.ids, args.sizes)
        print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
