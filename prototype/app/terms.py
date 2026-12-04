"""회의 용어: 핫워드(인식할 때 점수를 더 줌)와 단어장(인식이 끝난 글자를 정해진 표기로 바꿈). SCRUM-467

설계: docs/terms-design.md. 한 행에 발음(pron)과 표기(display)를 같이 둠
  기본 파일 app/terms.tsv: 한 줄에 "발음<탭>표기<탭>hotword", 표기가 없으면 발음만. 빈 줄과 #으로 시작하는 줄은 건너뜀
  - hotword 칸: 비었거나 1이면 핫워드로 씀, 0이면 단어장에만 씀 (2026-12-01). 단어장은 인식에 영향이 없어 넉넉히 넣어도 되고,
    핫워드는 목록이 길수록 다른 말을 끌어올 수 있어 모델이 실제로 틀리는 말만 넣음. 잘못 들린 형태(에이비아이 → API)도 0으로
  - 핫워드: sherpa-onnx 핫워드 파일에는 탭을 넣을 수 없어 핫워드인 발음만 뽑은 임시 파일을 만들어 넘김 (hotword_file)
  - 표기가 있는 행은 hotword와 상관없이 단어장으로 씀 (Dictionary)

단어장 바꾸기 규칙 (Dictionary.apply)
  - 줄 맨 앞이나 띄어쓰기 바로 뒤(단어 시작)에서만 바꿈. 단어 가운데의 같은 글자는 그대로 둠
  - 비교할 때 줄의 띄어쓰기는 건너뜀 (모델이 띄어쓰기를 제멋대로 넣음: "엘엘 엠" → "LLM")
  - 발음 뒤에 붙은 글자(조사)는 그대로 둠 ("엘엘엠을" → "LLM을")
  - 같은 자리에서는 긴 발음부터 맞춰 봄
  - 띄어쓰기를 뺀 발음이 2글자 이하인 행은 받지 않음 (흔한 말과 겹칠 위험)
  - 글자별 확신도는 바뀐 표기 글자마다 원래 구간(띄어쓰기 제외)의 최솟값. 글자 수가 달라져도 text와 길이가 맞게 함

회의별 용어 (SCRUM-468): 백엔드 GET /internal/meetings/{id}/terms가 준 행을 기본 파일 위에 겹침
  - parse_terms: 응답의 terms를 검사해 (발음, 표기, hotword) 행으로. 발음은 띄어쓰기를 빼고 한글만 받음,
    최대 MAX_TERMS개 (상한은 BE가 정하지만 잘못된 응답에 대비한 안전장치. 200은 추정값, SCRUM-469에서 측정)
  - merged: 같은 발음이면 받은 행이 이김. 받은 행의 표기가 비었으면 "이 회의에서는 바꾸지 않음"
  - hotword_string: hotword=true인 발음을 /로 이은 문자열 → create_stream(hotwords=...). 기본 파일 목록에 더해짐 (측정)
"""
import atexit, os, re, tempfile

MIN_PRON = 3   # 단어장에 넣는 발음의 최소 글자 수 (띄어쓰기 제외)
MAX_TERMS = 200   # 회의별로 받는 행의 최대 개수 (추정값)
_HANGUL = re.compile(r'[가-힣]+')


_HOTWORD = {'': True, '1': True, 'true': True, '0': False, 'false': False}


def load(path):
    """기본 파일 → [(발음, 표기 또는 None, hotword)]. 탭이 없는 줄(예전 hotwords.txt 형식)은 발음만 있는 핫워드로 봄"""
    rows = []
    with open(path, encoding='utf-8') as f:
        for n, line in enumerate(f, 1):
            line = line.rstrip('\r\n')
            if not line.strip() or line.lstrip().startswith('#'): continue
            cols = line.split('\t')
            if len(cols) > 3: raise ValueError(f'{path}:{n}: 칸이 4개 이상 (발음<탭>표기<탭>hotword)')
            pron = cols[0].strip()
            if not pron: raise ValueError(f'{path}:{n}: 발음이 비어 있음')
            disp = (cols[1].strip() or None) if len(cols) > 1 else None
            hw = _HOTWORD.get(cols[2].strip().lower()) if len(cols) > 2 else True
            if hw is None: raise ValueError(f'{path}:{n}: hotword 칸은 1·0 (또는 비움)')
            if not hw and not disp: raise ValueError(f'{path}:{n}: 단어장에만 쓰는 행(hotword 0)은 표기가 있어야 함')
            rows.append((pron, disp, hw))
    return rows


_tmp = {}   # 원본 경로 → 발음만 뽑은 임시 파일 (프로세스가 끝날 때 지움)


