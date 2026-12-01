"""회의 용어: 핫워드(인식할 때 점수를 더 줌)와 단어장(인식이 끝난 글자를 정해진 표기로 바꿈). SCRUM-467

설계: docs/terms-design.md. 한 행에 발음(pron)과 표기(display)를 같이 둠
  기본 파일 app/terms.tsv: 한 줄에 "발음<탭>표기", 표기가 없으면 발음만. 빈 줄과 #으로 시작하는 줄은 건너뜀
  - 발음 칸은 모두 핫워드로 씀. sherpa-onnx 핫워드 파일에는 탭을 넣을 수 없어 발음만 뽑은 임시 파일을 만들어 넘김 (hotword_file)
  - 표기가 있는 행은 단어장으로 씀 (Dictionary)

단어장 바꾸기 규칙 (Dictionary.apply)
  - 줄 맨 앞이나 띄어쓰기 바로 뒤(단어 시작)에서만 바꿈. 단어 가운데의 같은 글자는 그대로 둠
  - 비교할 때 줄의 띄어쓰기는 건너뜀 (모델이 띄어쓰기를 제멋대로 넣음: "엘엘 엠" → "LLM")
  - 발음 뒤에 붙은 글자(조사)는 그대로 둠 ("엘엘엠을" → "LLM을")
  - 같은 자리에서는 긴 발음부터 맞춰 봄
  - 띄어쓰기를 뺀 발음이 2글자 이하인 행은 받지 않음 (흔한 말과 겹칠 위험)
  - 글자별 확신도는 바뀐 표기 글자마다 원래 구간(띄어쓰기 제외)의 최솟값. 글자 수가 달라져도 text와 길이가 맞게 함
"""
import atexit, os, re, tempfile

MIN_PRON = 3   # 단어장에 넣는 발음의 최소 글자 수 (띄어쓰기 제외)


def load(path):
    """두 칸 파일 → [(발음, 표기 또는 None)]. 탭이 없는 줄(예전 hotwords.txt 형식)은 발음만 있는 것으로 봄"""
    rows = []
    with open(path, encoding='utf-8') as f:
        for n, line in enumerate(f, 1):
            line = line.rstrip('\r\n')
            if not line.strip() or line.lstrip().startswith('#'): continue
            cols = line.split('\t')
            if len(cols) > 2: raise ValueError(f'{path}:{n}: 칸이 3개 이상 (발음<탭>표기)')
            pron = cols[0].strip()
            if not pron: raise ValueError(f'{path}:{n}: 발음이 비어 있음')
            rows.append((pron, (cols[1].strip() or None) if len(cols) == 2 else None))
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
            f.write(''.join(p + '\n' for p, _ in load(path)))
        atexit.register(lambda t=tmp: os.path.exists(t) and os.remove(t))
        _tmp[key] = tmp
    return _tmp[key]


class Dictionary:
    """발음 → 표기 바꾸기. 같은 발음이 여러 번 나오면 처음 것을 씀"""

    def __init__(self, rows):
        seen, self.size = set(), 0
        self.by_first = {}   # 발음 첫 글자 → [(발음, 표기)] 긴 것부터
        for pron, disp in rows:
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
