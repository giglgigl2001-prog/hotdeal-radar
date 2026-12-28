# 한국 IP 수집기 (시놀로지 NAS · PC용) — `collect_kr.py`

GitHub Actions(해외 IP)에서는 **아카라이브 · 뽐뿌 · 루리웹**이 403/타임아웃으로 막힙니다.
이 스크립트는 한국 일반 회선 IP(24시간 켜 두는 **시놀로지 NAS**, 또는 한국 IP PC)에서 그 3곳만
`scripts/collect.py`의 파서 그대로 직접 수집한 뒤, GitHub Contents API로 `data.json`의 해당 소스만
교체해서 올립니다. 클리앙 · 에픽게임즈 · 스팀 항목과 나머지 소스 상태는 그대로 둡니다.

- **Python 3 표준 라이브러리만** 사용합니다. `pip install` 없음, DSM 기본 `python3`로 바로 실행됩니다. (Python 3.8 이상)
- **`git` 바이너리 불필요**: GitHub Contents API (`GET` + `PUT` with `sha`)만 사용, 409 충돌 시 최신 `sha`로 다시 병합해 자동 재시도합니다.
- 올린 항목에는 `"origin": "nas"`(또는 `--origin pc`)와 `"pc_updated_at"`이 붙습니다.
  GitHub Actions는 이 시각이 **45분 이내**인 동안 해당 항목을 덮어쓰지 않고 보존합니다.
- 45분이 지나면 Actions가 `hotdeals.kr` 집계 백업으로 채우고, 다시 NAS가 성공하면 NAS 수집본으로 바뀝니다.
- 3곳 중 한 곳만 실패하면 그 소스만 기존 항목 유지(격리)하고, 3곳 모두 실패하면 아무것도 올리지 않습니다.

## 필요한 파일 배치

저장소의 아래 두 폴더를 같은 구조로 복사해 두면 됩니다 (예: `/volume1/hotdeal-radar`).

```
hotdeal-radar/
├─ scripts/
│  ├─ collect.py
│  └─ affiliate.py
└─ pc_collector/
   └─ collect_kr.py
```

## 1회 설정 (NAS)

### ① 토큰 파일 만들기 (Fine-grained PAT)

1. GitHub → **Settings → Developer settings → Personal access tokens → Fine-grained tokens** → *Generate new token*
2. **Repository access**: Only select repositories → `giglgigl2001-prog/hotdeal-radar`
3. **Permissions → Repository permissions → Contents: Read and write** 만 켜면 됩니다.
4. 만든 토큰을 NAS의 파일에 저장하고 권한을 잠급니다 (예: `/volume1/hotdeal-radar/.token`).

```bash
chmod 600 /volume1/hotdeal-radar/.token
```

> 토큰은 저장소·`data.json`·로그 어디에도 기록되지 않습니다. 명령줄 인자(`--token`)로 넘기지 말고
> 환경변수 `GITHUB_TOKEN` 또는 `--token-file <경로>`(chmod 600)로만 사용하세요.

### ② 한 번 직접 실행해서 확인

```bash
cd /volume1/hotdeal-radar
python3 pc_collector/collect_kr.py --token-file .token --dry-run    # 업로드 없이 미리보기 (data.preview.json)
python3 pc_collector/collect_kr.py --token-file .token              # 실제 업로드
```

