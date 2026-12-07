#!/usr/bin/env python3
"""联动家庭错题打卡、远程打印和积分乐园。"""

import argparse
import json
import os
import random
import ssl
import sys
import time
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import HTTPSHandler, ProxyHandler, Request, build_opener
from uuid import uuid4

if not Path(__file__).with_name("mistake_cli.py").is_file():
    mistake_scripts = Path(os.environ.get("KIDS_MISTAKE_HOME", "~/kids-mistake-notebook")).expanduser() / "scripts"
    sys.path.insert(0, str(mistake_scripts))

import mistake_cli


DEFAULT_ENV_FILE = Path("~/.config/family-study-autopilot/autopilot.env")
DEFAULTS = {
    "CUOTI_API_BASE": "https://example.com/cuoti/api",
    "TINGBEI_API_BASE": "https://example.com/tingbei/api",
    "JIFEN_API_BASE": "https://example.com/jifen",
    "DATA_DIR": str(mistake_cli.ROOT / "data"),
    "FAMILY_PIN": "", "JIFEN_MEMBER_DABAO": "", "JIFEN_MEMBER_ERBAO": "",
}
STUDENTS = {"dabao": "大宝", "erbao": "二宝"}
QUEST_RANKS = ((0, "🌱 错题侦察兵"), (30, "🛡️ 闯关小勇士"), (80, "⚔️ 错题克星"),
               (160, "🚀 学霸猎手"), (300, "👑 满分大魔王"))
REQUEST_TIMEOUT = 10
PRINT_WAIT = 45


class ApiError(ValueError):
    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


def load_settings(args):
    settings = DEFAULTS.copy()
    specified = args.env_file or os.environ.get("AUTOPILOT_ENV_FILE")
    env_file = Path(specified or DEFAULT_ENV_FILE).expanduser()
    if specified or env_file.exists():
        for number, raw in enumerate(env_file.read_text(encoding="utf-8-sig").splitlines(), 1):
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            key, separator, value = line.removeprefix("export ").partition("=")
            if not separator or not key.strip():
                raise ValueError(f"配置文件 {env_file} 第 {number} 行应为 KEY=VALUE。")
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            if key.strip() in settings:
                settings[key.strip()] = value
    settings.update({key: os.environ[key] for key in settings if key in os.environ})
    if args.data_dir is not None:
        settings["DATA_DIR"] = args.data_dir
    return settings


def object_field(payload, key):
    value = payload.get(key)
    if not isinstance(value, dict):
        raise ValueError(f"接口响应缺少有效的 {key} 对象。")
    return value


def review_key(review):
    return review["date"], review["result"], review["toStatus"]


def validated_review(review):
    if (not isinstance(review, dict) or type(review.get("id")) is not int
            or not isinstance(review.get("mistakeId"), str) or review.get("studentId") not in STUDENTS
            or review.get("result") not in ("pass", "fail")
            or review.get("toStatus") not in mistake_cli.STATUSES
            or not isinstance(review.get("date"), str) or "nextReviewDate" not in review):
        raise ValueError("错题接口返回了无效的打卡记录。")
    return review


def apply_review(item, review, known_ids, known_keys):
    item["status"] = review["toStatus"]
    item["nextReviewDate"] = review["nextReviewDate"]
    key = review_key(review)
    if review["id"] in known_ids or key in known_keys:
        return False
    history = {key: value for key, value in review.items() if key not in ("id", "mistakeId", "studentId")}
    item.setdefault("reviewHistory", []).append(dict(history, cloudReviewId=review["id"]))
    known_ids.add(review["id"])
    known_keys.add(key)
    return True


