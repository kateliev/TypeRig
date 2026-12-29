# MODULE: TypeRig / Proxy / FontLab / Recorder / Panel
# -----------------------------------------------------------
# The small recorder window:
#
#   [ Record ] [ Stop  ]
#   REC 00:12:41
#   n - 27 steps
#   [ note             ]
#   [ Marker ] [ Review ]
#   folder ...
#
# Lean and tall: never more than two buttons side by side.
#
# No list of steps, no per-step input, no pop-ups while
# recording. Running the script again shows the same window and
# the running session; it never starts a second one.
#
# The window owns a QTimer connected to its own method: it is
# hidden, never destroyed (FL-native-panels.md section 8).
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
import os
import shutil
import subprocess
import sys

from PythonQt import QtCore, QtGui

import typerig
from typerig.proxy.fl.recorder import session as rs
from typerig.proxy.fl.recorder import state

# - Init --------------------------------
__version__ = '1.0.0'

APP_NAME = 'TypeRig Recorder'

def lib_folder():
	'''The folder that contains the typerig package (for PYTHONPATH).'''
	return os.path.dirname(os.path.dirname(os.path.abspath(typerig.__file__)))

def find_python():
	'''A standalone Python 3 for the review server, or None. FontLab's own
	sys.executable is the application, not an interpreter.'''
	exe = os.path.basename(sys.executable or '').lower()
	if exe.startswith('python'): return sys.executable
	for name in ('python3', 'python', 'py'):
		path = shutil.which(name)
		if path and 'windowsapps' not in path.lower(): return path		# skip the Store stub
	return None

def wrap_path(path):
	'''Path with zero-width spaces after each separator: QLabel word wrap only
	breaks at spaces, so a long path would be cut off in a narrow panel.'''
	return str(path or '').replace('\\', '\\\u200b').replace('/', '/\u200b')

def review_command(folder, python=None):
	python = python or find_python() or 'python'
	return [python, '-m', 'typerig.core.recorder', 'review', folder]

