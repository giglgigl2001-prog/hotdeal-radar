#!/usr/bin/env python3
"""득템 레이더 — 한국 IP 원문 수집기 (아카라이브·뽐뿌·루리웹 전용).

GitHub Actions(해외 IP)에서는 아카라이브·뽐뿌·루리웹이 403/타임아웃으로 막히므로,
한국 일반 회선 IP(24시간 켜 두는 시놀로지 NAS 또는 PC)에서 이 스크립트를 20분 주기로
실행해 세 커뮤니티만 직접 수집하고, GitHub Contents API로 `data.json`의 해당 소스
항목만 교체합니다. (클리앙·에픽게임즈·스팀 항목과 나머지 소스 상태는 그대로 유지)

  * Python 3 표준 라이브러리만 사용합니다. pip 설치가 필요 없습니다.
  * git 바이너리도 필요 없습니다. GitHub Contents API(GET + PUT with sha)만 사용합니다.
  * 토큰은 환경변수 `GITHUB_TOKEN` 또는 `--token-file <경로>`(chmod 600 권장)로만 받습니다.
    토큰 값은 저장소·데이터·로그 어디에도 기록하지 않습니다.
  * 수집한 항목에는 `"origin": "nas"`(또는 `--origin pc`)와 `"pc_updated_at"`이 붙고,
    GitHub Actions는 이 값이 45분 이내인 동안 해당 항목을 덮어쓰지 않고 보존합니다.

사용법
  GITHUB_TOKEN=... python3 pc_collector/collect_kr.py
  python3 pc_collector/collect_kr.py --token-file ~/.config/hotdeal-radar/token
  python3 pc_collector/collect_kr.py --dry-run          # 업로드 없이 미리보기 파일만 생성
  python3 pc_collector/collect_kr.py --base-file data.json --dry-run   # 오프라인 테스트
"""

import argparse
import base64
import json
import os
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import collect  # noqa: E402  (scripts/collect.py — 기존 파서 그대로 재사용)

KST = collect.KST
API = "https://api.github.com"
DEFAULT_REPO = "giglgigl2001-prog/hotdeal-radar"
DEFAULT_BRANCH = "main"
DEFAULT_PATH = "data.json"
TARGET_IDS = ("arca", "ppomppu", "ruliweb")
USER_AGENT = "hotdeal-radar-kr-collector"


# ---------------------------------------------------------------------------
# GitHub Contents API (순수 HTTP, git 불필요)
# ---------------------------------------------------------------------------

def github_request(url, token, method="GET", payload=None, timeout=30):
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": USER_AGENT,
    }
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read()
            return response.status, (json.loads(body.decode("utf-8")) if body else {})
    except urllib.error.HTTPError as error:
        body = error.read().decode("utf-8", "replace")
        try:
            parsed = json.loads(body)
        except ValueError:
            parsed = {"message": body[:300]}
        return error.code, parsed


def get_remote_data(repo, branch, path, token):
    url = f"{API}/repos/{repo}/contents/{path}?ref={branch}"
    status, payload = github_request(url, token)
    if status == 404:
        return None, None
    if status != 200:
        raise RuntimeError(f"GET contents failed: HTTP {status} {str(payload.get('message', ''))[:160]}")
    raw = base64.b64decode(payload.get("content") or "").decode("utf-8")
    return json.loads(raw), payload.get("sha")


def put_remote_data(repo, branch, path, token, data, sha, message):
    url = f"{API}/repos/{repo}/contents/{path}"
    body = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    payload = {
        "message": message,
        "content": base64.b64encode(body).decode("ascii"),
        "branch": branch,
    }
    if sha:
        payload["sha"] = sha
    return github_request(url, token, method="PUT", payload=payload)


# ---------------------------------------------------------------------------
# collect + merge
# ---------------------------------------------------------------------------

def collect_targets(origin, now):
    targets = [source for source in collect.SOURCES if source["id"] in TARGET_IDS]
    results = {}
    with ThreadPoolExecutor(max_workers=len(targets)) as executor:
        futures = {
            source["id"]: executor.submit(collect.collect_one, source, None, origin, now)
            for source in targets
        }
        for source in targets:
            try:
                results[source["id"]] = futures[source["id"]].result(timeout=collect.SOURCE_WAIT)
            except Exception as error:  # noqa: BLE001
                results[source["id"]] = {"ok": False, "items": [], "error": f"{type(error).__name__}: timeout"}
    return results


