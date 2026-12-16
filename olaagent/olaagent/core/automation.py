# -*- coding: utf-8 -*-
"""自动化引擎：cron 表达式、条件 watcher、webhook 触发、失败告警。

数据格式与 Node 版一致：
- data/cron.json：{jobs:[{expression/every_minutes/at,command/message/text,
  alert_channel}], runs:[]}
- data/automation.json：{watchers:[], runs:[]}
- data/webhooks.json：{webhooks:[{name,token,action_type,action,
  alert_channel}], events:[]}
- data/hooks.json：{hooks:[{event,action}]}
动作三类：message（交给大脑）、command（本机命令，危险命令拒绝）、
notify（界面通知）。失败统一写通知，并可推到已配置的群 webhook。
"""
import hashlib
import json
import re
import subprocess
import time
import urllib.request
import uuid
from datetime import datetime, timedelta
from pathlib import Path

from .config import (DATA_DIR, LOCK, NOTIFICATIONS_FILE, WORKSPACE,
                     is_dangerous_command, load_config, load_json, save_json)

CRON_FILE = DATA_DIR / "cron.json"
AUTOMATION_FILE = DATA_DIR / "automation.json"
WEBHOOKS_FILE = DATA_DIR / "webhooks.json"
HOOKS_FILE = DATA_DIR / "hooks.json"

_MONTH_NAMES = {name: i + 1 for i, name in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun",
     "jul", "aug", "sep", "oct", "nov", "dec"))}
_DOW_NAMES = {name: i for i, name in enumerate(
    ("sun", "mon", "tue", "wed", "thu", "fri", "sat"))}


def _parse_cron_field(field, low, high, names=None):
    values = set()
    field = str(field or "").strip().lower()
    if not field:
        raise ValueError("cron 字段为空")
    for part in field.split(","):
        part = part.strip()
        if not part:
            raise ValueError("cron 字段有空项")
        step = 1
        if "/" in part:
            part, step_text = part.split("/", 1)
            step = int(step_text)
            if step <= 0:
                raise ValueError("cron 步长必须大于 0")
        if part == "*":
            start, end = low, high
        elif "-" in part:
            start_text, end_text = part.split("-", 1)
            start = (names or {}).get(start_text, None)
            end = (names or {}).get(end_text, None)
            start = int(start_text) if start is None else start
            end = int(end_text) if end is None else end
        else:
            value = (names or {}).get(part, None)
            value = int(part) if value is None else value
            start = end = value
        if start < low or end > high or start > end:
            raise ValueError("cron 值超出范围：%s" % part)
        values.update(range(start, end + 1, step))
    return values


def parse_cron_expression(expression):
    parts = str(expression or "").strip().split()
    if len(parts) != 5:
        raise ValueError("cron 表达式要 5 段：分 时 日 月 周，如 0 9 * * 1-5")
    return {
        "minute": _parse_cron_field(parts[0], 0, 59),
        "hour": _parse_cron_field(parts[1], 0, 23),
        "day": _parse_cron_field(parts[2], 1, 31),
        "month": _parse_cron_field(parts[3], 1, 12, _MONTH_NAMES),
        # 0 和 7 都表示周日
        "weekday": {0 if v == 7 else v for v in
                    _parse_cron_field(parts[4], 0, 7, _DOW_NAMES)},
        "day_restricted": parts[2] != "*",
        "weekday_restricted": parts[4] != "*",
    }


def cron_matches(expression, when=None):
    parsed = parse_cron_expression(expression) \
        if isinstance(expression, str) else expression
    when = when or datetime.now()
    if when.minute not in parsed["minute"]:
        return False
    if when.hour not in parsed["hour"]:
        return False
    if when.month not in parsed["month"]:
        return False
    day_ok = when.day in parsed["day"]
    # Python Monday=0；cron Sunday=0
    cron_weekday = (when.weekday() + 1) % 7
    weekday_ok = cron_weekday in parsed["weekday"]
    if parsed["day_restricted"] and parsed["weekday_restricted"]:
        return day_ok or weekday_ok
    return day_ok and weekday_ok


