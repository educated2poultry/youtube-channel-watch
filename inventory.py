#!/usr/bin/env python3
"""Local YouTube public inventory; Python standard library only."""
import argparse
import fcntl
import json
import os
import re
import secrets
import time
import threading
from watch import Monitor, listing, channel_url
import webbrowser
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import unquote, urlencode, urlparse
from urllib.request import Request, urlopen

BASE = 'https://www.googleapis.com/youtube/v3/'
FIELDS = ['title', 'url', 'published_at', 'views', 'type', 'duration_seconds', 'video_id', 'description', 'collected_at']

class InventoryError(Exception):
    pass

def channel_filter(value):
    value = value.strip()
    if re.fullmatch(r'UC[\w-]{22}', value, re.ASCII):
        return {'id': value}
    if value.startswith('@') and len(value) > 1 and not any(c in value for c in '/?# '):
        return {'forHandle': value}
    if '://' not in value:
        value = 'https://' + value
    parsed = urlparse(value)
    if parsed.scheme not in ('http', 'https') or parsed.hostname not in ('youtube.com', 'www.youtube.com', 'm.youtube.com'):
        raise InventoryError('Enter a YouTube channel URL, @handle, or UC channel ID.')
    parts = [unquote(p) for p in parsed.path.split('/') if p]
    if parts and parts[0].startswith('@'):
        return channel_filter(parts[0])
    if len(parts) >= 2 and parts[0] == 'channel':
        return channel_filter(parts[1])
    if len(parts) >= 2 and parts[0] == 'user':
        return {'forUsername': parts[1]}
    raise InventoryError('For legacy /c/ or custom URLs, copy the channel’s current @handle URL or UC channel ID.')

def seconds(duration):
    match = re.fullmatch(r'P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?)?', duration)
    return int(sum(float(v or 0) * n for v, n in zip(match.groups(), (86400, 3600, 60, 1)))) if match else None

def video_row(video, collected):
    snippet = video.get('snippet', {})
    live = video.get('liveStreamingDetails', {})
    duration = seconds(video.get('contentDetails', {}).get('duration', ''))
    if live.get('actualEndTime'):
        kind = 'Livestream archive'
    elif snippet.get('liveBroadcastContent') == 'live':
        kind = 'Live now'
    elif snippet.get('liveBroadcastContent') == 'upcoming':
        kind = 'Upcoming'
    elif live.get('actualStartTime'):
        kind = 'Live / archive (unconfirmed)'
    elif duration is not None and 0 < duration <= 180:
        kind = 'Shorts candidate'
    else:
        kind = 'Video'
    vid = video['id']
    views = video.get('statistics', {}).get('viewCount')
    return dict(title=snippet.get('title', ''), url='https://www.youtube.com/watch?v=' + vid,
                published_at=snippet.get('publishedAt', ''), views=int(views) if views is not None else None,
                type=kind, duration_seconds=duration, video_id=vid,
                description=snippet.get('description', ''), collected_at=collected)

class YouTube:
    def __init__(self, key):
        self.key = key

    def get(self, endpoint, **params):
        url = BASE + endpoint + '?' + urlencode(params)
        for attempt in range(4):
            try:
                request = Request(url, headers={'X-Goog-Api-Key': self.key, 'Accept': 'application/json'})
                with urlopen(request, timeout=30) as response:
                    return json.load(response)
            except HTTPError as error:
                if error.code in (429, 500, 502, 503, 504) and attempt < 3:
                    time.sleep(2 ** attempt)
                    continue
                try:
                    detail = json.loads(error.read()).get('error', {})
                    reason = detail.get('errors', [{}])[0].get('reason', '')
                except (ValueError, IndexError):
                    reason = ''
                guidance = {
                    'quotaExceeded': 'Daily API quota exhausted. Try again after your quota resets.',
                    'keyInvalid': 'The API key is invalid. Check your Google Cloud credentials.',
                    'accessNotConfigured': 'Enable YouTube Data API v3 in the key’s Google Cloud project.',
                    'playlistNotFound': 'The public uploads playlist is unavailable.',
                }.get(reason, 'Check that YouTube Data API v3 is enabled and your key restrictions permit this Mac.')
                raise InventoryError(f'YouTube API error {error.code} ({reason or "request rejected"}). {guidance}') from None
            except (URLError, TimeoutError, OSError):
                if attempt < 3:
                    time.sleep(2 ** attempt)
                    continue
                raise InventoryError('Could not reach YouTube. Check your internet connection and try again.') from None

