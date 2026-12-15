# MODULE: TypeRig / Proxy / FontLab / GUI / Rotate Live (canvas)
# NOTE	: FontLab host of the Rotate Live tool: rotate and skew the selection
#	  on the glyph canvas (Freehand / Frame). Started from the TypeRig
#	  Toolbar (Align section, 'rotate' button); the button toggles it.
# -----------------------------------------------------------
# (C) Vassil Kateliev, 2026       (http://www.kateliev.com)
# (C) Karandash Type Foundry      (http://www.karandash.eu)
# -----------------------------------------------------------
# www.typerig.com
# SPDX-License-Identifier: AGPL-3.0-only
#
# No warranties. By using this you agree
# that you use it at your own risk!
#
# All behaviour (modes, chips, modifiers, keys) is the controller's:
# see the header of rotate_live_controller.py. This file is only the
# FontLab glue on top of CanvasOverlay (canvas_overlay.py):
#   _FLHost      the controller's view of the glyph: contours of the
#                active / master layers, node selection, writes, undo
#   _QtDrawer    the controller's drawer: font units -> viewport px, green
#   TRRotateLiveCanvas
#                input routing. The overlay's input layer takes only the
#                tool's own controls; in Freehand with a selection it takes
#                the whole viewport (press anywhere), except while Cmd
#                (Ctrl on Windows) is held: then FontLab gets the press, to
#                change the selection.
# Events: press / double-click -> ctl.press(pt, double, cmd); move ->
# ctl.move(pt, Shift, Alt) or ctl.hover(pt); release -> ctl.release;
# Esc during a drag -> ctl.cancel, else ctl.escape (leaves the tool).
#
# FontLab differences from Glyphs: positions are rounded to integers on
# release; the chip settings are kept for the FontLab session only; nodes
# are read in contour order of flLayer.getContours() (shape transforms are
# not applied, as elsewhere in TypeRig).
#
# Start / stop from the Macro panel:
#   from typerig.proxy.fl.gui.rotate_live_canvas import TRRotateLiveCanvas
#   TRRotateLiveCanvas.toggle()
# -----------------------------------------------------------

# - Dependencies -------------------------
from __future__ import absolute_import, print_function, division

import math
import sys

import fontlab as fl6
from PythonQt import QtCore, QtGui

from typerig.proxy.fl.gui import canvas_overlay as co
from typerig.proxy.fl.gui import overlay_math as om
from typerig.proxy.fl.gui.rotate_live_controller import RotateLiveController, MODE_FREE

# - Init --------------------------------
__version__ = '1.0'
app_name = 'TypeRig Rotate Live'

GREEN = {False: (0, 160, 80), True: (40, 205, 110)}		# light / dark theme; Delta is magenta
TICK_SECONDS = .15			# controller tick (selection / outside edits); the overlay ticks at 33 ms
ARC_STEPS = 32

# Session preferences (FontLab has no per-tool defaults store): kept on sys
# so re-running the toolbar keeps them
_PREFS = getattr(sys, '_typerig_rotate_live_prefs', None)
if _PREFS is None:
	_PREFS = {}
	sys._typerig_rotate_live_prefs = _PREFS

def _mods_now():
	return co.modifiers_set(QtGui.QApplication.keyboardModifiers())

def _cmd(mods):
	'''Cmd on macOS (Qt reports it as Control), Ctrl on Windows.'''
	return 'ctrl' in mods