def hotword_file(path):
    """핫워드 파일 경로(두 칸 형식) → 엔진에 넘길 발음만 있는 파일 경로. 빈 값이면 '' (핫워드 끔)
    인식기를 만드는 동안 이 파일을 읽으므로, 프로세스가 끝날 때까지 남겨 둠 (같은 경로는 한 번만 만듦)"""
    if not path: return ''
    key = os.path.abspath(path)
    if key not in _tmp:
        fd, tmp = tempfile.mkstemp(prefix='stt-hotwords-', suffix='.txt')
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            f.write(''.join(p + '\n' for p, _, hw in load(path) if hw))
        atexit.register(lambda t=tmp: os.path.exists(t) and os.remove(t))
        _tmp[key] = tmp
    return _tmp[key]


class Dictionary:
    """발음 → 표기 바꾸기. 같은 발음이 여러 번 나오면 처음 것을 씀"""

    def __init__(self, rows):
        seen, self.size = set(), 0
        self.by_first = {}   # 발음 첫 글자 → [(발음, 표기)] 긴 것부터
        for row in rows:   # (발음, 표기) 또는 (발음, 표기, hotword). hotword는 단어장과 상관없음
            pron, disp = row[0], row[1]
            p = re.sub(r'\s+', '', pron)
            if not disp or len(p) < MIN_PRON or p in seen or p == disp: continue
            seen.add(p); self.size += 1
            self.by_first.setdefault(p[0], []).append((p, disp))
        for v in self.by_first.values(): v.sort(key=lambda r: -len(r[0]))

    @classmethod
    def from_file(cls, path):
        return cls(load(path) if path else [])

    def __bool__(self):
        return self.size > 0

    def _match(self, text, i):
        """text[i]에서 시작하는 발음 → (끝 위치, 표기). 없으면 None"""
        for pron, disp in self.by_first.get(text[i], ()):
            j, k = i, 0
            while j < len(text) and k < len(pron):
                if text[j] == ' ' and k: j += 1; continue
                if text[j] != pron[k]: break
                j += 1; k += 1
            if k == len(pron): return j, disp
        return None

    def apply(self, text, conf=None):
        """(text, conf) → (바꾼 text, 맞춘 conf). 바뀐 것이 없으면 받은 값 그대로.
        conf: text 글자별 확신도. 없거나 text와 길이가 다르면 바뀐 줄의 conf는 None"""
        if not self or not text: return text, conf
        cf = conf if conf is not None and len(conf) == len(text) else None
        out, oc, i, hit = [], [], 0, False
        while i < len(text):
            m = self._match(text, i) if i == 0 or text[i - 1] == ' ' else None
            if m:
                j, disp = m
                if cf is not None:
                    lo = min((c for ch, c in zip(text[i:j], cf[i:j]) if ch != ' '), default=1.0)
                    oc.extend(1.0 if ch == ' ' else lo for ch in disp)
                out.append(disp); i = j; hit = True
            else:
                out.append(text[i])
                if cf is not None: oc.append(cf[i])
                i += 1
        if not hit: return text, conf
        return ''.join(out), (oc if cf is not None else None)


def parse_terms(items, limit=MAX_TERMS):
    """백엔드 응답의 terms 목록 → ([(발음, 표기 또는 None, hotword)], 버린 개수). 형식이 틀린 행은 버림"""
    rows, dropped, seen = [], 0, set()
    for t in items if isinstance(items, list) else []:
        pron = t.get('pron') if isinstance(t, dict) else None
        pron = re.sub(r'\s+', '', pron) if isinstance(pron, str) else ''
        disp = t.get('display') if isinstance(t, dict) else None
        if not _HANGUL.fullmatch(pron) or pron in seen or not (disp is None or isinstance(disp, str)) or len(rows) >= limit:
            dropped += 1; continue
        seen.add(pron)
        rows.append((pron, (disp or '').strip() or None, t.get('hotword') is not False))
    return rows, dropped


def merged(base, rows):
    """기본 행 [(발음, 표기[, hotword])] 위에 받은 행 [(발음, 표기, hotword)]을 겹친 [(발음, 표기)]. 같은 발음이면 받은 행이 이김"""
    out = {re.sub(r'\s+', '', r[0]): (r[0], r[1]) for r in base}
    for p, d, _ in rows: out[p] = (p, d)
    return list(out.values())


def hotword_string(rows, score=None):
    """받은 행 중 hotword=true인 발음을 /로 이은 문자열 (sherpa-onnx create_stream의 구분자는 /, 측정).
    score를 주면 낱말마다 " :score"를 붙여 이 낱말들만 그 점수로 밀어줌. 기본 파일 핫워드는 전체 점수(--hotwords-score) 그대로.
    근거 (2026-12-04, docs/notes.md): 전체 점수를 2.0으로 올리면 우리 회의에서 빠지는 글자가 152 → 188자로 늘었지만,
    회의별 핫워드에만 점수를 붙이면 기본 핫워드는 그대로이고 용어 맞힘은 전체를 올린 것과 같았음"""
    suffix = f' :{float(score)}' if score else ''   # 효과를 확인한 형식(" :3.0")과 같게 소수점까지
    return '/'.join(p + suffix for p, _, hw in rows if hw)
