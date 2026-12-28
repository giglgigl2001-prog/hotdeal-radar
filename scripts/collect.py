#!/usr/bin/env python3
"""득템 레이더 — community hot-deal collector (GitHub Actions, stdlib only).

Collects popular / recommended / best deal posts from Korean deal communities
and free-game offers from Epic Games Store and Steam, then writes a single
static `data.json` for the web page.

Sources
  arca      아카라이브 핫딜 채널 (추천순 24시간)
  ppomppu   뽐뿌 핫딜 게시판
  clien     클리앙 알뜰구매 (좋아요·조회수 기준 선별 + 공감순)
  ruliweb   루리웹 유저 핫딜 게시판 (＋ 베스트)
  epic      에픽게임즈 스토어 지금 무료 배포
  steam     스팀 100% 할인(기간 한정 무료 보관)

Hybrid sources (arca / ppomppu / ruliweb)
  GitHub Actions runners are blocked (403 / timeout) by these three communities.
  1. PC (Korean IP) collector: `pc_collector/collect_kr.py` writes items with
     `origin: "pc"` and `pc_updated_at`. While those are fresh (<= 45 min),
     this GitHub Actions run keeps them untouched instead of overwriting.
  2. hotdeals.kr backup: when the direct fetch fails and there is no fresh PC
     data, public hotdeals.kr community listing pages are parsed (stdlib only)
     and the items are marked `origin: "hotdeals_kr"`.

Design rules
  * every source is isolated: a blocked or slow source never kills the run
  * ended / sold-out / closed posts are flagged `ended` (page hides them by default)
  * all categories are kept — not only electronics
  * revenue links are expanded only when the optional secrets exist (scripts/affiliate.py)

Usage
  python3 scripts/collect.py [--output data.json] [--previous data.json]
"""

import argparse
import html as htmlmod
import json
import os
import re
import socket
import sys
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

KST = timezone(timedelta(hours=9))
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
)
MAX_BYTES = 2_500_000
SOCKET_TIMEOUT = 15
SOURCE_WAIT = 35

sys.path.insert(0, str(Path(__file__).resolve().parent))
import affiliate  # noqa: E402

# ---------------------------------------------------------------------------
# categories
# ---------------------------------------------------------------------------

CATEGORY_NAMES = {
    "electronics": "전자/디지털",
    "game": "게임",
    "food": "식품",
    "living": "생활/주방",
    "fashion": "의류/뷰티",
    "other": "기타",
}
CATEGORY_ORDER = ["electronics", "game", "food", "living", "fashion", "other"]

# keyword scoring: a title is classified into the category with the most hits
CATEGORY_KEYWORDS = {
    "game": [
        "에픽게임즈", "에픽 스토어", "에픽스토어", "에픽", "스팀", "steam", "ps5", "ps4", "psn",
        "플레이스테이션", "플스", "닌텐도", "스위치", "switch", "xbox", "엑스박스", "게임패스",
        "게임 패스", "dlc", "확장팩", "얼리액세스", "프리오더", "사전예약", "게임", "게이밍",
        "원신", "스타레일", "블루아카", "콘솔", "게임기", "조이스틱", "게임패드", "컨트롤러",
        "패키지", "한정판", "e스포츠", "포켓몬", "마리오", "젤다", "위쳐", "사이버펑크",
    ],
    "electronics": [
        "전자제품", "가전", "컴퓨터", "pc", "노트북", "랩탑", "그래픽카드", "rtx", "gtx",
        "라데온", "라이젠", "인텔", "amd", "cpu", "메인보드", "ssd", "hdd", "nvme", "ram",
        "ddr4", "ddr5", "메모리", "파워", "쿨러", "수냉", "모니터", "키보드", "마우스",
        "스피커", "사운드바", "헤드폰", "헤드셋", "이어폰", "에어팟", "버즈", "워치",
        "스마트워치", "태블릿", "아이패드", "갤럭시", "아이폰", "스마트폰", "휴대폰",
        "충전기", "보조배터리", "케이블", "공유기", "nas", "프린터", "복합기", "토너",
        "잉크", "카메라", "렌즈", "드론", "액션캠", "tv", "빔프로젝터", "프로젝터",
        "로봇청소기", "청소기", "공기청정기", "가습기", "제습기", "전자레인지", "전기밥솥",
        "밥솥", "정수기", "에어컨", "선풍기", "온풍기", "히터", "면도기", "전동칫솔",
        "드라이기", "고데기", "다리미", "스마트홈", "스마트 안경", "블루투스", "usb", "wearos", "wear os", "워치페이스", "사운드링크", "사운드코어", "이어버드", "스마트링",
        "허브", "도킹", "젠더", "리모컨", "배터리", "건전지", "usb-c", "핸드폰", "디지털",
    ],
    "food": [
        "식품", "먹거리", "간식", "햄버거", "치킨", "피자", "커피", "음료", "생수", "우유",
        "두유", "과자", "스낵", "초콜릿", "초코", "쿠키", "비스킷", "라면", "국밥", "곰탕",
        "순대", "삼겹살", "목살", "고기", "닭가슴살", "계란", "달걀", "구운란", "과일",
        "사과", "포도", "귤", "감귤", "오렌지", "양파", "마늘", "감자", "쌀", "김치", "반찬",
        "빵", "베이커리", "도넛", "와플", "아이스크림", "편의점", "맥도날드", "버거킹",
        "맘스터치", "배달", "식당", "음식", "주류", "맥주", "와인", "소주", "에너지",
        "아몬드", "견과", "요거트", "치즈", "참치", "스팸", "어묵", "떡볶이", "만두",
        "김밥", "초밥", "연어", "한우", "돼지", "닭", "새우", "오징어", "견과류",
        "젤리", "사탕", "시리얼", "오트밀", "꿀", "잼", "소스", "양념", "조미료",
        "푸드", "밀키트", "핫도그", "복숭아", "딸기", "수박", "미트볼", "너겟", "돈까스",
        "소시지", "베이컨", "스테이크", "족발", "보쌈", "떡", "유제품", "생크림", "버터",
        "과일청", "스무디", "셰이크", "탄산", "콜라", "사이다", "차", "녹차", "홍차",
        "배즙", "사과즙", "주스", "꿀물", "두부", "묵", "나물", "생선", "고등어", "갈치",
        "새우깡", "월드콘", "구구콘", "설레임", "빙그레", "롯데제과", "오리온", "농심",
    ],
    "living": [
        "생활용품", "생필품", "세제", "섬유유연제", "휴지", "화장지", "두루마리", "물티슈",
        "키친타월", "수건", "타월", "칫솔", "치약", "샴푸", "린스", "바디워시", "비누",
        "주방", "냄비", "프라이팬", "후라이팬", "텀블러", "도마", "식기", "그릇", "컵",
        "수납", "이불", "베개", "매트리스", "커튼", "조명", "가구", "의자", "책상", "수세미",
        "세정제", "탈취제", "방향제", "걸레", "침구", "욕실", "수전", "정리대", "선반",
        "행거", "화분", "방충", "제습제", "매트", "주방용품", "살림", "청소용품", "빨래",
        "빨래건조대", "쓰레기", "종량제", "호스", "분무기", "박스", "테이프", "공구",
        "장갑", "우산", "장우산", "양산", "인테리어", "커피머신", "에어프라이어", "토스터",
        "믹서", "블렌더", "전기포트", "포트", "식기세척기", "건조기",
    ],
    "fashion": [
        "의류", "패션", "티셔츠", "셔츠", "바지", "팬츠", "자켓", "재킷", "패딩", "코트",
        "니트", "후드", "맨투맨", "가디건", "원피스", "스커트", "조끼", "신발", "운동화",
        "스니커즈", "부츠", "슬리퍼", "샌들", "가방", "백팩", "크로스백", "지갑", "시계",
        "손목시계", "안경", "선글라스", "모자", "양말", "속옷", "내복", "화장품", "스킨",
        "로션", "토너", "에센스", "세럼", "크림", "마스크팩", "립스틱", "립밤", "틴트", "립글로스", "쿠션", "선크림", "선스틱",
        "향수", "헤어", "네일", "스프레이", "색조", "뷰티", "올리브영", "무신사", "호텔",
    ],
}

