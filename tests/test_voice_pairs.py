"""Voice pairs, tested with made-up text only. No network, no model.

Run:  python3 tests/test_voice_pairs.py
"""
import json
import os
import sys
import tempfile
import time
import types
import unittest

os.environ['DATA_DIR'] = tempfile.mkdtemp()
os.environ['ADMIN_KEY'] = 'test-key'
os.environ['ANTHROPIC_API_KEY'] = 'not-real'
os.environ['SEEDS_SCHEDULER'] = '0'
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

import app.server as s  # noqa: E402

H = {'X-Admin-Key': 'test-key'}


class Resp:
    def __init__(self, code):
        self.status_code = code


class VoicePairsTest(unittest.TestCase):
    def setUp(self):
        s.store_write('voice_pairs', {})
        s.FLIGHT_DECK_URL, s.FLIGHT_DECK_KEY = '', ''
        self.c = s.app.test_client()
        self.posted = []

    def save(self, draft, final, key='k1', tab='rambles'):
        r = self.c.post('/api/voice/pair', json={'draft': draft, 'final': final, 'key': key, 'tab': tab}, headers=H)
        time.sleep(0.05)
        return r.get_json()

    def test_kept_edit_is_stored(self):
        self.assertTrue(self.save('The app wrote this line.', 'He cut it to this.')['saved'])
        p = s.store_read('voice_pairs', {})['k1']
        self.assertEqual((p['draft'], p['final'], p['tab']), ('The app wrote this line.', 'He cut it to this.', 'rambles'))

    def test_nothing_stored_when_nothing_changed(self):
        self.assertFalse(self.save('Same words here.', '  Same   words here. ')['saved'])
        self.assertEqual(s.store_read('voice_pairs', {}), {})

    def test_same_piece_updates_in_place(self):
        self.save('Draft.', 'First edit.')
        self.save('Draft.', 'Second edit.')
        pairs = s.store_read('voice_pairs', {})
        self.assertEqual(len(pairs), 1)
        self.assertEqual(pairs['k1']['final'], 'Second edit.')

    def test_pairs_reach_every_linkedin_prompt_before_the_opening_rules(self):
        self.save('Drafted sentence about Sundays.', 'Kept sentence about Sundays.')
        tail = s.linkedin_tail()
        self.assertIn('Kept sentence about Sundays.', tail)
        self.assertLess(tail.index("LON'S OWN EDITS"), tail.index('THE OPENING — governs'))
        self.assertIn("LON'S OWN EDITS", s.linkedin_tail(refine=True))

    def test_no_pairs_means_no_block(self):
        self.assertNotIn("LON'S OWN EDITS", s.linkedin_tail())

    def test_only_newest_pairs_go_in_the_prompt(self):
        for i in range(8):
            pairs = s.store_read('voice_pairs', {})
            pairs[f'k{i}'] = {'key': f'k{i}', 'draft': f'draft {i}', 'final': f'final {i}',
                              'tab': 'notes', 'at': f'2026-12-{10 + i} 09:00:00'}
            s.store_write('voice_pairs', pairs)
        block = s.voice_pairs_block()
        self.assertIn('final 7', block)
        self.assertNotIn('final 2', block)

    def test_removed_pair_stops_guiding(self):
        self.save('Draft.', 'Edit he regrets.')
        self.assertEqual(self.c.delete('/api/voice/pairs/k1', headers=H).status_code, 200)
        self.assertNotIn('Edit he regrets.', s.linkedin_tail())

    def test_lesson_sent_once_per_piece(self):
        s.FLIGHT_DECK_URL, s.FLIGHT_DECK_KEY = 'https://deck.example', 'deck-key'
        def fake_post(url, headers=None, json=None, timeout=None):
            self.posted.append((url, headers, json))
            return Resp(200)
        s.requests.post = fake_post
        self.save('Draft.', 'First edit.')
        self.save('Draft.', 'Second edit.')
        self.assertEqual(len(self.posted), 1)
        url, headers, body = self.posted[0]
        self.assertTrue(url.endswith('/brain/api/voice/lesson'))
        self.assertEqual(headers['X-Api-Key'], 'deck-key')
        self.assertEqual((body['source'], body['key'], body['kind']), ('n40-writer', 'k1', 'linkedin'))

    def test_lesson_held_until_flight_deck_is_live(self):
        s.FLIGHT_DECK_URL, s.FLIGHT_DECK_KEY = 'https://deck.example', 'deck-key'
        codes = [404, 200]
        s.requests.post = lambda *a, **k: (self.posted.append(1), Resp(codes.pop(0)))[1]
        self.save('Draft.', 'Edit.', key='a')
        self.assertFalse(s.store_read('voice_pairs', {})['a']['sent'])
        self.save('Other draft.', 'Other edit.', key='b')
        pairs = s.store_read('voice_pairs', {})
        self.assertTrue(pairs['a']['sent'] or pairs['b']['sent'])

    def test_no_lesson_when_flight_deck_not_configured(self):
        s.requests.post = lambda *a, **k: self.fail('should not call the Flight Deck')
        self.save('Draft.', 'Edit.')

    def test_flight_deck_down_never_breaks_saving(self):
        s.FLIGHT_DECK_URL, s.FLIGHT_DECK_KEY = 'https://deck.example', 'deck-key'
        def boom(*a, **k):
            raise ConnectionError('unreachable')
        s.requests.post = boom
        self.assertTrue(self.save('Draft.', 'Edit.')['saved'])

    def test_admin_key_required(self):
        self.assertEqual(self.c.post('/api/voice/pair', json={}).status_code, 403)
        self.assertEqual(self.c.get('/api/voice/pairs').status_code, 403)
        self.assertEqual(self.c.delete('/api/voice/pairs/x').status_code, 403)


if __name__ == '__main__':
    unittest.main(verbosity=1)
