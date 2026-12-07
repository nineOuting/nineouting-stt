# prototype — 회의 실시간 전사 STT 서버 (로컬 실행)

회의 소리를 받아 한국어 전사문을 실시간으로 만들고, 백엔드로 0.5초마다 보내는 STT 서버의 프로토타입.
정식 서비스 흐름은 아래와 같고, 이 폴더에는 STT 서버와 그것을 시험하는 화면들이 들어 있음.

```text
작성자 브라우저 → STT 서버 : 소리 (WebSocket)
STT 서버 → 백엔드         : 전사 (0.5초마다)
백엔드 → AI 서버          : 요약용 전사
백엔드 → 브라우저         : 자막
```

## 빠른 시작

파이썬 3.12 이상 (numpy 2.5가 요구, 3.13에서 확인함). 인터넷 연결 필요 (패키지와 모델 약 160MB를 받음).

### 1. 설치

윈도우 (PowerShell)

```powershell
cd nineouting-stt\prototype
py -m venv .venv
.venv\Scripts\pip install --only-binary=:all: -r requirements.txt
```

`py`가 없다고 나오면 `python -m venv .venv` (Microsoft Store에서 설치한 파이썬).

맥

```bash
cd nineouting-stt/prototype
python3 -m venv .venv
.venv/bin/pip install --only-binary=:all: -r requirements.txt
```

### 2. 모델 받기

```bash
python tools/download_models.py          # 필수 모델만 (약 160MB) → prototype/models/
python tools/download_models.py --all    # 선택 기능용 모델까지 (약 360MB)
```

- 윈도우는 `python` 대신 `.venv\Scripts\python`, 맥은 `.venv/bin/python` (아래 명령도 같음)
- 공식 배포처에서 받아 체크섬(파일 지문)을 맞춰 보고, 맞을 때만 저장함. 이미 받은 파일은 건너뜀
- 선택 모델이 없으면 서버가 해당 기능(다른 인식 결과, 화자 번호)만 끄고 켜짐
- 모델을 다른 폴더에 두려면 `.env`의 `NINEOUTING_STT_MODELS`에 적음 (받기·서버 모두 그 폴더를 씀)

### 3. 마이크로 바로 확인

```bash
python app/server.py
```

- `http://localhost:8765` 를 열고 말하면 글자가 나타남. 끄기는 Ctrl+C
- 마이크가 여러 개면 `--list-devices`로 번호를 보고 `--device N`
- 처음 실행할 때 운영체제가 마이크 권한을 물을 수 있음 (윈도우: 설정 → 개인정보 → 마이크, 맥: 시스템 설정 → 개인정보 보호 및 보안 → 마이크)

### 4. 정식 서비스 흐름으로 확인 (브라우저 → STT → 백엔드)

터미널 두 개를 씀.

```bash
python tools/mock_backend.py                                         # 터미널 1: 가짜 백엔드
python app/server.py --input ws --backend-url http://127.0.0.1:8767  # 터미널 2: STT 서버
```

`http://localhost:8765/sender` 를 열고 "시작"을 누른 뒤 말함. 아래 화면 표 참고.

### 주소·포트 바꾸기 (필요할 때만)

기본값(8765·8770·8767, 이 컴퓨터에서만 접속)으로 위 순서가 그대로 됨. 포트가 겹치거나 백엔드 주소를 넣을 때만 설정 파일을 만듦.

```bash
copy .env.example .env      # 윈도우 (맥: cp .env.example .env)
```

`.env`에서 값만 고치고 서버를 다시 켬 (`BACKEND_URL`을 넣으면 `--backend-url` 없이 실행 가능). 항목 설명은 `.env.example` 안에 있음.
같은 값을 명령 옵션으로 주면 옵션이 우선함. `.env`는 깃에 올라가지 않음.

### 잘 안 될 때

