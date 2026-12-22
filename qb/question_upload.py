"""Shared mixed-upload archive validation and image handling."""

import base64
import io
import logging
import os
import re
import uuid
import zipfile
import zlib

from PIL import Image, UnidentifiedImageError

from config import QIMAGE_PATH
from db import db
from models import QBank
from qb.handlers.common import save_image_from_data_url

logger = logging.getLogger(__name__)
MAX_FILE_BYTES = 1024 * 1024
MAX_ARCHIVE_BYTES = 10 * 1024 * 1024
MAX_EXTRACTED_BYTES = 20 * 1024 * 1024
MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_IMAGE_PIXELS = 10_000_000
MAX_QUESTIONS = 50
IMAGE_NAME = re.compile(r'images/[A-Za-z0-9_-][A-Za-z0-9_.-]{0,127}\.(?i:png|jpg|jpeg)\Z')


class UploadError(ValueError):
    pass


def image_references(content):
    references = []
    for raw_line in content.splitlines():
        key, separator, value = raw_line.strip().partition('=')
        if not separator:
            continue
        key = key.strip().lower()
        if key == 'question':
            references.append(None)
        elif key == 'image':
            if not references or references[-1] is not None:
                raise UploadError('Each question may have at most one image= line.')
            reference = value.strip()
            if not IMAGE_NAME.fullmatch(reference):
                raise UploadError('Image references must be PNG or JPEG files under images/.')
            references[-1] = reference
    return references


def read_text(content):
    try:
        text_content = content.decode('utf-8')
    except UnicodeDecodeError as exc:
        raise UploadError('File must be UTF-8.') from exc
    if any(image_references(text_content)):
        raise UploadError('Image references require a ZIP archive.')
    if re.search(r'(?im)^[ \t]*type[ \t]*=[ \t]*mhs[ \t]*$', text_content):
        raise UploadError('MHS questions require a ZIP archive with an image.')
    return text_content


def _validate_image(data, name):
    try:
        with Image.open(io.BytesIO(data)) as image:
            extension = name.rsplit('.', 1)[-1].lower()
            if image.format != ('PNG' if extension == 'png' else 'JPEG'):
                raise UploadError(f'Image format does not match its filename: {name}')
            if image.width * image.height > MAX_IMAGE_PIXELS:
                raise UploadError(f'Image exceeds the pixel limit: {name}')
            image.load()
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
        if isinstance(exc, UploadError):
            raise
        raise UploadError(f'Invalid image: {name}') from exc


def read_archive(content):
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            entries = archive.infolist()
            if len(entries) > MAX_QUESTIONS + 2:
                raise UploadError('ZIP contains too many entries.')
            if sum(bool(IMAGE_NAME.fullmatch(entry.filename)) for entry in entries) > MAX_QUESTIONS:
                raise UploadError('ZIP contains too many images.')
            names = [entry.filename for entry in entries]
            if len(names) != len(set(names)):
                raise UploadError('ZIP contains duplicate paths.')
            if sum(entry.file_size for entry in entries) > MAX_EXTRACTED_BYTES:
                raise UploadError('ZIP exceeds the uncompressed size limit.')
            for entry in entries:
                if entry.filename == 'images/' and entry.is_dir():
                    continue
                if entry.filename != 'questions.txt' and not IMAGE_NAME.fullmatch(entry.filename):
                    raise UploadError('ZIP may contain only questions.txt and image files under images/.')
                if entry.is_dir() or entry.flag_bits & 1 or entry.compress_type not in (
                    zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED
                ):
                    raise UploadError('ZIP contains an unsupported entry.')
                limit = MAX_FILE_BYTES if entry.filename == 'questions.txt' else MAX_IMAGE_BYTES
                if entry.file_size > limit:
                    raise UploadError(f'ZIP entry exceeds its size limit: {entry.filename}')
            if 'questions.txt' not in names:
                raise UploadError('ZIP must contain questions.txt at its root.')
            text_content = archive.read('questions.txt').decode('utf-8')
            references = image_references(text_content)
            for reference in references:
                if reference and reference not in names:
                    raise UploadError(f'Image not found in ZIP: {reference}')
            for entry in entries:
                if IMAGE_NAME.fullmatch(entry.filename):
                    _validate_image(archive.read(entry), entry.filename)
            return text_content
    except (zipfile.BadZipFile, UnicodeDecodeError, RuntimeError, EOFError, NotImplementedError, zlib.error) as exc:
        raise UploadError('Invalid ZIP or non-UTF-8 questions.txt.') from exc


def remove_uncommitted_image(filename):
    if filename:
        try:
            os.remove(os.path.join(QIMAGE_PATH, filename))
        except FileNotFoundError:
            pass
        except OSError:
            logger.exception('Could not remove uncommitted question image %s', filename)


def attach_image(result, reference, archive_bytes):
    if not reference:
        return None
    if not archive_bytes:
        raise ValueError('Upload archive is missing for an image question.')
    with zipfile.ZipFile(io.BytesIO(archive_bytes)) as archive:
        image_bytes = archive.read(reference)
    with Image.open(io.BytesIO(image_bytes)) as image:
        png = io.BytesIO()
        image.convert('RGBA').save(png, format='PNG')
    filename = f"{result['id']}-{uuid.uuid4().hex}.png"
    try:
        data_url = 'data:image/png;base64,' + base64.b64encode(png.getvalue()).decode('ascii')
        image_src = save_image_from_data_url(data_url, filename)
        question = db.session.get(QBank, result['id'])
        if not image_src or not question:
            raise ValueError('Could not attach the image to the saved question.')
        image_fields = dict(question.json.get('image') or {}) if question.type == 'mhs' else {'alt': ''}
        image_fields['src'] = image_src
        question.json = {**question.json, 'image': image_fields}
    except Exception:
        remove_uncommitted_image(filename)
        raise
    return filename
