"""Static, offline view of a Feature Atlas query document."""
import base64
import hashlib
import json
from html import escape


_NAV = (
    ('result', 'Result', 'النتيجة'),
    ('map', 'Map identity', 'هوية الخريطة'),
    ('graph', 'Graph provenance', 'مصدر الرسم'),
    ('warnings', 'Warnings', 'تنبيهات'),
    ('test-evidence', 'Test evidence', 'أدلة الاختبار'),
    ('raw', 'Full document', 'البيانات كاملة'),
)


_CSS = """
:root {
  color-scheme: light;
  --paper: #f4f5f2;
  --surface: #ffffff;
  --soft: #edf1ed;
  --line: #d8dedb;
  --ink: #202a2e;
  --muted: #526268;
  --accent: #115c61;
  --accent-soft: #e6f1ef;
  --mono: ui-monospace, SFMono-Regular, Consolas, "Liberation Mono", monospace;
}
* { box-sizing: border-box; }
html { scroll-behavior: smooth; }
body {
  margin: 0;
  background: var(--paper);
  color: var(--ink);
  font: 15px/1.55 -apple-system, BlinkMacSystemFont, "Segoe UI", Tahoma, Arial, sans-serif;
}
a { color: inherit; }
:focus-visible { outline: 2px solid var(--accent); outline-offset: 3px; }
.topbar { background: var(--ink); color: #f4f8f5; }
.topbar-inner {
  max-width: 1560px;
  min-height: 64px;
  padding: 0 32px;
  margin: auto;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 24px;
}
.brand { font-size: 17px; font-weight: 600; }
.brand::before {
  content: "";
  display: inline-block;
  width: 8px;
  height: 8px;
  margin-inline-end: 12px;
  background: #73c0b5;
  border-radius: 2px;
  vertical-align: 2px;
}
.topbar-note { color: #c1d0ca; font-size: 13px; }
.topbar-note span { margin-inline-start: 12px; }
.workspace {
  max-width: 1560px;
  min-height: calc(100vh - 64px);
  margin: 0 auto;
  display: grid;
  grid-template-columns: 244px minmax(0, 1fr);
}
.sidebar {
  align-self: start;
  position: sticky;
  top: 0;
  padding: 40px 16px 32px 24px;
}
.nav-heading {
  margin: 0 12px 12px;
  color: var(--muted);
  font-size: 13px;
  font-weight: 500;
}
.nav-heading span { margin-inline-start: 8px; }
.sidebar a {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
  padding: 9px 12px;
  border-radius: 8px;
  color: var(--muted);
  font-size: 14px;
  text-decoration: none;
}
.sidebar a span { color: #64726f; font-size: 12px; }
.sidebar a:hover, .sidebar a:focus-visible {
  background: var(--accent-soft);
  color: var(--accent);
}
.content {
  min-width: 0;
  padding: 40px 48px 80px;
  background: #fafbf9;
  border-inline-start: 1px solid var(--line);
}
.intro { margin-bottom: 24px; }
.eyebrow { color: var(--accent); font-size: 13px; margin: 0 0 8px; }
h1 { margin: 0; font-size: clamp(26px, 3vw, 34px); line-height: 1.2; font-weight: 500; }
.focus-title { margin: 8px 0 0; color: var(--muted); font-size: 19px; }
.acceptance {
  padding: 16px 20px;
  margin: 0 0 24px;
  border: 1px solid #bad4cf;
  border-radius: 12px;
  background: var(--accent-soft);
  color: #264d4d;
  font-size: 14px;
}
.acceptance strong { font: 500 13px/1.5 var(--mono); }
.acceptance span { margin-inline-start: 8px; }
.panel {
  min-width: 0;
  padding: 24px;
  margin-bottom: 20px;
  border: 1px solid var(--line);
  border-radius: 14px;
  background: var(--surface);
}
section[id] { scroll-margin-top: 20px; }
.section-heading {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 12px;
  padding-bottom: 16px;
  margin-bottom: 8px;
  border-bottom: 1px solid var(--line);
}
.section-heading h2 { margin: 0; font-size: 19px; line-height: 1.3; font-weight: 500; }
.section-heading > span { color: var(--muted); font-size: 14px; }
.metadata-grid, .evidence-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 20px;
}
.evidence-grid { grid-template-columns: minmax(0, 0.8fr) minmax(0, 1.2fr); }
.metadata, .fields { margin: 0; min-width: 0; }
.metadata {
  display: grid;
  grid-template-columns: minmax(88px, 32%) minmax(0, 1fr);
  column-gap: 12px;
}
.metadata dt, .metadata dd {
  padding: 10px 0;
  margin: 0;
  border-bottom: 1px solid var(--line);
  overflow-wrap: anywhere;
}
.metadata dt { color: var(--muted); font: 12px/1.65 var(--mono); }
.metadata dd { white-space: pre-wrap; font: 13px/1.55 var(--mono); }
.metadata dt:nth-last-of-type(1), .metadata dd:nth-last-of-type(1) { border-bottom: 0; }
.field {
  display: grid;
  grid-template-columns: minmax(140px, 25%) minmax(0, 1fr);
  gap: 16px;
  padding: 12px 0;
  border-bottom: 1px solid var(--line);
}
.field:last-child { border-bottom: 0; padding-bottom: 0; }
.field > dt {
  color: var(--muted);
  font: 13px/1.5 var(--mono);
  overflow-wrap: anywhere;
}
.field > dd { min-width: 0; margin: 0; overflow-wrap: anywhere; }
.field > dd > span { white-space: pre-wrap; unicode-bidi: isolate; }
.field > dd > .fields { padding: 0 0 0 16px; border-inline-start: 1px solid var(--line); }
.field > dd > .fields > .field:first-child { padding-top: 0; }
.items { list-style: none; padding: 0; margin: 0; counter-reset: item; }
.items > li {
  position: relative;
  min-width: 0;
  padding: 12px 16px 12px 48px;
  margin: 0 0 8px;
  border: 1px solid var(--line);
  border-radius: 8px;
  background: #f9fbf9;
  overflow-wrap: anywhere;
}
.items > li:last-child { margin-bottom: 0; }
.items > li::before {
  counter-increment: item;
  content: counter(item, decimal-leading-zero);
  position: absolute;
  top: 13px;
  left: 16px;
  color: var(--accent);
  font: 12px/1.5 var(--mono);
}
.items .field { grid-template-columns: minmax(96px, 24%) minmax(0, 1fr); }
.relation-route {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 8px;
  min-width: 0;
  overflow-wrap: anywhere;
  font: 13px/1.5 var(--mono);
}
.relation-route > span:first-child, .relation-route > span:last-child {
  color: var(--ink);
  font-weight: 500;
}
.route-arrow { color: var(--accent); }
.relation-confidence { margin: 8px 0 0; color: var(--muted); font: 12px/1.5 var(--mono); }
.items details { margin-top: 8px; }
.items details .fields { margin-top: 12px; border-top: 1px solid var(--line); }
.inspector code, .empty { color: var(--muted); }
.inspector code { font: 13px/1.55 var(--mono); }
.empty { margin: 16px 0 0; }
.warnings { margin: 16px 0 0; padding-inline-start: 20px; overflow-wrap: anywhere; }
.warnings li + li { margin-top: 12px; }
.evidence-note { color: var(--muted); margin: 16px 0; font-size: 13px; }
.evidence-note span { margin-inline-start: 8px; }
details { min-width: 0; margin-top: 16px; }
summary { cursor: pointer; color: var(--accent); font-size: 14px; font-weight: 500; }
summary:hover { text-decoration: underline; }
pre {
  margin: 16px 0 0;
  padding: 20px;
  border-radius: 8px;
  background: var(--ink);
  color: #e5ede9;
  font: 12px/1.65 var(--mono);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  tab-size: 2;
}
.print-json { display: none; }
@media (max-width: 1050px) {
  .metadata-grid, .evidence-grid { grid-template-columns: minmax(0, 1fr); gap: 0; }
  .content { padding-inline: 32px; }
}
@media (max-width: 780px) {
  .workspace { display: block; }
  .sidebar {
    position: static;
    display: flex;
    gap: 4px;
    padding: 12px 20px;
    overflow-x: auto;
    border-bottom: 1px solid var(--line);
  }
  .nav-heading { display: none; }
  .sidebar a { flex: 0 0 auto; gap: 8px; white-space: nowrap; }
  .content { border: 0; padding: 32px 24px 64px; }
}
@media (max-width: 540px) {
  .topbar-inner { min-height: 56px; padding-inline: 20px; }
  .topbar-note span, .sidebar a span { display: none; }
  .sidebar { padding: 8px 12px; }
  .content { padding: 28px 16px 48px; }
  .panel { padding: 20px 16px; }
  .field, .items .field { display: block; }
  .field > dt { margin-bottom: 4px; }
  .field > dd > .fields { margin-top: 8px; }
  .metadata { grid-template-columns: minmax(80px, 32%) minmax(0, 1fr); }
  .acceptance { padding: 16px; }
  pre { padding: 16px; }
}
@media (prefers-reduced-motion: reduce) {
  html { scroll-behavior: auto; }
}
@media print {
  @page { margin: 14mm; }
  :root { color-scheme: light; }
  body { background: #fff; color: #111; font-size: 12pt; }
  .topbar, .sidebar { display: none; }
  .workspace { display: block; min-height: 0; }
  .content { border: 0; padding: 0; background: #fff; }
  .panel, .acceptance { background: #fff; border-color: #aaa; break-inside: avoid-page; }
  .metadata-grid, .evidence-grid { display: block; }
  .section-heading > span { color: #444; }
  .field > dt, .metadata dt, .metadata dd, .inspector code { color: #222; font-size: 10pt; }
  .items > li { background: #fff; }
  pre { color: #111; background: #fff; border: 1px solid #aaa; font-size: 10pt; }
  #raw details, .items details { display: none; }
  .print-json { display: block; }
}
"""


