# MODULE: TypeRig / Proxy / FontLab / Recorder / Taps
# -----------------------------------------------------------
# Hooks that label changes; none of them changes the font.
#
#   ActionTap     replaces the public methods of every
#                 TR*ActionCollector class in memory (source A)
#   UpdateTap     wraps pGlyph.updateObject (source B, scripts)
#   ButtonTap     pressed / clicked of buttons in TypeRig windows,
#                 toolbars and popups (source B)
#   MenuTap       QMenuBar.triggered (fires BEFORE the command
#                 runs, shortcuts included) and QMenu.aboutToShow
#                 of the FontLab menus (source C)
#
# Rules: the tool always runs; a recorder error is printed and
# swallowed; a tool error is re-raised unchanged; return values
# pass through; remove() restores the original objects.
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

import functools
import inspect
import os
import sys
import traceback

from PythonQt import QtGui

# - Init --------------------------------
__version__ = '1.0.0'

ACTION_PACKAGE = 'typerig.proxy.fl.actions'
GLYPH_MODULE = 'typerig.proxy.fl.objects.glyph'
TAP_MARK = '_tr_recorder_tap'		# attribute set on every wrapper function

def report(where):
	'''Print a recorder error without stopping anything.'''
	print('TypeRig Recorder: error in {} (the tool was not affected):'.format(where))
	traceback.print_exc()

def safe(where, func, *args, **kwargs):
	try:
		return func(*args, **kwargs)
	except Exception:
		report(where)
		return None

def short_path(path):
	'''Path from the "typerig" or "Scripts" folder on, with forward slashes.'''
	p = str(path or '').replace('\\', '/')
	for key in ('/typerig/', '/Scripts/'):
		i = p.rfind(key)
		if i >= 0: return p[i + 1:]
	return os.path.basename(p)

# - Source A: action classes ------------
def action_classes():
	'''TR*ActionCollector classes of the loaded action modules (discovered by name).'''
	out = []
	for mod_name, mod in list(sys.modules.items()):
		if mod is None or not mod_name.startswith(ACTION_PACKAGE + '.'): continue
		for name, obj in list(vars(mod).items()):
			if inspect.isclass(obj) and name.startswith('TR') and name.endswith('ActionCollector') and obj.__module__ == mod_name:
				out.append(obj)
	return out

class ActionTap(object):
	'''Wraps the public methods of the action classes.
	on_before(cls, name, func, args, kwargs) -> token
	on_after(token, error)
	on_nested(cls, name)    called for calls made inside another action'''

	def __init__(self, on_before, on_after, on_nested=None):
		self.on_before, self.on_after, self.on_nested = on_before, on_after, on_nested
		self.saved = []			# (cls, name, original descriptor, wrapper)
		self.depth = 0
		self.enabled = True

	def classes(self):
		seen, out = set(), []
		for cls, _, _, _ in self.saved:
			if id(cls) not in seen:
				seen.add(id(cls))
				out.append(cls)
		return out

	def install(self, classes):
		n = 0
		wrapped = set(id(c) for c in self.classes())
		for cls in classes:
			if id(cls) in wrapped: continue
			for name, item in list(vars(cls).items()):
				if name.startswith('_'): continue
				if isinstance(item, staticmethod): func = item.__func__
				elif inspect.isfunction(item): func = item		# called as Class.method(...)
				else: continue
				if getattr(func, TAP_MARK, False):		# stale wrapper left by an earlier session
					func = getattr(func, '__wrapped__', func)
					item = staticmethod(func)
				wrapper = staticmethod(self._wrap(cls, name, func))
				self.saved.append((cls, name, item, wrapper))
				setattr(cls, name, wrapper)
				n += 1
		return n

	def remove(self):
		'''Restore the original descriptors (only where ours is still in place).'''
		while self.saved:
			cls, name, item, wrapper = self.saved.pop()
			try:
				if vars(cls).get(name) is wrapper: setattr(cls, name, item)
			except Exception:
				report('ActionTap.remove')

	def verify_removed(self, classes=None):
		'''Names of methods that still carry a recorder wrapper (should be []).'''
		bad = []
		for cls in classes or action_classes():
			for name, item in vars(cls).items():
				func = item.__func__ if isinstance(item, staticmethod) else item
				if getattr(func, TAP_MARK, False): bad.append('{}.{}'.format(cls.__name__, name))
		return bad

	def stale(self):
		'''True if a wrapped class is no longer the one its module holds
		(reload_typerig() replaced it). Cheap: one lookup per class.'''
		for cls in self.classes():
			mod = sys.modules.get(cls.__module__)
			if mod is None or getattr(mod, cls.__name__, None) is not cls: return True
		return False

	def _wrap(self, cls, name, func):
		tap = self

		@functools.wraps(func)
		def run(*args, **kwargs):
			outer = tap.depth == 0 and tap.enabled
			token = None
			if outer:
				token = safe('action before', tap.on_before, cls, name, func, args, kwargs)
			elif tap.on_nested is not None and tap.enabled:
				safe('action nested', tap.on_nested, cls, name)
			tap.depth += 1
			error = None
			try:
				return func(*args, **kwargs)
			except BaseException as e:
				error = e
				raise
			finally:
				tap.depth -= 1
				if outer: safe('action after', tap.on_after, token, error)

		setattr(run, TAP_MARK, True)
		return run