# - Window ------------------------------
class TRRecorderPanel(QtGui.QDialog):
	def __init__(self):
		QtGui.QDialog.__init__(self)
		self.setWindowTitle(APP_NAME)
		self.setObjectName('tr_recorder_panel')
		self.last_folder = None

		self.btn_record = QtGui.QPushButton('Record')
		self.btn_stop = QtGui.QPushButton('Stop')
		self.btn_marker = QtGui.QPushButton('Marker')
		self.btn_review = QtGui.QPushButton('Review')
		self.lbl_status = QtGui.QLabel('Not recording')
		self.lbl_status.setStyleSheet('font-weight: bold;')
		self.lbl_detail = QtGui.QLabel('')
		self.edt_note = QtGui.QLineEdit()
		self.edt_note.setPlaceholderText('marker note (optional)')
		self.lbl_folder = QtGui.QLabel('')
		self.lbl_folder.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
		self.lbl_folder.setWordWrap(True)
		self.edt_command = QtGui.QLineEdit()
		self.edt_command.setReadOnly(True)
		self.edt_command.hide()
		self.lbl_warning = QtGui.QLabel('')
		self.lbl_warning.setWordWrap(True)
		self.lbl_warning.setStyleSheet('color: #c03030;')

		self.lbl_folder.setStyleSheet('color: gray;')
		lay = QtGui.QGridLayout()
		lay.addWidget(self.btn_record, 0, 0)
		lay.addWidget(self.btn_stop, 0, 1)
		lay.addWidget(self.lbl_status, 1, 0, 1, 2)
		lay.addWidget(self.lbl_detail, 2, 0, 1, 2)
		lay.addWidget(self.edt_note, 3, 0, 1, 2)
		lay.addWidget(self.btn_marker, 4, 0)
		lay.addWidget(self.btn_review, 4, 1)
		lay.addWidget(self.lbl_folder, 5, 0, 1, 2)
		lay.addWidget(self.edt_command, 6, 0, 1, 2)
		lay.addWidget(self.lbl_warning, 7, 0, 1, 2)
		lay.setRowStretch(8, 1)
		self.setLayout(lay)

		self.btn_record.clicked.connect(self.record)
		self.btn_stop.clicked.connect(self.stop)
		self.btn_marker.clicked.connect(self.marker)
		self.edt_note.returnPressed.connect(self.marker)
		self.btn_review.clicked.connect(self.review)

		self.timer = QtCore.QTimer(self)
		self.timer.setInterval(500)
		self.timer.timeout.connect(self.refresh)
		self.timer.start()
		self.setMinimumWidth(190)
		self.setMaximumWidth(260)
		self.resize(210, 300)
		self.refresh()

	# - Actions -------------------------
	def record(self):
		if rs.current_session() is not None:
			self.refresh()
			return
		font, _ = state.current()
		if font is None:
			self.lbl_warning.setText('Open a font first.')
			return
		root = rs.default_root(state.font_path(font))
		if root is None:
			root = QtGui.QFileDialog.getExistingDirectory(self, 'The font was never saved: folder for recordings')
			if not root: return
			root = str(root)
		default = datetime.datetime.now().strftime('%Y-%m-%d %H-%M')
		name = QtGui.QInputDialog.getText(self, APP_NAME, 'Session name:', QtGui.QLineEdit.Normal, default)
		if name is None: return
		name = str(name).strip() or default
		try:
			s = rs.RecorderSession(rs.session_folder(root, name), name)
			s.exclude = [self]
			s.start()
		except Exception as e:
			self.lbl_warning.setText('Could not start: {}'.format(e))
			raise
		self.last_folder = s.folder
		self.edt_command.hide()
		self.refresh()

	def stop(self):
		s = rs.current_session()
		if s is None: return
		s.stop()
		self.last_folder = s.folder
		self.refresh()

	def marker(self):
		s = rs.current_session()
		if s is None: return
		s.marker(str(self.edt_note.text))
		self.edt_note.clear()

	def review(self):
		folder = self.last_folder
		if not folder: return
		python = find_python()
		cmd = review_command(folder, python)
		self.edt_command.setText(subprocess.list2cmdline(cmd) if os.name == 'nt' else ' '.join("'{}'".format(c) for c in cmd))
		self.edt_command.show()
		if python is None:
			self.lbl_warning.setText('No standalone Python 3 found: run the command above in a terminal.')
			return
		env = dict(os.environ)
		env['PYTHONPATH'] = lib_folder() + os.pathsep + env.get('PYTHONPATH', '')
		flags = 0x08000000 if os.name == 'nt' else 0		# CREATE_NO_WINDOW
		try:
			subprocess.Popen(cmd, env=env, cwd=folder, creationflags=flags, close_fds=True,
							 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
			self.lbl_warning.setText('Review opens in your browser. If it does not, run the command above.')
		except Exception as e:
			self.lbl_warning.setText('Could not start the review ({}): run the command above.'.format(e))

	# - Display -------------------------
	def refresh(self):
		s = rs.current_session()
		recording = s is not None
		self.btn_record.setEnabled(not recording)
		self.btn_stop.setEnabled(recording)
		self.btn_marker.setEnabled(recording)
		self.edt_note.setEnabled(recording)
		self.btn_review.setEnabled(not recording and bool(self.last_folder))
		if recording:
			st = s.status()
			e = int(st['elapsed'])
			self.lbl_status.setText('REC {:02d}:{:02d}:{:02d}'.format(e // 3600, e // 60 % 60, e % 60))
			self.lbl_detail.setText('{} - {} steps'.format(st['glyph'] or '-', st['steps']))
			self.last_folder = st['folder']
			self.lbl_folder.setText(wrap_path(st['folder']))
			self.lbl_folder.setToolTip(st['folder'])
			self.lbl_warning.setText(st['warnings'][-1] if st['warnings'] else '')
		else:
			last = rs.registry().get('session')
			if last is not None and last.folder == self.last_folder:
				self.lbl_status.setText('Stopped')
				self.lbl_detail.setText('{} steps'.format(last.steps))
			else:
				self.lbl_status.setText('Not recording')
				self.lbl_detail.setText('')
			self.lbl_folder.setText(wrap_path(self.last_folder))
			self.lbl_folder.setToolTip(self.last_folder or '')

def show():
	'''Show the recorder window (one per FontLab session).'''
	reg = rs.registry()
	panel = reg.get('panel')
	alive = False
	if panel is not None:
		try:
			panel.objectName
			alive = True
		except Exception:
			alive = False
	if not alive:
		panel = TRRecorderPanel()
		reg['panel'] = panel
	s = reg.get('session')
	if s is not None and getattr(s, 'folder', None): panel.last_folder = s.folder
	if s is not None and s.recording: s.exclude = [panel]
	panel.show()
	panel.raise_()
	panel.refresh()
	return panel
