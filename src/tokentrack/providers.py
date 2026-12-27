"""額度資料來源。新增服務時：繼承 Provider、實作 fetch()，再加進 PROVIDERS。"""

from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path


@dataclass
class Limit:
    label: str
    percent: float  # 已使用 0-100
    resets_at: datetime | None = None


@dataclass
class Usage:
    plan: str = ""
    limits: list[Limit] = field(default_factory=list)


class ProviderError(Exception):
    """訊息會直接顯示在介面上。"""

    def __init__(self, message: str, retry_after: float | None = None):
        super().__init__(message)
        self.retry_after = retry_after


class NotConfigured(ProviderError):
    """尚未安裝或登入，屬於正常狀態而非故障。"""


class CredentialsExpired(ProviderError):
    """本機憑證已過期，等待官方程式更新。只在未連網就能判斷時使用，介面會密集重試。"""


class Provider:
    name = ""

    login_label = ""  # 有值時，選單會出現這個登入選項

    def fetch(self) -> Usage:
        raise NotImplementedError

    def login_command(self) -> list[str]:
        raise NotImplementedError


# ---------------------------------------------------------------- Claude


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """避免 token 隨重新導向送到其他主機。"""

    def redirect_request(self, *args, **kwargs):
        return None


class ClaudeProvider(Provider):
    """沿用 Claude Code 的登入狀態，只讀取憑證檔，不更新也不寫入。

    不自行換發 token：換發可能使 Claude Code 手上的 refresh token 失效。
    """

    name = "Claude"
    URL = "https://api.anthropic.com/api/oauth/usage"

    def __init__(self, credentials: Path | None = None):
        config_dir = os.environ.get("CLAUDE_CONFIG_DIR")
        base = Path(config_dir) if config_dir else Path.home() / ".claude"
        self.credentials = credentials or base / ".credentials.json"

    def fetch(self) -> Usage:
        try:
            oauth = json.loads(self.credentials.read_text("utf-8"))["claudeAiOauth"]
            token = oauth["accessToken"]
        except FileNotFoundError:
            raise NotConfigured("尚未登入 Claude Code") from None
        except (OSError, ValueError, KeyError, TypeError):
            raise ProviderError("無法讀取 Claude Code 登入資料") from None

        if (oauth.get("expiresAt") or float("inf")) / 1000 <= time.time():
            raise CredentialsExpired("登入已過期，使用 Claude Code 後會自動恢復")

        request = urllib.request.Request(
            self.URL,
            headers={
                "Authorization": f"Bearer {token}",
                "anthropic-beta": "oauth-2025-04-20",
                "User-Agent": "usage-monitor/1.0",
            },
        )
        try:
            with urllib.request.build_opener(_NoRedirect).open(request, timeout=20) as r:
                data = json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 401:
                raise ProviderError("登入已失效，請重新開啟 Claude Code") from None
            if e.code == 429:
                raise ProviderError("查詢過於頻繁，稍後自動重試", _seconds(e)) from None
            raise ProviderError(f"Claude 服務回應錯誤（HTTP {e.code}）") from None
        except OSError:
            raise ProviderError("無法連線到 Claude") from None
        except ValueError:
            raise ProviderError("Claude 回應格式無法辨識") from None
        return parse_claude(data, oauth.get("subscriptionType") or "")


def _seconds(error: urllib.error.HTTPError) -> float | None:
    try:
        return float(error.headers.get("Retry-After"))
    except (TypeError, ValueError):
        return None


def parse_claude(data: dict, plan: str = "") -> Usage:
    limits = []
    try:
        for item in data.get("limits") or []:
            kind = item.get("kind")
            label = {"session": "5 小時", "weekly_all": "每週"}.get(kind)
            if label is None:
                label = _scope_name(item.get("scope")) or str(kind)
                if item.get("group") == "weekly":
                    label = f"每週 {label}"
            percent = item.get("percent")  # 官方的整數值，與官方介面的捨入一致
            if percent is None:
                percent = item.get("percent_precise")
            if percent is not None:
                limits.append(Limit(label, float(percent), _iso(item.get("resets_at"))))

        if not limits:  # 舊格式
            for key, label in (("five_hour", "5 小時"), ("seven_day", "每週")):
                window = data.get(key)
                if window and window.get("utilization") is not None:
                    limits.append(
                        Limit(label, float(window["utilization"]), _iso(window.get("resets_at")))
                    )
    except (AttributeError, TypeError, ValueError):
        raise ProviderError("Claude 回應格式已變更") from None
    if not limits:
        raise ProviderError("Claude 回應中沒有額度資料")
    return Usage(plan.capitalize(), limits)


def _scope_name(scope) -> str:
    if isinstance(scope, str):
        return scope
    if isinstance(scope, dict):
        for value in (scope.get("model"), scope.get("surface"), scope):
            if isinstance(value, str):
                return value
            if isinstance(value, dict) and value.get("display_name"):
                return str(value["display_name"])
    return ""


