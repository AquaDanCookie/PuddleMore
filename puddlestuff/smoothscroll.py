"""Smooth mouse-wheel scrolling for every scrollable widget in the app.

One application-wide event filter catches wheel events aimed at a scroll
area's viewport (tables, trees, lists, combo box popups, text boxes and
scroll areas alike) and glides the scroll bar to the position a normal wheel
step would reach, one step per frame the compositor draws.
"""
import math

from PyQt6.QtCore import QElapsedTimer, QEvent, QObject, Qt, QTimer
from PyQt6.QtWidgets import QAbstractItemView, QAbstractScrollArea, QApplication, QScrollBar

# Critically damped spring, higher is snappier. At 28 a glide is 95% done in 0.15 s.
STIFFNESS = 28.0
# Share of the fastest overshoot-free starting speed, so the first frame visibly moves.
KICK = 0.5
# After a stalled event loop, advance by at most this many seconds instead of teleporting.
MAX_FRAME = 0.05
_GLIDE = 'puddlemore_glide'

_filter = None


def _config():
    from .puddleobjects import PuddleConfig
    return PuddleConfig()


def load_enabled():
    try:
        value = _config().get('appearance', 'smooth_scroll', True)
    except Exception:
        return True
    return str(value).lower() not in ('false', '0', 'no', 'off')


def save_enabled(enabled):
    try:
        _config().set('appearance', 'smooth_scroll', bool(enabled))
    except Exception:
        pass


def _scroll_area(obj):
    """The scroll area obj belongs to, when obj is its viewport or scroll bar."""
    if isinstance(obj, QScrollBar):
        parent = obj.parentWidget()
        # A scroll area's bars sit inside a private container widget.
        while parent is not None and not isinstance(parent, QAbstractScrollArea):
            parent = parent.parentWidget()
        return parent
    parent = obj.parentWidget() if obj.isWidgetType() else None
    if isinstance(parent, QAbstractScrollArea) and parent.viewport() is obj:
        return parent
    return None


class _Glide(QObject):
    """Moves one scroll bar toward its target.

    A scroll area with a setGliding(bool) method is told when this starts and
    stops, so it can draw more cheaply in between.
    """

    def __init__(self, area, bar):
        super().__init__(bar)
        self.setObjectName(_GLIDE)
        self.area = area
        self.bar = bar
        self.running = False
        self.window = None
        self.position = self.target = self.velocity = 0.0
        self.written = bar.value()
        self.clock = QElapsedTimer()
        # Used only when the window can't report its frames, and to wait out
        # a frame in which nothing moved.
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        # The default coarse timer drifts by 5%, which shows as judder.
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self._tick)
        bar.sliderPressed.connect(self.stop)

    def scroll(self, pixels):
        """Adds pixels to the glide. False when the bar can't move that way."""
        running = self.running and self.bar.value() == self.written
        if not running:
            self.position = self.target = float(self.bar.value())
            self.velocity = 0.0
        elif (self.target - self.position) * pixels < 0:
            # Reversed: turn around where the view is, not at the old target.
            self.target = self.position
            self.velocity = 0.0
        target = max(self.bar.minimum(), min(self.bar.maximum(), self.target + pixels))
        if not running and round(target) == self.bar.value():
            return False
        self.target = float(target)
        kick = KICK * STIFFNESS * (self.target - self.position)
        if abs(kick) > abs(self.velocity):
            self.velocity = kick
        if not running:
            self._start()
        return True

    def stop(self):
        if self.running:
            self.running = False
            self.timer.stop()
            if self.window is not None:
                self.window.removeEventFilter(self)
                self.window = None
            self._notify(False)

    def _start(self):
        self.running = True
        self.written = self.bar.value()
        # Step when the compositor asks for a frame: a free-running timer beats
        # against the refresh rate, so some frames get two steps and some none.
        self.window = self.area.window().windowHandle()
        if self.window is not None:
            self.window.installEventFilter(self)
        self.clock.start()
        self._notify(True)
        self._schedule(moved=True)

    def _schedule(self, moved):
        if self.window is not None and moved:
            self.window.requestUpdate()
        else:
            # Nothing was drawn, so no frame is coming: wait a frame instead.
            screen = self.area.screen()
            rate = max(screen.refreshRate() if screen else 60.0, 30.0)
            self.timer.start(max(2, int(1000 / rate)))

    def _tick(self):
        if self.window is not None:
            self.window.requestUpdate()
        else:
            self._frame()

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.UpdateRequest and self.running:
            self._frame()
        return False

    def _frame(self):
        if self.bar.value() != self.written:
            # The keyboard, scrollTo() or a reloaded list moved the bar.
            self.stop()
            return
        seconds = min(self.clock.nsecsElapsed() / 1e9, MAX_FRAME)
        self.clock.restart()
        offset = self.position - self.target
        drift = self.velocity + STIFFNESS * offset
        decay = math.exp(-STIFFNESS * seconds)
        offset = (offset + drift * seconds) * decay
        self.velocity = (self.velocity - STIFFNESS * drift * seconds) * decay
        # Snap the last pixel instead of letting it creep in late.
        done = abs(offset) < 1.0
        self.position = self.target if done else self.target + offset
        before = self.bar.value()
        self.bar.setValue(round(self.position))
        self.written = self.bar.value()
        if done:
            self.stop()
        else:
            self._schedule(moved=self.written != before)

    def _notify(self, gliding):
        hook = getattr(self.area, 'setGliding', None)
        if hook is not None:
            hook(gliding)