CATEGORY_KEYWORDS_LOWER = {
    cat: [(kw, kw.lower()) for kw in kws] for cat, kws in CATEGORY_KEYWORDS.items()
}

ARCA_CATEGORY_CODE = {
    "food": "food",
    "living": "living",
    "elec": "electronics",
    "pc": "electronics",
    "sw": "game",
    "wear": "fashion",
    "cosmetic": "fashion",
    "gift": "other",
    "thirty": "other",
    "draw": "other",
    "etc": "other",
    "viral": "other",
}
ARCA_CATEGORY_NAME = {
    "식품": "food",
    "생활용품": "living",
    "전자제품": "electronics",
    "PC/하드웨어": "electronics",
    "SW/게임": "game",
    "의류": "fashion",
    "화장품": "fashion",
    "상품권/쿠폰": "other",
    "임박": "other",
    "응모": "other",
    "기타": "other",
    "바이럴": "other",
}
RULIWEB_CATEGORY = {
    "게임s/w": "game",
    "게임h/w": "game",
    "pc/가전": "electronics",
    "a/v": "electronics",
    "vr": "electronics",
    "음식": "food",
    "의류": "fashion",
    "취미용품": "other",
    "인테리어": "living",
    "생활용품": "living",
    "육아용품": "living",
    "레저용품": "other",
    "휴대폰": "electronics",
    "도서": "other",
    "화장품": "fashion",
    "상품권": "other",
}
PPOMPPU_CATEGORY = {
    "컴퓨터": "electronics",
    "가전": "electronics",
    "디지털": "electronics",
    "카메라": "electronics",
    "게임": "game",
    "게임기": "game",
    "식품": "food",
    "식음료": "food",
    "생활": "living",
    "생활용품": "living",
    "주방": "living",
    "가구": "living",
    "의류": "fashion",
    "패션": "fashion",
    "화장품": "fashion",
    "뷰티": "fashion",
    "도서": "other",
    "여행": "other",
    "상품권": "other",
    "기타": "other",
    "식품/건강": "food",
    "가전/가구": "electronics",
    "의류/잡화": "fashion",
    "컴퓨터/디지털": "electronics",
    "생활/주방": "living",
    "뷰티/화장품": "fashion",
    "패션/잡화": "fashion",
    "출산/유아": "living",
    "스포츠/레저": "other",
    "e쿠폰/상품권": "other",
}

KNOWN_STORES = [
    "네이버쇼핑", "네이버페이", "네이버", "쿠팡", "쿠팡이츠", "11번가", "지마켓", "G마켓",
    "옥션", "SSG", "SSG닷컴", "이마트", "롯데마트", "롯데온", "홈플러스", "위메프", "티몬",
    "알리익스프레스", "알리", "토스쇼핑", "토스", "카카오톡선물하기", "카카오", "당근",
    "오늘의집", "무신사", "29cm", "올리브영", "컬리", "배달의민족", "배민", "요기요",
    "맘스터치", "버거킹", "맥도날드", "KFC", "스타벅스", "투썸", "에픽게임즈", "에픽 스토어",
    "스팀", "닌텐도", "한국닌텐도", "아마존", "일마존", "아마존재팬", "아마존재팬", "PSN",
    "플레이스테이션", "Xbox", "마이크로소프트", "애플", "삼성", "LG", "다이소", "코스트코",
    "트레이더스", "리퍼브", "하이마트", "전자랜드", "롯데하이마트", "GS샵", "CJ온스타일",
    "현대홈쇼핑", "신세계", "신세계몰", "패션플러스", "패션", "유니클로", "자라", "H&M",
    "스마트스토어", "쿠팡로켓", "하프클럽", "에이블리", "지그재그", "브랜디", "아울렛",
]

# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------


def iso(dt):
    return dt.astimezone(KST).isoformat(timespec="seconds")


def strip_tags(text):
    return re.sub(r"\s+", " ", htmlmod.unescape(re.sub(r"<[^>]+>", " ", text or ""))).strip()


def parse_count(value):
    """Parse numbers like 1234, 1,234, 1.2k, 3.4천, 2.1M into int."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return int(value)
    text = str(value).strip().replace(",", "").replace("\xa0", " ")
    if not text or text in ("-", "–", "N/A"):
        return None
    match = re.search(r"(\d+(?:\.\d+)?)\s*(k|m|천|만)?", text, re.I)
    if not match:
        return None
    try:
        number = float(match.group(1))
    except ValueError:
        return None
    unit = (match.group(2) or "").lower()
    if unit == "k" or unit == "천":
        number *= 1000
    elif unit == "m":
        number *= 1_000_000
    elif unit == "만":
        number *= 10_000
    return int(round(number))


PRICE_WON_RE = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*(만\s*)?원")
PAREN_RE = re.compile(r"[\(（]([^()（）]{1,80})[\)）]")
_PRICE_CONDITION_WORDS = ("이상", "미만", "당 ", "할인", "쿠폰", "구매시", "구매 시", "적립")


def _won_amount(match):
    try:
        number = float(match.group(1).replace(",", ""))
    except ValueError:
        return None
    if match.group(2):
        number *= 10_000
    return int(round(number))


def parse_price(value):
    """Parse a Korean price string into an integer KRW amount (None if unknown)."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return int(value)
    text = str(value).replace("\xa0", " ").strip()
    if not text:
        return None
    if "무료" in text:
        return 0
    for match in PRICE_WON_RE.finditer(text):
        following = text[match.end(): match.end() + 5]
        if any(word in following for word in ("이상", "미만", "당", "할인", "쿠폰", "구매시")):
            continue
        amount = _won_amount(match)
        if amount is not None:
            return amount
    if "만" in text:
        man = re.search(r"(\d[\d,]*(?:\.\d+)?)\s*만", text)
        if man:
            try:
                return int(round(float(man.group(1).replace(",", "")) * 10_000))
            except ValueError:
                pass
    match = re.search(r"(\d[\d,]*)", text)
    if match:
        try:
            return int(match.group(1).replace(",", ""))
        except ValueError:
            return None
    return None


def parse_title_price(title):
    """KRW price from a deal-post title: prefers '(4,200원)' / '15,100원' style amounts."""
    if not title:
        return None
    for paren in PAREN_RE.finditer(title):
        fragment = paren.group(1)
        if "원" not in fragment and "엔" not in fragment:
            continue
        if any(word in fragment for word in _PRICE_CONDITION_WORDS):
            continue
        amount = parse_price(fragment)
        if amount:
            return amount
    for match in PRICE_WON_RE.finditer(title):
        following = title[match.end(): match.end() + 5]
        if any(word in following for word in ("이상", "미만", "당", "할인", "쿠폰", "구매시")):
            continue
        amount = _won_amount(match)
        if amount:
            return amount
    return None


def parse_iso_datetime(text):
    if not text:
        return None
    text = str(text).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=KST)  # naive listing timestamps are Korean local time
    return dt.astimezone(KST)