def merge_data(remote, fresh, origin, now):
    """Keep every source except the three target ones, replace those with fresh items."""
    remote = remote if isinstance(remote, dict) else {}
    remote_items = [item for item in remote.get("items", []) if isinstance(item, dict)]
    remote_status = {
        entry.get("id"): entry for entry in remote.get("sources", []) if isinstance(entry, dict)
    }
    stamp = collect.iso(now)
    items = [item for item in remote_items if item.get("source") not in TARGET_IDS]
    statuses = []
    summary = {}

    for source in collect.SOURCES:
        sid = source["id"]
        if sid not in TARGET_IDS:
            if sid in remote_status:
                statuses.append(remote_status[sid])
            continue

        result = fresh.get(sid) or {"ok": False, "items": [], "error": "not collected"}
        if result.get("ok") and result.get("items"):
            for item in result["items"]:
                item["origin"] = origin
                item["pc_updated_at"] = stamp
                item.pop("stale", None)
                items.append(item)
            statuses.append({
                "id": sid, "name": source["name"], "url": source["url"],
                "ok": True, "count": len(result["items"]), "error": None, "stale": False,
                "origin": origin, "pc_updated_at": stamp,
            })
            summary[sid] = f"ok:{len(result['items'])}"
        else:
            # 이 소스만 실패: 원격의 기존 항목과 상태를 그대로 유지 (소스 격리)
            items.extend(item for item in remote_items if item.get("source") == sid)
            previous = dict(remote_status.get(sid) or {
                "id": sid, "name": source["name"], "url": source["url"],
                "ok": False, "count": 0, "error": None, "stale": False,
            })
            previous[f"{origin}_error"] = result.get("error")
            statuses.append(previous)
            summary[sid] = f"fail:{str(result.get('error') or '')[:120]}"

    items.sort(key=collect.popularity_key, reverse=True)
    if collect.affiliate.toss_enabled() or collect.affiliate.coupang_enabled():
        affiliate_info = collect.affiliate.expand_items(items)
    else:
        # 제휴 키가 없는 환경에서는 GitHub Actions가 남긴 제휴 정보를 그대로 둔다
        affiliate_info = remote.get("affiliate") or {"toss": False, "coupang": False, "converted": 0}

    merged = {
        "schema": remote.get("schema", 1),
        "updated_at": stamp,
        "updated_epoch": int(now.timestamp()),
        "sources": statuses,
        "affiliate": affiliate_info,
        "items": items,
    }
    return merged, summary


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

def read_token(args):
    token = (os.environ.get("GITHUB_TOKEN") or "").strip()
    if not token and args.token_file:
        token = Path(args.token_file).expanduser().read_text(encoding="utf-8").strip()
    return token


def append_log(path, line):
    if not path:
        return
    try:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(line + "\n")
    except OSError:
        pass


def main():
    parser = argparse.ArgumentParser(description="Korean-IP collector for arca / ppomppu / ruliweb -> data.json")
    parser.add_argument("--repo", default=os.environ.get("GITHUB_REPO") or DEFAULT_REPO)
    parser.add_argument("--branch", default=os.environ.get("GITHUB_BRANCH") or DEFAULT_BRANCH)
    parser.add_argument("--path", default=DEFAULT_PATH)
    parser.add_argument("--token-file", default=None, help="chmod 600 토큰 파일 경로 (GITHUB_TOKEN 대신)")
    parser.add_argument("--origin", choices=("nas", "pc"), default=os.environ.get("HOTDEAL_ORIGIN") or "nas")
    parser.add_argument("--dry-run", action="store_true", help="GitHub에 올리지 않고 미리보기 파일만 저장")
    parser.add_argument("--dry-out", default=str(HERE / "data.preview.json"))
    parser.add_argument("--base-file", default=None, help="테스트용: 원격 대신 로컬 data.json을 기준으로 병합")
    parser.add_argument("--log", default=str(HERE / "pc_collector.log"))
    parser.add_argument("--attempts", type=int, default=3, help="sha 충돌(409) 시 재시도 횟수")
    args = parser.parse_args()

    now = datetime.now(KST)
    started = time.time()
    token = read_token(args)
    if not token and not args.dry_run and not args.base_file:
        print("GITHUB_TOKEN 환경변수 또는 --token-file 을 지정하세요.", file=sys.stderr)
        return 2

    fresh = collect_targets(args.origin, now)
    succeeded = [sid for sid, result in fresh.items() if result.get("ok") and result.get("items")]

    outcome = {"time": collect.iso(now), "origin": args.origin, "uploaded": False}
    if not succeeded:
        outcome["sources"] = {sid: f"fail:{str(r.get('error'))[:120]}" for sid, r in fresh.items()}
        print(json.dumps(outcome, ensure_ascii=False))
        append_log(args.log, json.dumps({**outcome, "note": "all targets failed; nothing uploaded"}, ensure_ascii=False))
        return 1

    last_status = None
    last_payload = {}
    for attempt in range(1, max(1, args.attempts) + 1):
        if args.base_file:
            remote_data = json.loads(Path(args.base_file).read_text(encoding="utf-8"))
            sha = None
        else:
            remote_data, sha = get_remote_data(args.repo, args.branch, args.path, token)

        merged, summary = merge_data(remote_data, fresh, args.origin, now)
        outcome["sources"] = summary

        if args.dry_run:
            Path(args.dry_out).write_text(json.dumps(merged, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
            outcome["dry_out"] = args.dry_out
            outcome["total_items"] = len(merged["items"])
            break

        message = f"chore: update deals ({args.origin} kr collector) {collect.iso(now)}"
        status, payload = put_remote_data(args.repo, args.branch, args.path, token, merged, sha, message)
        last_status, last_payload = status, payload
        if status in (200, 201):
            outcome["uploaded"] = True
            outcome["commit"] = (payload.get("commit") or {}).get("sha")
            outcome["total_items"] = len(merged["items"])
            break
        if status in (409, 422) and attempt < args.attempts:
            time.sleep(2)  # 다른 쪽(Actions)이 먼저 커밋함 → 최신 sha로 다시 병합
            continue
        outcome["error"] = f"PUT contents failed: HTTP {status} {str(payload.get('message', ''))[:160]}"
        break

    outcome["seconds"] = round(time.time() - started, 1)
    print(json.dumps(outcome, ensure_ascii=False))
    append_log(args.log, json.dumps(outcome, ensure_ascii=False))
    return 0 if (outcome.get("uploaded") or args.dry_run) else 1


if __name__ == "__main__":
    sys.exit(main())
