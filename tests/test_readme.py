from datetime import datetime, timezone
import contextlib
import io
import json
import re
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from arcmira import Arcmira

ROOT = Path(__file__).resolve().parents[1]
RESPONSES = json.loads((ROOT / 'tests/fixtures/readme-responses.json').read_text())


class FixedDatetime(datetime):
    @classmethod
    def now(cls, tz=None):
        return cls(2026, 10, 17, 12, tzinfo=timezone.utc)


class ReadmeTests(unittest.TestCase):
    def test_examples_return_quotes_transcript_and_attached_tracker(self):
        requests = []
        routes = {
            ('GET', '/v1/search'): 'search',
            ('GET', '/v1/transcripts/dQw4w9WgXcQ'): 'get_transcript',
            ('POST', '/v1/monitors'): 'create_monitor',
            ('POST', '/v1/monitors/mon_2/entities'): 'add_entities',
        }
        def respond(request):
            requests.append(request)
            return httpx.Response(200, json=RESPONSES[routes[(request.method, request.url.path)]])
        with httpx.Client(transport=httpx.MockTransport(respond)) as http:
            client = Arcmira(api_key='fixture-key', httpx_client=http, max_retries=0)
            output = io.StringIO()
            examples = re.findall(r'```python\n(.*?)```', (ROOT / 'README.md').read_text(), re.S)
            self.assertEqual(len(examples), 3)
            with patch('arcmira.Arcmira', return_value=client), patch('datetime.datetime', FixedDatetime), contextlib.redirect_stdout(output):
                for code in examples:
                    exec(compile(code, 'README.md', 'exec'), {})
        printed = output.getvalue().splitlines()
        self.assertIn('TSMC on air', printed)
        self.assertIn('Watch:      https://arcmira.com/watch?v=dQw4w9WgXcQ&t=1', printed)
        self.assertIn('0.0 Welcome back to the show.', printed)
        self.assertIn('trk_200', printed)
        self.assertEqual([(r.method, r.url.path) for r in requests], list(routes))
        self.assertEqual(dict(requests[0].url.params), dict(q='GPU demand', after='2026-08-18T12:00:00+00:00', before='2026-10-17T12:00:00+00:00', limit='20'))
        self.assertEqual(json.loads(requests[2].content), dict(name='Company watch', notify_frequency='realtime', notify_emails=['you@example.com']))
        self.assertEqual(json.loads(requests[3].content), dict(names=[dict(name='PlanetScale', type='organization')]))
        self.assertTrue(all(r.headers['Authorization'] == 'Bearer fixture-key' for r in requests))

    def test_search_exposes_match_and_nullable_line_timestamp(self):
        for seconds in (1, None):
            with self.subTest(seconds=seconds):
                body = json.loads(json.dumps(RESPONSES['search']))
                body['chunks'][0]['line_start_seconds'] = seconds
                with httpx.Client(transport=httpx.MockTransport(
                    lambda request: httpx.Response(200, json=body)
                )) as http:
                    client = Arcmira(api_key='fixture-key', httpx_client=http, max_retries=0)
                    hit = client.transcripts.search(q='GPU demand', limit=20).chunks[0]
                    self.assertEqual(hit.match, 'phrase')
                    self.assertEqual(hit.line_start_seconds, seconds)

    def test_supplier_comparison_resolves_speaker_and_searches_both_windows(self):
        requests = []
        def respond(request):
            requests.append(request)
            name = 'resolve_entity' if request.url.path == '/v1/entities/resolve' else 'search'
            return httpx.Response(200, json=RESPONSES[name])
        section = (ROOT / 'GUIDE.md').read_text().split("## Compare a speaker's comments over time\n")[1].split('\n## ')[0]
        code = re.search(r'```python\n(.*?)```', section, re.S).group(1)
        output = io.StringIO()
        with httpx.Client(transport=httpx.MockTransport(respond)) as http:
            client = Arcmira(api_key='fixture-key', httpx_client=http, max_retries=0)
            with patch('arcmira.Arcmira', return_value=client), patch('datetime.datetime', FixedDatetime), contextlib.redirect_stdout(output):
                exec(compile(code, 'GUIDE.md', 'exec'), {})
        self.assertEqual([(r.method, r.url.path) for r in requests], [
            ('GET', '/v1/entities/resolve'), *[('GET', '/v1/search')] * 6,
        ])
        self.assertEqual(dict(requests[0].url.params), dict(
            q='Jensen Huang', type='person', context='NVIDIA CEO',
        ))
        expected = []
        for after, before in [
            ('2026-08-18T12:00:00+00:00', '2026-09-17T12:00:00+00:00'),
            ('2026-09-17T12:00:00+00:00', '2026-10-17T12:00:00+00:00'),
        ]:
            for query in ['TSMC', 'GPU demand', 'capacity']:
                expected.append(dict(q=query, by='ent_14', after=after, before=before, limit='20'))
        self.assertEqual([dict(r.url.params) for r in requests[1:]], expected)
        self.assertEqual(output.getvalue().count('TSMC on air'), 6)
        self.assertEqual(output.getvalue().count('https://arcmira.com/watch?v=dQw4w9WgXcQ&t=1'), 6)

    def test_docs_use_canonical_arcmira_transcript_copy(self):
        for name in ('README.md', 'GUIDE.md', 'llms.txt'):
            text = (ROOT / name).read_text()
            self.assertNotIn('Arcmira Premium', text, name)
            self.assertNotIn('Premium transcript', text, name)
            self.assertNotIn('quality="premium"', text, name)
            self.assertNotIn('quality="captions"', text, name)