# - Host --------------------------------
class _FLHost(object):
	'''What the controller needs from FontLab. Layer keys: None = the active
	layer, else a master layer name.'''

	def __init__(self, overlay):
		self.ov = overlay

	def _layer(self, key=None):
		glyph = self.ov.fl_glyph
		if glyph is None: return None
		if key is None:
			return self.ov.fl_layer if self.ov.fl_layer is not None else co.qv(glyph, 'activeLayer')
		return glyph.getLayerByName(key)

	@staticmethod
	def _contours(layer):
		return list(layer.getContours() or []) if layer is not None else []

	def target(self):
		if self.ov.target is None or self.ov.fl_layer is None: return None
		return tuple(self.ov.target)

	def points(self, key):
		return [[(float(n.x), float(n.y), bool(n.isOn())) for n in c.nodes()] for c in self._contours(self._layer(key))]

	def selection(self):
		out = set()
		for pi, contour in enumerate(self._contours(self._layer())):
			for ni, node in enumerate(contour.nodes()):
				if node.selected:
					out.add((pi, ni))
		return out

	def scope_layers(self, all_masters):
		'''The active layer (None) first, then the other master layers.'''
		keys = [None]
		active = self._layer()
		if not all_masters or active is None: return keys
		name = str(co.qv(active, 'name'))
		for layer in self.ov.fl_glyph.layers or []:
			try:
				if co.qv(layer, 'isMasterLayer') and str(co.qv(layer, 'name')) != name:
					keys.append(str(co.qv(layer, 'name')))
			except Exception:
				continue
		return keys

	def layer_name(self, key):
		if key is not None: return key
		layer = self._layer()
		return str(co.qv(layer, 'name')) if layer is not None else '?'

	def write(self, key, moves):
		contours = self._contours(self._layer(key))
		nodes = {}
		for (pi, ni), (x, y) in moves.items():
			if pi not in nodes:
				nodes[pi] = contours[pi].nodes()
			node = nodes[pi][ni]
			node.x = float(x)
			node.y = float(y)
		for pi in nodes:
			contours[pi].changed()
		if key is None:
			self.ov.accept_geometry()		# our own edit: not an outside change
		self.ov.canvas_refresh()

	def grid(self):
		return 1.

	def _undo_point(self):
		glyph = self.ov.fl_glyph
		if glyph is None: return
		try:
			fl6.flItems.notifyChangesApplied(app_name[:20], glyph, True)
			fl6.UpdateAll()
		except Exception:
			co._log.exception('{}.undo'.format(app_name))

	def begin_undo(self):
		self._undo_point()			# the state before the drag (as the Magic Scale capture)

	def end_undo(self):
		self._undo_point()			# the drag: one undo step
		self.ov.accept_geometry()

	def geom_sig(self):
		return co.fl_layer_signature(self._layer())

	def sel_sig(self):
		return tuple(sorted(self.selection()))

	def mouse_down(self):
		buttons = co.qv(QtGui.QApplication, 'mouseButtons')
		try:
			return bool(int(buttons) & int(QtCore.Qt.LeftButton))
		except TypeError:
			return bool(buttons & QtCore.Qt.LeftButton)

	def close_tool(self):
		self.ov.close_requested = True		# stopped on the next tick (not inside its own event)

	def redraw(self):
		self.ov.request_repaint()
		self.ov.update()

	def pref(self, key, default):
		return _PREFS.get(key, default)

	def set_pref(self, key, value):
		_PREFS[key] = value