def bind_args(func, args, kwargs):
	'''{parameter: value} with defaults filled in, or a positional fallback.'''
	try:
		bound = inspect.signature(func).bind(*args, **kwargs)
		bound.apply_defaults()
		return dict(bound.arguments)
	except Exception:
		out = {'arg%d' % i: a for i, a in enumerate(args)}
		out.update(kwargs)
		return out

# - Source B: updateObject --------------
class UpdateTap(object):
	'''Wraps pGlyph.updateObject: on_update(glyph name, message, caller file, caller function).
	The message FontLab gets is cut to 20 characters; the full one is kept here.'''

	def __init__(self, on_update):
		self.on_update = on_update
		self.cls = None
		self.original = None
		self.wrapper = None

	def install(self):
		mod = sys.modules.get(GLYPH_MODULE)
		if mod is None:
			mod = __import__(GLYPH_MODULE, fromlist=['pGlyph'])
		cls = mod.pGlyph
		if self.cls is cls and vars(cls).get('updateObject') is self.wrapper: return False
		self.remove()
		original = vars(cls)['updateObject']
		while getattr(original, TAP_MARK, False):		# stale wrapper left by an earlier session
			original = original.__wrapped__
		tap = self

		@functools.wraps(original)
		def updateObject(glyph_self, *args, **kwargs):
			result = original(glyph_self, *args, **kwargs)		# the change is already done; note it after
			try:
				message = args[1] if len(args) > 1 else kwargs.get('undoMessage', 'TypeRig')
				name = getattr(glyph_self, 'name', None)
				file_name, func_name = caller(sys._getframe(1))
				tap.on_update(name, str(message), file_name, func_name)
			except Exception:
				report('updateObject')
			return result

		setattr(updateObject, TAP_MARK, True)
		cls.updateObject = updateObject
		self.cls, self.original, self.wrapper = cls, original, updateObject
		return True

	def stale(self):
		mod = sys.modules.get(GLYPH_MODULE)
		return mod is not None and mod.pGlyph is not self.cls

	def remove(self):
		if self.cls is not None and vars(self.cls).get('updateObject') is self.wrapper:
			try:
				self.cls.updateObject = self.original
			except Exception:
				report('UpdateTap.remove')
		self.cls = self.original = self.wrapper = None

def caller(frame):
	'''(file, function) of the first frame outside the proxy objects and the recorder.'''
	skip = ('/typerig/proxy/fl/objects/', '/typerig/proxy/fl/recorder/')
	f = frame
	while f is not None:
		path = f.f_code.co_filename.replace('\\', '/')
		if not any(s in path for s in skip):
			return short_path(path), f.f_code.co_name
		f = f.f_back
	return None, None

# - Source B: buttons -------------------
def is_python_widget(w):
	'''Widgets made from Python classes (TypeRig panels, popups, scripts),
	not FontLab's own C++ widgets.'''
	try:
		return not type(w).__module__.startswith('PythonQt')
	except Exception:
		return False

def typerig_roots(main_window, exclude=()):
	'''Widgets whose buttons are tapped: Python top-level windows (TypeRig Panel,
	popups, TR tools), TypeRig tool bars and docks (objectName TR_...) and the
	TypeRig native panel (from native_panel's own state). Cheap: no walk over
	every widget of the main window.'''
	roots = []
	excluded = set(id(w) for w in exclude if w is not None)

	def add(w):
		try:
			if str(w.objectName).startswith('tr_recorder'): return		# the recorder's own window
		except Exception:
			return
		if w is not None and id(w) not in excluded and all(w is not r for r in roots): roots.append(w)

	for w in QtGui.QApplication.topLevelWidgets():
		try:
			if is_python_widget(w) and w.visible: add(w)		# type test first: no Qt call for FontLab's own
		except Exception:
			continue
	if main_window is not None:
		for cls in (QtGui.QToolBar, QtGui.QDockWidget):
			try:
				for w in main_window.findChildren(cls):
					if str(w.objectName).startswith('TR_'): add(w)
			except Exception:
				report('typerig_roots')
	np = sys.modules.get('typerig.proxy.fl.gui.native_panel')
	for st in list(getattr(np, '_STATE', {}).values()) if np is not None else []:
		for key in ('scroll', 'panel'):
			w = st.get(key) if isinstance(st, dict) else None
			try:
				if w is not None and w.visible: add(w)
			except Exception:
				continue
	return roots