def _tzinfo(name):
    name = str(name or "").strip()
    if not name:
        return None
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(name)
    except Exception:
        pass
    # 无 tzdata 时支持 UTC+8 / +08:00 形式
    m = re.fullmatch(r"(?:UTC)?([+-])(\d{1,2})(?::?(\d{2}))?", name, re.I)
    if m:
        from datetime import timezone
        sign = 1 if m.group(1) == "+" else -1
        return timezone(sign * timedelta(hours=int(m.group(2)),
                                         minutes=int(m.group(3) or 0)))
    if name.upper() in ("UTC", "GMT", "Z"):
        from datetime import timezone
        return timezone.utc
    return None


def _when_in_timezone(now, timezone_name=""):
    tz = _tzinfo(timezone_name)
    if tz is None:
        return datetime.fromtimestamp(now)
    return datetime.fromtimestamp(now, tz=tz).replace(tzinfo=None)


def next_cron_run(expression, after=None, timezone_name=""):
    parsed = parse_cron_expression(expression)
    base = after or _when_in_timezone(time.time(), timezone_name)
    cursor = base.replace(second=0, microsecond=0) + timedelta(minutes=1)
    for _ in range(366 * 24 * 60):
        if cron_matches(parsed, cursor):
            return cursor
        cursor += timedelta(minutes=1)
    return None


def _notify(text):
    with LOCK:
        notes = load_json(NOTIFICATIONS_FILE, [])
        notes.append({"id": uuid.uuid4().hex[:8], "text": str(text)[:1000],
                      "ts": time.time(), "read": False})
        save_json(NOTIFICATIONS_FILE, notes[-200:])


def alert_failure(title, detail="", alert_channel="", retries=2,
                  sender=None, sleep=None):
    """失败告警：通知 + 按路由逐个通道投递，失败重试，仍失败写死信。"""
    text = "自动化失败：%s%s" % (title, ("。%s" % detail) if detail else "")
    _notify(text)
    channels = alert_channel if isinstance(alert_channel, (list, tuple)) \
        else [c.strip() for c in str(alert_channel or "").split(",") if c.strip()]
    sleep = sleep or time.sleep
    for raw_channel in channels:
        channel = {"feishu": "feishu_webhook"}.get(raw_channel, raw_channel)
        delivered, last_error = False, ""
        for attempt in range(max(1, int(retries or 1))):
            try:
                if sender is not None:
                    sender(channel, text)
                else:
                    from ..channels.im import WEBHOOK_CHANNELS, webhook_send
                    cfg = load_config()
                    if channel not in WEBHOOK_CHANNELS or not cfg.get(
                            WEBHOOK_CHANNELS[channel]["config_key"]):
                        raise RuntimeError("通道 %s 未配置" % channel)
                    webhook_send(channel, cfg, text)
                delivered = True
                break
            except Exception as e:
                last_error = str(e)
                if attempt + 1 < max(1, int(retries or 1)):
                    sleep(min(30, 2 ** attempt))
        if not delivered:
            try:
                with LOCK:
                    data = _automation_data()
                    data.setdefault("dead_letters", []).append({
                        "ts": time.time(), "channel": channel, "text": text,
                        "error": last_error})
                    data["dead_letters"] = data["dead_letters"][-200:]
                    save_json(AUTOMATION_FILE, data)
            except Exception:
                pass
    return text


def _render_template(template, payload):
    text = str(template or "")
    if payload is None:
        return text

    def replace(match):
        key = match.group(1).strip()
        if key in ("json", "payload"):
            return json.dumps(payload, ensure_ascii=False)
        value = payload
        for part in key.split("."):
            if isinstance(value, dict) and part in value:
                value = value[part]
            else:
                return match.group(0)
        return str(value)

    rendered = re.sub(r"\{\{\s*([^{}]+)\s*\}\}", replace, text)
    if rendered == text and payload not in ("", {}, []):
        rendered += "\n\n触发数据：" + json.dumps(payload, ensure_ascii=False)[:2000]
    return rendered


