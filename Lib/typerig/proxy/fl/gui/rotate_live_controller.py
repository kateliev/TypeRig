# MODULE: TypeRig / Proxy / FontLab / GUI / Rotate Live (controller)
# NOTE	: Host-independent controller of the Rotate Live canvas tool.
#	  Pure Python, no Qt / AppKit: the hosts give it the outline and draw
#	  what it asks for.
#	  - FontLab: rotate_live_canvas.py (a CanvasOverlay; TypeRig Toolbar > Align)
#	  - Glyphs : TypeRig-Glyphs Plugins/TypeRig Rotate Live.glyphsTool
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
# Rotate and skew the selection on the canvas. A press that does not hit
# one of the tool's own controls goes to the host's normal tool (except a
# Freehand press with a selection, see below).
#
# MODES (chips, kept between sessions: PREF + 'mode')
#   Freehand  Press anywhere and drag: the press point is the centre. The
#             first 10 px of the drag (FREE_REF_PX) set the zero direction;
#             then drag round the centre to rotate. While dragging, two arms
#             go from the centre to the pointer, with the angle between them.
#             With no selection, a press goes to the host as usual.
#   Frame     A frame round the moved nodes (PAD_PX outside them):
#               corner circles   rotate about the centre cross
#               top/bottom bars  skew X (the bar follows the pointer)
#               left/right bars  skew Y
#               centre cross     drag it; within 10 px (ORIGIN_SNAP_PX) of
#                                one of the 9 frame points it snaps there,
#                                else it stays where it is put (until the
#                                selection or the layer changes).
#                                Double-click: back to the middle.
#             A press elsewhere goes to the host as usual.
#
# CHIPS (kept between sessions: PREF + 'scope', 'whole', 'handles')
#   Master          only the layer in the edit view (default)
#   All masters     the same nodes on every master layer of the glyph; the
#                   centre goes to the same relative place in that layer's
#                   own frame. Layers that are not compatible are left alone
#                   and named under the frame.
#   Whole contours  on (default): one selected node takes its whole contour.
#                   off: only the selected nodes.
#   Handles         shown when Whole contours is off; off by default.
#                   on: a selected on-curve node also takes its two handles
#                   (and Option can change their length, below).
#   x (close)       leave the tool
#
# MODIFIERS AND KEYS
#   Shift         rotate in 15° steps (SNAP_ROTATE), skew in 5° (SNAP_SKEW)
#   Cmd+press     Freehand: the press goes to the host's own tool (to change
#                 the selection without leaving the tool); Ctrl on Windows
#   Option        Freehand drag with Handles on: while held, the distance
#                 from the centre sets the length of the moved handles
#                 (tension), each from its own on-curve node; the angle
#                 still rotates. 100 px farther (TENSION_PX) = +100 %;
#                 closer = shorter, down to 0. It starts from where Option
#                 went down (no jump); let it go and the length stays; press
#                 it again to go on from there. Shift + Option: length at a
#                 15° step. Only handles whose on-curve node moves too.
#   Esc           during a drag: cancel (the nodes go back); else: leave the
#                 tool, as the close icon
#   Double-click  the centre cross: back to the middle
#
# RESULT
#   One undo step per drag, for all layers. Live positions are fractional;
#   on release they are rounded to the font grid (host.grid(); 0 = no
#   rounding; FontLab: integers). The label under the frame shows the nodes, scope and centre;
#   during a drag the angle (and handles %); after it, the last result.
#
# The math is TypeRig core (Transform), the handle shapes and hit tests
# overlay_math. Coordinates: font units of the active layer, y up; sizes in
# screen px are divided by the view scale (self.scale = px per font unit).
#
# Host provides: target(), points(key), selection(), scope_layers(all),
# layer_name(key), write(key, moves), grid(), begin_undo(), end_undo(),
# geom_sig(), sel_sig(), mouse_down(), close_tool(), redraw(),
# pref(key, default), set_pref(key, value). Layer keys: None = the active
# layer, else whatever scope_layers() returns.
# Drawer API: see RotateLiveController.paint().
# Tests: test_rotate_live.py (next to this file)
# -----------------------------------------------------------

from __future__ import division, print_function, unicode_literals

import math
import traceback

from typerig.core.objects.transform import Transform
from typerig.proxy.fl.gui import overlay_math as om