def button_label(b):
	'''Readable control name: first tooltip line, else the text, else objectName.'''
	try:
		tip = str(b.toolTip).split('\n')[0].strip()
		text = str(b.text).replace('&', '').strip()
		name = str(b.objectName)
	except Exception:
		return '?'
	return tip or text or name or type(b).__name__

def panel_of(button, root):
	'''Name of the panel/tab a button lives in: the current tab title of the
	nearest tab widget, else the root window title / tool bar title.'''
	w = button
	try:
		while w is not None and w is not root:
			par = w.parentWidget()
			if par is not None and hasattr(par, 'tabText') and hasattr(par, 'indexOf'):
				i = par.indexOf(w)
				if i >= 0: return str(par.tabText(i))
			# TRVTabWidget / QTabWidget keep pages in a QStackedWidget
			if par is not None and isinstance(par, QtGui.QStackedWidget):
				tabs = par.parentWidget()
				if tabs is not None and hasattr(tabs, 'tabText') and hasattr(tabs, 'indexOf'):
					i = tabs.indexOf(w)
					if i >= 0: return str(tabs.tabText(i))
			w = par
	except Exception:
		pass
	try:
		return str(root.windowTitle) or str(root.objectName) or type(root).__name__
	except Exception:
		return None

class ButtonTap(object):
	'''Connects pressed / clicked of every button under the TypeRig roots, once.
	clicked is connected after the tool's own handler, so it runs after it.'''
	PROPERTY = 'tr_recorder_tap'

	def __init__(self, on_pressed, on_clicked, token):
		self.on_pressed, self.on_clicked = on_pressed, on_clicked
		self.token = token
		self.conns = []			# (button, pressed slot, clicked slot)
		self.counts = {}		# id(root) -> button count at the last scan

	def scan(self, main_window, exclude=()):
		'''Connect new buttons. A root whose button count did not change is skipped.'''
		n = 0
		for root in typerig_roots(main_window, exclude):
			try:
				buttons = root.findChildren(QtGui.QAbstractButton)
			except Exception:
				continue
			try:
				known = self.counts.get(id(root)) == len(buttons) and (not buttons or buttons[0].property(self.PROPERTY) == self.token)
			except Exception:
				known = False
			if known: continue
			self.counts[id(root)] = len(buttons)
			for b in buttons:
				try:
					if b.property(self.PROPERTY) == self.token: continue
				except Exception:
					continue
				self._connect(b, root)
				n += 1
		return n

	def _connect(self, b, root):
		tap = self

		def pressed():
			safe('button pressed', tap.on_pressed, b, root)

		def clicked(*_):
			safe('button clicked', tap.on_clicked, b, root)

		try:
			b.pressed.connect(pressed)
			b.clicked.connect(clicked)
			b.setProperty(self.PROPERTY, self.token)
			self.conns.append((b, pressed, clicked))
		except Exception:
			report('ButtonTap.connect')

	def remove(self):
		self.counts = {}
		while self.conns:
			b, pressed, clicked = self.conns.pop()
			for sig, slot in (('pressed', pressed), ('clicked', clicked)):
				try:
					getattr(b, sig).disconnect(slot)
				except Exception:
					pass		# button already destroyed
			try:
				b.setProperty(self.PROPERTY, None)
			except Exception:
				pass

# - Source C: menus ---------------------
class MenuTap(object):
	'''on_triggered(objectName, text) before a menu command runs (also for its
	shortcut); on_menu() when a FontLab menu is about to open.'''

	def __init__(self, on_triggered, on_menu):
		self.on_triggered, self.on_menu = on_triggered, on_menu
		self.conns = []

	def install(self, main_window):
		tap = self
		bar = main_window.menuBar()

		def triggered(action):
			try:
				name = str(action.objectName)
				text = str(action.text).replace('&', '').split('\t')[0]
			except Exception:
				name, text = '', ''
			safe('menu triggered', tap.on_triggered, name, text)

		def about():
			safe('menu about to show', tap.on_menu)

		bar.triggered.connect(triggered)
		self.conns.append((bar, 'triggered', triggered))
		for a in bar.actions():
			menu = a.menu()
			if menu is None: continue
			menu.aboutToShow.connect(about)
			self.conns.append((menu, 'aboutToShow', about))
		return len(self.conns)

	def remove(self):
		while self.conns:
			obj, sig, slot = self.conns.pop()
			try:
				getattr(obj, sig).disconnect(slot)
			except Exception:
				pass
