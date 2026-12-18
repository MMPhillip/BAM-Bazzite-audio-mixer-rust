#!/usr/bin/env python3
"""BAM Mixer UI 0.9.39 — latest-wins gains and immediate transfer presentation.

Original GTK4 frontend: channel controls use only the local BAM Control API.
Passive meters read verified Pulse monitor sources in RAM; no audio routing writes.

BAM is independent software, not affiliated with Elgato/Corsair.
Responsive layout follows familiar mixing-console conventions; assets are original.
"""
import argparse
import visual
import layout
from pathlib import Path
import os
from concurrent.futures import ThreadPoolExecutor
import sys
import time

import bam_transport as transport
import bam_meters
import bam_output_devices
import bam_microphone_meter
import ui_preferences
import app_picker_model
import app_events
from meter_paint_budget import led_count, needs_meter_redraw
from gtk_change_guard import (
    set_text_if_changed, set_tooltip_if_changed, set_active_if_changed,
    set_sensitive_if_changed, set_value_if_changed, set_class_if_changed,
)
from viewmodel import ordered_channels, new_applications, linked_value, link_anchor
from drag_model import drag_payload, parse_payload, reorder, reconcile_order, LiveCardDrag
from interaction_state import FaderConvergence, project_associations

# Preview gets an independent GTK application identity, so it cannot reactivate
# the already-running BAM window. Audio still uses the EXISTING working API.
APP_ID = ('io.github.bam.AudioMixer.preview0937'
          if os.environ.get('BAM_UI_PREVIEW') == '1' else 'io.github.bam.AudioMixer.v0938')
VERSION = '0.9.39'

# The Control API 0.5.0 safety extension is required for staged channel creation.
CSS = r'''
/* BAM GNOME finish — GTK4/Adwaita-inspired dark surfaces.
 * Existing audio engine/Monitor/Stream/faders stay untouched; new mic input reader is independent.
 * Existing GNOME fonts and symbolic icons are inherited from GTK.
 */
window.bam-window { background: #1c1c1e; color: #f1f1f3; }
.bam-top { background: #242426; border-bottom: 1px solid #37373a; padding: 3px 14px; }
.bam-mark { background: #345a85; border: 1px solid #5079a7; border-radius: 8px; color: #ffffff; font-weight: 800; font-size: 17px; }
.bam-title { color: #f7f7f8; font-weight: 750; font-size: 15px; letter-spacing: .2px; }
.bam-version { color: #a4a4aa; font-size: 10px; }
.bam-online { color: #68d6a0; font-size: 12px; font-weight: 600; }
.bam-offline { color: #f49b94; font-size: 12px; font-weight: 600; }
.bam-stage { background: #1c1c1e; padding: 2px 14px 1px; }
.bam-section-title { color: #d6d6dc; font-weight: 700; font-size: 12px; letter-spacing: .65px; }
.bam-subtle { color: #a2a2a8; font-size: 11px; }
.bam-empty-slot { background: #252527; border: 1px solid #3b3b40; border-radius: 10px; }
.bam-page { min-width: 64px; color: #bbb; font-size: 11px; font-weight: 700; }
.bam-channel { background: #303034; border: 1px solid #45454a; border-radius: 12px; padding: 12px 11px; }
.bam-channel:hover { background: #35353a; border-color: #63636c; }
.bam-channel.bam-drop-ready { border-color: #81b6fc; background: #39424d; }
.bam-channel.bam-drag-moving { opacity: .78; border-color: #91baff; }
.bam-app-shelf { background: #252529; border: 1px solid #3c3c42; border-radius: 9px; padding: 6px; }
.bam-app-chip { background: #393b41; border: 1px solid #555964; border-radius: 7px; padding: 3px 6px; }
.bam-app-chip:hover { border-color: #91baf5; }

.bam-channel:focus-within { border-color: #7ab0f3; }
.bam-channel-staged { opacity: .68; }
.bam-channel-header { padding-bottom: 5px; }
.bam-app-icon { background: #505059; color: #ffffff; border-radius: 8px; font-size: 16px; font-weight: 800; }
.bam-icon-music { background: #a9498e; }
.bam-icon-browser { background: #7364c4; }
.bam-icon-voice { background: #5574bd; }
.bam-icon-system { background: #367fac; }
.bam-app-label { color: #f5f5f7; font-size: 12px; font-weight: 700; }
.bam-app-id { color: #b0b0b7; font-size: 10px; }
/* Channel identity belongs to the user. The application is a compact icon
   directly beneath the channel name, never the card title or large badge. */
.bam-channel-apps { min-height: 16px; }
.bam-channel-app-icon { background: #41434a; border: 1px solid #53555e; border-radius: 5px; padding: 0px; }
.bam-channel-app-icon:hover { background: #4b5160; border-color: #7894b8; }
.bam-channel-app-icon image { min-width: 14px; min-height: 14px; }

.bam-meter-track { background: #19191b; border-radius: 3px; min-height: 7px; border: 1px solid #424247; }
levelbar.bam-channel-level trough { min-width: 91px; min-height: 9px; background: #171719; border: 1px solid #49494c; border-radius: 3px; }
levelbar.bam-channel-level block.filled { background: #59c98d; border-radius: 2px; }
.bam-channel-level-db { font-size: 9px; color: #a9dabc; min-width: 40px; }
.bam-meter-caption { font-size: 9px; color: #adadb3; }
.bam-status { color: #acacb2; font-size: 10px; }
.bam-status-good { color: #69d6a1; }
.bam-status-warn { color: #f1c778; }
.bam-status-error { color: #f5a39b; }
.bam-fader-legend { color: #d0d0d6; font-size: 10px; font-weight: 700; }
.bam-number { color: #f0f0f2; font-size: 12px; font-weight: 700; }
scale.bam-fader trough { background: #1b1b1e; border-radius: 4px; min-width: 4px; border: 1px solid #55555d; }
scale.bam-fader highlight { background: #70aaf4; border-radius: 4px; }
scale.bam-fader slider { background: #e9edf5; border: 1px solid #ffffff; border-radius: 4px; }
scale.bam-fader:hover slider { background: #ffffff; border-color: #91c3ff; }
scale.bam-fader:disabled slider { background: #777981; border-color: #888991; }
scale.bam-fader:focus-visible slider { border-color: #8dbcf8; }
.bam-icon-button { background: transparent; border: 1px solid transparent; border-radius: 8px; padding: 5px 3px; color: #d1d1d7; }
.bam-icon-button:hover { background: #47474d; border-color: #5b5b64; color: #ffffff; }
.bam-icon-button:focus-visible { outline: 2px solid #81b6fc; outline-offset: -2px; }
.bam-icon-button:checked { background: #315578; border-color: #5489bb; color: #c3e1ff; }
.bam-icon-button:checked:hover { background: #3b628b; }
.bam-icon-button:disabled { color: #7d7d83; }
.bam-stream-off { background: #523035; color: #ffd1d1; }
.bam-small-button { background: #414147; color: #f1f1f4; border: 1px solid #606069; border-radius: 8px; padding: 6px 11px; font-size: 12px; }
.bam-small-button:hover { background: #505059; border-color: #7a7a83; }
.bam-small-button:focus-visible { outline: 2px solid #81b6fc; outline-offset: -2px; }
.bam-filter { background: #36363b; color: #d0d0d6; border: 1px solid #54545c; border-radius: 7px; font-size: 10px; font-weight: 700; padding: 1px 7px; }
.bam-filter:hover { background: #47474c; }
.bam-filter:checked { background: #315578; border-color: #5489bb; color: #d0e9ff; }
.bam-filter:focus-visible { outline: 2px solid #81b6fc; outline-offset: -2px; }
.bam-add-card { background: #252529; border: 1px dashed #686875; border-radius: 12px; color: #e2e2e7; font-weight: 600; font-size: 13px; padding: 10px; }
.bam-add-title { color: #e6e6ea; font-size: 13px; font-weight: 700; }
.bam-add-hint { color: #b3b3bc; font-size: 11px; }
.bam-add-plus { color: #89beff; font-size: 36px; font-weight: 300; }
.bam-strip-scroll { background: transparent; }
.bam-strip-scroll scrollbar.horizontal { background: #242428; }
.bam-strip-scroll scrollbar.horizontal slider { background: #63636d; border-radius: 8px; min-width: 36px; }
.bam-meter-note { color: #a2a2a8; font-size: 10px; }
.bam-add-card:hover { background: #313841; border-color: #7fb1f1; }
.bam-add-card:focus-visible { outline: 2px solid #81b6fc; outline-offset: -2px; }
.bam-output-section { padding: 2px 14px 2px; background: #1c1c1e; }
.bam-output-row { background: #303034; padding: 2px 10px; border-radius: 9px; border: 1px solid #45454a; }
.bam-output-icon { color: #c6d8ed; }
.bam-output-name { color: #f0f0f4; font-size: 11px; font-weight: 700; }
.bam-output-device { background: #242427; padding: 2px 8px; border-radius: 7px; color: #d7d7de; font-size: 12px; }
.bam-device-selector { background: #242427; border: 1px solid #4b4b53; border-radius: 8px; padding: 4px 8px; color: #e2e2e7; }
.bam-device-selector:hover { background: #35353b; border-color: #7f9dc1; }
.bam-device-selector:focus-visible { outline: 2px solid #88bfff; }
.bam-device-selector:disabled { color: #94949b; }
.bam-device-name { font-size: 12px; color: #e1e1e7; }
.bam-device-arrow { color: #a8b7ca; }
.bam-device-fixed { background: #242427; border: 1px solid #414149; border-radius: 8px; padding: 5px 9px; }
/* Row geometry is set by GTK for responsive window widths. */
/* One shared grid guarantees identical left edges, even for long labels. */
.bam-output-grid { background: #303034; border: 1px solid #45454a; border-radius: 10px; padding: 5px 10px; }
.bam-output-grid separator { background: #46464c; min-height: 1px; }
.bam-output-row { min-height: 42px; }
.bam-output-unmetered { color: #a4a4ae; background: #242428; border: 1px solid #47474d; border-radius: 7px; padding: 6px 9px; font-size: 10px; font-weight: 600; }
levelbar.bam-output-meter trough { min-width: 156px; min-height: 12px; background: #19191b; border: 1px solid #45454a; border-radius: 4px; }
levelbar.bam-output-meter block.filled { background: #57c58a; border-radius: 2px; }
.bam-output-meter-db { color: #b4d8c4; font-size: 10px; min-width: 55px; }
scale.bam-master-scale { min-width: 70px; }
scale.bam-master-scale highlight { background: #70aaf4; }
scale.bam-master-scale slider { background: #e7eaf0; border: 1px solid #ffffff; border-radius: 8px; }
scale.bam-master-scale:focus-visible slider { border-color: #81b6fc; }
.bam-master-value { font-size: 11px; color: #f0f0f2; font-weight: 700; min-width: 35px; }
.bam-foot { padding: 3px 14px; background: #242426; border-top: 1px solid #3a3a40; }
.bam-foot-text { color: #b1b1b8; font-size: 11px; }
.bam-foot-error { color: #ffaaa2; }
.bam-popover { background: #313136; padding: 13px; color: #ececf0; }
.bam-popover-title { color: #f2f2f5; font-size: 13px; font-weight: 700; }
.bam-popover-desc { color: #c2c2ca; font-size: 11px; }
.bam-input { background: #232326; color: #f1f1f4; border: 1px solid #676773; border-radius: 8px; }
.bam-input:focus { border-color: #81b6fc; }
.bam-dialog-copy { color: #dfdfe6; font-size: 13px; }

'''


DEVICE_FIELD_WIDTH = 254
DEVICE_FIELD_HEIGHT = 34
WINDOW_WIDTH = 1160
WINDOW_HEIGHT = 750
MIN_WIDTH = 680
MIN_HEIGHT = 580
FADER_HEIGHT = 96
MAX_CHANNELS = 9
MAX_APPS_PER_CHANNEL = 8


# Desktop icon identities are discovered from the running system, not a
# per-application whitelist baked into BAM.

def channel_apps(channel):
    """Show member applications sharing one real channel (legacy-compatible)."""
    if not isinstance(channel, dict):
        return ()
    raw = channel.get('apps')
    if not isinstance(raw, list):
        raw = [channel.get('app')]
    result = []
    for value in raw:
        if isinstance(value, str) and value.strip() and value.strip() not in result:
            result.append(value.strip())
        if len(result) == MAX_APPS_PER_CHANNEL:
            break
    return tuple(result)


def channel_meter_destinations(channel, discovered):
    """Real sink destinations across all applications assigned to this output.

    Each member is equal. Sampling is passive; actual sink names are verified
    independently by bam_meters.
    """
    if not isinstance(discovered, dict):
        return None
    seen = []
    for member in channel_apps(channel):
        info = discovered.get(member)
        if not isinstance(info, dict):
            continue
        destinations = info.get('destinations')
        if not isinstance(destinations, list):
            continue
        for item in destinations:
            if type(item) is int and item >= 0:
                seen.append(item)
            if len(seen) > 32:
                return None
    return seen if seen else None


def visible_channel_keys(order, channels, only_active=False):
    """Stable strip order; filtering never changes routing or stored channels."""
    return [key for key in order if key in channels and
            (not only_active or channels[key].get('status') == 'healthy')]


def channel_meter_peak(peak, volume, enabled=True):
    """Estimated post-fader amplitude from a real pre-fader channel peak.

    This is a visual approximation, not a separate recording of each loopback.
    """
    if peak is None:
        return None
    try:
        fraction = max(0, min(100, float(volume))) / 100.0
        return max(0.0, min(1.0, float(peak) * fraction)) if enabled else 0.0
    except (ValueError, TypeError, OverflowError):
        return None


def check():
    try:
        import gi
        gi.require_version('Gtk', '4.0')
        from gi.repository import Gtk
        print('GTK4 disponível:', Gtk.get_major_version(), Gtk.get_minor_version())
        probe = bam_meters.MeterService()
        print('Captura dos medidores:', probe.binary or 'indisponível (parec/pacat não encontrado)')
        print('Fontes reais:', bam_meters.discover_sources())
    except (ImportError, ValueError) as exc:
        print('GTK4/PyGObject indisponível:', exc, file=sys.stderr)
        return 2
    try:
        ping = transport.request('ping')
        if not isinstance(ping, dict) or ping.get('version') != VERSION:
            raise transport.BAMError('Esta interface requer a API BAM 0.9.39. '
                                     'Conecte apenas ao controlador BAM v0.9.39.')
        status = transport.snapshot()
        print('API:', ping)
        print('Motor:', status.get('version'), '| serviço:', status.get('service'))
        print('Canais:', ', '.join(str(c['app']) for c in status['channels']) or 'nenhum')
        targets = {}
        for channel in status['channels']:
            key = channel.get('app')
            sink_name = channel.get('sink_name')
            if (channel.get('enabled', True) and
                    bam_meters.channel_sink_name(key, sink_name)):
                targets[key] = sink_name
        print('Fontes dos canais persistentes:',
              bam_meters.discover_persistent_channel_sources(targets))
    except transport.BAMError as exc:
        print('API local indisponível:', exc, file=sys.stderr)
        return 1
    return 0


