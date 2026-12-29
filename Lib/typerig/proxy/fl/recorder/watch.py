# MODULE: TypeRig / Proxy / FontLab / Recorder / Watch
# -----------------------------------------------------------
# The timer of a recording (source D: state comparison).
#
# One QTimer, 250 ms, active glyph only:
#   - glyph or font changed       -> flush the glyph being left
#   - History panel position moved -> full comparison now
#   - cheap signature changed      -> remember the time
#   - signature still for `settle` seconds and no mouse button
#     down                         -> full comparison (flush)
# The active layer's signature is read every tick, all layers
# every 4th tick; full reads happen only at flush moments.
# No flush while a TypeRig action runs (modal dialogs keep the
# event loop going) or while a modal dialog is open.
#
# The timer lives on a hidden QWidget; on stop the widget is
# parked, never destroyed (FL-native-panels.md section 8).
# -----------------------------------------------------------
# (C) Vassil Kateliev, 2026       (http://www.kateliev.com)
# (C) Karandash Type Foundry      (http://www.karandash.eu)
# -----------------------------------------------------------
# www.typerig.com
# SPDX-License-Identifier: AGPL-3.0-only
#
# No warranties. By using this you agree
# that you use it at your own risk!

# - Dependencies -------------------------
from __future__ import absolute_import, print_function

import sys
import time

import fontlab as fl6
from PythonQt import QtCore, QtGui

from typerig.proxy.fl.gui import introspect
from typerig.proxy.fl.recorder import state

# - Init --------------------------------
__version__ = '1.0.0'

FULL_SIG_EVERY = 4			# ticks between all-layer signatures
MAINTAIN_EVERY = 8			# ticks between reload checks / context expiry
SCAN_EVERY = 16				# ticks between button rescans (new panels, rebuilt tabs)
HISTORY_VIEW_REFRESH = 16	# ticks between History panel lookups when it was not found

def modal_active():
	try:
		return QtGui.QApplication.activeModalWidget() is not None
	except Exception:
		return False

def mouse_down():
	try:
		buttons = QtGui.QApplication.mouseButtons()
	except Exception:
		return False
	try:
		return int(buttons) != 0
	except TypeError:
		return bool(buttons)

def pointer_on_canvas():
	'''True if the widget under the mouse pointer is a glyph canvas viewport.'''
	try:
		w = QtGui.QApplication.widgetAt(QtGui.QCursor.pos())
		return w is not None and fl6.flWorkspace.instance().getCanvasForViewport(w) is not None
	except Exception:
		return False

def _graveyard():
	reg = getattr(sys, '_typerig_recorder', None)
	if reg is None:
		reg = {'session': None, 'panel': None, 'graveyard': []}
		sys._typerig_recorder = reg
	return reg.setdefault('graveyard', [])

class _TimerHost(QtGui.QWidget):
	'''Never-shown owner of the timer (FontLab's PythonQt has no QtCore.QObject).'''
	def __init__(self):
		QtGui.QWidget.__init__(self)
		self.setObjectName('tr_recorder_timer')
		self.setAttribute(QtCore.Qt.WA_DontShowOnScreen, True)

