import hashlib
import io
import tempfile
import unittest
import uuid
import zipfile
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from flask import Flask, g
from flask_login import LoginManager
from PIL import Image

from db import db
from models import QBank, QuestionUploadJob, QuestionUploadToken, UserTable
from qb import question_bp
from qb.upload_jobs import upload_jobs_bp


MCQ = b'question=What is 2 + 2?\ntype=MCQ\nopt1=4\nopt2=3\n'
MIXED = MCQ + b'\nquestion=Pick two\ntype=MR\nopt1=1\nopt2=2\nanswer=opt1\n'
ALL_TYPES = (
    MCQ
    + b'\nquestion=Pick two\ntype=MR\nopt1=1\nopt2=2\nopt3=3\nanswer=opt1,opt2\n'
    + b'\nquestion=Calculate\ntype=FILL\nlabel1=2 + 3 =\nanswer=5\n'
)


def make_image(image_format='PNG'):
    output = io.BytesIO()
    Image.new('RGB', (2, 2), 'red').save(output, format=image_format)
    return output.getvalue()


def make_zip(text=MCQ, images=None):
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('questions.txt', text)
        for name, content in (images or {}).items():
            archive.writestr(name, content)
    return output.getvalue()


class QuestionUploadJobsTests(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__, template_folder=str(Path(__file__).resolve().parents[1] / 'templates'))
        self.app.config.update(
            TESTING=True, SECRET_KEY='test-only', SQLALCHEMY_DATABASE_URI='sqlite://',
            LATEX_RENDERER='mathml',
            SQLALCHEMY_ENGINE_OPTIONS={'execution_options': {
                'schema_translate_map': {UserTable.__table__.schema: None},
            }},
        )
        db.init_app(self.app)
        login = LoginManager(self.app)
        login.user_loader(lambda user_id: db.session.get(UserTable, int(user_id)))
        self.app.register_blueprint(question_bp)
        self.app.register_blueprint(upload_jobs_bp)
        self.app.url_build_error_handlers.append(lambda error, endpoint, values: '#')
        self.context = self.app.app_context()
        self.context.push()
        db.metadata.create_all(db.engine, tables=[
            UserTable.__table__, QBank.__table__, QuestionUploadToken.__table__, QuestionUploadJob.__table__,
        ])
        self.admin = UserTable(username='admin', user_role='admin', is_active=True)
        self.student = UserTable(username='student', user_role='student', is_active=True)
        db.session.add_all([self.admin, self.student])
        db.session.commit()
        self.token = 'test-secret-token'
        db.session.add(QuestionUploadToken(
            user_id=self.admin.id, label='test', token_hash=hashlib.sha256(self.token.encode()).hexdigest(),
        ))
        db.session.commit()
        self.client = self.app.test_client()
        self.now = datetime(2026, 11, 30)
        self.clock = patch('qb.upload_jobs._utc_now', side_effect=lambda: self.now)
        self.clock.start()

    def tearDown(self):
        self.clock.stop()
        db.session.remove()
        db.engine.dispose()
        self.context.pop()

    def submit(self, content=MCQ, submission_id=None, token=None, filename='questions.txt'):
        return self.client.post(
            '/api/question-upload-jobs',
            headers={
                'Authorization': 'Bearer ' + (token if token is not None else self.token),
                'Idempotency-Key': submission_id or str(uuid.uuid4()),
            },
            data={'file': (io.BytesIO(content), filename)},
        )

    def login_as(self, user):
        with self.client.session_transaction() as browser_session:
            browser_session['_user_id'] = str(user.id)
            browser_session['_fresh'] = True
        g.pop('_login_user', None)

    def advance(self, job_id, number, token=None, wait=True):
        if wait:
            self.now += timedelta(seconds=10)
        return self.client.post(
            f'/api/question-upload-jobs/{job_id}/questions/{number}',
            headers={'Authorization': 'Bearer ' + (token if token is not None else self.token)},
        )

    def test_submit_replay_and_conflicting_content(self):
        submission_id = str(uuid.uuid4())
        first = self.submit(submission_id=submission_id)
        replay = self.submit(submission_id=submission_id)
        conflict = self.submit(content=MCQ + b'opt3=5\n', submission_id=submission_id)
        self.assertEqual(first.status_code, 202)
        self.assertEqual(replay.status_code, 200)
        self.assertEqual(first.json, replay.json)
        self.assertEqual(conflict.status_code, 409)
        self.assertEqual(QuestionUploadJob.query.count(), 1)

    def test_zip_images_are_saved_and_resume_without_duplicates(self):
        image_questions = (
            MCQ + b'image=images/shared.jpg\n'
            + b'\nquestion=Pick two\ntype=MR\nimage=images/shared.jpg\n'
            + b'opt1=1\nopt2=2\nopt3=3\nanswer=opt1,opt2\n'
            + b'\nquestion=Calculate\ntype=FILL\nimage=images/other.png\nlabel1=x\nanswer=5\n'
        )
        archive = make_zip(image_questions, {
            'images/shared.jpg': make_image('JPEG'), 'images/other.png': make_image(),
        })
        submission_id = str(uuid.uuid4())
        with tempfile.TemporaryDirectory() as image_dir:
            with patch('config.QIMAGE_PATH', image_dir), patch('qb.question_upload.QIMAGE_PATH', image_dir):
                response = self.submit(archive, submission_id, filename='questions.zip')
                self.assertEqual(response.status_code, 202)
                job_id = response.json['job_id']
                self.assertEqual(self.submit(archive, submission_id, filename='questions.zip').json, response.json)
                self.assertEqual(self.advance(job_id, 1).status_code, 200)
                db.session.remove()
                self.assertEqual(db.session.get(QuestionUploadJob, job_id).archive, archive)
                self.assertEqual(self.advance(job_id, 1, wait=False).status_code, 200)
                self.assertEqual(self.advance(job_id, 2).status_code, 200)
                self.assertEqual(self.advance(job_id, 3).status_code, 200)
                job = db.session.get(QuestionUploadJob, job_id)
                self.assertEqual(job.status, 'completed')
                self.assertIsNone(job.archive)
                self.assertEqual(self.submit(archive, submission_id, filename='questions.zip').json, response.json)
                conflict = self.submit(make_zip(MCQ), submission_id, filename='questions.zip')
                self.assertEqual(conflict.status_code, 409)
                self.assertEqual(QBank.query.count(), 3)
                paths = []
                for item in job.results:
                    question = db.session.get(QBank, item['id'])
                    self.assertEqual(question.json['image']['alt'], '')
                    src = question.json['image']['src']
                    self.assertTrue(src.startswith('/qimage/'))
                    path = Path(image_dir) / src[len('/qimage/'):]
                    with Image.open(path) as image:
                        self.assertEqual(image.format, 'PNG')
                    paths.append(path)
                self.assertEqual(len(set(paths)), 3)
                self.assertEqual(len(list(Path(image_dir).iterdir())), 3)
                self.assertTrue(all(path.is_file() for path in paths))

    def test_zip_without_images_still_processes_questions(self):
        response = self.submit(make_zip(ALL_TYPES), filename='questions.zip')
        self.assertEqual(response.status_code, 202)
        job_id = response.json['job_id']
        for number in range(1, 4):
            self.assertTrue(self.advance(job_id, number).json['result']['ok'])
        self.assertEqual(db.session.get(QuestionUploadJob, job_id).status, 'completed')
        for question in QBank.query.all():
            self.assertNotIn('image', question.json)

    def test_zip_invalid_images_and_paths_are_rejected(self):
        with_image = MCQ + b'image=images/picture.png\n'
        cases = [
            make_zip(with_image),
            make_zip(with_image, {'images/picture.png': b'not an image'}),
            make_zip(with_image, {'images/picture.png': make_image('JPEG')}),
            make_zip(MCQ + b'image=../picture.png\n', {'images/picture.png': make_image()}),
            make_zip(MCQ + b'image=images/picture.png\nimage=images/picture.png\n',
                     {'images/picture.png': make_image()}),
            make_zip(MCQ, {'../evil.png': make_image()}),
            b'not a zip',
        ]
        for archive in cases:
            with self.subTest(archive=archive[:50]):
                response = self.submit(archive, filename='questions.zip')
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json['error']['code'], 'invalid_file')
        self.assertEqual(self.submit(with_image).status_code, 400)
        self.assertEqual(QuestionUploadJob.query.count(), 0)

    def test_zip_limits_and_image_validation_failure(self):
        archive = make_zip(MCQ + b'image=images/a.png\n', {'images/a.png': make_image()})
        with patch('qb.question_upload.MAX_IMAGE_PIXELS', 3):
            self.assertEqual(self.submit(archive, filename='questions.zip').status_code, 400)
        with patch('qb.question_upload.MAX_EXTRACTED_BYTES', 10):
            self.assertEqual(self.submit(archive, filename='questions.zip').status_code, 400)
        with patch('qb.question_upload.MAX_IMAGE_BYTES', 10):
            self.assertEqual(self.submit(archive, filename='questions.zip').status_code, 400)
        with patch('qb.upload_jobs.MAX_ARCHIVE_BYTES', 10):
            self.assertEqual(self.submit(archive, filename='questions.zip').status_code, 413)
        with tempfile.TemporaryDirectory() as image_dir:
            with patch('config.QIMAGE_PATH', image_dir), patch('qb.question_upload.QIMAGE_PATH', image_dir):
                job_id = self.submit(archive, filename='questions.zip').json['job_id']
                with patch('qb.handlers.mcq.MCQHandler.validate', return_value=(False, 'invalid')):
                    self.assertEqual(self.advance(job_id, 1).status_code, 200)
                self.assertEqual(db.session.get(QuestionUploadJob, job_id).status, 'failed')
                self.assertEqual(list(Path(image_dir).iterdir()), [])
                self.assertEqual(QBank.query.count(), 0)

    def test_image_write_failure_can_be_retried(self):
        from qb.question_upload import save_image_from_data_url

        archive = make_zip(MCQ + b'image=images/a.png\n', {'images/a.png': make_image()})
        with tempfile.TemporaryDirectory() as image_dir:
            with patch('config.QIMAGE_PATH', image_dir), patch('qb.question_upload.QIMAGE_PATH', image_dir):
                job_id = self.submit(archive, filename='questions.zip').json['job_id']

                def interrupted(*args, **kwargs):
                    save_image_from_data_url(*args, **kwargs)
                    raise OSError('image write interrupted')

                with patch('qb.question_upload.save_image_from_data_url', side_effect=interrupted):
                    with self.assertLogs('qb.upload_jobs', level='ERROR'):
                        self.assertEqual(self.advance(job_id, 1).status_code, 500)
                self.assertEqual(QBank.query.count(), 0)
                self.assertEqual(db.session.get(QuestionUploadJob, job_id).results, [])
                self.assertEqual(list(Path(image_dir).iterdir()), [])
                self.assertEqual(self.advance(job_id, 1).status_code, 200)
                self.assertEqual(QBank.query.count(), 1)
                self.assertEqual(len(list(Path(image_dir).iterdir())), 1)

    def test_failed_image_question_does_not_prevent_later_image_save(self):
        question = MCQ + b'image=images/a.png\n'
        archive = make_zip(question + question, {'images/a.png': make_image()})
        with tempfile.TemporaryDirectory() as image_dir:
            with patch('config.QIMAGE_PATH', image_dir), patch('qb.question_upload.QIMAGE_PATH', image_dir):
                job_id = self.submit(archive, filename='questions.zip').json['job_id']
                with patch('qb.handlers.mcq.MCQHandler.validate', return_value=(False, 'invalid')):
                    self.assertFalse(self.advance(job_id, 1).json['result']['ok'])
                self.assertEqual(db.session.get(QuestionUploadJob, job_id).archive, archive)
                self.assertTrue(self.advance(job_id, 2).json['result']['ok'])
                job = db.session.get(QuestionUploadJob, job_id)
                self.assertEqual(job.status, 'partially_failed')
                self.assertIsNone(job.archive)
                self.assertEqual(len(list(Path(image_dir).iterdir())), 1)

    def test_existing_mixed_upload_and_sequential_service_support_all_types(self):
        self.login_as(self.admin)
        response = self.client.post('/question/api/upload-mixed', data={
            'file': (io.BytesIO(ALL_TYPES), 'questions.txt'), 'topic': 'Algebra',
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json['saved'], 3)
        self.assertEqual(response.json['failed'], 0)
        job_response = self.submit(content=ALL_TYPES)
        for number in range(1, 4):
            self.assertEqual(self.advance(job_response.json['job_id'], number).status_code, 200)
        job = db.session.get(QuestionUploadJob, job_response.json['job_id'])
        self.assertEqual(job.status, 'completed')
        self.assertEqual([item['qtype'] for item in job.results], ['MCQ', 'MR', 'FILL'])
        self.assertEqual(QBank.query.count(), 6)
        self.assertEqual(QBank.query.filter_by(topic='Algebra').count(), 3)

    def test_screen_uploads_same_zip_with_images_and_metadata(self):
        self.login_as(self.admin)
        questions = (
            MCQ + b'image=images/a.jpg\n'
            + b'question=Pick two\ntype=MR\nimage=images/b.png\n'
            + b'opt1=1\nopt2=2\nopt3=3\nanswer=opt1,opt2\n'
            + b'question=Calculate\ntype=FILL\nlabel1=x\nanswer=5\n'
        )
        archive = make_zip(questions, {'images/a.jpg': make_image('JPEG'), 'images/b.png': make_image()})
        with tempfile.TemporaryDirectory() as image_dir:
            with patch('config.QIMAGE_PATH', image_dir), patch('qb.question_upload.QIMAGE_PATH', image_dir):
                response = self.client.post('/question/api/upload-mixed', data={
                    'file': (io.BytesIO(archive), 'questions.zip'),
                    'topic': 'Algebra', 'subtopic': 'Shapes', 'level': '6',
                })
                self.assertEqual(response.status_code, 200)
                self.assertEqual((response.json['saved'], response.json['failed']), (3, 0))
                self.assertEqual([item['qtype'] for item in response.json['results']], ['MCQ', 'MR', 'FILL'])
                for item in response.json['results'][:2]:
                    question = db.session.get(QBank, item['id'])
                    self.assertEqual((question.topic, question.subtopic, question.level), ('Algebra', 'Shapes', '6'))
                    image_src = question.json['image']['src']
                    with Image.open(Path(image_dir) / image_src[len('/qimage/'):]) as image:
                        self.assertEqual(image.format, 'PNG')
                self.assertNotIn('image', db.session.get(QBank, response.json['results'][2]['id']).json)
                self.assertEqual(QuestionUploadJob.query.count(), 0)

    def test_screen_rejects_invalid_zip_and_text_image_references(self):
        self.login_as(self.admin)
        question = MCQ + b'image=images/missing.png\n'
        archive = make_zip(question)
        response = self.client.post('/question/api/upload-mixed', data={
            'file': (io.BytesIO(archive), 'questions.zip'),
        })
        self.assertEqual(response.status_code, 400)
        self.assertIn('Image not found', response.json['error'])
        self.assertEqual(self.submit(archive, filename='questions.zip').json['error']['message'],
                         response.json['error'])
        for endpoint in ('upload-mixed', 'upload-mcq', 'upload-fill'):
            response = self.client.post('/question/api/' + endpoint, data={
                'file': (io.BytesIO(question), 'questions.txt'),
            })
            self.assertEqual(response.status_code, 400)
            self.assertIn('ZIP archive', response.json['error'])
        self.assertEqual(QBank.query.count(), 0)

    def test_screen_zip_enforces_service_limits(self):
        self.login_as(self.admin)
        too_many = make_zip(MCQ * 51)
        response = self.client.post('/question/api/upload-mixed', data={
            'file': (io.BytesIO(too_many), 'questions.zip'),
        })
        self.assertEqual(response.status_code, 400)
        self.assertIn('50 questions', response.json['error'])
        with patch('qb.questions.MAX_ARCHIVE_BYTES', 10):
            response = self.client.post('/question/api/upload-mixed', data={
                'file': (io.BytesIO(make_zip(MCQ)), 'questions.zip'),
            })
        self.assertEqual(response.status_code, 413)
        self.assertEqual(QBank.query.count(), 0)

    def test_screen_zip_reports_failed_question_and_continues(self):
        self.login_as(self.admin)
        invalid = b'question=No options\ntype=MCQ\nimage=images/a.png\n'
        archive = make_zip(invalid + MCQ + b'image=images/a.png\n', {'images/a.png': make_image()})
        with tempfile.TemporaryDirectory() as image_dir:
            with patch('config.QIMAGE_PATH', image_dir), patch('qb.question_upload.QIMAGE_PATH', image_dir):
                response = self.client.post('/question/api/upload-mixed', data={
                    'file': (io.BytesIO(archive), 'questions.zip'),
                })
                self.assertEqual((response.json['saved'], response.json['failed']), (1, 1))
                self.assertEqual([item['n'] for item in response.json['results']], [1, 2])
                self.assertEqual(QBank.query.count(), 1)
                self.assertEqual(len(list(Path(image_dir).iterdir())), 1)

    def test_screen_image_write_failure_rolls_back_and_continues(self):
        from qb.question_upload import save_image_from_data_url

        self.login_as(self.admin)
        question = MCQ + b'image=images/a.png\n'
        archive = make_zip(question + question, {'images/a.png': make_image()})
        calls = 0

        def interrupted_once(*args, **kwargs):
            nonlocal calls
            calls += 1
            path = save_image_from_data_url(*args, **kwargs)
            if calls == 1:
                raise OSError('image write interrupted')
            return path

        with tempfile.TemporaryDirectory() as image_dir:
            with patch('config.QIMAGE_PATH', image_dir), patch('qb.question_upload.QIMAGE_PATH', image_dir):
                with patch('qb.question_upload.save_image_from_data_url', side_effect=interrupted_once):
                    with self.assertLogs('qb.questions', level='ERROR'):
                        response = self.client.post('/question/api/upload-mixed', data={
                            'file': (io.BytesIO(archive), 'questions.zip'),
                        })
                self.assertEqual((response.json['saved'], response.json['failed']), (1, 1))
                self.assertIn('image write interrupted', response.json['results'][0]['error'])
                self.assertEqual(QBank.query.count(), 1)
                self.assertEqual(len(list(Path(image_dir).iterdir())), 1)

    def test_screen_legacy_text_formats_remain_available(self):
        self.login_as(self.admin)
        inputs = (
            ('upload-mcq', b'question=Pick one\nopt1=1\nopt2=2\n'),
            ('upload-fill', b'question=Calculate\nlabel1=x\nanswer=5\n'),
        )
        for endpoint, content in inputs:
            response = self.client.post('/question/api/' + endpoint, data={
                'file': (io.BytesIO(content), 'questions.txt'),
            })
            self.assertEqual(response.status_code, 200)
            self.assertEqual((response.json['saved'], response.json['failed']), (1, 0))

    def test_rate_limit_and_idempotent_replay(self):
        submission_id = str(uuid.uuid4())
        first = self.submit(submission_id=submission_id)
        for _ in range(9):
            self.assertEqual(self.submit().status_code, 202)
        limited = self.submit()
        self.assertEqual(limited.status_code, 429)
        self.assertEqual(limited.headers['Retry-After'], '60')
        self.assertEqual(self.submit(submission_id=submission_id).json, first.json)

    def test_fifty_questions_are_processed(self):
        response = self.submit(content=MCQ * 50)
        self.assertEqual(response.status_code, 202)
        for number in range(1, 51):
            self.assertEqual(self.advance(response.json['job_id'], number).status_code, 200)
        job = db.session.get(QuestionUploadJob, response.json['job_id'])
        self.assertEqual(job.status, 'completed')
        self.assertEqual(len(job.results), 50)
        self.assertEqual(QBank.query.count(), 50)

    def test_authentication_and_limits(self):
        self.assertEqual(self.submit(token='wrong').status_code, 401)
        token = QuestionUploadToken.query.first()
        self.admin.user_role = 'student'
        db.session.commit()
        self.assertEqual(self.submit().status_code, 401)
        self.admin.user_role = 'admin'
        token.revoked_at = db.func.now()
        db.session.commit()
        self.assertEqual(self.submit().status_code, 401)
        token.revoked_at = None
        db.session.commit()
        self.assertEqual(self.submit(content=b'\xff').status_code, 400)
        self.assertEqual(self.submit(content=MCQ * 51).status_code, 400)
        oversized = self.submit(content=b'x' * (1024 * 1024 + 1))
        self.assertEqual(oversized.status_code, 413)
        oversized.request.environ['wsgi.input'].close()

    def test_sequential_job_records_partial_results_and_can_resume(self):
        response = self.submit(content=MIXED)
        job_id = response.json['job_id']
        self.assertEqual(self.advance(job_id, 1).status_code, 200)
        self.assertEqual(self.advance(job_id, 2).status_code, 200)
        job = db.session.get(QuestionUploadJob, job_id)
        self.assertEqual(job.status, 'partially_failed')
        self.assertEqual(len(job.results), 2)
        self.assertTrue(job.results[0]['ok'])
        self.assertFalse(job.results[1]['ok'])
        self.assertEqual(QBank.query.count(), 1)
        self.assertEqual(self.advance(job_id, 1).status_code, 200)
        self.assertEqual(QBank.query.count(), 1)

    def test_lost_response_replay_and_resume_do_not_duplicate(self):
        response = self.submit(content=MCQ + MCQ)
        job_id = response.json['job_id']
        self.assertEqual(self.advance(job_id, 1).status_code, 200)
        db.session.remove()
        self.assertEqual(QBank.query.count(), 1)
        replay = self.advance(job_id, 1, wait=False)
        self.assertEqual(replay.json['processed'], 1)
        self.assertEqual(self.advance(job_id, 2).status_code, 200)
        job = db.session.get(QuestionUploadJob, job_id)
        self.assertEqual(job.status, 'completed')
        self.assertEqual(len(job.results), 2)
        self.assertEqual(QBank.query.count(), 2)

    def test_interruption_after_question_flush_rolls_back_question(self):
        from qb.upload_jobs import process_mixed_blocks
        job_id = self.submit().json['job_id']

        def interrupted(*args, **kwargs):
            process_mixed_blocks(*args, **kwargs)
            raise RuntimeError('request stopped before result commit')

        with patch('qb.upload_jobs.process_mixed_blocks', side_effect=interrupted):
            with self.assertLogs('qb.upload_jobs', level='ERROR'):
                self.assertEqual(self.advance(job_id, 1).status_code, 500)
        db.session.remove()
        self.assertEqual(QBank.query.count(), 0)
        self.assertEqual(db.session.get(QuestionUploadJob, job_id).results, [])
        self.assertEqual(self.advance(job_id, 1).status_code, 200)
        self.assertEqual(QBank.query.count(), 1)

    def test_validation_failure_does_not_save_question(self):
        response = self.submit()
        with patch('qb.handlers.mcq.MCQHandler.validate', return_value=(False, 'invalid')):
            self.assertEqual(self.advance(response.json['job_id'], 1).status_code, 200)
        job = db.session.get(QuestionUploadJob, response.json['job_id'])
        self.assertEqual(job.status, 'failed')
        self.assertEqual(job.results[0]['error'], 'invalid')
        self.assertEqual(QBank.query.count(), 0)

    def test_nonfinite_fill_answer_is_recorded_as_error(self):
        content = b'question=Calculate\ntype=FILL\nlabel1=x\nanswer=nan\n'
        job_id = self.submit(content=content).json['job_id']
        response = self.advance(job_id, 1)
        self.assertEqual(response.status_code, 200)
        self.assertIn('finite', response.json['result']['error'])
        self.assertEqual(QBank.query.count(), 0)

    def test_validation_rollback_reacquires_processing_lock(self):
        from qb.upload_jobs import _rate_limited
        job_id = self.submit().json['job_id']
        busy_response = _rate_limited('Another question is being processed.')
        with patch('qb.handlers.mcq.MCQHandler.validate', return_value=(False, 'invalid')):
            with patch('qb.upload_jobs._processing_lock_response', side_effect=[None, busy_response]):
                response = self.advance(job_id, 1)
            self.assertEqual(response.status_code, 429)
            self.assertEqual(db.session.get(QuestionUploadJob, job_id).results, [])
            self.assertEqual(QBank.query.count(), 0)
            self.assertEqual(self.advance(job_id, 1).status_code, 200)
        self.assertEqual(db.session.get(QuestionUploadJob, job_id).status, 'failed')

    def test_requests_are_paced_and_must_be_in_order(self):
        job_id = self.submit(content=MCQ * 2).json['job_id']
        self.assertEqual(self.advance(job_id, 2).status_code, 409)
        self.assertEqual(self.advance(job_id, 1, wait=False).status_code, 200)
        throttled = self.advance(job_id, 2, wait=False)
        self.assertEqual(throttled.status_code, 429)
        self.assertEqual(throttled.headers['Retry-After'], '10')
        self.assertEqual(self.advance(job_id, 1, wait=False).status_code, 200)
        self.assertEqual(QBank.query.count(), 1)
        self.now += timedelta(seconds=9)
        self.assertEqual(self.advance(job_id, 2, wait=False).headers['Retry-After'], '1')
        self.now += timedelta(seconds=1)
        self.assertEqual(self.advance(job_id, 2, wait=False).status_code, 200)

    def test_pacing_applies_across_jobs(self):
        first = self.submit().json['job_id']
        second = self.submit().json['job_id']
        self.assertEqual(self.advance(first, 1, wait=False).status_code, 200)
        self.assertEqual(self.advance(second, 1, wait=False).status_code, 429)
        self.assertEqual(self.advance(second, 1).status_code, 200)

    def test_job_status_and_processing_require_authorized_owner(self):
        job_id = self.submit().json['job_id']
        self.assertEqual(self.advance(job_id, 1, token='wrong').status_code, 401)
        other_token = 'another-admin-token'
        other = UserTable(username='other', user_role='admin', is_active=True)
        db.session.add(other)
        db.session.flush()
        db.session.add(QuestionUploadToken(
            user_id=other.id, label='other', token_hash=hashlib.sha256(other_token.encode()).hexdigest(),
        ))
        db.session.commit()
        self.assertEqual(self.advance(job_id, 1, token=other_token).status_code, 404)
        status = self.client.get(
            f'/api/question-upload-jobs/{job_id}', headers={'Authorization': 'Bearer ' + self.token},
        )
        self.assertEqual(status.json['processed'], 0)
        self.assertEqual(status.json['status'], 'queued')

    def test_admin_pages_and_token_csrf(self):
        self.login_as(self.student)
        self.assertEqual(self.client.get('/admin/question-upload-jobs').status_code, 403)
        self.assertEqual(self.client.get('/admin/question-upload-tokens').status_code, 403)
        self.login_as(self.admin)
        page = self.client.get('/admin/question-upload-tokens')
        self.assertEqual(page.status_code, 200)
        self.assertEqual(page.headers['Cache-Control'], 'no-store')
        self.assertEqual(self.client.post('/admin/question-upload-tokens', data={
            'action': 'create', 'label': 'laptop',
        }).status_code, 403)
        with self.client.session_transaction() as browser_session:
            csrf = browser_session['upload_csrf']
        created = self.client.post('/admin/question-upload-tokens', data={
            'action': 'create', 'label': 'laptop', 'csrf_token': csrf,
        })
        self.assertEqual(created.status_code, 200)
        self.assertEqual(QuestionUploadToken.query.count(), 2)
        response = self.submit(content=MCQ)
        self.assertEqual(self.advance(response.json['job_id'], 1).status_code, 200)
        dashboard = self.client.get('/admin/question-upload-jobs')
        self.assertEqual(dashboard.status_code, 200)
        self.assertIn(b'questions.txt', dashboard.data)
        self.assertIn(b'completed', dashboard.data)
        revoke = self.client.post('/admin/question-upload-tokens', data={
            'action': 'revoke', 'token_id': QuestionUploadToken.query.filter_by(label='test').first().id,
            'csrf_token': csrf,
        })
        self.assertEqual(revoke.status_code, 200)
        self.assertEqual(self.submit().status_code, 401)

    def test_default_session_secret_cannot_manage_tokens(self):
        self.app.secret_key = 'devsecret'
        self.login_as(self.admin)
        self.assertEqual(self.client.get('/admin/question-upload-tokens').status_code, 503)


if __name__ == '__main__':
    unittest.main()
