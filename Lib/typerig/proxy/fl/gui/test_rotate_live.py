# SPDX-License-Identifier: AGPL-3.0-only
# MODULE: TypeRig / Proxy / FontLab / GUI / Rotate Live - tests
# -----------------------------------------------------------
# Headless tests for rotate_live_controller.py - no FontLab, no Qt.
#   cd Lib/typerig/proxy/fl/gui && python -m pytest test_rotate_live.py
# (or just `python test_rotate_live.py`)
# What this cannot check (do it in FontLab): the canvas input routing,
# drawing, node writes and undo (rotate_live_canvas.py).
# -----------------------------------------------------------

from __future__ import division, print_function, unicode_literals

import math
import os
import sys

_LIB = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..', '..'))
if _LIB not in sys.path:
	sys.path.insert(0, _LIB)
sys.dont_write_bytecode = True

from typerig.proxy.fl.gui import rotate_live_controller as rl
from typerig.proxy.fl.gui.rotate_live_controller import RotateLiveController, MODE_FREE, MODE_FRAME, SCOPE_ALL


total, failed = [0], [0]


def check(name, cond, info=''):
	total[0] += 1
	print(('PASS' if cond else 'FAIL'), '-', name, info if not cond else '')
	if not cond:
		failed[0] += 1
	if __name__ != '__main__':
		assert cond, '{} {}'.format(name, info)


def near(a, b, tol=1e-6):
	return abs(a - b) <= tol


def square(x0, y0, s):
	'''A closed path: 4 on-curves, counter-clockwise.'''
	return [[x0, y0, True], [x0 + s, y0, True], [x0 + s, y0 + s, True], [x0, y0 + s, True]]


def curve_path():
	'''on, off, off, on, off, off (closed): two curve segments.'''
	return [[0, 0, True], [50, 0, False], [100, 50, False], [100, 100, True], [50, 100, False], [0, 50, False]]


class FakeHost(object):
	def __init__(self):
		self.layers = {None: [square(100, 100, 100), curve_path()],
		               'BOLD': [square(80, 80, 200), curve_path()],
		               'BAD': [square(0, 0, 10)[:3]]}
		self.sel = {(0, 0)}
		self.prefs = {}
		self.undo = []
		self.grid_value = 1.
		self.redraws = 0
		self.closed = False

	def target(self):
		return ('A', 'L1')

	def points(self, key):
		return [[tuple(n) for n in p] for p in self.layers[key]]

	def selection(self):
		return set(self.sel)

	def scope_layers(self, all_masters):
		return [None, 'BOLD', 'BAD'] if all_masters else [None]

	def layer_name(self, key):
		return key

	def write(self, key, moves):
		for (pi, ni), (x, y) in moves.items():
			self.layers[key][pi][ni][0] = x
			self.layers[key][pi][ni][1] = y

	def grid(self):
		return self.grid_value

	def begin_undo(self):
		self.undo.append('begin')

	def end_undo(self):
		self.undo.append('end')

	def geom_sig(self):
		return repr(self.layers[None])

	def sel_sig(self):
		return tuple(sorted(self.sel))

	def mouse_down(self):
		return False

	def close_tool(self):
		self.closed = True

	def redraw(self):
		self.redraws += 1

	def pref(self, key, default):
		return self.prefs.get(key, default)

	def set_pref(self, key, value):
		self.prefs[key] = value


def drag(ctl, a, b, steps=6, shift=False, cmd=False):
	ours = ctl.press(a, cmd=cmd)
	if not ours:
		return False
	for i in range(1, steps + 1):
		t = i / float(steps)
		ctl.move((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t), shift)
	ctl.release(b, shift)
	return True


def handle(ctl, key):
	return next(h for h in ctl.layout() if h['key'] == key)


