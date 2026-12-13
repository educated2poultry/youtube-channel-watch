"""No-key metadata extraction and persistent, conservative availability monitoring."""
import copy
import notify
import json
import re
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote


def now():
    return datetime.now(timezone.utc).isoformat()


def channel_url(value):
    from inventory import channel_filter
    parts = channel_filter(value)
    if 'id' in parts:
        return 'https://www.youtube.com/channel/' + parts['id']
    if 'forHandle' in parts:
        return 'https://www.youtube.com/' + quote(parts['forHandle'], safe='@')
    return 'https://www.youtube.com/user/' + quote(parts['forUsername'], safe='')


def extract(url, flat=True):
    command = [sys.executable, '-m', 'yt_dlp', '--ignore-config', '--skip-download',
               '--dump-single-json', '--no-warnings', '--socket-timeout', '20',
               '--retries', '2', '--extractor-retries', '2', '--sleep-requests', '1',
               '--flat-playlist' if flat else '--no-playlist', '--', url]
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=600 if flat else 90)
    except subprocess.TimeoutExpired:
        raise RuntimeError('YouTube check timed out. Previous watch data was kept.') from None
    if result.returncode:
        message = result.stderr.strip()
        if 'No module named yt_dlp' in message:
            raise RuntimeError('Install the server requirements: .venv/bin/pip install -r requirements.txt')
        raise RuntimeError(message[-1200:] or 'YouTube extraction failed.')
    try:
        return json.loads(result.stdout)
    except ValueError:
        raise RuntimeError('YouTube returned unreadable metadata; previous watch data was kept.') from None


def listing(channel):
    data = extract(channel_url(channel))
    rows = {}
    stamp = now()
    def visit(item):
        if not isinstance(item, dict):
            raise RuntimeError('Incomplete channel listing. Watch data was kept.')
        if 'entries' in item:
            for entry in item['entries']:
                visit(entry)
            return
        vid = item.get('id', '')
        if not re.fullmatch(r'[A-Za-z0-9_-]{11}', vid):
            return
        duration = item.get('duration')
        duration = int(duration) if isinstance(duration, (int, float)) else None
        live = item.get('live_status')
        kind = {'was_live': 'Livestream archive', 'post_live': 'Livestream archive',
                'is_live': 'Live now', 'is_upcoming': 'Upcoming'}.get(live)
        if not kind:
            kind = 'Shorts candidate' if duration is not None and 0 < duration <= 180 else 'Video'
        date = item.get('upload_date') or item.get('release_date') or ''
        date = f'{date[:4]}-{date[4:6]}-{date[6:8]}' if re.fullmatch(r'\d{8}', date) else ''
        rows[vid] = dict(video_id=vid, title=item.get('title') or '(Untitled)',
                         url='https://www.youtube.com/watch?v=' + vid,
                         published_at=date, views=item.get('view_count'), type=kind,
                         duration_seconds=duration, description=item.get('description') or '', collected_at=stamp)
    visit(data)
    return {'title': data.get('channel') or data.get('uploader') or data.get('title') or channel,
            'rows': list(rows.values()), 'collected_at': stamp}


def probe(url):
    try:
        result = extract(url, flat=False)
        if result.get('availability') in ('private', 'premium_only', 'subscriber_only', 'needs_auth'):
            return 'restricted', 'YouTube reports restricted access; this is not proof of a strike.'
        return 'available', 'Video metadata is still accessible at its saved link.'
    except RuntimeError as error:
        message = str(error).lower()
        if any(term in message for term in ('private video', 'video has been removed', 'video has been deleted', 'removed by the uploader', 'no longer available due to a copyright claim')):
            return 'unavailable', 'YouTube reports this link as removed or private. Review the link; no strike is confirmed.'
        return 'unknown', 'Direct check was inconclusive (possible blocking, network error or restriction).'


def normalized(title):
    return ' '.join(re.findall(r'\w+', title.casefold()))


