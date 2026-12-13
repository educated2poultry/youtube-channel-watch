import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from watch import Monitor, channel_url, listing, probe, normalized


def row(vid='abcdefghijk', title='Artist - Song'):
    return dict(video_id=vid, title=title, url='https://www.youtube.com/watch?v='+vid)


def snap(rows):
    return dict(title='Test', rows=rows, collected_at='2026-12-13T00:00:00+00:00')

class WatchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name)/'watch.json'
        self.fresh = snap([row(), row('lmnopqrstuv', 'Other song')])
        self.monitor = Monitor(self.path, lambda url: self.fresh, lambda url: ('unknown', 'Inconclusive'))
        self.monitor.add('@test', self.fresh, 6)
    def tearDown(self):
        self.temp.cleanup()
    def test_no_alert_on_first_missing_then_alert_and_dedup(self):
        self.fresh = snap([row('lmnopqrstuv', 'Other song')])
        self.monitor.run(True)
        self.assertEqual(len(self.monitor.state['alerts']), 0)
        self.monitor.run(True)
        self.assertEqual(len(self.monitor.state['alerts']), 1)
        self.assertEqual(self.monitor.state['alerts'][0]['outcome'], 'unknown')
        self.monitor.run(True)
        self.assertEqual(len(self.monitor.state['alerts']), 1)
    def test_empty_and_failed_checks_do_not_remove_baseline(self):
        self.fresh = snap([])
        self.monitor.run(True)
        self.assertEqual(len(self.monitor.state['alerts']), 0)
        self.assertEqual(self.monitor.state['channels'][channel_url('@test')]['missing'], {})
        self.assertIn('inconclusive', self.monitor.state['channels'][channel_url('@test')]['status'])
    def test_accessible_direct_link_does_not_alert(self):
        self.fresh = snap([row('lmnopqrstuv', 'Other song')])
        self.monitor.check = lambda url: ('available', 'ok')
        self.monitor.run(True); self.monitor.run(True)
        self.assertEqual(self.monitor.state['alerts'], [])
    def test_persistence_pause_and_title_matches(self):
        self.monitor.add('@mine', snap([row('12345678901')]), 12)
        self.monitor.toggle(channel_url('@mine'))
        self.fresh = snap([row('lmnopqrstuv', 'Other song')])
        self.monitor.run(True); self.monitor.run(True)
        restored = Monitor(self.path)
        self.assertEqual(len(restored.state['alerts']), 1)
        self.assertEqual(len(restored.state['alerts'][0]['matches']), 1)
        self.assertFalse(restored.state['channels'][channel_url('@mine')]['enabled'])
    def test_reappearance_resets_missing(self):
        self.fresh = snap([row('lmnopqrstuv', 'Other song')])
        self.monitor.run(True)
        self.fresh = snap([row(), row('lmnopqrstuv')]); self.monitor.run(True)
        self.assertEqual(self.monitor.state['channels'][channel_url('@test')]['missing'], {})
    def test_nested_tabs_and_unknown_dates(self):
        with patch('watch.extract', return_value={'title':'Channel','entries':[{'entries':[{'id':'abcdefghijk','title':'Song','duration':100,'view_count':0}]}]}):
            data = listing('@test')
        self.assertEqual(data['rows'][0]['type'], 'Shorts candidate')
        self.assertEqual(data['rows'][0]['published_at'], '')
        self.assertEqual(data['rows'][0]['views'], 0)
    def test_blocking_not_treated_as_private(self):
        with patch('watch.extract', side_effect=RuntimeError('Sign in to confirm you are not a bot')):
            self.assertEqual(probe(row()['url'])[0], 'unknown')
        with patch('watch.extract', side_effect=RuntimeError('Private video')):
            self.assertEqual(probe(row()['url'])[0], 'unavailable')
    def test_duplicates_and_corrupt_state(self):
        with self.assertRaises(ValueError): self.monitor.add('@test', self.fresh, 6)
        self.path.write_text('broken')
        restored = Monitor(self.path)
        self.assertTrue(restored.load_error)
        with self.assertRaises(ValueError): restored.save()
        self.assertEqual(self.path.read_text(), 'broken')
    def test_no_key_http_scan_and_watch_save(self):
        import threading
        from urllib.request import Request, urlopen
        from inventory import Handler, ThreadingHTTPServer
        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        server.address = f'127.0.0.1:{server.server_port}'
        server.token = 'local-test'
        server.monitor = self.monitor
        server.snapshots = {}
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        def post(path, body):
            request = Request('http://' + server.address + path, data=json.dumps(body).encode(),
                headers={'X-Inventory-Token': 'local-test', 'Content-Type': 'application/json'})
            with urlopen(request) as response:
                return response.read().decode()
        try:
            with patch('inventory.listing', return_value=self.fresh):
                events = [json.loads(line) for line in post('/scan', {'channel':'@new', 'mode':'nokey'}).splitlines()]
            self.assertEqual(events[-1]['event'], 'done')
            self.assertEqual(events[-1]['mode'], 'nokey')
            self.assertTrue(json.loads(post('/watch/add', {'channel':'@new', 'hours':6}))['ok'])
            self.assertIn(channel_url('@new'), self.monitor.state['channels'])
        finally:
            server.shutdown(); server.server_close()

    def test_normalization_and_channel(self):
        self.assertEqual(normalized('Artist — Song!'), normalized('ARTIST - SONG'))
        self.assertEqual(channel_url('https://youtube.com/@hello/shorts'), 'https://www.youtube.com/@hello')

if __name__ == '__main__': unittest.main()