| 증상 | 해결 |
|---|---|
| 설치에서 `No matching distribution` | 파이썬이 3.11 이하. 3.12 이상으로 `.venv`를 다시 만듦 |
| 모델 받기에서 `CERTIFICATE_VERIFY_FAILED` (맥) | python.org 파이썬이면 `/Applications/Python 3.x/Install Certificates.command`를 한 번 실행 |
| 서버 시작에서 `WinError 10013` 또는 `Address already in use` | 그 포트를 다른 프로그램이 쓰거나 윈도우가 예약함. `.env`에서 `STT_PORT`·`WS_PORT`·`MOCK_PORT`를 바꿈 |
| 모델 파일이 있는데 열지 못함 (윈도우) | 경로에 한글이 있으면 생길 수 있음 (미확인). `.env`의 `NINEOUTING_STT_MODELS`를 `C:\nineouting\models` 같은 영문 경로로 두고 모델을 다시 받음 |
| 마이크 장치를 열지 못함 | `--list-devices`로 목록을 보고 `--device 번호`로 다른 장치를 고름 |
| 끄는 중에 멈춘 것 같음 | 저장에 최대 약 10초 걸림 (백엔드가 응답하지 않으면 줄 전송을 2초 시도한 뒤 끔). 그래도 안 꺼지면 맥은 Ctrl+\, 윈도우는 터미널 창 닫기 |

## 확인용 화면

모두 시험용이고 실제 FE·백엔드가 아님. STT 서버를 켜면 화면 2개(8765), 가짜 백엔드를 켜면 화면 1개(8767)가 열림.

| 켜는 서버 | 주소 | 화면 | 보는 것 |
|---|---|---|---|
| STT 서버 (`app/server.py`) | `localhost:8765/sender` | 보내기 + 자막 + 지연 | 작성자 브라우저 흉내. 마이크 소리를 STT로 보내고(시작·멈춤·재개·종료, 끊고 다시 붙기), 가짜 백엔드가 받은 자막과 지연(말한 때 → 글자가 뜬 때)을 보여줌 |
| STT 서버 (`app/server.py`) | `localhost:8765` | STT 개발 화면 | STT가 인식한 결과를 바로 봄. 직접 고치기, 다른 인식 결과, 확신도 낮은 글자 표시. 시각은 STT 내부 기준이라 멈출 때마다 2.5초씩 앞섬 |
| 가짜 백엔드 (`tools/mock_backend.py`) | `localhost:8767` | 가짜 백엔드 | 받은 요청 기록과 원문 JSON, 합친 자막, 규칙 위반 수. "10초 동안 실패(503)" 버튼으로 장애 뒤 재전송 시험. 백엔드처럼 한 요청이 500줄을 넘으면 400 (`--max-segments`). `deleted: true`면 그 줄을 지움. `--ignore-deleted`(모르는 척 덮어쓰기), `--reject-unknown`(모르는 필드면 400)으로 지금 백엔드를 흉내 냄 |

## 자주 쓰는 옵션

전체 목록은 `python app/server.py --help`.

| 옵션 | 내용 |
|---|---|
| `--input ws` | 마이크 대신 브라우저가 WebSocket(기본 포트 8770)으로 보내는 소리를 받음 |
| `--backend-url 주소` | 전사를 보낼 백엔드. 없으면 파일에만 기록 |
| `--device N` / `--list-devices` | 마이크 선택 / 마이크 목록 |
| `--wav 파일` | 마이크 대신 wav(16kHz 모노)를 실제 속도로 넣음 (같은 녹음으로 반복 시험) |
| `--hotwords 파일` | 회의 용어 목록. 한 줄에 `발음<탭>표기<탭>hotword`(셋째 칸이 `0`이면 핫워드에서 빼고 단어장에만), 발음은 핫워드로 쓰고 표기가 있으면 화면·백엔드로 나가는 글자를 바꿈 (`엘엘엠을` → `LLM을`, 바뀐 줄은 `raw`에 원래 글자). 기본 `app/terms.tsv`, 끄려면 `--hotwords ''` |
| `--meeting-hotwords-score N` | 회의별 핫워드(백엔드에서 받은 용어)에만 주는 점수 (기본 2.0, `.env` `MEETING_HOTWORDS_SCORE`). 기본 파일 핫워드는 `--hotwords-score`(1.0) 그대로 |
| `--models 폴더` | 모델 폴더 (기본 `prototype/models`) |
| `--no-alt`, `--no-diar` | 다른 인식 결과 끄기, 화자 번호 끄기 (메모리 절약) |
| `--port N`, `--ws-port N` | 화면 포트 (기본 8765), WebSocket 포트 (기본 8770) |
| `--host`, `--ws-host` | 접속을 받는 범위. 기본 `127.0.0.1`(이 컴퓨터만), 서버에 올릴 때 `0.0.0.0` |
| `--batch-decode` | 여러 회의를 묶어서 한 번에 디코딩 (기본 꺼짐, `.env` `BATCH_DECODE=1`). 회의가 많을 때 CPU가 줄어듦. 스레드 수 등은 `--help`와 `.env.example` |

