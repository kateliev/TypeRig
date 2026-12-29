# MODULE: TypeRig / Proxy / FontLab / Recorder / Session
# -----------------------------------------------------------
# One recording: start / stop, the flush rule, labelling, and
# ownership of every hook (taps, watcher).
#
# Flush rule: flush(reason) reads the current state of a glyph;
# if it differs from the last recorded state it writes one step
# (last state -> current) and updates the last state. Flushes
# happen before every TypeRig action (outermost call), when a
# TypeRig button is pressed, before a FontLab menu command runs
# and when a menu opens, when a change has settled, when the
# glyph changes (for the glyph being left), and on Stop. So
# "tool A, move nodes, tool B" never loses the moves.
#
# A change nobody can label is recorded as 'manual', never dropped.
#
# The running session is kept on sys (SESSION_ATTR) so that a
# re-run of the panel script finds it and reload_typerig() cannot
# orphan it. The recorder never changes the font.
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

import datetime
import inspect
import os
import platform
import re
import sys
import time

import fontlab as fl6
from PythonQt import QtCore, QtGui

from typerig.core.recorder import model, store
from typerig.proxy.fl.gui import introspect
from typerig.proxy.fl.recorder import state, taps
from typerig.proxy.fl.recorder.watch import Watcher, modal_active

# - Init --------------------------------
__version__ = '1.0.0'

SESSION_ATTR = '_typerig_recorder'

DEFAULTS = {
	'settle': 1.0,			# seconds a manual change must stay still
	'glyph_cap': 50,		# multi-glyph actions: glyphs captured before/after
	'tick_ms': 250,
	'context_ttl': 15.,		# seconds a pressed button / menu command may wait for its change
	'script_merge': 1.5,	# seconds: repeated script steps of one tool merge (sliders, live preview)
}

def registry():
	'''Recorder state on sys: {'session': RecorderSession | None, 'panel': ..., 'graveyard': []}.'''
	reg = getattr(sys, SESSION_ATTR, None)
	if reg is None:
		reg = {'session': None, 'panel': None, 'graveyard': []}
		setattr(sys, SESSION_ATTR, reg)
	return reg

def current_session():
	s = registry().get('session')
	return s if s is not None and s.recording else None

# - Paths -------------------------------
def safe_name(text):
	text = re.sub(r'[^\w\-. ]+', '_', str(text), flags=re.UNICODE).strip(' .')
	return text[:60] or 'session'

def default_root(font_path):
	'''<font folder>/<font name>.recordings, or None when the font was never saved.'''
	if not font_path or not os.path.isfile(font_path): return None
	folder, file_name = os.path.split(font_path)
	return os.path.join(folder, os.path.splitext(file_name)[0] + '.recordings')

def session_folder(root, name):
	stamp = datetime.datetime.now().strftime('%y%m%d-%H%M%S')
	return os.path.join(root, '{}-{}'.format(stamp, safe_name(name)))

