"""회의 용어(단어장) 규칙 시험 (SCRUM-467). 모델 없이 돎: python -m unittest discover -s tools -p 'test_terms.py'"""
import os, sys, tempfile, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / 'app'))
import terms  # noqa: E402

ROWS = [('엘엘엠', 'LLM'), ('에이더블유에스', 'AWS'), ('씨피유', 'CPU'), ('플라우드', None), ('플라우드노트', 'Plaud Note'),
        ('디비', 'DB'), ('피지벡터', 'pgvector')]


class ApplyTest(unittest.TestCase):
    def setUp(self):
        self.d = terms.Dictionary(ROWS)

    def t(self, text):
        return self.d.apply(text)[0]

    def test_particle_kept(self):
        self.assertEqual(self.t('엘엘엠을 붙여서'), 'LLM을 붙여서')
        self.assertEqual(self.t('에이더블유에스랑 씨피유가'), 'AWS랑 CPU가')

    def test_spaces_ignored(self):
        self.assertEqual(self.t('엘엘 엠 써요'), 'LLM 써요')
        self.assertEqual(self.t('에이 더블유 에스'), 'AWS')

    def test_word_start_only(self):
        self.assertEqual(self.t('그씨피유가'), '그씨피유가')
        self.assertEqual(self.t('저 씨피유'), '저 CPU')

    def test_longest_first(self):
        self.assertEqual(self.t('플라우드노트로'), 'Plaud Note로')

    def test_no_display_and_short_pron_skipped(self):
        self.assertEqual(self.t('플라우드 써요'), '플라우드 써요')   # 표기 없음 → 핫워드로만
        self.assertEqual(self.t('디비 연결'), '디비 연결')           # 2글자 → 받지 않음
        self.assertEqual(self.d.size, 5)

    def test_unchanged_returns_same_objects(self):
        text, conf = '그냥 문장', [0.9] * 5
        out = self.d.apply(text, conf)
        self.assertIs(out[0], text); self.assertIs(out[1], conf)

    def test_conf_length_and_min(self):
        text = '에이더블유에스 좋아'
        conf = [0.9, 0.2, 0.8, 0.7, 0.9, 0.6, 0.5, 1.0, 0.9, 0.9]
        out, oc = self.d.apply(text, conf)
        self.assertEqual(out, 'AWS 좋아')
        self.assertEqual(len(oc), len(out))
        self.assertEqual(oc, [0.2, 0.2, 0.2, 1.0, 0.9, 0.9])

    def test_conf_skips_inner_space(self):
        out, oc = self.d.apply('엘엘 엠', [0.9, 0.8, 1.0, 0.7])
        self.assertEqual((out, oc), ('LLM', [0.7, 0.7, 0.7]))

    def test_conf_none_or_mismatched(self):
        self.assertEqual(self.d.apply('엘엘엠', None), ('LLM', None))
        self.assertEqual(self.d.apply('엘엘엠', [0.5]), ('LLM', None))

    def test_empty_dictionary(self):
        d = terms.Dictionary([('플라우드', None)])
        self.assertFalse(d)
        self.assertEqual(d.apply('엘엘엠', [1.0] * 3), ('엘엘엠', [1.0] * 3))


