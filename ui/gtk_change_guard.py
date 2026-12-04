"""Guard redundant GTK property writes during passive status refresh.

GTK-independent for unit testing. Never delays or batches explicit user input.
"""
def set_text_if_changed(widget, value):
    if widget.get_text() == value:
        return False
    widget.set_text(value)
    return True


def set_tooltip_if_changed(widget, value):
    if widget.get_tooltip_text() == value:
        return False
    widget.set_tooltip_text(value)
    return True


def set_active_if_changed(widget, value):
    value = bool(value)
    if bool(widget.get_active()) == value:
        return False
    widget.set_active(value)
    return True


def set_sensitive_if_changed(widget, value):
    value = bool(value)
    if bool(widget.get_sensitive()) == value:
        return False
    widget.set_sensitive(value)
    return True


def set_value_if_changed(widget, value):
    if abs(widget.get_value() - value) < 0.0001:
        return False
    widget.set_value(value)
    return True


def set_class_if_changed(widget, css_class, enabled):
    enabled = bool(enabled)
    if bool(widget.has_css_class(css_class)) == enabled:
        return False
    if enabled:
        widget.add_css_class(css_class)
    else:
        widget.remove_css_class(css_class)
    return True