def run_action(action_type, action, payload=None, source="automation",
               alert_channel=""):
    """执行自动化动作，返回 {ok, detail}；失败自动告警。"""
    action_type = str(action_type or "notify").strip().lower()
    rendered = _render_template(action, payload)
    try:
        if action_type == "command":
            if is_dangerous_command(rendered):
                raise ValueError("危险命令被自动化策略拒绝：%s" % rendered[:120])
            proc = subprocess.run(rendered, shell=True, cwd=str(WORKSPACE),
                                  capture_output=True, timeout=120)
            detail = (proc.stdout.decode("utf-8", errors="replace")
                      or proc.stderr.decode("utf-8", errors="replace"))[:1000]
            if proc.returncode != 0:
                raise RuntimeError(detail or "命令退出码 %d" % proc.returncode)
            return {"ok": True, "detail": detail}
        if action_type == "message":
            from .loop import resolve_approval, start_chat
            result = start_chat("automation-" + str(source), rendered,
                                channel="automation")
            while result.get("status") == "pending_approval":
                result = resolve_approval(result["approval_id"], False)
            return {"ok": True, "detail": str(result.get("reply") or "")[:1000]}
        _notify(rendered or "自动化已触发")
        return {"ok": True, "detail": "已生成通知"}
    except Exception as e:
        alert_failure(source, str(e), alert_channel)
        return {"ok": False, "detail": str(e)}


def _cron_data():
    data = load_json(CRON_FILE, {"jobs": [], "runs": []})
    return data if isinstance(data, dict) else {"jobs": [], "runs": []}


def run_cron_job(job):
    if job.get("action_type") and job.get("action"):
        action_type, action = job["action_type"], job["action"]
    elif job.get("command"):
        action_type, action = "command", job["command"]
    elif job.get("message"):
        action_type, action = "message", job["message"]
    else:
        action_type, action = "notify", job.get("text", "定时提醒")
    result = run_action(action_type, action, source="cron-" + str(job.get("id")),
                        alert_channel=job.get("alert_channel") or job.get("alert", ""))
    record = {"job_id": job.get("id"), "ts": time.time(),
              "ok": result["ok"], "detail": result["detail"][:500],
              "kind": "cron", "name": job.get("text", "")}
    with LOCK:
        data = _cron_data()
        data.setdefault("runs", []).append(record)
        data["runs"] = data["runs"][-500:]
        save_json(CRON_FILE, data)
    return record


def cron_due(job, now=None, when=None):
    """触发判断：cron 表达式(+时区) / at(ISO 一次性或 HH:MM 每日) /
    every_minutes / every_seconds / stream(内容变化，见 check_stream_job)。"""
    now = now or time.time()
    tz_name = job.get("timezone") or job.get("tz") or ""
    when = when or _when_in_timezone(now, tz_name)
    trigger = str(job.get("trigger_type") or job.get("trigger") or "").lower()
    expression = job.get("expression") or job.get("expr")
    if trigger == "stream" or job.get("stream"):
        return False  # stream 在 tick 里按内容哈希判断
    if expression or trigger == "cron":
        minute_key = when.strftime("%Y-%m-%d %H:%M")
        return bool(expression) and cron_matches(expression, when) and \
            job.get("last_run_minute") != minute_key
    if job.get("every_seconds") or trigger == "every":
        interval = float(job.get("every_seconds")
                         or float(job.get("every_minutes") or 0) * 60)
        if interval <= 0:
            return False
        last = job.get("last_run") or job.get("created_at") or now
        return now - last >= interval
    if job.get("every_minutes"):
        last = job.get("last_run") or job.get("created_at") or now
        return now - last >= float(job["every_minutes"]) * 60
    at = str(job.get("at") or "")
    if at:
        if re.fullmatch(r"\d{2}:\d{2}", at):
            return when.strftime("%H:%M") == at and \
                job.get("last_run_day") != when.strftime("%Y-%m-%d")
        # ISO 一次性：到点触发一次
        try:
            target = datetime.fromisoformat(at.replace("Z", "+00:00"))
            if target.tzinfo is not None:
                target_ts = target.timestamp()
            else:
                tz = _tzinfo(tz_name)
                target_ts = target.replace(tzinfo=tz).timestamp() if tz \
                    else target.timestamp()
        except Exception:
            return False
        return now >= target_ts and not job.get("last_run")
    return False


