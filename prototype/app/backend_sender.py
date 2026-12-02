"""백엔드(meeting-service)로 전사 줄과 회의 진행 알림을 보냄.

전사 줄 형식은 CN팀 2장 2.2 + AI팀 추가 필드 (2026-10-15 확정). 발화자 구분은 하지 않기로 해 speakerLabel은 보내지 않음 (2026-10-16)

  POST {url}/internal/meetings/{meetingId}/transcripts   {"segments": [segment, ...]}
  segment: {"seq", "rev", "text", "startMs", "final"}                  말하는 중 (endMs 없음)
           {"seq", "rev", "text", "startMs", "endMs", "final": true,
            "lowConfidence", "kind", "recovered"}                      확정·보완
           + "raw": 단어장이 text를 바꾼 줄만, 모델이 낸 원래 글자 (SCRUM-467. 없으면 text와 같음.
                    백엔드는 모르는 필드를 무시하므로 저장하기 전에도 깨지지 않음)
           {마지막으로 보낸 값, "rev": +1, "deleted": true}             말하는 중이던 줄을 버림 (삭제)
규칙
  - 같은 줄은 같은 seq로 매번 줄 전체 글자를 보냄. rev는 seq마다 1부터 늘어남.
    백엔드는 rev가 큰 것만 반영하고, 확정한 줄은 덮지 않음 (같은 seq가 다시 오면 버림)
  - seq = 시작값 + 세션 안 줄 번호(1부터). 시작값은 start의 offsetMs // 10
    STT가 회의 도중 다시 켜져 줄 번호가 1부터 다시 세어져도, 같은 회의 안에서 앞서 보낸 seq와 겹치지 않게 함.
    앞선 줄은 모두 offsetMs보다 앞에서 생겼으므로, 회의 음성 1초에 100줄을 넘지 않는 한 겹치지 않음
    (INT 상한 약 21억 → 회의 길이 248일까지)
  - period(기본 0.5초)마다 그사이 바뀐 줄만 최신 상태로 보냄. 말하는 중 줄은 최신 것 하나만. 바뀐 것이 없으면 보내지 않음
  - 확정한 줄은 다시 보내지 않음 (확정 뒤 수정·삭제는 백엔드가 처리)
  - 보완 줄은 말하는 중 단계 없이 final·recovered로 바로 오고, 앞 시각에 끼워질 수 있음 (seq는 시간 순서가 아님)
  - 보내지 못하면 그 줄들을 다음 주기에 다시 보냄. rev로 덮어쓰므로 두 번 받아도 결과가 같음
  - 한 요청에 최대 500줄 (meeting-service @Size(max = 500), 넘으면 요청 전체를 400으로 거절).
    백엔드 장애로 밀린 줄이 500줄을 넘으면 startMs 순으로 500줄씩 나눠 보냄.
    한 묶음이 실패하면 그 주기는 거기서 멈추고, 그 묶음과 뒤 묶음을 다음 주기에 다시 보냄
    (백엔드가 죽어 있을 때 주기마다 요청을 여러 번 보내지 않게)
  - startMs·endMs: 회의(세션) 시작 기준 음성 밀리초 (멈춘 동안은 늘지 않음)
  - 삭제: 엔진이 말하는 중이던 줄을 확정 없이 버리면(drop), 보내려고 한 적이 있는 줄만 삭제로 알림.
    다른 필드는 마지막 값 그대로 두고 rev+1, "deleted": true를 붙여 다른 줄과 묶지 않고 하나씩 보냄.
    deleted를 모르는 백엔드는 무시하거나(rev만 올라가고 내용 그대로) 거절하므로(4xx) 어느 쪽이든 지금과 같음.
    4xx면 다시 보내지 않고 버림. 네트워크 오류·5xx는 다음 주기에 다시 보냄. 줄이 없는데 삭제가 가면 백엔드는 무시함

회의 진행 알림 (CN팀 S2, 2026-10-20)

  POST {url}/internal/meetings/{meetingId}/events   {"event": "start"|"pause"|"resume"|"end", "atMs": 600000}
규칙
  - 생긴 순서대로 하나씩 보내고, 앞의 알림이 성공해야 다음을 보냄. 중간에 실패하면 복구될 때까지 뒤의 알림을 보류함
    (백엔드가 중복을 상태로 거르든 (event, atMs) 키로 거르든 순서만 지키면 맞게 동작함)
  - 끊겼던 동안 밀린 알림은 복구 뒤 순서대로 나감 (CN팀 S8)
  - 다시 보낼 때 atMs는 새로 계산하지 않고 생길 때의 값을 그대로 씀
  - 알림보다 앞선 전사 줄을 먼저 보냄. end는 못 보낸 줄이 빠질 때까지 잠깐 기다림 (CN팀 S4)
  - 실제 시각은 보내지 않음. 백엔드가 받은 시각으로 기록함 (2026-10-16 정리, 2026-10-20 CN팀 확인)

url이 없으면 파일(<세션>.backend.jsonl)에만 기록. 있으면 파일에도 기록 (결과와 함께)
on_update(dict): 개발 화면 상태창용. 보낼 때마다 {'type': 'send', 'entry', 'snap'}
"""
import collections, datetime, http.client, json, threading, time, urllib.parse