def start_gui(validate_only=False):
    try:
        import gi
        gi.require_version('Gtk', '4.0')
        from gi.repository import Gtk, Gdk, Gio, GLib, Pango, GObject
    except (ImportError, ValueError) as exc:
        print('GTK4/PyGObject indisponível:', exc, file=sys.stderr)
        return 2

    def hbox(spacing=8):
        return Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=spacing)

    def vbox(spacing=8):
        return Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=spacing)

    def label(value='', *css, xalign=0):
        w = Gtk.Label(label=str(value), xalign=xalign)
        for klass in css:
            w.add_css_class(klass)
        return w

    def icon_button(name, tooltip):
        b = Gtk.Button.new_from_icon_name(name)
        b.add_css_class('bam-icon-button')
        b.set_tooltip_text(tooltip)
        return b

    def clear_box(box):
        while box.get_first_child():
            box.remove(box.get_first_child())

    appearance = visual.load()
    icons = {}
    def reload_icons(*_):
        icons.clear()
        icons.update(visual.index_apps(Gio.AppInfo.get_all()))
    reload_icons()
    app_monitor = Gio.AppInfoMonitor.get()
    app_monitor.connect('changed', reload_icons)

    def icon_for_app(app_key):
        theme = Gtk.IconTheme.get_for_display(Gdk.Display.get_default())
        name = appearance['icons'].get(app_key,app_key)
        img = None
        for candidate in visual.candidates(name):
            icon = icons.get(visual.normalized(candidate))
            if icon and (not isinstance(icon,Gio.ThemedIcon) or
                         any(theme.has_icon(n) for n in icon.get_names())):
                img = Gtk.Image.new_from_gicon(icon)
                break
            if theme.has_icon(candidate):
                img = Gtk.Image.new_from_icon_name(candidate)
                break
        if img is None:
            img=Gtk.Image.new_from_icon_name('application-x-executable-symbolic')
        img.set_pixel_size(18)
        img.set_tooltip_text('Aplicativo associado: ' + app_key)
        return img

    def rgba(value):
        result=Gdk.RGBA()
        result.parse(value)
        return result

    def hex_color(widget):
        c=widget.get_rgba()
        return '#' + ''.join(f'{round(v*255):02X}' for v in (c.red,c.green,c.blue))

    def swatch(value):
        button=Gtk.ColorButton.new_with_rgba(rgba(value))
        button.set_use_alpha(False)
        return button

    def make_drag_source(widget, kind, key, can_prepare=None):
        """One GTK4 drag source per surface, with explicit child priority.

        Application icons are grandchildren of an already draggable card. Their
        gesture must claim pointer events *before* the card's bubble-phase
        gesture. The card's prepare handler also refuses app/control hits.
        This separation is essential on GNOME/Wayland: a channel payload can
        otherwise be sent in place of the intended application payload.
        """
        source = Gtk.DragSource.new()
        source.set_actions(Gdk.DragAction.MOVE)
        if kind == 'app':
            source.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        # Content is known when the source is created; no serialization or
        # API request occurs during Gtk.DragSource::prepare.
        payload = drag_payload(kind, key)
        provider = Gdk.ContentProvider.new_for_value(payload)
        if can_prepare is None:
            source.set_content(provider)
        else:
            # The default prepare handler would fall back to pre-set content:
            # leave it unset so returning None actually rejects this gesture.
            def prepare(_source, x, y):
                return provider if can_prepare(x, y) else None
            source.connect('prepare', prepare)
        widget.add_controller(source)
        if kind == 'app':
            active = {'value': False}
            def window():
                root = widget.get_root()
                return root if hasattr(root, 'begin_app_drag') else None
            def begin(_source, _drag):
                if not active['value']:
                    active['value'] = True
                    root = window()
                    if root is not None:
                        root.begin_app_drag()
                        root.trace_dnd('app-drag-begin', app=key)
                # The cursor follows the actual small icon / app chip.
                _source.set_icon(Gtk.WidgetPaintable.new(widget), 0, 0)
            def end(*_args):
                if active['value']:
                    active['value'] = False
                    root = window()
                    if root is not None:
                        root.trace_dnd('app-drag-end', app=key)
                        root.end_app_drag()
            source.connect('drag-begin', begin)
            source.connect('drag-end', end)
            def cancel(*_args):
                end()
                return False
            source.connect('drag-cancel', cancel)
        return source

    class SegmentedMeter(Gtk.DrawingArea):
        """Consistent 60 dBFS, discrete LED-style live level meter.

        GTK4 draw function never opens a capture or sends an audio command.
        The service supplies live PCM peaks, and a caller supplies an optional
        channel-level approximation after per-channel fader gain.
        """
        def __init__(self, orientation='vertical'):
            super().__init__()
            self.vertical = orientation == 'vertical'
            self.fraction = 0.0
            self.set_draw_func(self._draw)
            self.set_size_request(12 if self.vertical else 140,
                                  FADER_HEIGHT if self.vertical else 15)
            if self.vertical:
                self.set_vexpand(True)
            else:
                self.set_hexpand(True)
            self.set_tooltip_text('Nível de pico (escala dBFS, −60 a 0 dB).')

        def set_peak(self, peak):
            fraction = bam_meters.meter_fraction(peak)
            # Preserve the newest measured peak. A redraw is required only
            # when the displayed LED count changes, never for invisible jitter.
            length = self.get_height() if self.vertical else self.get_width()
            changed = needs_meter_redraw(self.fraction, fraction, length)
            self.fraction = fraction
            if changed:
                self.queue_draw()

        def _draw(self, area, cr, width, height):
            gap = 2.0
            length = float(height if self.vertical else width)
            # Uniform LED cell pitch across both horizontal and vertical meters.
            count = led_count(length)
            cross = float(width if self.vertical else height)
            cell = (length - gap * (count - 1)) / count
            if cell <= 0 or cross <= 0:
                return
            active = round(self.fraction * count)
            for i in range(count):
                lit = i < active
                if not lit:
                    rgb = (.20, .22, .22)
                elif i >= int(.93 * count):
                    rgb = (.91, .32, .33)
                elif i >= int(.76 * count):
                    rgb = (.97, .73, .29)
                else:
                    rgb = (.28, .82, .54)
                cr.set_source_rgb(*rgb)
                pos = i * (cell + gap)
                if self.vertical:
                    cr.rectangle(0, height - pos - cell, width, cell)
                else:
                    cr.rectangle(pos, 0, cell, height)
                cr.fill()

    class ChannelStrip(Gtk.Box):
        def __init__(self, window, channel):
            super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            self.window = window
            self.key = str(channel['app'])
            self.suppress = True
            self.pending = set()
            self.gain_fence = FaderConvergence()
            self.serial = 0
            self.timer = None
            self.request_in_flight = False
            self.last = {'monitor_volume': 100, 'stream_volume': 100}
            self.last_nonzero = {'monitor_volume': 100, 'stream_volume': 100}
            self.linked = False
            self.link_ratio = self.window.get_link_ratio(self.key)
            self.add_css_class('bam-channel')
            self.add_css_class(visual.channel_class(self.key))
            self.set_size_request(-1,-1)
            self.set_hexpand(False)
            self.set_vexpand(False)
            self.set_halign(Gtk.Align.START)
            self.set_valign(Gtk.Align.START)
            self.input_peak = None

            heading = hbox(6)
            heading.add_css_class('bam-channel-header')
            words = vbox(0)
            words.set_hexpand(True)
            self.name = label('', 'bam-app-label')
            self.name.set_ellipsize(Pango.EllipsizeMode.END)
            self.name.set_max_width_chars(24)
            words.append(self.name)
            # Icon-only list: the channel title remains independent of apps.
            self.apps_row = Gtk.Grid()
            self.apps_row.add_css_class('bam-channel-apps')
            self.apps_row.set_halign(Gtk.Align.START)
            words.append(self.apps_row)
            self.displayed_apps = ()
            heading.append(words)
            # Reorder by dragging ANY noninteractive part of the card.
            # App icons preserve their separate app-transfer drag source;
            # faders and buttons preserve their GTK controls.
            self.set_tooltip_text('Arraste qualquer área livre do cartão para alterar sua posição')
            channel_source = make_drag_source(
                self, 'channel', self.key, can_prepare=self.may_start_channel_drag)
            channel_source.set_propagation_phase(Gtk.PropagationPhase.BUBBLE)
            channel_source.connect('drag-begin', self.on_channel_drag_begin)
            channel_source.connect('drag-end', self.on_channel_drag_end)
            channel_source.connect('drag-cancel', self.on_channel_drag_cancel)
            menu = icon_button('open-menu-symbolic', 'Configurar canal')
            menu.connect('clicked', self.show_settings)
            add_app=icon_button('list-add-symbolic','Escolher ou mover aplicativos para este canal')
            add_app.connect('clicked',lambda *_:self.window.request_select_apps(self.key,None))
            heading.append(add_app)
            heading.append(menu)
            self.append(heading)
            # The extra horizontal pre-fader input meter and all channel
            # runtime-status badges are intentionally removed. A genuinely
            # independent per-output capture belongs to a post-release cycle.
            # Keep the two compact fader meters already in the approved UI.
            target = Gtk.DropTarget.new(GObject.TYPE_STRING, Gdk.DragAction.MOVE)
            target.connect('drop', self.on_drop)
            target.connect('enter', self.on_drag_enter)
            target.connect('motion', self.on_drag_motion)
            target.connect('leave', self.on_drag_leave)
            self.add_controller(target)

            faders = hbox(7)
            faders.set_halign(Gtk.Align.FILL)
            faders.set_hexpand(True)
            faders.set_vexpand(True)
            self.scale = {}
            self.values = {}
            self.gain_meters = {}
            self.heading,self.faders=heading,faders
            self.parts={}
            self.in_table=None
            for field, title in [('monitor_volume', 'MONITOR'), ('stream_volume', 'STREAM')]:
                section = vbox(7)
                section.set_halign(Gtk.Align.FILL)
                section.set_hexpand(True)
                section.set_vexpand(True)
                section.set_size_request(67, -1)
                legend=label(title,'bam-fader-legend',xalign=.5)
                section.append(legend)
                pair = hbox(5)
                pair.set_halign(Gtk.Align.CENTER)
                pair.set_hexpand(True)
                pair.set_vexpand(True)
                slider = Gtk.Scale.new_with_range(Gtk.Orientation.VERTICAL, 0, 100, 1)
                slider.set_inverted(True)
                slider.set_draw_value(False)
                slider.set_size_request(24, FADER_HEIGHT)
                slider.set_vexpand(True)
                slider.add_css_class('bam-fader')
                slider.set_halign(Gtk.Align.CENTER)
                slider.connect('value-changed', self.on_fader, field)
                pair.append(slider)
                meter = SegmentedMeter('vertical')
                meter.set_size_request(11, FADER_HEIGHT)
                meter.set_tooltip_text('Estimativa pós-fader: pico real da entrada × ganho do canal. Não é uma segunda captura.')
                pair.append(meter)
                self.parts[field]=(section,legend,pair)
                section.append(pair)
                number = label('100%', 'bam-number', xalign=.5)
                section.append(number)
                self.scale[field] = slider
                self.values[field] = number
                self.gain_meters[field] = meter
                faders.append(section)
            self.append(faders)

            actions = hbox(5)
            actions.set_halign(Gtk.Align.CENTER)
            self.monitor_button = Gtk.ToggleButton()
            self.monitor_button.set_child(Gtk.Image.new_from_icon_name('audio-headphones-symbolic'))
            self.monitor_button.add_css_class('bam-icon-button')
            self.monitor_button.set_tooltip_text('Monitor: ativar/desativar volume sem alterar Stream')
            self.monitor_button.connect('toggled', self.on_monitor_toggle)
            actions.append(self.monitor_button)
            self.link_button = Gtk.ToggleButton()
            self.link_button.set_child(Gtk.Image.new_from_icon_name('insert-link-symbolic'))
            self.link_button.add_css_class('bam-icon-button')
            self.link_button.set_tooltip_text('Vincular os dois volumes nesta sessão (proporcional)')
            self.link_button.connect('toggled', self.on_link_toggle)
            self.link_button.set_active(self.window.is_linked(self.key))
            self.linked = self.link_button.get_active()
            actions.append(self.link_button)
            self.stream_button = Gtk.ToggleButton()
            self.stream_button.set_child(Gtk.Image.new_from_icon_name('network-transmit-symbolic'))
            self.stream_button.add_css_class('bam-icon-button')
            self.stream_button.set_tooltip_text('Enviar / remover canal da Stream (OBS)')
            self.stream_button.connect('toggled', self.on_stream_toggle)
            actions.append(self.stream_button)
            self.actions=actions
            self.append(actions)
            self.monitor_button.connect('toggled',self.route_icons)
            self.stream_button.connect('toggled',self.route_icons)
            self.sync(channel)
            self.suppress = False

        def set_view(self, table, heading_width):
            if self.in_table == table:
                self.heading.set_size_request(heading_width if table else -1,-1)
                return
            self.in_table=table
            self.route_icons()
            # Reuse each scale, meter and action, including pending edits and link ratios.
            self.set_orientation(Gtk.Orientation.HORIZONTAL if table else Gtk.Orientation.VERTICAL)
            self.set_spacing(8 if table else 5)
            set_class_if_changed(self,'matrix-row',table)
            self.heading.set_size_request(heading_width if table else -1,-1)
            self.heading.set_hexpand(not table)
            self.name.set_max_width_chars(9 if table else 16)
            self.heading.set_valign(Gtk.Align.CENTER)
            self.faders.set_homogeneous(True)
            self.faders.set_spacing(14 if table else 5)
            self.faders.set_valign(Gtk.Align.CENTER if table else Gtk.Align.FILL)
            self.faders.set_vexpand(not table)
            self.actions.set_valign(Gtk.Align.CENTER)
            self.actions.set_size_request(34 if table else -1,-1)
            self.set_halign(Gtk.Align.FILL)
            self.set_valign(Gtk.Align.FILL)
            self.set_hexpand(True)
            self.set_vexpand(not table)
            for field,button in [('monitor_volume',self.monitor_button),('stream_volume',self.stream_button)]:
                section,legend,pair=self.parts[field]
                slider=self.scale[field]
                meter=self.gain_meters[field]
                number=self.values[field]
                section.set_spacing(1 if table else 4)
                section.set_vexpand(not table)
                legend.set_visible(not table)
                pair.set_spacing(5)
                pair.set_hexpand(True)
                pair.set_halign(Gtk.Align.FILL if table else Gtk.Align.CENTER)
                pair.set_vexpand(not table)
                slider.set_orientation(Gtk.Orientation.HORIZONTAL if table else Gtk.Orientation.VERTICAL)
                slider.set_inverted(not table)
                slider.set_hexpand(table)
                slider.set_vexpand(not table)
                slider.set_halign(Gtk.Align.FILL if table else Gtk.Align.CENTER)
                slider.set_size_request(42 if table else 24,-1 if table else 96)
                meter.vertical=not table
                meter.set_hexpand(table)
                meter.set_vexpand(not table)
                meter.set_size_request(48 if table else 11,7 if table else 96)
                number.set_size_request(41,-1)
                if table:
                    self.actions.remove(button)
                    pair.prepend(button)
                    section.remove(number)
                    pair.append(number)
                    pair.remove(meter)
                    section.append(meter)
                elif button.get_parent() is pair:
                    pair.remove(button)
                    if field=='monitor_volume':
                        self.actions.prepend(button)
                    else:
                        self.actions.append(button)
                    section.remove(meter)
                    pair.append(meter)
                    pair.remove(number)
                    section.append(number)
                meter.queue_draw()

        def route_icons(self,*_):
            for btn,icon,channel in [(self.monitor_button,'audio-headphones-symbolic','Monitor'),
                                     (self.stream_button,'network-transmit-symbolic','Stream')]:
                enabled=btn.get_active()
                image=icon if enabled or not self.in_table else 'list-add-symbolic'
                btn.get_child().set_from_icon_name(image)
                btn.set_tooltip_text(('Silenciar ' if enabled else 'Ativar ')+channel+' neste canal')

        def drop_position(self,x,y):
            return (y,self.get_height()) if self.in_table else (x,self.get_width())

        def may_start_channel_drag(self, x, y):
            """Reject drags that start on app icons or interactive controls.

            GTK's bubble-phase parent controller must never become an alternate
            drag source for a child icon. Use current hit testing (not widget
            coordinates captured earlier, which become stale during reorder).
            """
            picked = self.pick(x, y, Gtk.PickFlags.DEFAULT)
            while picked is not None and picked is not self:
                if (picked.has_css_class('bam-channel-app-icon') or
                        isinstance(picked, (Gtk.Button, Gtk.Range, Gtk.Entry))):
                    return False
                picked = picked.get_parent()
            return True

        def on_channel_drag_begin(self, _source, _drag):
            self.window.begin_card_drag(self.key)

        def on_channel_drag_end(self, _source, _drag, _delete_data):
            self.window.end_card_drag(self.key)

        def on_channel_drag_cancel(self, _source, _drag, _reason):
            self.window.end_card_drag(self.key)
            return False  # Use the normal GTK cancel animation.

        def on_drag_enter(self, _target, x, _y):
            self.add_css_class('bam-drop-ready')
            self.window.preview_card_hover(self.key,*self.drop_position(x,_y))
            return Gdk.DragAction.MOVE

        def on_drag_motion(self, _target, x, _y):
            # GTK receives this while the pointer moves, BEFORE mouse release.
            # Only rearrange Gtk.Box children; never call PipeWire or disk.
            self.window.preview_card_hover(self.key,*self.drop_position(x,_y))
            return Gdk.DragAction.MOVE

        def on_drag_leave(self, _target):
            self.remove_css_class('bam-drop-ready')

        def on_drop(self, _target, value, x, _y):
            self.remove_css_class('bam-drop-ready')
            self.window.trace_dnd('card-drop', channel=self.key, payload=repr(value))
            return self.window.handle_card_drop(value,self.key,*self.drop_position(x,_y))

        def update_input_peak(self, peak):
            if peak == self.input_peak:
                return
            self.input_peak = peak
            self.update_gain_meters()

        def update_gain_meters(self):
            for field, meter in self.gain_meters.items():
                enabled = (field == 'monitor_volume' or
                           bool(self.stream_button.get_active()))
                meter.set_peak(channel_meter_peak(
                    self.input_peak, self.last.get(field, 0), enabled))

        def cancel(self):
            if self.timer is not None:
                GLib.source_remove(self.timer)
                self.timer = None

        def on_link_toggle(self, button):
            self.linked = bool(button.get_active())
            if not self.suppress:
                if self.linked:
                    self.link_ratio = link_anchor(
                        self.last['monitor_volume'], self.last['stream_volume'],
                        self.last_nonzero['monitor_volume'],
                        self.last_nonzero['stream_volume'],
                        previous=self.link_ratio)
                self.window.save_link(self.key, self.linked, self.link_ratio)

        def on_fader(self, scale, field):
            if self.suppress:
                return
            current = int(round(scale.get_value()))
            other = 'stream_volume' if field == 'monitor_volume' else 'monitor_volume'
            patch = {field: current}
            if self.linked:
                if self.link_ratio is None:
                    self.link_ratio = link_anchor(
                        self.last['monitor_volume'], self.last['stream_volume'],
                        self.last_nonzero['monitor_volume'],
                        self.last_nonzero['stream_volume'])
                    self.window.save_link(self.key, True, self.link_ratio)
                other_value = linked_value(self.link_ratio, field, current)
                patch[other] = other_value
                self.suppress = True
                try:
                    self.scale[other].set_value(other_value)
                finally:
                    self.suppress = False
            for key, val in patch.items():
                self.last[key] = val
                if val > 0:
                    self.last_nonzero[key] = val
                self.values[key].set_text(f'{val}%')
                self.pending.add(key)
            if 'monitor_volume' in patch:
                self.suppress=True
                try:
                    set_active_if_changed(self.monitor_button,patch['monitor_volume']>0)
                finally:
                    self.suppress=False
            self.gain_fence.edit(patch)
            self.update_gain_meters()
            self.queue(patch)

        def queue(self, patch):
            # Every GTK value-changed event starts a gain update immediately.
            # No trailing-edge debounce: a continuously moving fader must
            # continuously change the audio, not wait for the pointer to stop.
            self.queued = {**getattr(self, 'queued', {}), **patch}
            self.flush()

        def flush(self):
            self.timer = None
            if self.request_in_flight:
                # Preserve only the latest fader position while a prior update
                # is in flight. Never backlog seconds of obsolete commands.
                return False
            patch = getattr(self, 'queued', {})
            self.queued = {}
            if patch:
                self.request_in_flight = True
                issued = self.gain_fence.issue(patch)
                def complete(result):
                    self.request_in_flight = False
                    success = not isinstance(result, Exception)
                    self.gain_fence.reply(patch, success, issued)
                    self.pending = set(self.gain_fence.desired)
                    # Latest-wins: start the newest position without a timer.
                    if not self.window.closed and self.queued:
                        self.flush()
                    elif not self.window.closed:
                        # Read back the persisted profile before accepting a
                        # value from a status poll. Never force the old value
                        # onto a slider during a drag.
                        self.window.schedule_gain_readback()
                self.window.mutate_fader(app=self.key, callback=complete, **patch)
            return False

        def on_monitor_toggle(self, button):
            if self.suppress:
                return
            active = bool(button.get_active())
            target = self.last_nonzero['monitor_volume'] if active else 0
            # Configure as one mutation; visual value changes are suppressed.
            self.suppress = True
            self.scale['monitor_volume'].set_value(target)
            self.suppress = False
            self.last['monitor_volume'] = target
            self.values['monitor_volume'].set_text(f'{target}%')
            self.pending.add('monitor_volume')
            self.gain_fence.edit({'monitor_volume': target})
            self.update_gain_meters()
            self.queue({'monitor_volume': target})

        def on_stream_toggle(self, button):
            if self.suppress:
                return
            self.pending.add('stream_enabled')
            active = bool(button.get_active())
            self.scale['stream_volume'].set_sensitive(active)
            self.update_gain_meters()
            self.window.mutate('configure', app=self.key,
                               callback=lambda _result: self.pending.discard('stream_enabled'),
                               stream_enabled=active)

        def sync(self, channel):
            self.suppress = True
            try:
                name = str(channel.get('name') or self.key)
                set_text_if_changed(self.name, name)
                hint = (' | Saída virtual indisponível: aguarde a recuperação do controlador'
                        if channel.get('status') == 'awaiting_sink' else '')
                set_tooltip_if_changed(self.name, 'Nome do canal: ' + name + hint)
                apps = channel_apps(channel)
                if apps != self.displayed_apps:
                    clear_box(self.apps_row)
                    for n,app_key in enumerate(apps):
                        icon = icon_for_app(app_key)
                        item = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
                        item.add_css_class('bam-channel-app-icon')
                        # A slightly larger *hit area*, with the same discreet
                        # 15px icon, makes precise mouse dragging practical.
                        item.set_size_request(21, 20)
                        item.set_tooltip_text('Aplicativo associado: ' + app_key)
                        item.append(icon)
                        item.set_tooltip_text('Arraste ' + app_key + ' para outro canal')
                        make_drag_source(item, 'app', app_key)
                        self.apps_row.attach(item,n%4,n//4,1,1)
                    self.displayed_apps = apps
                set_class_if_changed(self, 'bam-channel-staged',
                                     not channel.get('enabled', True) or
                                     channel.get('status') == 'awaiting_sink')
                saved = {field: max(0, min(100, int(channel.get(field, 100))))
                         for field in self.scale}
                visible = self.gain_fence.reconcile(saved,
                    in_flight=self.request_in_flight,
                    queued=bool(getattr(self, 'queued', {})))
                self.pending = set(self.gain_fence.desired)
                for field in self.scale:
                    if field in self.pending:
                        continue
                    val = visible[field]
                    set_value_if_changed(self.scale[field], val)
                    self.last[field] = val
                    if val > 0:
                        self.last_nonzero[field] = val
                    set_text_if_changed(self.values[field], f'{val}%')
                if 'monitor_volume' not in self.pending:
                    set_active_if_changed(self.monitor_button, self.last['monitor_volume'] > 0)
                if 'stream_enabled' not in self.pending:
                    set_active_if_changed(self.stream_button, bool(channel.get('stream_enabled', False)))
                set_sensitive_if_changed(self.scale['stream_volume'], self.stream_button.get_active())
                self.update_gain_meters()
            finally:
                self.suppress = False

        def show_settings(self, *_):
            dialog = Gtk.Dialog(title='Canal: ' + self.name.get_text(), transient_for=self.window, modal=True)
            dialog.add_css_class('bam-channel-dialog')
            dialog.add_button('Fechar', Gtk.ResponseType.CLOSE)
            scroll = Gtk.ScrolledWindow()
            scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
            scroll.set_propagate_natural_width(True)
            scroll.set_propagate_natural_height(True)
            scroll.set_max_content_width(620)
            scroll.set_max_content_height(510)
            scroll.set_vexpand(True)
            dialog.get_content_area().append(scroll)
            box = vbox(12)
            scroll.set_child(box)
            box.set_margin_start(18)
            box.set_margin_end(18)
            box.set_margin_top(16)
            box.set_margin_bottom(14)
            order=hbox(8)
            order.append(label('Posição'))
            positions=Gtk.DropDown.new_from_strings([str(i+1) for i in range(len(self.window.channel_order))])
            positions.set_selected(self.window.channel_order.index(self.key))
            order.append(positions)
            change=Gtk.Button(label='Mover canal')
            change.connect('clicked',lambda *_:self.window.set_position(self.key,positions.get_selected(),dialog))
            order.append(change)
            box.append(order)
            colors=hbox()
            colors.append(label('Cor do canal'))
            chip=swatch(appearance['colors'].get(self.key,visual.palette(appearance)[2]))
            def change_color(value):
                updated=dict(appearance['colors'])
                if value:
                    updated[self.key]=value
                else:
                    updated.pop(self.key,None)
                    chip.set_rgba(rgba(visual.palette(appearance)[2]))
                self.window.commit_visual(dict(appearance,colors=updated))
            chip.connect('color-set',lambda b:change_color(hex_color(b)))
            colors.append(chip)
            reset=Gtk.Button(label='Usar cor do perfil')
            reset.connect('clicked',lambda *_:change_color(None))
            colors.append(reset)
            box.append(colors)
            box.append(label('SAÍDA VIRTUAL DO CARTÃO', 'bam-popover-desc'))
            # A card label never determines its physical/virtual endpoint.
            # These nine ids are transport identities retained since v0.9.33.
            sink_ids = ('bam_browser','bam_music','bam_system','bam_game',
                        'bam_aux_1','bam_aux_2','bam_aux_3','bam_aux_4','bam_chat')
            output_select = Gtk.DropDown.new_from_strings(list(sink_ids))
            sink_current = self.window.channels.get(self.key, {}).get('sink_name')
            if sink_current in sink_ids:
                output_select.set_selected(sink_ids.index(sink_current))
            output_select.set_tooltip_text('Aplicativos externos podem selecionar diretamente esta saída no PipeWire')
            def output_changed(widget, _property):
                selected=widget.get_selected()
                if selected >= len(sink_ids):
                    return
                name=sink_ids[selected]
                if name != sink_current:
                    self.window.mutate('set_channel_output',app=self.key,sink_name=name)
                    dialog.close()
            output_select.connect('notify::selected',output_changed)
            box.append(output_select)
            note = label('Uma saída ocupada troca de cartão automaticamente. '
                         'O áudio escolhido externamente permanece na saída virtual.',
                         'bam-popover-desc')
            note.set_wrap(True)
            note.set_max_width_chars(46)
            box.append(note)
            line = hbox(8)
            name_entry = Gtk.Entry()
            name_entry.add_css_class('bam-input')
            name_entry.set_text(self.name.get_text())
            name_entry.set_max_length(64)
            name_entry.set_hexpand(True)
            line.append(name_entry)
            save_btn = Gtk.Button(label='Salvar nome')
            save_btn.add_css_class('bam-small-button')
            save_btn.connect('clicked', lambda *_: self.rename(name_entry.get_text()))
            line.append(save_btn)
            box.append(line)
            enable_line = hbox(8)
            currently_enabled = not self.has_css_class('bam-channel-staged')
            enabled_text = label('Roteamento: ' + ('ATIVO' if currently_enabled else 'INATIVO'),
                                 'bam-popover-desc')
            enabled_text.set_hexpand(True)
            enable_line.append(enabled_text)
            toggle = Gtk.Button(label='Desativar canal' if currently_enabled else 'Ativar canal…')
            toggle.add_css_class('bam-small-button')
            toggle.connect('clicked', lambda *_: self.window.set_channel_enabled(
                self.key, not currently_enabled, dialog))
            enable_line.append(toggle)
            box.append(enable_line)
            group_line = hbox(8)
            group_copy = label('APLICATIVOS DESTE CANAL', 'bam-popover-desc')
            group_copy.set_hexpand(True)
            group_line.append(group_copy)
            add_member = Gtk.Button(label='+ Selecionar / mover aplicativos…')
            add_member.add_css_class('bam-small-button')
            add_member.set_tooltip_text('Usa o mesmo canal e os mesmos volumes Monitor/Stream')
            add_member.connect('clicked', lambda *_: self.window.request_select_apps(self.key, dialog))
            group_line.append(add_member)
            box.append(group_line)
            for member in self.displayed_apps:
                item = hbox(6)
                item.append(icon_for_app(member))
                member_state = self.window.discovered.get(member, {})
                subtitle = ' · com áudio' if member_state.get('active_audio') else (' · aberto' if member_state.get('running') else ' · salvo')
                app_caption=label(member+subtitle,'bam-popover-desc')
                app_caption.set_ellipsize(Pango.EllipsizeMode.END)
                app_caption.set_hexpand(True)
                app_caption.set_tooltip_text(member+subtitle)
                item.append(app_caption)
                choose=Gtk.Button(label='Ícone…')
                choose.connect('clicked',lambda _,key=member:self.window.choose_icon(key,dialog))
                item.append(choose)
                remove_member = Gtk.Button(label='Remover')
                remove_member.add_css_class('bam-small-button')
                remove_member.connect('clicked', lambda _btn, a=member: self.window.request_remove_app(self.key, a, dialog))
                item.append(remove_member)
                box.append(item)
            box.append(label('Esta saída existe independentemente dos aplicativos. '
                             'Escolha aplicativos abertos ou salvos para associar e mover.',
                             'bam-popover-desc'))
            remove = Gtk.Button(label='Remover canal…')
            remove.add_css_class('bam-small-button')
            remove.connect('clicked', lambda *_: self.window.confirm_remove(self.key, dialog))
            box.append(remove)
            dialog.connect('response', lambda d, _response: d.destroy())
            dialog.present()

        def rename(self, text):
            name = text.strip()
            if not name:
                self.window.notice('Informe um nome para o canal.', error=True)
                return
            self.window.mutate('configure', app=self.key, name=name[:64])

    class MixerWindow(Gtk.ApplicationWindow):
        def __init__(self, app):
            super().__init__(application=app, title=('BAM Mixer — prévia 0.9.39'
                           if os.environ.get('BAM_UI_PREVIEW') == '1' else 'BAM Mixer'))
            self.add_css_class('bam-window')
            self.set_title('BAM Mixer')
            self.set_default_size(WINDOW_WIDTH, WINDOW_HEIGHT)
            self.set_size_request(MIN_WIDTH, MIN_HEIGHT)
            self.set_resizable(True)
            self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='bam-ui-status')
            # A transfer must not wait behind an expensive snapshot / systemctl
            # inspection. The engine's graph remains the authority for sound.
            self.transfer_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='bam-ui-transfer')
            self.audit_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='bam-ui-audit')
            # Dedicated low-latency lane. Status/discovery may be slow but can
            # never hold back a volume change; no audio operation on GTK thread.
            self.fader_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix='bam-ui-fader')
            self.settings_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='bam-ui-prefs')
            self.app_picker_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='bam-ui-app-picker')
            self.save_timer = None
            self.gain_readback_timer = None
            self.fader_notice_at = {}
            self.closed = False
            self.busy = False
            self.connected = False
            self.timer = None
            self.rendered_page = None
            self.visible_keys = []
            self.cards = {}
            self.channel_order = []
            self.channel_drag = LiveCardDrag()
            self._drag_pending_order = None
            self._drag_reorder_timer = None
            self.discovery_signature = None
            self.discovered = {}
            self.app_picker = None
            self.app_picker_event_timer = None
            self.app_picker_events = None
            self.app_picker_inflight = False
            self.app_picker_dirty = False
            self.app_drag_count = 0
            self.app_assign_pending = set()
            self.app_assign_latest = {}  # app -> last requested card during an in-flight move
            self.transfer_preview = {}
            # Keep the display-only overlay through an acknowledged API save
            # and the first fresh ownership snapshot, not old in-flight polls.
            self.transfer_saved = set()
            self.authoritative_channels = {}
            self.transfer_started = {}
            # Only audit explicitly requested transfers, for a bounded window.
            # Superseded moves must not show stale route confirmations.
            self.transfer_audit_tokens = {}
            self.deferred_render = None
            self.deferred_catalog = False
            self.post_drag_source = None
            self.channels = {}
            self.preferences = ui_preferences.load_preferences()
            self.meter_service = bam_meters.MeterService()
            self.meter_service.start()
            # Separate passive mic reader: no changes to BAM output meter code.
            self.mic_meter_service = bam_microphone_meter.MicrophoneMeter()
            self.mic_meter_service.start()
            self.master_meters = {}
            self.master_scale = None
            self.master_value = None
            self.master_device = None
            self.master_suppress = False
            self.master_in_flight = False
            self.master_queued = None
            self.master_pending = False
            self.master_guard = FaderConvergence()
            self.active_monitor_name = None
            self.active_monitor_mode = 'manual'
            self.output_title_labels = []
            self.output_db_labels = []
            self.output_meter_widgets = []
            self.output_master_scales = []
            self.stream_device_field = None
            self.device_rows = {}
            self.device_popovers = {}
            self.device_selectors = {}
            self.device_selection_busy = False
            self.mic_device = None
            self.active_microphone_name = None
            self.mic_scale = None
            self.mic_value = None
            self.mic_volume_suppress = False
            self.mic_volume_pending = False
            self.mic_volume_in_flight = False
            self.mic_volume_queued = None
            self.mic_guard = FaderConvergence()
            self.device_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='bam-ui-devices')
            self.stream_master_scale = None
            self.stream_master_value = None
            self.stream_master_device = None
            self.stream_master_suppress = False
            self.stream_master_in_flight = False
            self.stream_master_queued = None
            self.stream_master_pending = False
            self.stream_master_guard = FaderConvergence()

            root = vbox(0)
            # The title and footer stay anchored; workspace fills the window.
            root.set_halign(Gtk.Align.FILL)
            root.set_valign(Gtk.Align.FILL)
            root.set_hexpand(True)
            root.set_vexpand(True)
            self.set_child(root)
            top = hbox(10)
            top.add_css_class('bam-top')
            self.set_icon_name(APP_ID)
            mark = Gtk.Image.new_from_file(str(Path(__file__).resolve().parents[1]/'bam.png'))
            mark.set_pixel_size(30)
            mark.set_size_request(30, 30)
            top.append(mark)
            title = vbox(0)
            title.set_hexpand(True)
            title.append(label('BAM MIXER', 'bam-title'))
            title.append(label('v' + VERSION + '  ·  MIXER DE ÁUDIO', 'bam-version'))
            top.append(title)
            self.connection = label('CONECTANDO…', 'bam-offline')
            top.append(self.connection)
            customize=Gtk.Button(label='Aparência')
            customize.add_css_class('bam-small-button')
            customize.connect('clicked',self.edit_visual)
            top.append(customize)
            self.style_provider=Gtk.CssProvider()
            Gtk.StyleContext.add_provider_for_display(self.get_display(),self.style_provider,
                Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION+1)
            self.style_provider.load_from_data(visual.stylesheet(appearance).encode())
            update = icon_button('view-refresh-symbolic', 'Atualizar canais')
            update.connect('clicked', lambda *_: (self.refresh(),
                                                 self.request_app_picker_discovery()))
            top.append(update)
            root.append(top)

            self.table=self.preferences.get('view')=='table'
            self.page=0
            self.cols=1
            self.page_keys=[]
            self.entry_dialog=None
            self.entry_readers={}
            self.viewport_size=None
            stage=vbox(6)
            self.stage=stage
            stage.add_css_class('bam-stage')
            stage.set_vexpand(True)
            root.append(stage)
            head=hbox(6)
            stage.append(head)
            self.tabs=[]
            group=hbox(0)
            group.add_css_class('linked')
            for is_table,title_text in [(False,'Cartões'),(True,'Roteamento')]:
                tab=Gtk.ToggleButton(label=title_text)
                tab.add_css_class('bam-filter')
                if self.tabs: tab.set_group(self.tabs[0])
                tab.set_active(self.table==is_table)
                self.tabs.append(tab)
                group.append(tab)
            for index,tab in enumerate(self.tabs):
                tab.connect('toggled',self.switch_view,bool(index))
            head.append(group)
            self.channel_count=label('','bam-subtle')
            self.channel_count.set_hexpand(True)
            head.append(self.channel_count)
            self.back=icon_button('go-previous-symbolic','Página anterior')
            self.forward=icon_button('go-next-symbolic','Próxima página')
            self.page_label=label('','bam-section-title',xalign=.5)
            self.back.connect('clicked',lambda *_:self.step_page(-1))
            self.forward.connect('clicked',lambda *_:self.step_page(1))
            for w in (self.back,self.page_label,self.forward):
                w.set_visible(False)
                head.append(w)
            inputs=Gtk.Button(label='Entradas')
            inputs.set_tooltip_text('Medir e ajustar os microfones sem alterar a entrada padrão')
            inputs.add_css_class('bam-small-button')
            inputs.connect('clicked',self.show_inputs)
            head.append(inputs)
            self.matrix_titles=hbox(8)
            self.matrix_titles.add_css_class('matrix-titles')
            self.input_title=label('CANAIS  /  APPS','bam-section-title')
            self.matrix_titles.append(self.input_title)
            mix=hbox(14)
            mix.set_homogeneous(True)
            mix.set_hexpand(True)
            for text in ('MONITOR','STREAM  ·  OBS'):
                mix.append(label(text,'bam-section-title',xalign=.5))
            self.matrix_titles.append(mix)
            link=Gtk.Image.new_from_icon_name('insert-link-symbolic')
            link.set_size_request(34,-1)
            link.set_tooltip_text('Vínculo proporcional')
            self.matrix_titles.append(link)
            stage.append(self.matrix_titles)
            self.matrix_titles.set_visible(self.table)
            self.strips_box=Gtk.Grid()
            self.strips_box.set_column_homogeneous(True)
            self.strips_box.set_row_homogeneous(True)
            self.strips_box.set_column_spacing(8)
            self.strips_box.set_row_spacing(6)
            self.strips_box.set_hexpand(True)
            self.strips_box.set_valign(Gtk.Align.START)
            self.strips_box.set_halign(Gtk.Align.FILL)
            target=Gtk.DropTarget.new(GObject.TYPE_STRING,Gdk.DragAction.MOVE)
            target.connect('drop',self.on_strip_drop)
            self.strips_box.add_controller(target)
            self.viewport=Gtk.ScrolledWindow()
            self.viewport.set_policy(Gtk.PolicyType.EXTERNAL,Gtk.PolicyType.AUTOMATIC)
            self.viewport.set_vexpand(True)
            self.viewport.set_hexpand(True)
            self.viewport.set_child(self.strips_box)
            stage.append(self.viewport)
            self.add_button=Gtk.MenuButton()
            self.add_button.set_label('+ Canal')
            self.add_button.add_css_class('bam-small-button')
            head.append(self.add_button)
            pop = Gtk.Popover()
            pop.set_size_request(286, -1)
            popup_content = vbox(9)
            popup_content.add_css_class('bam-popover')
            popup_content.append(label('Adicionar canal', 'bam-popover-title'))
            info = label('O novo canal começa inativo, sem alterar o áudio. Ative-o pelo menu ☰.', 'bam-popover-desc')
            info.set_wrap(True)
            info.set_max_width_chars(35)
            popup_content.append(info)
            self.new_list = vbox(6)
            popup_content.append(self.new_list)
            pop.set_child(popup_content)
            self.add_button.set_popover(pop)

            outputs = vbox(4)
            self.outputs = outputs
            outputs.add_css_class('bam-output-section')
            outputs.set_halign(Gtk.Align.FILL)
            outputs.set_hexpand(True)
            outputs.append(label('SAÍDAS E ENTRADAS', 'bam-section-title'))

            # One GTK Grid, rather than three independent boxes, shares all
            # column widths across Monitor, Stream and Microphone. No guessing
            # how wide a translated row title will become.
            board = Gtk.Grid()
            board.set_column_spacing(10)
            board.set_row_spacing(6)
            board.set_hexpand(True)
            board.add_css_class('bam-output-grid')
            for index, (kind, title, device, icon_name) in enumerate((
                ('monitor', 'MONITOR MIX', 'Saída de monitoração', 'audio-headphones-symbolic'),
                ('stream', 'STREAM MIX', 'BAM Stream Master', 'network-transmit-symbolic'),
                ('microphone', 'MIC PRINCIPAL', 'Selecionar microfone', 'audio-input-microphone-symbolic'),
            )):
                grid_row = index * 2
                title_box = hbox(8)
                title_box.set_valign(Gtk.Align.CENTER)
                img = Gtk.Image.new_from_icon_name(icon_name)
                img.add_css_class('bam-output-icon')
                title_box.append(img)
                name = label(title, 'bam-output-name')
                name.set_size_request(102, -1)
                self.output_title_labels.append(name)
                title_box.append(name)
                board.attach(title_box, 0, grid_row, 1, 1)
                if kind in ('monitor', 'microphone'):
                    selector = Gtk.MenuButton()
                    selector.add_css_class('bam-device-selector')
                    selector.set_size_request(DEVICE_FIELD_WIDTH, DEVICE_FIELD_HEIGHT)
                    selector.set_hexpand(False)
                    content = hbox(8)
                    device_label = label(device, 'bam-device-name')
                    device_label.set_hexpand(True)
                    device_label.set_ellipsize(Pango.EllipsizeMode.END)
                    device_label.set_max_width_chars(26)
                    content.append(device_label)
                    arrow = Gtk.Image.new_from_icon_name('pan-down-symbolic')
                    arrow.add_css_class('bam-device-arrow')
                    content.append(arrow)
                    selector.set_child(content)
                    selector.set_tooltip_text(
                        'Alterar somente a ponte de monitoração BAM; não muda a saída padrão do sistema'
                        if kind == 'monitor' else
                        'Escolher o microfone principal padrão do sistema; aplicativos já abertos podem manter a fonte anterior')
                    pop = Gtk.Popover()
                    pop_body = vbox(8)
                    pop_body.add_css_class('bam-popover')
                    pop_body.set_size_request(300, -1)
                    pop_body.append(label('SAÍDAS DE MONITORAÇÃO' if kind == 'monitor'
                                          else 'MICROFONES', 'bam-popover-title'))
                    choices = vbox(5)
                    pop_body.append(choices)
                    detail = label('A seleção não altera a saída padrão do GNOME.'
                                   if kind == 'monitor' else
                                   'Esta escolha muda o microfone padrão de captura do sistema.',
                                   'bam-popover-desc')
                    detail.set_wrap(True)
                    pop_body.append(detail)
                    pop.set_child(pop_body)
                    pop.connect('notify::visible', self.on_device_popover_visible, kind)
                    selector.set_popover(pop)
                    self.device_popovers[kind] = pop
                    self.device_rows[kind] = choices
                    self.device_selectors[kind] = selector
                    selector.set_valign(Gtk.Align.CENTER)
                    board.attach(selector, 1, grid_row, 1, 1)
                    if kind == 'monitor':
                        self.master_device = device_label
                    else:
                        self.mic_device = device_label
                else:
                    fixed = hbox(8)
                    fixed.add_css_class('bam-device-fixed')
                    fixed.set_size_request(DEVICE_FIELD_WIDTH, DEVICE_FIELD_HEIGHT)
                    device_label = label(device, 'bam-device-name')
                    device_label.set_hexpand(True)
                    device_label.set_ellipsize(Pango.EllipsizeMode.END)
                    fixed.append(device_label)
                    copy_source = Gtk.Button()
                    copy_source.set_child(Gtk.Image.new_from_icon_name('edit-copy-symbolic'))
                    copy_source.add_css_class('bam-icon-button')
                    copy_source.set_valign(Gtk.Align.CENTER)
                    copy_source.set_tooltip_text('Copiar a fonte de captura para o OBS')
                    copy_source.connect('clicked', self.copy_obs_source)
                    fixed.append(copy_source)
                    fixed.set_tooltip_text('Fonte OBS: ' + bam_meters.OBS_STREAM_SOURCE)
                    self.stream_master_device = device_label
                    self.stream_device_field = fixed
                    fixed.set_valign(Gtk.Align.CENTER)
                    board.attach(fixed, 1, grid_row, 1, 1)

                level = SegmentedMeter('horizontal')
                level.set_size_request(120, 15)
                level.set_hexpand(True)
                level.set_valign(Gtk.Align.CENTER)
                level.set_tooltip_text('Pico PCM da entrada selecionada' if kind == 'microphone'
                                       else 'Pico real da saída Stream para o OBS em dBFS' if kind == 'stream' else 'Monitor direto: sem barramento de medição exclusivo')
                board.attach(level, 2, grid_row, 1, 1)
                self.output_meter_widgets.append(level)
                meter_label = label('— dBFS', 'bam-output-meter-db')
                meter_label.set_size_request(60, -1)
                meter_label.set_valign(Gtk.Align.CENTER)
                self.output_db_labels.append(meter_label)
                board.attach(meter_label, 3, grid_row, 1, 1)
                volume = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 1)
                volume.set_draw_value(False)
                volume.set_size_request(88, -1)
                volume.set_valign(Gtk.Align.CENTER)
                volume.set_sensitive(False)
                volume.add_css_class('bam-master-scale')
                self.output_master_scales.append(volume)
                board.attach(volume, 4, grid_row, 1, 1)
                value_label = label('—', 'bam-master-value')
                value_label.set_size_request(40, -1)
                value_label.set_valign(Gtk.Align.CENTER)
                board.attach(value_label, 5, grid_row, 1, 1)
                if kind == 'monitor':
                    volume.set_tooltip_text('Ganho da saída de monitoração; não altera Stream')
                    volume.connect('value-changed', self.on_master_move)
                    self.master_scale = volume
                    self.master_value = value_label
                elif kind == 'stream':
                    volume.set_tooltip_text('Master Stream: regula os ganhos das pontes diretas; fonte OBS disponível no botão copiar')
                    volume.connect('value-changed', self.on_stream_master_move)
                    self.stream_master_scale = volume
                    self.stream_master_value = value_label
                else:
                    volume.set_tooltip_text('Volume de captura do microfone selecionado no PipeWire; '
                                            'afeta apps que usam essa entrada, sem criar monitoração')
                    volume.connect('value-changed', self.on_mic_volume_move)
                    self.mic_scale = volume
                    self.mic_value = value_label
                self.master_meters[kind] = (level, meter_label)
                if index < 2:
                    separator = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
                    board.attach(separator, 0, grid_row + 1, 6, 1)
            outputs.append(board)
            # Pinned: outside the vertical INPUTS viewport, above the footer.
            root.append(outputs)

            foot = hbox(8)
            foot.add_css_class('bam-foot')
            self.feedback = label('Conectando à API local…', 'bam-foot-text')
            self.feedback.set_hexpand(True)
            self.feedback.set_ellipsize(Pango.EllipsizeMode.END)
            foot.append(self.feedback)
            self.meter_footer = label('Medidores: verificando…', 'bam-subtle')
            self.meter_footer.set_ellipsize(Pango.EllipsizeMode.END)
            self.meter_footer.set_max_width_chars(40)
            foot.append(self.meter_footer)
            # Footer and OUTPUTS remain visible while INPUTS scrolls.
            root.append(foot)

            self._workspace_width = None
            self._card_layout_signature = None
            GLib.idle_add(self.update_workspace_width)
            self.work(bam_output_devices.selected_microphone, self.refresh_microphone_display)

            self.connect('close-request', self.on_close)
            # One event subscription for the lifetime of the BAM window:
            # GNOME application scope + Pulse client/playback appearance.
            # No recurring app/process scans. Existing 2s STATUS poll stays.
            connection = app.get_dbus_connection()
            self.app_picker_events = app_events.AppEventWatcher(
                self.schedule_app_picker_discovery, GLib, Gio,
                connection=connection)
            self.app_picker_events.start()
            self.request_app_picker_discovery()  # initial catalog, once
            self.refresh()
            self.timer = GLib.timeout_add_seconds(2, self.tick)
            # Tie visualization to GNOME's actual frame clock, not to a 33ms
            # timeout competing with GLib idle callbacks / app-event updates.
            # Capture is continuous in independent background reader threads.
            self.meter_tick = self.add_tick_callback(self.on_meter_frame)
            # Layout changes do not send any audio commands.

        def commit_visual(self, data):
            data=visual.normalize(data)
            try:
                visual.save(data)
            except OSError as exc:
                self.notice('Falha ao salvar aparência: '+str(exc),error=True)
                return False
            appearance.update(data)
            self.style_provider.load_from_data(visual.stylesheet(data).encode())
            self.update_workspace_width(force=True)
            return True

        def choose_icon(self,key,parent):
            dialog=Gtk.Dialog(title='Ícone de '+key,transient_for=parent,modal=True)
            dialog.add_button('Cancelar',Gtk.ResponseType.CANCEL)
            dialog.add_button('Aplicar',Gtk.ResponseType.OK)
            box=dialog.get_content_area()
            box.set_spacing(10)
            apps=sorted(((info.get_name(),info.get_id()) for info in Gio.AppInfo.get_all()
                         if info.get_id() and info.get_icon()),key=lambda pair:pair[0].casefold())
            ids=['']+[identifier for _,identifier in apps]
            select=Gtk.DropDown.new_from_strings(['Automático']+[name[:32]+' · '+ident.removesuffix('.desktop')[:42] for name,ident in apps])
            select.set_enable_search(True)
            saved=appearance['icons'].get(key,'')
            select.set_selected(ids.index(saved) if saved in ids else 0)
            box.append(select)
            def finish(d,response):
                if response==Gtk.ResponseType.OK and select.get_selected()<len(ids):
                    chosen=ids[select.get_selected()]
                    new=dict(appearance['icons'])
                    if chosen:
                        new[key]=chosen
                    else:
                        new.pop(key,None)
                    if self.commit_visual(dict(appearance,icons=new)):
                        for card in self.cards.values():
                            if key in card.displayed_apps and card.key in self.channels:
                                card.displayed_apps=()
                                card.sync(self.channels[card.key])
                        self.refresh()
                        parent.close()
                d.destroy()
            dialog.connect('response',finish)
            dialog.present()

        def edit_visual(self,*_):
            dialog=Gtk.Dialog(title='Aparência', transient_for=self, modal=True)
            dialog.add_button('Cancelar',Gtk.ResponseType.CANCEL)
            dialog.add_button('Aplicar',Gtk.ResponseType.OK)
            box=dialog.get_content_area()
            box.set_spacing(12)
            for edge in ('top','start','bottom','end'):
                getattr(box,'set_margin_'+edge)(18)
            profiles={**visual.THEMES,**appearance['profiles']}
            names=list(profiles)
            picker=Gtk.DropDown.new_from_strings(names)
            picker.set_selected(names.index(appearance['selected']))
            box.append(label('Perfil de interface'))
            box.append(picker)
            fields=[]
            for title in ('Fundo','Cartões e cabeçalho','Destaque e faders'):
                row=hbox()
                heading=label(title)
                heading.set_hexpand(True)
                row.append(heading)
                button=swatch('#000000')
                fields.append(button)
                row.append(button)
                box.append(row)
            density=Gtk.DropDown.new_from_strings(list(visual.SIZES))
            box.append(label('Tamanho dos cartões'))
            box.append(density)
            entry=Gtk.Entry()
            entry.set_max_length(36)
            entry.set_placeholder_text('Nome para salvar um novo perfil')
            box.append(entry)
            error=label('')
            box.append(error)
            def populate(*_):
                name=names[picker.get_selected()]
                values=profiles[name]
                for field,value in zip(fields,values):
                    field.set_rgba(rgba(value))
                density.set_selected(visual.SIZES.index(values[3]))
                entry.set_text('' if name in visual.THEMES else name)
                error.set_text('')
            populate()
            picker.connect('notify::selected',populate)
            def finish(d,response):
                if response==Gtk.ResponseType.OK:
                    base=names[picker.get_selected()]
                    values=tuple(hex_color(field) for field in fields)+(visual.SIZES[density.get_selected()],)
                    name=entry.get_text().strip()
                    if not name and values!=profiles[base]:
                        name='Personalizado'
                        i=2
                        while name in profiles:
                            name=f'Personalizado {i}'
                            i+=1
                    extra=dict(appearance['profiles'])
                    if name:
                        if name in visual.THEMES or (name in extra and name!=base):
                            error.set_text('Escolha outro nome para o novo perfil.')
                            return
                        extra[name]=values
                    if not self.commit_visual(dict(appearance,selected=name or base,profiles=extra)):
                        return
                d.destroy()
            dialog.connect('response',finish)
            dialog.present()

        def switch_view(self,button,table):
            if not button.get_active() or self.table==table:
                return
            self.table=table
            self.page=0
            self.preferences['view']='table' if table else 'cards'
            self.persist_preferences()
            self.matrix_titles.set_visible(table)
            self.update_workspace_width(True)

        def step_page(self,delta):
            if not self.drag_active():
                self.page+=delta
                self.update_workspace_width(True)

        def place_cards(self, order):
            # Changing GridLayoutChild coordinates preserves the live GDK source.
            grid=self.strips_box
            layout_manager=grid.get_layout_manager()
            for index,key in enumerate(order):
                card=self.cards.get(key)
                if card is None or card.get_parent() is not grid:
                    continue
                child=layout_manager.get_layout_child(card)
                col,row=index%self.cols,index//self.cols
                if child.get_property('column')!=col:
                    child.set_property('column',col)
                if child.get_property('row')!=row:
                    child.set_property('row',row)

        def update_workspace_width(self,force=False):
            if self.closed or self.drag_active():
                return False
            width=self.viewport.get_width()
            height=self.viewport.get_height()
            if width<1 or height<1:
                return False
            keys=[k for k in self.visible_keys if k in self.cards]
            density=visual.palette(appearance)[3]
            signature=(width,height,tuple(keys),self.table,self.page,density,
                       tuple(len(self.cards[k].displayed_apps) for k in keys))
            if not force and signature==self._card_layout_signature:
                return False
            self._card_layout_signature=signature
            self._workspace_width=width
            compact=width<830
            self.meter_footer.set_visible(not compact)
            self.channel_count.set_visible(width>735)
            self.input_title.set_size_request(184 if compact else min(320,int(width*.26)),-1)
            for title in self.output_title_labels:
                title.set_size_request(82 if compact else 112,-1)
            for field in [*self.device_selectors.values(),self.stream_device_field]:
                field.set_size_request(142 if compact else DEVICE_FIELD_WIDTH,DEVICE_FIELD_HEIGHT)
            for caption in self.output_db_labels:
                caption.set_visible(not compact)
            for meter in self.output_meter_widgets:
                meter.set_size_request(55 if compact else 112,15)
            for slider in self.output_master_scales:
                slider.set_size_request(74 if compact else 100,-1)
            self.add_button.set_sensitive(len(self.channels)<MAX_CHANNELS)
            min_width={'Compacto':174,'Normal':194,'Amplo':220}[density]
            min_height=54 if self.table else {'Compacto':256,'Normal':280,'Amplo':310}[density]
            for key in keys:
                card=self.cards[key]
                card.set_visible(True)
                card.set_size_request(-1,-1)
                card.set_view(self.table,184 if compact else min(320,int(width*.26)))
                min_width=max(min_width,card.measure(Gtk.Orientation.HORIZONTAL,-1)[0])
                min_height=max(min_height,card.measure(Gtk.Orientation.VERTICAL,-1)[0])
            self.page,total,self.cols,rows,shown=layout.pages(
                keys,max(1,width-8),max(1,height-5),self.table,min_width,min_height,self.page)
            self.page_keys=shown
            self.page_capacity=self.cols*max(1,(height+1)//(min_height+6))
            for widget in (self.back,self.forward,self.page_label):
                widget.set_visible(total>1)
            self.back.set_sensitive(self.page>0)
            self.forward.set_sensitive(self.page+1<total)
            self.page_label.set_text(f'{self.page+1} / {total}')
            target_height=max(min_height,(height-5-6*(rows-1))//rows)
            target_height=min(72 if self.table else 720,target_height)
            for key in keys:
                card=self.cards[key]
                card.set_visible(key in shown)
                card.set_size_request(-1,target_height)
            self.place_cards(shown)
            return False

        def set_position(self,key,position,dialog):
            if key not in self.channel_order or self.drag_active():
                return
            self.channel_order.remove(key)
            self.channel_order.insert(position,key)
            self.page=position//max(1,getattr(self,'page_capacity',9))
            self.preferences['channel_order']=list(self.channel_order)
            self.persist_preferences()
            self.visible_keys=visible_channel_keys(self.channel_order,self.channels)
            self.rendered_page=None
            self.show_page()
            dialog.destroy()

        def show_inputs(self,*_):
            if self.entry_dialog:
                self.entry_dialog.present()
                return
            dlg=Gtk.Dialog(title='Entradas de áudio',transient_for=self,modal=True)
            self.entry_dialog=dlg
            dlg.set_default_size(600,390)
            dlg.add_button('Fechar',Gtk.ResponseType.CLOSE)
            area=dlg.get_content_area()
            area.set_spacing(10)
            for side in ('top','bottom','start','end'):
                getattr(area,'set_margin_'+side)(16)
            tip=label('Volume de captura para todos os aplicativos. Os medidores leem o sinal enquanto esta janela estiver aberta.')
            tip.set_wrap(True)
            tip.set_max_width_chars(60)
            area.append(tip)
            status=label('Consultando entradas…')
            status.set_ellipsize(Pango.EllipsizeMode.END)
            area.append(status)
            scroll=Gtk.ScrolledWindow()
            scroll.set_policy(Gtk.PolicyType.NEVER,Gtk.PolicyType.AUTOMATIC)
            scroll.set_vexpand(True)
            listing=vbox(9)
            scroll.set_child(listing)
            area.append(scroll)

            def cleanup(*_):
                if self.entry_dialog is dlg:
                    self.entry_dialog=None
                    for reader,meter in self.entry_readers.values():
                        reader.close()
                    self.entry_readers.clear()
                    if not self.closed:
                        self.work(bam_output_devices.selected_microphone,self.refresh_microphone_display)
                return False

            def add(name,description,gain):
                box=vbox(4)
                box.add_css_class('bam-channel')
                title=label(description,'bam-app-label')
                title.set_ellipsize(Pango.EllipsizeMode.END)
                title.set_tooltip_text(name)
                box.append(title)
                line=hbox()
                icon=Gtk.Image.new_from_icon_name('audio-input-microphone-symbolic')
                line.append(icon)
                scale=Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL,0,100,1)
                scale.set_draw_value(False)
                scale.set_hexpand(True)
                scale.set_value(gain)
                scale.add_css_class('bam-master-scale')
                line.append(scale)
                display=label(f'{gain}%','bam-number')
                display.set_size_request(48,-1)
                line.append(display)
                box.append(line)
                meter=SegmentedMeter('horizontal')
                box.append(meter)
                listing.append(box)
                reader=bam_microphone_meter.MicrophoneMeter()
                self.entry_readers[name]=(reader,meter)
                reader.start()
                reader.select(name)
                busy=False
                pending=None
                def send():
                    nonlocal busy,pending
                    if busy or pending is None or self.closed:
                        return
                    value,pending,busy=pending,None,True
                    self.work(lambda:bam_output_devices.set_capture_gain(name,value),done,realtime=True)
                def done(result):
                    nonlocal busy
                    busy=False
                    if pending is not None:
                        send()
                    elif self.entry_dialog is dlg:
                        if isinstance(result,Exception):
                            status.set_text('Falha ao ajustar a entrada. Reabra a janela para atualizar.')
                            scale.set_sensitive(False)
                        else:
                            display.set_text(f'{result}%')
                            if name==self.active_microphone_name:
                                self.sync_microphone_volume(name,result)
                    elif not self.closed:
                        self.work(bam_output_devices.selected_microphone,self.refresh_microphone_display)
                    return False
                def move(widget):
                    nonlocal pending
                    pending=round(widget.get_value())
                    display.set_text(f'{pending}%')
                    send()
                scale.connect('value-changed',move)
            def loaded(result):
                if self.entry_dialog is not dlg or self.closed:
                    return False
                if isinstance(result,Exception):
                    status.set_text(str(result))
                elif not result:
                    status.set_text('Nenhuma entrada física compatível encontrada.')
                else:
                    status.set_text('Entradas físicas disponíveis • '+str(len(result)))
                    for row in result:
                        add(*row)
                return False
            dlg.connect('close-request',cleanup)
            def close(dialog,*_):
                cleanup()
                dialog.destroy()
            dlg.connect('response',close)
            dlg.present()
            self.work(bam_output_devices.capture_cards,loaded)

        def on_meter_frame(self, _widget, _clock):
            size=(self.viewport.get_width(),self.viewport.get_height())
            if size!=self.viewport_size and not self.drag_active():
                self.viewport_size=size
                self.update_workspace_width()
            for reader,meter in self.entry_readers.values():
                meter.set_peak(reader.snapshot())
            return self.update_meters()

        def update_meters(self):
            if self.closed:
                return False
            values = self.meter_service.snapshot()
            values['microphone'] = self.mic_meter_service.snapshot()
            for bus, (meter, caption) in self.master_meters.items():
                peak = values.get(bus)
                meter.set_peak(peak)
                db = bam_meters.dbfs(peak)
                new_label = '— dBFS' if peak is None else ('−∞ dBFS' if db is None else f'{db:.0f} dBFS')
                if caption.get_text() != new_label:
                    caption.set_text(new_label)
            inputs = self.meter_service.channel_snapshot()
            for key in self.visible_keys:
                if key in self.cards:
                    self.cards[key].update_input_peak(inputs.get(key))
            # Avoid reallocating labels on every video-like meter frame.
            if getattr(self, '_last_meter_status', None) != self.meter_service.status:
                self._last_meter_status = self.meter_service.status
                self.meter_footer.set_text('Medidores: ' + self.meter_service.status)
            return True

        def notice(self, message, error=False):
            self.feedback.set_text(message)
            self.feedback.remove_css_class('bam-foot-error')
            if error:
                self.feedback.add_css_class('bam-foot-error')

        def is_linked(self, key):
            return bool(self.preferences['linked'].get(key, False))

        def get_link_ratio(self, key):
            values = self.preferences.get('link_ratios', {}).get(key)
            if (isinstance(values, list) and len(values) == 2 and
                    all(type(v) is int and 1 <= v <= 100 for v in values)):
                return tuple(values)
            return None

        def persist_preferences(self):
            # No fsync/JSON write on GTK's drawing/input thread. Coalesce
            # repeated reorder/link actions; copy state before worker starts.
            if self.save_timer is not None:
                GLib.source_remove(self.save_timer)
            self.save_timer = GLib.timeout_add(180, self._flush_preferences)

        def _flush_preferences(self):
            self.save_timer = None
            # Normalize on GTK thread (tiny, <=8 channels); disk on worker.
            snapshot = ui_preferences.normalize(self.preferences)
            try:
                self.settings_pool.submit(ui_preferences.save_preferences, snapshot)
            except RuntimeError:
                pass
            return False

        def save_link(self, key, enabled, ratio=None):
            if enabled:
                self.preferences['linked'][key] = True
                if ratio is not None:
                    self.preferences.setdefault('link_ratios', {})[key] = list(ratio)
            else:
                self.preferences['linked'].pop(key, None)
                self.preferences.setdefault('link_ratios', {}).pop(key, None)
            self.persist_preferences()

        def on_filter_toggle(self, button):
            self.preferences['only_active'] = bool(button.get_active())
            self.persist_preferences()
            self.show_page()
            self.refresh()

        def work(self, fn, callback, realtime=False, transfer=False, audit=False):
            def task():
                try:
                    result = fn()
                except Exception as exc:
                    result = exc
                GLib.idle_add(callback, result)
            try:
                (self.fader_pool if realtime else
                 self.transfer_pool if transfer else
                 self.audit_pool if audit else self.pool).submit(task)
            except RuntimeError:
                pass

        def tick(self):
            if self.closed:
                return False
            self.refresh()
            return True

        def schedule_gain_readback(self):
            """Coalesce confirmation reads; NEVER debounce real-time gain writes."""
            if not self.closed and self.gain_readback_timer is None:
                self.gain_readback_timer = GLib.timeout_add(160, self._gain_readback)

        def _gain_readback(self):
            self.gain_readback_timer = None
            if not self.closed:
                self.refresh()
            return False

        def refresh(self):
            if self.busy or self.closed:
                return
            self.busy = True
            self.work(self.load_display_state, self.render)

        def load_display_state(self):
            state = transport.snapshot()
            # Do not scan all running processes every status tick. Discovery
            # is driven by GNOME/Pulse application life-cycle events instead.
            try:
                master = transport.request('master_status')
            except transport.BAMError:
                master = None
            return state, master

        def refresh_microphone_display(self, result):
            if self.closed:
                return False
            if isinstance(result, Exception):
                if self.mic_device is not None:
                    self.mic_device.set_text('Microfone indisponível')
                    self.mic_device.set_tooltip_text(str(result)[:160])
                return False
            name = result.get('name') if isinstance(result, dict) else None
            description = result.get('description') if isinstance(result, dict) else None
            previous = self.active_microphone_name
            self.active_microphone_name = name
            if self.mic_device is not None:
                self.mic_device.set_text(description or 'Selecionar microfone')
                self.mic_device.set_tooltip_text(name or 'Nenhuma entrada física padrão')
            self.mic_meter_service.select(name)
            if name != previous:
                self.mic_volume_queued = None
                self.mic_volume_pending = False
                self.mic_guard = FaderConvergence()
                if self.mic_scale is not None:
                    self.mic_scale.set_sensitive(False)
                    self.mic_value.set_text('—')
            if name:
                self.work(lambda: bam_output_devices.read_microphone_volume(name),
                          lambda value: self.sync_microphone_volume(name, value))
            return False

        def on_device_popover_visible(self, popover, _param, kind):
            if not popover.get_visible() or self.closed:
                return
            rows = self.device_rows[kind]
            clear_box(rows)
            rows.append(label('Consultando dispositivos…', 'bam-subtle'))
            self.work(lambda: bam_output_devices.selected_devices(kind),
                      lambda result: self.render_device_choices(kind, result))

        def render_device_choices(self, kind, result):
            if self.closed:
                return False
            rows = self.device_rows[kind]
            clear_box(rows)
            if isinstance(result, Exception):
                rows.append(label('Falha na consulta: ' + str(result)[:110], 'bam-status-error'))
                return False
            if kind == 'microphone':
                self.refresh_microphone_display(result.get('selected', {}))
            items = result.get('items') if isinstance(result, dict) else []
            current = (self.active_monitor_name if kind == 'monitor'
                       else self.active_microphone_name)
            if kind == 'monitor':
                auto_button = Gtk.Button()
                auto_button.add_css_class('bam-small-button')
                auto_button.set_child(label(('● ' if self.active_monitor_mode == 'auto' else '○ ') +
                                            'Automático — saída padrão do sistema', 'bam-device-name'))
                auto_button.set_tooltip_text('Acompanha o dispositivo padrão atual, mesmo após reiniciar ou reconectar')
                auto_button.set_sensitive(not self.device_selection_busy)
                auto_button.connect('clicked', self.on_choose_device, kind, 'auto')
                rows.append(auto_button)
            if not items:
                rows.append(label('Nenhuma saída detectada no PipeWire', 'bam-subtle'))
                return False
            for item in items:
                name = item['name']
                active = name == current
                button = Gtk.Button()
                button.add_css_class('bam-small-button')
                choice = hbox(8)
                choice.append(label('●' if active else '○',
                                    'bam-status-good' if active else 'bam-subtle'))
                name_label = label(item['description'][:65], 'bam-device-name')
                name_label.set_hexpand(True)
                name_label.set_ellipsize(Pango.EllipsizeMode.END)
                choice.append(name_label)
                button.set_child(choice)
                button.set_tooltip_text(name)
                button.set_sensitive(not self.device_selection_busy)
                button.connect('clicked', self.on_choose_device, kind, name)
                rows.append(button)
            return False

        def on_choose_device(self, button, kind, name):
            if self.closed or self.device_selection_busy:
                return
            self.device_popovers[kind].popdown()
            self.device_selection_busy = True
            for selector in self.device_selectors.values():
                selector.set_sensitive(False)
            self.notice('Aplicando dispositivo selecionado…')

            def change():
                if kind == 'monitor':
                    return transport.request('monitor_output', name=name)['name']
                return bam_output_devices.select_primary_microphone(name)

            def finished(result):
                self.device_selection_busy = False
                if self.closed:
                    return False
                for selector in self.device_selectors.values():
                    selector.set_sensitive(True)
                if isinstance(result, Exception):
                    self.notice('Não foi possível trocar o dispositivo: ' + str(result), error=True)
                    return False
                if kind == 'microphone':
                    self.active_microphone_name = name
                    self.work(bam_output_devices.selected_microphone,
                              self.refresh_microphone_display)
                else:
                    self.active_monitor_name = result if isinstance(result,str) else name
                    self.active_monitor_mode = 'auto' if name == 'auto' else 'manual'
                    # The master status independently verifies physical routing.
                    self.refresh()
                self.notice('Dispositivo selecionado. Roteamento confirmado.'
                            if kind == 'monitor' else
                            'Microfone principal alterado; aplicativos ativos podem manter a entrada anterior.')
                return False

            def task():
                try:
                    result = change()
                except Exception as exc:
                    result = exc
                GLib.idle_add(finished, result)
            try:
                self.device_pool.submit(task)
            except RuntimeError:
                self.device_selection_busy = False

        def sync_microphone_volume(self, name, value):
            if self.closed or name != self.active_microphone_name:
                return False
            if isinstance(value, Exception):
                self.mic_scale.set_sensitive(False)
                self.mic_value.set_text('—')
                self.mic_scale.set_tooltip_text('Volume do microfone indisponível: ' + str(value)[:130])
                return False
            self.mic_scale.set_sensitive(True)
            self.mic_guard.reconcile({'volume': int(value)} if value is not None else {},
                in_flight=self.mic_volume_in_flight,
                queued=self.mic_volume_queued is not None)
            self.mic_volume_pending = bool(self.mic_guard.desired)
            if not self.mic_volume_pending and not self.mic_volume_in_flight:
                self.mic_volume_suppress = True
                try:
                    volume = max(0, min(100, int(value)))
                    self.mic_scale.set_value(volume)
                    self.mic_value.set_text(f'{volume}%')
                finally:
                    self.mic_volume_suppress = False
            return False

        def on_mic_volume_move(self, scale):
            if self.closed or self.mic_volume_suppress or not self.active_microphone_name:
                return
            volume = int(round(scale.get_value()))
            self.mic_value.set_text(f'{volume}%')
            self.mic_volume_pending = True
            self.mic_guard.edit({'volume': volume})
            self.mic_volume_queued = (self.active_microphone_name, volume)
            self.flush_microphone_volume()

        def flush_microphone_volume(self):
            # Latest-wins, background process, never waits in the GTK frame loop.
            if self.closed or self.mic_volume_in_flight or self.mic_volume_queued is None:
                return
            name, volume = self.mic_volume_queued
            self.mic_volume_queued = None
            self.mic_volume_in_flight = True
            issued = self.mic_guard.issue({'volume': volume})
            def completed(result):
                self.mic_volume_in_flight = False
                if self.closed:
                    return False
                self.mic_guard.reply({'volume': volume},
                                     not isinstance(result, Exception), issued)
                self.mic_volume_pending = bool(self.mic_guard.desired)
                if isinstance(result, Exception):
                    self.notice('Volume do microfone: ' + str(result), error=True)
                    if self.mic_volume_queued is not None:
                        self.flush_microphone_volume()
                    elif name == self.active_microphone_name:
                        self.work(lambda: bam_output_devices.read_microphone_volume(name),
                                  lambda value: self.sync_microphone_volume(name, value))
                elif self.mic_volume_queued is not None:
                    self.flush_microphone_volume()
                elif name == self.active_microphone_name:
                    self.sync_microphone_volume(name, result)
                return False
            self.work(lambda: bam_output_devices.set_microphone_volume(name, volume),
                      completed, realtime=True)

        def on_master_move(self, scale):
            if self.closed or self.master_suppress:
                return
            volume = int(round(scale.get_value()))
            self.master_value.set_text(f'{volume}%')
            self.master_pending = True
            self.master_guard.edit({'volume': volume})
            self.master_queued = volume
            self.flush_master()

        def flush_master(self):
            # Immediate, latest-wins dispatch, matching channel realtime faders.
            if self.closed or self.master_in_flight or self.master_queued is None:
                return
            volume = self.master_queued
            self.master_queued = None
            self.master_in_flight = True
            issued = self.master_guard.issue({'volume': volume})
            def completed(result):
                self.master_in_flight = False
                if self.closed:
                    return False
                self.master_guard.reply({'volume': volume},
                                        not isinstance(result, Exception), issued)
                self.master_pending = bool(self.master_guard.desired)
                if isinstance(result, Exception):
                    self.notice('Master Monitor: ' + str(result), error=True)
                    if self.master_queued is not None:
                        self.flush_master()
                    else:
                        self.refresh()
                elif self.master_queued is not None:
                    self.flush_master()
                else:
                    self.schedule_gain_readback()  # confirmation never blocks dragging
                return False
            self.work(lambda: transport.request('master_volume', bus='monitor', volume=volume),
                      completed, realtime=True)

        def copy_obs_source(self, _button):
            """Copy only the local virtual source name; no audio/API action."""
            try:
                display = self.get_display()
                if display is None:
                    raise RuntimeError('Área de transferência indisponível')
                display.get_clipboard().set_text(bam_meters.OBS_STREAM_SOURCE)
            except (AttributeError, RuntimeError, TypeError) as exc:
                self.notice('Não foi possível copiar a fonte OBS: ' + str(exc), error=True)
                return False
            self.notice('Fonte copiada: ' + bam_meters.OBS_STREAM_SOURCE)
            return False

        def on_stream_master_move(self, scale):
            if self.closed or self.stream_master_suppress:
                return
            volume = int(round(scale.get_value()))
            self.stream_master_value.set_text(f'{volume}%')
            self.stream_master_pending = True
            self.stream_master_guard.edit({'volume': volume})
            self.stream_master_queued = volume
            self.flush_stream_master()

        def flush_stream_master(self):
            if self.closed or self.stream_master_in_flight or self.stream_master_queued is None:
                return
            volume = self.stream_master_queued
            self.stream_master_queued = None
            self.stream_master_in_flight = True
            issued = self.stream_master_guard.issue({'volume': volume})
            def completed(result):
                self.stream_master_in_flight = False
                if self.closed:
                    return False
                self.stream_master_guard.reply({'volume': volume},
                                               not isinstance(result, Exception), issued)
                self.stream_master_pending = bool(self.stream_master_guard.desired)
                if isinstance(result, Exception):
                    self.notice('Master Stream: ' + str(result), error=True)
                    if self.stream_master_queued is not None:
                        self.flush_stream_master()
                    else:
                        self.refresh()
                elif self.stream_master_queued is not None:
                    self.flush_stream_master()
                else:
                    self.schedule_gain_readback()
                return False
            self.work(lambda: transport.request('master_volume', bus='stream', volume=volume),
                      completed, realtime=True)

        def sync_stream_master(self, state):
            self.stream_master_suppress = True
            try:
                if not isinstance(state, dict) or state.get('ready') is not True:
                    self.stream_master_scale.set_sensitive(False)
                    self.stream_master_value.set_text('—')
                    reason = state.get('reason', 'Ponte Stream Master não ativada') if isinstance(state, dict) else 'API indisponível'
                    self.stream_master_device.set_text('Preparando Stream Master')
                    self.stream_master_device.set_tooltip_text(str(reason)[:200])
                    self.stream_master_scale.set_tooltip_text(str(reason)[:200])
                    return
                self.stream_master_scale.set_sensitive(True)
                self.stream_master_scale.set_tooltip_text('Master Stream: regula os ganhos das pontes diretas enviadas ao OBS')
                self.stream_master_device.set_text('Stream Master → OBS')
                self.stream_master_device.set_tooltip_text(
                    'No OBS, capture a fonte ' + bam_meters.OBS_STREAM_SOURCE + '. O medidor Stream lê o sinal misturado real.')
                observed = max(0, min(100, int(state.get('volume', 100))))
                visible = self.stream_master_guard.reconcile({'volume': observed},
                    in_flight=self.stream_master_in_flight,
                    queued=self.stream_master_queued is not None)['volume']
                self.stream_master_pending = bool(self.stream_master_guard.desired)
                if not self.stream_master_pending:
                    set_value_if_changed(self.stream_master_scale, visible)
                    set_text_if_changed(self.stream_master_value, f'{visible}%')
            finally:
                self.stream_master_suppress = False

        def sync_master(self, master):
            self.master_suppress = True
            try:
                if not isinstance(master, dict) or master.get('ready') is not True:
                    self.master_scale.set_sensitive(False)
                    self.master_value.set_text('—')
                    self.active_monitor_name = None
                    self.meter_service.set_monitor_sink(None)
                    self.master_device.set_text('Saída indisponível')
                    self.master_device.set_tooltip_text('Selecione uma saída de monitoração na caixa')
                    return
                self.master_scale.set_sensitive(True)
                self.active_monitor_name = master.get('name')
                self.meter_service.set_monitor_sink(self.active_monitor_name)
                self.active_monitor_mode = master.get('mode') or 'manual'
                description = str(master.get('description') or master.get('name') or 'Saída Monitor')
                if master.get('fallback_active'):
                    description += ' (temporária)'
                set_text_if_changed(self.master_device, description)
                set_tooltip_if_changed(self.master_device, 'Destino Monitor atual: ' + str(master.get('name') or '?') +
                    (' | Saída preferida indisponível: ' + str(master.get('preferred_name'))
                     if master.get('fallback_active') else ''))
                observed = max(0, min(100, int(master.get('volume', 100))))
                visible = self.master_guard.reconcile({'volume': observed},
                    in_flight=self.master_in_flight,
                    queued=self.master_queued is not None)['volume']
                self.master_pending = bool(self.master_guard.desired)
                if not self.master_pending:
                    set_value_if_changed(self.master_scale, visible)
                    set_text_if_changed(self.master_value, f'{visible}%')
            finally:
                self.master_suppress = False

        def render(self, result):
            self.busy = False
            if self.closed:
                return False
            if self.drag_active():
                # A status reply can change row/icon widgets; defer until the
                # gesture finishes. Peak drawings remain frame-clock driven.
                self.deferred_render = result
                return False
            if isinstance(result, Exception):
                self.connected = False
                self.connection.set_text('API OFFLINE')
                self.connection.remove_css_class('bam-online')
                self.connection.add_css_class('bam-offline')
                self.notice('Falha de conexão: ' + str(result), error=True)
                return False
            if not self.connected:
                self.notice('API conectada. Configurações de canais carregadas.')
                self.connected = True
            status, master = result
            self.sync_master(master)
            self.sync_stream_master(master.get('stream') if isinstance(master, dict) else None)
            service = str(status.get('service', 'unknown'))
            set_text_if_changed(self.connection, '● MOTOR ATIVO' if service == 'active' else '● MOTOR INATIVO')
            set_class_if_changed(self.connection, 'bam-online', service == 'active')
            set_class_if_changed(self.connection, 'bam-offline', service != 'active')
            if status.get('audio_error'):
                self.notice('Atenção: ' + str(status['audio_error'])[:220], error=True)
            channels = ordered_channels(status.get('channels', []))
            self.authoritative_channels = {c['app']: c for c in channels}
            # Retire preview only after the API acknowledged the saved
            # association AND a fresh status includes that ownership.
            # The visual icon represents configuration, not audio arrival.
            # Route verification is separately reported in the audit lane.
            for member, destination in list(self.transfer_preview.items()):
                current = self.authoritative_channels.get(destination, {})
                if (member in self.transfer_saved and
                        member in channel_apps(current)):
                    self.transfer_preview.pop(member, None)
                    self.transfer_saved.discard(member)
            self.channels = project_associations(self.authoritative_channels,
                                                 self.transfer_preview)
            set_text_if_changed(self.channel_count, f'{len(channels)}/9 CANAIS')
            for key in list(self.cards):
                if key not in self.channels:
                    card = self.cards.pop(key)
                    card.cancel()
                    parent = card.get_parent()
                    if parent is not None:
                        parent.remove(card)
                    self.rendered_page = None
            # Always restore the user-defined order, never sort by online/
            # offline status and never reset order during a poll.
            self.channel_order = reconcile_order(
                self.preferences.get('channel_order', []),list(self.channels))
            for entry in channels:
                key = entry['app']
                if key not in self.cards:
                    self.cards[key] = ChannelStrip(self, self.channels[key])
                else:
                    # Render the projected association, not stale raw status.
                    self.cards[key].sync(self.channels[key])
                if key not in self.channel_order:
                    self.channel_order.append(key)
            self.visible_keys = visible_channel_keys(self.channel_order, self.channels)
            self.show_page()
            self.update_workspace_width()
            self.refresh_app_picker()
            self.refresh_discovery()
            return False

        def trace_dnd(self, event, **data):
            """Opt-in actionable diagnostics for Bazzite, never disk logging."""
            if os.environ.get('BAM_DND_TRACE') == '1':
                details = ' '.join(f'{key}={value}' for key, value in data.items())
                print(f'[BAM DND] {event} {details}'.rstrip(), file=sys.stderr, flush=True)

        def drag_active(self):
            return self.channel_drag.source is not None or self.app_drag_count > 0

        def begin_app_drag(self):
            self.app_drag_count += 1

        def end_app_drag(self):
            if self.app_drag_count:
                self.app_drag_count -= 1
            self.schedule_post_drag_refresh()

        def schedule_post_drag_refresh(self):
            if self.drag_active() or self.closed or self.post_drag_source is not None:
                return
            # Never rebuild GTK children inside the GDK drag-end stack.
            self.post_drag_source = GLib.idle_add(self.flush_post_drag_refresh)

        def flush_post_drag_refresh(self):
            self.post_drag_source = None
            if self.closed or self.drag_active():
                return False
            state = self.deferred_render
            self.deferred_render = None
            if state is not None:
                self.render(state)
            elif self.transfer_preview:
                self.paint_transfer_preview()
            self.update_workspace_width(force=True)
            if self.deferred_catalog:
                self.deferred_catalog = False
                self.refresh_app_picker()
            return False

        def begin_card_drag(self, source):
            if source not in self.channels or not self.channel_drag.begin(self.channel_order, source):
                return
            card = self.cards.get(source)
            if card is not None:
                card.add_css_class('bam-drag-moving')

        def preview_card_hover(self, target, x, width):
            drag = self.channel_drag
            if (drag.source is None or target not in self.channels
                    or target not in self.visible_keys):
                return
            order = drag.hover(target, x < max(1, width) / 2)
            if order is not None:
                self._drag_pending_order = order
                if self._drag_reorder_timer is None:
                    self._drag_reorder_timer = GLib.timeout_add(33,self._flush_drag_reorder)

        def _flush_drag_reorder(self):
            self._drag_reorder_timer = None
            if self.channel_drag.source is not None and self._drag_pending_order is not None:
                self._move_dragged_card(self._drag_pending_order)
            self._drag_pending_order = None
            return False

        def _move_dragged_card(self,order):
            self.place_cards([k for k in order if k in self.page_keys])

        def _commit_card_drag(self):
            if self._drag_reorder_timer is not None:
                GLib.source_remove(self._drag_reorder_timer)
                self._drag_reorder_timer = None
                self._flush_drag_reorder()
            if self.channel_drag.source is None:
                return False
            final = self.channel_drag.commit()
            if final is None:
                return False
            if final != self.channel_order:
                self.channel_order = final
                self.preferences['channel_order'] = list(final)
                self.persist_preferences()
                self.visible_keys = visible_channel_keys(final, self.channels)
                # The widgets already appear in the new order; no reparent.
                self.rendered_page = (tuple(self.visible_keys),
                                      len(self.channels) < MAX_CHANNELS)
            return True

        def end_card_drag(self, source):
            if self._drag_reorder_timer is not None:
                GLib.source_remove(self._drag_reorder_timer)
                self._drag_reorder_timer = None
            self._drag_pending_order = None
            if self.channel_drag.source != source:
                return
            card = self.cards.get(source)
            if card is not None:
                card.remove_css_class('bam-drag-moving')
            committed = self.channel_drag.committed
            order = self.channel_drag.end()
            if not committed and order is not None:
                # Escape / rejected drop: restore the previous visual order.
                self._restore_card_order(order)
            self.schedule_post_drag_refresh()

        def _restore_card_order(self,order):
            self.place_cards([k for k in order if k in self.page_keys])

        def on_strip_drop(self, _target, text, x, y):
            payload = parse_payload(text)
            if payload is None:
                return False
            if payload[0] == 'app':
                # Fallback: the horizontal strip can receive the drop when
                # a GTK child widget (such as a fader) is under the cursor.
                # Require the pointer to be over a real channel, never a gap.
                picked = self.strips_box.pick(x, y, Gtk.PickFlags.DEFAULT)
                while picked is not None and picked is not self.strips_box:
                    if isinstance(picked, ChannelStrip):
                        self.trace_dnd('strip-app-drop', app=payload[1], channel=picked.key)
                        return self.handle_card_drop(text, picked.key, x, picked.get_width())
                    picked = picked.get_parent()
                self.trace_dnd('strip-app-drop-no-channel', app=payload[1])
                return False
            if payload[0] != 'channel' or payload[1] != self.channel_drag.source:
                return False
            return self._commit_card_drag()

        def handle_card_drop(self, text, target, x, width):
            payload = parse_payload(text)
            if payload is None or target not in self.channels:
                return False
            kind, source = payload
            if kind == 'channel':
                if source not in self.channels or self.channel_drag.source != source:
                    return False
                # A live-reordered card may now be UNDER the pointer. Dropping
                # on itself must commit the preview rather than snap it back.
                if source != target:
                    self.preview_card_hover(target, x, width)
                return self._commit_card_drag()
            if kind == 'app':
                return self.request_app_transfer(source, target)
            return False

        def paint_transfer_preview(self):
            """Move icons immediately; keep audio routing independently verified."""
            if self.closed:
                return False
            if self.drag_active():
                self.schedule_post_drag_refresh()
                return False
            self.channels = project_associations(self.authoritative_channels,
                                                 self.transfer_preview)
            for key, card in self.cards.items():
                if key in self.channels:
                    card.sync(self.channels[key])
            return False

        def begin_transfer_preview(self, source, target):
            self.transfer_saved.discard(source)
            self.transfer_preview[source] = target
            self.transfer_started[source] = time.perf_counter()
            if self.drag_active():
                self.schedule_post_drag_refresh()
            else:
                self.paint_transfer_preview()

        def cancel_transfer_preview(self, source):
            self.transfer_saved.discard(source)
            self.transfer_preview.pop(source, None)
            self.transfer_started.pop(source, None)
            if not self.drag_active():
                self.paint_transfer_preview()
            self.refresh()

        def request_app_transfer(self, source, target, force=False):
            """The same guarded transfer path for drag/drop and the app picker.

            Inactive channel profiles have no PipeWire output. Do not silently
            save an app into a destination that cannot receive its audio.
            """
            if target not in self.channels:
                return False
            pair = (source, target)
            if any(app == source for app, _dest in self.app_assign_pending):
                # A rapid follow-up replaces the pending destination. Update
                # the optimistic icon immediately, but execute only ONE later
                # transfer when the in-flight API call completes.
                self.app_assign_latest[source] = target
                self.transfer_audit_tokens.pop(source, None)
                self.begin_transfer_preview(source, target)
                self.trace_dnd('transfer-queued-latest', app=source, channel=target)
                return True
            if source in self.transfer_preview and self.transfer_preview[source] != target:
                # Only discard a preview for a *different* destination.
                self.cancel_transfer_preview(source)
            # Projected icons are not the authoritative saved routing: a
            # queued move could otherwise be rejected because its icon was
            # already shown at the desired destination.
            if not force and source in channel_apps(self.authoritative_channels.get(target)):
                self.trace_dnd('app-already-on-target', app=source, channel=target)
                return False
            self.app_assign_pending.add(pair)
            self.trace_dnd('app-drop-accepted', app=source, channel=target)
            if not self.channels[target].get('enabled', True):
                self.confirm_activation_for_transfer(source, target)
            else:
                self.begin_transfer_preview(source, target)
                self.submit_app_transfer(source, target)
            return True

        def confirm_activation_for_transfer(self, source, target):
            """Activation is an explicit user decision, never an implicit DnD side effect."""
            dialog = Gtk.Dialog(title='Ativar saída para transferir áudio?',
                                transient_for=self, modal=True)
            dialog.add_button('Cancelar', Gtk.ResponseType.CANCEL)
            dialog.add_button('Ativar e mover', Gtk.ResponseType.ACCEPT)
            area = dialog.get_content_area()
            area.set_margin_start(18)
            area.set_margin_end(18)
            area.set_margin_top(16)
            area.set_margin_bottom(16)
            explanation = label(
                'O canal ' + str(self.channels[target].get('name') or target) +
                ' está inativo. Assim, o aplicativo pode aparecer neste cartão, '
                'mas seu áudio não será transferido. Ative a saída antes de mover '
                'o aplicativo. A ativação cria as conexões Monitor e Stream.',
                'bam-dialog-copy')
            explanation.set_wrap(True)
            explanation.set_max_width_chars(55)
            area.append(explanation)

            def answered(dlg, response):
                dlg.destroy()
                if self.closed or response != Gtk.ResponseType.ACCEPT:
                    self.app_assign_pending.discard((source, target))
                    self.trace_dnd('app-transfer-activation-cancelled',
                                   app=source, channel=target)
                    return
                self.trace_dnd('app-transfer-activation-requested',
                               app=source, channel=target)

                def activated(result):
                    if isinstance(result, Exception):
                        self.app_assign_pending.discard((source, target))
                        return
                    self.begin_transfer_preview(source, target)
                    self.submit_app_transfer(source, target, newly_activated=True)

                self.mutate('configure', app=target, enabled=True, callback=activated)

            dialog.connect('response', answered)
            dialog.present()

        def submit_app_transfer(self, source, target, newly_activated=False):
            def completed(result):
                self.app_assign_pending.discard((source, target))
                latest = self.app_assign_latest.pop(source, None)
                self.trace_dnd(
                    'app-assign-reply', app=source, channel=target,
                    outcome='error:' + str(result) if isinstance(result, Exception)
                    else 'saved:' + str(result.get('previous_channel', '?')) if isinstance(result, dict)
                    else 'invalid-reply:' + repr(result))
                if latest and latest != target and not self.closed:
                    # This reply was superseded while the command was running.
                    # Do not flash an obsolete failure or roll the icon back.
                    # The next API write starts on the next GTK idle iteration,
                    # after the first transfer has completely finished.
                    self.transfer_audit_tokens.pop(source, None)
                    def apply_latest_once():
                        # GLib idle callbacks returning True run repeatedly.
                        # request_app_transfer() returns True for accepted
                        # commands, so NEVER pass it directly to idle_add.
                        if not self.closed:
                            self.request_app_transfer(source, latest, force=True)
                        return False
                    GLib.idle_add(apply_latest_once)
                    return True  # handled: skip mutate()'s stale notice/refresh
                if isinstance(result, Exception):
                    self.cancel_transfer_preview(source)
                    self.notice('Associação não aplicada: ' + str(result), error=True)
                    return True  # error already reported; cancel also refreshes
                if isinstance(result, dict) and not self.closed:
                    # The API accepted the association, but older status polls
                    # may still be in flight. Retire preview only when a fresh
                    # status confirms ownership; sound confirmation stays separate.
                    self.transfer_saved.add(source)
                    self.refresh()
                    # No fixed 6.5s delay: the engine is now woken when the
                    # ownership config is atomically replaced. Check only
                    # after a user-initiated transfer, with bounded retries.
                    previous = self.transfer_audit_tokens.get(source, (None, 0))
                    token = previous[1] + 1
                    self.transfer_audit_tokens[source] = (target, token)
                    first_ms = 180 if newly_activated else 90
                    GLib.timeout_add(first_ms, self.verify_app_transfer,
                                     source, target, token, 0)
                return False

            # Dedicated worker prevents a slow status scan from delaying the
            # user-command API write. A successful reply means association was
            # stored, NOT that PipeWire already moved the stream.
            self.mutate('assign_app', app=target, member=source,
                        callback=completed, transfer=True)

        def verify_app_transfer(self, member, destination, token, attempt=0):
            # Bounded, read-only route check for THIS drag, not discovery or a
            # perpetual status poll. Never report audio routed from a config
            # save alone; use the engine's current physical sink observation.
            if (self.closed or self.transfer_audit_tokens.get(member) !=
                    (destination, token)):
                return False
            delays = (140, 230, 350, 550, 850, 1300, 2100)

            def completed(result):
                if (self.closed or self.transfer_audit_tokens.get(member) !=
                        (destination, token)):
                    return False
                observed = 0
                routed = 0
                if isinstance(result, Exception):
                    self.trace_dnd('app-route-unverified', app=member, reason=str(result))
                else:
                    channels = {c.get('app'): c for c in result.get('channels', [])}
                    channel = channels.get(destination)
                    if not channel or member not in channel_apps(channel):
                        # A different edit may have changed ownership again.
                        self.transfer_audit_tokens.pop(member, None)
                        return False
                    details = channel.get('route_details', {}).get(member, {})
                    observed = details.get('observed', channel.get('observed_streams', 0))
                    routed = details.get('routed', channel.get('routed_streams', 0))
                    intercepted = details.get('easyeffects', 0)
                    self.trace_dnd('app-route-check', app=member,
                                   destination=destination, attempt=attempt,
                                   streams=observed, routed=routed)
                    if observed and routed == observed:
                        self.transfer_audit_tokens.pop(member, None)
                        # The icon already follows the saved association;
                        # do not equate visual movement with audio routing.
                        start = self.transfer_started.pop(member, None)
                        if start is not None:
                            self.trace_dnd('app-route-latency', app=member,
                                           milliseconds=round((time.perf_counter()-start)*1000))
                        self.notice('Associação e roteamento de áudio confirmados.')
                        self.refresh()
                        return False
                if attempt < len(delays):
                    GLib.timeout_add(delays[attempt], self.verify_app_transfer,
                                     member, destination, token, attempt + 1)
                else:
                    self.transfer_audit_tokens.pop(member, None)
                    self.transfer_started.pop(member, None)
                    # Keep the configuration-consistent icon in its requested
                    # card; do not visually revert an accepted API write.
                    # The next route check or explicit refresh can retry audio.
                    if observed and routed < observed:
                        if intercepted:
                            self.notice('EasyEffects está capturando este app. Exclua-o do processamento de saída e refaça a associação.', error=True)
                        else:
                            self.notice('Associação salva, mas o áudio ainda não chegou ao novo canal. '
                                        'Consulte o diagnóstico de roteamento.', error=True)
                    elif isinstance(result, Exception):
                        self.notice('Não foi possível confirmar a rota de áudio. '
                                    'Consulte o diagnóstico de roteamento.', error=True)
                    # No live stream => don't claim audio was routed.
                return False

            self.work(transport.snapshot, completed, audit=True)
            return False

        def refresh_discovery(self):
            """The add-output action is independent of app discovery."""
            fingerprint = len(self.channels)
            if fingerprint == self.discovery_signature:
                return
            self.discovery_signature = fingerprint
            clear_box(self.new_list)
            if len(self.channels) >= MAX_CHANNELS:
                self.new_list.append(label('Nove saídas existentes. Remova uma antes de criar outra.', 'bam-popover-desc'))
                return
            create = Gtk.Button(label='+ Criar saída vazia…')
            create.add_css_class('bam-small-button')
            create.connect('clicked', lambda *_: self.add_channel())
            self.new_list.append(create)
            self.new_list.append(label('Depois escolha os apps em cada cartão. '                                        'Uma saída pode ficar vazia.', 'bam-popover-desc'))

        def add_channel(self):
            self.add_button.popdown()
            if len(self.channels) >= MAX_CHANNELS:
                self.notice('Limite de nove cartões atingido.', error=True)
                return
            dialog = Gtk.Dialog(title='Criar cartão BAM', transient_for=self, modal=True)
            dialog.add_button('Cancelar', Gtk.ResponseType.CANCEL)
            dialog.add_button('Criar cartão', Gtk.ResponseType.ACCEPT)
            box = dialog.get_content_area()
            box.set_spacing(10)
            for side in ('start', 'end', 'top', 'bottom'):
                getattr(box, 'set_margin_' + side)(16)
            box.append(label('NOME DO CARTÃO', 'bam-popover-title'))
            hint = label('O canal será cadastrado inativo, sem alterar o áudio que já está tocando.', 'bam-popover-desc')
            hint.set_wrap(True)
            hint.set_max_width_chars(48)
            box.append(hint)
            entry = Gtk.Entry()
            entry.set_text('Novo canal')
            entry.set_max_length(64)
            entry.add_css_class('bam-input')
            box.append(entry)
            def answered(_dialog, response):
                name = entry.get_text().strip()
                dialog.destroy()
                if response == Gtk.ResponseType.ACCEPT:
                    if not name:
                        self.notice('Informe um nome para a saída.', error=True)
                    else:
                        self.mutate('create_output', name=name)
            dialog.connect('response', answered)
            dialog.present()

        def mutate_fader(self, callback=None, **fields):
            # No banner updates, forced refresh, timeouts or status/discovery
            # requests in the realtime gain path.
            def completed(result):
                if self.closed:
                    return False
                if isinstance(result, Exception):
                    reason = 'Falha ao ajustar fader: ' + str(result)
                elif isinstance(result, dict) and not result.get('applied', False):
                    reason = 'Ponte indisponível; alteração pendente.'
                else:
                    reason = None
                # A failed bridge must be visible, but hundreds of repeated
                # messages during one gesture can starve GTK input updates.
                if reason:
                    now = time.monotonic()
                    if now - self.fader_notice_at.get(reason, -100.0) >= 3.0:
                        self.fader_notice_at[reason] = now
                        self.notice(reason, error=True)
                if callback is not None:
                    callback(result)
                return False
            self.work(lambda: transport.request('configure', **fields), completed, realtime=True)

        def mutate(self, operation, callback=None, transfer=False, **fields):
            self.notice('Salvando configuração…')
            def completed(result):
                if self.closed:
                    return False
                handled = callback(result) if callback is not None else False
                if transfer and handled is True:
                    # A newer drag superseded this API reply; the next move
                    # is already scheduled. No obsolete error or refresh.
                    return False
                if isinstance(result, Exception):
                    self.notice('Falha: ' + str(result), error=True)
                else:
                    if operation == 'create_output':
                        self.notice('Canal cadastrado sem modificar o áudio. Ative-o pelo menu do cartão.')
                    else:
                        self.notice('Volume aplicado ao canal virtual.' if isinstance(result, dict) and result.get('applied') else 'Alteração registrada.')
                self.refresh()
                # User actions can move a live sink-input without creating a
                # new stream. Re-read destinations once; never poll during drag.
                self.request_app_picker_discovery()
                return False
            self.work(lambda: transport.request(operation, **fields), completed,
                      transfer=transfer)

        def set_channel_enabled(self, key, enabled, owner):
            if not enabled:
                owner.destroy()
                self.mutate('configure', app=key, enabled=False)
                return
            confirm = Gtk.Dialog(title='Ativar roteamento de áudio?', transient_for=self, modal=True)
            confirm.add_button('Cancelar', Gtk.ResponseType.CANCEL)
            confirm.add_button('Ativar canal', Gtk.ResponseType.ACCEPT)
            area = confirm.get_content_area()
            area.set_margin_start(20)
            area.set_margin_end(20)
            area.set_margin_top(18)
            area.set_margin_bottom(18)
            warning = label('A ativação usa saídas virtuais já existentes; nenhum novo canal é criado. '
                            'Um canal novo permanece desativado até esta confirmação.',
                            'bam-dialog-copy')
            warning.set_wrap(True)
            warning.set_max_width_chars(55)
            area.append(warning)
            def answered(_dialog, response):
                confirm.destroy()
                if response == Gtk.ResponseType.ACCEPT:
                    owner.destroy()
                    self.mutate('configure', app=key, enabled=True)
                else:
                    self.refresh()
            confirm.connect('response', answered)
            confirm.present()

        def refresh_app_picker(self, force=False):
            """Update an open selector only when its visible content changes.

            Never block GTK, rebuild the mixer cards, or alter channel routes.
            """
            picker = self.app_picker
            if picker is None or self.closed:
                return
            if self.drag_active():
                self.deferred_catalog = True
                return
            query = picker['search'].get_text()
            rows = app_picker_model.candidate_rows(
                self.discovered, self.channels, picker['channel'], query)
            if picker.get('query')!=query:
                picker['page']=0
                picker['query']=query
            size=picker['limit']
            total=max(1,(len(rows)+size-1)//size)
            page=picker['page']=min(max(0,picker['page']),total-1)
            signature = (picker['channel'],rows,page,size)
            if signature == picker.get('signature') and not force:
                return
            picker['signature'] = signature
            # Preserve scroll position when a newly opened application appears.
            adjustment = picker['scroll'].get_vadjustment()
            previous = adjustment.get_value()
            listing = picker['listing']
            clear_box(listing)
            if not rows:
                listing.append(label(
                    'Nenhum aplicativo corresponde à busca.' if query.strip()
                    else 'Nenhum aplicativo detectado. Abra um programa para adicioná-lo.',
                    'bam-popover-desc'))
            picker['prev'].set_sensitive(page>0)
            picker['next'].set_sensitive(page+1<total)
            picker['pages'].set_text(f'{page+1} / {total}')
            for app, title, activity, origin in rows[page*size:(page+1)*size]:
                line = hbox(8)
                line.append(icon_for_app(app))
                names = vbox(2)
                names.set_hexpand(True)
                for text,style in ((title,'bam-app-label'),(activity+(' · '+origin if origin else ''),'bam-app-id')):
                    caption=label(text,style)
                    caption.set_ellipsize(Pango.EllipsizeMode.END)
                    caption.set_tooltip_text(text)
                    names.append(caption)
                line.append(names)
                button = Gtk.Button(label='Mover' if origin else 'Associar')
                button.add_css_class('bam-small-button')
                destination = picker['channel']
                dialog = picker['dialog']
                owner = picker['owner']
                def selected(_button, key=app, dest=destination,
                             dialog=dialog, owner=owner):
                    dialog.response(Gtk.ResponseType.CLOSE)
                    if owner is not None: owner.destroy()
                    self.request_app_transfer(key, dest)
                button.connect('clicked', selected)
                line.append(button)
                listing.append(line)
            picker['count'].set_text(f'{len(rows)} aplicativo(s) disponível(is)')
            # GTK recalculates scrollbar upper bound after this idle cycle.
            def restore_scroll():
                if self.app_picker is picker and not self.closed:
                    end=max(0., adjustment.get_upper()-adjustment.get_page_size())
                    adjustment.set_value(min(previous,end))
                return False
            GLib.idle_add(restore_scroll)

        def request_app_picker_discovery(self):
            """Refresh on a GUI/Pulse application life-cycle event, not a timer.

            A single background request may be in flight. UI rendering and
            audio-control workers stay independent from this event lane.
            """
            if self.closed:
                return False
            if self.app_picker_inflight:
                self.app_picker_dirty = True
                return False
            self.app_picker_inflight=True
            def task():
                try:
                    discovered=transport.discover()
                except Exception as exc:
                    discovered=exc
                GLib.idle_add(deliver,discovered)
            def deliver(result):
                self.app_picker_inflight=False
                if self.closed:
                    return False
                if isinstance(result,dict):
                    # Reading new catalog data is independent of channel routing.
                    self.discovered = result
                    # The per-channel capture is now bound directly to the
                    # persistent output sink, not the playback catalog. Never
                    # call show_page/reparent any card on an app event.
                    if self.drag_active():
                        self.deferred_catalog = True
                    else:
                        self.refresh_app_picker()
                if self.app_picker_dirty:
                    self.app_picker_dirty=False
                    self.request_app_picker_discovery()
                return False
            try:
                self.app_picker_pool.submit(task)
            except RuntimeError:
                self.app_picker_inflight=False
            return True

        def schedule_app_picker_discovery(self):
            """Coalesce bursts of stream/client and GNOME application events."""
            if self.closed or self.app_picker_event_timer is not None:
                return
            self.app_picker_event_timer = GLib.timeout_add(45, self._app_picker_event_flush)

        def _app_picker_event_flush(self):
            self.app_picker_event_timer = None
            if not self.closed:
                self.request_app_picker_discovery()
            return False

        def request_select_apps(self, channel, owner):
            """Searchable, live app picker; never a primary/secondary app model."""
            current=set(channel_apps(self.channels.get(channel,{})))
            if len(current)>=8:
                self.notice('Esta saída já contém oito aplicativos.',error=True)
                return
            if self.app_picker is not None:
                self.app_picker['dialog'].present()
                return
            dialog=Gtk.Dialog(title='Aplicativos do canal',transient_for=owner or self,modal=True)
            dialog.set_default_size(740,570)
            dialog.set_resizable(True)
            dialog.add_css_class('bam-channel-dialog')
            dialog.add_button('Fechar',Gtk.ResponseType.CLOSE)
            area=dialog.get_content_area()
            area.set_spacing(9)
            for side in ('start','end','top','bottom'):
                getattr(area,'set_margin_'+side)(16)
            target=self.channels.get(channel,{}).get('name',channel)
            heading=label(target,'bam-popover-title')
            heading.set_ellipsize(Pango.EllipsizeMode.END)
            area.append(heading)
            description=label('Busque aplicativos abertos ou salvos. Se um programa estiver em '
                'outra saída, Mover transfere sua associação para este canal.',
                'bam-dialog-copy')
            description.set_wrap(True)
            description.set_max_width_chars(54)
            area.append(description)
            search=Gtk.SearchEntry()
            search.set_placeholder_text('Buscar por nome ou identificador…')
            search.add_css_class('bam-input')
            area.append(search)
            count=label('Consultando aplicativos…','bam-subtle')
            controls=hbox(6)
            count.set_hexpand(True)
            controls.append(count)
            prev=icon_button('go-previous-symbolic','Aplicativos anteriores')
            nxt=icon_button('go-next-symbolic','Próximos aplicativos')
            pages=label('','bam-popover-desc')
            for widget in (prev,pages,nxt):
                controls.append(widget)
            area.append(controls)
            scroll=Gtk.ScrolledWindow()
            scroll.set_min_content_height(160)
            scroll.set_vexpand(True)
            scroll.set_min_content_width(390)
            scroll.set_policy(Gtk.PolicyType.NEVER,Gtk.PolicyType.AUTOMATIC)
            listing=vbox(5)
            scroll.set_child(listing)
            area.append(scroll)
            context={'dialog':dialog,'channel':channel,'owner':owner,
                     'search':search,'listing':listing,'scroll':scroll,
                     'count':count,'signature':None,'page':0,'limit':6,
                     'prev':prev,'next':nxt,'pages':pages}
            self.app_picker=context
            def turn(_button,step):
                context['page']+=step
                self.refresh_app_picker()
            prev.connect('clicked',turn,-1)
            nxt.connect('clicked',turn,1)
            def fit(_widget,_clock):
                if self.app_picker is not context:
                    return False
                height=scroll.get_height()
                if height>0:
                    limit=max(1,(height+4)//51)
                    if limit!=context['limit']:
                        context['page']=context['page']*context['limit']//limit
                        context['limit']=limit
                        self.refresh_app_picker()
                return True
            scroll.add_tick_callback(fit)
            search.connect('search-changed',lambda *_:self.refresh_app_picker())
            def cleanup(*_):
                if self.app_picker is context:
                    self.app_picker=None
            def on_picker_close(_dialog):
                cleanup()
                return False
            def on_picker_response(dlg,_response):
                cleanup()
                dlg.destroy()
            dialog.connect('close-request',on_picker_close)
            dialog.connect('response',on_picker_response)
            self.refresh_app_picker(force=True)
            dialog.present()
            search.grab_focus()
            # Refresh once when opening the picker; subsequent catalog
            # updates are triggered only by app/client life-cycle events.
            self.request_app_picker_discovery()

        def request_remove_app(self, channel, member, owner):
            """Any app can leave, including the old first member.

            If it is currently playing, the engine reconciles the live
            route to the original physical device on its next pass.
            """
            dialog = Gtk.Dialog(title='Desassociar aplicativo?', transient_for=self, modal=True)
            dialog.add_button('Cancelar', Gtk.ResponseType.CANCEL)
            dialog.add_button('Desvincular', Gtk.ResponseType.ACCEPT)
            area = dialog.get_content_area()
            area.set_margin_start(16); area.set_margin_end(16)
            area.set_margin_top(12); area.set_margin_bottom(12)
            note = label('Remover ' + member + ' desta saída? Se estiver reproduzindo áudio, '                          'o motor devolverá seu fluxo à saída anterior (ou física). '                          'O canal permanece existente e pode ficar vazio.',
                         'bam-dialog-copy')
            note.set_wrap(True)
            note.set_max_width_chars(52)
            area.append(note)
            def answered(_dialog, response):
                dialog.destroy()
                if response == Gtk.ResponseType.ACCEPT:
                    owner.destroy()
                    self.mutate('unassign_app', app=channel, member=member)
            dialog.connect('response', answered)
            dialog.present()

        def confirm_remove(self, key, owner):
            dialog = Gtk.Dialog(title='Remover canal?', transient_for=self, modal=True)
            dialog.add_button('Cancelar', Gtk.ResponseType.CANCEL)
            dialog.add_button('Remover', Gtk.ResponseType.ACCEPT)
            body = dialog.get_content_area()
            body.set_margin_start(20)
            body.set_margin_end(20)
            body.set_margin_top(16)
            body.set_margin_bottom(16)
            body.append(label('Esta saída e seus vínculos de aplicativos serão removidos. '                               'Os programas não serão desinstalados.',
                              'bam-dialog-copy'))
            def answered(_dialog, response):
                dialog.destroy()
                if response == Gtk.ResponseType.ACCEPT:
                    owner.destroy()
                    self.mutate('remove', app=key, confirm=True)
            dialog.connect('response', answered)
            dialog.present()

        def show_page(self):
            """Update channels without touching existing DnD gestures.

            Open passive PCM readers only for channels carrying real audio.
            An app opening a new stream becomes visible after status/event refresh.
            No eight idle `parec` captures while the mixer is unused.
            """
            keys = list(self.visible_keys)
            sinks = {}
            for key in keys:
                state = self.channels.get(key, {})
                name = state.get('sink_name')
                if (state.get('enabled', True) and
                        int(state.get('live_streams',state.get('routed_streams',0))) > 0 and
                        bam_meters.channel_sink_name(key, name)):
                    sinks[key] = name
            self.meter_service.set_channel_sinks(sinks)
            signature = (tuple(keys), len(self.channels) < MAX_CHANNELS)
            if signature == self.rendered_page:
                return
            if self.drag_active():
                # A GDK drag source must stay parented to its original widget.
                # Layout updates are handled once after drag-end.
                return
            self.rendered_page = signature
            for n,key in enumerate(keys):
                card=self.cards.get(key)
                if card is not None and card.get_parent() is None:
                    self.strips_box.attach(card,0,n,1,1)
            self.update_workspace_width(True)

        def on_close(self, *_):
            self.closed = True
            for reader,meter in self.entry_readers.values():
                reader.close()
            self.entry_readers.clear()
            if self.timer is not None:
                GLib.source_remove(self.timer)
            if self.save_timer is not None:
                GLib.source_remove(self.save_timer)
                self._flush_preferences()
            if self.gain_readback_timer is not None:
                GLib.source_remove(self.gain_readback_timer)
                self.gain_readback_timer = None
            if self.meter_tick is not None:
                self.remove_tick_callback(self.meter_tick)
                self.meter_tick = None
            if self.post_drag_source is not None:
                GLib.source_remove(self.post_drag_source)
                self.post_drag_source = None
            if self.app_picker_event_timer is not None:
                GLib.source_remove(self.app_picker_event_timer)
                self.app_picker_event_timer=None
            if self.app_picker_events is not None:
                self.app_picker_events.close()
                self.app_picker_events=None
            self.app_picker=None
            self.app_picker_pool.shutdown(wait=False,cancel_futures=True)
            self.device_pool.shutdown(wait=False,cancel_futures=True)
            self.mic_meter_service.close()
            self.meter_service.close()
            for strip in self.cards.values():
                strip.cancel()
            self.pool.shutdown(wait=False, cancel_futures=True)
            self.transfer_pool.shutdown(wait=False, cancel_futures=True)
            self.audit_pool.shutdown(wait=False, cancel_futures=True)
            self.fader_pool.shutdown(wait=False, cancel_futures=True)
            # Pending user preferences should finish even as GTK exits.
            Gtk.StyleContext.remove_provider_for_display(self.get_display(),self.style_provider)
            self.settings_pool.shutdown(wait=False, cancel_futures=False)
            return False

    class App(Gtk.Application):
        def __init__(self):
            super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.FLAGS_NONE)

        def do_activate(self):
            window = self.props.active_window
            if window is None:
                # GTK4.24+ warns that gtk-application-prefer-dark-theme is
                # deprecated. The BAM palette is fully specified in CSS, so
                # it is unnecessary to change global GTK theme preferences.
                provider = Gtk.CssProvider()
                provider.load_from_data(CSS.encode('utf-8'))
                display = Gdk.Display.get_default()
                if display:
                    Gtk.StyleContext.add_provider_for_display(
                        display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
                window = MixerWindow(self)
            window.present()

    if validate_only:
        # Validate GTK construction before touching the existing installation.
        class Preview:
            @staticmethod
            def get_link_ratio(key):return None
            @staticmethod
            def is_linked(key):return False
        grid=Gtk.Grid()
        card=ChannelStrip(Preview(),dict(app='demo',name='Canal',apps=['zen','vlc'],
                          monitor_volume=68,stream_volume=42,stream_enabled=True))
        grid.attach(card,0,0,1,1)
        child=grid.get_layout_manager().get_layout_child(card)
        for mode in (False,True,False):
            card.set_view(mode,192)
            child.set_property('row',int(mode))
            if card.scale['monitor_volume'].get_value()!=68 or card.scale['stream_volume'].get_value()!=42:
                raise RuntimeError('Falha ao preservar volumes entre visualizações')
        grid.remove(card)
        return 0
    return App().run(sys.argv[:1])


def main():
    p = argparse.ArgumentParser(description='BAM Mixer UI ' + VERSION)
    p.add_argument('--check', action='store_true', help='Verificar GTK4/API sem alterar áudio')
    a = p.parse_args()
    return check() if a.check else start_gui()


if __name__ == '__main__':
    sys.exit(main())
