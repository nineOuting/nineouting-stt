"""실시간 전사 엔진: 메인 스트리밍 STT + VAD 보완 + 화자 번호 + 확신도 + 다른 인식 결과.

설정 근거는 nineouting-ref/stt_eval/meeting2/stt_improve.md (SCRUM-23)와 scrum25_vad_recover.md (SCRUM-25).
- STT: zipformer-174m chunk-64, modified_beam_search, 후보 4, 발화 끊기 2.4/0.8/10초 + 1초 다시 넣기
  (권장 설정은 아래 DEFAULTS 한 곳에 둠. Engine()을 옵션 없이 불러도 서버 기본값과 같은 결과가 나옴)
  (end_silence=말한 뒤 쉼, max_len=최대 길이. 최대 길이로 강제로 끊을 때는 걸쳐 있던 단어를 잃음 →
   overlap초만큼 직전 소리를 새 인식기에 다시 넣어 살림. 측정은 nineouting-ref review/endpoint_cut_check.py)
  다시 넣은 소리에서 앞 줄과 겹쳐 나온 글자는 새 줄 앞에서 뺌 (_trim): 실제 시각이 앞 줄 마지막 글자 이하인 글자 →
  남은 앞부분 중 다시 넣은 구간 안의 글자가 앞 줄 끝(최대 6글자)과 같으면 그만큼. 앞 줄이 내지 못하고 들고 있던 글자는 남김.
  회의 2 정답 10분 CER 9.0 → 5.6%(삽입 111 → 29자, 삭제 42 → 43자), 회의 1 22.6 → 20.7% (nineouting-ref review/overlap_dedup)
  blank_penalty: 디코딩 때 blank(글자 안 냄)에 주는 벌점. 말을 건너뛰는 삭제를 줄이는 대신 대체·삽입이 조금 늚.
  0.5에서 삭제 회의 1 89 → 47자, 회의 2 43 → 23자, CER 20.7 → 19.8%, 5.6 → 5.7% (1.0부터 삽입 급증, nineouting-ref review/decode_opts).
  빠진 말은 화면에서 안 보여 사용자가 고치기 어렵고, 틀린 글자는 보여서 고칠 수 있어 삭제를 줄이는 쪽을 고름. 서버 기본 0.5
- VAD 보완: Silero VAD가 말소리라고 본 구간 중 메인 STT 출력이 덮지 않는 0.5초 이상 부분을,
  말소리 끝 + 2.0초 뒤에 새 스트림으로 다시 인식해 끼움 (한글이 없는 출력은 버림)
- 화자 번호: TitaNet-small, 발화마다 누적 비교 (Diarizer). 번호만 나옴
- 확신도: 고른 글자에 모델이 준 확률(ys_probs, 로그 확률 → 0~1). 메인 STT 글자 기준
  0.3 미만이면 실제 오류일 확률 약 27%, 오류의 약 24%가 걸림 (회의 2 정답 10분, confidence_check.py)
- 다른 인식 결과: 보완 줄 전부와 확신도 0.3 미만 글자가 있는 메인 줄을 chunk-16(빔 탐색)·chunk-64(greedy)로
  다시 인식. 기본 결과와 다를 때만 알림. 별도 스레드에서 처리해 메인 전사를 막지 않음

여러 회의: 모델은 Shared에 한 번만 올리고 회의마다 Engine(on_event, shared=…)를 만듦 (SCRUM-288).
  인식기 하나에서 회의마다 스트림을 따로 만들어 각자의 스레드에서 디코딩함. 혼자 돌린 결과와 같음 (docs/notes.md 시험 기록)
  shared 없이 Engine()을 부르면 전용 Shared를 만들어 지금까지와 같게 동작함
  묶어서 디코딩 (Shared(batch=True), 기본 꺼짐): 회의 스레드가 디코딩할 차례가 되면 BatchDecoder 대기열에 넣고,
  디코딩 스레드 여러 개가 준비된 회의를 최대 batch개씩 모아 decode_streams로 한 번에 계산함. 회의당 CPU 약 30% 감소,
  CER은 녹음마다 방향이 달라 크게 달라지지 않음. 다만 결과가 같은 묶음에 든 다른 회의에 따라 달라짐 (docs/notes.md 2026-11-21)

소리를 feed()로 0.1초씩 넣으면 on_event(dict)가 호출됨 (alt는 작업 스레드에서 호출됨).
  {'type': 'partial',   'id', 'start', 'text'}                          말하는 중 (같은 id가 계속 갱신)
  {'type': 'final',     'id', 'start', 'end', 'text', 'conf', 'spk', 'spk_info', 'kind'}   발화 확정. conf는 text 글자별 확신도(0~1)
  {'type': 'recovered', 'id', 'start', 'end', 'text', 'conf', 'spk', 'spk_info', 'kind'}   VAD 보완 (시각이 앞선 자리에 끼워야 함)
  {'type': 'drop',      'id'}                                             말하는 중이던 줄을 확정 없이 버림 (끝났을 때 인식 결과가 빔)
  spk_info: 화자 판단 근거 (Diarizer.assign 참고)
  kind: 'backchannel'(맞장구) / 'filler'(간투사) / None (line_kind 참고)
  {'type': 'alt',       'id', 'alts': [{'name', 'text'}, ...]}         같은 구간의 다른 인식 결과 (기본과 다른 것만)

단어장 (Engine(terms=terms.Dictionary), SCRUM-467): 주면 partial·final·recovered·alt의 text를 표기로 바꿔 내보냄 ("엘엘엠을" → "LLM을").
  바뀐 줄에는 'raw'(모델이 낸 원래 글자)를 붙이고, conf는 바뀐 text 길이에 맞춤 (terms.py).
  kind(맞장구·간투사), 강제 분할 때 겹친 글자 빼기, 다른 인식 결과의 중복 거르기는 바꾸기 전 글자로 함.
  기본은 끔: 평가 스크립트가 Engine을 그대로 써서 정답 전사와 원래 글자로 비교하게 함. 서버가 켬

회의별 용어 (set_terms, SCRUM-468): 다른 스레드에서 불러도 됨. 단어장은 다음에 나가는 이벤트부터 바뀜.
  핫워드는 스트림을 만들 때 고정되므로 다음 줄부터: 줄이 끝나 인식기를 다시 쓰는 자리(rec.reset)에서
  새 목록이 있으면 create_stream(hotwords=…)로 새 스트림을 만듦. 놓친 말 다시 인식도 그 회의의 핫워드로 함
"""
import collections, os, queue, re, sys, threading, time, types
import numpy as np
import sherpa_onnx
if os.path.dirname(os.path.abspath(__file__)) not in sys.path:   # 평가 스크립트가 파일 경로로 engine을 불러와도 terms를 찾게
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from terms import hotword_file  # noqa: E402