def _json(value):
    return escape(json.dumps(value, ensure_ascii=False, indent=2), quote=True)


def _relation(item):
    """Use only reported labels for a compact relation; retain every field below."""
    if not isinstance(item, dict):
        return _inspect(item)
    source, target, relation = item.get('source'), item.get('target'), item.get('relation')
    if not (isinstance(source, dict) and isinstance(target, dict) and
            isinstance(source.get('label'), str) and
            isinstance(target.get('label'), str) and isinstance(relation, str)):
        return _inspect(item)
    parts = ['<div class="relation-route">']
    for index, label in enumerate((source['label'], relation, target['label'])):
        if index:
            parts.append('<span class="route-arrow">→</span>')
        parts.append('<span dir="auto">' + escape(label, quote=True) + '</span>')
    parts.append('</div>')
    if isinstance(item.get('confidence'), str):
        parts.append('<p class="relation-confidence">' +
                     escape(item['confidence'], quote=True) + '</p>')
    parts.append('<details><summary>Relation details / تفاصيل العلاقة</summary>' +
                 _inspect(item) + '</details>')
    return ''.join(parts)


def _inspect(value, key=None):
    """Display a value without turning any of its contents into markup."""
    if isinstance(value, dict):
        if not value:
            return '<code>{}</code>'
        return '<dl class="fields">' + ''.join(
            '<div class="field"><dt>' + escape(str(name), quote=True) +
            '</dt><dd>' + _inspect(item, key=name) + '</dd></div>'
            for name, item in value.items()
        ) + '</dl>'
    if isinstance(value, list):
        if not value:
            return '<code>[]</code>'
        return '<ol class="items">' + ''.join(
            '<li>' + (_relation(item) if key == 'code_relations' else _inspect(item)) +
            '</li>' for item in value
        ) + '</ol>'
    if isinstance(value, str):
        return '<span dir="auto">' + escape(value, quote=True) + '</span>'
    return '<code>' + _json(value) + '</code>'