`--backend-url`, `--port`, `--ws-port`, `--host`, `--ws-host`, `--models`는 `.env`(`BACKEND_URL`, `STT_PORT`, `WS_PORT`, `STT_HOST`, `WS_HOST`, `NINEOUTING_STT_MODELS`)로도 정할 수 있음.

## 내보내는 형식

- 백엔드: `POST {backend-url}/internal/meetings/{meetingId}/transcripts`, 본문 `{"segments": [...]}`. 0.5초마다 바뀐 줄만 보내고, 실패하면 다음 주기에 다시 보냄. 필드 설명은 `app/backend_sender.py` 첫머리
- 브라우저 → STT (WebSocket, `ws://localhost:8770`)
  - 상태 확인: `GET /health` → `{"ok": true, "input": "ws", "connected": true, "connections": 2, "draining": false, "meetings": ["12", "13"], "maxMeetings": 4, "full": false, "backlog": {"12": 0.0, "13": 0.1}, "resumed": 0}` (`backlog`: 회의별로 아직 처리하지 못한 소리(초). 계속 늘면 회의 수를 감당하지 못하는 것. `resumed`: 이 프로세스가 처음 여는데 `offsetMs`가 0이 아니었던 회의 수, 즉 다른 파드에서 옮겨 왔거나 STT가 다시 켜진 뒤 이어 온 회의. `--ready-when-full`이면 `ready`와 받지 않는 이유 `busyReason`도 나옴). 입력 서버가 죽었으면 `503` (회의 하나의 오류는 그 회의만 닫고 `roomErrors`에 셈). **음성 포트와 개발 화면 포트 양쪽에 있음** — 운영에서는 개발 화면 포트를 닫으므로 바깥에서는 음성 포트로 확인
  - 받을 준비: `GET /ready` → drain 중이면 `503`. 기본은 회의가 다 차도 `200` (DEV는 파드가 하나라, 503이면 ALB 대상에서 빠져 진행 중인 회의의 다시 연결까지 막힘)
    - `--ready-when-full`(`.env READY_WHEN_FULL=1`, 기본 꺼짐)이면 꽉 차거나 밀릴 때도 `503` (SCRUM-337). 파드가 2대 이상이고 ALB 쿠키 고정(스티키 세션)을 쓸 때 켬: 꽉 찬 파드에 고정된 브라우저가 새 회의를 열 때마다 `1013`으로 거절되지 않고 다른 파드로 가게 함. 이미 붙은 연결은 그대로 남음
    - 꽉 참: 열린 회의가 상한(`MAX_MEETINGS`)에 닿음. 밀림: 어느 회의든 밀린 소리가 `--ready-backlog`초(`.env READY_BACKLOG_SEC`, 기본 5, 추정값)를 넘고 실시간보다 느리게 처리함. 다시 붙은 회의가 모아 둔 소리를 몰아 보낼 때는 실시간보다 빨리 처리하므로 밀림으로 보지 않음
    - 다시 받기: `--ready-margin`자리(`.env READY_MARGIN`, 기본 1)가 비고 모든 회의의 밀린 소리가 1초 밑. 판단은 5초마다 하고, 바뀔 때만 로그(`새 회의를 받지 않음`, `새 회의를 다시 받음`)
  - 앱 쿠키 고정: `--sticky-cookie 이름`(`.env STICKY_COOKIE`, 기본 꺼짐). ALB 대상 그룹을 `stickiness.type=app_cookie`, 같은 쿠키 이름으로 둘 때 씀
    - 지금 쓰는 ALB 쿠키(`lb_cookie`)는 꽉 차서 1013으로 거절한 연결에도 고정이 생길 수 있어, 그 브라우저가 다시 붙어도 같은 파드로 가서 계속 거절될 수 있음
    - 켜면 연결을 받아들이는 응답(101)에서 연결 주소의 회의 번호로 판단함 (ALB 쿠키 고정은 이 응답에서만 정해짐): 자리가 있거나 이 파드에 이미 열린 회의면 쿠키(`Path=/; Secure; HttpOnly; SameSite=None`)를 주고, 꽉 차서 거절할 연결에는 만료시킨 쿠키를 줌 → 브라우저가 앱 쿠키를 보내지 않으므로 다음 연결은 ALB가 새로 고름
    - 프론트는 1013을 받으면 잠시 뒤 새 입장권으로 다시 붙기만 하면 됨 (ALB 쿠키를 직접 지울 필요 없음)
    - 확인 안 된 것: ALB가 101 응답에도 `AWSALBAPP`을 붙이는지, 만료 쿠키를 보냈을 때 ALB가 같은 파드로 다시 고정하지 않는지, 브라우저가 WebSocket 응답의 쿠키를 저장하는지. DEV에서 확인 필요
  - 연결 주소: `/ws/stt/meetings/{meetingId}?ticket=…` (Gateway를 거쳐도 경로가 그대로 옴)
  - 입장권 확인: 연결을 받으면 STT가 `POST {backend-url}/internal/stt-tickets/{ticket}/consume`을 한 번 부름. 401이거나 백엔드가 3초 안에 답하지 못하면 `1008`로 거절. 연결 주소·`start` 메시지·확인 응답의 `meetingId`가 **모두 같아야** 받아들임
    - 입장권은 30초 유효하고 한 번 쓰면 지워짐. 다시 연결할 때는 브라우저가 새로 받아 와야 함
    - `--backend-url`이 없거나 `--no-ticket`이면 확인하지 않음 (백엔드 없이 `/sender`로 시험할 때)
  - 소리: 바이너리로 16kHz 모노 16비트 PCM(little-endian), 100ms(3,200바이트)씩
  - 제어(JSON): `{"type":"start","meetingId":"…","offsetMs":0}`, `{"type":"pause"}`, `{"type":"resume"}`, `{"type":"end"}`
  - 응답(JSON): `ready`(서버가 받은 그 회의 소리 길이 `meetingMs`), `ended`, `error`
  - 시각은 모두 회의 시작 기준 음성 밀리초. 실제 시각(벽시계)은 브라우저가 보내지 않음 (백엔드가 기록)
  - 끊겼다 다시 붙을 때는 `start`의 `offsetMs`에 이어 보낼 위치를 넣음. 겹친 부분은 버리고 빈 시간은 무음으로 채움
    - 단 열린 회의에 이미 2초 넘게 받았는데 `offsetMs`가 0이면 새로 연 브라우저(새로고침 등)로 보고, 버리지 않고 받은 위치 뒤에 이어 붙임. 이때 브라우저 시계와 서버 시계의 차이를 기억해 두고, 그 브라우저가 다시 끊겼다 붙을 때 `offsetMs`에 더해 비교함 (`ready`의 `meetingMs`도 브라우저 시계 기준). 회의가 이미 정리됐거나 STT가 다시 켜진 뒤에는 이렇게 이어 붙일 수 없으므로, 브라우저가 이어서 셀 위치를 기억해 보내야 함 (`offsetMs` 0으로 새 회의가 열리면 `seq`가 1부터 다시 세어져 백엔드가 버릴 수 있음)
  - `meetingId`는 백엔드 회의 번호(숫자). 숫자가 아니면 연결을 끊음 (틀린 번호로 전사가 나가지 않게)
  - 여러 회의를 동시에 받음 (SCRUM-288). 모델은 한 번만 올리고 회의마다 상태를 따로 둠
    - 같은 `meetingId`로 새 연결이 오면 그 회의의 이전 연결만 닫고 이어받음 (서버가 끊김을 아직 모르는 사이에 다시 붙어도 막히지 않게). 자리를 내준 연결은 코드 `4001`로 닫히므로, 브라우저는 이 코드를 받으면 다시 붙지 않아야 함. 다른 회의의 연결은 건드리지 않음
    - 자리를 내준 연결이 닫히기 전까지 보낸 소리와 제어 메시지(`start`·`pause`·`resume`·`end`)는 버림 (SCRUM-335). 이전 창이 살아서 보내는 중이면 닫히는 사이에도 소리가 오는데, 넣으면 같은 구간이 두 번 들어가고 뒤의 줄 시각이 밀림. 버린 양은 연결이 닫힐 때 로그 한 줄로 남김
    - 한 회의의 연결이 `--replace-window`초(`.env REPLACE_WINDOW_SEC`, 기본 60) 안에 `--replace-max`번(`.env REPLACE_MAX`, 기본 5, 0이면 끔) 바뀌었으면, 새 연결을 코드 `4002`로 닫고 지금 연결을 지킴. 같은 회의를 연 창 둘이 `4001`을 받고도 다시 붙어 서로 밀어내기를 반복하는 것을 막음. 브라우저는 `4002`를 받아도 다시 붙지 않아야 함. 기본값 5번/60초는 추정값 (정상적인 다시 연결이 1분에 5번까지 일어나기는 어렵다고 봄)
    - 열린 회의가 상한(`--max-meetings`, `.env MAX_MEETINGS`, 기본 15, 0이면 상한 없음)에 닿으면 새 회의 연결은 코드 `1013`(잠시 뒤 다시)으로 닫힘. 이미 열린 회의의 다시 연결은 받음. 입장권 주소로 회의를 알 수 있으면 입장권을 쓰기 전에 닫음. 브라우저는 새 입장권으로 다시 연결해야 함
    - 회의의 밀린 소리가 `--backlog-warn`초(`.env BACKLOG_WARN_SEC`, 기본 5)를 넘으면 로그에 `밀림`, 1초 밑으로 내려오면 `밀림 풀림`을 남김
    - 연결이 끊긴 채 `--idle-release`초(`.env MEETING_IDLE_SEC`, 기본 600)가 지나면 남은 줄을 보내고 `end` 없이 회의를 정리함. 그 뒤 붙으면 `offsetMs`로 이어 가고 `start` 알림이 다시 나감 (STT가 다시 켜졌을 때와 같음)
    - 개발 화면은 주소 뒤 `?m=회의번호`로 볼 회의를 고름 (없으면 가장 최근에 시작한 회의)