def test_pure():
	paths = [square(0, 0, 10), curve_path()]
	check('affected: whole contour from one node', rl.affected_nodes(paths, {(0, 2)}, True) == {0: [0, 1, 2, 3]})
	check('affected: partial = the node only (lines)', rl.affected_nodes(paths, {(0, 2)}, False) == {0: [2]})
	check('affected: partial on-curve alone, no handles by default',
	      rl.affected_nodes(paths, {(1, 0)}, False) == {1: [0]})
	check('affected: Handles on: the on-curve takes its handles (wrap round)',
	      rl.affected_nodes(paths, {(1, 0)}, False, True) == {1: [0, 1, 5]})
	check('affected: a selected handle alone', rl.affected_nodes(paths, {(1, 2)}, False) == {1: [2]})
	t = rl.make_transform('rotate', 90., (10., 0.))
	x, y = t.applyTransformation(20., 0.)
	check('transform: rotate 90 about a centre', near(x, 10.) and near(y, 10.), (x, y))
	t = rl.make_transform('skew_x', 45., (0., 50.))
	x, y = t.applyTransformation(0., 150.)
	check('transform: skew X about a centre', near(x, 100.) and near(y, 150.), (x, y))
	t = rl.make_transform('skew_y', 45., (50., 0.))
	x, y = t.applyTransformation(150., 0.)
	check('transform: skew Y about a centre', near(x, 150.) and near(y, 100.), (x, y))
	check('map point: relative place', rl.map_point((150, 150), (100, 100, 200, 200), (80, 80, 280, 280)) == (180, 180))
	check('map point: degenerate axis keeps the offset', rl.map_point((5, 7), (0, 0, 0, 10), (20, 0, 20, 20)) == (25, 14))
	check('norm_deg', near(rl.norm_deg(270), -90) and near(rl.norm_deg(-190), 170) and near(rl.norm_deg(180), 180))


def test_frame_rotate():
	host = FakeHost()
	ctl = RotateLiveController(host)
	ctl.scale = 1.
	ctl.activate()
	check('frame: default mode, whole contours, master', ctl.mode == MODE_FRAME and ctl.whole and ctl.scope == 'active')
	check('frame: captured the whole square from one node', ctl.ready() and ctl.cap['idx'] == {0: [0, 1, 2, 3]})
	keys = [h['key'] for h in ctl.layout()]
	check('frame: 4 rotate corners, 4 skew bars, centre, chips',
	      sum(k.startswith('rot_') for k in keys) == 4 and sum(k.startswith('skew_') for k in keys) == 4
	      and 'origin' in keys and 'mode_free' in keys and 'scope_all' in keys and 'whole_whole' in keys, keys)
	tr = handle(ctl, 'rot_TR')
	# centre (150, 150); the TR corner is at 45 deg; drag it to 135 deg: +90
	r = math.hypot(tr['x'] - 150, tr['y'] - 150)
	end = (150 + r * math.cos(math.radians(135)), 150 + r * math.sin(math.radians(135)))
	drag(ctl, (tr['x'], tr['y']), end)
	sq = host.layers[None][0]
	check('frame: rotate +90 about the middle', [tuple(p[:2]) for p in sq] == [(200, 100), (200, 200), (100, 200), (100, 100)],
	      [tuple(p[:2]) for p in sq])
	check('frame: other path and other masters untouched', host.layers[None][1] == curve_path() and host.layers['BOLD'][0] == square(80, 80, 200))
	check('frame: one undo step', host.undo == ['begin', 'end'], host.undo)
	check('frame: integer positions after release', all(float(v).is_integer() for p in sq for v in p[:2]))


def test_frame_skew_and_origin():
	host = FakeHost()
	ctl = RotateLiveController(host)
	ctl.activate()
	# centre to the bottom-left corner: drop it near (100, 100)
	o = handle(ctl, 'origin')
	drag(ctl, (o['x'], o['y']), (104, 97))
	check('origin: snaps to BL within 10 px', ctl.origin == ('code', 'BL'), ctl.origin)
	o = handle(ctl, 'origin')
	drag(ctl, (o['x'], o['y']), (130, 170))
	check('origin: stays free when no frame point is near', ctl.origin == ('pt', 130., 170.), ctl.origin)
	ctl.press((130, 170), double=True)
	ctl.drag = None
	check('origin: double-click = middle', ctl.origin == ('code', 'CE'))
	o = handle(ctl, 'origin')
	drag(ctl, (o['x'], o['y']), (100, 100))
	tm = handle(ctl, 'skew_TM')
	arm = tm['y'] - 100.				# handle above the centre (BL)
	drag(ctl, (tm['x'], tm['y']), (tm['x'] + arm, tm['y']))			# 45 deg
	sq = host.layers[None][0]
	check('skew X 45 about BL: the base stays, the top moves by its height',
	      [tuple(p[:2]) for p in sq] == [(100, 100), (200, 100), (300, 200), (200, 200)], [tuple(p[:2]) for p in sq])
	host.undo = []
	rm = handle(ctl, 'skew_RM')
	drag(ctl, (rm['x'], rm['y']), (rm['x'], rm['y'] + 30), shift=True)
	check('skew Y with Shift: a 5 deg step', ctl.note.startswith('Skew Y') and near(float(ctl.note.split()[2][:-1]) % 5., 0.), ctl.note)


