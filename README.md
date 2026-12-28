# 득템 레이더 (hotdeal-radar)

커뮤니티에서 **추천·좋아요·베스트**를 받은 핫딜과 무료 배포를 자동으로 모아 보여 주는 정적 웹페이지입니다.
서버 없이 **GitHub Actions**(20분마다 수집)와 **GitHub Pages**(무료 호스팅)만으로 동작합니다.

- 사이트: https://giglgigl2001-prog.github.io/hotdeal-radar/
- 저장소: https://github.com/giglgigl2001-prog/hotdeal-radar

## 구성

| 파일 | 역할 |
| --- | --- |
| `scripts/collect.py` | 수집기 (Python 3 표준 라이브러리만 사용) → `data.json` 생성 |
| `scripts/affiliate.py` | 선택: 수익(제휴) 링크 치환 슬롯 — 키가 없으면 아무것도 하지 않음 |
| `pc_collector/collect_kr.py` | 한국 IP 수집기(시놀로지 NAS·PC용) — 아카라이브·뽐뿌·루리웹만 직접 수집해 Contents API로 병합 |
| `pc_collector/README.md` | 한국 IP 수집기 설치·스케줄러 등록 안내 |
| `index.html` | 모바일 퍼스트 한국어 페이지 (라이트/다크 자동, 필터·검색 `localStorage` 저장) |
| `data.json` | 수집 결과 (페이지가 읽는 데이터) |
| `.github/workflows/update.yml` | `cron: */20 * * * *` + 수동 실행 → 수집 → `data.json` 커밋 (Pages가 커밋을 감지해 자동 재배포) |

## 수집 소스

| id | 이름 | 방식 | 인기 기준 |
| --- | --- | --- | --- |
| `arca` | 아카라이브 핫딜 | `arca.live/b/hotdeal?sort=rating` (추천순 24시간) | 추천수(`col-rate`)·조회수 |
| `ppomppu` | 뽐뿌 핫딜 | `ppomppu.co.kr` 목록 | 추천·조회 |
| `clien` | 클리앙 알뜰구매 | 목록 2페이지 + 공감순(`od=T33`) | 좋아요·조회, 공감순 베스트 플래그 |
| `ruliweb` | 루리웹 유저 핫딜 | 목록 + `?view_best=1` | 추천·조회, BEST 플래그 |
| `epic` | 에픽게임즈 | 무료 게임 공개 JSON | 지금 무료(ongoing) |
| `steam` | 스팀 | 검색 JSON (100% 할인) | 기간 한정 무료 |

### 하이브리드 수집 (아카라이브·뽐뿌·루리웹)

GitHub Actions(해외 IP)에서는 이 3곳이 403/타임아웃으로 막힙니다. 그래서 각 소스마다 다음 순서로 채웁니다.

1. **한국 IP 직접 수집(`origin: "nas"` 또는 `"pc"`)**: `pc_collector/collect_kr.py`가 한국 회선에서 3곳을 직접 수집해 `pc_updated_at`과 함께 올립니다.
   이 값이 **45분 이내**면 GitHub Actions는 그 항목을 그대로 보존합니다(덮어쓰지 않음).
2. **`hotdeals.kr` 집계 백업(`origin: "hotdeals_kr"`)**: 직접 수집이 실패했고 최근 한국 IP 수집본도 45분을 넘었으면,
   `hotdeals.kr`의 공개 커뮤니티 목록 페이지(아카라이브 핫딜 · 뽐뿌 국내/해외/알리핫딜 · 루리웹 핫딜)를 표준 라이브러리로 파싱해 보충합니다.
   원문 링크는 원 커뮤니티 게시글 주소로 연결하고(`backup_url`에 hotdeals.kr 상세 주소 보관), 카드에 `집계 백업` 배지가 붙습니다.
3. 둘 다 실패하면 이전 `data.json`의 항목을 유지하며 `일시 차단`으로 표시합니다.

- 페이지의 소스 칩에는 `집계` / `NAS` / `PC` 표시가 붙고, 상태줄에는 `집계 백업: …`, `직접 수집: …`이 표시됩니다.
- `data.json` 항목의 `origin`: `direct`(원 커뮤니티 직접 수집) · `nas` / `pc`(한국 IP 수집기) · `hotdeals_kr`(집계 백업).
- 한국 IP 수집기 설치·스케줄 등록은 [`pc_collector/README.md`](pc_collector/README.md)를 참고하세요.

- 모든 소스는 서로 격리되어 있습니다. 차단(403)·속도 제한(429)·타임아웃이 나면 그 소스만 실패로 기록하고 나머지로 계속 만듭니다.
  실패한 소스는 이전 `data.json`의 최근 항목을 유지하며, 페이지의 필터 설정에 `일시 차단`으로 표시됩니다.
- `[종료]`·`품절`·`매진`·`마감` 제목/배지와 클리앙 `sold_out`, 무료 기간이 지난 항목은 `ended: true`로 표시됩니다(페이지에서는 기본 숨김).
- 7일보다 오래된 글은 제외합니다.
- 카테고리는 **전자/디지털 · 게임 · 식품 · 생활/주방 · 의류/뷰티 · 기타** 6종이며, 전자제품만 다루지 않습니다.