def restore_progress(item, history, first_removed, students):
    previous = history[-1] if history else None
    status = previous["toStatus"] if previous else first_removed.get("fromStatus", "pending")
    item["status"] = status
    if previous and "nextReviewDate" in previous:
        item["nextReviewDate"] = previous["nextReviewDate"]
        return
    reference = previous["date"] if previous else item.get("createdAt")
    if status == "mastered" or not reference:
        item["nextReviewDate"] = None
        return
    student = mistake_cli.require_student(students, item["studentId"])
    stage = tuple(mistake_cli.STATUSES).index(status)
    item["nextReviewDate"] = (date.fromisoformat(reference)
                              + timedelta(days=student["reviewIntervalsDays"][stage])).isoformat()


def reconcile(mistakes, students, reviews):
    by_item = defaultdict(list)
    # 服务端按写入顺序推进关卡。补录旧日期时，流水 ID 仍能确定先后。
    for review in sorted(reviews, key=lambda row: row["id"]):
        by_item[review["mistakeId"], review["studentId"]].append(review)
    applied = 0
    changed = False
    for item in mistakes:
        matching = by_item[item["id"], item["studentId"]]
        original = item.get("reviewHistory", [])
        old_progress = item["status"], item.get("nextReviewDate")
        cloud_ids = {review["id"] for review in matching}
        history = [row for row in original if row.get("cloudReviewId") is None or row["cloudReviewId"] in cloud_ids]
        removed = len(original) != len(history)
        if removed:
            item["reviewHistory"] = history
        known_ids = {row.get("cloudReviewId") for row in history}
        known_keys = {review_key(row) for row in history}
        count = sum(apply_review(item, review, known_ids, known_keys) for review in matching)
        if count and len(matching) > 1:
            history = item["reviewHistory"]
            ordered = iter(sorted((row for row in history if row.get("cloudReviewId") is not None),
                                  key=lambda row: row["cloudReviewId"]))
            item["reviewHistory"] = [next(ordered) if row.get("cloudReviewId") is not None else row for row in history]
        if removed and not matching:
            first_removed = next(row for row in original if row.get("cloudReviewId") is not None)
            restore_progress(item, history, first_removed, students)
        applied += count
        changed |= bool(count or removed or old_progress != (item["status"], item.get("nextReviewDate")))
    return applied, changed


def parse_review_items(args):
    if args.json_file:
        items = mistake_cli.read_json(args.json_file.expanduser())
    else:
        items = []
        for raw in args.item:
            parts = raw.split(":", 2)
            if len(parts) < 2:
                raise ValueError(f"--item 应为 <题号>:<pass|fail>[:备注]，收到 {raw!r}。")
            items.append(dict(zip(("id", "result", "note"), parts)))
    if not isinstance(items, list) or not items:
        raise ValueError("请提供非空的打卡列表。")
    for item in items:
        if (not isinstance(item, dict) or not isinstance(item.get("id"), str) or not item["id"].strip()
                or item.get("result") not in ("pass", "fail") or not isinstance(item.get("note", ""), str)):
            raise ValueError("每条打卡须提供有效的 id、pass 或 fail，以及可选的字符串 note。")
    return items


def _direct_ssl_context():
    # openssl_cafile 是 OpenSSL 的内置路径，cafile 可能被代理注入的 SSL_CERT_FILE 覆盖。
    ca_files = (ssl.get_default_verify_paths().openssl_cafile, "/etc/ssl/cert.pem",
                "/opt/homebrew/etc/openssl@3/cert.pem")
    for cafile in ca_files:
        if cafile and Path(cafile).is_file():
            return ssl.create_default_context(cafile=cafile)

    try:
        import certifi
    except ImportError:
        pass
    else:
        cafile = certifi.where()
        if Path(cafile).is_file():
            return ssl.create_default_context(cafile=cafile)

    return ssl.create_default_context()


