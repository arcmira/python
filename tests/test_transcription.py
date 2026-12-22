import asyncio
import itertools
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from arcmira import Arcmira, AsyncArcmira, IngestDirectVideosQuoteBody
from arcmira.core.api_error import ApiError
from arcmira.errors import ForbiddenError, PaymentRequiredError
from arcmira.monitors import AddEntitiesRequestNamesItem
from arcmira.types.transcript_result import TranscriptResult_Pending, TranscriptResult_Ready

FIXTURES = json.loads((Path(__file__).parent / 'fixtures/transcription-responses.json').read_text())
PENDING = FIXTURES['pending_arcmira']['body']
REFUSED = FIXTURES['refused_quota']['body']
PAID_PLAN = FIXTURES['paid_plan_required']['body']
QUOTE = FIXTURES['quote_transcription']['body']
REQUEST = FIXTURES['list_transcriptions']['body']['requests'][0]
REFUNDED = {**FIXTURES['job_refunded']['body'], 'title': None}
ME = dict(user_id='usr_1', key_id='key_1', key_label='laptop', credential_kind='account_key', email_masked='z***@example.com', period_resets_at='2026-11-01T00:00:00Z', tier='ultra', scopes=['read'], rate_limit=60, recommendations_api_enabled=True, usage=dict(rows_used=1, rows_remaining=1, monthly_rows=1, current_spend_cents=0), settings=dict(transcripts=dict(quality='arcmira', language='en', timestamps=True)))

PAGE_CAP = 5
CURSOR = 'signed+/opaque==&cursor'
ENTITY = dict(id='ent_14', canonical_id='ent_14', name='Ramp', type='organization', is_canonical=True)
ENTITY_REF = dict(id='ent_14', name='Ramp', type='organization')
WINDOW = dict(after=None, before=None)
CALLS = []


def page(query, first, second):
    continued = 'cursor' in query
    return [second if continued else first], dict(has_more=not continued, next_cursor=None if continued else CURSOR)


def mention(video_id):
    return dict(id='men_' + video_id, entity=ENTITY_REF, media=dict(video_id=video_id), is_appearance=False, sentiment='neutral', start_seconds=0, end_seconds=20)


def monitor(id, body):
    return dict(id=id, name='Fixture', paused=body.get('paused', False), notify_emails=[], notify_webhook=False, notify_slack=False, created_at='2026-10-01T00:00:00Z', updated_at='2026-10-02T00:00:00Z', access='account', tracker_count=1)


def transcript(video_id, query):
    if video_id == 'pending0000':
        return 202, PENDING
    if video_id == 'quota000000':
        return 402, REFUSED
    if video_id == 'plan0000000':
        return 403, PAID_PLAN
    if query.get('quality') == ['youtube']:
        return 200, FIXTURES['get_transcript']['body']
    return 200, FIXTURES['arcmira_ready']['body']