## 수익(제휴) 링크 — 선택 사항

키는 저장소에 들어 있지 않습니다. GitHub 저장소 → **Settings → Secrets and variables → Actions**에 아래 이름으로 시크릿을 추가하면 다음 실행부터 자동으로 동작합니다.

| 시크릿 | 용도 |
| --- | --- |
| `TOSS_SHARELINK_ACCESS_KEY` / `TOSS_SHARELINK_SECRET_KEY` / `TOSS_SHARELINK_PUBLISHER_ID` | 토스쇼핑 쉐어링크 (`store_url`이 `toss.shopping` 상품일 때 단축링크로 치환) |
| `COUPANG_PARTNERS_ACCESS_KEY` / `COUPANG_PARTNERS_SECRET_KEY` / `COUPANG_PARTNERS_SUB_ID`(선택) | 쿠팡 파트너스 Open API (`store_url`이 `coupang.com` 상품일 때 `link.coupang.com` 단축링크로 치환) |

- 변환된 항목에는 `affiliate_url`, `affiliate_kind`, `affiliate_disclosure`(대가성 문구)가 붙고, 페이지 카드에 제휴 링크 배지와 문구가 함께 표시됩니다.
- 키가 없으면 `affiliate_url`은 `null`이고 모든 링크는 원문 그대로입니다.
- 상품 직링크가 있는 항목(`store_url`)만 변환합니다. 커뮤니티 글 주소는 절대 바꾸지 않습니다.

## Pages 활성화 (최초 1회)

저장소 → **Settings → Pages → Build and deployment**에서 **Source**를 **Deploy from a branch**로 고르고, Branch를 `main` / `/ (root)`로 저장합니다.
그러면 약 1분 안에 https://giglgigl2001-prog.github.io/hotdeal-radar/ 가 열리고, `data.json`이 커밋될 때마다 자동으로 다시 배포됩니다.

그다음 **Actions** 탭에서 `Update deals` 워크플로우를 한 번 수동 실행(Run workflow)해 두면, 이후 20분마다 자동으로 실행됩니다.
(워크플로우 파일은 GitHub App의 `workflows` 권한 제한으로 API로 올리지 못해 저장소 웹 화면에서 직접 추가해야 할 수 있습니다. 파일 위치: `.github/workflows/update.yml`)

## 로컬 실행

```bash
python3 scripts/collect.py --output data.json
python3 -m http.server 8000   # http://localhost:8000 에서 index.html 확인
```

## 데이터 형식 (`data.json`)

```json
{
  "schema": 1,
  "updated_at": "2026-12-28T22:35:30+09:00",
  "updated_epoch": 1798464930,
  "sources": [
    {"id": "clien", "name": "클리앙", "url": "https://www.clien.net/service/board/jirum", "ok": true, "count": 18, "error": null, "stale": false}
  ],
  "affiliate": {"toss": false, "coupang": false, "converted": 0},
  "items": [
    {
      "id": "clien:19316390",
      "source": "clien", "source_name": "클리앙",
      "title": "[네이버] 동원 미트볼 1kg (4,200원)",
      "url": "https://www.clien.net/service/board/jirum/19316390",
      "store": "네이버", "store_url": null,
      "price": 4200, "price_text": "4,200원", "original_price_text": "", "discount": null, "delivery": "",
      "category": "food", "category_name": "식품",
      "recommends": 1, "comments": 2, "views": 2958,
      "is_best": true, "is_free": false, "ended": false,
      "posted_at": "2026-12-28T15:01:45+09:00", "end_at": null,
      "origin": "direct", "collected_at": "2026-12-28T22:35:30+09:00",
      "affiliate_url": null, "affiliate_kind": null, "affiliate_disclosure": null
    }
  ]
}
```

- `origin`이 `nas`/`pc`인 항목에는 `pc_updated_at`, `hotdeals_kr`인 항목에는 `backup_url`(hotdeals.kr 상세 주소)이 함께 들어갑니다.
- 소스 상태(`sources[]`)에도 `origin`(`direct` · `nas` · `pc` · `hotdeals_kr`)과 `direct_error`(집계 백업 시 직접 수집 실패 사유)가 기록됩니다.

## 페이지 기능

- 상단: 제목, 마지막 자동 갱신 시각, 검색창
- 정렬 탭: `인기·추천순`(기본) · `최신순` · `무료 배포`
- 필터(접기/펼치기, 브라우저별 `localStorage`에 즉시 저장):
  - 커뮤니티 ON/OFF (아카라이브·뽐뿌·클리앙·루리웹·에픽게임즈·스팀)
  - 카테고리 ON/OFF (전체 + 6개 분류)
  - 최소 추천수 (전체 / 3+ / 5+ / 10+)
  - 종료된 딜 숨기기 (기본 ON)
- 카드: 커뮤니티·카테고리·BEST·무료 배포·종료 배지, 제목, 가격, 추천·조회·댓글 수, 상대 시각 — 누르면 새 창으로 원문(또는 제휴 링크) 열기
- 라이트/다크 모드 자동, 페이지를 열어 두면 5분마다 자동 새로고침
