"""置頂小視窗與系統匣介面。"""

from __future__ import annotations

import math
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from PySide6.QtCore import QDir, QLockFile, QPoint, QSettings, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMenu,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from .providers import (
    PROVIDERS,
    CredentialsExpired,
    NotConfigured,
    Provider,
    ProviderError,
    Usage,
    kill_tree,
)

POLL_SECONDS = 5 * 60
MANUAL_COOLDOWN = 15  # 手動更新的最短間隔，避免觸發伺服器限流
MAX_BACKOFF = 60 * 60
NOTICE_MS = 4000  # 暫時提示的顯示時間
LOGIN_TIMEOUT = 10 * 60
LOGIN_WAITING = "請在瀏覽器完成登入…"
WARNING, CRITICAL = 75, 90

GREEN, AMBER, RED = "#4fb286", "#e0a63a", "#e5604d"
RUN_KEY = r"HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion\Run"

STYLE = """
#panel { background: #1f2226; border: 1px solid #373c43; border-radius: 10px; }
QLabel { color: #e8eaed; font-family: "Microsoft JhengHei UI"; font-size: 12px; }
#name { font-size: 13px; font-weight: 600; }
#muted { color: #9aa1ab; font-size: 11px; }
#error { color: #e0a63a; font-size: 11px; }
"""


def level_color(percent: float) -> str:
    return RED if percent >= CRITICAL else AMBER if percent >= WARNING else GREEN