성공하면 stdout JSON에 `"uploaded": true`, `"sources": {"arca": "ok:..", "ppomppu": "ok:..", "ruliweb": "ok:.."}`가 찍히고,
실행 기록이 `pc_collector/pc_collector.log`에 한 줄씩 쌓입니다.
(재현성 확인: https://github.com/giglgigl2001-prog/hotdeal-radar/commits/main 에 `chore: update deals (nas kr collector)` 커밋)

### ③ 20분마다 자동 실행 — DSM 작업 스케줄러

**DSM → 제어판 → 작업 스케줄러 → 생성 → 예약된 작업 → 사용자 정의 스크립트**

- **일반**
  - 작업 이름: `hotdeal-radar-kr`
  - 사용자: `root`
  - 스크립트 (아래 한 줄 그대로):

```sh
python3 /volume1/hotdeal-radar/pc_collector/collect_kr.py --token-file /volume1/hotdeal-radar/.token >> /volume1/hotdeal-radar/pc_collector/pc_collector.log 2>&1
```

- **트리거 → 예약 실행**
  - 실행 주기: **매일**, 첫 실행 **00:07** (정각 회피)
  - 반복: **20분마다** (DSM 표기: "반복" 또는 "시간 간격 20분"), 마지막 실행은 23:47 분 근처
  - (DSM 버전에 따라 메뉴 이름이 조금 다를 수 있습니다. 00:07 시작이면 00:07 · 00:27 · 00:47 … 로 돕니다.)

> Actions 크론은 정각(`:00/:20/:40`)에 돕니다. NAS가 `:07/:27/:47`에 돌면 Actions가 방금 올라온 NAS 수집본을
> 45분 동안 그대로 보존하므로, 보통은 NAS 수집본(`NAS 수집`)이 먼저 채워집니다.

## 대안: 한국 IP PC에서 돌릴 때

같은 스크립트를 PC에서도 씁니다. 아래는 **Windows 작업 스케줄러**에 20분 주기로 등록하는 한 줄 명령입니다.
(토큰은 `setx GITHUB_TOKEN "..."`로 사용자 환경변수에 넣거나 `--token-file C:\hotdeal-radar\.token` 사용)

```bat
schtasks /Create /TN "HotdealRadarKR" /SC MINUTE /MO 20 /ST 00:07 /TR "py C:\hotdeal-radar\pc_collector\collect_kr.py --origin pc --token-file C:\hotdeal-radar\.token" /F
```

> `--origin pc`로 돌리면 항목에 `"origin": "pc"`가 붙습니다. NAS와 PC 둘 다 신선도 45분 보호 대상입니다.

## 헤르메스(자동화 봇) 전달용 초간단 안내

```
1) NAS(또는 한국 IP PC)에서, 저장소의 scripts/ 와 pc_collector/ 를 같은 구조로 복사
2) Fine-grained PAT 발급: giglgigl2001-prog/hotdeal-radar, Contents=Read and write 만
   → 파일로 저장: /volume1/hotdeal-radar/.token (chmod 600)
3) 한 번 실행:  cd /volume1/hotdeal-radar && python3 pc_collector/collect_kr.py --token-file .token
   → stdout 에 "uploaded": true 가 나오면 성공 (pip 설치·git 불필요)
4) DSM 작업 스케줄러에 위 ③ 의 스크립트를 매일 00:07, 20분 반복으로 등록
```

## 명령줄 옵션

| 옵션 | 설명 |
| --- | --- |
| `--token-file PATH` | 토큰 파일 경로 (없으면 환경변수 `GITHUB_TOKEN` 사용) |
| `--origin nas\|pc` | 기록할 origin 값 (기본 `nas`) |
| `--dry-run` | 업로드하지 않고 `--dry-out` 파일에 결과만 저장 |
| `--dry-out PATH` | 미리보기 파일 경로 (기본 `pc_collector/data.preview.json`) |
| `--base-file PATH` | 테스트용: 원격 대신 로컬 `data.json`을 기준 데이터로 병합 |
| `--repo` / `--branch` / `--path` | 기본 `giglgigl2001-prog/hotdeal-radar` / `main` / `data.json` |
| `--log PATH` | 실행 로그 (기본 `pc_collector/pc_collector.log`) |
| `--attempts N` | sha 충돌(409/422) 시 재시도 횟수 (기본 3) |

## 오류 대처

| 증상 | 원인 · 해결 |
| --- | --- |
| `GET contents failed: HTTP 401` | 토큰이 틀렸거나 만료됨 → 새 Fine-grained PAT 발급 |
| `GET/PUT contents failed: HTTP 403` | 토큰에 `Contents: Read and write` 권한 누락 |
| `PUT contents failed: HTTP 409` | 그 사이 Actions가 먼저 커밋함 → 스크립트가 최신 `sha`로 다시 병합해 재시도 (그래도 실패 시 다음 주기 실행으로 자동 회복) |
| `sources: {"arca": "fail: ..."}` | 그 소스만 실패. 기존 항목은 그대로 남고, 다음 20분 주기에 다시 시도 |
| 세 소스 모두 `fail` | 한국 IP가 아닌 회선이거나 네트워크 장애. 이 경우 업로드하지 않고 exit 1 |
| `GITHUB_TOKEN 환경변수 또는 --token-file 을 지정하세요` | ①의 토큰 파일 경로를 `--token-file`로 넘겨 주세요 |