def scan(client, channel, emit):
    result = client.get('channels', part='snippet,contentDetails', **channel_filter(channel))
    if not result.get('items'):
        raise InventoryError('Channel not found. Check its handle or channel ID.')
    item = result['items'][0]
    playlist = item.get('contentDetails', {}).get('relatedPlaylists', {}).get('uploads')
    if not playlist:
        raise InventoryError('This channel has no accessible uploads playlist.')
    emit({'event': 'channel', 'title': item['snippet']['title'], 'id': item['id']})
    seen, tokens = set(), set()
    token, count, unavailable = '', 0, 0
    collected = datetime.now(timezone.utc).isoformat()
    while True:
        params = dict(part='contentDetails', playlistId=playlist, maxResults=50)
        if token:
            params['pageToken'] = token
        page = client.get('playlistItems', **params)
        ids = []
        for entry in page.get('items', []):
            vid = entry.get('contentDetails', {}).get('videoId')
            if vid and vid not in seen:
                seen.add(vid)
                ids.append(vid)
        rows = []
        if ids:
            videos = client.get('videos', part='snippet,contentDetails,statistics,liveStreamingDetails,status', id=','.join(ids))
            public = [v for v in videos.get('items', []) if v.get('status', {}).get('privacyStatus') == 'public']
            rows = [video_row(v, collected) for v in public]
            unavailable += len(ids) - len(rows)
            count += len(rows)
        emit({'event': 'batch', 'rows': rows, 'count': count, 'unavailable': unavailable})
        token = page.get('nextPageToken', '')
        if not token:
            break
        if token in tokens:
            raise InventoryError('YouTube repeated a page token. Scan stopped; results are partial.')
        tokens.add(token)
    emit({'event': 'done', 'count': count, 'unavailable': unavailable, 'collected_at': collected})

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, status, data, content_type='application/json'):
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(data)

    def allowed(self):
        return self.headers.get('Host') == self.server.address

    def do_GET(self):
        if not self.allowed():
            return self.reply(403, b'{}')
        path = urlparse(self.path).path
        if path == '/watch':
            return self.reply(200, json.dumps(self.server.monitor.snapshot()).encode())
        if path == '/config':
            return self.reply(200, json.dumps({'token': self.server.token, 'hasKey': bool(os.environ.get('YOUTUBE_API_KEY'))}).encode())
        files = {'/': ('index.html', 'text/html; charset=utf-8'), '/app.js': ('app.js', 'text/javascript; charset=utf-8'), '/style.css': ('style.css', 'text/css; charset=utf-8')}
        if path not in files:
            return self.reply(404, b'{}')
        name, mime = files[path]
        self.reply(200, Path(__file__).with_name(name).read_bytes(), mime)

    def do_POST(self):
        if not self.allowed() or self.headers.get('X-Inventory-Token') != self.server.token or self.headers.get('Origin') not in (None, 'http://' + self.server.address):
            return self.reply(403, b'{}')
        if self.path in ('/watch/add', '/watch/toggle', '/watch/check'):
            try:
                length = int(self.headers.get('Content-Length', '0'))
                if not 0 < length < 16384:
                    raise ValueError('Invalid request size.')
                body = json.loads(self.rfile.read(length))
                if self.path == '/watch/check':
                    threading.Thread(target=self.server.monitor.run, kwargs={'force': True}, daemon=True).start()
                elif self.path == '/watch/toggle':
                    self.server.monitor.toggle(body['channel'])
                else:
                    url = channel_url(body['channel'])
                    hours = int(body.get('hours', 6))
                    if hours not in (1, 6, 12, 24):
                        raise ValueError('Choose 1, 6, 12 or 24 hours.')
                    snapshot = self.server.snapshots.get(url)
                    if not snapshot or not snapshot['rows']:
                        raise ValueError('Complete a no-key scan of this channel first.')
                    self.server.monitor.add(url, snapshot, hours)
                return self.reply(200, b'{"ok":true}')
            except (ValueError, KeyError, TypeError, InventoryError) as error:
                return self.reply(400, json.dumps({'error': str(error)}).encode())
        if self.path != '/scan':
            return self.reply(404, b'{}')
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 < length <= 16384:
                raise ValueError()
            body = json.loads(self.rfile.read(length))
            channel = body.get('channel', '')
            key = body.get('key', '').strip() or os.environ.get('YOUTUBE_API_KEY', '').strip()
            mode = body.get('mode', 'nokey')
            if not isinstance(channel, str) or mode not in ('nokey', 'api') or (mode == 'api' and not key):
                raise ValueError()
            channel_filter(channel)
        except (ValueError, AttributeError, TypeError, InventoryError):
            return self.reply(400, b'{"error":"Enter a valid channel; API mode also needs a key."}')
        self.send_response(200)
        self.send_header('Content-Type', 'application/x-ndjson')
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        def emit(event):
            self.wfile.write((json.dumps(event) + '\n').encode())
            self.wfile.flush()
        try:
            if mode == 'api':
                scan(YouTube(key), channel, emit)
            else:
                emit({'event': 'progress', 'message': 'Reading public channel tabs without an API key… Large channels may take several minutes.'})
                snapshot = listing(channel)
                self.server.snapshots[channel_url(channel)] = snapshot
                emit({'event': 'channel', 'title': snapshot['title'], 'id': channel})
                emit({'event': 'batch', 'rows': snapshot['rows'], 'count': len(snapshot['rows']), 'unavailable': 0})
                emit({'event': 'done', 'count': len(snapshot['rows']), 'unavailable': 0, 'collected_at': snapshot['collected_at'], 'mode': 'nokey'})
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as error:
            try:
                emit({'event': 'error', 'message': str(error) if isinstance(error, (InventoryError, RuntimeError)) else 'Unexpected response from YouTube. Retry the scan; current results are partial.'})
            except (BrokenPipeError, ConnectionResetError):
                pass

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--no-browser', action='store_true')
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--data-dir', default=os.environ.get('WATCH_DATA_DIR', './data'))
    args = parser.parse_args()
    data_dir = Path(args.data_dir).resolve()
    data_dir.mkdir(parents=True, exist_ok=True)
    process_lock = (data_dir / 'server.lock').open('a')
    try:
        fcntl.flock(process_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        parser.error('Another server is already using this data directory.')
    server = ThreadingHTTPServer(('127.0.0.1', args.port), Handler)
    server.daemon_threads = True
    server.snapshots = {}
    server.monitor = Monitor(data_dir / 'watch-data.json')
    server.monitor.start()
    server.token = secrets.token_urlsafe(32)
    server.address = f'127.0.0.1:{server.server_port}'
    url = 'http://' + server.address
    print(f'YouTube Channel Inventory: {url}\nLinux server running. Use the systemd service for continuous monitoring.', flush=True)
    if not args.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.monitor.stop.set()
        server.server_close()

if __name__ == '__main__':
    main()
