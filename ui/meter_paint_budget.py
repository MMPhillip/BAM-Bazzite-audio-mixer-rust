"""Pure helpers to avoid painting the same visible meter LEDs repeatedly.

Does not modify capture timing, sample data, or audio routing.
"""
def led_count(length):
    return max(8, min(64, int(max(0, length) // 7.0)))


def visible_leds(fraction, length):
    count = led_count(length)
    fraction = max(0.0, min(1.0, float(fraction)))
    return round(fraction * count)


def needs_meter_redraw(previous_fraction, next_fraction, length):
    if length <= 0:
        # First GTK allocation will draw the latest fraction.
        return False
    return visible_leds(previous_fraction, length) != visible_leds(next_fraction, length)