def _inspect_result(result):
    if not isinstance(result, dict):
        return _inspect(result)
    # Put the selected record and its binding before larger relation collections.
    leading = [key for key in ('product', 'evidence') if key in result]
    order = leading + [key for key in result if key not in leading]
    return _inspect({key: result[key] for key in order})


def _identity(document, key):
    value = document.get(key)
    if key == 'map' and value is None and 'project' in document:
        # read/check/init/apply return a direct map summary, unlike queries.
        value = {field: document[field] for field in
                 ('project', 'revision', 'initialized', 'token', 'map_digest',
                  'checkout_id', 'counts') if field in document}
    if not isinstance(value, dict):
        return '<dl><dd>Not supplied</dd></dl>'
    return '<dl class="metadata">' + ''.join(
        '<dt>' + escape(str(name), quote=True) + '</dt><dd>' +
        (escape(item, quote=True) if isinstance(item, str) else _json(item)) +
        '</dd>' for name, item in value.items()
    ) + '</dl>'


def render_html(document: dict) -> str:
    """Render a query document as a self-contained HTML report without modifying it."""
    result = document.get('result')
    product = result.get('product') if isinstance(result, dict) else None
    title = product.get('title') if isinstance(product, dict) else None
    style_hash = base64.b64encode(hashlib.sha256(_CSS.encode('utf-8')).digest()).decode('ascii')
    policy = ("default-src 'none'; script-src 'none'; object-src 'none'; "
              "img-src 'none'; font-src 'none'; connect-src 'none'; "
              "base-uri 'none'; form-action 'none'; style-src 'sha256-" + style_hash + "'")
    sections = [
        '<!doctype html><html lang="en"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        '<meta http-equiv="Content-Security-Policy" content="' + escape(policy, quote=True) + '">',
        '<title>Feature Atlas report</title><style>', _CSS, '</style></head><body>',
        '<header class="topbar"><div class="topbar-inner"><span class="brand">Feature Atlas</span>',
        '<span class="topbar-note">Local report <span lang="ar" dir="rtl">تقرير محلي</span></span>',
        '</div></header>',
        '<div class="workspace"><nav class="sidebar" aria-label="Report sections">',
        '<p class="nav-heading">Inspect <span lang="ar" dir="rtl">فحص</span></p>',
    ]
    for anchor, english, arabic in _NAV:
        sections.append('<a href="#' + anchor + '">' + english +
                        ' <span lang="ar" dir="rtl">' + arabic + '</span></a>')
    sections.extend([
        '</nav><main class="content">',
        '<div class="intro"><p class="eyebrow">Inspect / <span lang="ar" dir="rtl">فحص</span></p>',
        '<h1>Feature Atlas report</h1>',
    ])
    if isinstance(title, str) and title:
        sections.append('<p class="focus-title"><span dir="auto">' +
                        escape(title, quote=True) + '</span></p>')
    sections.extend([
        '</div>',
        '<p class="acceptance"><strong>acceptance_not_proven</strong>: '
        'Structural evidence does not establish acceptance. '
        '<span lang="ar" dir="rtl">الدليل البنيوي لا يثبت القبول.</span></p>',
        '<section id="result" class="panel"><div class="section-heading">',
        '<h2>Result</h2><span lang="ar" dir="rtl">النتيجة</span></div>',
        '<div class="inspector">', _inspect_result(result), '</div></section>',
        '<div class="metadata-grid">',
    ])
    for title, key, arabic in (('Map identity', 'map', 'هوية الخريطة'),
                               ('Graph provenance', 'graph', 'مصدر الرسم')):
        sections.extend(['<section id="' + key + '" class="panel meta-panel">',
                         '<div class="section-heading"><h2>' + title +
                         '</h2><span lang="ar" dir="rtl">' + arabic + '</span></div>',
                         _identity(document, key), '</section>'])
    sections.extend(['</div>',
                     '<div class="evidence-grid">',
                     '<section id="warnings" class="panel"><div class="section-heading">',
                     '<h2>Warnings</h2><span lang="ar" dir="rtl">تنبيهات</span></div>'])
    warnings = document.get('warnings')
    if warnings:
        sections.append('<ul class="warnings">')
        for warning in warnings if isinstance(warnings, list) else [warnings]:
            sections.append('<li>' + escape(str(warning), quote=True) + '</li>')
        sections.append('</ul>')
    else:
        sections.append('<p class="empty">No warnings reported</p>')
    sections.extend(['</section><section id="test-evidence" class="panel">',
                     '<div class="section-heading"><h2>Test evidence</h2>',
                     '<span lang="ar" dir="rtl">أدلة الاختبار</span></div>'])
    tests = document.get('test_evidence')
    if tests is None and isinstance(result, dict):
        tests = result.get('test_evidence')
    if tests is not None:
        sections.append('<p class="evidence-note">Reported tests are not independently '
                        'verified or proof of acceptance. <span lang="ar" dir="rtl">'
                        'الاختبارات المبلغ عنها لا تثبت القبول.</span></p>')
        sections.append('<div class="inspector">' + _inspect(tests) + '</div>')
        sections.append('<details><summary>Test evidence JSON</summary><pre dir="ltr">' +
                        _json(tests) + '</pre></details>')
    else:
        sections.append('<p class="empty">No test evidence supplied</p>')
    sections.extend(['</section></div>',
                     '<section id="raw" class="panel raw-panel">',
                     '<div class="section-heading"><h2>Full document</h2>',
                     '<span lang="ar" dir="rtl">البيانات كاملة</span></div>',
                     '<details><summary>View complete JSON / عرض JSON كاملاً</summary>',
                     '<pre dir="ltr">', _json(document), '</pre></details>',
                     '<pre class="print-json" dir="ltr">', _json(document), '</pre>',
                     '</section></main></div></body></html>'])
    return ''.join(sections)