LOW, LOW_RATIO = 0.3, 0.2
MAX_SEGMENTS = 500   # 한 요청 최대 줄 수 (meeting-service TranscriptSegmentsRequest @Size(max = 500))


def low_confidence(text, conf):
    """줄 글자(공백 제외) 중 확률 0.3 미만이 20% 이상인지. 기준은 docs/notes.md"""
    if not conf or len(conf) != len(text): return False
    c = [x for ch, x in zip(text, conf) if not ch.isspace()]
    return bool(c) and sum(x < LOW for x in c) / len(c) >= LOW_RATIO


def fetch_terms(url, meeting_id, since=None, timeout=2.0):
    """회의 용어 목록을 백엔드에서 받음 (SCRUM-468, 설계 docs/terms-design.md "STT ↔ BE 규약").
    meeting-service REQ-225 InternalSttController·SttTermsResponse (2026-12-01 확인)

      GET {url}/internal/meetings/{meetingId}/terms[?since={version}]   (인증 헤더 없음, 전사 줄 전송과 같은 방식)
        200 {"success": true, "data": {"version": 17, "terms": [{"pron": "엘엘엠", "display": "LLM", "hotword": true}, ...]},
             "message": ""}   항상 전체 목록. 감싸지 않은 {"version", "terms"}도 받음
        304 since 이후 바뀐 것 없음 (본문 없음)
      BE가 회의의 폴더·워크스페이스 용어를 합쳐 줌. 기본 파일(app/terms.tsv)은 STT가 갖고 있어 넣지 않음

    → ('ok', {'version', 'terms'}, '') / ('same', None, '') 304 / ('fail', None, 사유)
    """
    u = urllib.parse.urlsplit(url.rstrip('/'))
    path = f'{u.path}/internal/meetings/{urllib.parse.quote(str(meeting_id), safe="")}/terms'
    if since is not None: path += f'?since={urllib.parse.quote(str(since), safe="")}'
    cls = http.client.HTTPSConnection if u.scheme == 'https' else http.client.HTTPConnection
    c = cls(u.netloc, timeout=timeout)
    try:
        c.request('GET', path)
        r = c.getresponse(); raw = r.read()
        if r.status == 304: return 'same', None, ''
        if r.status != 200: return 'fail', None, f'HTTP {r.status}'
        body = json.loads(raw)
        if isinstance(body, dict) and isinstance(body.get('data'), dict): body = body['data']   # 백엔드 공통 응답 형식 (ApiResponse)
        if not isinstance(body, dict) or not isinstance(body.get('terms'), list): return 'fail', None, '200인데 terms 목록이 없음'
        return 'ok', {'version': body.get('version'), 'terms': body['terms']}, ''
    except (OSError, http.client.HTTPException, ValueError) as e:
        return 'fail', None, str(e) or type(e).__name__
    finally:
        c.close()