class Autopilot:
    def __init__(self, settings):
        self.settings = settings
        self.data_dir = Path(settings["DATA_DIR"]).expanduser().resolve()
        self.today = date.today()
        self.opener = build_opener(ProxyHandler({}), HTTPSHandler(context=_direct_ssl_context()))

    def request(self, service, path, *, method="GET", payload=None, headers=None, timeout=REQUEST_TIMEOUT):
        label = f"{service.lower()} {method} {path.partition('?')[0]}"
        base = self.settings[f"{service}_API_BASE"].rstrip("/")
        headers = {"Accept": "application/json", **(headers or {})}
        body = None
        if payload is not None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        try:
            request = Request(base + path, data=body, headers=headers, method=method)
            with self.opener.open(request, timeout=timeout) as response:
                raw = response.read()
                etag = response.headers.get("ETag")
        except HTTPError as exc:
            with exc:
                detail = str(exc.reason)
                try:
                    error = json.loads(exc.read(8192))
                    if isinstance(error, dict) and isinstance(error.get("error"), str):
                        detail = error["error"]
                except (ValueError, OSError, HTTPException):
                    pass
            pin = self.settings["FAMILY_PIN"]
            if pin:
                detail = detail.replace(pin, "[已隐藏]")
            raise ApiError(f"{label} 返回 HTTP {exc.code}（{detail}）", exc.code) from None
        except (URLError, OSError, HTTPException) as exc:
            raise ApiError(f"{label} 请求失败（{getattr(exc, 'reason', exc)}）") from None
        except ValueError:
            raise ApiError(f"{label} 的 API 地址或请求配置无效。") from None
        try:
            data = json.loads(raw) if raw or method != "PUT" else {}
        except ValueError:
            raise ApiError(f"{label} 返回了无法解析的 JSON。") from None
        if not isinstance(data, dict):
            raise ApiError(f"{label} 应返回 JSON 对象。")
        if data.get("ok") is False:
            raise ApiError(f"{label} 返回失败状态。")
        return data, etag

    def pin(self):
        pin = self.settings["FAMILY_PIN"]
        if not pin:
            raise ValueError("请配置 FAMILY_PIN 后再执行打卡、撤回或打印。")
        return pin

    def pin_headers(self):
        pin = self.pin()
        return {"X-Print-Pin": pin} if pin.isascii() and pin.isprintable() and pin == pin.strip() else {}

    def protected_post(self, path, payload):
        return self.request("CUOTI", path, method="POST", payload=dict(payload, pin=self.pin()),
                            headers=self.pin_headers())[0]

    def progress(self):
        payload, _ = self.request("CUOTI", "/progress")
        reviews = payload.get("reviews")
        if not isinstance(reviews, list):
            raise ValueError("错题进度接口缺少 reviews 列表。")
        return [validated_review(review) for review in reviews]

    def member(self, state, student):
        key = f"JIFEN_MEMBER_{student.upper()}"
        configured = self.settings[key]
        members = state.get("members", [])
        if not isinstance(members, list) or any(not isinstance(member, dict) for member in members):
            raise ValueError("积分乐园成员列表格式无效。")
        if configured:
            return next((member for member in members if member.get("id") == configured), {"id": configured})
        aliases = (student, STUDENTS[student])
        matches = [member for member in members if isinstance(member.get("id"), str) and member["id"]
                   and any(member.get(field) in aliases for field in ("id", "studentId", "name", "nickname"))]
        if len(matches) == 1:
            return matches[0]
        raise ValueError(f"无法唯一识别{STUDENTS[student]}的积分乐园成员，请配置 {key}。")

    def status(self):
        services = {}
        progress_error = None
        with mistake_cli.directory_lock(self.data_dir):
            students, mistakes = self.load_notebook()
            try:
                reviews = self.progress()
            except ValueError as exc:
                progress_error = str(exc)
            else:
                reconcile(mistakes, students, reviews)
        for service, path in (("CUOTI", "/health"), ("TINGBEI", "/health"), ("JIFEN", "/api/state")):
            try:
                payload, _ = self.request(service, path)
                if service == "JIFEN":
                    state = payload
                    payload = {"ok": True}
                services[service.lower()] = dict(payload, ok=True)
            except ValueError as exc:
                services[service.lower()] = {"ok": False, "error": str(exc)}
        summaries = {}
        for student in STUDENTS:
            items = mistake_cli.student_records(mistakes, student)
            stats = mistake_cli.stats_for(items, students, student, self.today)
            history = [review for item in items for review in item.get("reviewHistory", [])]
            passes = sum(review["result"] == "pass" for review in history)
            fails = sum(review["result"] == "fail" for review in history)
            xp = passes * 10 + stats["mastered"] * 30
            rank = next(name for threshold, name in reversed(QUEST_RANKS) if xp >= threshold)
            summary = {key: stats[key] for key in ("total", "active", "mastered", "dueToday")}
            summary.update(totalReviews=passes + fails, passCount=passes, failCount=fails, xp=xp, rank=rank, points=None)
            if services["jifen"]["ok"]:
                try:
                    member = self.member(state, student)
                    if "ledger" in state:
                        summary["points"] = sum(entry["points"] for entry in self.ledger(state)
                                                if entry.get("memberId") == member["id"])
                    else:
                        summary["points"] = member.get("points", member.get("balance"))
                        if type(summary["points"]) not in (int, float):
                            raise ValueError("积分接口缺少成员余额和积分流水。")
                except (KeyError, TypeError, ValueError) as exc:
                    summary["points"] = None
                    services["jifen"].setdefault("memberErrors", {})[student] = str(exc)
            summaries[student] = summary
        result = {"ok": True, "cloudReachable": progress_error is None, "services": services, "students": summaries}
        if progress_error is not None:
            result["progressError"] = progress_error
        return result

    def load_notebook(self):
        return (mistake_cli.read_json(self.data_dir / "students.json"),
                mistake_cli.read_json(self.data_dir / "mistakes.json"))

    def save(self, students, mistakes):
        mistake_cli.refresh_web(self.data_dir, students, mistakes, self.today, save=True)

    def sync_progress(self, force):
        with mistake_cli.directory_lock(self.data_dir):
            students, mistakes = self.load_notebook()
            reviews = self.progress()
            applied, changed = reconcile(mistakes, students, reviews)
            if changed or force:
                self.save(students, mistakes)
        return {"ok": True, "cloudReviewCount": len(reviews), "appliedCount": applied, "rebuiltWeb": changed or force}

    def batch_review(self, args):
        items = parse_review_items(args)
        reviewed = args.date or self.today.isoformat()
        if date.fromisoformat(reviewed).isoformat() != reviewed:
            raise ValueError("--date 必须是有效的 YYYY-MM-DD。")
        self.pin()
        completed = []
        with mistake_cli.directory_lock(self.data_dir):
            students, mistakes = self.load_notebook()
            _, changed = reconcile(mistakes, students, self.progress())
            by_id = {item["id"]: item for item in mistakes}
            missing = sorted({entry["id"] for entry in items} - by_id.keys())
            if missing:
                raise ValueError(f"找不到错题 {', '.join(missing)}。")
            try:
                for entry in items:
                    item = by_id[entry["id"]]
                    response = self.protected_post("/reviews", {
                        "mistakeId": item["id"], "studentId": item["studentId"], "currentStatus": item["status"],
                        "result": entry["result"], "note": entry.get("note", ""), "date": reviewed,
                    })
                    review = validated_review(object_field(response, "review"))
                    if (review["mistakeId"], review["studentId"]) != (item["id"], item["studentId"]):
                        raise ValueError("服务端返回的打卡归属与请求不一致。")
                    history = item.get("reviewHistory", [])
                    apply_review(item, review, {row.get("cloudReviewId") for row in history},
                                 {review_key(row) for row in history})
                    completed.append(dict(review, pointsAwarded=response.get("pointsAwarded", review.get("pointsAwarded", 0)),
                                          pointsNote=response.get("pointsNote", "")))
            except ValueError as exc:
                raise ValueError(f"错题 {entry['id']} 打卡出错，已确认 {len(completed)}/{len(items)} 条。"
                                 f"{exc} 可用 sync-progress 核对云端记录。") from None
            finally:
                if changed or completed:
                    self.save(students, mistakes)
        return {"ok": True, "reviews": completed, "reviewCount": len(completed), "rebuiltWeb": True,
                "totalPointsAwarded": sum(review["pointsAwarded"] for review in completed)}

    def undo_review(self, args):
        fields = {"reviewId": args.review_id} if args.review_id is not None else {"mistakeId": args.id}
        self.pin()
        with mistake_cli.directory_lock(self.data_dir):
            students, mistakes = self.load_notebook()
            reviews = self.progress()
            # 同步后再撤回，刚在网页完成的打卡也有可恢复的上一状态。
            reconcile(mistakes, students, reviews)
            response = self.protected_post("/reviews/undo", fields)
            deleted_id = response.get("deletedId")
            if type(deleted_id) is not int:
                raise ValueError("撤回接口未返回有效的 deletedId，请用 sync-progress 核对记录。")
            reconcile(mistakes, students, [review for review in reviews if review["id"] != deleted_id])
            self.save(students, mistakes)
        return {"ok": True, "deletedId": deleted_id, "rebuiltWeb": True}

    def print_mistakes(self, args):
        with mistake_cli.directory_lock(self.data_dir):
            students, mistakes = self.load_notebook()
            _, changed = reconcile(mistakes, students, self.progress())
            owned = {item["id"]: item for item in mistake_cli.student_records(mistakes, args.student)}
            active = [item for item in owned.values() if item["status"] != "mastered"]
            if args.ids is not None:
                ids = list(dict.fromkeys(part.strip() for part in args.ids.split(",")))
                invalid = [item_id or "（空题号）" for item_id in ids if item_id not in owned]
                if invalid:
                    raise ValueError(f"以下题号不存在或不属于{STUDENTS[args.student]}：{', '.join(invalid)}。")
                selected = [owned[item_id] for item_id in ids]
            elif args.random is not None:
                selected = random.Random(args.seed).sample(active, min(args.random, len(active)))
            elif args.recent is not None:
                selected = sorted(active, key=lambda item: (item.get("createdAt", ""), item["id"]), reverse=True)[:args.recent]
            else:
                selected = [item for item in active if item["status"] == "pending"]
            if not selected:
                raise ValueError(f"{STUDENTS[args.student]}没有符合条件的错题。")
            originals = args.mode != "variants"
            variants = args.mode != "originals"
            variant_count = sum(len(item.get("variants", [])) for item in selected) if variants else 0
            if not originals and not variant_count:
                raise ValueError("选中的错题没有变式，无法打印仅变式试卷。")
            payload = {"studentId": args.student, "ids": [item["id"] for item in selected], "edition": args.edition,
                       "includeOriginals": originals, "includeVariants": variants, "title": args.title}
            if changed and not args.dry_run:
                self.save(students, mistakes)
        result = {"ok": True, "dryRun": args.dry_run, "payload": payload,
                  "originalCount": len(selected) if originals else 0, "variantCount": variant_count}
        if args.dry_run:
            return result
        response = self.protected_post("/print-jobs", payload)
        job = object_field(response, "job")
        timed_out = False
        if args.wait:
            job, timed_out = self.wait_for_print(job)
        return dict(result, ok=job.get("status") != "failed" and not timed_out, job=job,
                    deduplicated=response.get("deduplicated", False), timedOut=timed_out)

    def wait_for_print(self, job):
        job_id = job.get("id")
        if not isinstance(job_id, str) or not job_id:
            raise ValueError("打印接口未返回有效的任务 ID。")
        path = f"/print-jobs/{quote(job_id, safe='')}"
        headers = self.pin_headers()
        if not headers:
            path += "?" + urlencode({"pin": self.pin()})
        deadline = time.monotonic() + PRINT_WAIT
        while job.get("status") not in ("done", "failed"):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return job, True
            try:
                response, _ = self.request("CUOTI", path, headers=headers, timeout=min(REQUEST_TIMEOUT, remaining))
                job = object_field(response, "job")
            except ApiError as exc:
                if exc.status is not None and exc.status < 500:
                    raise ApiError(f"打印任务 {job_id} 已提交，查询失败。{exc}", exc.status) from None
            if job.get("status") not in ("done", "failed"):
                time.sleep(max(0, min(1, deadline - time.monotonic())))
        return job, False

    @staticmethod
    def ledger(state):
        ledger = state.get("ledger")
        if not isinstance(ledger, list) or any(not isinstance(entry, dict) for entry in ledger):
            raise ValueError("积分流水 ledger 格式无效。")
        return ledger

    def award_points(self, args):
        description = args.description.strip()
        if not description or (args.event_id is not None and not args.event_id.strip()):
            raise ValueError("奖励说明和显式指定的事件 ID 必须是非空字符串。")
        event_id = args.event_id or uuid4().hex
        entry_id = f"autopilot_{event_id}"
        created_at = datetime.now(timezone.utc).isoformat()
        path = "/api/state"
        for attempt in range(4):
            state, etag = self.request("JIFEN", path)
            ledger = self.ledger(state)
            existing = next((entry for entry in ledger if entry.get("id") == entry_id), None)
            if existing is not None:
                return {"ok": True, "alreadyAwarded": True, "eventId": event_id, "pointsAwarded": 0, "entry": existing}
            member = self.member(state, args.student)
            if not etag:
                raise ValueError("积分服务缺少 ETag，无法安全写入流水。")
            entry = {"id": entry_id, "memberId": member["id"], "points": args.points, "tag": args.tag,
                     "description": description, "createdAt": created_at}
            ledger.insert(0, entry)
            try:
                self.request("JIFEN", path, method="PUT", payload=state, headers={"If-Match": etag})
            except ApiError as exc:
                if exc.status != 409 or attempt == 3:
                    raise ApiError(f"积分事件 {event_id} 写入未确认。{exc} 重试时可复用同一 --event-id。", exc.status) from None
            else:
                return {"ok": True, "alreadyAwarded": False, "eventId": event_id,
                        "pointsAwarded": args.points, "entry": entry}