def _step(bar, delta):
    """Pixels a native wheel step of delta (1/8 degree units) moves bar."""
    lines = QApplication.wheelScrollLines()
    pixels = bar.singleStep() * lines * delta / 120.0
    # Qt caps a single wheel step at one page.
    page = bar.pageStep()
    if page and abs(pixels) > page:
        pixels = page if pixels > 0 else -page
    return pixels


class SmoothScroller(QObject):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.enabled = True

    def eventFilter(self, obj, event):
        if not self.enabled:
            return False
        kind = event.type()
        if kind == QEvent.Type.Polish and isinstance(obj, QAbstractItemView):
            # Item-by-item scroll bars would jump a whole row per frame.
            # Switching later scrolls the view, so do it before it shows.
            obj.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
            obj.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
            return False
        if kind != QEvent.Type.Wheel:
            return False
        # Touchpads and high-resolution wheels already scroll pixel by pixel.
        if event.phase() != Qt.ScrollPhase.NoScrollPhase or not event.pixelDelta().isNull():
            return False
        # Ctrl+wheel zooms and Shift+wheel pages in Qt; leave those alone.
        if event.modifiers() & (Qt.KeyboardModifier.ControlModifier |
                                Qt.KeyboardModifier.ShiftModifier):
            return False
        area = _scroll_area(obj)
        if area is None or not area.isEnabled():
            return False

        angle = event.angleDelta()
        sideways = abs(angle.x()) > abs(angle.y())
        delta = angle.x() if sideways else angle.y()
        vbar, hbar = area.verticalScrollBar(), area.horizontalScrollBar()
        if isinstance(obj, QScrollBar):
            bar = obj
        elif not sideways and vbar.maximum() > vbar.minimum():
            bar = vbar
        elif hbar.maximum() > hbar.minimum():
            # A vertical wheel moves a table that only scrolls sideways.
            bar = hbar
        else:
            return False
        if not delta:
            return False

        glide = bar.findChild(_Glide, _GLIDE) or _Glide(area, bar)
        # At the end already: let a parent scroll area have the wheel.
        if not glide.scroll(-_step(bar, delta)):
            return False
        event.accept()
        return True


def install(app=None):
    global _filter
    app = app or QApplication.instance()
    if app is None:
        return None
    if _filter is None:
        _filter = SmoothScroller(app)
        app.installEventFilter(_filter)
    _filter.enabled = load_enabled()
    return _filter


def set_enabled(enabled):
    save_enabled(enabled)
    if _filter is not None:
        _filter.enabled = bool(enabled)