# - Init -------------------------------------------------------------------
__version__ = '1.0'

MODE_FREE, MODE_FRAME = 'free', 'frame'
SCOPE_ACTIVE, SCOPE_ALL = 'active', 'all'

MODES = ((MODE_FREE, 'Freehand', 'Freehand: press anywhere and drag round the press point to rotate. Cmd+press: select'),
         (MODE_FRAME, 'Frame', 'Frame: corners rotate, sides skew, about the centre cross'))
SCOPES = ((SCOPE_ACTIVE, 'Master', 'Change only the layer in the edit view'),
          (SCOPE_ALL, 'All masters', 'Change the same nodes on all masters (they must be compatible)'))

# Frame points: code -> side signs; -1 = left/bottom, 0 = middle, +1 = right/top
FRAME_POINTS = [('TL', -1, 1), ('TM', 0, 1), ('TR', 1, 1), ('RM', 1, 0),
                ('BR', 1, -1), ('BM', 0, -1), ('BL', -1, -1), ('LM', -1, 0)]
ORIGIN_CODES = ('BL', 'BM', 'BR', 'LM', 'CE', 'RM', 'TL', 'TM', 'TR')

PREF = 'com.typerig.rotate.live.'


def side_coord(lo, hi, side):
	return lo if side < 0 else hi if side > 0 else (lo + hi) * .5


def code_sides(code):
	if code == 'CE':
		return (0, 0)
	for c, sx, sy in FRAME_POINTS:
		if c == code:
			return (sx, sy)
	return (0, 0)


def norm_deg(a):
	'''Angle in (-180, 180].'''
	a = math.fmod(a, 360.)
	if a > 180.:
		a -= 360.
	elif a <= -180.:
		a += 360.
	return a


def snap_step(a, step):
	return round(a / step) * step if step else a


def affected_nodes(paths, selected, whole, handles=False):
	'''{path index: [node indices]} that the transform moves.
	paths: [[(x, y, on)]]; selected: set of (path, node).
	whole: every node of a path with a selected node. Else the selected
	nodes only; handles: also the off-curve neighbours of the selected
	on-curve nodes (the handles go with their node, as in a drag).'''
	out = {}
	for pi, nodes in enumerate(paths):
		sel = [ni for ni in range(len(nodes)) if (pi, ni) in selected]
		if not sel:
			continue
		if whole:
			out[pi] = list(range(len(nodes)))
			continue
		keep, n = set(sel), len(nodes)
		for ni in (sel if handles else ()):
			if nodes[ni][2]:
				for nb in ((ni - 1) % n, (ni + 1) % n):
					if not nodes[nb][2]:
						keep.add(nb)
		out[pi] = sorted(keep)
	return out


def handle_owners(paths, idx):
	'''{(path, handle): on-curve node} for the moved off-curve nodes whose
	on-curve neighbour moves too (the node the handle belongs to).'''
	out = {}
	for pi in idx:
		nodes, moved = paths[pi], set(idx[pi])
		n = len(nodes)
		for ni in idx[pi]:
			if nodes[ni][2]:
				continue
			for oi in ((ni - 1) % n, (ni + 1) % n):
				if nodes[oi][2] and oi in moved:
					out[(pi, ni)] = oi
					break
	return out


def node_bounds(paths, idx):
	pts = [paths[pi][ni] for pi in idx for ni in idx[pi]]
	if not pts:
		return None
	xs, ys = [p[0] for p in pts], [p[1] for p in pts]
	return (min(xs), min(ys), max(xs), max(ys))


def compatible(paths_a, paths_b, idx):
	'''The affected nodes of paths_a exist, with the same path lengths, in paths_b.'''
	for pi in idx:
		if pi >= len(paths_b) or len(paths_b[pi]) != len(paths_a[pi]):
			return False
	return True


def map_point(pt, box_a, box_b, eps=1e-6):
	'''The point at the same relative place of box_b as pt is in box_a.'''
	out = []
	for axis in (0, 1):
		a0, a1, b0, b1 = box_a[axis], box_a[axis + 2], box_b[axis], box_b[axis + 2]
		if a1 - a0 > eps:
			out.append(b0 + (pt[axis] - a0) / (a1 - a0) * (b1 - b0))
		else:
			out.append(b0 + (pt[axis] - a0))
	return tuple(out)


