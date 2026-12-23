
import sys
import math
import time
import random
import ctypes
from ctypes import wintypes
from pathlib import Path

from PySide6.QtCore import (
    Qt,
    QPointF,
    QRectF,
    QTimer,
    QAbstractNativeEventFilter
)
from PySide6.QtGui import (
    QImage,
    QPainter,
    QPen,
    QColor,
    QPolygonF
)
from PySide6.QtWidgets import QApplication, QWidget


# ================= CONFIG =================

BACKGROUND = QColor("#000000")
ARROW_COLOR = QColor(255, 255, 255, 255)

IMAGE_HEIGHT = 320

ARROW_WIDTH_RATIO = 0.006
CLICK_GUARD_SECONDS = 0.5

PROJECT_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = PROJECT_DIR / "my_screens"

# Global hotkeys
MOD_NOREPEAT = 0x4000

HOTKEY_ESCAPE = 1
HOTKEY_SPACE = 2
HOTKEY_DELETE = 3

VK_ESCAPE = 0x1B
VK_SPACE = 0x20
VK_DELETE = 0x2E


# ================= GLOBAL HOTKEY FILTER =================

class GlobalHotkeyFilter(QAbstractNativeEventFilter):

    def __init__(self, window):
        super().__init__()
        self.window = window

    def nativeEventFilter(self, event_type, message):

        if sys.platform != "win32":
            return False, 0

        try:
            msg = ctypes.cast(
                int(message),
                ctypes.POINTER(wintypes.MSG)
            ).contents

            if msg.message == 0x0312:  # WM_HOTKEY

                self.window.handle_hotkey(msg.wParam)

                return True, 0

        except Exception as e:
            print("Hotkey error:", e)

        return False, 0


# ================= APPLICATION =================