def parse_list_time(text, now):
    """Parse listing timestamps like '18:42', '2026.12.27', '12.28', '26.12.28 12:34'."""
    if not text:
        return None
    text = str(text).strip()
    match = re.fullmatch(r"(\d{1,2}):(\d{2})", text)
    if match:
        return now.replace(hour=int(match.group(1)), minute=int(match.group(2)), second=0, microsecond=0)
    match = re.search(r"(\d{4}|\d{2})[.\-/](\d{1,2})[.\-/](\d{1,2})", text)
    if match:
        year = int(match.group(1))
        if year < 100:
            year += 2000
        try:
            return datetime(year, int(match.group(2)), int(match.group(3)), tzinfo=KST)
        except ValueError:
            return None
    match = re.fullmatch(r"(\d{1,2})[.\-/](\d{1,2})\.?", text)
    if match:
        month, day = int(match.group(1)), int(match.group(2))
        year = now.year
        try:
            dt = datetime(year, month, day, tzinfo=KST)
        except ValueError:
            return None
        if dt > now + timedelta(days=1):
            dt = dt.replace(year=year - 1)
        return dt
    match = re.fullmatch(r"(\d+)\s*분\s*전", text)
    if match:
        return now - timedelta(minutes=int(match.group(1)))
    match = re.fullmatch(r"(\d+)\s*시간\s*전", text)
    if match:
        return now - timedelta(hours=int(match.group(1)))
    return None


# ---------------------------------------------------------------------------
# ended / free / category / store
# ---------------------------------------------------------------------------

_BRACKET_ENDED = re.compile(
    r"[\[(]\s*(?:종료|품절|매진|마감|판매\s*종료|판매종료|종료됨|품절됨|행사종료|이벤트\s*종료)\s*[\])]"
)
_WORD_ENDED = re.compile(
    r"(?:품절|매진|판매\s*종료|판매종료|종료\s*(?:됨|되었|했습니다|되었습니다)|마감\s*(?:됨|되었|했습니다))"
)
_TAIL_ENDED = re.compile(r"(?:마감|품절|종료)\s*$")

_FREE_DISTRIBUTION = re.compile(
    r"(?:무료\s*(?:배포|증정|다운로드|수령|보관|제공|전환)|일시\s*무료|기간\s*한정\s*무료|평생\s*무료|100\s*%\s*할인|"
    r"무료로\s*(?:풀|배포|전환)|유료\s*게임\s*무료|무료\s*게임)",
    re.I,
)


_DEADLINE_RE = re.compile(r"(\d{1,2})\s*[/.]\s*(\d{1,2})(?:\s*일)?\s*(?:새벽\s*\d{1,2}\s*시|밤\s*\d{1,2}\s*시|오전\s*\d{1,2}\s*시|자정|\d{1,2}\s*시)?\s*(?:까지|마감)")


def _deadline_passed(title, now):
    for match in _DEADLINE_RE.finditer(title):
        month, day = int(match.group(1)), int(match.group(2))
        if not (1 <= month <= 12 and 1 <= day <= 31):
            continue
        try:
            deadline = datetime(now.year, month, day, 23, 59, tzinfo=KST)
        except ValueError:
            continue
        if deadline < now - timedelta(days=180):
            try:
                deadline = deadline.replace(year=now.year + 1)
            except ValueError:
                continue
        tail = match.group(0)
        if "새벽" in tail or "오전" in tail:
            try:
                hour = int(re.search(r"(\d{1,2})\s*시", tail).group(1))
            except (AttributeError, ValueError):
                hour = 1
            deadline = deadline.replace(hour=min(hour + 1, 23), minute=0)
        if now > deadline:
            return True
    return False


def detect_ended(title, now=None):
    if not title:
        return False
    if _BRACKET_ENDED.search(title):
        return True
    if _WORD_ENDED.search(title):
        return True
    if _TAIL_ENDED.search(title) and "임박" not in title:
        return True
    return _deadline_passed(title, now or datetime.now(KST))


def detect_free(source_id, title, store="", price=None):
    if source_id in ("epic", "steam"):
        return True
    if _FREE_DISTRIBUTION.search(title or ""):
        return True
    context = f"{title or ''} {store or ''}"
    game_store = any(word in context for word in ("에픽게임즈", "에픽 스토어", "에픽스토어", "에픽모바일", "스팀"))
    if game_store and ("무료" in (title or "") or price == 0):
        return True
    return False


def classify_category(title, source_category=None, source_id=None):
    """Pick a category; source-provided category wins when it maps cleanly."""
    hint = (source_category or "").strip()
    if source_id == "arca":
        mapped = ARCA_CATEGORY_NAME.get(hint)
        if mapped:
            return mapped
        code = hint.lower().split("category=")[-1]
        if code in ARCA_CATEGORY_CODE:
            return ARCA_CATEGORY_CODE[code]
    if source_id == "ruliweb":
        mapped = RULIWEB_CATEGORY.get(hint.lower())
        if mapped:
            return mapped
    if source_id == "ppomppu":
        mapped = PPOMPPU_CATEGORY.get(hint)
        if mapped:
            return mapped
    if source_id in ("epic", "steam"):
        return "game"

    text = (title or "").lower()
    scores = {}
    for cat, keywords in CATEGORY_KEYWORDS_LOWER.items():
        hits = sum(text.count(low) for _, low in keywords)
        if hits:
            scores[cat] = hits
    if scores:
        # tie-break order: electronics > game > food > living > fashion
        priority = {"electronics": 5, "game": 4, "food": 3, "living": 2, "fashion": 1}
        return max(scores, key=lambda c: (scores[c], priority.get(c, 0)))
    if hint and hint.lower() in RULIWEB_CATEGORY:
        return RULIWEB_CATEGORY[hint.lower()]
    return "other"


def extract_store(title, existing=None):
    if existing:
        return existing.strip()
    if not title:
        return ""
    match = re.match(r"\s*[\[(]\s*([^\[\]()]{1,18}?)\s*[\])]", title)
    if not match:
        return ""
    token = match.group(1).strip()
    low = token.lower()
    for store in KNOWN_STORES:
        if low == store.lower() or (len(store) >= 2 and store.lower() in low):
            return store
    return ""


def clean_title(title):
    text = strip_tags(title or "")
    text = re.sub(r"\s*\[\d+\]\s*$", "", text).strip()  # trailing comment count
    return re.sub(r"\s+", " ", text).strip()


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------


def fetch(url, accept="text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8", timeout=SOCKET_TIMEOUT, referer=None):
    headers = {
        "User-Agent": UA,
        "Accept": accept,
        "Accept-Encoding": "identity",
        "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.6,en;q=0.5",
        "Cache-Control": "no-cache",
        "Pragma": "no-cache",
    }
    if referer:
        headers["Referer"] = referer
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            content_type = response.headers.get("Content-Type", "")
            raw = response.read(MAX_BYTES + 1)
            if len(raw) > MAX_BYTES:
                raise ValueError("response too large")
            return content_type, raw
    except urllib.error.HTTPError as error:
        raise ValueError(f"HTTP {error.code} {error.reason}") from None


def decode_body(content_type, raw, fallback="utf-8"):
    match = re.search(r"charset=([\w-]+)", content_type or "", re.I)
    encoding = match.group(1) if match else None
    if not encoding:
        head = raw[:4000].decode("ascii", "ignore").lower()
        meta = re.search(r'charset=["\']?([\w-]+)', head)
        encoding = meta.group(1) if meta else fallback
    try:
        return raw.decode(encoding, "replace")
    except LookupError:
        return raw.decode(fallback, "replace")


# ---------------------------------------------------------------------------
# source: 아카라이브 (arca.live/b/hotdeal)
# ---------------------------------------------------------------------------

ARCA_ROW_SPLIT = re.compile(r'<div class="(vrow(?: [^"]*)?)">')