SR = 16000
# 모델 폴더: 환경 변수 NINEOUTING_STT_MODELS가 있으면 그것, 없으면 prototype/models (tools/download_models.py가 받는 곳)
DEFAULT_MODELS = os.environ.get('NINEOUTING_STT_MODELS') or os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'models')
LOW_CONF = 0.3
# 회의 중에 스트림을 바꿀 때(회의별 핫워드) 새 스트림에 먼저 넣고 결과는 버리는 직전 소리(초). 새 스트림은 인코더의 앞 문맥이 비어 있어
# 쉼을 잘 못 잡음: 10분 녹음에서 한 번 바꾸면 강제 분할 13 → 19번. 2초·6초를 먼저 넣으면 13번으로 같음 (측정, docs/notes.md 2026-12-01).
# 인코더 왼쪽 문맥(약 5초, 추정)을 덮도록 6초
WARM = 6.0
DEDUP_CHARS = 6   # 강제 분할 뒤 새 줄 앞에서 앞 줄 끝과 맞춰 볼 최대 글자 수
# 권장 설정 (근거: docs/notes.md "설정 근거"). Engine 기본값과 server.py 옵션 기본값이 모두 이 값을 씀
DEFAULTS = dict(chunk='64', hotwords=os.path.join(os.path.dirname(os.path.abspath(__file__)), 'terms.tsv'),
                hotwords_score=1.0, blank_penalty=0.5, max_len=10.0, overlap=1.0)


def make_rec(model_dir, chunk, method, endpoint=False, hotwords='', hotwords_score=1.0, end_silence=0.8, max_len=20.0, blank_penalty=0.0):
    """hotwords: 핫워드 파일 (두 칸 terms.tsv 또는 예전 한 칸 형식). 발음 칸만 씀"""
    st = f'-epoch-99-avg-1-chunk-{chunk}-left-128.int8.onnx'
    for f in (f'{model_dir}/tokens.txt', f'{model_dir}/encoder{st}'):
        if not os.path.exists(f):
            raise FileNotFoundError(f'모델 파일 없음: {f} (python tools/download_models.py로 받거나 --models로 경로 지정)')
    return sherpa_onnx.OnlineRecognizer.from_transducer(
        tokens=f'{model_dir}/tokens.txt', encoder=f'{model_dir}/encoder{st}', decoder=f'{model_dir}/decoder{st}',
        joiner=f'{model_dir}/joiner{st}', num_threads=1, sample_rate=SR, feature_dim=80, decoding_method=method,
        enable_endpoint_detection=endpoint, rule1_min_trailing_silence=2.4, rule2_min_trailing_silence=end_silence,
        rule3_min_utterance_length=max_len, hotwords_file=hotword_file(hotwords) if method == 'modified_beam_search' else '',
        hotwords_score=hotwords_score, modeling_unit='cjkchar', blank_penalty=blank_penalty)