def wall():
    return datetime.datetime.now().astimezone().isoformat(timespec='milliseconds')


def consume_ticket(url, ticket, timeout=3.0):
    """음성 연결 입장권을 백엔드에 확인함 (CN팀 S1, 2026-10-20).

      POST {url}/internal/stt-tickets/{ticket}/consume   (요청 본문·인증 헤더 없음, 클러스터 안 주소)
        200 {"success": true, "data": {"meetingId": 12, "userId": 3}, "message": ""}
        401 {"success": false, "data": null, "message": "…", "code": "INVALID_STT_TICKET"}
      입장권은 30초 유효하고 한 번 확인하면 지워짐. 다시 연결할 때는 브라우저가 새로 받아 옴

    → ({'meetingId', 'userId'}, '') 통과 / (None, 사유) 거절이거나 백엔드가 응답하지 못함
    """
    u = urllib.parse.urlsplit(url.rstrip('/'))
    path = f'{u.path}/internal/stt-tickets/{urllib.parse.quote(ticket, safe="")}/consume'
    cls = http.client.HTTPSConnection if u.scheme == 'https' else http.client.HTTPConnection
    c = cls(u.netloc, timeout=timeout)
    try:
        c.request('POST', path, body=b'', headers={'Content-Length': '0'})
        r = c.getresponse(); raw = r.read()
        if r.status == 200:
            body = json.loads(raw)
            d = body.get('data') or {}
            if body.get('success') and d.get('meetingId') is not None:
                return {'meetingId': d['meetingId'], 'userId': d.get('userId')}, ''
            return None, '200인데 meetingId가 없음'
        msg = ''
        try: msg = (json.loads(raw) or {}).get('message') or ''
        except ValueError: pass
        return None, f'HTTP {r.status}' + (f' {msg}' if msg else '')
    except (OSError, http.client.HTTPException, ValueError) as e:
        return None, str(e) or type(e).__name__
    finally:
        c.close()