def test_free_and_scope():
	host = FakeHost()
	host.prefs[rl.PREF + 'mode'] = MODE_FREE
	ctl = RotateLiveController(host)
	ctl.activate()
	check('free: mode from the prefs; no frame handles', ctl.mode == MODE_FREE and not any(h['key'].startswith('rot_') for h in ctl.layout()))
	check('free: Cmd+press goes to the select tool', ctl.press((0, 0), cmd=True) is False)
	host.sel = set()
	ctl.tick()
	check('free: no selection = the press goes to the select tool', ctl.press((0, 0)) is False and not ctl.ready())
	host.sel = {(0, 0)}
	ctl.tick()
	ctl.set_scope(SCOPE_ALL)
	check('scope: saved', host.prefs[rl.PREF + 'scope'] == SCOPE_ALL)
	# press at the BL corner (100, 100); the zero direction is +x; end at +y: +90
	ctl.press((100, 100))
	for p in ((130, 100), (160, 100), (100, 160)):
		ctl.move(p)
	check('free: live value', ctl._value == ('rotate', 90.), ctl._value)
	ctl.release((100, 160))
	sq = host.layers[None][0]
	check('free: rotate +90 about the press point',
	      [tuple(p[:2]) for p in sq] == [(100, 100), (100, 200), (0, 200), (0, 100)], [tuple(p[:2]) for p in sq])
	bold = host.layers['BOLD'][0]
	check('all masters: the centre goes to the same place (BOLD BL corner)',
	      [tuple(p[:2]) for p in bold] == [(80, 80), (80, 280), (-120, 280), (-120, 80)], [tuple(p[:2]) for p in bold])
	check('all masters: incompatible layer left alone and named', host.layers['BAD'][0] == square(0, 0, 10)[:3] and 'BAD' in ctl.note, ctl.note)


def test_partial_and_cancel():
	host = FakeHost()
	host.prefs[rl.PREF + 'whole'] = False
	host.sel = {(1, 3)}
	ctl = RotateLiveController(host)
	ctl.activate()
	check('partial: the on-curve only (Handles off by default)', ctl.cap['idx'] == {1: [3]}, ctl.cap['idx'])
	h = handle(ctl, 'handles_handles')
	ctl.press((h['x'], h['y']))
	ctl.release((h['x'], h['y']))
	check('Handles chip: the on-curve and its two handles; saved', ctl.cap['idx'] == {1: [2, 3, 4]} and host.prefs[rl.PREF + 'handles'] is True, ctl.cap['idx'])
	ctl.toggle_whole()
	check('whole on: the whole curve path; no Handles chip', ctl.cap['idx'] == {1: [0, 1, 2, 3, 4, 5]} and host.prefs[rl.PREF + 'whole'] is True
	      and not any(h['key'] == 'handles_handles' for h in ctl.layout()))
	before = [list(p) for p in host.layers[None][1]]
	tr = handle(ctl, 'rot_TR')
	ctl.press((tr['x'], tr['y']))
	ctl.move((tr['x'] - 40, tr['y'] + 10))
	ctl.move((tr['x'] - 80, tr['y'] + 10))
	check('cancel: moved during the drag', host.layers[None][1] != before)
	ctl.escape()
	check('Esc in a drag: back to the press positions, tool stays', host.layers[None][1] == before and host.undo == ['begin', 'end'] and not host.closed)
	ctl.escape()
	check('Esc with no drag: closes the tool', host.closed)


def test_chips():
	host = FakeHost()
	ctl = RotateLiveController(host)
	ctl.activate()
	h = handle(ctl, 'mode_free')
	ctl.press((h['x'], h['y']))
	ctl.release((h['x'], h['y']))
	check('chip click: Freehand', ctl.mode == MODE_FREE and host.prefs[rl.PREF + 'mode'] == MODE_FREE)
	h = handle(ctl, 'scope_all')
	ctl.press((h['x'] + h['hw'] - 1, h['y']))
	ctl.release((h['x'] + h['hw'] - 1, h['y']))
	check('chip click at the pill end: All masters', ctl.scope == SCOPE_ALL)
	pills = [h for h in ctl.layout() if h['group'] == 'pill']
	overlap = any(a['x'] + a['hw'] > b['x'] - b['hw'] for a, b in zip(pills, pills[1:]))
	check('chips do not overlap', not overlap)