def decode(rec, seg, hotwords=''):
    """구간 소리를 새 스트림으로 끝까지 인식해 결과 객체를 돌려줌. hotwords: 회의별 핫워드 (/로 이음, 기본 파일 목록에 더해짐)"""
    x = rec.create_stream(hotwords=hotwords) if hotwords else rec.create_stream()
    for i in range(0, len(seg), 1600): x.accept_waveform(SR, seg[i:i + 1600])
    x.accept_waveform(SR, np.zeros(int(SR * 0.8), np.float32)); x.input_finished()
    while rec.is_ready(x): rec.decode_stream(x)
    return rec.get_result_all(x)


def text_conf(r):
    """결과 객체 → (텍스트, 글자별 확신도). 글자 조각(▁는 공백)마다 그 조각의 확률을 붙임."""
    chars, conf = [], []
    for tk, p in zip(r.tokens, r.ys_probs):
        pr = float(np.exp(p))
        for ch in tk.replace('▁', ' '):
            chars.append(ch); conf.append(1.0 if ch == ' ' else pr)
    while chars and chars[0] == ' ': chars.pop(0); conf.pop(0)
    while chars and chars[-1] == ' ': chars.pop(); conf.pop()
    return ''.join(chars), [round(c, 2) for c in conf]


def squash(t):
    return re.sub(r'\s+', '', t)


# 맞장구·간투사 구분 (SCRUM-25 8-1절: VAD 보완의 짧은 줄은 대부분 실제 맞장구·간투사라 버리지 않고 표시만 함)
# 줄 전체가 아래 낱말로만 이뤄졌을 때만 표시. "네 그건 좋은데요"처럼 다른 말이 섞이면 표시하지 않음
BACKCHANNEL = ['알겠습니다', '그러네요', '맞습니다', '그렇죠', '맞아요', '그쵸', '맞아', '오케이', '네', '예', '응']
FILLER = ['그러니까', '뭔가', '어', '음', '아', '으', '그', '저', '뭐', '이', '좀']
_KIND_RE = re.compile('|'.join(sorted(BACKCHANNEL + FILLER, key=len, reverse=True)))


def line_kind(text):
    """'backchannel'(맞장구) / 'filler'(간투사만) / None(일반 발언). 맞장구 낱말이 하나라도 있으면 맞장구."""
    t = re.sub(r'[\s.,?!~…]', '', text or '')
    if not t or len(t) > 8: return None
    words = _KIND_RE.findall(t)
    if ''.join(words) != t: return None
    return 'backchannel' if any(w in BACKCHANNEL for w in words) else 'filler'


def make_extractor(model):
    if not os.path.exists(model):
        raise FileNotFoundError(f'화자 모델 없음: {model}')
    return sherpa_onnx.SpeakerEmbeddingExtractor(sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=model, num_threads=1))