def parse_arca_page(page):
    parts = ARCA_ROW_SPLIT.split(page)
    items = []
    seen = set()
    for index in range(1, len(parts) - 1, 2):
        row_class, block = parts[index], parts[index + 1]
        if "hybrid" not in row_class or "notice" in row_class:
            continue
        if 'class="vcol col-ad"' in block or 'class="badge text-bg-success">광고' in block:
            continue
        id_match = re.search(r'href="/b/hotdeal/(\d+)', block)
        if not id_match:
            continue
        article_id = id_match.group(1)
        if article_id in seen:
            continue
        title_match = re.search(r'<a class="title hybrid-title"[^>]*>(.*?)</a>', block, re.S)
        if not title_match:
            continue
        title_html = title_match.group(1)
        title_html = re.sub(r'<span class="info">.*?</span>', " ", title_html, flags=re.S)
        title_html = re.sub(r'<span class="media-icon[^"]*"></span>', " ", title_html)
        title = clean_title(re.sub(r"</?span[^>]*>", " ", title_html))
        if len(title) < 2:
            continue

        def grab(pattern):
            match = re.search(pattern, block, re.S)
            return strip_tags(match.group(1)) if match else ""

        price_text = grab(r'<span class="deal-price">(.*?)</span>')
        delivery = grab(r'<span class="deal-delivery">(.*?)</span>')
        store = grab(r'<span class="deal-store">(.*?)</span>')
        category_match = re.search(r'<a class="badge" href="/b/hotdeal\?category=([^"]+)">([^<]*)</a>', block)
        category = ""
        if category_match:
            category = ARCA_CATEGORY_CODE.get(category_match.group(1).strip(), category_match.group(2).strip())
            if not category:
                category = category_match.group(2).strip()
        time_match = re.search(r'<time datetime="([^"]+)"', block)
        posted = parse_iso_datetime(time_match.group(1)) if time_match else None
        views_match = re.search(r'class="vcol col-view">\s*([^<]+?)\s*</span>', block)
        rate_match = re.search(r'class="vcol col-rate">\s*([^<]+?)\s*</span>', block)
        comment_match = re.search(r'class="comment-count">\s*\[?(\d+)\]?\s*</span>', block)

        seen.add(article_id)
        items.append({
            "id": f"arca:{article_id}",
            "source": "arca",
            "title": title,
            "url": f"https://arca.live/b/hotdeal/{article_id}",
            "store": store,
            "store_url": None,
            "price": parse_price(price_text),
            "price_text": price_text,
            "delivery": delivery,
            "category": ARCA_CATEGORY_NAME.get(category, category) if category else "",
            "recommends": parse_count(rate_match.group(1)) if rate_match else None,
            "comments": parse_count(comment_match.group(1)) if comment_match else None,
            "views": parse_count(views_match.group(1)) if views_match else None,
            "is_best": False,
            "is_free": detect_free("arca", title, store, parse_price(price_text)),
            "ended": detect_ended(title) or bool(re.search(r"\[\s*품절\s*\]", title)),
            "posted_at": iso(posted) if posted else None,
        })
    if not items:
        raise ValueError("arca layout unrecognized or no rows")
    return items


def fetch_arca():
    content_type, raw = fetch("https://arca.live/b/hotdeal?sort=rating", referer="https://arca.live/")
    page = decode_body(content_type, raw)
    if "hcaptcha" in page.lower() and "vrow" not in page:
        raise ValueError("arca blocked (captcha/rate limit 429)")
    return parse_arca_page(page)


# ---------------------------------------------------------------------------
# source: 클리앙 알뜰구매 (clien.net)
# ---------------------------------------------------------------------------


def parse_clien_page(page):
    items = []
    seen = set()
    for chunk in page.split('<div class="list_item ')[1:]:
        row_class = chunk.split('"', 1)[0]
        if "symph_row" not in row_class or "jirum" not in row_class or "notice" in row_class:
            continue
        id_match = re.search(r"data-board-sn=(\d+)", chunk)
        if not id_match:
            continue
        article_id = id_match.group(1)
        if article_id in seen:
            continue
        title_match = re.search(r'<span class="list_subject"[^>]*\btitle="([^"]*)"', chunk)
        if title_match:
            title = clean_title(htmlmod.unescape(title_match.group(1)))
        else:
            link_match = re.search(r'data-role="list-title-text"[^>]*>(.*?)</a>', chunk, re.S)
            if not link_match:
                continue
            title = clean_title(link_match.group(1))
        if len(title) < 2:
            continue

        likes = None
        vote_match = re.search(r'class="list_votes"[^>]*>\s*(?:<i[^>]*></i>)?\s*([\d,.]+\s*[kKmM]?)', chunk)
        if vote_match:
            likes = parse_count(vote_match.group(1))
        symph = re.search(r'class="list_symph[^"]*"[^>]*>\s*<em[^>]*>([^<]*)</em>', chunk)
        if symph and symph.group(1).strip().isdigit():
            symph_count = int(symph.group(1).strip())
            likes = max(likes or 0, symph_count)
        hit_match = re.search(r'<span class="hit">([^<]+)</span>', chunk)
        comment_match = re.search(r"data-comment-count=(\d+)", chunk) or re.search(r'title="댓글\s*(\d+)\s*개"', chunk)
        time_match = re.search(r'<span class="timestamp">([^<]+)</span>', chunk)
        cat_match = re.search(r'class="icon_keyword">([^<]*)</a>', chunk)
        category = strip_tags(cat_match.group(1)) if cat_match else ""
        if category in ("상품정보", "이벤트정보", "공동구매정보", "해외구매정보"):
            category = ""

        posted = parse_iso_datetime(time_match.group(1)) if time_match else None
        if posted is None and time_match:
            posted = parse_list_time(time_match.group(1), datetime.now(KST))

        seen.add(article_id)
        items.append({
            "id": f"clien:{article_id}",
            "source": "clien",
            "title": title,
            "url": f"https://www.clien.net/service/board/jirum/{article_id}",
            "store": extract_store(title),
            "store_url": None,
            "price": parse_title_price(title),
            "price_text": "",
            "category": "",
            "source_category": category,
            "recommends": likes,
            "comments": parse_count(comment_match.group(1)) if comment_match else None,
            "views": parse_count(hit_match.group(1)) if hit_match else None,
            "is_best": False,
            "is_free": detect_free("clien", title, extract_store(title), parse_title_price(title)),
            "ended": ("sold_out" in row_class) or detect_ended(title),
            "posted_at": iso(posted) if posted else None,
        })
    if not items:
        raise ValueError("clien layout unrecognized or no rows")
    return items


def fetch_clien():
    collected = {}
    last_error = None
    ok_pages = 0
    for url in (
        "https://www.clien.net/service/board/jirum?&od=T31&po=0",
        "https://www.clien.net/service/board/jirum?&od=T31&po=30",
    ):
        try:
            content_type, raw = fetch(url, timeout=12)
            page = decode_body(content_type, raw)
            if "접속하실 수 없습니다" in page or "비정상적인 접속" in page:
                raise ValueError("blocked page (IP restriction)")
            for item in parse_clien_page(page):
                collected.setdefault(item["id"], item)
            ok_pages += 1
        except Exception as error:  # noqa: BLE001 - try the second page even if the first failed
            last_error = error
    if ok_pages == 0:
        raise ValueError(str(last_error)[:200] if last_error else "clien fetch failed")

    # 오늘 공감순(좋아요 상위) — 베스트 표시용 (실패해도 무시)
    try:
        content_type, raw = fetch("https://www.clien.net/service/board/jirum?&od=T33&po=0", timeout=10)
        page = decode_body(content_type, raw)
        for item in parse_clien_page(page):
            if item["id"] in collected:
                collected[item["id"]]["is_best"] = True
            else:
                item["is_best"] = True
                collected[item["id"]] = item
    except Exception:  # noqa: BLE001 - optional
        pass
    return list(collected.values())


# ---------------------------------------------------------------------------
# source: 루리웹 유저 핫딜 (bbs.ruliweb.com/market/board/1020)
# ---------------------------------------------------------------------------