def test_tension():
	host = FakeHost()
	host.prefs.update({rl.PREF + 'mode': MODE_FREE, rl.PREF + 'whole': False, rl.PREF + 'handles': True})
	host.sel = {(1, 3)}				# on-curve (100, 100); handles (100, 50) before, (50, 100) after
	ctl = RotateLiveController(host)
	ctl.activate()
	check('tension: owners of the two handles', ctl.cap['owners'] == {(1, 2): 3, (1, 4): 3} and ctl.tension_on(), ctl.cap['owners'])
	# centre at (100, 0); zero direction +y; Option down at 100 px, out to 200 px: +100 % = 200 %
	ctl.press((100, 0))
	ctl.move((100, 20))
	ctl.move((100, 100), alt=True)
	ctl.move((100, 200), alt=True)
	check('tension: Option 100 px farther = 200 %', near(ctl._press['k'], 2.), ctl._press['k'])
	ctl.move((100, 250))				# Option up: the length stays, the angle still free
	check('tension: Option up keeps the length', near(ctl._press['k'], 2.))
	ctl.move((100, 250), alt=True)
	ctl.move((100, 200), alt=True)		# down again: on from 200 %, 50 px in = -50 %
	check('tension: Option again goes on from there', near(ctl._press['k'], 1.5), ctl._press['k'])
	ctl.release((100, 200))
	p = host.layers[None][1]
	check('tension: zero rotation; handles 1.5x from their node, node stays',
	      tuple(p[3][:2]) == (100, 100) and tuple(p[2][:2]) == (100, 25) and tuple(p[4][:2]) == (25, 100),
	      [tuple(q[:2]) for q in p])
	check('tension: note says it', 'handles 150%' in ctl.note, ctl.note)
	# Handles off: Option does nothing
	host2 = FakeHost()
	host2.prefs.update({rl.PREF + 'mode': MODE_FREE, rl.PREF + 'whole': False})
	host2.sel = {(1, 3)}
	c2 = RotateLiveController(host2)
	c2.activate()
	c2.press((100, 0)); c2.move((100, 20)); c2.move((100, 100), alt=True); c2.move((100, 300), alt=True)
	check('tension: off without the Handles chip', not c2.tension_on() and c2._press['k'] == 1.)
	c2.release((100, 300))


class Drawer(object):
	def __init__(self):
		self.calls = []

	def __getattr__(self, name):
		def f(*a, **k):
			self.calls.append(name)
			return (0, 0, 1, 1)
		return f


def test_paint():
	for mode in (MODE_FRAME, MODE_FREE):
		host = FakeHost()
		host.prefs[rl.PREF + 'mode'] = mode
		ctl = RotateLiveController(host)
		ctl.activate()
		dr = Drawer()
		ctl.paint(dr)
		check('paint {}: idle'.format(mode), 'label' in dr.calls and 'handle' in dr.calls)
		ctl.press((100, 100) if mode == MODE_FREE else (handle(ctl, 'rot_TR')['x'], handle(ctl, 'rot_TR')['y']))
		ctl.move((130, 100))
		ctl.move((100, 160))
		dr = Drawer()
		ctl.paint(dr)
		check('paint {}: during a rotate (arc)'.format(mode), 'arc' in dr.calls, dr.calls)
		ctl.release((100, 160))
	host = FakeHost()
	host.sel = set()
	ctl = RotateLiveController(host)
	ctl.activate()
	dr = Drawer()
	ctl.paint(dr)
	check('paint: nothing selected = chips and a message', 'label' in dr.calls and not ctl.ready())


if __name__ == '__main__':
	for test in (test_pure, test_frame_rotate, test_frame_skew_and_origin, test_free_and_scope,
	             test_partial_and_cancel, test_chips, test_tension, test_paint):
		test()
	print('{} / {} passed'.format(total[0] - failed[0], total[0]))
	sys.exit(1 if failed[0] else 0)