class FileTest(unittest.TestCase):
    def write(self, body):
        fd, p = tempfile.mkstemp(suffix='.tsv'); os.close(fd)
        Path(p).write_text(body, encoding='utf-8'); self.addCleanup(os.remove, p)
        return p

    def test_load_and_hotword_file(self):
        p = self.write('# 주석\n엘엘엠\tLLM\n\n플라우드\n알엔알\tR&R\t1\n에이비아이\tAPI\t0\n피알리\tPRD\tfalse\n')
        self.assertEqual(terms.load(p), [('엘엘엠', 'LLM', True), ('플라우드', None, True), ('알엔알', 'R&R', True),
                                         ('에이비아이', 'API', False), ('피알리', 'PRD', False)])
        hw = terms.hotword_file(p)   # 단어장에만 쓰는 행(hotword 0)은 핫워드 파일에 넣지 않음
        self.assertEqual(Path(hw).read_text(encoding='utf-8'), '엘엘엠\n플라우드\n알엔알\n')
        d = terms.Dictionary.from_file(p)   # 단어장에는 들어감
        self.assertEqual(d.apply('에이비아이 문서와 피알리')[0], 'API 문서와 PRD')
        self.assertEqual(terms.hotword_file(p), hw)   # 같은 경로는 한 번만 만듦
        self.assertEqual(terms.hotword_file(''), '')

    def test_bad_rows(self):
        with self.assertRaises(ValueError): terms.load(self.write('가나다\tA\t1\tx\n'))   # 칸 4개
        with self.assertRaises(ValueError): terms.load(self.write('가나다\tA\t2\n'))       # hotword 칸 값
        with self.assertRaises(ValueError): terms.load(self.write('가나다\t\t0\n'))        # 단어장만인데 표기 없음
        with self.assertRaises(ValueError): terms.load(self.write('\tLLM\n'))

    def test_default_file(self):
        rows = terms.load(Path(__file__).parents[1] / 'app/terms.tsv')
        self.assertEqual(len(rows), 454)
        self.assertEqual(sum(hw for _, _, hw in rows), 52)   # 핫워드
        d = terms.Dictionary(rows)
        self.assertEqual(d.size, 419)
        # 단어장에만 쓰는 행도 바뀌고, 겹치지 않음 (씨아이씨디가 CI/CD 한 덩어리로)
        self.assertEqual(d.apply('에이비아이 문서랑 씨아이 씨디 붙이고 백인드 쪽')[0], 'API 문서랑 CI/CD 붙이고 백엔드 쪽')
        # 도구 이름은 영어 표기로, 긴 이름이 먼저 (오픈에이아이가 에이아이보다)
        self.assertEqual(d.apply('오픈에이아이랑 마이에스큐엘 허깅 페이스')[0], 'OpenAI랑 MySQL Hugging Face')
        self.assertEqual(d.apply('엘엘엠이랑 피지벡터 벡터디비')[0], 'LLM이랑 pgvector 벡터DB')
        # 비슷하게 시작하는 약어끼리 섞이지 않음 (큐앤에이/큐에이, 에이비테스트/에이비아이), 외래어 표기 통일
        self.assertEqual(d.apply('큐앤에이 큐에이 에이비테스트 에이비아이')[0], 'Q&A QA A/B 테스트 API')
        self.assertEqual(d.apply('컨퍼런스 대쉬보드를 메뉴얼에')[0], '콘퍼런스 대시보드를 매뉴얼에')
        # 회의에서 많이 쓰는 약어, 긴 발음 먼저 (에이알에스가 에이알보다, 에이치알디가 에이치알보다)
        self.assertEqual(d.apply('아이티 기업 티에프 팀 에이알에스 에이알 에이치알디 에이치알')[0], 'IT 기업 TF 팀 ARS AR HRD HR')
        # 띄어쓰기를 건너 잘못 합쳐지던 행은 뺌 (오케이 알겠습니다 → OKR, 이 티에프 → ETF)
        self.assertEqual(d.apply('오케이 알겠습니다 이 티에프 팀')[0], '오케이 알겠습니다 이 TF 팀')


class MeetingTermsTest(unittest.TestCase):
    """회의별 용어 (SCRUM-468): 백엔드 응답 검사, 기본 파일 위에 겹치기, 핫워드 문자열"""

    def test_parse(self):
        rows, dropped = terms.parse_terms([
            {'pron': '테라폼', 'display': 'Terraform', 'hotword': True},
            {'pron': '피지 백터', 'display': 'pgvector', 'hotword': False},   # 띄어쓰기는 뺌
            {'pron': '플라우드', 'display': ''},                               # 빈 표기 → None, hotword 기본 참
            {'pron': 'LLM', 'display': 'LLM'},                                # 한글이 아님
            {'pron': '테라/폼', 'display': None},                              # 구분자와 겹침
            {'pron': '테라폼', 'display': 'TF'},                               # 같은 발음 두 번
            {'pron': '노션', 'display': 3},                                    # 표기 형식이 틀림
            'x', {'display': 'A'}])
        self.assertEqual(rows, [('테라폼', 'Terraform', True), ('피지백터', 'pgvector', False), ('플라우드', None, True)])
        self.assertEqual(dropped, 6)

    def test_parse_limit_and_bad_list(self):
        rows, dropped = terms.parse_terms([{'pron': f'가나다{chr(0xAC00 + i)}'} for i in range(5)], limit=3)
        self.assertEqual((len(rows), dropped), (3, 2))
        self.assertEqual(terms.parse_terms(None), ([], 0))

    def test_merged_received_wins(self):
        base = [('엘엘엠', 'LLM', True), ('노션', None, True), ('에스티티', 'STT', True)]
        rows = [('엘엘엠', None, True), ('테라폼', 'Terraform', True), ('피지백터', 'pgvector', False)]
        d = terms.Dictionary(terms.merged(base, rows))
        self.assertEqual(d.apply('엘엘엠 에스티티 테라폼 피지백터')[0], '엘엘엠 STT Terraform pgvector')   # 빈 표기가 기본을 덮음

    def test_hotword_string(self):
        rows = [('테라폼', 'Terraform', True), ('피지백터', 'pgvector', False), ('플라우드', None, True)]
        self.assertEqual(terms.hotword_string(rows), '테라폼/플라우드')
        self.assertEqual(terms.hotword_string([]), '')
        # 회의별 핫워드에만 점수를 붙임 (기본 파일 핫워드는 전체 점수 그대로)
        self.assertEqual(terms.hotword_string(rows, 2.0), '테라폼 :2.0/플라우드 :2.0')
        self.assertEqual(terms.hotword_string(rows, 1.5), '테라폼 :1.5/플라우드 :1.5')


if __name__ == '__main__':
    unittest.main()