RULIWEB_ROW = re.compile(r'<tr[^>]*class="([^"]*table_body[^"]*)"[^>]*>(.*?)</tr>', re.S)


def _ruliweb_td(block, name):
    match = re.search(r'<td[^>]*class="[^"]*\b' + name + r'\b[^"]*"[^>]*>(.*?)</td>', block, re.S)
    return match.group(1) if match else ""


def parse_ruliweb_page(page):
    items = []
    seen = set()
    now = datetime.now(KST)
    for row_match in RULIWEB_ROW.finditer(page):
        row_class, block = row_match.group(1), row_match.group(2)
        classes = row_class.split()
        if any(token in ("daewon_ad", "notice", "ad") for token in classes):
            continue
        divsn_html = _ruliweb_td(block, "divsn")
        divsn = strip_tags(divsn_html)
        if divsn in ("공지", "AD", "설정"):
            continue
        subject_html = _ruliweb_td(block, "subject")
        link_match = re.search(r'<a class="subject_link[^"]*"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', subject_html, re.S)
        if not link_match:
            continue
        url = link_match.group(1).replace("&amp;", "&")
        id_match = re.search(r"/read/(\d+)", url)
        if not id_match:
            continue
        article_id = id_match.group(1)
        if article_id in seen:
            continue
        inner = re.sub(r'<span class="num_reply"[^>]*>.*?</span>', " ", link_match.group(2), flags=re.S)
        title = clean_title(inner)
        if len(title) < 2:
            continue
        subtitle_text = strip_tags(subject_html)
        reply_match = re.search(r'class="num_reply"[^>]*>\s*\(?(\d+)\)?', subject_html)
        recomd = parse_count(strip_tags(_ruliweb_td(block, "recomd")))
        hit = parse_count(strip_tags(_ruliweb_td(block, "hit")))
        time_text = strip_tags(_ruliweb_td(block, "time"))
        posted = parse_list_time(time_text, now)
        category = divsn if divsn not in ("BEST", "") else ""
        is_best = "best" in classes or divsn == "BEST"
        ended = bool(re.search(r"\[\s*(?:종료|품절|마감|매진)\s*\]", subtitle_text)) or detect_ended(title)

        seen.add(article_id)
        items.append({
            "id": f"ruliweb:{article_id}",
            "source": "ruliweb",
            "title": title,
            "url": f"https://bbs.ruliweb.com/market/board/1020/read/{article_id}",
            "store": extract_store(title),
            "store_url": None,
            "price": parse_title_price(title),
            "price_text": "",
            "category": "",
            "source_category": category,
            "recommends": recomd,
            "comments": parse_count(reply_match.group(1)) if reply_match else None,
            "views": hit,
            "is_best": is_best,
            "is_free": detect_free("ruliweb", title, extract_store(title), parse_title_price(title)),
            "ended": ended,
            "posted_at": iso(posted) if posted else None,
        })
    if not items:
        raise ValueError("ruliweb layout unrecognized or no rows")
    return items


def fetch_ruliweb():
    collected = {}
    last_error = None
    ok_pages = 0
    for url in (
        "https://bbs.ruliweb.com/market/board/1020",
        "https://bbs.ruliweb.com/market/board/1020?view_best=1",
    ):
        try:
            content_type, raw = fetch(url, timeout=12)
            page = decode_body(content_type, raw)
            if "접속이 제한" in page or "비정상적인 접속" in page:
                raise ValueError("blocked page")
            parsed = parse_ruliweb_page(page)
            ok_pages += 1
            for item in parsed:
                existing = collected.get(item["id"])
                if existing:
                    existing["is_best"] = existing["is_best"] or item["is_best"]
                    existing["recommends"] = max(existing.get("recommends") or 0, item.get("recommends") or 0)
                    existing["views"] = max(existing.get("views") or 0, item.get("views") or 0)
                else:
                    collected[item["id"]] = item
        except Exception as error:  # noqa: BLE001
            last_error = error
    if ok_pages == 0:
        raise ValueError(str(last_error)[:200] if last_error else "ruliweb fetch failed")
    return list(collected.values())


# ---------------------------------------------------------------------------
# source: 뽐뿌 (ppomppu.co.kr)
# ---------------------------------------------------------------------------

PPOMPPU_ROW = re.compile(r'<tr[^>]*class="[^"]*\blist[01]\b[^"]*"[^>]*>(.*?)</tr>', re.S | re.I)
PPOMPPU_LINK = re.compile(r'<a\b[^>]*href="([^"]*view\.php\?id=ppomppu(?:&amp;|&)no=(\d+)[^"]*)"[^>]*>(.*?)</a>', re.S | re.I)


def _ppomppu_block(block, now):
    id_match = re.search(r'view\.php\?id=ppomppu(?:&amp;|&)no=(\d+)', block)
    if not id_match:
        return None
    article_id = id_match.group(1)
    title_match = re.search(r'<[^>]*class="[^"]*list_title[^"]*"[^>]*>(.*?)</(?:font|b|span|a|strong)>', block, re.S)
    if title_match:
        title_html = title_match.group(1)
    else:
        anchor = re.search(
            r'<a\b[^>]*href="[^"]*view\.php\?id=ppomppu(?:&amp;|&)no=' + article_id + r'[^"]*"[^>]*>(.*?)</a>',
            block, re.S,
        )
        if not anchor:
            return None
        title_html = anchor.group(1)
    title_html = re.sub(r'<span class="list_comment[^>]*>.*?</span>', " ", title_html, flags=re.S)
    title = clean_title(title_html)
    if len(title) < 2:
        return None

    comment_match = re.search(r'class="list_comment[^"]*"[^>]*>\s*\[?\s*(\d+)', block)
    td_raw = re.findall(r"<td\b[^>]*>(.*?)</td>", block, re.S)
    td_texts = [strip_tags(cell) for cell in td_raw]
    title_index = None
    for index, cell in enumerate(td_raw):
        if "view.php?id=ppomppu" in cell or "list_title" in cell:
            title_index = index
            break
    date_text = ""
    recommends = None
    views = None
    category = ""
    if title_index is not None:
        after = td_texts[title_index + 1:]
        if len(after) >= 3:
            date_text = after[0]
            recommends = parse_count(after[1])
            views = parse_count(after[2])
        elif len(after) == 2:
            date_text, recommends = after[0], parse_count(after[1])
        elif len(after) == 1:
            date_text = after[0]
        if title_index >= 2:
            category = td_texts[1]
    posted = parse_list_time(date_text, now)
    return {
        "id": f"ppomppu:{article_id}",
        "source": "ppomppu",
        "title": title,
        "url": f"https://www.ppomppu.co.kr/zboard/view.php?id=ppomppu&no={article_id}",
        "store": extract_store(title),
        "store_url": None,
        "price": parse_title_price(title),
        "price_text": "",
        "category": "",
        "source_category": category,
        "recommends": recommends,
        "comments": parse_count(comment_match.group(1)) if comment_match else None,
        "views": views,
        "is_best": False,
        "is_free": detect_free("ppomppu", title, extract_store(title), parse_title_price(title)),
        "ended": detect_ended(title),
        "posted_at": iso(posted) if posted else None,
    }


def parse_ppomppu_page(page):
    now = datetime.now(KST)
    items = []
    seen = set()
    blocks = [match.group(1) for match in PPOMPPU_ROW.finditer(page)]
    if not blocks:
        # fallback: cut around each view.php link
        for match in PPOMPPU_LINK.finditer(page):
            start = max(0, match.start() - 1200)
            blocks.append(page[start:match.start() + 1800])
    for block in blocks:
        item = _ppomppu_block(block, now)
        if item and item["id"] not in seen:
            seen.add(item["id"])
            items.append(item)
    if not items:
        raise ValueError("ppomppu layout unrecognized or no rows")
    return items


