"""Draggable preview of the logical desktop layout."""
import gi

gi.require_foreign('cairo')
from gi.repository import Gdk, Gtk, Pango


def overlaps(first, second):
    x, y, width, height = first
    sx, sy, sw, sh = second
    return x < sx + sw and sx < x + width and y < sy + sh and sy < y + height


def align(value, size, start, extent, radius):
    nearest = min((start, start + (extent - size) // 2, start + extent - size),
                  key=lambda edge: abs(edge - value))
    return nearest if abs(nearest - value) <= radius else value


def snap_position(rectangle, neighbors, radius):
    x, y, width, height = rectangle
    candidates = []
    for sx, sy, sw, sh in neighbors:
        ay = align(y, height, sy, sh, radius)
        if ay < sy + sh and sy < ay + height:
            candidates.extend((edge, ay) for edge in (sx - width, sx + sw)
                              if abs(edge - x) <= radius)
        ax = align(x, width, sx, sw, radius)
        if ax < sx + sw and sx < ax + width:
            candidates.extend((ax, edge) for edge in (sy - height, sy + sh)
                              if abs(edge - y) <= radius)
    valid = (point for point in candidates
             if not any(overlaps((*point, width, height), other) for other in neighbors))
    return min(valid, key=lambda point: (point[0] - x) ** 2 + (point[1] - y) ** 2, default=(x, y))


class MonitorLayout(Gtk.DrawingArea):
    def __init__(self, rectangles, move_monitor, show_error):
        super().__init__()
        self.rectangles = rectangles
        self.move_monitor = move_monitor
        self.show_error = show_error
        self.selected = None
        self.dragged = None
        self.preview = None
        self.invalid = False
        self.set_size_request(-1, 218)
        self.get_style_context().add_class('monitor-map')
        self.get_accessible().set_name('Схема расположения экранов')
        self.add_events(Gdk.EventMask.POINTER_MOTION_MASK | Gdk.EventMask.LEAVE_NOTIFY_MASK)
        self.connect('draw', self.draw_layout)
        self.connect('motion-notify-event', self.pointer_moved)
        self.connect('leave-notify-event', lambda *_: self.set_cursor(None))
        self.gesture = Gtk.GestureDrag.new(self)
        self.gesture.set_button(1)
        self.gesture.connect('drag-begin', self.drag_begin)
        self.gesture.connect('drag-update', self.drag_update)
        self.gesture.connect('drag-end', self.drag_end)
        self.gesture.connect('cancel', lambda *_: self.clear_drag())

    def viewport(self, rectangles):
        left = min(x for x, y, w, h in rectangles)
        top = min(y for x, y, w, h in rectangles)
        span_x = max(x + w for x, y, w, h in rectangles) - left
        span_y = max(y + h for x, y, w, h in rectangles) - top
        width = self.get_allocated_width()
        height = self.get_allocated_height()
        # Leave room to move a monitor to the opposite side without zooming mid-drag.
        scale = min(max(1, width - 32) / (span_x + max(r[2] for r in rectangles)),
                    max(1, height - 32) / (span_y + max(r[3] for r in rectangles)))
        return scale, (width - span_x * scale) / 2 - left * scale, (height - span_y * scale) / 2 - top * scale

    @staticmethod
    def project(rectangle, view):
        x, y, width, height = rectangle
        scale, offset_x, offset_y = view
        return x * scale + offset_x, y * scale + offset_y, width * scale, height * scale

    def draw_layout(self, _, cr):
        layout = self.rectangles()
        style = self.get_style_context()
        Gtk.render_background(style, cr, 0, 0, self.get_allocated_width(), self.get_allocated_height())
        Gtk.render_frame(style, cr, 0, 0, self.get_allocated_width(), self.get_allocated_height())
        if not layout:
            return
        view = self.drag_view if self.dragged else self.viewport(list(layout.values()))
        for name in sorted(layout, key=lambda name: name == self.selected):
            rectangle = self.preview if name == self.dragged and self.preview else layout[name]
            x, y, width, height = self.project(rectangle, view)
            style.save()
            style.add_class('monitor-tile')
            if name == self.selected:
                style.add_class('selected')
            if name == self.dragged and self.invalid:
                style.add_class('overlap')
            Gtk.render_background(style, cr, x + 1, y + 1, max(1, width - 2), max(1, height - 2))
            Gtk.render_frame(style, cr, x + 1, y + 1, max(1, width - 2), max(1, height - 2))
            if width >= 34 and height >= 24:
                label = self.create_pango_layout(name)
                label.set_width(round((width - 14) * Pango.SCALE))
                label.set_ellipsize(Pango.EllipsizeMode.END)
                label.set_alignment(Pango.Alignment.CENTER)
                Gtk.render_layout(style, cr, x + 7, y + (height - label.get_pixel_size()[1]) / 2, label)
            style.restore()

    def monitor_at(self, px, py):
        layout = self.rectangles()
        if len(layout) < 2:
            return None
        view = self.viewport(list(layout.values()))
        for name in sorted(layout, key=lambda name: name != self.selected):
            x, y, width, height = self.project(layout[name], view)
            if x <= px < x + width and y <= py < y + height:
                return name
        return None

    def set_cursor(self, name):
        if window := self.get_window():
            cursor = Gdk.Cursor.new_from_name(self.get_display(), name) if name else None
            window.set_cursor(cursor)

    def pointer_moved(self, _, event):
        self.set_cursor('grabbing' if self.dragged else 'grab' if self.monitor_at(event.x, event.y) else None)
        return False

    def drag_begin(self, _, x, y):
        self.dragged = self.monitor_at(x, y)
        if self.dragged:
            layout = self.rectangles()
            self.selected = self.dragged
            self.drag_view = self.viewport(list(layout.values()))
            self.original = layout[self.dragged]
            self.set_cursor('grabbing')
            self.queue_draw()

    def drag_update(self, _, dx, dy):
        if not self.dragged:
            return
        x, y, width, height = self.original
        scale = self.drag_view[0]
        neighbors = [rect for name, rect in self.rectangles().items() if name != self.dragged]
        position = round(x + dx / scale), round(y + dy / scale)
        position = snap_position((*position, width, height), neighbors, 16 / scale)
        self.preview = (*position, width, height)
        self.invalid = any(overlaps(self.preview, other) for other in neighbors)
        self.queue_draw()

    def drag_end(self, gesture, dx, dy):
        if self.dragged and (dx or dy):
            self.drag_update(gesture, dx, dy)
            if self.invalid:
                self.show_error('Экраны перекрываются. Перетащи экран к свободному краю.')
            else:
                self.move_monitor(self.dragged, *self.preview[:2])
        self.clear_drag()

    def clear_drag(self):
        self.dragged = self.preview = None
        self.invalid = False
        self.set_cursor(None)
        self.queue_draw()