class Diarizer:
    """발화마다 TitaNet-small 임베딩을 뽑아 누적 화자 중심과 비교하는 온라인 화자 판별.
    방식과 설정은 nineouting-ref/stt_eval/poc/summary.md 4절 (pipe.py·stream_sim.py와 같은 방식).
    설정 E: 유사도 0.60 이상이면 그 화자, 미만이면 새 화자. 단 2초 미만 발화는 새 화자로 등록하지 않고 가장 가까운 화자에 배정.
    화자 번호는 1부터. 이름은 모름."""

    def __init__(self, model, th=0.60, min_new=2.0, max_speakers=0, ex=None):
        """ex: 다른 회의와 같이 쓰는 임베딩 추출기 (Shared.ex). 없으면 model로 새로 만듦. 화자 중심은 회의마다 따로"""
        self.ex = ex or make_extractor(model)
        self.th, self.min_new, self.cents = th, min_new, []
        self.max = max_speakers          # 참석자 수 (0이면 자동). 다 차면 새 화자를 만들지 않음 (PoC 4.6절의 조건부 설정)
        self.merged = {}                 # 합쳐진 화자 번호 → 합친 대상 번호. 합친 번호는 다시 쓰지 않음
        self.lock = threading.Lock()     # 화면에서 합치기·인원 변경이 인식 스레드와 동시에 올 수 있음

    def active(self):
        return [k + 1 for k in range(len(self.cents)) if (k + 1) not in self.merged]

    def assign(self, audio, dur):
        """(화자 번호, 판단 근거). 근거: sims=화자별 유사도(화자 1부터, 합쳐진 화자는 None), best=가장 비슷한 화자, sim=그 유사도,
        reason=first(첫 발화)/match(기준 이상)/short(기준 미만이지만 짧아 가장 가까운 화자로)/
               cap(기준 미만이지만 참석자 수가 다 차서 가장 가까운 화자로)/new(기준 미만 → 새 화자)"""
        x = self.ex.create_stream(); x.accept_waveform(SR, audio); x.input_finished()
        v = np.array(self.ex.compute(x)); v /= np.linalg.norm(v) + 1e-9
        with self.lock:
            info = {'th': self.th, 'min_new': self.min_new, 'max': self.max, 'dur': round(dur, 2), 'sims': []}
            act = self.active()
            if act:
                sims = [None if (k + 1) in self.merged else float(c @ v / np.linalg.norm(c)) for k, c in enumerate(self.cents)]
                k = max(act, key=lambda n: sims[n - 1]) - 1
                info.update(sims=[None if s is None else round(s, 2) for s in sims], best=k + 1, sim=round(sims[k], 2))
                full = self.max and len(act) >= self.max
                if sims[k] >= self.th or dur < self.min_new or full:
                    self.cents[k] = self.cents[k] + v
                    info['reason'] = 'match' if sims[k] >= self.th else ('short' if dur < self.min_new else 'cap')
                    return k + 1, info
                info['reason'] = 'new'
            else:
                info['reason'] = 'first'
            self.cents.append(v.copy())
            return len(self.cents), info

    def merge(self, src, dst):
        """화자 src를 dst로 합침. 이후 판단에서 src는 쓰지 않고 dst 중심에 src 특징을 더함."""
        with self.lock:
            n = len(self.cents)
            if not (1 <= src <= n and 1 <= dst <= n) or src == dst or src in self.merged or dst in self.merged:
                return False
            self.cents[dst - 1] = self.cents[dst - 1] + self.cents[src - 1]
            self.merged[src] = dst
            return True


class AltWorker:
    """같은 구간을 다른 설정으로 다시 인식하는 작업 스레드. 메인 전사를 막지 않음.
    여러 회의가 하나를 같이 씀 (스레드 하나라 회의가 늘어도 이 작업이 쓰는 CPU는 코어 하나를 넘지 않음).
    결과는 submit 때 받은 on_event로 보냄"""

    def __init__(self, model_dir, on_event=None):
        self.recs = [('chunk-16', make_rec(model_dir, '16', 'modified_beam_search')),
                     ('chunk-64 greedy', make_rec(model_dir, '64', 'greedy_search'))]
        self.on_event, self.q = on_event, queue.Queue()
        self.cv, self.left = threading.Condition(), collections.Counter()   # 보낼 곳(on_event)별 남은 작업 수
        threading.Thread(target=self._run, daemon=True).start()

    def submit(self, i, seg, main_text, on_event=None):
        cb = on_event or self.on_event
        with self.cv: self.left[id(cb)] += 1
        self.q.put((i, seg, main_text, cb))

    def _run(self):
        while True:
            i, seg, main, cb = self.q.get()
            try:
                alts, seen = [], {squash(main)}
                for name, rec in self.recs:
                    t = text_conf(decode(rec, seg))[0]
                    if t and re.search('[가-힣]', t) and squash(t) not in seen:
                        alts.append({'name': name, 'text': t}); seen.add(squash(t))
                if alts: cb({'type': 'alt', 'id': i, 'alts': alts})
            finally:
                with self.cv:
                    self.left[id(cb)] -= 1
                    if self.left[id(cb)] <= 0: del self.left[id(cb)]
                    self.cv.notify_all()
                self.q.task_done()

    def drain(self, on_event=None, timeout=None):
        """on_event로 보낼 작업이 끝날 때까지 기다림 (없으면 모든 작업). 다른 회의 작업은 기다리지 않음"""
        if on_event is None: self.q.join(); return
        with self.cv: self.cv.wait_for(lambda: self.left[id(on_event)] <= 0, timeout)