- 백엔드로 보내는 것 (`app/backend_sender.py`)
  - 전사 줄: `POST /internal/meetings/{meetingId}/transcripts`, 0.5초마다 바뀐 줄만
  - `seq`는 `start`의 `offsetMs // 10`부터 셈. STT가 회의 도중 다시 켜져도 같은 회의 안에서 앞서 보낸 줄 번호와 겹치지 않게 함 (백엔드는 확정한 줄과 같은 `seq`가 다시 오면 버림)
  - 한 요청에 최대 500줄 (백엔드가 넘는 요청을 통째로 400으로 거절). 장애로 밀린 줄이 많으면 500줄씩 나눠 보내고, 한 묶음이 실패하면 그 주기는 멈춘 뒤 다음 주기에 그 묶음부터 다시 보냄
  - 줄 삭제: 말하는 중으로 보낸 줄을 엔진이 확정 없이 버리면(끝났을 때 인식 결과가 빔), 마지막 값에 `rev+1`, `"deleted": true`를 붙여 그 줄 하나만 따로 보냄 (SCRUM-128). `deleted`를 모르는 백엔드는 무시하거나(내용 그대로) 4xx로 거절하므로 어느 쪽이든 지금과 같음. 4xx면 다시 보내지 않고, 네트워크 오류·5xx면 다음 주기에 다시 보냄
  - 회의 알림: `POST /internal/meetings/{meetingId}/events`, 시작·멈춤·재개·끝을 생긴 순서대로 하나씩. 앞의 알림이 성공해야 다음을 보내고, 못 보낸 것은 복구 뒤 순서대로 나감
  - AI 서비스로는 백엔드가 넘김. STT에서 직접 보내던 경로는 없앰 (2026-10-20)
