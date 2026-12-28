"""Allowlist sanitizer for GP diagrams.

Anything not explicitly allowed is rejected rather than silently dropped, so authors
see why a diagram fails instead of getting a different picture. IDs are prefixed
with a per-diagram scope and local references are rewritten to match.
"""

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

SVG_NS = 'http://www.w3.org/2000/svg'
XLINK_NS = 'http://www.w3.org/1999/xlink'
ET.register_namespace('', SVG_NS)

MAX_ELEMENTS = 5000

ALLOWED_ELEMENTS = {
    'svg', 'g', 'defs', 'use', 'symbol', 'marker', 'pattern', 'clipPath',
    'linearGradient', 'radialGradient', 'stop', 'line', 'polyline', 'polygon',
    'rect', 'circle', 'ellipse', 'path', 'text', 'tspan', 'title', 'desc',
}

ALLOWED_ATTRIBUTES = {
    # Structure and geometry
    'id', 'class', 'version', 'viewBox', 'preserveAspectRatio', 'transform',
    'x', 'y', 'x1', 'y1', 'x2', 'y2', 'cx', 'cy', 'r', 'rx', 'ry', 'fx', 'fy', 'fr',
    'width', 'height', 'points', 'd', 'dx', 'dy', 'rotate', 'textLength', 'lengthAdjust',
    'href',
    # Presentation
    'fill', 'fill-opacity', 'fill-rule', 'stroke', 'stroke-width', 'stroke-dasharray',
    'stroke-dashoffset', 'stroke-linecap', 'stroke-linejoin', 'stroke-miterlimit',
    'stroke-opacity', 'opacity', 'visibility', 'display', 'vector-effect',
    'font-family', 'font-size', 'font-weight', 'font-style', 'text-anchor',
    'dominant-baseline', 'alignment-baseline', 'letter-spacing', 'text-decoration',
    'marker-start', 'marker-mid', 'marker-end', 'clip-path', 'clip-rule',
    # Markers, patterns, gradients, clip paths
    'refX', 'refY', 'markerWidth', 'markerHeight', 'markerUnits', 'orient',
    'patternUnits', 'patternContentUnits', 'patternTransform',
    'gradientUnits', 'gradientTransform', 'spreadMethod', 'offset', 'stop-color', 'stop-opacity',
    'clipPathUnits',
}

_ID_RE = re.compile(r'^[A-Za-z_][A-Za-z0-9_.-]{0,63}$')
_URL_RE = re.compile(r'url\(\s*([\'"]?)(.*?)\1\s*\)', re.IGNORECASE)
_UNSAFE_VALUE_RE = re.compile(r'javascript:|vbscript:|data:|expression\s*\(|@import|-moz-binding|behavior\s*:|\\',
                              re.IGNORECASE)
_FORBIDDEN_MARKUP_RE = re.compile(r'<!DOCTYPE|<!ENTITY|<\?', re.IGNORECASE)


@dataclass
class SanitizedSvg:
    svg: str = ''
    view_box: tuple = None
    ids: set = field(default_factory=set)  # authored (unscoped) ids
    errors: list = field(default_factory=list)


def _local_name(tag):
    """Return the SVG local name, or None for a foreign namespace."""
    if tag.startswith('{'):
        namespace, _, name = tag[1:].partition('}')
        return name if namespace == SVG_NS else None
    return tag


def _parse_view_box(value):
    try:
        numbers = [float(part) for part in re.split(r'[\s,]+', (value or '').strip()) if part]
    except ValueError:
        return None
    if len(numbers) != 4 or numbers[2] <= 0 or numbers[3] <= 0:
        return None
    return tuple(numbers)


def sanitize_svg(svg_text, scope):
    """Validate an SVG string against the allowlist and return a scoped, re-serialized copy."""
    result = SanitizedSvg()
    errors = result.errors

    if _FORBIDDEN_MARKUP_RE.search(svg_text or ''):
        errors.append('DOCTYPE, entity declarations and processing instructions are not allowed.')
        return result
    try:
        root = ET.fromstring(svg_text)
    except ET.ParseError as exc:
        errors.append(f'SVG is not well-formed XML: {exc}.')
        return result

    if _local_name(root.tag) != 'svg':
        errors.append('The root element must be <svg>.')
        return result
    result.view_box = _parse_view_box(root.get('viewBox'))
    if result.view_box is None:
        errors.append('The <svg> element needs a viewBox of four numbers with positive width and height.')

    elements = list(root.iter())
    if len(elements) > MAX_ELEMENTS:
        errors.append(f'SVG has more than {MAX_ELEMENTS} elements.')
        return result

    ids = {}
    references = []  # (element, attribute name, referenced id)
    for element in elements:
        name = _local_name(element.tag)
        if name is None or name not in ALLOWED_ELEMENTS:
            errors.append(f'Element <{name or element.tag}> is not allowed.')
            continue
        element.tag = f'{{{SVG_NS}}}{name}'

        for raw_attr in list(element.attrib):
            value = element.attrib.pop(raw_attr)
            attr = raw_attr
            if raw_attr == f'{{{XLINK_NS}}}href':
                attr = 'href'
            elif raw_attr.startswith('{'):
                errors.append(f'Attribute {raw_attr} on <{name}> is not allowed.')
                continue
            if attr.lower().startswith('on') or attr not in ALLOWED_ATTRIBUTES:
                errors.append(f'Attribute "{attr}" on <{name}> is not allowed.')
                continue
            if _UNSAFE_VALUE_RE.search(value):
                errors.append(f'Attribute "{attr}" on <{name}> has an unsafe value.')
                continue

            if attr == 'id':
                if not _ID_RE.match(value):
                    errors.append(f'Invalid id "{value}".')
                    continue
                if value in ids:
                    errors.append(f'Duplicate id "{value}".')
                    continue
                ids[value] = element
            elif attr == 'href':
                if not value.startswith('#'):
                    errors.append(f'<{name}> href must reference a local id ("#id").')
                    continue
                references.append((element, attr, value[1:]))
            else:
                urls = _URL_RE.findall(value)
                if urls and any(not target.startswith('#') for _, target in urls):
                    errors.append(f'Attribute "{attr}" on <{name}> may only use local url(#id) references.')
                    continue
                if 'url(' in value.lower() and not urls:
                    errors.append(f'Attribute "{attr}" on <{name}> has a malformed url().')
                    continue
                for _, target in urls:
                    references.append((element, attr, target[1:]))
            element.set(attr, value)

    for element, attr, target in references:
        if target not in ids:
            errors.append(f'Reference to unknown id "#{target}".')

    if errors:
        return result

    result.ids = set(ids)
    prefix = f'{scope}-'
    for original, element in ids.items():
        element.set('id', prefix + original)
    for element, attr, target in references:
        value = element.get(attr)
        if attr == 'href':
            element.set(attr, f'#{prefix}{target}')
        else:
            element.set(attr, _URL_RE.sub(
                lambda m: f'url(#{prefix}{m.group(2)[1:]})' if m.group(2)[1:] in ids else m.group(0), value))

    result.svg = ET.tostring(root, encoding='unicode')
    return result
