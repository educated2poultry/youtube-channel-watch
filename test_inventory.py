import json
import threading
import unittest
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from inventory import channel_filter, seconds, video_row, scan, InventoryError, Handler, ThreadingHTTPServer

CID = 'UC' + 'a' * 22

def video(vid, **extra):
    return dict(id=vid, snippet={'title': '=Test', 'publishedAt': '2026-01-01T00:00:00Z'}, status={'privacyStatus': 'public'}, contentDetails={'duration': 'PT2M'}, **extra)

class FakeAPI:
    def __init__(self, repeat=False):
        self.calls = []
        self.repeat = repeat
    def get(self, endpoint, **params):
        self.calls.append((endpoint, params))
        if endpoint == 'channels':
            return {'items': [{'id': CID, 'snippet': {'title': 'Test channel'}, 'contentDetails': {'relatedPlaylists': {'uploads': 'UUtest'}}}]}
        if endpoint == 'playlistItems':
            if 'pageToken' not in params:
                return {'items': [{'contentDetails': {'videoId': x}} for x in ['a', 'b', 'missing']], 'nextPageToken': 'two'}
            result = {'items': [{'contentDetails': {'videoId': x}} for x in ['a', 'c', 'private']]}
            if self.repeat:
                result['nextPageToken'] = 'two'
            return result
        return {'items': [dict(video(x), status={'privacyStatus': 'private' if x == 'private' else 'public'}) for x in params['id'].split(',') if x != 'missing']}

class InventoryTests(unittest.TestCase):
    def test_inputs(self):
        for text in [CID, 'https://www.youtube.com/channel/' + CID + '/videos']:
            self.assertEqual(channel_filter(text), {'id': CID})
        self.assertEqual(channel_filter('https://youtube.com/@hello/shorts?x=1'), {'forHandle': '@hello'})
        self.assertEqual(channel_filter('@hello'), {'forHandle': '@hello'})
        self.assertEqual(channel_filter('https://youtube.com/user/old'), {'forUsername': 'old'})
        for text in ['https://evil.test/@hello', 'https://youtube.com/c/custom', 'https://youtube.com/watch?v=x', 'garbage', 'https://youtube.com.evil.test/@hello']:
            with self.assertRaises(InventoryError): channel_filter(text)
    def test_duration_and_types(self):
        self.assertEqual(seconds('P1DT2H3M4S'), 93784)
        self.assertIsNone(seconds('bad'))
        self.assertEqual(video_row(video('a'), 'now')['type'], 'Shorts candidate')
        self.assertEqual(video_row(video('b', liveStreamingDetails={'actualEndTime': 'date'}), 'now')['type'], 'Livestream archive')
        self.assertIsNone(video_row(video('a'), 'now')['views'])
        self.assertEqual(video_row(video('a', statistics={'viewCount': '0'}), 'now')['views'], 0)
    def test_pagination_dedup_and_missing(self):
        api, events = FakeAPI(), []
        scan(api, '@hello', events.append)
        rows = [r for e in events if e['event'] == 'batch' for r in e['rows']]
        self.assertEqual([r['video_id'] for r in rows], ['a', 'b', 'c'])
        self.assertEqual(events[-1]['count'], 3)
        self.assertEqual(events[-1]['unavailable'], 2)
        self.assertEqual(api.calls[3][1]['pageToken'], 'two')
    def test_repeated_token(self):
        with self.assertRaises(InventoryError): scan(FakeAPI(True), '@hello', lambda e: None)
    def test_no_channel(self):
        class Empty:
            def get(self, *a, **kw): return {'items': []}
        with self.assertRaises(InventoryError): scan(Empty(), '@missing', lambda e: None)
    def test_local_server_guards_and_assets(self):
        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        server.address = f'127.0.0.1:{server.server_port}'
        server.token = 'test-token'
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = 'http://' + server.address
        try:
            for path in ['/', '/app.js', '/style.css', '/config']:
                with urlopen(base + path) as response: self.assertEqual(response.status, 200)
            for request in [Request(base, headers={'Host': 'evil.test'}), Request(base + '/scan', data=b'{}'), Request(base + '/scan', data=b'{}', headers={'X-Inventory-Token':'test-token','Origin':'https://evil.test'})]:
                with self.assertRaises(HTTPError) as caught: urlopen(request)
                self.assertEqual(caught.exception.code, 403)
            request = Request(base + '/scan', data=b'{}', headers={'X-Inventory-Token': 'test-token'})
            with self.assertRaises(HTTPError) as caught: urlopen(request)
            self.assertEqual(caught.exception.code, 400)
        finally:
            server.shutdown()
            server.server_close()

if __name__ == '__main__': unittest.main()
