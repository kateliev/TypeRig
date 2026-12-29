# MODULE: TypeRig / Proxy / FontLab / GUI / Introspect
# -----------------------------------------------------------
# Read-only Qt helpers shared by devtools and the recorder:
# property-or-method access, top-level lookup, the FontLab
# History panel, and the control table of a widget tree
# (kind, label, tooltip, value).
#
# Moved here from typerig.proxy.fl.devtools (app.py, trpanel.py)
# so that TypeRig code can use them without importing devtools;
# devtools imports them from here, behaviour unchanged.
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

from PythonQt import QtGui

# - Init --------------------------------
__version__ = '1.0.0'

CONTROL_KINDS = ('QPushButton', 'QToolButton', 'QCheckBox', 'QRadioButton', 'QComboBox',
				 'QDoubleSpinBox', 'QSpinBox', 'QLineEdit', 'QSlider')
INPUT_KINDS = ('ComboBox', 'SpinBox', 'DoubleSpinBox', 'Slider', 'LineEdit')

# - Qt basics ---------------------------
def qv(obj, name):
	'''Property-or-method access: PythonQt exposes Qt properties as
	attributes (widget.visible) and plain methods as callables.'''
	value = getattr(obj, name)
	return value() if callable(value) else value

def app():
	return QtGui.QApplication.instance()

def top_level(title):
	'''Top-level widget whose window title equals title, or None.'''
	for w in app().topLevelWidgets():
		if str(qv(w, 'windowTitle')) == title:
			return w
	return None

# - History panel -----------------------
def history_view():
	'''The item view of FontLab's History panel, or None. The panel is a
	top-level widget even when it is closed (verified in FontLab 9).'''
	w = top_level('History')
	if w is None: return None
	for v in w.findChildren(QtGui.QAbstractItemView):
		if v.model() is not None: return v
	return None

def history(last=12):
	'''FontLab History panel: ([(row, text)], current row).
	Undo moves the current row up; rows below it are the redo stack.
	An undo that moves the row but leaves the data changed means the
	tool did not record its change for Undo: compare snapshots, do not
	trust the row alone.'''
	v = history_view()
	if v is None: return [], -1
	m = v.model()
	n = m.rowCount()
	rows = [(r, str(m.data(m.index(r, 0))).replace('\t', ' ')) for r in range(max(0, n - last), n)]
	return rows, v.currentIndex().row()

def history_position(view=None):
	'''(row count, current row, current row text) - cheap; None without the panel.'''
	v = view or history_view()
	if v is None: return None
	try:
		m = v.model()
		n = m.rowCount()
		cur = v.currentIndex().row()
		text = str(m.data(m.index(cur, 0))).replace('\t', ' ') if 0 <= cur < n else ''
		return (n, cur, text)
	except Exception:
		return None

# - Controls ----------------------------
def control_kind(w):
	for k in CONTROL_KINDS:
		cls = getattr(QtGui, k, None)
		if cls is not None and isinstance(w, cls): return k[1:]
	return None

def control_value(w, kind):
	try:
		if kind in ('CheckBox', 'RadioButton'): return bool(w.isChecked())
		if kind in ('PushButton', 'ToolButton'): return bool(w.isChecked()) if w.isCheckable() else None
		if kind == 'ComboBox': return str(qv(w, 'currentText'))
		if kind in ('SpinBox', 'DoubleSpinBox', 'Slider'): return qv(w, 'value')
		if kind == 'LineEdit': return str(qv(w, 'text'))
	except Exception:
		return '?'

def is_inner_edit(w):
	'''Line edits that belong to a spin box or combo box.'''
	if str(qv(w, 'objectName')) == 'qt_spinbox_lineedit': return True
	par = w.parentWidget()
	return par is not None and control_kind(par) == 'ComboBox'

def controls(root):
	'''Visible controls under root: [{'i', 'kind', 'text', 'tip', 'name', 'value', 'enabled', 'w'}].'''
	out = []
	for w in root.findChildren(QtGui.QWidget):
		k = control_kind(w)
		if k is None: continue
		if k == 'LineEdit' and is_inner_edit(w): continue
		try:
			if not w.isVisibleTo(root): continue
		except Exception:
			pass
		text = '' if k in INPUT_KINDS else str(qv(w, 'text'))
		out.append({'i': len(out), 'kind': k, 'text': text, 'tip': str(qv(w, 'toolTip')),
					'name': str(qv(w, 'objectName')), 'value': control_value(w, k),
					'enabled': bool(qv(w, 'enabled')), 'w': w})
	return out
