"""Offline HTML report contracts. Run with: python3 -B -m unittest -v test_report_view"""
import base64
import hashlib
import json
from html import unescape
from html.parser import HTMLParser
import re
import unittest


class _Tags(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tags = []
        self.data = []

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, attrs))

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)

    def handle_data(self, data):
        self.data.append(data)


class ReportViewTests(unittest.TestCase):
    def test_report_shows_identity_provenance_result_and_acceptance_limit(self):
        from report_view import render_html

        document = {
            'map': {'project': 'demo', 'revision': 3, 'initialized': True,
                    'checkout_id': 'checkout-123', 'map_digest': 'digest-456',
                    'counts': {'features': 2}},
            'graph': {'indexed': True, 'engine': 'graphify', 'fingerprint': 'scope-789',
                      'cache': 'hit', 'nodes': 1, 'edges': 0},
            'result': {'product': {'id': 'booking', 'title': 'حجز موعد'},
                       'evidence': {'binding': 'recorded_file', 'file': 'src/booking.py'},
                       'acceptance_proven': False},
            'warnings': ['partial parse of booking.py'],
        }
        html = render_html(document)
        self.assertTrue(html.lower().startswith('<!doctype html>'))
        self.assertIn('Content-Security-Policy', html)
        for expected in ('Map identity', 'demo', 'checkout-123', 'digest-456',
                         'Graph provenance', 'graphify', 'scope-789', 'Result',
                         'حجز موعد', 'src/booking.py', 'Warnings',
                         'partial parse of booking.py', 'Test evidence',
                         'No test evidence supplied', 'acceptance_not_proven'):
            with self.subTest(expected=expected):
                self.assertIn(expected, html)

    def test_untrusted_fields_are_text_not_markup_or_external_resources(self):
        from report_view import render_html

        script = '\"\'><script src=\"https://evil.invalid/attack.js\">alert(1)</script>&'
        image = '<img src=\"https://evil.invalid/asset\" onerror=\"alert(1)\">'
        link = '<link href=\"https://evil.invalid/style.css\" rel=\"stylesheet\"/>'
        entity = '&lt;svg onload=alert(1)&gt;'
        document = {
            'map': {'project': script, image: 'safe'},
            'graph': {'engine': entity, 'fingerprint': image},
            'result': {'product': {'title': '</pre>' + script}, 'nested': [image, link]},
            'warnings': [script, image, entity, link],
        }
        output = render_html(document)
        parser = _Tags()
        parser.feed(output)
        parser.close()
        permitted = {'html', 'head', 'meta', 'title', 'style', 'body', 'header',
                     'nav', 'main', 'div', 'section', 'h1', 'h2', 'a', 'span',
                     'dl', 'dt', 'dd', 'pre', 'ul', 'ol', 'li', 'p', 'strong',
                     'code', 'details', 'summary'}
        attributes = {'lang', 'dir', 'charset', 'http-equiv', 'name', 'content',
                      'class', 'id', 'aria-label', 'href'}
        anchors = {'#result', '#map', '#graph', '#warnings', '#test-evidence', '#raw'}
        for tag, attrs in parser.tags:
            self.assertIn(tag, permitted)
            self.assertFalse(set(dict(attrs)) - attributes, (tag, attrs))
            for name, value in attrs:
                self.assertNotIn('evil.invalid', value or '')
                if name == 'href':
                    self.assertIn(value, anchors)
        self.assertIn(script, ''.join(parser.data))
        self.assertIn(entity, ''.join(parser.data))
        self.assertIn('&lt;script', output)
        self.assertIn('&quot;', output)
        self.assertIn('&#x27;', output)
        self.assertNotIn('<script', output.lower())
        self.assertNotIn('<img', output.lower())
        self.assertNotIn('<svg', output.lower())
        self.assertNotIn('<link', output.lower())

    def test_supplied_test_evidence_is_displayed_without_proving_acceptance(self):
        from report_view import render_html

        document = {'result': {'acceptance_proven': False},
                    'test_evidence': {
                        'provenance': 'imported_report_unverified',
                        'scope_fingerprint': 'scope-789', 'checkout_id': 'checkout-123',
                        'features': {'booking': [
                            {'test': 'booking <script>alert(1)</script>',
                             'status': 'passed', 'file': 'src/booking.py'}]}}}
        output = render_html(document)
        self.assertIn('booking &lt;script&gt;alert(1)&lt;/script&gt;', output)
        self.assertIn('imported_report_unverified', output)
        self.assertIn('acceptance_not_proven', output)
        self.assertNotIn('No test evidence supplied', output)
        self.assertNotIn('<script', output.lower())

    def test_missing_or_null_warnings_are_not_reported_as_evidence(self):
        from report_view import render_html

        for document in ({}, {'warnings': None}, {'warnings': []}):
            with self.subTest(document=document):
                output = render_html(document)
                self.assertIn('No warnings reported', output)
                self.assertIn('No test evidence supplied', output)
                self.assertIn('acceptance_not_proven', output)

    def test_map_and_graph_values_keep_json_types_and_unicode(self):
        from report_view import render_html

        output = render_html({'map': {'revision': 0, 'initialized': False,
                                      'counts': {'features': 0, 'anchors': None}},
                              'graph': {'indexed': False, 'scopes': ['src', 'مصدر']}})
        self.assertIn('<dt>initialized</dt><dd>false</dd>', output)
        self.assertIn('<dt>revision</dt><dd>0</dd>', output)
        self.assertIn('&quot;features&quot;: 0', output)
        self.assertIn('&quot;anchors&quot;: null', output)
        self.assertIn('مصدر', output)
        self.assertNotIn("'features'", output)

    def test_one_string_warning_is_one_warning_not_characters(self):
        from report_view import render_html

        output = render_html({'warnings': '<b>partial parse</b>'})
        self.assertIn('<li>&lt;b&gt;partial parse&lt;/b&gt;</li>', output)
        self.assertEqual(output.count('<li>'), 1)
        self.assertNotIn('<b>', output)

    def test_explicitly_empty_test_evidence_is_not_mislabeled_missing(self):
        from report_view import render_html

        for document in ({'test_evidence': {}, 'result': {}},
                         {'result': {'test_evidence': []}}):
            with self.subTest(document=document):
                output = render_html(document)
                self.assertNotIn('No test evidence supplied', output)
                self.assertIn('acceptance_not_proven', output)

    def test_nested_test_evidence_is_not_mislabeled_as_missing(self):
        from report_view import render_html

        output = render_html({'result': {'test_evidence': [
            {'name': 'integration', 'status': 'failed', 'details': 'missing call'}]}})
        self.assertIn('Test evidence', output)
        self.assertIn('missing call', output)
        self.assertNotIn('No test evidence supplied', output)
        self.assertIn('acceptance_not_proven', output)

    def test_direct_map_summary_from_read_has_identity_without_wrapped_map(self):
        from report_view import render_html

        summary = {'project': 'read-only-demo', 'revision': 4, 'initialized': True,
                   'token': 'write-token', 'map_digest': 'digest',
                   'checkout_id': 'checkout', 'counts': {'features': 3}}
        output = render_html(summary)
        self.assertIn('<h2>Map identity</h2>', output)
        self.assertIn('<dt>project</dt><dd>read-only-demo</dd>', output)
        self.assertIn('<dt>revision</dt><dd>4</dd>', output)
        self.assertIn('<dt>map_digest</dt><dd>digest</dd>', output)
        self.assertIn('<dt>token</dt><dd>write-token</dd>', output)
        self.assertIn('acceptance_not_proven', output)

    def test_command_inspector_navigates_the_real_booking_trace(self):
        from report_view import render_html

        # Fields and relations come from examples/booking (trace confirm-booking).
        document = {
            'map': {'project': 'atlas-demo', 'revision': 3},
            'graph': {'indexed': True, 'nodes': 4, 'edges': 5},
            'result': {
                'product': {'id': 'confirm-booking', 'title': 'تأكيد الحجز',
                            'status': 'source', 'source': 'src/booking.py'},
                'evidence': {'binding': 'recorded_file', 'file': 'src/booking.py'},
                'code_relations': [{'relation': 'calls',
                                    'source': {'label': 'confirm_booking()'},
                                    'target': {'label': 'send_notice()'}}],
                'acceptance_proven': False,
            },
            'warnings': [],
        }
        output = render_html(document)
        for anchor in ('result', 'map', 'graph', 'warnings', 'test-evidence', 'raw'):
            with self.subTest(anchor=anchor):
                self.assertIn(f'href="#{anchor}"', output)
                self.assertIn(f'id="{anchor}"', output)
        self.assertIn('lang="ar" dir="rtl"', output)
        self.assertIn('dir="auto">تأكيد الحجز', output)
        self.assertIn('النتيجة', output)
        self.assertIn('confirm_booking()', output)
        self.assertIn('send_notice()', output)
        self.assertIn('recorded_file', output)
        self.assertIn('acceptance_not_proven', output)
        self.assertIn('<details', output)
        self.assertIn('&quot;acceptance_proven&quot;: false', output)

    def test_booking_result_leads_with_product_and_compacts_real_code_relations(self):
        from report_view import render_html

        document = {'result': {
            'acceptance_proven': False,
            'code_relations': [{'relation': 'calls', 'confidence': 'EXTRACTED',
                                'source': {'label': 'confirm_booking()', 'file': 'src/booking.py'},
                                'target': {'label': 'send_notice()', 'file': 'src/notices.py'}}],
            'evidence': {'binding': 'recorded_file', 'file': 'src/booking.py'},
            'product': {'id': 'confirm-booking', 'title': 'تأكيد الحجز'},
        }}
        output = render_html(document)
        result = output.split('<section id="result"', 1)[1].split('</section>', 1)[0]
        self.assertLess(result.index('<dt>product</dt>'), result.index('<dt>code_relations</dt>'))
        self.assertLess(result.index('<dt>evidence</dt>'), result.index('<dt>code_relations</dt>'))
        self.assertIn('class="relation-route"', result)
        self.assertIn('confirm_booking()', result)
        self.assertIn('send_notice()', result)
        self.assertIn('calls', result)
        self.assertIn('EXTRACTED', result)
        self.assertIn('Relation details', result)
        self.assertIn('src/notices.py', output)

    def test_relation_with_identical_labels_keeps_both_endpoints(self):
        from report_view import render_html

        output = render_html({'result': {'code_relations': [
            {'relation': 'calls', 'source': {'label': 'same()'},
             'target': {'label': 'same()'}}]}})
        route = output.split('<div class="relation-route">', 1)[1].split('</div>', 1)[0]
        self.assertEqual(route.count('class="route-arrow"'), 2)
        self.assertEqual(route.count('same()'), 2)

    def test_print_view_contains_complete_json_even_when_inspector_is_collapsed(self):
        from report_view import render_html

        document = {'map': {'project': 'atlas-demo'},
                    'result': {'code_relations': [
                        {'source': {'label': 'confirm_booking()'},
                         'relation': 'calls', 'target': {'label': 'send_notice()'},
                         'confidence': 'EXTRACTED'}]},
                    'extra': {'<img onerror="x">': 'تأكيد <script> &amp;'}}
        output = render_html(document)
        printed = re.search(r'<pre class="print-json" dir="ltr">(.*?)</pre>', output,
                            re.DOTALL)
        if printed is None:
            self.fail('full JSON is missing from the print view')
        self.assertEqual(json.loads(unescape(printed.group(1))), document)
        css = re.search(r'<style>(.*?)</style>', output, re.DOTALL)
        if css is None:
            self.fail('print stylesheet is missing')
        self.assertIn('.print-json { display: none; }', css.group(1))
        self.assertIn('.print-json { display: block; }', css.group(1))

    def test_raw_json_is_ltr_while_reported_arabic_is_auto_direction(self):
        from report_view import render_html

        output = render_html({'result': {'product': {'title': 'تأكيد الحجز'},
                                         'file': 'src/booking.py'}})
        self.assertIn('<pre dir="ltr">', output)
        self.assertIn('<pre class="print-json" dir="ltr">', output)
        self.assertIn('<span dir="auto">تأكيد الحجز</span>', output)

    def test_offline_styles_are_hash_authorized_responsive_and_printable(self):
        from report_view import render_html

        output = render_html({'result': {'file': 'src/notices.py'}})
        css_match = re.search(r'<style>(.*?)</style>', output, flags=re.DOTALL)
        if css_match is None:
            self.fail('inline stylesheet is missing')
        css = css_match.group(1)
        digest = base64.b64encode(hashlib.sha256(css.encode('utf-8')).digest()).decode('ascii')
        parser = _Tags()
        parser.feed(output)
        csp = [dict(attrs)['content'] for tag, attrs in parser.tags
               if tag == 'meta' and dict(attrs).get('http-equiv') == 'Content-Security-Policy']
        self.assertEqual(len(csp), 1)
        for policy in ("default-src 'none'", "script-src 'none'", "object-src 'none'",
                       "base-uri 'none'", "style-src 'sha256-" + digest + "'"):
            self.assertIn(policy, csp[0])
        self.assertIn('@media (max-width:', css)
        self.assertIn('@media print', css)
        self.assertIn(':focus-visible', css)
        self.assertNotIn('unsafe-inline', csp[0])
        self.assertNotIn('<script', output.lower())
        self.assertNotIn('<link', output.lower())


if __name__ == '__main__':
    unittest.main()