- 파일: 세션마다 `transcripts/날짜_시각.jsonl`(전사), `.backend.jsonl`(백엔드로 보낸 것), 녹음 버튼을 누르면 `.wav`. 깃에 올라가지 않음

## 이미지

GitHub Actions가 이미지를 빌드·검증한 뒤 DEV ECR에 직접 게시합니다.
- AMD64·ARM64 이미지 검증은 유지하며 DEV ECR에는 AMD64 이미지를 게시합니다.
- `develop` push의 검증된 digest를 infra PR에 반영하는 기존 GitOps 흐름을 유지합니다.
- PR·수동 실행·릴리스 태그는 검증만 수행합니다.
- ECR 사용 시 AWS 로그인 후 `aws ecr get-login-password --region ap-northeast-2 | docker login --username AWS --password-stdin 443845329525.dkr.ecr.ap-northeast-2.amazonaws.com`으로 인증합니다.
- 게시 결과 `image-result.txt`의 `image.uri`를 사용합니다. 자세한 내용은 [DEV-ECR.md](../DEV-ECR.md)를 참고합니다.

- 모델은 이미지 안에 들어 있어(약 160MB) 실행할 때 받지 않습니다
- 기본값으로 음성 포트만 열립니다 (`WS_HOST=0.0.0.0`, `STT_HOST=127.0.0.1`). 개발 화면은 로그인이 없으므로 운영에서 열지 마세요
- 상태 확인: `GET :8770/health`
- 실행 사용자: **uid 10001** (root 아님, ai-service와 같음). 실행 중에 쓰는 곳은 전사 폴더 `/app/transcripts`뿐이고, 이미지 안에서 그 폴더만 10001 소유로 바꿔 둡니다. 볼륨 없이, 새 docker 볼륨, 쿠버네티스 `emptyDir`는 그대로 씁니다. 리눅스 호스트 폴더나 root 시절에 만든 볼륨을 붙이면 10001이 쓸 수 있게 소유자·권한을 맞춰야 합니다
- 끄기: `docker stop`·쿠버네티스가 보내는 SIGTERM을 받으면 말하던 줄을 확정하고 남은 줄을 보낸 뒤 바로 끝납니다. **회의 `end` 알림은 보내지 않습니다** (파드를 내리는 것이지 회의가 끝난 것이 아니고, 새 STT에 브라우저가 `offsetMs`로 이어 붙음). 터미널에서 Ctrl+C로 끄면 지금처럼 `end`까지 보냅니다