def make_transform(kind, value, centre):
	'''TypeRig Transform: rotate (deg, counter-clockwise), skew_x or skew_y
	(deg) about centre.'''
	cx, cy = centre
	t = Transform().translate(cx, cy)		# TypeRig chains run right to left: this is the last step
	if kind == 'rotate':
		t = t.rotate(value)
	elif kind == 'skew_x':
		t = t.skew(value, 0.)
	elif kind == 'skew_y':
		t = t.skew(0., value)
	return t.translate(-cx, -cy)


def round_to(v, grid):
	return round(v / grid) * grid if grid and grid > 0 else v


class RotateLiveController(object):
	PAD_PX = 16.				# frame sits this far outside the node bounds
	HANDLE_R = 5.5
	ORIGIN_R = 7.
	STRIP_R = 9.
	STRIP_SLOT_PX = 24.
	STRIP_UP_PX = 20.			# strip: above the top-left frame corner
	PILL_HH_PX = 9.
	PILL_GAP_PX = 4.
	GROUP_GAP_PX = 12.
	BANNER_DROP_PX = 40.		# strip below the layer origin when nothing is selected
	HIT_TOL_PX = 3.
	DRAG_THRESHOLD_PX = 2.
	FREE_REF_PX = 10.			# freehand: the zero direction is set this far out
	ORIGIN_SNAP_PX = 10.
	SKEW_MIN_ARM_PX = 20.
	SNAP_ROTATE = 15.			# Shift steps (deg)
	SNAP_SKEW = 5.
	SKEW_LIMIT = 80.
	TENSION_PX = 100.			# Option: this much farther from the centre = +100 % handle length

	def __init__(self, host):
		self.host = host
		self.active = False
		self.scale = 1.
		self.mode = host.pref(PREF + 'mode', MODE_FRAME)
		self.scope = host.pref(PREF + 'scope', SCOPE_ACTIVE)
		self.whole = bool(host.pref(PREF + 'whole', True))
		self.handles = bool(host.pref(PREF + 'handles', False))
		if self.mode not in (MODE_FREE, MODE_FRAME):
			self.mode = MODE_FRAME
		if self.scope not in (SCOPE_ACTIVE, SCOPE_ALL):
			self.scope = SCOPE_ACTIVE
		self.cap = None				# capture of the active layer (frozen during a drag)
		self.problem = None
		self.origin = ('code', 'CE')	# ('code', code) or ('pt', x, y)
		self.drag = None			# {'handle', 'press', 'started', 'dead'}
		self.hover_key = None
		self.note = None			# last result line (skipped layers, ...)
		self._press = None			# drag state: centre, layer snapshots, ...
		self._t = None				# current Transform during a drag (active layer)
		self._value = None			# (kind, value) during a drag
		self._origin_pt = None		# origin cross during its drag
		self._pointer = None		# the pointer during a drag (freehand arms)
		self._sig_geom = self._sig_sel = self._last_target = None

	# - Life cycle -------------------------------------------------------
	def activate(self):
		self.active = True
		self.capture()
		self._rebaseline()
		self.host.redraw()

	def deactivate(self):
		if self.drag is not None:
			self.cancel()
		self.active = False
		self.cap = None
		self.drag = None
		self.hover_key = None

	def ready(self):
		return self.cap is not None and self.cap['target'] == self.host.target()

	def capture(self):
		'''Read the active layer and the selection.'''
		target = self.host.target()
		if target is None:
			self.cap, self.problem = None, 'open a glyph'
			return
		paths = self.host.points(None)
		idx = affected_nodes(paths, self.host.selection(), self.whole, self.handles)
		if not idx:
			self.cap, self.problem = None, 'select nodes to rotate'
			return
		self.cap = {'target': target, 'paths': paths, 'idx': idx, 'box': node_bounds(paths, idx),
		            'owners': handle_owners(paths, idx) if self.handles and not self.whole else {},
		            'nodes': sum(len(v) for v in idx.values()), 'contours': len(idx)}
		self.problem = None

	def _rebaseline(self):
		self._sig_geom = self.host.geom_sig()
		self._sig_sel = self.host.sel_sig()
		self._last_target = self.host.target()

	def tick(self):
		'''Host timer: follow edits, selection and layer changes made outside.'''
		if not self.active or self.drag is not None or self.host.mouse_down():
			return
		target = self.host.target()
		geom, sel = self.host.geom_sig(), self.host.sel_sig()
		if target == self._last_target and geom == self._sig_geom and sel == self._sig_sel:
			return
		if target != self._last_target or sel != self._sig_sel:
			if self.origin[0] == 'pt':		# a free centre belongs to its selection
				self.origin = ('code', 'CE')
			self.note = None
		self._last_target, self._sig_geom, self._sig_sel = target, geom, sel
		self.capture()
		self.host.redraw()

	# - Chips ------------------------------------------------------------
	def set_mode(self, mode):
		if mode in (MODE_FREE, MODE_FRAME) and mode != self.mode:
			self.mode = mode
			self.host.set_pref(PREF + 'mode', mode)

	def set_scope(self, scope):
		if scope in (SCOPE_ACTIVE, SCOPE_ALL) and scope != self.scope:
			self.scope = scope
			self.host.set_pref(PREF + 'scope', scope)
			self.note = None

	def toggle_handles(self):
		self.handles = not self.handles
		self.host.set_pref(PREF + 'handles', self.handles)
		self.capture()

	def escape(self):
		'''Esc: cancel a drag, else close the tool.'''
		if self.drag is not None:
			return self.cancel()
		self._close()
		return True

	def toggle_whole(self):
		self.whole = not self.whole
		self.host.set_pref(PREF + 'whole', self.whole)
		self.capture()

	def _close(self):
		self.host.close_tool()

	# - Geometry (font units) ---------------------------------------------
	def _px(self, px):
		return px / self.scale if self.scale else px

	def frame_point(self, sx, sy, pad_px=0.):
		x0, y0, x1, y1 = self.cap['box']
		pad = self._px(pad_px) if pad_px else 0.
		return (side_coord(x0 - pad, x1 + pad, sx), side_coord(y0 - pad, y1 + pad, sy))

	def origin_point(self):
		if self.origin[0] == 'pt':
			return (self.origin[1], self.origin[2])
		return self.frame_point(*code_sides(self.origin[1]))

	def snap_origin(self, pt):
		'''(origin, nearest code or None): a frame point within the snap
		distance, else the free point.'''
		best, best_d = None, None
		for code in ORIGIN_CODES:
			x, y = self.frame_point(*code_sides(code))
			d = math.hypot(x - pt[0], y - pt[1]) * self.scale
			if best_d is None or d < best_d:
				best, best_d = code, d
		if best_d is not None and best_d <= self.ORIGIN_SNAP_PX:
			return ('code', best), best
		return ('pt', float(pt[0]), float(pt[1])), None

	def _xf(self, p):
		'''A frame point as it is drawn now (moved with the drag transform).'''
		return self._t.applyTransformation(*p) if self._t is not None else p

	def _strip_origin(self, ready):
		if not ready:
			return (0., -self._px(self.BANNER_DROP_PX))
		x, y = self.frame_point(-1, 1, self.PAD_PX)
		return (x + self._px(self.STRIP_R), y + self._px(self.STRIP_UP_PX))

	def layout(self):
		'''Visible handles in paint order: dicts with key, group, x, y (font
		units), r (px), shape, tooltip; pills also hw, hh (px), label, on.'''
		out = []
		if not self.active:
			return out
		ready = self.ready()

		if ready and self.mode == MODE_FRAME:
			for code, sx, sy in FRAME_POINTS:
				x, y = self._xf(self.frame_point(sx, sy, self.PAD_PX))
				if sx and sy:
					out.append({'key': 'rot_' + code, 'group': 'rotate', 'code': code, 'x': x, 'y': y,
					            'shape': om.SHAPE_CIRCLE, 'r': self.HANDLE_R, 'tooltip': 'Rotate (Shift: 15° steps)'})
				else:
					out.append({'key': 'skew_' + code, 'group': 'skew', 'code': code, 'x': x, 'y': y,
					            'kind': 'skew_x' if sy else 'skew_y',
					            'shape': om.SHAPE_BAR_H if sy else om.SHAPE_BAR_V, 'r': self.HANDLE_R,
					            'tooltip': 'Skew {} (Shift: 5° steps)'.format('X' if sy else 'Y')})
			ox, oy = self._origin_pt if self._origin_pt is not None else self.origin_point()
			out.append({'key': 'origin', 'group': 'origin', 'x': ox, 'y': oy, 'shape': om.SHAPE_CIRCLE,
			            'r': self.ORIGIN_R, 'free': self.origin[0] == 'pt' and self._origin_pt is None,
			            'tooltip': 'Centre: drag it; it snaps to the frame points. Double-click: middle'})

		x, y = self._strip_origin(ready)
		out.append({'key': 'strip_close', 'group': 'close', 'x': x, 'y': y, 'shape': om.SHAPE_SQUARE,
		            'r': self.STRIP_R, 'tooltip': 'Close the tool'})
		x += self._px(self.STRIP_R + self.GROUP_GAP_PX)
		groups = [[('mode', m, label, tip, m == self.mode) for m, label, tip in MODES],
		          [('scope', s, label, tip, s == self.scope) for s, label, tip in SCOPES],
		          [('whole', 'whole', 'Whole contours',
		            'Whole contours: one selected node takes its whole contour: {} (click to turn {})'.format(
		                'ON' if self.whole else 'off', 'off' if self.whole else 'on'), self.whole)]]
		if not self.whole:
			groups[-1].append(('handles', 'handles', 'Handles',
			                   'Handles: a selected on-curve node takes its two handles; Freehand + Option: their length: {} (click to turn {})'.format(
			                       'ON' if self.handles else 'off', 'off' if self.handles else 'on'), self.handles))
		for group in groups:
			for kind, value, label, tip, on in group:
				hw = max(18., 3.3 * len(label) + 8.)
				x += self._px(hw)
				out.append({'key': '{}_{}'.format(kind, value), 'group': 'pill', 'kind': kind, 'value': value,
				            'x': x, 'y': y, 'shape': 'pill', 'r': self.PILL_HH_PX, 'hw': hw, 'hh': self.PILL_HH_PX,
				            'label': label, 'on': on, 'tooltip': tip})
				x += self._px(hw + self.PILL_GAP_PX)
			x += self._px(self.GROUP_GAP_PX - self.PILL_GAP_PX)
		return out

	def hit(self, pt):
		s = self.scale
		px, py = pt[0] * s, pt[1] * s
		for h in reversed(self.layout()):
			hx, hy = h['x'] * s, h['y'] * s
			if h['shape'] == 'pill':
				if abs(px - hx) <= h['hw'] + self.HIT_TOL_PX and abs(py - hy) <= h['hh'] + self.HIT_TOL_PX:
					return h
			elif om.hit_test_shape(h['shape'], hx, hy, h['r'], px, py, self.HIT_TOL_PX):
				return h
		return None

	def hover(self, pt):
		h = self.hit(pt) if self.active and self.drag is None else None
		key = h['key'] if h else None
		if key != self.hover_key:
			self.hover_key = key
			self.host.redraw()
		return h

	# - Mouse -------------------------------------------------------------
	def press(self, pt, double=False, cmd=False):
		'''True if the press is ours (the host must not pass it on).'''
		if not self.active:
			return False
		h = self.hit(pt)
		if h is not None:
			if double and h['group'] == 'origin':
				self.origin = ('code', 'CE')
				self.host.redraw()
				return True
			self.drag = {'handle': h, 'press': (float(pt[0]), float(pt[1])), 'started': False, 'dead': False}
			return True
		if cmd or self.mode != MODE_FREE or not self.ready():
			return False
		h = {'key': 'free', 'group': 'free'}
		self.drag = {'handle': h, 'press': (float(pt[0]), float(pt[1])), 'started': False, 'dead': False}
		return True

	def tension_on(self):
		'''Option sets the handle length: Freehand, Handles on, some handle to scale.'''
		return self.mode == MODE_FREE and self.handles and not self.whole and bool(self.cap and self.cap['owners'])

	def move(self, pt, shift=False, alt=False):
		if self.drag is None:
			return False
		dx = (pt[0] - self.drag['press'][0]) * self.scale
		dy = (pt[1] - self.drag['press'][1]) * self.scale
		if not self.drag['started']:
			if math.hypot(dx, dy) < self.DRAG_THRESHOLD_PX:
				return True
			self.drag['started'] = True
			if not self._drag_start(self.drag['handle']):
				self.drag['dead'] = True
		if not self.drag['dead']:
			self._drag_move(self.drag['handle'], pt, shift, alt)
			self.host.redraw()
		return True

	def release(self, pt, shift=False):
		if self.drag is None:
			return False
		drag = self.drag
		if drag['dead']:
			self.drag = None
		elif not drag['started']:
			self.drag = None
			self._click(drag['handle'])
		else:
			self._drag_end(drag['handle'], pt, shift)
			self.drag = None
		self.host.redraw()
		return True

	def cancel(self):
		'''Esc during a drag: the nodes go back to where they were.'''
		if self.drag is None:
			return False
		started = self.drag['started'] and not self.drag['dead']
		self.drag = None
		self._origin_pt = None
		if started and self._press is not None and self._press.get('layers'):
			for key, snap in self._press['layers'].items():
				self.host.write(key, {(pi, ni): snap['paths'][pi][ni][:2] for pi in self.cap['idx'] for ni in self.cap['idx'][pi]})
			self.host.end_undo()
		self._press = self._t = self._value = self._pointer = None
		self._rebaseline()
		self.host.redraw()
		return True

	def _click(self, h):
		try:
			if h['group'] == 'close':
				self._close()
			elif h['group'] == 'pill':
				if h['kind'] == 'mode':
					self.set_mode(h['value'])
				elif h['kind'] == 'scope':
					self.set_scope(h['value'])
				elif h['kind'] == 'whole':
					self.toggle_whole()
				elif h['kind'] == 'handles':
					self.toggle_handles()

		except Exception:
			print(traceback.format_exc())

	# - Drags ---------------------------------------------------------------
	def _drag_start(self, h):
		g = h['group']
		if g not in ('rotate', 'skew', 'free', 'origin') or not self.ready():
			return False
		if g == 'origin':
			self._press = {}
			return True
		centre = self.drag['press'] if g == 'free' else self.origin_point()
		layers, skipped = {}, []
		idx, box = self.cap['idx'], self.cap['box']
		for key in self.host.scope_layers(self.scope == SCOPE_ALL):
			paths = self.cap['paths'] if key is None else self.host.points(key)
			if key is not None and not compatible(self.cap['paths'], paths, idx):
				skipped.append(self.host.layer_name(key))
				continue
			kbox = box if key is None else node_bounds(paths, idx)
			layers[key] = {'paths': paths, 'centre': centre if key is None else map_point(centre, box, kbox)}
		self._press = {'centre': centre, 'layers': layers, 'skipped': skipped, 'ref': None,
		               'k': 1., 'alt_d0': None, 'alt_k0': 1.}		# handle length factor (Option)
		self.note = 'not compatible, left alone: {}'.format(', '.join(skipped)) if skipped else None
		self.host.begin_undo()			# one undo step per drag (all layers)
		return True

	def _angle(self, h, pt, shift):
		'''(kind, degrees) for the pointer at pt, from the press state; None
		while the freehand zero direction is not set yet.'''
		cx, cy = self._press['centre']
		px, py = self.drag['press']
		g = h['group']
		if g == 'free':
			if self._press['ref'] is None:
				if math.hypot(pt[0] - cx, pt[1] - cy) * self.scale < self.FREE_REF_PX:
					return None
				self._press['ref'] = math.atan2(pt[1] - cy, pt[0] - cx)
			a = norm_deg(math.degrees(math.atan2(pt[1] - cy, pt[0] - cx) - self._press['ref']))
			return ('rotate', snap_step(a, self.SNAP_ROTATE) if shift else a)
		if g == 'rotate':
			a = norm_deg(math.degrees(math.atan2(pt[1] - cy, pt[0] - cx) - math.atan2(py - cy, px - cx)))
			return ('rotate', snap_step(a, self.SNAP_ROTATE) if shift else a)
		# skew: the handle moves along its side; the arm is its distance from the centre
		sx, sy = code_sides(h['code'])
		hx, hy = self.frame_point(sx, sy, self.PAD_PX)
		x0, y0, x1, y1 = self.cap['box']
		if h['kind'] == 'skew_x':
			arm, move, span = hy - cy, pt[0] - px, y1 - y0
		else:
			arm, move, span = hx - cx, pt[1] - py, x1 - x0
		if abs(arm) * self.scale < self.SKEW_MIN_ARM_PX:
			arm = (sy or sx) * max(span, self._px(2. * self.SKEW_MIN_ARM_PX))
		a = om.clamp(math.degrees(math.atan(move / arm)), -self.SKEW_LIMIT, self.SKEW_LIMIT)	# the handle follows the pointer
		return (h['kind'], snap_step(a, self.SNAP_SKEW) if shift else a)

	def _apply(self, kind, value, final):
		'''Write the transform on every layer of the drag, from its snapshot.'''
		grid = self.host.grid() if final else 0
		idx, owners = self.cap['idx'], self.cap['owners']
		k = self._press.get('k', 1.)
		for key, snap in self._press['layers'].items():
			t = make_transform(kind, value, snap['centre'])
			moves = {}
			for pi in idx:
				nodes = snap['paths'][pi]
				for ni in idx[pi]:
					x, y = t.applyTransformation(nodes[ni][0], nodes[ni][1])
					oi = owners.get((pi, ni)) if k != 1. else None
					if oi is not None:		# the handle from its turned node, k times as long
						ox, oy = t.applyTransformation(nodes[oi][0], nodes[oi][1])
						x, y = ox + k * (x - ox), oy + k * (y - oy)
					moves[(pi, ni)] = (round_to(x, grid), round_to(y, grid))
			self.host.write(key, moves)
			if key is None:
				self._t = t

	def _drag_move(self, h, pt, shift, alt=False):
		if self._press is None:
			return
		if h['group'] == 'origin':
			self._origin_pt = (float(pt[0]), float(pt[1]))
			return
		self._pointer = (float(pt[0]), float(pt[1]))
		if h['group'] == 'free':
			self._tension(pt, alt)
		res = self._angle(h, pt, shift)
		if res is None:
			return
		self._value = res
		self._apply(res[0], res[1], False)

	def _tension(self, pt, alt):
		'''Option held: the handle length follows the distance from the centre
		(from where Option went down, so it never jumps); let go: it stays.'''
		pr = self._press
		if not (alt and self.tension_on()):
			pr['alt_d0'] = None
			return
		cx, cy = pr['centre']
		d = math.hypot(pt[0] - cx, pt[1] - cy) * self.scale
		if pr['alt_d0'] is None:
			pr['alt_d0'], pr['alt_k0'] = d, pr['k']
		pr['k'] = max(0., pr['alt_k0'] + (d - pr['alt_d0']) / self.TENSION_PX)

	def _drag_end(self, h, pt, shift):
		if self._press is None:
			return
		if h['group'] == 'origin':
			self.origin = self.snap_origin(self._origin_pt or pt)[0]
			self._origin_pt = None
			self._press = None
			return
		res = self._angle(h, pt, shift) or self._value
		if res is not None:
			self._apply(res[0], res[1], True)
			k = self._press.get('k', 1.)
			done = '{} {:.1f}° on {} layer{}'.format({'rotate': 'Rotated', 'skew_x': 'Skew X', 'skew_y': 'Skew Y'}[res[0]],
			                                       res[1], len(self._press['layers']), '' if len(self._press['layers']) == 1 else 's')
			done += ', handles {:.0f}%'.format(k * 100.) if k != 1. else ''
			self.note = done + ('; not compatible, left alone: ' + ', '.join(self._press['skipped']) if self._press['skipped'] else '')
		self.host.end_undo()
		self._press = self._t = self._value = self._pointer = None
		self.capture()
		self._rebaseline()

	# - Painting ----------------------------------------------------------
	def value_line(self):
		if self._value is not None:
			kind, value = self._value
			text = '{} {:+.1f}°'.format({'rotate': 'Rotate', 'skew_x': 'Skew X', 'skew_y': 'Skew Y'}[kind], value)
			n = len(self._press['layers'])
			if self._press.get('k', 1.) != 1. or self._press.get('alt_d0') is not None:
				text += '   handles {:.0f}%'.format(self._press['k'] * 100.)
			elif self.tension_on():
				text += '   Option: handle length'
			return text + '   {} layer{}'.format(n, '' if n == 1 else 's')
		cap = self.cap
		parts = ['{} node{} in {} contour{}'.format(cap['nodes'], '' if cap['nodes'] == 1 else 's',
		                                           cap['contours'], '' if cap['contours'] == 1 else 's'),
		         'Master' if self.scope == SCOPE_ACTIVE else 'All masters']
		if self.mode == MODE_FRAME:
			ox, oy = self.origin_point()
			parts.append('centre {}'.format(self.origin[1] if self.origin[0] == 'code' else '{:.0f}, {:.0f}'.format(ox, oy)))
		else:
			parts.append('press anywhere to set the centre and drag')
		return '   '.join(parts)

	def paint(self, dr):
		'''Draw through a drawer in font units. Drawer API (sizes in px):
			polygon(points, color, fill_alpha, dashed)   line(p0, p1, color, dashed)
			arc(cx, cy, r_px, a0_deg, a1_deg, color)       dot(x, y, r_px, color, fill_alpha)
			label(x, y, text, align, color) -> (x0, y0, x1, y1)    handle(h, hot)
		Colours are names: active, muted, error, text.'''
		if not self.active:
			return
		ready = self.ready()
		handles = self.layout()

		if not ready:
			x, y = self._strip_origin(False)
			right = max(h['x'] + self._px(h.get('hw', h['r'])) for h in handles) if handles else x
			dr.label(right + self._px(10.), y, 'Rotate Live: ' + (self.problem or 'select nodes to rotate'), 'LM', 'text')
		else:
			quad = [self._xf(self.frame_point(sx, sy, self.PAD_PX)) for sx, sy in ((-1, 1), (1, 1), (1, -1), (-1, -1))]
			if self.mode == MODE_FRAME:
				if self._t is not None:
					dr.polygon([self.frame_point(sx, sy, self.PAD_PX) for sx, sy in ((-1, 1), (1, 1), (1, -1), (-1, -1))],
					           'muted', 0., True)
				dr.polygon(quad, 'active', .06, False)
				if self._origin_pt is not None:
					_snap, near = self.snap_origin(self._origin_pt)
					for code in ORIGIN_CODES:
						x, y = self.frame_point(*code_sides(code))
						dr.dot(x, y, 4., 'active', 1. if code == near else .25)
			else:
				dr.polygon(quad, 'active', .03, True)

			if self._press and self._press.get('centre') is not None:
				self._paint_turn(dr)

			left = min(p[0] for p in quad)
			bottom = min(p[1] for p in quad)
			box = dr.label(left, bottom - self._px(10.), self.value_line(), 'TL', 'text')
			if self.note:
				dr.label(left, box[1] - self._px(4.), self.note, 'TL', 'error' if 'not compatible' in self.note else 'muted')

		for h in handles:
			dr.handle(h, h['key'] == self.hover_key or (self.drag is not None and self.drag['handle']['key'] == h['key']))

		if self.hover_key and self.drag is None:
			for h in handles:
				if h['key'] == self.hover_key and h['tooltip']:
					dx = h.get('hw', h['r']) + 4.
					dr.label(h['x'] + self._px(dx), h['y'] + self._px(h['r'] + 2.), h['tooltip'], 'BL', 'text')
					break

	def _paint_turn(self, dr):
		'''During a rotate drag: the centre, the arm to the pointer and the arc.'''
		cx, cy = self._press['centre']
		g = self.drag['handle']['group'] if self.drag else None
		if g == 'free':
			dr.dot(cx, cy, 4., 'active', 1.)
		if self._value is None or self._value[0] != 'rotate' or self.drag is None:
			return
		value = self._value[1]
		if g == 'free':
			a0 = math.degrees(self._press['ref'] or 0.)
		else:
			px, py = self.drag['press']
			a0 = math.degrees(math.atan2(py - cy, px - cx))
		r_px = 60.
		arm = self._px(r_px)
		if g == 'free' and self._pointer is not None:
			# Freehand: both arms reach the pointer (with Shift the moving arm
			# keeps the snapped angle, at the pointer's distance)
			arm = math.hypot(self._pointer[0] - cx, self._pointer[1] - cy)
			r_px = min(r_px, arm * self.scale)
		for a in (a0, a0 + value):
			p = (cx + arm * math.cos(math.radians(a)), cy + arm * math.sin(math.radians(a)))
			dr.line((cx, cy), p, 'active', a == a0)
		dr.arc(cx, cy, r_px * .7, a0, a0 + value, 'active')
		mid = math.radians(a0 + value * .5)
		dr.label(cx + self._px(r_px * .85) * math.cos(mid), cy + self._px(r_px * .85) * math.sin(mid),
		         '{:+.1f}°'.format(value), 'LM', 'text')