class BatchDecoder:
    """여러 회의의 스트림을 모아 한 번에 디코딩 (decode_streams).
    회의 스레드가 decode(s)를 부르면 대기열에 넣고, 그 스트림이 더 디코딩할 것이 없어질 때까지 기다림
    (기다리는 동안 그 회의는 스트림을 건드리지 않음). 디코딩 스레드 threads개가 대기열에서 최대 batch개씩 가져가고,
    첫 요청 뒤 gather초 동안 더 모아서 묶음을 키움. 스레드 하나로 전부 묶으면 코어 1개만 써서, 스레드 여러 개가 나눠 맡음"""

    def __init__(self, rec, threads=1, batch=12, gather=0.03):
        self.rec, self.threads, self.batch, self.gather = rec, max(1, int(threads)), max(1, int(batch)), max(0.0, gather)
        self.q = queue.Queue()
        for i in range(self.threads):
            threading.Thread(target=self._run, name=f'decode-{i}', daemon=True).start()

    def decode(self, s):
        if not self.rec.is_ready(s): return
        job = [s, threading.Event(), None]
        self.q.put(job); job[1].wait()
        if job[2] is not None: raise job[2]

    def _run(self):
        while True:
            jobs = [self.q.get()]
            end = time.monotonic() + self.gather
            while len(jobs) < self.batch:
                left = end - time.monotonic()
                try: jobs.append(self.q.get(timeout=left) if left > 0 else self.q.get_nowait())
                except queue.Empty: break
            try:
                while True:
                    ready = [j[0] for j in jobs if self.rec.is_ready(j[0])]
                    if not ready: break
                    self.rec.decode_streams(ready)
            except Exception as e:   # 묶음 안의 회의 스레드들에 오류를 돌려줌 (그 회의만 닫힘)
                for j in jobs: j[2] = e
            finally:
                for j in jobs: j[1].set()


class Shared:
    """여러 회의가 같이 쓰는 모델: 메인 인식기, 화자 임베딩 추출기, 다른 인식 결과 작업.
    한 번만 올려 두고 회의마다 Engine(on_event, shared=…)로 상태만 새로 만듦.
    인식기 하나에서 스트림을 여럿 만들어 스레드마다 하나씩 디코딩함 (스트림이 디코딩 상태를 들고 있음)
    VAD는 상태가 모델 객체 안에 있어 회의마다 따로 만듦 (Engine)"""

    def __init__(self, model_dir=None, vad_model=None, chunk=DEFAULTS['chunk'], hotwords=DEFAULTS['hotwords'],
                 hotwords_score=DEFAULTS['hotwords_score'], spk_model=None, diar=True, alt=True, end_silence=0.8,
                 max_len=DEFAULTS['max_len'], blank_penalty=DEFAULTS['blank_penalty'],
                 batch=False, decode_threads=1, decode_batch=12, decode_gather=0.03):
        """batch: 묶어서 디코딩 (BatchDecoder). 끄면 회의 스레드가 각자 decode_stream을 부름 (지금까지와 같은 결과)"""
        model_dir = model_dir or f'{DEFAULT_MODELS}/zipformer-174m'
        self.vad_model = vad_model or f'{DEFAULT_MODELS}/speaker/silero_vad.onnx'
        if not os.path.exists(self.vad_model):
            raise FileNotFoundError(f'VAD 모델 없음: {self.vad_model}')
        self.rec = make_rec(model_dir, chunk, 'modified_beam_search', endpoint=True, hotwords=hotwords, hotwords_score=hotwords_score,
                            end_silence=end_silence, max_len=max_len, blank_penalty=blank_penalty)   # VAD 보완 다시 인식도 이 인식기를 씀
        self.max_len, self.end_silence = max_len, end_silence   # 인식기 끊기 설정과 Engine의 강제 분할 판단이 같은 값을 써야 함
        self.ex = make_extractor(spk_model or f'{DEFAULT_MODELS}/speaker/nemo_en_titanet_small.onnx') if diar else None
        self.alt = AltWorker(model_dir) if alt else None
        self.decoder = BatchDecoder(self.rec, decode_threads, decode_batch, decode_gather) if batch else None