def countdown(resets_at: datetime | None) -> str:
    if resets_at is None:
        return ""
    minutes = int((resets_at - datetime.now(timezone.utc)).total_seconds() // 60)
    if minutes < 0:
        return "已重置，待更新"
    days, rest = divmod(minutes, 1440)
    hours, mins = divmod(rest, 60)
    if days:
        return f"{days} 天 {hours} 時後重置"
    if hours:
        return f"{hours} 時 {mins} 分後重置"
    return f"{mins} 分後重置"


def wait_text(seconds: float) -> str:
    seconds = max(1, math.ceil(seconds))
    return f"{seconds} 秒" if seconds < 60 else f"{math.ceil(seconds / 60)} 分鐘"


class Bar(QWidget):
    def __init__(self, percent: float):
        super().__init__()
        self.percent = percent
        self.setFixedHeight(6)

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#373c43"))
        painter.drawRoundedRect(self.rect(), 3, 3)
        ratio = min(max(self.percent, 0), 100) / 100
        if ratio > 0:
            painter.setBrush(QColor(level_color(self.percent)))
            painter.drawRoundedRect(0, 0, max(6, round(self.width() * ratio)), 6, 3, 3)


def make_label(text: str = "", name: str = "") -> QLabel:
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setObjectName(name)
    return label


class Card(QWidget):
    """單一服務的額度。查詢在背景執行緒進行，結果以 signal 傳回。"""

    finished = Signal(object)
    login_finished = Signal(object, bool)
    changed = Signal()

    def __init__(self, provider: Provider):
        super().__init__()
        self.provider = provider
        self.usage: Usage | None = None
        self.updated: datetime | None = None
        self.busy = False
        self.refresh_again = False
        self.login_process: subprocess.Popen | None = None
        self.failures = 0
        self.last_attempt = float("-inf")
        self.next_attempt = 0.0
        self.blocked_until = 0.0
        self.countdowns: list[tuple[QLabel, datetime | None]] = []

        self.plan = make_label(name="muted")
        header = QHBoxLayout()
        header.addWidget(make_label(provider.name, "name"))
        header.addStretch()
        header.addWidget(self.plan)
        self.body = QWidget()
        self.grid = QGridLayout(self.body)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setVerticalSpacing(4)
        self.body.hide()
        self.status = make_label()
        self.notice_timer = QTimer(self)
        self.notice_timer.setSingleShot(True)
        self.notice_timer.timeout.connect(self._restore_status)
        self._set_status("讀取中…")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(5)
        layout.addLayout(header)
        layout.addWidget(self.body)
        layout.addWidget(self.status)
        self.finished.connect(self._on_finished)
        self.login_finished.connect(self._on_login_finished)

    def login(self):
        """執行服務自己的登入指令。重複點選會取消前一次並重新開始。"""
        self.cancel_login()
        try:
            process = subprocess.Popen(
                self.provider.login_command(),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except (ProviderError, OSError) as e:
            text = str(e) if isinstance(e, ProviderError) else "無法啟動登入程式"
            self._set_status(text, "error")
            self.changed.emit()
            return
        self.login_process = process
        self._set_status(LOGIN_WAITING)
        self.changed.emit()
        threading.Thread(target=self._wait_login, args=(process,), daemon=True).start()

    def cancel_login(self):
        process, self.login_process = self.login_process, None
        if process:
            kill_tree(process)

    def _wait_login(self, process: subprocess.Popen):
        try:
            ok = process.wait(LOGIN_TIMEOUT) == 0
        except subprocess.TimeoutExpired:
            kill_tree(process)
            ok = False
        try:
            self.login_finished.emit(process, ok)
        except RuntimeError:
            pass  # 程式已結束

    def _on_login_finished(self, process: subprocess.Popen, ok: bool):
        if process is not self.login_process:
            return  # 已取消或被新的登入取代
        self.login_process = None
        if ok:
            self._set_status("登入完成，讀取中…")
            self._refresh_now()
        else:
            self._set_status("登入未完成，請再試一次", "error")
        self.changed.emit()

    def _refresh_now(self):
        if self.busy:  # 進行中的查詢可能早於登入，結束後再查一次
            self.refresh_again = True
            return
        self.next_attempt = self.blocked_until = 0.0
        self.refresh()

    def refresh(self, manual: bool = False):
        now = time.monotonic()
        if self.busy:
            if manual:
                self._notify("更新中…")
            return
        if now < self.blocked_until:
            if manual:
                wait = wait_text(self.blocked_until - now)
                self._notify(f"伺服器限流中，{wait}後可再更新", NOTICE_MS)
            return
        due = self.last_attempt + MANUAL_COOLDOWN if manual else self.next_attempt
        if now < due:
            if manual:
                self._notify(f"剛查詢過，{wait_text(due - now)}後可再更新", NOTICE_MS)
            return
        if manual:
            self._notify("更新中…")
        self.busy = True
        self.last_attempt = now
        threading.Thread(target=self._work, daemon=True).start()

    def _work(self):
        try:
            result = self.provider.fetch()
        except ProviderError as e:
            result = e
        except Exception as e:  # 單一服務故障不應讓卡片永遠停在讀取中
            result = ProviderError(f"未預期的錯誤（{type(e).__name__}）")
        try:
            self.finished.emit(result)
        except RuntimeError:
            pass  # 程式已結束

    def _on_finished(self, result: Usage | ProviderError):
        self.busy = False
        now = time.monotonic()
        delay = POLL_SECONDS
        if isinstance(result, Usage):
            self.failures = 0
            self.usage = result
            self.updated = datetime.now()
            self._show_usage(result)
            self._set_status(f"更新於 {self.updated:%H:%M:%S}")
        elif isinstance(result, NotConfigured):
            self.failures = 0
            self.usage = self.updated = None
            self.plan.clear()
            self.body.hide()
            self._set_status(str(result), "muted")
        else:
            if isinstance(result, CredentialsExpired):
                self.failures = 0
                delay = 0  # 只讀本機檔案，下次計時就重試，憑證更新後立即恢復
            else:
                self.failures += 1
                delay = min(POLL_SECONDS * 2 ** (self.failures - 1), MAX_BACKOFF)
            if result.retry_after:
                delay = max(delay, result.retry_after)
                self.blocked_until = now + result.retry_after
            text = str(result)
            if self.updated:
                text += f"\n以上為 {self.updated:%H:%M} 的資料"
            self._set_status(text, "error")
        if self.login_process:
            self._set_status(LOGIN_WAITING)
        self.next_attempt = now + delay
        if self.refresh_again:
            self.refresh_again = False
            self._refresh_now()
        self.changed.emit()

    def _set_status(self, text: str, name: str = "muted"):
        self.notice_timer.stop()
        self.current_status = (text, name)
        self._display(text, name)

    def _notify(self, text: str, duration: int = 0):
        """暫時蓋過狀態文字；沒有給時間時，維持到下次狀態更新。"""
        self.notice_timer.stop()
        self._display(text, "muted")
        if duration:
            self.notice_timer.start(duration)
        self.changed.emit()

    def _restore_status(self):
        self._display(*self.current_status)
        self.changed.emit()

    def _display(self, text: str, name: str):
        self.status.setObjectName(name)
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)
        self.status.setText(text)
        self.status.setVisible(bool(text))

    def _show_usage(self, usage: Usage):
        self.plan.setText(usage.plan)
        self.countdowns.clear()
        while self.grid.count():
            widget = self.grid.takeAt(0).widget()
            widget.hide()
            widget.deleteLater()
        for i, limit in enumerate(usage.limits):
            row = i * 2
            reset = make_label(name="muted")
            percent = make_label(f"{limit.percent:.0f}%")
            percent.setStyleSheet(f"color: {level_color(limit.percent)}; font-weight: 600;")
            self.grid.addWidget(make_label(limit.label), row, 0)
            self.grid.addWidget(reset, row, 1, Qt.AlignmentFlag.AlignRight)
            self.grid.addWidget(percent, row, 2, Qt.AlignmentFlag.AlignRight)
            self.grid.addWidget(Bar(limit.percent), row + 1, 0, 1, 3)
            self.countdowns.append((reset, limit.resets_at))
        self.grid.setColumnStretch(1, 1)
        self.grid.setColumnMinimumWidth(2, 36)
        self.tick()
        self.body.show()

    def tick(self):
        for label, resets_at in self.countdowns:
            label.setText(countdown(resets_at))


class Widget(QWidget):
    def __init__(self, settings: QSettings, providers: list[Provider]):
        super().__init__()
        self.settings = settings
        self.drag_offset: QPoint | None = None
        self.on_top = settings.value("on_top", True, type=bool)
        self.setWindowTitle("TokenTrack")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self._apply_flags()
        self.setStyleSheet(STYLE)
        self.setFixedWidth(270)

        panel = QFrame()
        panel.setObjectName("panel")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(panel)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(14)
        self.cards = [Card(p) for p in providers]
        for card in self.cards:
            layout.addWidget(card)
            card.changed.connect(self._on_changed)

        self.tray = QSystemTrayIcon(self)
        self.menu = self._build_menu()
        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(
            lambda reason: self.toggle()
            if reason == QSystemTrayIcon.ActivationReason.Trigger
            else None
        )
        self._update_tray()
        self.tray.show()

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(15_000)
        self._restore_position()
        self.refresh()

    def _apply_flags(self):
        flags = Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
        if self.on_top:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        self.setWindowFlags(flags)

    def _build_menu(self) -> QMenu:
        menu = QMenu()
        menu.addAction("顯示／隱藏", self.toggle)
        menu.addAction("立即更新", lambda: self.refresh(manual=True))
        for card in self.cards:
            if card.provider.login_label:
                menu.addAction(card.provider.login_label, card.login)
        menu.addSeparator()
        top = menu.addAction("永遠置頂")
        top.setCheckable(True)
        top.setChecked(self.on_top)
        top.toggled.connect(self._set_on_top)
        if sys.platform == "win32":
            auto = menu.addAction("開機自動啟動")
            auto.setCheckable(True)
            auto.setChecked(_run_key().contains("TokenTrack"))
            auto.toggled.connect(set_autostart)
        menu.addSeparator()
        menu.addAction("結束", QApplication.quit)
        return menu

    def _set_on_top(self, enabled: bool):
        self.on_top = enabled
        self.settings.setValue("on_top", enabled)
        visible = self.isVisible()
        self._apply_flags()
        self.setVisible(visible)

    def toggle(self):
        self.setVisible(not self.isVisible())
        if self.isVisible():
            self.raise_()

    def refresh(self, manual: bool = False):
        for card in self.cards:
            card.refresh(manual)

    def _tick(self):
        for card in self.cards:
            card.tick()
            card.refresh()

    def _on_changed(self):
        self._update_tray()
        QTimer.singleShot(0, self._fit)

    def _fit(self):
        self.layout().activate()
        self.resize(self.width(), self.sizeHint().height())

    def _update_tray(self):
        lines, peak = ["TokenTrack"], None
        for card in self.cards:
            if card.usage:
                parts = [f"{x.label} {x.percent:.0f}%" for x in card.usage.limits]
                lines.append(f"{card.provider.name}：{'、'.join(parts)}")
                peak = max([peak or 0, *(x.percent for x in card.usage.limits)])
        self.tray.setToolTip("\n".join(lines)[:127])  # Windows 提示長度上限
        pixmap = QPixmap(32, 32)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#9aa1ab" if peak is None else level_color(peak)))
        painter.drawEllipse(3, 3, 26, 26)
        painter.end()
        self.tray.setIcon(QIcon(pixmap))

    def _restore_position(self):
        self.adjustSize()
        saved = self.settings.value("position")
        if isinstance(saved, QPoint) and QApplication.screenAt(saved + QPoint(20, 20)):
            self.move(saved)
        else:
            area = QApplication.primaryScreen().availableGeometry()
            self.move(area.right() - self.width() - 20, area.top() + 20)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.drag_offset = event.globalPosition().toPoint() - self.pos()

    def mouseMoveEvent(self, event):
        if self.drag_offset is not None:
            self.move(event.globalPosition().toPoint() - self.drag_offset)

    def mouseReleaseEvent(self, _event):
        if self.drag_offset is not None:
            self.drag_offset = None
            self.settings.setValue("position", self.pos())

    def contextMenuEvent(self, event):
        self.menu.popup(event.globalPos())

    # 不要在 closeEvent 呼叫 ignore()：Qt6 的 quit() 會因此被取消。
    # Alt+F4 預設就只是隱藏視窗（見 main 的 setQuitOnLastWindowClosed）。


def _run_key() -> QSettings:
    return QSettings(RUN_KEY, QSettings.Format.NativeFormat)


def set_autostart(enabled: bool):
    key = _run_key()
    if enabled:
        python = Path(sys.executable).with_name("pythonw.exe")
        script = Path(__file__).resolve().parent.parent / "main.pyw"
        key.setValue("TokenTrack", f'"{python}" "{script}"')
    else:
        key.remove("TokenTrack")


def main() -> int:
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    lock = QLockFile(QDir.temp().filePath("tokentrack.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(100):
        return 0  # 已在執行
    widget = Widget(QSettings("TokenTrack", "TokenTrack"), [p() for p in PROVIDERS])
    for card in widget.cards:
        app.aboutToQuit.connect(card.cancel_login)
    widget.show()
    return app.exec()