def fetch_ppomppu():
    content_type, raw = fetch("https://www.ppomppu.co.kr/zboard/zboard.php?id=ppomppu", timeout=12)
    if not raw:
        raise ValueError("empty response")
    page = decode_body(content_type, raw, fallback="euc-kr")
    if "접속 제한" in page or "비정상적인 접속" in page or "captcha" in page.lower() or "403 Forbidden" in page:
        raise ValueError("blocked page")
    return parse_ppomppu_page(page)


# ---------------------------------------------------------------------------
# backup source: hotdeals.kr 공개 커뮤니티 목록 (아카·뽐뿌·루리웹 백업)
# ---------------------------------------------------------------------------

HOTDEALS_BASE = "https://www.hotdeals.kr"
HOTDEALS_SITES = (
    {
        "site": "ArcaHotdeal", "source": "arca", "id_prefix": "arca",
        "original": "https://arca.live/b/hotdeal/{no}",
        "quota": 30,
    },
    {
        "site": "DomesticPpomppu", "source": "ppomppu", "id_prefix": "ppomppu",
        "original": "https://www.ppomppu.co.kr/zboard/view.php?id=ppomppu&no={no}",
        "quota": 20,
    },
    {
        "site": "OverseasPpomppu", "source": "ppomppu", "id_prefix": "ppomppu:ppomppu4",
        "original": "https://www.ppomppu.co.kr/zboard/view.php?id=ppomppu4&no={no}",
        "quota": 5,
    },
    {
        "site": "AlliPpomppu", "source": "ppomppu", "id_prefix": "ppomppu:ppomppu8",
        "original": "https://www.ppomppu.co.kr/zboard/view.php?id=ppomppu8&no={no}",
        "quota": 5,
    },
    {
        "site": "RuliwebHotdeal", "source": "ruliweb", "id_prefix": "ruliweb",
        "original": "https://bbs.ruliweb.com/market/board/1020/read/{no}",
        "quota": 30,
    },
)
HOTDEALS_CARD = re.compile(r'<a class="public-deal-card" href="/deals/([A-Za-z0-9_]+)/(\d+)">')


def parse_hotdeals_ago(text, now):
    """hotdeals.kr relative time text ('18분 전 등록', '2일 전 등록') -> datetime."""
    text = (text or "").strip()
    if not text:
        return None
    if "방금" in text:
        return now
    match = re.search(r"(\d+)\s*분\s*전", text)
    if match:
        return now - timedelta(minutes=int(match.group(1)))
    match = re.search(r"(\d+)\s*시간\s*전", text)
    if match:
        return now - timedelta(hours=int(match.group(1)))
    match = re.search(r"(\d+)\s*일\s*전", text)
    if match:
        return now - timedelta(days=int(match.group(1)))
    match = re.search(r"(\d+)\s*주\s*전", text)
    if match:
        return now - timedelta(weeks=int(match.group(1)))
    match = re.search(r"(\d+)\s*개월\s*전", text)
    if match:
        return now - timedelta(days=30 * int(match.group(1)))
    return None


def parse_hotdeals_listing(page, site_conf, now, exact_times=None):
    """Parse one hotdeals.kr community listing page (/deals/{siteId})."""
    parts = HOTDEALS_CARD.split(page)
    items = []
    seen = set()
    for index in range(1, len(parts) - 2, 3):
        site, article_no, block = parts[index], parts[index + 1], parts[index + 2]
        if site != site_conf["site"] or article_no in seen:
            continue
        block = block.split("</a>", 1)[0]
        title_match = re.search(r"<h2[^>]*>(.*?)</h2>", block, re.S)
        if not title_match:
            continue
        title = clean_title(title_match.group(1))
        if len(title) < 2:
            continue

        tags_match = re.search(r'<div class="public-deal-tags">(.*?)</div>', block, re.S)
        tags = [strip_tags(x) for x in re.findall(r"<span[^>]*>(.*?)</span>", tags_match.group(1) if tags_match else "", re.S)]
        category_label = tags[1] if len(tags) > 1 else ""

        meta_match = re.search(r'<div class="public-deal-meta">(.*?)</div>', block, re.S)
        meta = [strip_tags(x) for x in re.findall(r"<span[^>]*>(.*?)</span>", meta_match.group(1) if meta_match else "", re.S)]
        ago_text = next((t for t in meta if "등록" in t), "")
        rec_match = next((re.search(r"추천\s*([\d,]+)", t) for t in meta if "추천" in t), None)
        com_match = next((re.search(r"댓글\s*([\d,]+)", t) for t in meta if "댓글" in t), None)
        posted = None
        if exact_times:
            posted = exact_times.get((site, article_no))
        if posted is None:
            posted = parse_hotdeals_ago(ago_text, now)

        price = parse_title_price(title)
        store = extract_store(title)
        seen.add(article_no)
        items.append({
            "id": f"{site_conf['id_prefix']}:{article_no}",
            "source": site_conf["source"],
            "title": title,
            "url": site_conf["original"].format(no=article_no),
            "backup_url": f"{HOTDEALS_BASE}/deals/{site}/{article_no}",
            "store": store,
            "store_url": None,
            "price": price,
            "price_text": "",
            "category": "",
            "source_category": category_label,
            "recommends": parse_count(rec_match.group(1)) if rec_match else None,
            "comments": parse_count(com_match.group(1)) if com_match else None,
            "views": None,
            "is_best": False,
            "is_free": detect_free(site_conf["source"], title, store, price),
            "ended": detect_ended(title),
            "posted_at": iso(posted) if posted else None,
            "origin": "hotdeals_kr",
        })
    if not items:
        raise ValueError(f"hotdeals.kr {site_conf['site']} layout unrecognized or no rows")
    return items


def fetch_hotdeals_rss_times():
    """Exact pubDate from the public RSS feed, keyed by (siteId, articleNo). Optional."""
    times = {}
    try:
        content_type, raw = fetch(
            HOTDEALS_BASE + "/feeds/deals.xml",
            accept="application/rss+xml,application/xml;q=0.9,*/*;q=0.8",
            timeout=12,
        )
        text = decode_body(content_type, raw)
    except Exception:  # noqa: BLE001 - exact times are a nice-to-have
        return times
    for block in re.findall(r"<item>(.*?)</item>", text, re.S):
        link = re.search(r"<link>(.*?)</link>", block, re.S)
        pub = re.search(r"<pubDate>(.*?)</pubDate>", block, re.S)
        if not link or not pub:
            continue
        match = re.search(r"/deals/([A-Za-z0-9_]+)/(\d+)", htmlmod.unescape(link.group(1)))
        if not match:
            continue
        try:
            dt = parsedate_to_datetime(pub.group(1).strip())
        except (TypeError, ValueError):
            continue
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        times[(match.group(1), match.group(2))] = dt.astimezone(KST)
    return times


def fetch_hotdeals_backup(source_id, now, exact_times=None):
    """Collect raw items for one hybrid source from hotdeals.kr community pages."""
    sites = [conf for conf in HOTDEALS_SITES if conf["source"] == source_id]
    if not sites:
        raise ValueError(f"no hotdeals.kr site for {source_id}")
    collected = {}
    last_error = None
    ok_pages = 0
    for conf in sites:
        try:
            content_type, raw = fetch(
                f"{HOTDEALS_BASE}/deals/{conf['site']}",
                timeout=15,
                referer=f"{HOTDEALS_BASE}/deals",
            )
            page = decode_body(content_type, raw)
            parsed = sorted(
                parse_hotdeals_listing(page, conf, now, exact_times),
                key=lambda item: (item.get("recommends") or 0, item.get("posted_at") or ""),
                reverse=True,
            )
            quota = conf.get("quota")
            if quota:
                parsed = parsed[:quota]
            for item in parsed:
                collected.setdefault(item["id"], item)
            ok_pages += 1
        except Exception as error:  # noqa: BLE001 - one sub-board failing keeps the others
            last_error = error
    if ok_pages == 0:
        raise ValueError(str(last_error)[:200] if last_error else "hotdeals.kr fetch failed")
    return list(collected.values())