# - Session -----------------------------
class RecorderSession(object):
	def __init__(self, folder, name, settings=None):
		self.folder = folder
		self.name = name
		self.settings = dict(DEFAULTS)
		self.settings.update(settings or {})
		self.recording = False
		self.writer = None
		self.font = None
		self.font_path = ''
		self.active = None				# active glyph name
		self.known = {}					# glyph name -> last recorded state map
		self.seen = {}					# glyph name -> {canonical state map: event id}
		self.sel_last = None
		self.hist_last = None
		self.warnings = []
		self._warned = set()
		self.started = None
		self.steps = 0
		self.flush_time = 0.			# ms spent in flush (to tell timer overhead from flush cost)

		# - Labelling contexts
		self.ui = None					# pressed TypeRig button
		self._ui_root = None			# its page, to read final values (never written out)
		self.cmd = None					# FontLab menu command about to run / just run
		self.scripts = []				# updateObject calls outside actions
		self.current = None				# token of the running action
		self.held = None				# script event held back for merging
		self._script_pending = False

		# - Hooks
		self.token = 'rec-{}'.format(int(time.time() * 1000))
		self.action_tap = taps.ActionTap(self._on_action_before, self._on_action_after, self._on_action_nested)
		self.update_tap = taps.UpdateTap(self._on_update)
		self.button_tap = taps.ButtonTap(self._on_pressed, self._on_clicked, self.token)
		self.menu_tap = taps.MenuTap(self._on_menu_triggered, self._on_menu_show)
		self.watcher = Watcher(self)
		self.exclude = []				# widgets whose buttons are not tapped (the recorder panel)

	# - Warnings ------------------------
	def warn(self, key, text):
		if key in self._warned: return
		self._warned.add(key)
		self.warnings.append(text)
		print('TypeRig Recorder: ' + text)

	# - Lifecycle -----------------------
	def start(self):
		font, glyph = state.current()
		if font is None: raise RuntimeError('No font is open')
		self.font, self.font_path = font, state.font_path(font)

		meta = {
			'format': model.FORMAT_VERSION,
			'name': self.name,
			'font': self._font_meta(font),
			'versions': self._versions(),
			'platform': platform.platform(),
			'settings': self.settings,
		}
		self.writer = store.SessionWriter(self.folder, meta)
		self.started = time.time()
		self.recording = True

		# - Hooks: a failing source gives one warning, the others go on
		self._try('actions', lambda: self.action_tap.install(taps.action_classes()))
		self._try('updateObject', self.update_tap.install)
		self._try('menus', lambda: self.menu_tap.install(main_window()))
		self._try('buttons', lambda: self.button_tap.scan(main_window(), self.exclude))

		# - First state
		entries, objs = [], {}
		if glyph is not None:
			self.active = glyph.name
			smap, o, sel = self._read(glyph, with_selection=True)
			self.known[glyph.name] = smap
			self._remember(glyph.name, smap, 0)
			self.sel_last = sel
			objs.update(o)
			entries.append(model.glyph_entry(glyph.name, None, smap))
		self.hist_last = introspect.history_position()
		ev = model.make_event(self.writer.new_id(), 'start', 'start', glyphs=entries,
							  active_layer=state.active_layer_name(glyph) if glyph is not None else None,
							  selection_after=self.sel_last, history=self._hist_field(None, self.hist_last))
		self.writer.put_event(ev, objs)
		self.watcher.start()
		registry()['session'] = self
		return self

	def stop(self):
		'''Flush, restore every hook, close the files. Safe to call twice.'''
		if not self.recording: return
		try:
			self.flush('stop')
		except Exception:
			taps.report('stop flush')
		self._release_held()
		self.recording = False
		for name, func in (('watcher', self.watcher.stop), ('actions', self.action_tap.remove),
						   ('updateObject', self.update_tap.remove), ('buttons', self.button_tap.remove),
						   ('menus', self.menu_tap.remove)):
			try:
				func()
			except Exception:
				taps.report('stop ' + name)
		left = self.action_tap.verify_removed()
		if left: self.warn('left', 'wrappers still present after Stop: {}'.format(', '.join(left)))
		try:
			self.writer.close(warnings=self.warnings, timer=self.watcher.stats())
		except Exception:
			taps.report('close')
		self.ui = self._ui_root = self.cmd = self.current = None
		self.scripts = []

	def _try(self, what, func):
		try:
			func()
		except Exception:
			taps.report('install ' + what)
			self.warn('install-' + what, 'capture of {} failed; recording continues without it'.format(what))

	def _font_meta(self, font):
		out = {'name': '', 'path': self.font_path}
		try:
			out['name'] = str(font.info.familyName or '')
			out['style'] = str(font.info.styleName or '')
		except Exception:
			pass
		try:
			out['masters'] = [str(m) for m in font.masters()]
		except Exception:
			try:
				out['masters'] = list(fl6.flPackage(font).masters)
			except Exception:
				out['masters'] = None
		return out

	def _versions(self):
		out = {'python': sys.version.split()[0]}
		try:
			a = QtGui.QApplication.instance()
			out['fontlab'] = '{} {}'.format(a.applicationName, a.applicationVersion).strip()
		except Exception:
			out['fontlab'] = None
		try:
			import typerig
			out['typerig'] = str(getattr(typerig, '__version__', ''))
		except Exception:
			out['typerig'] = None
		try:
			out['qt'] = str(QtCore.qVersion())
		except Exception:
			out['qt'] = None
		out['recorder'] = __version__
		return out

	# - Status for the panel ------------
	def status(self):
		return {'recording': self.recording, 'elapsed': (time.time() - self.started) if self.started else 0,
				'steps': self.steps, 'glyph': self.active, 'folder': self.folder, 'warnings': list(self.warnings)}

	# - Reading -------------------------
	def _read(self, glyph, with_selection=False):
		smap, objs = state.read_glyph(glyph)
		sel = state.selection(glyph) if with_selection else None
		return smap, objs, sel

	def _glyph(self, name):
		if self.font is None: return None
		return state.find_glyph(self.font, name)

	def _remember(self, name, smap, eid):
		self.seen.setdefault(name, {})[model.canonical(smap)] = eid

	def _hist_field(self, before, after):
		if before is None and after is None: return None
		return {'before': before[1] if before else None, 'after': after[1] if after else None,
				'title': after[2] if after else None}

	# - Flush ---------------------------
	def flush(self, reason, names=None, hist=None, unknown_changed=False):
		'''Record every change of the named glyphs (default: the active one) since
		its last recorded state as one step, labelled from the pending contexts.
		A glyph seen for the first time gets a baseline and no step, unless
		unknown_changed (an updateObject said it changed): then the step is
		written with before = None. Returns the written event or None.'''
		if not self.recording: return None
		t0 = time.perf_counter()
		try:
			return self._flush(reason, names, hist, unknown_changed)
		finally:
			self.flush_time += (time.perf_counter() - t0) * 1000.

	def _flush(self, reason, names, hist, unknown_changed):
		names = [n for n in (names or [self.active]) if n]
		entries, objs = [], {}
		sel_after = None
		for name in names:
			glyph = self._glyph(name)
			if glyph is None: continue
			is_active = name == self.active
			smap, o, sel = self._read(glyph, with_selection=is_active)
			if is_active: sel_after = sel
			before = self.known.get(name)
			if before == smap: continue
			if before is None and not unknown_changed:
				self.known[name] = smap
				self._remember(name, smap, -1)
				self.writer.put_states(o)
				continue
			entries.append(model.glyph_entry(name, before, smap))
			objs.update(o)
		if not entries:
			if sel_after is not None: self.sel_last = sel_after
			return None

		kind, title, fields = self._label(reason, hist)
		fields.setdefault('selection_before', self.sel_last)
		fields.setdefault('selection_after', sel_after)
		ev = self._write(kind, title, entries, objs, **fields)
		if sel_after is not None: self.sel_last = sel_after
		return ev

	def _label(self, reason, hist):
		'''(kind, title, event fields) from the pending contexts, consuming them.'''
		now_hist = hist or introspect.history_position()
		fields = {'history': self._hist_field(self.hist_last, now_hist)}
		# a pressed button labels only its own click; a menu command only its own run
		ui = self._ui_event() if reason in ('button', 'script') else None

		if self.cmd is not None and reason in ('command', 'history', 'settle', 'stop'):
			cmd, self.cmd = self.cmd, None
			kind = {'actionUndo': 'undo', 'actionRedo': 'redo'}.get(cmd['name'], 'command')
			fields['source'] = {'action': cmd['name'], 'menu': cmd['text']}
			return kind, cmd['text'] or cmd['name'], fields

		if self.scripts:
			calls, self.scripts = self.scripts, []
			first = calls[0]
			fields['source'] = {'file': first['file'], 'function': first['function'], 'messages': [c['message'] for c in calls]}
			if ui is not None:
				fields['ui'] = ui
				return 'button', ui['control'], fields
			return 'script', first['message'] or first['function'] or 'script', fields

		if ui is not None:
			fields['ui'] = ui
			return 'button', ui['control'], fields

		if reason == 'history' and self.hist_last is not None and now_hist is not None:
			n0, r0, _ = self.hist_last
			n1, r1, text = now_hist
			if n1 == n0 and r1 < r0: return 'undo', 'Undo (History)', fields
			if n1 == n0 and r1 > r0: return 'redo', 'Redo (History)', fields
			# a new History row nobody announced: a canvas edit (drag, tool) - keep FontLab's title
			if text: return 'manual', text, fields
		# any flush: if FontLab added a History row since the last step, its title names the edit
		if self.hist_last is not None and now_hist is not None and now_hist[1] > self.hist_last[1] and now_hist[2]:
			return 'manual', now_hist[2], fields
		return 'manual', '', fields

	def _ui_event(self):
		'''The pressed button as event data, with the control values read now
		(final values for sliders and live previews).'''
		if self.ui is None: return None
		ui = {k: v for k, v in self.ui.items() if not k.startswith('_')}
		if self._ui_root is not None:
			values = read_values(self._ui_root)
			if values is not None: ui['values'] = values
		return ui

	def _write(self, kind, title, entries, objs, **fields):
		'''Write one step (merging repeated script steps), update the known states.'''
		eid = None
		ev = model.make_event(0, kind, title, glyphs=entries,
							  active_layer=self._active_layer(), **fields)
		ev['t_end'] = ev['t_end'] or model.now_iso()

		# - Repeated script steps of one tool on the same glyphs merge into one
		if self.held is not None:
			h_ev, h_objs, h_time = self.held
			mergeable = (kind == 'script' and h_ev['kind'] == 'script' and h_ev['title'] == ev['title']
						 and (h_ev.get('source') or {}).get('function') == (ev.get('source') or {}).get('function')
						 and [g['name'] for g in h_ev['glyphs']] == [g['name'] for g in entries]
						 and time.time() - h_time <= self.settings['script_merge'])
			if mergeable:
				for hg, g in zip(h_ev['glyphs'], entries):
					hg['after'] = g['after']
				h_ev['t_end'] = ev['t_end']
				h_ev['selection_after'] = ev.get('selection_after')
				h_ev['merged'] = h_ev.get('merged', 1) + 1
				h_objs.update(objs)
				self.held = (h_ev, h_objs, time.time())
				for g in entries: self.known[g['name']] = g['after']
				return h_ev
			self._release_held()

		for g in entries:
			self.known[g['name']] = g['after']
		if kind == 'script':
			self.held = (ev, dict(objs), time.time())
			return ev
		return self._put(ev, objs)

	def _put(self, ev, objs):
		ev['id'] = self.writer.new_id()
		if ev['kind'] in ('undo', 'redo'): self._check_restore(ev)
		self.writer.put_event(ev, objs)
		for g in ev['glyphs']:
			if g.get('after') is not None: self._remember(g['name'], g['after'], ev['id'])
		if ev['kind'] in model.CHANGE_KINDS: self.steps += 1
		self.hist_last = introspect.history_position()
		self.watcher.hist = self.hist_last		# a History row made by a recorded step is not news
		return ev

	def _release_held(self):
		if self.held is None: return
		ev, objs, _ = self.held
		self.held = None
		self._put(ev, objs)

	def _check_restore(self, ev):
		'''Undo / redo must bring back a recorded state; otherwise it is a command.'''
		restores = {}
		for g in ev['glyphs']:
			known = self.seen.get(g['name'], {})
			key = model.canonical(g['after']) if g.get('after') else None
			if key is not None and key in known: restores[g['name']] = known[key]
		if len(restores) == len(ev['glyphs']):
			ev['restores'] = restores
		else:
			ev['note'] = (ev.get('note') or '') + '{} did not restore a recorded state'.format(ev['kind'])
			ev['kind'] = 'command'

	def _active_layer(self):
		g = self._glyph(self.active) if self.active else None
		return state.active_layer_name(g) if g is not None else None

	def tick_flush_held(self):
		'''Called by the watcher: write a held script step once it can no longer merge.'''
		if self.held is not None and time.time() - self.held[2] > self.settings['script_merge']:
			self._release_held()

	# - Glyph change --------------------
	def on_glyph_change(self, name):
		old = self.active
		if old is not None: self.flush('glyph change', names=[old])
		self.active = name
		glyph = self._glyph(name)
		if glyph is None: return
		smap, objs, sel = self._read(glyph, with_selection=True)
		self.sel_last = sel
		if name not in self.known:
			self.known[name] = smap		# baseline: the first step of this glyph starts here
			self._remember(name, smap, -1)
			self.writer.put_states(objs)
		elif self.known[name] != smap:
			# changed while we were not looking (another script, a font-window command)
			self.flush('glyph change', names=[name])
		self.hist_last = introspect.history_position()

	# - Markers -------------------------
	def marker(self, note=''):
		if not self.recording: return None
		self.flush('marker')
		self._release_held()
		ev = model.make_event(self.writer.new_id(), 'marker', 'marker', note=note or '',
							  active_layer=self._active_layer())
		return self.writer.put_event(ev)

	# - Contexts ------------------------
	def expire_contexts(self, force=False):
		ttl = self.settings['context_ttl']
		now = time.time()
		if self.ui is not None and (force or now - self.ui['_t'] > ttl):
			self.ui = self._ui_root = None
		if self.cmd is not None and (force or now - self.cmd['_t'] > ttl):
			self.cmd = None

	# - Source A ------------------------
	def _scope(self, params):
		'''(names to capture, all names, truncated) for an action's pMode.'''
		names = [self.active] if self.active else []
		if 'pMode' not in params: return names, names, False
		mode = params.get('pMode')
		try:
			if mode == 1:
				from typerig.proxy.fl.application.app import pWorkspace
				names = [str(g.name) for g in pWorkspace().getTextBlockGlyphs()]
			elif mode == 2:
				from typerig.proxy.fl.objects.font import pFont
				f = pFont()
				names = [str(f.fg.glyphs[i].name) for i in f.getSelectedIndices()]
			elif mode == 3:
				names = [str(g.name) for g in self.font.glyphs]
		except Exception:
			taps.report('glyph scope')
		names = list(dict.fromkeys(names))		# unique, in order
		if len(names) > self.settings['glyph_cap']:
			self.warn('cap', 'an action on {} glyphs: only the active glyph is captured (cap {})'.format(len(names), self.settings['glyph_cap']))
			return [self.active] if self.active else [], names, True
		if self.active and self.active not in names: names.append(self.active)
		return names, names, False

	def _on_action_before(self, cls, name, func, args, kwargs):
		if not self.recording: return None
		self.watcher.sync_active()
		params = taps.bind_args(func, args, kwargs)
		capture, all_names, truncated = self._scope(params)
		self.flush('action', names=capture)
		self._release_held()
		try:
			source_file = taps.short_path(inspect.getsourcefile(func))
		except Exception:
			source_file = None
		token = {
			'cls': cls.__name__, 'name': name, 'file': source_file,
			'args': {k: model.describe_value(v) for k, v in params.items()},
			'capture': capture, 'all': all_names if truncated else None, 'truncated': truncated,
			'before': {n: self.known.get(n) for n in capture},
			't': model.now_iso(), 'hist': introspect.history_position(),
			'sel': self.sel_last, 'ui': self._ui_event(), 'nested': [], 'messages': [],
		}
		self.current = token
		return token

	def _on_action_nested(self, cls, name):
		if self.current is not None:
			label = '{}.{}'.format(cls.__name__, name)
			if not self.current['nested'] or self.current['nested'][-1] != label:
				self.current['nested'].append(label)

	def _on_action_after(self, token, error):
		self.current = None
		if token is None or not self.recording: return
		entries, objs, sel_after = [], {}, None
		for n in token['capture']:
			glyph = self._glyph(n)
			if glyph is None: continue
			smap, o, sel = self._read(glyph, with_selection=(n == self.active))
			if n == self.active: sel_after = sel
			if smap == token['before'].get(n): continue
			entries.append(model.glyph_entry(n, token['before'].get(n), smap))
			objs.update(o)

		if not entries and error is None:
			return		# nothing changed: cancelled dialog, a getter
		if token['ui'] is not None: self.ui = self._ui_root = None		# consumed by the action

		hist = introspect.history_position()
		fields = {
			't': token['t'],
			'source': {'class': token['cls'], 'file': token['file'], 'function': token['name']},
			'args': token['args'],
			'ui': token['ui'],
			'history': self._hist_field(token['hist'], hist),
			'selection_before': token['sel'],
			'selection_after': sel_after,
			'truncated': token['truncated'],
			'error': None if error is None else {'type': type(error).__name__, 'message': str(error)[:500]},
			'extra': {'nested': token['nested'], 'messages': token['messages']},
		}
		if token['all'] is not None: fields['extra']['glyph_names'] = token['all']
		self._write('action', token['name'], entries, objs, **fields)
		if sel_after is not None: self.sel_last = sel_after
		self.scripts = []		# updateObject calls inside the action belong to it

	# - Source B ------------------------
	def _on_update(self, glyph_name, message, file_name, func_name):
		if not self.recording: return
		if self.action_tap.depth > 0:
			if self.current is not None: self.current['messages'].append(message)
			return
		self.scripts.append({'glyph': glyph_name, 'message': message, 'file': file_name, 'function': func_name})
		if not self._script_pending:
			self._script_pending = True
			QtCore.QTimer.singleShot(0, self._finalize_scripts)

	def _finalize_scripts(self):
		try:
			if not self.recording:
				self._script_pending = False
				return
			if modal_active():
				QtCore.QTimer.singleShot(200, self._finalize_scripts)
				return
			self._script_pending = False
			if not self.scripts: return
			self.watcher.sync_active()
			names = [self.active] + [c['glyph'] for c in self.scripts if c['glyph'] and c['glyph'] != self.active]
			names = list(dict.fromkeys(n for n in names if n))
			# a glyph never seen before has no earlier state: before = None
			self.flush('script', names=names, unknown_changed=True)
			self.scripts = []
		except Exception:
			taps.report('script finalize')

	def _on_pressed(self, button, root):
		if not self.recording: return
		self.watcher.sync_active()
		self.flush('button')
		self._release_held()
		page = page_of(button, root)
		self._ui_root = page
		self.ui = {'panel': taps.panel_of(button, root), 'control': taps.button_label(button),
				   'values': read_values(page) or {}, '_t': time.time()}

	def _on_clicked(self, button, root):
		if not self.recording or self.action_tap.depth > 0: return
		if modal_active():
			QtCore.QTimer.singleShot(200, lambda: self._on_clicked(button, root))
			return
		if self.scripts: self._finalize_scripts_now()
		self.flush('button')
		self.ui = self._ui_root = None

	def _finalize_scripts_now(self):
		names = [self.active] + [c['glyph'] for c in self.scripts if c['glyph'] and c['glyph'] != self.active]
		self.flush('script', names=list(dict.fromkeys(n for n in names if n)), unknown_changed=True)
		self.scripts = []

	# - Source C ------------------------
	def _on_menu_triggered(self, name, text):
		if not self.recording: return
		self.watcher.sync_active()
		self.flush('command')			# fires before the command runs: earlier changes are not its
		self._release_held()
		self.cmd = {'name': name, 'text': text, '_t': time.time()}
		QtCore.QTimer.singleShot(0, self._after_command)

	def _after_command(self):
		try:
			if not self.recording or self.cmd is None: return
			if modal_active():
				QtCore.QTimer.singleShot(200, self._after_command)
				return
			self.watcher.sync_active()
			if self.flush('command') is not None: self.watcher.accept_current()
			else: self.cmd = None		# ran and changed no glyph
		except Exception:
			taps.report('after command')

	def _on_menu_show(self):
		if not self.recording: return
		self.flush('menu')

	# - Maintenance (watcher, every ~2 s) -
	def maintain(self, scan=True):
		self.expire_contexts()
		self.tick_flush_held()
		try:
			if self.action_tap.stale():		# reload_typerig() replaced the classes
				self.action_tap.remove()
				self.action_tap.install(taps.action_classes())
			if self.update_tap.stale(): self.update_tap.install()
		except Exception:
			taps.report('re-wrap after reload')
		if not scan: return
		try:
			self.action_tap.install(taps.action_classes())		# action modules imported later
		except Exception:
			taps.report('wrap new action classes')
		try:
			self.button_tap.scan(main_window(), self.exclude)
		except Exception:
			taps.report('button scan')

# - Qt helpers --------------------------
def main_window():
	try:
		w = fl6.flWorkspace.instance().mainWindow
		w = w() if callable(w) else w
		if w is not None: return w
	except Exception:
		pass
	return fl6.MainWindow()

def page_of(button, root):
	'''The tab page that holds a button (its values are the tool's parameters), else root.'''
	w = button
	try:
		while w is not None and w is not root:
			par = w.parentWidget()
			if par is not None and isinstance(par, QtGui.QStackedWidget): return w
			w = par
	except Exception:
		pass
	return root

def read_values(root, limit=60):
	'''{label: value} of the visible input controls (and checkable buttons) under root.'''
	if root is None: return None
	try:
		rows = introspect.controls(root)
	except Exception:
		return None
	out = {}
	for c in rows:
		if c['kind'] in ('PushButton', 'ToolButton') and c['value'] is None: continue
		label = c['tip'].split('\n')[0].strip() or c['text'] or c['name'] or '{}#{}'.format(c['kind'], c['i'])
		key, n = label, 2
		while key in out:
			key = '{} ({})'.format(label, n)
			n += 1
		out[key] = c['value']
		if len(out) >= limit: break
	return out
