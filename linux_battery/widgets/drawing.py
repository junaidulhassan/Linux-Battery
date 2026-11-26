import math

from gi.repository import Graphene, Gsk, Pango


def point(x, y):
    return Graphene.Point().init(x, y)


def rect(x, y, width, height):
    return Graphene.Rect().init(x, y, width, height)


def color_stop(offset, color):
    stop = Gsk.ColorStop()
    stop.offset = offset
    stop.color = color
    return stop


def stroke(width, round_caps=True):
    result = Gsk.Stroke.new(width)
    if round_caps:
        result.set_line_cap(Gsk.LineCap.ROUND)
        result.set_line_join(Gsk.LineJoin.ROUND)
    return result


def arc_path(center_x, center_y, radius, start_degrees, sweep_degrees):
    builder = Gsk.PathBuilder.new()
    start = math.radians(start_degrees)
    end = math.radians(start_degrees + sweep_degrees)
    builder.move_to(center_x + radius * math.cos(start), center_y + radius * math.sin(start))
    if sweep_degrees >= 359.9:
        middle = math.radians(start_degrees + 180)
        builder.svg_arc_to(radius, radius, 0, False, True, center_x + radius * math.cos(middle), center_y + radius * math.sin(middle))
    builder.svg_arc_to(radius, radius, 0, sweep_degrees > 180 and sweep_degrees < 359.9, True,
                       center_x + radius * math.cos(end), center_y + radius * math.sin(end))
    return builder.to_path()


def rounded_rect_path(x, y, width, height, radius):
    builder = Gsk.PathBuilder.new()
    rounded = Gsk.RoundedRect()
    rounded.init_from_rect(rect(x, y, width, height), radius)
    builder.add_rounded_rect(rounded)
    return builder.to_path()


def circle_path(x, y, radius):
    builder = Gsk.PathBuilder.new()
    builder.add_circle(point(x, y), radius)
    return builder.to_path()


def text_layout(widget, text, size_points=None, weight=None, tabular=True):
    layout = widget.create_pango_layout(text)
    description = widget.get_pango_context().get_font_description().copy()
    if size_points:
        description.set_size(int(size_points * Pango.SCALE))
    if weight:
        description.set_weight(weight)
    layout.set_font_description(description)
    if tabular:
        attributes = Pango.AttrList()
        attributes.insert(Pango.attr_font_features_new("tnum"))
        layout.set_attributes(attributes)
    return layout


def draw_layout(snapshot, layout, x, y, color):
    snapshot.save()
    snapshot.translate(point(x, y))
    snapshot.append_layout(layout, color)
    snapshot.restore()