# ---------------------------------------------------------------------------
# source: 에픽게임즈 무료 게임
# ---------------------------------------------------------------------------


def fetch_epic():
    content_type, raw = fetch(
        "https://store-site-backend-static.ak.epicgames.com/freeGamesPromotions"
        "?locale=ko-KR&country=KR&allowCountries=KR",
        accept="application/json",
        timeout=12,
    )
    payload = json.loads(raw.decode("utf-8"))
    elements = payload["data"]["Catalog"]["searchStore"]["elements"]
    if not isinstance(elements, list):
        raise ValueError("epic elements not a list")
    now_utc = datetime.now(timezone.utc)
    items = []
    for element in elements:
        if not isinstance(element, dict):
            continue
        ident, title = element.get("id"), element.get("title")
        if not isinstance(ident, str) or not ident or not isinstance(title, str) or not title:
            continue
        if "mystery game" in title.lower():
            continue  # placeholder for an unrevealed upcoming giveaway
        promotions = element.get("promotions")
        if not isinstance(promotions, dict):
            continue
        slug = element.get("urlSlug") if isinstance(element.get("urlSlug"), str) else ""
        if not slug:
            product_slug = element.get("productSlug")
            if isinstance(product_slug, str) and "[" not in product_slug and "/" in product_slug:
                slug = product_slug.split("/")[-1]
        url = f"https://store.epicgames.com/ko/p/{slug}" if slug else "https://store.epicgames.com/ko/free-games"
        for group in promotions.get("promotionalOffers") or []:
            for offer in group.get("promotionalOffers") or []:
                start = parse_iso_datetime(offer.get("startDate"))
                end = parse_iso_datetime(offer.get("endDate"))
                if start and start.astimezone(timezone.utc) > now_utc:
                    continue  # upcoming giveaway, not live yet
                ended = bool(end and end.astimezone(timezone.utc) <= now_utc)
                items.append({
                    "id": f"epic:{ident}",
                    "source": "epic",
                    "title": title,
                    "url": url,
                    "store": "에픽게임즈",
                    "store_url": url,
                    "price": 0,
                    "price_text": "무료",
                    "discount": 100,
                    "category": "game",
                    "source_category": "game",
                    "recommends": None,
                    "comments": None,
                    "views": None,
                    "is_best": False,
                    "is_free": True,
                    "ended": ended,
                    "posted_at": iso(start) if start else None,
                    "end_at": iso(end) if end else None,
                })
    return items


# ---------------------------------------------------------------------------
# source: 스팀 100% 할인 무료 게임
# ---------------------------------------------------------------------------


def fetch_steam():
    content_type, raw = fetch(
        "https://store.steampowered.com/search/results/?query&start=0&count=50"
        "&maxprice=free&specials=1&infinite=1&cc=kr",
        accept="application/json",
        timeout=15,
    )
    payload = json.loads(raw.decode("utf-8"))
    results_html = payload.get("results_html")
    total = payload.get("total_count")
    if payload.get("success") != 1 or not isinstance(results_html, str) or type(total) is not int:
        raise ValueError("steam response schema mismatch")
    items = []
    seen = set()
    for part in results_html.split('<a href="https://store.steampowered.com/app/')[1:]:
        app_match = re.match(r"(\d+)/", part)
        title_match = re.search(r'<span class="title">(.*?)</span>', part, re.S)
        if not app_match or not title_match:
            continue
        appid = app_match.group(1)
        if appid in seen:
            continue
        discount_match = re.search(r'data-discount="(\d+)"', part)
        final_match = re.search(r'data-price-final="(\d+)"', part)
        discount = int(discount_match.group(1)) if discount_match else 0
        final = int(final_match.group(1)) if final_match else None
        is_free = discount == 100 or final == 0
        if not is_free:
            continue
        original_match = re.search(r'<div class="discount_original_price">(.*?)</div>', part, re.S)
        original_text = strip_tags(original_match.group(1)) if original_match else ""
        seen.add(appid)
        items.append({
            "id": f"steam:{appid}",
            "source": "steam",
            "title": clean_title(title_match.group(1)),
            "url": f"https://store.steampowered.com/app/{appid}/",
            "store": "스팀",
            "store_url": f"https://store.steampowered.com/app/{appid}/",
            "price": 0,
            "price_text": "무료",
            "original_price_text": original_text,
            "discount": discount or 100,
            "category": "game",
            "source_category": "game",
            "recommends": None,
            "comments": None,
            "views": None,
            "is_best": False,
            "is_free": True,
            "ended": False,
            "posted_at": None,
        })
    if not items:
        raise ValueError("steam no 100% off items found")
    return items


# ---------------------------------------------------------------------------
# orchestration
# ---------------------------------------------------------------------------

SOURCES = [
    {"id": "arca", "name": "아카라이브", "fn": fetch_arca, "url": "https://arca.live/b/hotdeal", "limit": 30},
    {"id": "ppomppu", "name": "뽐뿌", "fn": fetch_ppomppu, "url": "https://www.ppomppu.co.kr/zboard/zboard.php?id=ppomppu", "limit": 30},
    {"id": "clien", "name": "클리앙", "fn": fetch_clien, "url": "https://www.clien.net/service/board/jirum", "limit": 30},
    {"id": "ruliweb", "name": "루리웹", "fn": fetch_ruliweb, "url": "https://bbs.ruliweb.com/market/board/1020", "limit": 30},
    {"id": "epic", "name": "에픽게임즈", "fn": fetch_epic, "url": "https://store.epicgames.com/ko/free-games", "limit": 10},
    {"id": "steam", "name": "스팀", "fn": fetch_steam, "url": "https://store.steampowered.com/specials/", "limit": 20},
]

# Sources that GitHub Actions IPs cannot reach directly (403 / timeout).
HYBRID_IDS = ("arca", "ppomppu", "ruliweb")
# origin values written by the Korean-IP collector (NAS or PC) that are kept fresh
PC_ORIGINS = ("pc", "nas")
PC_FRESH_MINUTES = 45


def normalize(raw, source_id, source_name, collected_at):
    title = clean_title(raw.get("title", ""))
    category = classify_category(title, raw.get("source_category"), source_id)
    # arca already mapped its category code into a key; make sure it is valid
    if category not in CATEGORY_NAMES:
        category = classify_category(title, None, source_id)
    store = raw.get("store") or extract_store(title)
    ended = bool(raw.get("ended")) or detect_ended(title, collected_at)
    price = raw.get("price")
    price_text = raw.get("price_text") or ""
    if not price_text:
        if price == 0:
            price_text = "무료"
        elif price is not None:
            price_text = f"{price:,}원"
    item = {
        "id": raw["id"],
        "source": source_id,
        "source_name": source_name,
        "title": title,
        "url": raw["url"],
        "store": store,
        "store_url": raw.get("store_url"),
        "price": price,
        "price_text": price_text,
        "original_price_text": raw.get("original_price_text") or "",
        "discount": raw.get("discount"),
        "delivery": raw.get("delivery") or "",
        "category": category,
        "category_name": CATEGORY_NAMES[category],
        "recommends": raw.get("recommends"),
        "comments": raw.get("comments"),
        "views": raw.get("views"),
        "is_best": bool(raw.get("is_best")),
        "is_free": bool(raw.get("is_free")),
        "ended": ended,
        "posted_at": raw.get("posted_at"),
        "end_at": raw.get("end_at"),
        "origin": raw.get("origin") or "direct",
        "collected_at": iso(collected_at),
    }
    if raw.get("backup_url"):
        item["backup_url"] = raw["backup_url"]
    return item