# - Drawer ------------------------------
class _QtDrawer(object):
	'''The controller's drawer on a QPainter: positions in font units,
	sizes in screen px. Colour names: active (green), muted, error, text.'''

	def __init__(self, overlay, painter, mapping):
		self.ov = overlay
		self.p = painter
		self.m = mapping
		self.c = dict(overlay.colors)
		self.c['active'] = QtGui.QColor(*GREEN[bool(self.c.get('dark'))])

	def _v(self, x, y):
		return self.m.to_view(x, y)

	def _pen(self, color, width=1., dashed=False):
		return co.cosmetic_pen(self.c[color], width, QtCore.Qt.DashLine if dashed else None)

	def polygon(self, points, color, fill_alpha, dashed=False):
		path = QtGui.QPainterPath()
		path.moveTo(self._v(*points[0]))
		for x, y in points[1:]:
			path.lineTo(self._v(x, y))
		path.closeSubpath()
		self.p.setPen(self._pen(color, 1., dashed))
		self.p.setBrush(co.solid_brush(self.c[color], int(255 * fill_alpha)) if fill_alpha else co.no_brush())
		self.p.drawPath(path)

	def line(self, p0, p1, color, dashed=False):
		self.p.setPen(self._pen(color, 1., dashed))
		self.p.drawLine(self._v(*p0), self._v(*p1))

	def arc(self, cx, cy, r_px, a0, a1, color):
		'''Arc in font angles (counter-clockwise, y up): on screen y is down.'''
		c = self._v(cx, cy)
		path = QtGui.QPainterPath()
		for i in range(ARC_STEPS + 1):
			a = math.radians(a0 + (a1 - a0) * i / float(ARC_STEPS))
			q = QtCore.QPointF(c.x() + r_px * math.cos(a), c.y() - r_px * math.sin(a))
			if i: path.lineTo(q)
			else: path.moveTo(q)
		self.p.setPen(self._pen(color, 2.))
		self.p.setBrush(co.no_brush())
		self.p.drawPath(path)

	def dot(self, x, y, r_px, color, fill_alpha):
		v = self._v(x, y)
		self.p.setPen(self._pen(color))
		self.p.setBrush(co.solid_brush(self.c[color], int(255 * fill_alpha)))
		co.draw_ellipse(self.p, v.x(), v.y(), r_px, r_px)

	def label(self, x, y, text, align, color):
		'''align: TL (top-left at x, y; text below), BL (bottom-left), LM
		(left-middle). Returns the box in font units (x0, y0, x1, y1).'''
		rect = self.ov.draw_label(self.p, self._v(x, y), text, align, self.c[color], offset=0.)
		x0, y0 = self.m.to_font(QtCore.QPointF(rect.left(), rect.bottom()))
		x1, y1 = self.m.to_font(QtCore.QPointF(rect.right(), rect.top()))
		return (x0, y0, x1, y1)

	def _text(self, rect, text, size_delta=-1.):
		font = QtGui.QFont(co.qv(QtGui.QApplication, 'font'))
		font.setPointSizeF(max(7., font.pointSizeF() + size_delta))
		flags = QtCore.Qt.AlignCenter
		try:
			flags = int(flags)
		except TypeError:
			pass
		self.p.save()
		self.p.setFont(font)
		self.p.setPen(QtGui.QPen(self.c['text']))
		self.p.drawText(rect, flags, text)
		self.p.restore()

	def handle(self, h, hot):
		v = self._v(h['x'], h['y'])
		x, y = v.x(), v.y()
		group = h['group']
		green = self.c['active']

		if group == 'close':
			r = h['r'] + (1.5 if hot else 0.)
			rect = QtCore.QRectF(x - r, y - r, 2. * r, 2. * r)
			self.p.setPen(self._pen('error' if hot else 'muted'))
			self.p.setBrush(co.solid_brush(self.c['label_bg']))
			self.p.drawRoundedRect(rect, 4., 4.)
			k = r * .45
			self.p.setPen(self._pen('error' if hot else 'text', 1.5))
			self.p.drawLine(QtCore.QPointF(x - k, y - k), QtCore.QPointF(x + k, y + k))
			self.p.drawLine(QtCore.QPointF(x - k, y + k), QtCore.QPointF(x + k, y - k))
			return

		if group == 'pill':
			hw, hh = h['hw'], h['hh']
			rect = QtCore.QRectF(x - hw, y - hh, 2. * hw, 2. * hh)
			self.p.setPen(co.no_pen())
			self.p.setBrush(co.solid_brush(self.c['label_bg']))
			self.p.drawRoundedRect(rect, hh, hh)
			if h['on']:
				self.p.setBrush(co.solid_brush(green, 75))
				self.p.drawRoundedRect(rect, hh, hh)
			self.p.setPen(co.cosmetic_pen(green if hot or h['on'] else self.c['muted'], 1.5 if h['on'] else 1.))
			self.p.setBrush(co.no_brush())
			self.p.drawRoundedRect(rect, hh, hh)
			self._text(rect, h['label'])
			return

		r = h['r'] + (1.5 if hot else 0.)
		if group == 'origin':
			ring = r * .55
			self.p.setPen(co.cosmetic_pen(green, 2. if hot else 1.5))
			self.p.setBrush(co.solid_brush(self.c['label_bg']))
			co.draw_ellipse(self.p, x, y, ring, ring)
			self.p.drawLine(QtCore.QPointF(x - r * 1.6, y), QtCore.QPointF(x + r * 1.6, y))
			self.p.drawLine(QtCore.QPointF(x, y - r * 1.6), QtCore.QPointF(x, y + r * 1.6))
			return

		fill = QtGui.QColor(green)
		if hot: fill = fill.lighter(135)
		self.p.setPen(co.cosmetic_pen(self.c['outline'], 1.5 if hot else 1.))
		self.p.setBrush(QtGui.QBrush(fill))
		if h['shape'] == om.SHAPE_CIRCLE:
			co.draw_ellipse(self.p, x, y, r, r)
		else:
			hw, hh = om.shape_half_extents(h['shape'], r)
			self.p.drawRect(QtCore.QRectF(x - hw, y - hh, 2. * hw, 2. * hh))
		if group == 'rotate':		# a ring round the corner dot: "turn"
			self.p.setPen(co.cosmetic_pen(green, 1., alpha=150 if hot else 90))
			self.p.setBrush(co.no_brush())
			co.draw_ellipse(self.p, x, y, 1.8 * r, 1.8 * r)

