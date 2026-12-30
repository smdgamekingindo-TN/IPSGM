"""Touch controls shared across the Android workspaces."""
from kivy.animation import Animation
from kivy.graphics import Color, RoundedRectangle
from kivy.metrics import dp
from kivy.uix.button import Button
from kivy.uix.boxlayout import BoxLayout
from kivy.utils import get_color_from_hex as rgba

BASE = "#0b1425"
PANEL = "#192a43"
BLUE = "#2359cb"
MINT = "#62e2ca"
MUTED = "#b7cbe5"


def surface(widget, color, radius=14):
    with widget.canvas.before:
        paint = Color(*rgba(color))
        shape = RoundedRectangle(pos=widget.pos, size=widget.size, radius=[dp(radius)])

    def align(*_):
        shape.pos, shape.size = widget.pos, widget.size

    widget.bind(pos=align, size=align)
    widget.paint = paint
    return widget


def tile(text, callback, color=PANEL, height=54, size=15):
    button = Button(text=text, background_normal="", background_down="",
                    background_color=(0, 0, 0, 0), bold=True,
                    size_hint_y=None, height=dp(height), font_size=f"{size}sp",
                    halign="center", valign="middle")
    button.bind(width=lambda w, v: setattr(w, "text_size", (max(1, v-dp(12)), None)))
    button.bind(texture_size=lambda w, v: setattr(w, "height", max(dp(height), v[1]+dp(14))))
    surface(button, color)
    button.bind(on_release=callback)
    button.bind(state=lambda w, state: setattr(w, "opacity", .65 if state == "down" else 1))
    return button


def strip(*controls):
    row = BoxLayout(spacing=dp(8), size_hint_y=None)
    row.bind(minimum_height=row.setter("height"))
    for control in controls:
        row.add_widget(control)
    return row


def transition(widget, enabled):
    if enabled:
        widget.opacity = .45
        Animation(opacity=1, duration=.16, t="out_quad").start(widget)


def track(panel):
    """Draw a running track along the right edge of the meet banner."""
    from kivy.graphics import Line
    with panel.canvas.before:
        Color(1, 1, 1, .22)
        lanes = [Line(width=dp(.8)) for _ in range(5)]

    def redraw(*_):
        for i, lane in enumerate(lanes):
            lane.circle = (panel.right-dp(3), panel.center_y, dp(17+6*i), 216, 324)

    panel.bind(pos=redraw, size=redraw)