class Watcher(object):
	def __init__(self, session):
		self.session = session
		self.host = None
		self.timer = None
		self.sig_active = None
		self.sig_full = None
		self.changed_at = None
		self.dirty = False
		self.hist = None
		self.hist_view = None
		self.n = 0
		self.costs = []			# ms per tick without flushes (last 2000)
		self.costs_all = []		# ms per tick with flushes
		self.cost_max = 0.
		self.font_warned = False

	# - Lifecycle -----------------------
	def start(self):
		self.host = _TimerHost()
		self.timer = QtCore.QTimer(self.host)
		self.timer.setInterval(int(self.session.settings['tick_ms']))
		self.timer.timeout.connect(self._tick)
		self.accept_current()
		self.timer.start()

	def stop(self):
		if self.timer is not None:
			self.timer.stop()
			try:
				self.timer.timeout.disconnect(self._tick)
			except Exception:
				pass
		if self.host is not None:
			self.host.hide()
			_graveyard().append(self.host)		# park: never destroy a timer owner
		self.timer = None
		self.host = None

	# - Helpers -------------------------
	def _history(self):
		if self.hist_view is None and self.n % HISTORY_VIEW_REFRESH == 0:
			self.hist_view = introspect.history_view()
		if self.hist_view is None: return None
		pos = introspect.history_position(self.hist_view)
		if pos is None: self.hist_view = None
		return pos

	def accept_current(self):
		'''Take the current glyph's signatures and history position as known.'''
		_, glyph = state.current()
		if glyph is None: return
		self.sig_active = state.signature(glyph, active_only=True)
		self.sig_full = state.signature(glyph)
		self.hist = self._history()
		self.dirty = False

	def sync_active(self):
		'''Notice a glyph change now (before a flush), not at the next tick.'''
		s = self.session
		font, glyph = state.current()
		if glyph is None or state.font_path(font) != s.font_path: return
		if glyph.name != s.active:
			s.on_glyph_change(glyph.name)
			self.accept_current()

	def tick_avg_ms(self):
		return round(sum(self.costs) / len(self.costs), 3) if self.costs else None

	def stats(self):
		'''Timer cost in ms: overhead per tick (without the flushes it triggered),
		the same with flushes, and the largest overhead of one tick.'''
		avg_all = round(sum(self.costs_all) / len(self.costs_all), 3) if self.costs_all else None
		return {'ticks': self.n, 'overhead_avg_ms': self.tick_avg_ms(), 'with_flush_avg_ms': avg_all,
				'overhead_max_ms': round(self.cost_max, 3)}

	# - Tick ----------------------------
	def _tick(self):
		t0 = time.perf_counter()
		f0 = self.session.flush_time
		try:
			self._tick_impl()
		except Exception:
			from typerig.proxy.fl.recorder.taps import report
			report('watch tick')
		ms = (time.perf_counter() - t0) * 1000.
		overhead = max(0., ms - (self.session.flush_time - f0))
		self.costs.append(overhead)
		self.costs_all.append(ms)
		if len(self.costs) > 2000:
			del self.costs[:1000]
			del self.costs_all[:1000]
		self.cost_max = max(self.cost_max, overhead)

	def _tick_impl(self):
		s = self.session
		if not s.recording: return
		self.n += 1
		if self.n % MAINTAIN_EVERY == 0: s.maintain(scan=self.n % SCAN_EVERY == 0)
		if s.action_tap.depth > 0 or modal_active(): return

		font, glyph = state.current()
		if glyph is None: return
		if state.font_path(font) != s.font_path:
			if not self.font_warned:
				self.font_warned = True
				s.warn('font', 'another font is active; only {} is recorded'.format(s.font_path or 'the start font'))
			return

		# - Glyph change
		if glyph.name != s.active:
			s.on_glyph_change(glyph.name)
			self.accept_current()
			return

		down = mouse_down()
		if down and pointer_on_canvas(): s.expire_contexts(force=True)

		# - History position moved: compare now (after the mouse is released)
		hist = self._history()
		if hist != self.hist and not down:
			self.hist = hist
			s.flush('history', hist=hist)
			self.sig_active = state.signature(glyph, active_only=True)
			self.sig_full = state.signature(glyph)
			self.dirty = False
			return

		# - Cheap signature
		sig = state.signature(glyph, active_only=True)
		full = state.signature(glyph) if self.n % FULL_SIG_EVERY == 0 else None
		now = time.time()
		if sig != self.sig_active or (full is not None and full != self.sig_full):
			self.sig_active = sig
			if full is not None: self.sig_full = full
			self.changed_at = now
			self.dirty = True
		elif self.dirty and not down and now - self.changed_at >= s.settings['settle']:
			self.dirty = False
			s.flush('settle')