# - Overlay -----------------------------
class TRRotateLiveCanvas(co.CanvasOverlay):
	'''Rotate Live on the FontLab glyph canvas. The handles are the
	controller's (self.handles stays empty): this class routes the input
	and masks the input layer to the controller's layout.'''
	NAME = 'tr_rotate_live'

	def __init__(self):
		co.CanvasOverlay.__init__(self)
		self.host = _FLHost(self)
		self.ctl = RotateLiveController(self.host)
		self.close_requested = False
		self._ctl_tick = om.Throttle(TICK_SECONDS)
		self._mask_key = None

	# - Helpers -------------------------
	def _scale(self, mapping=None):
		mapping = mapping or self.mapping
		self.ctl.scale = float(mapping.px_per_unit) if mapping is not None else 1.

	def canvas_refresh(self):
		try:
			if self.canvas is not None:
				self.canvas.refreshAll()
		except Exception:
			pass

	def _cursor(self, h):
		try:
			if h is not None:
				shape = QtCore.Qt.PointingHandCursor if h['group'] in ('pill', 'close') else QtCore.Qt.SizeAllCursor
				self._input.setCursor(QtGui.QCursor(shape))
			elif self.ctl.mode == MODE_FREE and self.ctl.ready():
				self._input.setCursor(QtGui.QCursor(QtCore.Qt.CrossCursor))
			else:
				self._input.unsetCursor()
		except Exception:
			pass

	# - Hooks ---------------------------
	def on_kill(self):
		self.ctl.deactivate()
		self.canvas_refresh()

	def on_target_changed(self, mapping):
		self._ctl_tick.reset()

	def on_geometry_changed(self):
		self._ctl_tick.reset()

	def on_tick(self):
		if self.close_requested:
			type(self).stop()
			return
		self._scale()
		if not self.ctl.active and self.target is not None:
			self.ctl.activate()
		elif self.ctl.active and self._ctl_tick.ready():
			self.ctl.tick()

		key = (self.ctl.mode, self.ctl.ready(), _cmd(_mods_now()), self.ctl.whole, self.ctl.handles, self.ctl.scope)
		if key != self._mask_key:		# the input area follows mode, selection and Cmd
			self._mask_key = key
			self.request_repaint()

		if not self._key_capture:		# Esc leaves the tool even with no handle hovered
			self._set_key_capture(True)

	def paint_overlay(self, p, mapping):
		self._scale(mapping)
		self.ctl.paint(_QtDrawer(self, p, mapping))

	def wants_key(self, key, modifiers):
		return key == QtCore.Qt.Key_Escape

	def on_key_press(self, key, modifiers):
		if key == QtCore.Qt.Key_Escape:
			self.ctl.escape()
			return True
		return False

	# - Input area ----------------------
	def _mask_rects(self, mapping):
		if mapping is None or not self.ctl.active: return ()
		self._scale(mapping)
		if self.ctl.mode == MODE_FREE and self.ctl.ready() and not _cmd(_mods_now()):
			r = co.qv(self.viewport, 'rect')
			return ((0, 0, int(r.width()), int(r.height())),)

		rects = []
		for h in self.ctl.layout():
			v = mapping.to_view(h['x'], h['y'])
			x, y = v.x(), v.y()
			if h['shape'] == 'pill':
				pad = self.HIT_TOLERANCE_PX + self.MASK_PAD_PX
				x0, y0, x1, y1 = x - h['hw'] - pad, y - h['hh'] - pad, x + h['hw'] + pad, y + h['hh'] + pad
			else:
				x0, y0, x1, y1 = om.shape_hit_rect(h['shape'], x, y, h['r'] + 1.5, self.HIT_TOLERANCE_PX, self.MASK_PAD_PX)
			rects.append((int(x0) - 1, int(y0) - 1, int(x1 - x0) + 3, int(y1 - y0) + 3))
		return tuple(rects)

	# - Mouse ---------------------------
	def _press(self, e, double):
		if e.button() != QtCore.Qt.LeftButton or self.mapping is None:
			e.ignore()
			return
		pos = co.ev_pos(e)
		font = self.mapping.to_font(pos)
		mods = co.modifiers_set(e.modifiers())
		self._scale()
		if not self.ctl.press(font, double, _cmd(mods)):
			e.ignore()
			return
		e.accept()
		if self.ctl.drag is not None:		# a drag (or a click) of the controller: capture the mouse
			self.drag = co.Drag(pos, font, mods, om.AXIS_XY)
			self._update_mask(self.mapping)
			self._input.grabMouse()
			self._set_key_capture(True)
		self.request_repaint()
		self.update()

	def _on_press(self, e):
		self._press(e, False)

	def _on_double(self, e):
		self._press(e, True)

	def _on_move(self, e):
		if self.mapping is None: return
		pos = co.ev_pos(e)
		font = self.mapping.to_font(pos)
		self._scale()
		if self.drag is None:
			self._cursor(self.ctl.hover(font))
			return
		e.accept()
		mods = co.modifiers_set(e.modifiers())
		self.drag._update(pos, self.mapping, mods)
		self.ctl.move(font, 'shift' in mods, 'alt' in mods)
		self.update()

	def _on_release(self, e):
		if self.drag is None or e.button() != QtCore.Qt.LeftButton:
			e.ignore()
			return
		e.accept()
		font = self.mapping.to_font(co.ev_pos(e)) if self.mapping is not None else self.drag.cur_font
		mods = co.modifiers_set(e.modifiers())
		self._end_drag_state()
		self.ctl.release(font, 'shift' in mods)
		self.canvas_refresh()
		self.request_repaint()
		self.update()

	def _on_leave(self, e):
		if self.drag is None and self.ctl.hover_key is not None:
			self.ctl.hover_key = None
			self.update()

	def _cancel_drag(self):
		'''Esc or a lost release: the nodes go back.'''
		if self.drag is None: return
		self._end_drag_state()
		self.ctl.cancel()
		self.canvas_refresh()
		self.request_repaint()
		self.update()

	def _abort_drag(self):
		'''Teardown or retarget during a drag: put the nodes back, then drop it.'''
		if self.drag is not None and self.ctl.drag is not None:
			try:
				self.ctl.cancel()
			except Exception:
				co._log.exception('{}.abort'.format(self.NAME))
		co.CanvasOverlay._abort_drag(self)