class Monitor:
    def __init__(self, path, fetch=listing, check=probe):
        self.path = Path(path)
        self.fetch, self.check = fetch, check
        self.lock = threading.RLock()
        self.busy = False
        self.stop = threading.Event()
        self.state = {'channels': {}, 'alerts': []}
        self.load_error = ''
        if self.path.exists():
            try:
                self.state = json.loads(self.path.read_text())
                if not isinstance(self.state.get('channels'), dict) or not isinstance(self.state.get('alerts'), list):
                    raise ValueError()
            except (ValueError, OSError, AttributeError):
                self.load_error = 'Saved watchlist could not be read. Restore or rename watch-data.json before saving new watches.'
                self.state = {'channels': {}, 'alerts': []}

    def save(self):
        if self.load_error:
            raise ValueError(self.load_error)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix('.tmp')
        tmp.write_text(json.dumps(self.state, ensure_ascii=False, indent=2))
        tmp.replace(self.path)

    def deliver(self):
        if not notify.configured():
            return
        with self.lock:
            if self.load_error or self.state.get('delivery_retry_at', 0) > time.time():
                return
            pending = [a for a in self.state['alerts'] if not a.get('email_sent_at')][:20]
        if not pending:
            return
        try:
            notify.send_alerts(pending)
        except Exception:
            with self.lock:
                self.state['delivery_status'] = 'Email delivery failed; retrying in 5 minutes. Check SMTP settings.'
                self.state['delivery_retry_at'] = time.time() + 300
                self.save()
            return
        with self.lock:
            for alert in pending:
                alert['email_sent_at'] = now()
            self.state['delivery_status'] = 'Last email accepted by SMTP server at ' + now()
            self.state['delivery_retry_at'] = 0
            self.save()

    def snapshot(self):
        with self.lock:
            result = copy.deepcopy(self.state)
            result.update(busy=self.busy, error=self.load_error, email_configured=notify.configured())
            return result

    def add(self, channel, snapshot, hours):
        url = channel_url(channel)
        with self.lock:
            if url in self.state['channels']:
                raise ValueError('This channel is already watched. Pause or resume it below.')
            self.state['channels'][url] = dict(title=snapshot['title'], videos={r['video_id']: r for r in snapshot['rows']},
                missing={}, alerted=[], enabled=True, hours=hours, next_check=time.time()+hours*3600,
                last_check=snapshot['collected_at'], status='Baseline saved; waiting for the next check.')
            self.save()

    def toggle(self, url):
        with self.lock:
            channel = self.state['channels'][url]
            channel['enabled'] = not channel['enabled']
            self.save()

    def run(self, force=False):
        with self.lock:
            if self.busy or self.load_error:
                return
            self.busy = True
            targets = [(url, copy.deepcopy(c)) for url, c in self.state['channels'].items()
                       if c['enabled'] and (force or c['next_check'] <= time.time())]
        try:
            for url, old in targets:
                try:
                    fresh = self.fetch(url)
                    present = {r['video_id']: r for r in fresh['rows']}
                    if old['videos'] and not present:
                        raise RuntimeError('Empty channel response; check is inconclusive. No disappearance alerts generated.')
                    absent = set(old['videos']) - set(present)
                    # A broad disappearance often means a broken listing, blocked tab or extractor change.
                    if len(absent) > max(10, len(old['videos']) * .3):
                        raise RuntimeError('Large listing change; check the channel manually. Individual alerts suppressed to avoid false alarms.')
                    candidates = []
                    for vid in absent:
                        misses = old['missing'].get(vid, 0) + 1
                        if misses >= 2 and vid not in old['alerted']:
                            outcome, reason = self.check(old['videos'][vid]['url'])
                            if outcome != 'available':
                                candidates.append((vid, outcome, reason))
                    with self.lock:
                        current = self.state['channels'][url]
                        current['missing'] = {vid: old['missing'].get(vid, 0)+1 for vid in absent}
                        current['alerted'] = [vid for vid in current['alerted'] if vid in absent]
                        for vid, outcome, reason in candidates:
                            row = old['videos'][vid]
                            matches = []
                            for other_url, other in self.state['channels'].items():
                                if other_url == url:
                                    continue
                                matches.extend({'title': r['title'], 'url': r['url'], 'channel': other['title']}
                                               for r in other['videos'].values() if normalized(r['title']) == normalized(row['title']))
                            self.state['alerts'].append(dict(id=f'{vid}-{time.time_ns()}', title=row['title'], url=row['url'],
                                channel=old['title'], time=now(), outcome=outcome, reason=reason, matches=matches,
                                message='Needs review: absent from two completed channel checks.'))
                            current['alerted'].append(vid)
                        current['videos'].update(present)
                        current['last_check'] = now()
                        current['status'] = f'Checked {len(present)} listed videos; {len(absent)} missing from listing. No strike determination.'
                except Exception as error:
                    with self.lock:
                        self.state['channels'][url]['status'] = 'Check incomplete: ' + str(error)[:1400]
                with self.lock:
                    self.state['channels'][url]['next_check'] = time.time() + old['hours'] * 3600
                    self.save()
        finally:
            with self.lock:
                self.busy = False

    def start(self):
        def loop():
            while not self.stop.wait(15):
                try:
                    self.run()
                    self.deliver()
                except Exception:
                    # Keep scheduler alive after transient disk or extraction failures.
                    import logging
                    logging.exception('Background check failed; retrying on next tick')
        threading.Thread(target=loop, daemon=True).start()