class Engine:
    def __init__(self, on_event, model_dir=None, vad_model=None, chunk=DEFAULTS['chunk'], hotwords=DEFAULTS['hotwords'],
                 hotwords_score=DEFAULTS['hotwords_score'], wait=2.0, min_gap=0.5, recover=True, keep_seconds=120,
                 spk_model=None, diar=True, alt=True, max_speakers=0, end_silence=0.8, max_len=DEFAULTS['max_len'],
                 overlap=DEFAULTS['overlap'], blank_penalty=DEFAULTS['blank_penalty'], shared=None, terms=None):
        """shared: 다른 회의와 같이 쓰는 모델 (Shared). 없으면 이 엔진 전용으로 만듦 (지금까지와 같은 결과).
        terms: 단어장 (terms.Dictionary). 없으면 바꾸지 않음 (맨 위 설명 '단어장')
        shared를 주면 모델·인식 설정(model_dir, chunk, hotwords*, spk_model, diar, alt, end_silence, max_len, blank_penalty)은 shared 것을 씀"""
        if shared is None:
            shared = Shared(model_dir, vad_model, chunk, hotwords, hotwords_score, spk_model, diar, alt, end_silence, max_len, blank_penalty)
        self.shared = shared
        self.rec = shared.rec
        self._decode = shared.decoder.decode if shared.decoder else self._decode_one
        self.max_len, self.overlap, self.end_silence = shared.max_len, overlap, shared.end_silence
        self.shift = 0.0     # 인식기 시각 - 실제 시각 (강제 분할 때 소리를 다시 넣은 만큼 앞섬)
        self.seg_len = 0.0   # 지금 줄을 시작한 뒤 인식기에 넣은 소리 길이 (강제 분할 판단용)
        self.dedup = None    # 강제 분할 직후: {'t': 앞 줄 마지막 글자 실제 시각, 'cut': 끊은 시각, 'tail': 앞 줄 끝 글자}
        self.diar = Diarizer(None, max_speakers=max_speakers, ex=shared.ex) if shared.ex else None
        self.alt = shared.alt
        cfg = sherpa_onnx.VadModelConfig()
        cfg.silero_vad.model = shared.vad_model; cfg.silero_vad.threshold = 0.5
        cfg.silero_vad.min_silence_duration = 0.25; cfg.silero_vad.min_speech_duration = 0.25
        cfg.silero_vad.max_speech_duration = 120; cfg.sample_rate = SR; cfg.num_threads = 1
        self.vad = sherpa_onnx.VoiceActivityDetector(cfg, buffer_size_in_seconds=60)
        self.win = cfg.silero_vad.window_size
        self.on_event, self.wait, self.min_gap, self.recover_on = on_event, wait, min_gap, recover
        self.terms = terms
        self.hotwords = ''          # 이 회의의 핫워드 (/로 이음). 기본 파일 목록은 인식기에 이미 있음
        self.next_hotwords = None   # set_terms로 받아 다음 줄부터 쓸 핫워드 (None이면 바뀐 것 없음)
        # 다른 인식 결과는 처음 받은 on_event로 보냄 (서버가 on_event를 시간 재기용으로 감싸도 그대로). AltWorker가 보낼 곳별로
        # 남은 작업을 세므로 같은 함수 객체를 계속 씀
        self.alt_event = lambda ev, _f=on_event: _f(self._terms(ev))
        self.keep = keep_seconds
        self.s = self.rec.create_stream()
        self.fed = 0.0; self.buf = np.zeros(0, np.float32); self.buf_t0 = 0.0  # 최근 소리 (메모리에만)
        self.vad_q = np.zeros(0, np.float32); self.cover = []; self.pending = []
        self.next_id = 0; self.cur_id = None; self.shown = ''
        self.restart = False   # 화면 지우기 때 서버가 켬: 다음 소리부터 새 줄로 시작 (지우기 전에 시작한 줄에 이어 붙어 버려지는 것을 막음)

    def _terms(self, ev):
        """단어장으로 text를 바꾼 이벤트 (바뀐 것이 없으면 받은 그대로). 바뀐 줄에는 raw를 붙임"""
        if not self.terms: return ev
        if ev['type'] in ('partial', 'final', 'recovered'):
            text, conf = self.terms.apply(ev['text'], ev.get('conf'))
            if text == ev['text']: return ev
            ev = dict(ev, text=text, raw=ev['text'])
            if 'conf' in ev: ev['conf'] = conf
        elif ev['type'] == 'alt':
            ev = dict(ev, alts=[dict(a, text=self.terms.apply(a['text'])[0]) for a in ev['alts']])
        return ev

    def set_terms(self, terms, hotwords):
        """회의별 단어장(terms.Dictionary)과 핫워드(/로 이은 문자열)로 바꿈. 단어장은 바로, 핫워드는 다음 줄부터"""
        self.terms = terms
        self.next_hotwords = hotwords

    def _next_stream(self, s):
        """줄이 끝나 인식기를 다시 쓸 때: 새 핫워드가 와 있으면 새 스트림, 아니면 같은 스트림을 비워 씀"""
        hw, self.next_hotwords = self.next_hotwords, None
        if hw is None:
            self.rec.reset(s); return s
        self.hotwords = hw
        n = self.rec.create_stream(hotwords=hw) if hw else self.rec.create_stream()
        # 예열 (WARM 참고): 직전 소리를 넣어 인코더 상태를 채우고 결과만 비움 (reset은 인코더 상태와 시각을 이어 감).
        # 새 스트림의 시각 0 = 지금 - 예열 길이. 예열 소리 중 아직 계산하지 않은 끝부분은 옛 스트림을 reset했을 때처럼 다음 줄로 이어짐
        warm = self._audio(self.fed - WARM, self.fed)
        if len(warm):
            n.accept_waveform(SR, warm); self._decode(n); self.rec.reset(n)
        self.shift = len(warm) / SR - self.fed
        self.s = n
        return n

    def _out(self, ev):
        self.on_event(self._terms(ev))

    def _decode_one(self, s):
        while self.rec.is_ready(s): self.rec.decode_stream(s)

    def _new_id(self):
        self.next_id += 1
        return self.next_id

    def _span(self, r):
        t = r.start_time - self.shift
        return (t + r.timestamps[0], t + r.timestamps[-1] + 0.2) if len(r.timestamps) else None

    def _trim(self, r):
        """강제 분할 뒤 새 줄 결과에서 앞 줄과 겹친 앞부분 글자를 뺀 결과 (겹친 글자가 없으면 r 그대로)."""
        d = self.dedup
        if not d or not len(r.timestamps): return r
        t0 = r.start_time - self.shift
        toks, tss = list(r.tokens), list(r.timestamps)
        k = 0
        while k < len(toks) and t0 + tss[k] <= d['t']: k += 1   # 앞 줄이 이미 낸 소리 구간의 글자
        cand = [i for i in range(k, len(toks)) if t0 + tss[i] < d['cut']][:DEDUP_CHARS]
        head = ''.join(toks[i].replace('▁', '') for i in cand)
        best = next((n for n in range(min(len(head), len(d['tail'])), 0, -1) if head[:n] == d['tail'][-n:]), 0)
        n = 0
        while n < best and k < len(toks):   # 글자 시각이 늦게 찍혀 위에서 빠져나간 중복
            n += len(toks[k].replace('▁', '')); k += 1
        if not k: return r
        return types.SimpleNamespace(tokens=toks[k:], ys_probs=list(r.ys_probs)[k:], timestamps=tss[k:],
                                     start_time=r.start_time, text=''.join(toks[k:]).replace('▁', ' ').strip())

    def _audio(self, t0, t1):
        b0, b1 = max(self.buf_t0, t0), min(self.fed, t1)
        return self.buf[int((b0 - self.buf_t0) * SR):int((b1 - self.buf_t0) * SR)].copy()

    def feed(self, c):
        """0.1초 안팎의 float32 모노 16kHz 소리."""
        s, rec = self.s, self.rec
        if self.restart:   # 말하던 줄은 버리고(지우기 전 내용) 인식기를 새로 시작
            self.restart = False
            self._decode(s)
            s = self._next_stream(s); self.cur_id = None; self.shown = ''; self.seg_len = 0.0; self.dedup = None
            self.pending = [q for q in self.pending if q[1] > self.fed]
        s.accept_waveform(SR, c); self.fed += len(c) / SR; self.seg_len += len(c) / SR
        self.buf = np.concatenate([self.buf, c])
        if len(self.buf) > SR * self.keep:
            cut = len(self.buf) - SR * self.keep; self.buf = self.buf[cut:]; self.buf_t0 += cut / SR
        self._decode(s)
        raw = rec.get_result_all(s); r = self._trim(raw)
        cur = self._span(r); text = text_conf(r)[0]  # 확정 줄과 같게 띄어쓰기 포함
        if rec.is_endpoint(s):
            # 쉼이 아니라 최대 길이로 끊김: 줄이 최대 길이에 닿았고, 마지막 글자 뒤 쉼이 쉼 기준보다 짧음
            tail = self.seg_len - (raw.timestamps[-1] if len(raw.timestamps) else 0.0)
            forced = self.seg_len >= self.max_len - 0.3 and tail < self.end_silence
            if text and cur: self._final(cur, r)
            elif self.cur_id is not None: self._out({'type': 'drop', 'id': self.cur_id})   # 말하는 중으로 내보낸 줄을 버림
            self.dedup = None
            if forced and self.overlap > 0 and len(raw.timestamps):
                self.dedup = {'t': raw.start_time - self.shift + raw.timestamps[-1], 'cut': self.fed, 'tail': squash(text)[-DEDUP_CHARS:]}
            s = self._next_stream(s); cur = None; self.cur_id = None; self.shown = ''; self.seg_len = 0.0
            if forced and self.overlap > 0:   # 걸쳐 있던 단어를 새 줄에서 다시 듣게 함 (겹친 글자는 _trim이 뺌)
                seg = self._audio(self.fed - self.overlap, self.fed)
                s.accept_waveform(SR, seg); self.shift += len(seg) / SR; self.seg_len = len(seg) / SR
                self._decode(s)
        elif text and text != self.shown and cur:
            if self.cur_id is None: self.cur_id = self._new_id()
            self.shown = text
            self._out({'type': 'partial', 'id': self.cur_id, 'start': round(cur[0], 2), 'text': text})
        if self.recover_on:
            self.vad_q = np.concatenate([self.vad_q, c])
            while len(self.vad_q) >= self.win:
                self.vad.accept_waveform(self.vad_q[:self.win]); self.vad_q = self.vad_q[self.win:]
            while not self.vad.empty():
                vs = self.vad.front.start / SR; self.pending.append((vs, vs + len(self.vad.front.samples) / SR)); self.vad.pop()
            for seg in [q for q in self.pending if self.fed >= q[1] + self.wait]:
                self.pending.remove(seg); self._recover(seg[0], seg[1], cur)

    def _speaker(self, t0, t1):
        """t0~t1 구간 (화자 번호, 판단 근거). 화자 판별을 끄거나 너무 짧으면 (None, None)."""
        if not self.diar: return None, None
        seg = self._audio(t0, t1)
        return self.diar.assign(seg, t1 - t0) if len(seg) >= SR * 0.3 else (None, None)

    def _final(self, cur, r):
        i = self.cur_id or self._new_id()
        end = min(cur[1], self.fed)
        self.cover.append((cur[0], end))
        text, conf = text_conf(r)
        spk, spk_info = self._speaker(cur[0] - 0.2, end + 0.1)  # PoC와 같은 범위: 첫 글자 -0.2초 ~ 마지막 글자 +0.3초
        self._out({'type': 'final', 'id': i, 'start': round(cur[0], 2), 'end': round(end, 2),
                   'text': text, 'conf': conf, 'spk': spk, 'spk_info': spk_info, 'kind': line_kind(text)})
        if self.alt and any(c < LOW_CONF for c in conf):
            self.alt.submit(i, self._audio(cur[0] - 0.2, end + 0.2), text, self.alt_event)

    def _recover(self, vs, ve, cur):
        cov = sorted(self.cover + ([cur] if cur else []))
        gaps, x = [], vs
        for c0, c1 in cov:
            if c1 <= x or c0 >= ve: continue
            if c0 > x: gaps.append((x, c0))
            x = max(x, c1)
        if x < ve: gaps.append((x, ve))
        for g0, g1 in gaps:
            if g1 - g0 < self.min_gap: continue
            seg = self._audio(g0 - 0.2, g1 + 0.2)
            if len(seg) < SR * 0.3: continue
            text, conf = text_conf(decode(self.rec, seg, self.hotwords))
            if re.search('[가-힣]', text):
                self.cover.append((g0, g1))
                i = self._new_id(); spk, spk_info = self._speaker(g0 - 0.2, g1 + 0.2)
                self._out({'type': 'recovered', 'id': i, 'start': round(g0, 2), 'end': round(g1, 2),
                           'text': text, 'conf': conf, 'spk': spk, 'spk_info': spk_info, 'kind': line_kind(text)})
                if self.alt: self.alt.submit(i, seg, text, self.alt_event)

    def finish(self):
        s, rec = self.s, self.rec
        s.accept_waveform(SR, np.zeros(int(SR * 0.8), np.float32)); s.input_finished()
        self._decode(s)
        r = self._trim(rec.get_result_all(s)); cur = self._span(r)
        if r.text.strip() and cur: self._final(cur, r)
        elif self.cur_id is not None: self._out({'type': 'drop', 'id': self.cur_id})
        if self.alt: self.alt.drain(self.alt_event)