def route(method, path, query, body):
    parts = path.strip('/').split('/')
    if method == 'GET' and path.endswith('/quote'):
        return 200, QUOTE
    if method == 'GET' and parts[:2] == ['v1', 'transcripts']:
        return transcript(parts[2], query)
    if method == 'GET' and path == '/v1/search':
        return 200, dict(
            query=query.get('q', [None])[0],
            limit=5,
            returned=1,
            filters=dict(channel_ids=[], entity_ids=[], about=[], by=[], kind=[]),
            window=WINDOW,
            chunks=[dict(
                id='chk_1',
                video_id='dQw4w9WgXcQ',
                channel_id='UC-test',
                source='arcmira',
                source_label='Arcmira',
                published_at='2026-12-01T00:00:00Z',
                text='GPU demand is accelerating.',
                start_seconds=10,
                watch_url='https://arcmira.com/watch?v=dQw4w9WgXcQ&t=10',
                score=0.95,
                match='phrase',
                line_start_seconds=10,
            )],
            as_of='2026-12-21T00:00:00Z',
            search_index=dict(state='live', missing_before=None),
            note='Fixture',
        )
    if method == 'GET' and path == '/v1/entities/resolve':
        best = dict(ENTITY_REF, match='exact')
        return 200, dict(query=query['q'][0], context=None, confidence='exact', best=best, suggested=None, ask=None, candidates=[best], note='Fixture')
    if method == 'GET' and path == '/v1/transcriptions':
        requests, more = page(query, REQUEST, REFUNDED)
        return 200, dict(requests=requests, **more)
    if method == 'GET' and path.endswith('/coverage'):
        return 200, dict(
            channel=dict(
                youtube_channel_id=parts[2],
                searchable_videos=12,
                indexed_through='2026-12-21T00:00:00Z',
                search_indexed_through='2026-12-21T00:00:00Z',
                source_mix=dict(arcmira=10, creator_captions=2, third_party_quick=0),
            ),
            note='Fixture',
        )
    if method == 'GET' and path.endswith('/videos'):
        episodes, more = page(query, *[dict(video_id=v, channel_id='UC-test', watch_url='https://arcmira.com/video/' + v) for v in ('video-1', 'video-2')])
        return 200, dict(channel=dict(youtube_channel_id='UC-test', name='Fixture'), episodes=episodes, returned=1, window=WINDOW, note='Fixture', **more)
    if method == 'GET' and path == '/v1/mentions':
        mentions, more = page(query, mention('video-1'), mention('video-2'))
        return 200, dict(mentions=mentions, entity=ENTITY, window=WINDOW, **more)
    if method == 'GET' and path == '/v1/recommendations':
        row = dict(id='com_1', entity=ENTITY_REF, media=dict(video_id='video-1'), confidence=0.9, speaker_role='host', start_seconds=10, end_seconds=40, **{'class': 'sponsored'})
        return 200, dict(recommendations=[row], entity=ENTITY, window=WINDOW, has_more=False, next_cursor=None)
    if method == 'GET' and path == '/v1/alerts':
        return 200, dict(
            since='2026-12-14T00:00:00Z',
            alerts=[dict(
                tracker=dict(id='trk_1', entity_name='Ramp', entity_type='organization', display_name='Ramp'),
                monitor=dict(id='mon_1', name='Fixture'),
                entity_id='ent_14',
                mention_ids=['men_1'],
                video_id='dQw4w9WgXcQ',
                video_title='TBPN',
                sent_at='2026-12-21T00:00:00Z',
            )],
            has_more=False,
        )
    if method == 'POST' and parts[:2] == ['v1', 'monitors'] and parts[3:] == ['rules']:
        return 200, dict(
            tracker=dict(
                id='trk_rule_1',
                entity_name='rule:1',
                entity_type='filter',
                kind='filter',
                display_name='New sponsors on TBPN',
                filters=body['rule'],
                paused=False,
                created_at='2026-12-21T00:00:00Z',
                monitor_id=parts[2],
                email_delivery_count=0,
                webhook_delivery_count=0,
                slack_delivery_count=0,
            ),
            rule=body['rule'],
            sentence='New sponsors on TBPN',
            plan='pro_plus',
        )
    if method == 'GET' and path == '/v1/lists':
        return 200, dict(lists=[dict(
            id='lst_00000000000000000000000000000001',
            name='Tech Podcasts',
            items=[],
            item_count=0,
            created_at='2026-12-21T00:00:00Z',
            updated_at='2026-12-21T00:00:00Z',
        )])
    if method == 'POST' and path == '/v1/lists':
        return 201, dict(list=dict(
            id='lst_00000000000000000000000000000001',
            name=body.get('name', 'Tech Podcasts'),
            items=[],
            item_count=0,
            created_at='2026-12-21T00:00:00Z',
            updated_at='2026-12-21T00:00:00Z',
        ))
    if method == 'POST' and path == '/v1/ingest/quote':
        return 200, dict(
            quote_id='iq_1',
            quote_token='tok_1',
            expires_at='2026-12-21T00:10:00Z',
            confirmable=True,
            scan_incomplete=False,
            truncated=False,
            quality=body.get('quality', 'arcmira'),
            rate=dict(credits=10, block_minutes=5),
            sources=[],
            credits=dict(unit='credits', total=20, from_plan=20, from_on_demand=0, shortfall=0),
            balance=dict(plan_remaining=600, on_demand_remaining=None),
            on_demand=dict(enabled=False, remaining_credits=None),
            eta_seconds=60,
            items=[],
            uncovered_slices=[],
            note='Ready to confirm.',
        )
    if method == 'POST' and path == '/v1/ingest/jobs':
        return 200, dict(
            job_id='ij_1',
            state='enqueued',
            mode=body.get('mode', 'all'),
            enqueued_items=1,
            enqueued_slices=0,
            enqueue_failures=0,
            replayed=False,
            credits=dict(reserved=20, settled=0, released=0),
        )
    if method == 'GET' and parts[:3] == ['v1', 'ingest', 'jobs']:
        return 200, dict(
            job_id=parts[3],
            state='running',
            created_at='2026-12-21T00:00:00Z',
            items=[],
            credits=dict(reserved=20, settled=0, released=0),
        )
    if method == 'POST' and parts[:2] == ['v1', 'monitors'] and parts[3:] == ['entities']:
        results = [dict(name=item['name'], type=item['type'], tracker_id='trk_' + str(index + 1), created=True, attached=True) for index, item in enumerate(body['names'])]
        return 200, dict(monitor_id=parts[2], results=results)
    if method == 'GET' and path == '/v1/me':
        return 200, dict(ME, account=dict(id='acc_1', name='Acme', kind='team', plan='ultra'), role='admin')
    if method == 'PATCH' and parts[:2] == ['v1', 'monitors']:
        return 200, dict(monitor=monitor(parts[2], body), message='Monitor updated.')
    return 404, dict(error=dict(type='not_found', code='not_found', message=f'No fixture for {method} {path}', doc_url='https://arcmira.com/docs/errors', request_id='fixture'))


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.answer()

    def do_POST(self):
        self.answer()

    def do_PATCH(self):
        self.answer()

    def answer(self):
        url = urlparse(self.path)
        query = parse_qs(url.query)
        raw = self.rfile.read(int(self.headers.get('Content-Length', 0))).decode()
        body = json.loads(raw) if raw else {}
        CALLS.append(dict(method=self.command, path=url.path, query=query, body=body))
        status, result = route(self.command, url.path, query, body)
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        if status == 202:
            self.send_header('Retry-After', str(result['job']['next_poll_seconds']))
        self.end_headers()
        self.wfile.write(json.dumps(result).encode())