def _stream_snapshot(job):
    stream = job.get("stream") if isinstance(job.get("stream"), dict) else {}
    kind = str(stream.get("type") or job.get("stream_type") or "url").lower()
    target = str(stream.get("target") or job.get("stream_target") or "")
    if kind == "file":
        path = Path(target).expanduser()
        raw = path.read_bytes()[:2 * 1024 * 1024] if path.exists() else b""
        return hashlib.sha256(raw).hexdigest(), raw.decode("utf-8", "replace")
    if kind == "command":
        if is_dangerous_command(target):
            raise ValueError("stream 命令命中危险清单，已拒绝")
        proc = subprocess.run(target, shell=True, cwd=str(WORKSPACE),
                              capture_output=True, timeout=60)
        raw = proc.stdout + proc.stderr
        return hashlib.sha256(raw).hexdigest(), raw.decode("utf-8", "replace")
    req = urllib.request.Request(target, headers={"User-Agent": "olaagent"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        raw = resp.read(2 * 1024 * 1024)
    return hashlib.sha256(raw).hexdigest(), raw.decode("utf-8", "replace")


def check_stream_job(job, force=False):
    """stream 触发：内容哈希变化（且满足 condition）才跑动作，带去重。"""
    now = time.time()
    interval = float(job.get("interval_seconds") or 60)
    if not force and now - float(job.get("last_checked") or 0) < interval:
        return None
    digest, text = _stream_snapshot(job)
    job["last_checked"] = now
    changed = bool(job.get("last_hash")) and digest != job.get("last_hash")
    job["last_hash"] = digest
    if not changed:
        return None
    if not _condition_ok(job, text):
        return None
    if _deduped(job, digest, now):
        return None
    job["last_run"] = now
    job["last_trigger_hash"] = digest
    job["last_trigger_at"] = now
    return run_cron_job(job)


def _condition_ok(job, text=""):
    """条件：condition_regex 匹配文本，或 condition_script 命令退出码 0。
    脚本从 stdin 读触发文本；危险命令拒绝。"""
    pattern = job.get("condition_regex") or job.get("condition")
    if pattern and not re.search(str(pattern), text or "", flags=re.S):
        return False
    script = job.get("condition_script") or job.get("script")
    if script:
        if is_dangerous_command(str(script)):
            return False
        try:
            proc = subprocess.run(str(script), shell=True, cwd=str(WORKSPACE),
                                  input=(text or "").encode("utf-8"),
                                  capture_output=True, timeout=60)
            return proc.returncode == 0
        except Exception:
            return False
    return True


def _deduped(job, digest, now):
    window = float(job.get("dedupe_window_seconds")
                   or job.get("dedupe_window") or 0)
    return bool(window and job.get("last_trigger_hash") == digest
                and now - float(job.get("last_trigger_at") or 0) < window)


def _automation_data():
    data = load_json(AUTOMATION_FILE, {"watchers": [], "runs": []})
    return data if isinstance(data, dict) else {"watchers": [], "runs": []}


def list_watchers():
    return _automation_data().get("watchers") or []


def add_watcher(name, watcher_type, target, action_type="notify",
                action="", interval_seconds=60, alert_channel="",
                condition_regex="", condition_script="",
                dedupe_window_seconds=0, adaptive=True,
                max_interval_seconds=3600):
    watcher_type = str(watcher_type or "").strip().lower()
    if watcher_type not in ("file", "url"):
        raise ValueError("watcher 类型只能是 file 或 url")
    if not str(target or "").strip():
        raise ValueError("watcher 目标不能为空")
    watcher = {
        "id": uuid.uuid4().hex[:8],
        "name": str(name or target)[:80],
        "type": watcher_type,
        "target": str(target),
        "action_type": str(action_type or "notify"),
        "action": str(action or "检测到变化：{{target}}"),
        "interval_seconds": max(5, int(interval_seconds or 60)),
        "alert_channel": str(alert_channel or ""),
        "enabled": True,
        "created_at": time.time(),
        "last_checked": 0,
        "last_hash": "",
        "last_status": "",
        "last_error": "",
        "condition_regex": str(condition_regex or ""),
        "condition_script": str(condition_script or ""),
        "dedupe_window_seconds": float(dedupe_window_seconds or 0),
        "adaptive": bool(adaptive),
        "base_interval_seconds": max(5, int(interval_seconds or 60)),
        "max_interval_seconds": max(5, int(max_interval_seconds or 3600)),
        "current_interval_seconds": max(5, int(interval_seconds or 60)),
        "quiet_checks": 0,
        "last_trigger_hash": "",
        "last_trigger_at": 0,
    }
    with LOCK:
        data = _automation_data()
        data.setdefault("watchers", []).append(watcher)
        save_json(AUTOMATION_FILE, data)
    return dict(watcher)


def remove_watcher(watcher_id):
    with LOCK:
        data = _automation_data()
        before = len(data.get("watchers") or [])
        data["watchers"] = [w for w in data.get("watchers", [])
                            if w.get("id") != watcher_id]
        save_json(AUTOMATION_FILE, data)
        return len(data["watchers"]) != before


def _watcher_snapshot(watcher):
    if watcher.get("type") == "file":
        path = Path(str(watcher.get("target") or "")).expanduser()
        if not path.exists():
            return "missing", ""
        stat = path.stat()
        if path.is_dir():
            entries = sorted(str(p.relative_to(path)) + ":" +
                             str(p.stat().st_mtime_ns)
                             for p in path.rglob("*") if p.is_file())
            raw = "\n".join(entries).encode("utf-8")
        else:
            raw = path.read_bytes() if stat.st_size <= 20 * 1024 * 1024 \
                else ("%d:%d" % (stat.st_size, stat.st_mtime_ns)).encode()
        return "exists", hashlib.sha256(raw).hexdigest()
    url = str(watcher.get("target") or "")
    req = urllib.request.Request(url, headers={"User-Agent": "olaagent"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        body = resp.read(2 * 1024 * 1024)
        return str(resp.status), hashlib.sha256(body).hexdigest()


def check_watcher(watcher, force=False):
    now = time.time()
    if not watcher.get("enabled"):
        return None
    interval = float(watcher.get("current_interval_seconds")
                     or watcher.get("interval_seconds")
                     or watcher.get("interval") or 60)
    if not force and now - float(watcher.get("last_checked") or 0) < interval:
        return None
    record = None
    try:
        status, digest = _watcher_snapshot(watcher)
        changed = bool(watcher.get("last_hash")) and \
            (digest != watcher.get("last_hash")
             or status != watcher.get("last_status"))
        watcher["last_checked"] = now
        watcher["last_hash"] = digest
        watcher["last_status"] = status
        watcher["last_error"] = ""
        # 条件脚本/正则 + 去重：变化但不满足条件不触发
        if changed:
            text = ""
            try:
                if watcher.get("type") == "file":
                    _p = Path(str(watcher.get("target") or "")).expanduser()
                    if _p.is_file():
                        text = _p.read_text(encoding="utf-8",
                                            errors="replace")[:200000]
            except Exception:
                pass
            if not _condition_ok(watcher, text) or _deduped(watcher, digest, now):
                changed = False
        # 自适应 pacing：久无变化拉长间隔，变化后恢复基础间隔
        if watcher.get("adaptive", True):
            base = float(watcher.get("base_interval_seconds")
                         or watcher.get("interval_seconds") or 60)
            if changed:
                watcher["quiet_checks"] = 0
                watcher["current_interval_seconds"] = base
            else:
                watcher["quiet_checks"] = int(watcher.get("quiet_checks") or 0) + 1
                watcher["current_interval_seconds"] = min(
                    float(watcher.get("max_interval_seconds") or 3600),
                    base * (1.5 ** min(10, watcher["quiet_checks"])))
        if changed:
            watcher["last_trigger_hash"] = digest
            watcher["last_trigger_at"] = now
            payload = {"watcher": watcher.get("name"),
                       "target": watcher.get("target"),
                       "status": status, "changed_at": now}
            result = run_action(watcher.get("action_type", "notify"),
                                watcher.get("action", ""), payload,
                                source="watcher-" + str(watcher.get("id")),
                                alert_channel=watcher.get("alert_channel") or watcher.get("alert", ""))
            record = {"job_id": watcher.get("id"), "ts": now,
                      "ok": result["ok"], "detail": result["detail"][:500],
                      "kind": "watcher", "name": watcher.get("name", "")}
    except Exception as e:
        watcher["last_checked"] = now
        watcher["last_error"] = str(e)
        record = {"job_id": watcher.get("id"), "ts": now, "ok": False,
                  "detail": str(e), "kind": "watcher",
                  "name": watcher.get("name", "")}
        alert_failure("watcher 检查失败：%s" % watcher.get("name"), str(e),
                      watcher.get("alert_channel", ""))
    with LOCK:
        data = _automation_data()
        for item in data.get("watchers", []):
            if item.get("id") == watcher.get("id"):
                item.update(watcher)
        if record:
            data.setdefault("runs", []).append(record)
            data["runs"] = data["runs"][-500:]
        save_json(AUTOMATION_FILE, data)
    return record


def trigger_hooks(event, payload=None):
    data = load_json(HOOKS_FILE, {"hooks": []})
    records = []
    for hook in data.get("hooks", []) if isinstance(data, dict) else []:
        if hook.get("event") != event:
            continue
        action = str(hook.get("action") or "")
        if action.startswith("command:"):
            action_type, action = "command", action[len("command:"):].strip()
        elif action.startswith("message:"):
            action_type, action = "message", action[len("message:"):].strip()
        else:
            action_type = "message"
        result = run_action(action_type, action, payload,
                            source="hook-" + str(hook.get("id")),
                            alert_channel=hook.get("alert_channel") or hook.get("alert", ""))
        records.append({"id": hook.get("id"), "ok": result["ok"],
                        "detail": result["detail"]})
    return records


def handle_webhook(name, body=None, headers=None):
    body = body if isinstance(body, dict) else {"body": body}
    headers = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
    with LOCK:
        data = load_json(WEBHOOKS_FILE, {"webhooks": [], "events": []})
        hook = next((h for h in data.get("webhooks", [])
                     if h.get("name") == name), None)
        if not hook:
            return 404, {"ok": False, "error": "unknown webhook"}
        token = str(hook.get("token") or "")
        supplied = headers.get("x-ola-token") or str(body.get("token") or "")
        if token and supplied != token:
            return 403, {"ok": False, "error": "webhook token 不对"}
        event = {"name": name, "body": body, "ts": time.time()}
        data.setdefault("events", []).append(event)
        data["events"] = data["events"][-500:]
        save_json(WEBHOOKS_FILE, data)
    action_type = hook.get("action_type") or "notify"
    action = hook.get("action") or "收到 webhook {{json}}"
    result = run_action(action_type, action, body,
                        source="webhook-" + str(name),
                        alert_channel=hook.get("alert_channel") or hook.get("alert", ""))
    return (200 if result["ok"] else 500), {
        "ok": result["ok"], "webhook": name, "detail": result["detail"]}


def automation_tick(now=None):
    now = now or time.time()
    when = None  # 每 job 按自己的时区算
    records = []
    with LOCK:
        data = _cron_data()
        due_jobs = []
        for job in data.get("jobs", []):
            if not job.get("enabled"):
                continue
            try:
                if str(job.get("trigger_type") or "").lower() == "stream" \
                        or job.get("stream"):
                    record = check_stream_job(job)
                    if record:
                        records.append(record)
                    continue
                job_when = _when_in_timezone(
                    now, job.get("timezone") or job.get("tz") or "")
                due = cron_due(job, now, job_when)
            except Exception as e:
                job["last_error"] = str(e)
                alert_failure("cron 表达式有问题：%s" % job.get("text"), str(e),
                              job.get("alert_channel") or job.get("alert", ""))
                continue
            if due:
                job["last_run"] = now
                job["last_run_day"] = job_when.strftime("%Y-%m-%d")
                job["last_run_minute"] = job_when.strftime("%Y-%m-%d %H:%M")
                due_jobs.append(dict(job))
        save_json(CRON_FILE, data)
    for job in due_jobs:
        records.append(run_cron_job(job))
    for watcher in list_watchers():
        record = check_watcher(dict(watcher))
        if record:
            records.append(record)
    return records


def automation_summary():
    cron = _cron_data()
    automation = _automation_data()
    webhooks = load_json(WEBHOOKS_FILE, {"webhooks": [], "events": []})
    hooks = load_json(HOOKS_FILE, {"hooks": []})
    return {
        "cron": cron.get("jobs") or [],
        "watchers": automation.get("watchers") or [],
        "webhooks": [{k: v for k, v in h.items() if k != "token"}
                     for h in webhooks.get("webhooks", [])],
        "hooks": hooks.get("hooks") or [],
        "dead_letters": list(reversed(
            (automation.get("dead_letters") or [])[-50:])),
        "runs": list(reversed(((cron.get("runs") or [])
                                + (automation.get("runs") or []))[-50:])),
    }
