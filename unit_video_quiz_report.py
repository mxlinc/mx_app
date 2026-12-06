"""Export each unit's videos and the quiz entries following each video."""

import argparse
import csv
import sys

from flask import Flask

from config import DATABASE_URL
from db import db
from models import AUnit, Video


def report_rows():
    units = AUnit.query.order_by(AUnit.au_area, AUnit.au_name, AUnit.au_id).all()
    video_names = dict(db.session.query(Video.lesson_code, Video.display_name).all())
    rows = []

    for unit in units:
        video_rows = []
        for code in (unit.au_content or '').split('|'):
            code = code.strip()
            if code.startswith('V-'):
                video_rows.append([
                    unit.au_area or 'Uncategorised',
                    unit.au_name,
                    code,
                    video_names.get(code, 'Video unavailable'),
                    0,
                ])
            elif code.startswith('Q-') and video_rows:
                video_rows[-1][4] += 1
        if video_rows:
            rows.extend(video_rows)
        else:
            rows.append([unit.au_area or 'Uncategorised', unit.au_name, '', '', ''])

    return rows


def write_report(output, rows):
    writer = csv.writer(output)
    writer.writerow(['Unit Area', 'Unit Name', 'Video Code', 'Video Name', 'Quiz Count'])
    writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', help='CSV output file (default: standard output)')
    args = parser.parse_args()

    app = Flask(__name__)
    app.config['SQLALCHEMY_DATABASE_URI'] = DATABASE_URL
    db.init_app(app)
    with app.app_context():
        rows = report_rows()

    if args.output:
        with open(args.output, 'w', encoding='utf-8-sig', newline='') as output:
            write_report(output, rows)
    else:
        write_report(sys.stdout, rows)


if __name__ == '__main__':
    main()