def popularity_key(item):
    return (
        1 if item.get("is_best") else 0,
        item.get("recommends") or 0,
        item.get("views") or 0,
        item.get("posted_at") or "",
    )


def select_top(items, limit):
    active = [item for item in items if not item["ended"]]
    ended = [item for item in items if item["ended"]]
    active.sort(key=popularity_key, reverse=True)
    ended.sort(key=popularity_key, reverse=True)
    selected = active[:limit]
    if len(selected) < limit and ended:
        selected += ended[: min(len(ended), limit - len(selected), 6)]
    return selected


def collect_one(source, fn=None, origin=None, now=None):
    try:
        raw_items = (fn or source["fn"])()
        if not isinstance(raw_items, list):
            raise ValueError("source returned non-list")
        now = now or datetime.now(KST)
        cutoff = iso(now - timedelta(days=7))
        normalized = []
        for raw in raw_items:
            item = normalize(raw, source["id"], source["name"], now)
            # stale posts (e.g. an all-time "best" list) are not deals anymore
            if item.get("posted_at") and item["posted_at"] < cutoff:
                continue
            if item.get("end_at") and item["end_at"] < iso(now):
                item["ended"] = True
            normalized.append(item)
        selected = select_top(normalized, source["limit"])
        if origin:
            for item in selected:
                item["origin"] = origin
        return {"ok": True, "items": selected, "error": None}
    except Exception as error:  # noqa: BLE001 - per-source isolation
        message = f"{type(error).__name__}: {str(error)[:180]}"
        return {"ok": False, "items": [], "error": message}


def fresh_pc_items(previous_by_source, source_id, now):
    """Items collected directly by the Korean-IP collector, kept while <= 45 min old."""
    items = [
        item for item in previous_by_source.get(source_id, [])
        if item.get("origin") in PC_ORIGINS
    ]
    if not items:
        return None, None
    stamps = []
    for item in items:
        dt = parse_iso_datetime(item.get("pc_updated_at") or item.get("collected_at"))
        if dt:
            stamps.append(dt)
    latest = max(stamps) if stamps else None
    if latest and (now - latest) <= timedelta(minutes=PC_FRESH_MINUTES):
        return items, latest
    return None, latest


def load_previous(path):
    if not path or not Path(path).exists():
        return None
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        return None
    return data


def main():
    parser = argparse.ArgumentParser(description="Collect popular deals into data.json")
    parser.add_argument("--output", default="data.json")
    parser.add_argument("--previous", default=None)
    args = parser.parse_args()

    socket.setdefaulttimeout(SOCKET_TIMEOUT)
    previous_path = args.previous if args.previous is not None else args.output
    previous = load_previous(previous_path)
    previous_by_source = {}
    if previous:
        for item in previous.get("items", []):
            if isinstance(item, dict) and item.get("source"):
                previous_by_source.setdefault(item["source"], []).append(item)

    collected_at = datetime.now(KST)
    results = {}
    pc_kept = {}
    pending = []
    for source in SOURCES:
        if source["id"] in HYBRID_IDS:
            kept, latest = fresh_pc_items(previous_by_source, source["id"], collected_at)
            if kept:
                pc_kept[source["id"]] = (kept, latest)
                continue
        pending.append(source)

    with ThreadPoolExecutor(max_workers=max(1, len(pending))) as executor:
        futures = {source["id"]: executor.submit(collect_one, source) for source in pending}
        for source in pending:
            try:
                results[source["id"]] = futures[source["id"]].result(timeout=SOURCE_WAIT)
            except Exception as error:  # noqa: BLE001
                results[source["id"]] = {"ok": False, "items": [], "error": f"{type(error).__name__}: timeout"}

    # hotdeals.kr backup only for hybrid sources whose direct fetch failed and
    # that have no fresh Korean-IP (NAS/PC) collection.
    backup_results = {}
    backup_targets = [
        source for source in SOURCES
        if source["id"] in HYBRID_IDS and source["id"] not in pc_kept and not results[source["id"]]["ok"]
    ]
    if backup_targets:
        exact_times = fetch_hotdeals_rss_times()
        with ThreadPoolExecutor(max_workers=len(backup_targets)) as executor:
            backup_futures = {
                source["id"]: executor.submit(
                    collect_one, source,
                    lambda sid=source["id"]: fetch_hotdeals_backup(sid, collected_at, exact_times),
                    "hotdeals_kr", collected_at,
                )
                for source in backup_targets
            }
            for source in backup_targets:
                try:
                    backup_results[source["id"]] = backup_futures[source["id"]].result(timeout=SOURCE_WAIT)
                except Exception as error:  # noqa: BLE001
                    backup_results[source["id"]] = {"ok": False, "items": [], "error": f"{type(error).__name__}: timeout"}

    items = []
    sources_status = []
    any_ok = False
    for source in SOURCES:
        sid = source["id"]
        if sid in pc_kept:
            kept, latest = pc_kept[sid]
            for item in kept:
                item.pop("stale", None)
            any_ok = True
            items.extend(kept)
            sources_status.append({
                "id": sid, "name": source["name"], "url": source["url"],
                "ok": True, "count": len(kept), "error": None, "stale": False,
                "origin": kept[0].get("origin") or "pc", "pc_updated_at": iso(latest),
            })
            continue

        result = results[sid]
        if result["ok"]:
            any_ok = True
            items.extend(result["items"])
            sources_status.append({
                "id": sid, "name": source["name"], "url": source["url"],
                "ok": True, "count": len(result["items"]), "error": None, "stale": False,
                "origin": "direct",
            })
            continue

        backup = backup_results.get(sid)
        if backup and backup["ok"]:
            any_ok = True
            items.extend(backup["items"])
            sources_status.append({
                "id": sid, "name": source["name"], "url": source["url"],
                "ok": True, "count": len(backup["items"]), "error": None, "stale": False,
                "origin": "hotdeals_kr", "direct_error": result["error"],
            })
            continue

        carried = previous_by_source.get(sid, [])
        for item in carried:
            item["stale"] = True
        items.extend(carried)
        entry = {
            "id": sid, "name": source["name"], "url": source["url"],
            "ok": False, "count": len(carried), "error": result["error"], "stale": bool(carried),
        }
        if backup:
            entry["backup_error"] = backup["error"]
        if carried and carried[0].get("origin"):
            entry["origin"] = carried[0].get("origin")
        sources_status.append(entry)

    def describe(s):
        if s["ok"]:
            text = f"ok:{s['count']}"
            if s.get("origin") in ("hotdeals_kr",) + PC_ORIGINS:
                text += f"[{s['origin']}]"
            return text
        return f"fail:{s['error']}" + (f" (kept {s['count']} old)" if s["stale"] else "")

    summary = {
        "updated_at": iso(collected_at),
        "ok_sources": sum(1 for s in sources_status if s["ok"]),
        "total_sources": len(sources_status),
        "total_items": len(items),
        "sources": {s["id"]: describe(s) for s in sources_status},
    }

    if not any_ok:
        print(json.dumps(summary, ensure_ascii=False))
        print("collect failed: every source failed; existing data.json left untouched", file=sys.stderr)
        return 1

    affiliate_info = affiliate.expand_items(items)
    items.sort(key=popularity_key, reverse=True)

    data = {
        "schema": 1,
        "updated_at": iso(collected_at),
        "updated_epoch": int(collected_at.timestamp()),
        "sources": sources_status,
        "affiliate": affiliate_info,
        "items": items,
    }
    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    temporary = output_path.with_name(output_path.name + ".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    os.replace(temporary, output_path)

    summary["affiliate"] = affiliate_info
    summary["output"] = str(output_path)
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