def positive_int(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("必须是正整数。")
    return number


def parse_args(argv):
    def common(parser, default):
        parser.add_argument("--env-file", type=Path, default=default, help="KEY=VALUE 配置文件")
        parser.add_argument("--data-dir", type=Path, default=default, help="错题数据目录")
        parser.add_argument("--format", choices=("json", "text"), default="json" if default is None else default)

    parser = argparse.ArgumentParser(description=__doc__)
    common(parser, None)
    shared = argparse.ArgumentParser(add_help=False)
    common(shared, argparse.SUPPRESS)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status", parents=[shared], help="查看服务状态和两娃战绩")
    sync = commands.add_parser("sync-progress", parents=[shared], help="同步云端打卡到本地")
    sync.add_argument("--force-rebuild", action="store_true")
    batch = commands.add_parser("batch-review", parents=[shared], help="批量打卡并同步积分结果")
    source = batch.add_mutually_exclusive_group(required=True)
    source.add_argument("--item", action="append", metavar="ID:RESULT[:NOTE]")
    source.add_argument("--json-file", type=Path)
    batch.add_argument("--date", metavar="YYYY-MM-DD")
    undo = commands.add_parser("undo-review", parents=[shared], help="撤回云端打卡")
    target = undo.add_mutually_exclusive_group(required=True)
    target.add_argument("--review-id", type=positive_int)
    target.add_argument("--id")
    printing = commands.add_parser("print-mistakes", parents=[shared], help="只为指定孩子选题和遥控打印")
    printing.add_argument("--student", choices=STUDENTS, required=True)
    selection = printing.add_mutually_exclusive_group(required=True)
    selection.add_argument("--ids")
    selection.add_argument("--random", type=positive_int)
    selection.add_argument("--pending", action="store_true")
    selection.add_argument("--recent", type=positive_int)
    printing.add_argument("--seed", type=int)
    printing.add_argument("--mode", choices=("both", "originals", "variants"), default="both")
    printing.add_argument("--edition", choices=("child", "parent"), default="child")
    printing.add_argument("--title", default="")
    printing.add_argument("--dry-run", action="store_true")
    printing.add_argument("--wait", action="store_true")
    award = commands.add_parser("award-points", parents=[shared], help="在家庭积分乐园加分")
    award.add_argument("--student", choices=STUDENTS, required=True)
    award.add_argument("--points", type=int, choices=range(1, 11), required=True)
    award.add_argument("--tag", default="学习奖励")
    award.add_argument("--description", required=True)
    award.add_argument("--event-id")
    return parser.parse_args(argv)


def text_output(command, result):
    if command == "status":
        lines = [f"云端打卡 {'可用' if result['cloudReachable'] else result['progressError']}"]
        for service, health in result["services"].items():
            detail = health.get("statusText") or ("可用" if health["ok"] else health["error"])
            lines.append(f"{service} {detail}")
            lines.extend(health.get("memberErrors", {}).values())
        for student, summary in result["students"].items():
            points = summary["points"] if summary["points"] is not None else "未知"
            lines.append(f"{STUDENTS[student]} 共 {summary['total']} 题，待消灭 {summary['active']}，"
                         f"已消灭 {summary['mastered']}，今日应复测 {summary['dueToday']}，"
                         f"打卡 {summary['totalReviews']} 次（通过 {summary['passCount']}，失败 {summary['failCount']}），"
                         f"{summary['xp']} XP · {summary['rank']} · 家庭积分 {points}")
        return "\n".join(lines)
    if command == "sync-progress":
        web = "已刷新网页" if result["rebuiltWeb"] else "无需刷新网页"
        return f"收到 {result['cloudReviewCount']} 条云端打卡，新增 {result['appliedCount']} 条，{web}。"
    if command == "batch-review":
        lines = [f"{row['mistakeId']} {row['fromStatus']} -> {row['toStatus']} {row['pointsNote']}".rstrip()
                 for row in result["reviews"]]
        return "\n".join([*lines, f"已同步 {result['reviewCount']} 条打卡，家庭积分 +{result['totalPointsAwarded']}。"])
    if command == "undo-review":
        return f"已撤回云端打卡 {result['deletedId']} 并刷新网页。"
    if command == "print-mistakes":
        payload = result["payload"]
        label = f"{STUDENTS[payload['studentId']]} {'、'.join(payload['ids'])}"
        count = f"{result['originalCount']} 道原题、{result['variantCount']} 道变式"
        if result["dryRun"]:
            return f"打印预览 {label}，{count}，{'孩子卷' if payload['edition'] == 'child' else '家长卷'}。"
        job = result["job"]
        detail = "等待最终状态超时" if result["timedOut"] else job.get("message") or job.get("status")
        return f"{label}，{count}。打印任务 {job.get('id')} {detail}。"
    if result["alreadyAwarded"]:
        return f"积分事件 {result['eventId']} 已入账。"
    return f"已加 {result['pointsAwarded']} 分，事件 ID {result['eventId']}。"


def main(argv=None):
    args = parse_args(argv)
    try:
        pilot = Autopilot(load_settings(args))
        if args.command == "status":
            result = pilot.status()
        elif args.command == "sync-progress":
            result = pilot.sync_progress(args.force_rebuild)
        elif args.command == "batch-review":
            result = pilot.batch_review(args)
        elif args.command == "undo-review":
            result = pilot.undo_review(args)
        elif args.command == "print-mistakes":
            result = pilot.print_mistakes(args)
        else:
            result = pilot.award_points(args)
    except (OSError, ValueError) as exc:
        error = {"ok": False, "error": str(exc)}
        print(mistake_cli.json_text(error).rstrip() if args.format == "json" else f"错误：{exc}", file=sys.stderr)
        return 1
    print(mistake_cli.json_text(result).rstrip() if args.format == "json" else text_output(args.command, result))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