class ScreenshotAnnotator(QWidget):

    def __init__(self):
        super().__init__()

        self.setWindowTitle("Screenshot Annotator")

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint |
            Qt.WindowType.Window |
            Qt.WindowType.WindowStaysOnTopHint
        )

        self.setStyleSheet("background-color: #000000;")

        self.setFocusPolicy(
            Qt.FocusPolicy.StrongFocus
        )

        self.source_image = QImage()
        self.arrows = []

        self.current_number = None
        self.current_output_file = None

        self.drawing_start = None
        self.drawing_current = None

        self.last_remove_time = 0

        self.hotkeys_registered = False

        self.setMouseTracking(True)

        # Global hotkey filter
        self.hotkey_filter = GlobalHotkeyFilter(self)

        QApplication.instance().installNativeEventFilter(
            self.hotkey_filter
        )

        # Clipboard monitoring
        self.clipboard = QApplication.clipboard()

        self.clipboard.dataChanged.connect(
            self.on_clipboard_changed
        )

        # Start hidden
        self.hide()

    # ================= GLOBAL HOTKEYS =================

    def register_hotkeys(self):

        if self.hotkeys_registered:
            return

        if sys.platform != "win32":
            return

        hotkeys = [
            (HOTKEY_ESCAPE, VK_ESCAPE),
            (HOTKEY_SPACE, VK_SPACE),
            (HOTKEY_DELETE, VK_DELETE)
        ]

        for hotkey_id, virtual_key in hotkeys:

            result = ctypes.windll.user32.RegisterHotKey(
                None,
                hotkey_id,
                MOD_NOREPEAT,
                virtual_key
            )

            if not result:

                error = ctypes.get_last_error()

                print(
                    f"Failed to register hotkey {hotkey_id}. "
                    f"Windows error: {error}"
                )

        self.hotkeys_registered = True

    def unregister_hotkeys(self):

        if not self.hotkeys_registered:
            return

        if sys.platform == "win32":

            for hotkey_id in (
                HOTKEY_ESCAPE,
                HOTKEY_SPACE,
                HOTKEY_DELETE
            ):

                ctypes.windll.user32.UnregisterHotKey(
                    None,
                    hotkey_id
                )

        self.hotkeys_registered = False

    def handle_hotkey(self, hotkey_id):

        if hotkey_id == HOTKEY_ESCAPE:

            self.hide()

        elif hotkey_id == HOTKEY_SPACE:

            self.save_image()

        elif hotkey_id == HOTKEY_DELETE:

            self.remove_last_arrow()

    def showEvent(self, event):

        super().showEvent(event)

        self.register_hotkeys()

    def hideEvent(self, event):

        self.unregister_hotkeys()

        super().hideEvent(event)

    # ================= CLIPBOARD =================

    def on_clipboard_changed(self):

        QTimer.singleShot(
            100,
            self.load_clipboard_image
        )

    def get_next_number(self):

        OUTPUT_DIR.mkdir(
            parents=True,
            exist_ok=True
        )

        while True:

            number = random.randint(1, 9999999)

            file_path = OUTPUT_DIR / f"{number}.png"

            if not file_path.exists():
                return number

    def load_clipboard_image(self):

        mime = self.clipboard.mimeData()

        if not mime.hasImage():
            return

        image = self.clipboard.image()

        if image.isNull():
            return

        self.source_image = image.convertToFormat(
            QImage.Format.Format_ARGB32
        ).copy()

        self.arrows.clear()

        self.drawing_start = None
        self.drawing_current = None

        # New unique random number for every image
        self.current_number = self.get_next_number()

        self.current_output_file = (
            OUTPUT_DIR / f"{self.current_number}.png"
        )

        if not self.isVisible():
            self.showFullScreen()

        self.raise_()
        self.activateWindow()

        self.update()

    # ================= IMAGE =================

    def image_rect(self):

        if self.source_image.isNull():
            return None

        iw = self.source_image.width()
        ih = self.source_image.height()

        scale = IMAGE_HEIGHT / ih

        w = iw * scale
        h = IMAGE_HEIGHT

        if w > self.width():
            scale = self.width() / iw
            w = self.width()
            h = ih * scale

        x = (self.width() - w) / 2
        y = (self.height() - h) / 2

        return QRectF(x, y, w, h)

    def window_to_image(self, point):

        rect = self.image_rect()

        if rect is None:
            return None

        if not rect.contains(QPointF(point)):
            return None

        sx = self.source_image.width() / rect.width()
        sy = self.source_image.height() / rect.height()

        x = (point.x() - rect.x()) * sx
        y = (point.y() - rect.y()) * sy

        return QPointF(x, y)

    # ================= ARROWS =================

    @staticmethod
    def draw_arrow(painter, start, end, color, width):

        dx = end.x() - start.x()
        dy = end.y() - start.y()

        length = math.hypot(dx, dy)

        if length < 2:
            return

        angle = math.atan2(dy, dx)

        head_length = max(
            16,
            min(40, length * 0.22)
        )

        spread = math.radians(28)

        p1 = QPointF(
            end.x() - head_length * math.cos(angle - spread),
            end.y() - head_length * math.sin(angle - spread)
        )

        p2 = QPointF(
            end.x() - head_length * math.cos(angle + spread),
            end.y() - head_length * math.sin(angle + spread)
        )

        pen = QPen(
            color,
            width,
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.RoundCap,
            Qt.PenJoinStyle.RoundJoin
        )

        painter.setPen(pen)
        painter.setBrush(color)

        painter.drawLine(start, end)

        painter.drawPolygon(
            QPolygonF([end, p1, p2])
        )

    # ================= DISPLAY =================

    def paintEvent(self, event):

        painter = QPainter(self)

        painter.fillRect(
            self.rect(),
            BACKGROUND
        )

        if self.source_image.isNull():
            painter.end()
            return

        painter.setRenderHint(
            QPainter.RenderHint.Antialiasing
        )

        painter.setRenderHint(
            QPainter.RenderHint.SmoothPixmapTransform
        )

        rect = self.image_rect()

        scaled_image = self.source_image.scaled(
            rect.size().toSize(),
            Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.SmoothTransformation
        )

        painter.drawImage(
            rect.topLeft(),
            scaled_image
        )

        sx = rect.width() / self.source_image.width()
        sy = rect.height() / self.source_image.height()

        for start, end in self.arrows:

            p1 = QPointF(
                rect.x() + start.x() * sx,
                rect.y() + start.y() * sy
            )

            p2 = QPointF(
                rect.x() + end.x() * sx,
                rect.y() + end.y() * sy
            )

            self.draw_arrow(
                painter,
                p1,
                p2,
                ARROW_COLOR,
                4
            )

        if (
            self.drawing_start is not None
            and self.drawing_current is not None
        ):

            self.draw_arrow(
                painter,
                self.drawing_start,
                self.drawing_current,
                ARROW_COLOR,
                4
            )

        painter.end()

    # ================= MOUSE =================

    def mousePressEvent(self, event):

        if self.source_image.isNull():
            return

        # RIGHT: start arrow
        if event.button() == Qt.MouseButton.RightButton:

            point = event.position().toPoint()

            if self.window_to_image(point) is None:
                return

            self.drawing_start = QPointF(point)
            self.drawing_current = QPointF(point)

            self.update()

        # LEFT: remove last arrow
        elif event.button() == Qt.MouseButton.LeftButton:

            now = time.monotonic()

            if now - self.last_remove_time < CLICK_GUARD_SECONDS:
                return

            self.last_remove_time = now

            self.remove_last_arrow()

    def mouseMoveEvent(self, event):

        if self.drawing_start is not None:

            self.drawing_current = (
                event.position().toPoint()
            )

            self.update()

    def mouseReleaseEvent(self, event):

        if event.button() != Qt.MouseButton.RightButton:
            return

        if self.drawing_start is None:
            return

        start = self.window_to_image(
            self.drawing_start.toPoint()
        )

        end = self.window_to_image(
            event.position().toPoint()
        )

        if start is not None and end is not None:

            distance = math.hypot(
                end.x() - start.x(),
                end.y() - start.y()
            )

            if distance >= 5:

                self.arrows.append(
                    (start, end)
                )

                self.save_composite()

        self.drawing_start = None
        self.drawing_current = None

        self.update()

    # ================= REMOVE ARROW =================

    def remove_last_arrow(self):

        if not self.arrows:
            return

        self.arrows.pop()

        self.save_composite()
        self.update()

    # ================= SAVE =================

    def save_composite(self):

        if self.current_output_file is None:
            return

        if self.source_image.isNull():
            return

        if not self.arrows:

            if self.current_output_file.exists():
                self.current_output_file.unlink()

            return

        self.save_image()

    def save_image(self):

        if self.current_output_file is None:
            return

        if self.source_image.isNull():
            return

        result = self.source_image.copy()

        painter = QPainter(result)

        painter.setRenderHint(
            QPainter.RenderHint.Antialiasing
        )

        width = max(
            4,
            round(
                min(
                    result.width(),
                    result.height()
                ) * ARROW_WIDTH_RATIO
            )
        )

        for start, end in self.arrows:

            self.draw_arrow(
                painter,
                start,
                end,
                ARROW_COLOR,
                width
            )

        painter.end()

        OUTPUT_DIR.mkdir(
            parents=True,
            exist_ok=True
        )

        result.save(
            str(self.current_output_file),
            "PNG"
        )


# ================= MAIN =================

def main():

    app = QApplication(sys.argv)

    app.setApplicationName(
        "Screenshot Annotator"
    )

    window = ScreenshotAnnotator()

    sys.exit(app.exec())


if __name__ == "__main__":

    main()