직접 만들려면 `docker build -t nineouting-stt prototype/` 입니다. 빌드 컨텍스트가 `prototype/`입니다.

## 용어

| 용어 | 뜻 |
|---|---|
| 말하는 중 / 확정 | 말하는 동안 계속 바뀌는 글자 / 발화가 끝나 더는 안 바뀌는 줄 |
| 보완 줄 | 스트리밍 인식이 놓친 말을 VAD(말소리 감지)로 찾아 다시 인식한 줄. 2초쯤 늦게 앞 시각 자리에 끼워짐 |
| `seq` / `rev` | 줄 번호 (한 회의 안에서 겹치지 않음, 시간 순서는 아님) / 그 줄의 몇 번째 버전인지. 같은 `seq`는 `rev`가 큰 것으로 덮어씀 |
| 핫워드 | 인식기가 우선해서 고르게 하는 용어 목록 |
| 확신도 낮음 (`lowConfidence`) | 줄 글자 중 모델 확신도 0.3 미만이 20% 이상 |

## 알려진 제한

- 윈도우에서는 아직 처음부터 따라 해 보지 않음 (패키지의 윈도우용 설치 파일이 있는 것만 확인)
- 아주 짧은 대답이나 말이 겹치는 부분은 빠지거나 틀리기 쉬움 (보완 줄로 일부만 되살림)
- 보완 줄과 이웃 줄의 경계에서 한 단어가 겹칠 수 있음
- 화면에서 고친 내용은 백엔드로 보내지 않음 (정식 서비스에서는 백엔드가 처리)
- 화자 번호는 시험 기능이고, 제품에서는 발화자 구분을 하지 않기로 함
- 동시 회의 상한 기본값 4는 임시값. DEV 파드에서 몇 회의까지 실시간으로 처리하는지 아직 재지 않음 (개발자 맥 측정은 docs/notes.md)

## 모델 출처

| 모델 | 출처 | 라이선스 |
|---|---|---|
| STT (Zipformer 174M, 스트리밍) | [kangkyu/icefall-asr-ko-streaming-zipformer-174m](https://huggingface.co/kangkyu/icefall-asr-ko-streaming-zipformer-174m) | Apache 2.0 |
| VAD (Silero) | [sherpa-onnx 배포](https://github.com/k2-fsa/sherpa-onnx/releases/tag/asr-models) | MIT |
| 화자 (TitaNet small, 선택) | [sherpa-onnx 배포](https://github.com/k2-fsa/sherpa-onnx/releases/tag/speaker-recongition-models) | NVIDIA 모델 (원 배포처 조건 확인 필요) |

설정을 고른 근거와 시험 기록은 [docs/notes.md](docs/notes.md).