class BackendSender:
    RETRY = 2.0   # 알림을 보내지 못했을 때 다시 시도하기까지 (초)

    def __init__(self, url='', period=0.5, now=lambda: 0.0, log=print, timeout=2.0, on_update=lambda ev: None,
                 max_segments=MAX_SEGMENTS):
        self.url, self.period, self.now, self.log, self.timeout = url.rstrip('/'), period, now, log, timeout
        self.on_update, self.max_segments = on_update, max_segments
        self.lock, self.io = threading.Lock(), threading.Lock()
        self.sending = threading.Lock()   # 주기 스레드와 멈춤·종료 처리가 같은 연결로 동시에 보내지 않게
        self.meeting = None          # {'id', 't0'(엔진 초), 'logfile', 'gaps'}
        self.seg, self.dirty = {}, set()   # seq → 최신 segment, 다음에 보낼 seq
        self.posted, self.deletes = set(), []   # 보내려고 한 적이 있는 줄, 삭제로 알릴 줄 (앞에서부터 하나씩)
        self.events = []             # 아직 못 보낸 회의 알림 (앞에서부터 하나씩)
        self.retry_at = 0.0          # 알림 전송에 실패했을 때 다음 시도 시각
        self.history = collections.deque(maxlen=200)   # 상태창용 최근 전송 기록
        self.stats = {'sent': 0, 'failed': 0, 'requests': 0, 'events': 0}
        self.conn = None
        self.stopped = threading.Event()   # 회의가 끝나 Room을 정리할 때 주기 스레드를 멈춤 (stop)
        if self.url:
            u = urllib.parse.urlsplit(self.url)
            self.scheme, self.host, self.base = u.scheme, u.netloc, u.path
        threading.Thread(target=self._loop, daemon=True).start()

    def _ms(self, t):
        """엔진 시각(초) → 회의 시작 기준 밀리초. 멈춤 처리로 넣은 무음 구간은 회의 시간에서 뺌"""
        cut = sum(min(dur, max(0.0, t - at)) for at, dur in self.meeting['gaps'])
        return max(0, int(round((t - self.meeting['t0'] - cut) * 1000)))

    def snapshot(self):
        """개발 화면 상태창용"""
        with self.lock:
            return {'url': self.url, 'period': self.period, 'stats': dict(self.stats),
                    'meeting_id': self.meeting and self.meeting['id'],
                    'logfile': self.meeting and self.meeting['logfile'],
                    'pending_lines': len(self.dirty), 'pending_deletes': len(self.deletes), 'pending_events': [dict(e) for e in self.events]}

    def start(self, meeting_id, t0, logfile, first_id=0, offset_ms=0):
        """새 회의. 이전 회의에서 못 보낸 줄과 알림은 먼저 보냄.
        first_id: 지금 엔진의 마지막 줄 번호 (이 뒤 번호부터 이 회의의 줄), offset_ms: start의 offsetMs"""
        self.flush(); self._flush_events()
        post = str(meeting_id).isdigit()   # 백엔드 주소는 숫자 회의 번호만 받음 (CN팀 S5)
        with self.lock:
            self.meeting = {'id': meeting_id, 't0': t0, 'logfile': logfile, 'gaps': [], 'post': post,
                            'first_id': first_id, 'seq0': int(offset_ms) // 10}
            self.seg, self.dirty, self.events = {}, set(), []
            self.posted, self.deletes = set(), []
        if self.url and not post:
            self.log(f'회의 번호가 숫자가 아니라 백엔드로 보내지 않고 파일에만 기록함 ({meeting_id}). '
                     f'보내려면 --meeting-id로 백엔드 회의 번호를 주세요')
        self.event('start')

    def gap(self, at, dur):
        """엔진 시각 at부터 dur초는 회의 시간이 아님 (멈춤·종료 때 줄 마무리용으로 넣은 무음)"""
        with self.lock:
            if self.meeting: self.meeting['gaps'].append((at, dur))

    def _seq(self, eid):
        """엔진 줄 번호 → 백엔드 seq. 이 회의 전에 생긴 줄이면 None"""
        n = eid - self.meeting['first_id']
        return self.meeting['seq0'] + n if n > 0 else None

    def partial(self, ev):
        """엔진 partial: 말하는 중 줄. 이미 확정한 줄이면 무시"""
        with self.lock:
            if not self.meeting: return
            seq = self._seq(ev['id'])
            if seq is None: return
            s = self.seg.get(ev['id'])
            if s and (s['final'] or s.get('deleted')): return
            rev = s['rev'] + 1 if s else 1
            self.seg[ev['id']] = {'seq': seq, 'rev': rev, 'text': ev['text'], 'startMs': self._ms(ev['start']), 'final': False}
            if ev.get('raw'): self.seg[ev['id']]['raw'] = ev['raw']
            self.dirty.add(ev['id'])

    def line(self, ev):
        """엔진 final·recovered: 확정. 한 번만 보냄"""
        with self.lock:
            if not self.meeting: return
            seq = self._seq(ev['id'])
            if seq is None: return
            s = self.seg.get(ev['id'])
            if s and (s['final'] or s.get('deleted')): return
            self.seg[ev['id']] = {'seq': seq, 'rev': s['rev'] + 1 if s else 1, 'text': ev['text'],
                                  'startMs': self._ms(ev['start']), 'endMs': self._ms(ev['end']), 'final': True,
                                  'lowConfidence': low_confidence(ev['text'], ev.get('conf')), 'kind': ev.get('kind'),
                                  'recovered': ev['type'] == 'recovered'}
            if ev.get('raw'): self.seg[ev['id']]['raw'] = ev['raw']
            self.dirty.add(ev['id'])

    def drop(self, ev):
        """엔진 drop: 말하는 중이던 줄을 버림. 보내려고 한 적이 있으면 삭제로 알림 (규칙은 위 '삭제')"""
        with self.lock:
            if not self.meeting: return
            s = self.seg.get(ev['id'])
            if not s or s['final'] or s.get('deleted'): return
            self.dirty.discard(ev['id'])   # 아직 안 나간 말하는 중 갱신은 보내지 않음
            if ev['id'] not in self.posted:
                del self.seg[ev['id']]; return   # 백엔드에 간 적이 없음
            self.seg[ev['id']] = dict(s, rev=s['rev'] + 1, deleted=True)
            self.deletes.append(ev['id'])

    def _flush_lines(self, wait, why):
        """바뀐 줄을 보내고, 못 보낸 줄이 남아 있으면 wait초 동안 다시 시도함"""
        self.flush()
        t0 = time.monotonic()
        while wait > 0:
            with self.lock:
                if not self.dirty and not self.deletes: return
            if time.monotonic() - t0 >= wait:
                self.log(f'못 보낸 줄이 남은 채로 {why} ({wait}초 기다림)')
                return
            time.sleep(0.2); self.flush()

    def event(self, name, wait_lines=0.0):
        """회의 알림을 큐에 넣고 보냄. 앞선 줄을 먼저 보냄.
        wait_lines초: 못 보낸 줄이 남아 있으면 그동안 다시 시도함 (end가 줄보다 먼저 가지 않게)"""
        self._flush_lines(wait_lines, f'{name} 알림을 보냄')
        with self.lock:
            if not self.meeting: return
            self.events.append({'event': name, 'atMs': self._ms(self.now())})
        self._flush_events()

    def drain(self, wait=2.0):
        """끌 때: 남은 줄과 못 보낸 알림을 보냄. 회의 알림을 새로 만들지 않음 (SIGTERM은 회의 끝이 아님).
        알림 재시도 간격(RETRY)을 기다리지 않고 바로 한 번 더 시도함"""
        self._flush_lines(wait, '끔')
        self.retry_at = 0.0
        self._flush_events()
        with self.lock:
            left = len(self.events)
        if left: self.log(f'못 보낸 회의 알림 {left}개를 남긴 채로 끔')

    def flush(self):
        """바뀐 줄을 지금 보냄 (주기마다, 멈춤·완료·종료 때)"""
        with self.sending:
            self._flush()

    def _flush(self):
        with self.lock:
            if not self.meeting or not (self.dirty or self.deletes): return
            items = sorted(((i, dict(self.seg[i])) for i in self.dirty), key=lambda x: x[1]['startMs'])
            self.dirty = set()
            self.posted |= {i for i, _ in items}
            m = dict(self.meeting)
        for k in range(0, len(items), self.max_segments):   # 평소에는 묶음 하나. 밀린 줄이 많을 때만 나눔
            part = items[k:k + self.max_segments]
            segs = [s for _, s in part]
            ok, err = self._post(m, 'transcripts', {'segments': segs})
            if not ok:
                with self.lock:
                    if self.meeting and self.meeting['id'] == m['id']:   # 이 묶음과 뒤 묶음의 최신 상태를 다음 주기에 다시 보냄
                        self.dirty |= {i for i, _ in items[k:] if i in self.seg and not self.seg[i].get('deleted')}
            self._record(m, ok, err, segments=segs)
            if not ok: return
        self._flush_deletes(m)

    def _flush_deletes(self, m):
        """삭제는 다른 줄과 묶지 않고 하나씩. 4xx(deleted를 모르는 백엔드 등)면 버리고, 그 밖의 실패는 다음 주기에 다시"""
        while True:
            with self.lock:
                if not self.deletes or not self.meeting or self.meeting['id'] != m['id']: return
                i = self.deletes[0]; d = dict(self.seg[i])
            ok, err = self._post(m, 'transcripts', {'segments': [d]})
            self._record(m, ok, err, segments=[d])
            rejected = not ok and err.startswith('HTTP 4')
            if rejected: self.log(f'줄 삭제를 백엔드가 받지 않아 버림 (seq {d["seq"]}): {err}')
            if not ok and not rejected: return
            with self.lock:
                if self.deletes and self.deletes[0] == i: self.deletes.pop(0)

    def _flush_events(self):
        """큐에 쌓인 알림을 앞에서부터 하나씩. 하나라도 실패하면 멈추고 잠시 뒤 다시 함.
        줄과 달리 실패하면 RETRY초를 띄움 (알림은 몇 개뿐이라 0.5초마다 두드릴 이유가 없음)"""
        with self.sending:
            while True:
                if time.monotonic() < self.retry_at: return
                with self.lock:
                    if not self.meeting or not self.events: return
                    ev, m = dict(self.events[0]), dict(self.meeting)
                ok, err = self._post(m, 'events', ev)
                self._record(m, ok, err, event=ev)
                with self.lock:
                    if not ok:
                        self.retry_at = time.monotonic() + self.RETRY
                        return
                    if self.events and self.events[0] == ev: self.events.pop(0)
                    self.stats['events'] += 1; self.retry_at = 0.0

    def _record(self, m, ok, err, segments=None, event=None):
        """파일에 남기고 상태창에 알림"""
        sending = self.url and m.get('post')
        entry = {'wall': wall(), 'result': 'file' if not sending else ('ok' if ok else 'fail'), 'error': err}
        entry.update({'segments': segments} if segments is not None else {'event': event})
        with self.io:
            with open(m['logfile'], 'a', encoding='utf-8') as f:
                f.write(json.dumps(entry, ensure_ascii=False) + '\n')
        self.history.append(entry)
        self.on_update({'type': 'send', 'entry': entry, 'snap': self.snapshot()})

    def _post(self, m, kind, body):
        """kind: transcripts(전사 줄) 또는 events(회의 알림). 주소가 없거나 회의 번호가 숫자가 아니면 파일에만 남김"""
        if not self.url or not m.get('post'): return True, ''
        path = f'{self.base}/internal/meetings/{m["id"]}/{kind}'
        data = json.dumps(body, ensure_ascii=False).encode()
        self.stats['requests'] += 1
        for attempt in (1, 2):   # 끊긴 연결을 재사용하다 실패하면 새로 연결해 한 번 더
            try:
                if self.conn is None:
                    cls = http.client.HTTPSConnection if self.scheme == 'https' else http.client.HTTPConnection
                    self.conn = cls(self.host, timeout=self.timeout)   # 연결을 유지해 0.5초마다 새로 연결하지 않음
                self.conn.request('POST', path, body=data, headers={'Content-Type': 'application/json'})
                r = self.conn.getresponse(); r.read()
                if 200 <= r.status < 300:
                    self.stats['sent'] += 1; return True, ''
                err = f'HTTP {r.status}'
                break
            except (OSError, http.client.HTTPException) as e:
                err = str(e) or type(e).__name__
                self.conn.close(); self.conn = None
                if attempt == 2: break
        self.stats['failed'] += 1
        if self.stats['failed'] in (1, 10, 100, 1000): self.log(f'백엔드로 보내지 못함 ({self.stats["failed"]}번째): {err}')
        return False, err

    def stop(self):
        """주기 스레드를 멈추고 연결을 닫음. 남은 줄·알림은 먼저 event('end')나 drain()으로 보내 둘 것"""
        self.stopped.set()
        with self.sending:
            if self.conn is not None: self.conn.close(); self.conn = None

    def _loop(self):
        nxt = time.monotonic()
        while not self.stopped.is_set():
            nxt += self.period
            time.sleep(max(0.0, nxt - time.monotonic()))
            if time.monotonic() - nxt > self.period: nxt = time.monotonic()   # 보내기가 오래 걸리면 밀린 주기는 건너뜀
            try:
                self.flush()
                self._flush_events()   # 끊겼던 동안 밀린 알림을 순서대로 다시 보냄
            except Exception as e:
                self.log(f'백엔드 전송 오류: {e}')
