"""Daily seeds, tested with made-up calls only. No network, no model.

Run:  python3 tests/test_seeds.py
"""
import json
import os
import sys
import tempfile
import types
import unittest

os.environ['DATA_DIR'] = tempfile.mkdtemp()
os.environ['ADMIN_KEY'] = 'test-key'
os.environ['ANTHROPIC_API_KEY'] = 'not-real'
os.environ['SEEDS_SCHEDULER'] = '0'
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

import app.server as s  # noqa: E402

FILLER = ' '.join(['Lon: Tell me more about that. Pat: It has been a long road.'] * 200)


def meeting(rid, title, said, outside=1, minutes_text=FILLER):
    return {
        'recording_id': rid, 'title': title,
        'recording_start_time': '2026-12-10T15:00:00Z',
        'calendar_invitees': [{'is_external': True}] * outside + [{'is_external': False}],
        'transcript': [
            {'speaker': {'display_name': 'Pat Example'}, 'text': said},
            {'speaker': {'display_name': 'Lon Stroschein'}, 'text': minutes_text},
        ],
    }


def reply(payload):
    return types.SimpleNamespace(content=[types.SimpleNamespace(type='text', text=json.dumps(payload))])


class SeedsTest(unittest.TestCase):
    def setUp(self):
        s.store_write('seeds', {})
        s.store_write('seeds_used', [])
        s._seeds_state.update(building=False, error='', attempted='')
        s.FATHOM_API_KEY = 'fake'
        s.SEEDS_EVENT = False
        os.environ.pop('GOOGLE_DRIVE_TOKEN_JSON', None)
        s.get_client = lambda: object()
        self.model_calls = 0

    def fake_model(self, line_for):
        def fake(client, **kw):
            self.model_calls += 1
            title = kw['messages'][0]['content'].split('\n')[0]
            return reply({'first_name': 'Pat', 'candidates': line_for(title)})
        return fake

    def test_only_one_to_one_client_calls_are_used(self):
        self.assertTrue(s._is_client_one_to_one(meeting(1, 'Pat Example and Lon Stroschein', 'x')))
        for title in ['N.40 Leadership Meeting', 'N40 Insider Bi-Weekly Ramble',
                      '2027 Normal 40 Ranch Retreat Info Session',
                      'Joel Example & Lon Stroschein Pre-Insider Call',
                      'LS & JB - Vintage Land Partners']:
            self.assertFalse(s._is_client_one_to_one(meeting(1, title, 'x')), title)
        self.assertFalse(s._is_client_one_to_one(
            meeting(1, 'Joan Example & Lon Stroschein', 'x', outside=0)))

    def test_builds_seeds_and_only_quotes_real_lines(self):
        said = 'I got everything I asked for and I feel nothing about it.'
        s._fathom_page = lambda params: {'items': [
            meeting(1, 'Pat Example and Lon Stroschein', said),
            meeting(2, 'N.40 Leadership Meeting', 'internal talk'),
        ]}
        s.call_model = self.fake_model(lambda title: [
            {'line': 'I got everything and felt nothing.', 'question': 'Is this it?', 'angle': 'a'},
            {'line': said, 'question': 'Why do I feel nothing?', 'angle': 'b'},
        ])
        s.build_daily_seeds()
        seeds = s.store_read('seeds', {})['seeds']
        self.assertEqual(len(seeds), 1)
        # The first candidate was a paraphrase. Only the verbatim one may be shown.
        self.assertEqual(seeds[0]['line'], said)
        self.assertEqual(seeds[0]['question'], 'Why do I feel nothing?')
        self.assertEqual(seeds[0]['ramble_id'], '1')

    def test_a_call_is_never_offered_twice(self):
        said = 'I have never said this out loud to anyone.'
        s._fathom_page = lambda params: {'items': [meeting(7, 'Pat Example and Lon Stroschein', said)]}
        s.call_model = self.fake_model(lambda t: [{'line': said, 'question': 'Who can I tell?', 'angle': 'a'}])
        s.build_daily_seeds()
        self.assertIn('fathom:7', s.store_read('seeds_used', []))
        s._seeds_state['attempted'] = ''
        s.build_daily_seeds(force=True)
        self.assertEqual(self.model_calls, 1, 'the used call was sent to the model again')

    def test_builds_once_a_day(self):
        said = 'I have never said this out loud to anyone.'
        s._fathom_page = lambda params: {'items': [meeting(9, 'Pat Example and Lon Stroschein', said)]}
        s.call_model = self.fake_model(lambda t: [{'line': said, 'question': 'Who can I tell?', 'angle': 'a'}])
        s.build_daily_seeds()
        s.build_daily_seeds()
        self.assertEqual(self.model_calls, 1)

    def test_a_dry_morning_is_not_retried_on_every_page_load(self):
        s._fathom_page = lambda params: {'items': []}
        s.call_model = self.fake_model(lambda t: [])
        s.build_daily_seeds()
        c = s.app.test_client()
        for _ in range(3):
            r = c.get('/api/seeds/today', headers={'X-Admin-Key': 'test-key'}).get_json()
            self.assertFalse(r['building'])
        self.assertEqual(r['seeds'], [])

    def test_fathom_failure_does_not_break_the_page(self):
        def boom(params):
            raise RuntimeError('down')
        s._fathom_page = boom
        s.build_daily_seeds()
        r = s.app.test_client().get('/api/seeds/today', headers={'X-Admin-Key': 'test-key'})
        self.assertEqual(r.status_code, 200)
        self.assertIn('Fathom', r.get_json()['error'])

    def test_seeds_need_the_admin_key(self):
        c = s.app.test_client()
        self.assertEqual(c.get('/api/seeds/today').status_code, 403)
        self.assertEqual(c.post('/api/seeds/rebuild').status_code, 403)


if __name__ == '__main__':
    unittest.main(verbosity=1)