def capped(pager):
    return list(itertools.islice(pager, PAGE_CAP))


class GeneratedClientTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f'http://127.0.0.1:{cls.server.server_port}'
        cls.client = Arcmira(api_key='local-test-key', base_url=cls.base, max_retries=0, timeout=5)

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()

    def calls_since(self, before, path):
        return [call for call in CALLS[before:] if call['path'] == path]

    def test_ready_read(self):
        before = len(CALLS)
        default_read = self.client.transcripts.with_raw_response.get('dQw4w9WgXcQ')
        self.assertEqual(default_read.status_code, 200)
        self.assertIsInstance(default_read.data, TranscriptResult_Ready)
        self.assertEqual(default_read.data.quality, 'arcmira')
        self.assertEqual(default_read.data.source, 'arcmira')
        self.assertEqual(default_read.data.base_language, 'en')
        self.assertEqual(default_read.data.translation_languages, ['en', 'es'])
        self.assertEqual(default_read.data.revision, FIXTURES['arcmira_ready']['body']['revision'])
        self.assertEqual(default_read.data.lines[0].text, FIXTURES['arcmira_ready']['body']['lines'][0]['text'])
        youtube = self.client.transcripts.get('dQw4w9WgXcQ', quality='youtube', max_chars=5000, fields='compact')
        self.assertIsInstance(youtube, TranscriptResult_Ready)
        self.assertEqual(youtube.quality, 'youtube')
        self.assertEqual(youtube.source, 'creator_captions')
        self.assertEqual(youtube.base_language, 'en')
        self.assertEqual(youtube.translation_languages, ['en', 'es'])
        sent = self.calls_since(before, '/v1/transcripts/dQw4w9WgXcQ')
        self.assertEqual(sent[1]['query'], {'quality': ['youtube'], 'max_chars': ['5000'], 'fields': ['compact']})

    def test_arcmira_pending_carries_the_job_and_retry_after(self):
        before = len(CALLS)
        pending = self.client.transcripts.with_raw_response.get('pending0000', quality='arcmira')
        self.assertEqual(pending.status_code, 202)
        self.assertIsInstance(pending.data, TranscriptResult_Pending)
        self.assertEqual(pending.data.quality, 'arcmira')
        self.assertEqual(pending.data.job.id, PENDING['job']['id'])
        self.assertEqual(pending.data.job.next_poll_seconds, PENDING['job']['next_poll_seconds'])
        self.assertEqual(pending.headers['retry-after'], str(PENDING['job']['next_poll_seconds']))
        sent = self.calls_since(before, '/v1/transcripts/pending0000')
        self.assertEqual([(call['method'], call['query']) for call in sent], [('GET', {'quality': ['arcmira']})])

    def test_arcmira_refusals_are_typed_errors_with_the_quote(self):
        for video_id, error_type, fixture in (('quota000000', PaymentRequiredError, REFUSED), ('plan0000000', ForbiddenError, PAID_PLAN)):
            with self.subTest(code=fixture['error']['code']):
                with self.assertRaises(error_type) as caught:
                    self.client.transcripts.get(video_id, quality='arcmira')
                error = caught.exception.body.error
                expected = fixture['error']
                self.assertIsInstance(caught.exception, ApiError)
                self.assertEqual((error.type, error.code, error.gate), (expected['type'], expected['code'], expected['gate']))
                self.assertEqual(error.unlock.tier, expected['unlock']['tier'])
                quote = error.details.quote
                self.assertEqual(quote.blocks, expected['details']['quote']['blocks'])
                self.assertEqual(quote.credits, expected['details']['quote']['credits'])
                self.assertEqual(quote.rows, expected['details']['quote']['rows'])
                self.assertEqual(quote.charge.amount, expected['details']['quote']['charge']['amount'])
                self.assertEqual(quote.max_on_demand_cents, expected['details']['quote']['max_on_demand_cents'])
                self.assertEqual(str(caught.exception), f"{caught.exception.status_code} {expected['code']}: {expected['message']}")

    def test_resolve_with_best_and_no_suggestion(self):
        before = len(CALLS)
        match = self.client.entities.resolve(q='Ramp', type='organization')
        self.assertEqual(self.calls_since(before, '/v1/entities/resolve')[0]['query'], {'q': ['Ramp'], 'type': ['organization']})
        self.assertEqual(match.best.id, 'ent_14')
        self.assertIsNone(match.suggested)

    def test_quote_passes_through(self):
        quote = self.client.transcripts.quote('dQw4w9WgXcQ')
        self.assertEqual(quote.quote.blocks, QUOTE['quote']['blocks'])
        self.assertEqual(quote.quote.half_price_blocks, QUOTE['quote']['half_price_blocks'])
        self.assertEqual(quote.quote.credits, QUOTE['quote']['credits'])
        self.assertEqual(quote.quote.rows, QUOTE['quote']['rows'])
        self.assertEqual(quote.charge.amount, QUOTE['charge']['amount'])
        self.assertEqual(quote.max_on_demand_cents, QUOTE['max_on_demand_cents'])

    def test_search_source_arcmira_and_channel_source_mix(self):
        before = len(CALLS)
        hits = self.client.transcripts.search(q='GPU demand', source='arcmira', fields='compact')
        self.assertEqual(hits.chunks[0].source, 'arcmira')
        self.assertEqual(self.calls_since(before, '/v1/search')[0]['query'], {'q': ['GPU demand'], 'source': ['arcmira'], 'fields': ['compact']})
        coverage = self.client.channels.coverage('UC-test')
        self.assertEqual(coverage.channel.source_mix.arcmira, 10)
        self.assertEqual(coverage.channel.source_mix.creator_captions, 2)

    def test_expanded_v1_alerts_rules_lists_and_ingest(self):
        alerts = self.client.alerts.list(limit=10)
        self.assertEqual(len(alerts.alerts), 1)
        self.assertEqual(alerts.alerts[0].video_id, 'dQw4w9WgXcQ')
        rule = self.client.monitors.rules.add(
            'mon_1',
            rule={'v': 1, 'subject': {'types': ['organization']}, 'rows': [{'field': 'kind', 'op': 'in', 'value': ['ad_read']}]},
        )
        self.assertEqual(rule.tracker.kind, 'filter')
        self.assertEqual(rule.plan, 'pro_plus')
        listed = self.client.lists.list()
        self.assertEqual(listed.lists[0].name, 'Tech Podcasts')
        created_list = self.client.lists.create(name='AI Shows')
        self.assertEqual(created_list.list_.name, 'AI Shows')
        quoted = self.client.ingest.quote(request=IngestDirectVideosQuoteBody(videos=['dQw4w9WgXcQ'], quality='arcmira'))
        self.assertEqual((quoted.quote_id, quoted.quality, quoted.rate.credits, quoted.rate.block_minutes), ('iq_1', 'arcmira', 10, 5))
        created_job = self.client.ingest.jobs.create(quote_id=quoted.quote_id, quote_token=quoted.quote_token, idempotency_key='idem-1')
        self.assertEqual((created_job.job_id, created_job.state), ('ij_1', 'enqueued'))
        job_status = self.client.ingest.jobs.get(created_job.job_id)
        self.assertEqual((job_status.job_id, job_status.state, job_status.credits.reserved), ('ij_1', 'running', 20))

    def test_pagers_follow_the_opaque_cursor(self):
        cases = (
            ('/v1/transcriptions', lambda: self.client.transcripts.list_requests(limit=1), lambda row: row.id, [REQUEST['id'], REFUNDED['id']]),
            ('/v1/channels/UC-test/videos', lambda: self.client.channels.videos.list('UC-test', limit=1), lambda row: row.video_id, ['video-1', 'video-2']),
            ('/v1/mentions', lambda: self.client.mentions.list(entity_id='ent_14', limit=1), lambda row: row.media.video_id, ['video-1', 'video-2']),
        )
        for path, pager, key, expected in cases:
            with self.subTest(path=path):
                before = len(CALLS)
                self.assertEqual([key(row) for row in capped(pager())], expected)
                continued = [call['query'] for call in self.calls_since(before, path) if 'cursor' in call['query']]
                self.assertEqual(len(continued), 1)
                self.assertEqual(continued[0]['cursor'], [CURSOR])
                self.assertEqual(continued[0]['limit'], ['1'])

    def test_refunded_request_row_parses(self):
        rows = capped(self.client.transcripts.list_requests(limit=1))
        self.assertEqual([row.state for row in rows], ['pending', 'refunded'])

    def test_mentions_send_entity_id_and_the_half_open_window(self):
        before = len(CALLS)
        rows = capped(self.client.mentions.list(entity_id='ent_14', channel_id='UC-test', after='2026-09-01', before='2026-09-02'))
        self.assertEqual(len(rows), 2)
        first = self.calls_since(before, '/v1/mentions')[0]['query']
        self.assertEqual(first, {'entity_id': ['ent_14'], 'channel_id': ['UC-test'], 'after': ['2026-09-01'], 'before': ['2026-09-02']})

    def test_recommendations_send_class(self):
        before = len(CALLS)
        rows = capped(self.client.recommendations.list(entity_id='ent_14', class_='sponsored'))
        self.assertEqual([row.class_ for row in rows], ['sponsored'])
        query = self.calls_since(before, '/v1/recommendations')[0]['query']
        self.assertEqual(query, {'entity_id': ['ent_14'], 'class': ['sponsored']})

    def test_monitor_entities_follow_an_exact_name(self):
        before = len(CALLS)
        added = self.client.monitors.entities.add('mon_1', names=[AddEntitiesRequestNamesItem(name='Ramp', type='organization')])
        self.assertEqual(self.calls_since(before, '/v1/monitors/mon_1/entities')[0]['body'], {'names': [{'name': 'Ramp', 'type': 'organization'}]})
        self.assertEqual([(row.name, row.attached) for row in added.results], [('Ramp', True)])
        self.assertFalse(hasattr(self.client.trackers, 'create'))

    def test_me_names_the_account_and_the_role(self):
        me = self.client.me.get()
        self.assertEqual((me.account.name, me.account.kind, me.role), ('Acme', 'team', 'admin'))

    def test_monitors_update_sends_paused(self):
        before = len(CALLS)
        updated = self.client.monitors.update('mon_1', paused=True)
        self.assertEqual(self.calls_since(before, '/v1/monitors/mon_1')[0]['body'], {'paused': True})
        self.assertTrue(updated.monitor.paused)

    def test_async_read_and_pagination(self):
        async def run():
            client = AsyncArcmira(api_key='local-test-key', base_url=self.base, max_retries=0, timeout=5)
            ready = await client.transcripts.get('dQw4w9WgXcQ')
            self.assertIsInstance(ready, TranscriptResult_Ready)
            self.assertEqual(ready.quality, 'arcmira')
            pending = await client.transcripts.with_raw_response.get('pending0000', quality='arcmira')
            self.assertEqual(pending.status_code, 202)
            self.assertIsInstance(pending.data, TranscriptResult_Pending)
            self.assertEqual(pending.headers['retry-after'], str(PENDING['job']['next_poll_seconds']))
            with self.assertRaises(PaymentRequiredError) as caught:
                await client.transcripts.get('quota000000', quality='arcmira')
            self.assertEqual(caught.exception.body.error.details.quote.credits, REFUSED['error']['details']['quote']['credits'])
            rows = []
            async for row in await client.mentions.list(entity_id='ent_14', limit=1):
                rows.append(row.media.video_id)
                if len(rows) >= PAGE_CAP:
                    break
            self.assertEqual(rows, ['video-1', 'video-2'])
        asyncio.run(run())


if __name__ == '__main__':
    unittest.main()