def _iso(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


# ----------------------------------------------------------------- Codex


class CodexProvider(Provider):
    """透過 Codex CLI 的 app-server 查詢 ChatGPT 方案內的 Codex 額度。

    登入與 token 更新都由 Codex CLI 處理，本程式不會接觸憑證。
    """

    name = "GPT / Codex"
    login_label = "登入 GPT"
    TIMEOUT = 25

    @staticmethod
    def _executable() -> str:
        # winget 無法建立捷徑時，PATH 上只會有原始檔名
        exe = shutil.which("codex") or shutil.which("codex-x86_64-pc-windows-msvc")
        if not exe:
            raise NotConfigured("尚未安裝 Codex CLI")
        return exe

    def login_command(self) -> list[str]:
        return [self._executable(), "login"]

    def fetch(self) -> Usage:
        exe = self._executable()
        try:
            process = subprocess.Popen(
                [exe, "app-server"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except OSError:
            raise ProviderError("無法啟動 Codex CLI") from None
        try:
            return parse_codex(self._query(process))
        finally:
            _stop(process)

    def _query(self, process: subprocess.Popen) -> dict:
        lines: queue.Queue[str | None] = queue.Queue()

        def read():
            with process.stdout:
                for line in process.stdout:
                    lines.put(line)
            lines.put(None)

        threading.Thread(target=read, daemon=True).start()
        deadline = time.monotonic() + self.TIMEOUT

        def send(message: dict):
            try:
                process.stdin.write(json.dumps(message) + "\n")
                process.stdin.flush()
            except OSError:
                raise ProviderError("Codex CLI 意外結束") from None

        def wait_for(request_id: int) -> dict:
            while True:
                try:
                    line = lines.get(timeout=max(0.0, deadline - time.monotonic()))
                except queue.Empty:
                    raise ProviderError("Codex CLI 沒有回應") from None
                if line is None:
                    raise ProviderError("Codex CLI 意外結束")
                try:
                    message = json.loads(line)
                except ValueError:
                    continue
                if (
                    not isinstance(message, dict)
                    or message.get("id") != request_id
                    or "method" in message
                ):
                    continue
                if "error" in message:
                    raise ProviderError("無法取得額度，請按右鍵選「登入 GPT」")
                return message.get("result") or {}

        info = {"name": "usage_monitor", "title": "Usage Monitor", "version": "1.0.0"}
        send({"method": "initialize", "id": 0, "params": {"clientInfo": info}})
        wait_for(0)
        send({"method": "initialized", "params": {}})
        send({"method": "account/rateLimits/read", "id": 1, "params": {}})
        return wait_for(1)


def _stop(process: subprocess.Popen) -> None:
    """關閉 stdin 讓 app-server 自行結束，逾時才強制關閉我們啟動的行程樹。"""
    try:
        process.stdin.close()
    except OSError:
        pass
    try:
        process.wait(timeout=3)
    except subprocess.TimeoutExpired:
        kill_tree(process)


def kill_tree(process: subprocess.Popen) -> None:
    if process.poll() is not None:
        return
    if os.name == "nt":  # npm 安裝的 codex.cmd 會再啟動子行程
        subprocess.run(
            ["taskkill", "/PID", str(process.pid), "/T", "/F"],
            capture_output=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    else:
        process.kill()


def parse_codex(result: dict) -> Usage:
    limits, plan = [], ""
    try:
        main = result.get("rateLimits") or {}
        plan = main.get("planType") or ""
        buckets = result.get("rateLimitsByLimitId") or {}
        snapshots = [s for s in buckets.values() if s] or [main]
        for snapshot in snapshots:
            prefix = ""
            if len(snapshots) > 1 and snapshot.get("limitId") != main.get("limitId"):
                prefix = f"{snapshot.get('limitName') or snapshot.get('limitId') or ''} ".lstrip()
            for key in ("primary", "secondary"):
                window = snapshot.get(key)
                if not window:
                    continue
                reset = window.get("resetsAt")
                limits.append(
                    Limit(
                        prefix + _duration(window.get("windowDurationMins")),
                        float(window["usedPercent"]),
                        datetime.fromtimestamp(reset, timezone.utc) if reset else None,
                    )
                )
    except (AttributeError, KeyError, TypeError, ValueError, OSError, OverflowError):
        raise ProviderError("Codex 回應格式已變更") from None
    if not limits:
        raise ProviderError("Codex 目前沒有提供額度資料")
    return Usage(str(plan).capitalize(), limits)


def _duration(minutes: float | None) -> str:
    if not minutes:
        return "額度"
    if minutes == 10080:
        return "每週"
    if minutes >= 1440:
        return f"{minutes / 1440:g} 天"
    if minutes >= 60:
        return f"{minutes / 60:g} 小時"
    return f"{minutes:g} 分鐘"


PROVIDERS: list[type[Provider]] = [ClaudeProvider, CodexProvider]
