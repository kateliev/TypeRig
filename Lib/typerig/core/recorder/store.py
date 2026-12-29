# MODULE: TypeRig / Core / Recorder / Store
# -----------------------------------------------------------
# Files of one recording session and how to write and read them.
#
#   session.json    format, font, versions, start, stop   (start and stop)
#   states.jsonl    unique states, one {"h": hash, "s": state} per line
#   events.jsonl    one event per line
#   edits.json      review decisions (written by the review only)
#
# states.jsonl and events.jsonl are append-only and flushed after
# every line; a state is always written before the event that
# refers to it. A crash costs at most the last line: the reader
# accepts a broken last line and a session without a stop time.
#
# Recordings hold real outlines, as confidential as the font.
# Every session folder, and the <font>.recordings folder that holds
# it, gets a .gitignore that ignores everything: a recording next
# to a font inside a git repository is never committed by accident.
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

import io
import json
import os

from typerig.core.recorder import model

# - Init --------------------------------
__version__ = '1.0.0'

SESSION_FILE = 'session.json'
STATES_FILE = 'states.jsonl'
EVENTS_FILE = 'events.jsonl'
EDITS_FILE = 'edits.json'
GITIGNORE_FILE = '.gitignore'
RECORDINGS_SUFFIX = '.recordings'
GITIGNORE_TEXT = ('# TypeRig Recorder: recordings contain real outlines - keep them out of git.\n'
				  '# Delete this file only if you really want to version this folder.\n'
				  '*\n')

# - Helpers -----------------------------
def _dumps(obj):
	return json.dumps(obj, ensure_ascii=False, separators=(',', ':'), allow_nan=False)

def write_json_atomic(path, obj):
	'''Write JSON through a temporary file, then replace: never a half file.'''
	tmp = path + '.tmp'
	with io.open(tmp, 'w', encoding='utf-8', newline='\n') as fh:
		fh.write(json.dumps(obj, ensure_ascii=False, indent=1, sort_keys=False))
		fh.write('\n')
		fh.flush()
		os.fsync(fh.fileno())
	os.replace(tmp, path)

def read_json(path, default=None):
	if not os.path.isfile(path): return default
	with io.open(path, 'r', encoding='utf-8') as fh:
		return json.load(fh)

def read_jsonl(path):
	'''(records, warnings). A broken last line is expected after a crash;
	a broken line elsewhere is skipped and reported.'''
	records, warnings = [], []
	if not os.path.isfile(path): return records, warnings
	with io.open(path, 'r', encoding='utf-8') as fh:
		lines = fh.read().split('\n')
	while lines and not lines[-1].strip():
		lines.pop()
	for i, line in enumerate(lines):
		if not line.strip(): continue
		try:
			records.append(json.loads(line))
		except ValueError:
			last = i == len(lines) - 1
			warnings.append('{}: {} line {} ignored'.format(os.path.basename(path), 'broken last' if last else 'broken', i + 1))
	return records, warnings

def protect_folder(folder):
	'''Write a .gitignore that ignores everything in folder (never replaces one).'''
	path = os.path.join(folder, GITIGNORE_FILE)
	if os.path.exists(path): return False
	with io.open(path, 'w', encoding='utf-8', newline='\n') as fh:
		fh.write(GITIGNORE_TEXT)
	return True

# - Writer ------------------------------
class SessionWriter(object):
	'''Appends states and events of one session. Not thread-safe; call
	from the editor's main thread only.'''

	def __init__(self, folder, meta):
		self.folder = folder
		if not os.path.isdir(folder): os.makedirs(folder)
		protect_folder(folder)
		parent = os.path.dirname(os.path.abspath(folder))
		if parent.endswith(RECORDINGS_SUFFIX): protect_folder(parent)
		self.meta = dict(meta)
		self.meta.setdefault('format', model.FORMAT_VERSION)
		self.meta.setdefault('start', model.now_iso())
		self.meta.setdefault('stop', None)
		self.known = set()
		self.next_id = 0
		self.event_count = 0

		# - Resume an existing folder (e.g. after a recorder reload)
		old_states, _ = read_jsonl(os.path.join(folder, STATES_FILE))
		self.known.update(r.get('h') for r in old_states)
		old_events, _ = read_jsonl(os.path.join(folder, EVENTS_FILE))
		if old_events:
			self.next_id = max(e.get('id', 0) for e in old_events) + 1
			self.event_count = len(old_events)

		self._states = io.open(os.path.join(folder, STATES_FILE), 'a', encoding='utf-8', newline='\n')
		self._events = io.open(os.path.join(folder, EVENTS_FILE), 'a', encoding='utf-8', newline='\n')
		write_json_atomic(os.path.join(folder, SESSION_FILE), self.meta)

	@property
	def closed(self):
		return self._events is None

	def _line(self, fh, obj):
		fh.write(_dumps(obj))
		fh.write('\n')
		fh.flush()
		try:
			os.fsync(fh.fileno())
		except OSError:
			pass

	def put_states(self, objs):
		'''Write the states {hash: state} that are not in the file yet.'''
		for h, obj in objs.items():
			if h in self.known: continue
			self._line(self._states, {'h': h, 's': obj})
			self.known.add(h)

	def new_id(self):
		eid = self.next_id
		self.next_id += 1
		return eid

	def put_event(self, event, states=None):
		'''Write the states the event needs, then the event.'''
		if self.closed: raise IOError('Session is closed')
		if states: self.put_states(states)
		self._line(self._events, event)
		self.event_count += 1
		return event

	def update_meta(self, **items):
		self.meta.update(items)
		write_json_atomic(os.path.join(self.folder, SESSION_FILE), self.meta)

	def close(self, **items):
		'''Write the stop time (and any items) and close the files.'''
		if self.closed: return
		self.meta['stop'] = model.now_iso()
		self.meta['events'] = self.event_count
		self.meta.update(items)
		try:
			write_json_atomic(os.path.join(self.folder, SESSION_FILE), self.meta)
		finally:
			for fh in (self._states, self._events):
				try:
					fh.close()
				except Exception:
					pass
			self._states = self._events = None

# - Reader ------------------------------
class Session(object):
	'''A recorded session as read from its folder.'''

	def __init__(self, folder, meta, states, events, warnings):
		self.folder = folder
		self.meta = meta
		self.states = states
		self.events = events
		self.warnings = warnings
		self.by_id = {e['id']: e for e in events}

	@property
	def complete(self):
		return bool(self.meta.get('stop'))

	def state(self, h):
		return self.states.get(h)

	def resolve(self, smap):
		'''{layer key: state} for a glyph state map; None stays None.'''
		if smap is None: return None
		return {k: self.states.get(h) for k, h in smap.items()}

	def steps(self):
		'''Events that change glyphs (everything except start and marker).'''
		return [e for e in self.events if e.get('kind') in model.CHANGE_KINDS]

def load_session(folder):
	'''Read a session folder. Never raises on a crash-shortened file; the
	problems are listed in Session.warnings.'''
	warnings = []
	meta = read_json(os.path.join(folder, SESSION_FILE))
	if meta is None:
		warnings.append('session.json missing')
		meta = {}
	if not meta.get('stop'):
		warnings.append('session has no stop time (recording interrupted or still running)')
	if meta.get('format', model.FORMAT_VERSION) > model.FORMAT_VERSION:
		warnings.append('session format {} is newer than this reader ({})'.format(meta.get('format'), model.FORMAT_VERSION))

	state_rows, w = read_jsonl(os.path.join(folder, STATES_FILE))
	warnings.extend(w)
	states = {}
	for r in state_rows:
		if isinstance(r, dict) and 'h' in r: states[r['h']] = r.get('s')

	events, w = read_jsonl(os.path.join(folder, EVENTS_FILE))
	warnings.extend(w)
	events = [e for e in events if isinstance(e, dict) and 'id' in e]
	events.sort(key=lambda e: e['id'])

	missing = set()
	for e in events:
		for g in e.get('glyphs') or []:
			for smap in (g.get('before'), g.get('after')):
				for h in (smap or {}).values():
					if h not in states: missing.add(h)
	if missing:
		warnings.append('{} state(s) referenced by events are missing from states.jsonl'.format(len(missing)))

	return Session(folder, meta, states, events, warnings)

# - Invariant ---------------------------
def check_invariant(events):
	'''For each glyph, the before of a step must equal the after of its
	previous step. Returns a list of violations:
		{'glyph', 'event', 'previous', 'layers': [changed keys] | None, 'reason'}
	A step whose before is None while an earlier state is known is reported
	too ('unknown before').'''
	last = {}		# glyph -> (event id, after map)
	out = []
	for e in events:
		for g in e.get('glyphs') or []:
			name = g.get('name')
			before, after = g.get('before'), g.get('after')
			if name in last:
				prev_id, prev_after = last[name]
				if before is None:
					out.append({'glyph': name, 'event': e['id'], 'previous': prev_id, 'layers': None,
								'reason': 'unknown before'})
				elif before != prev_after:
					out.append({'glyph': name, 'event': e['id'], 'previous': prev_id,
								'layers': model.changed_keys(prev_after, before), 'reason': 'lost change'})
			if after is not None:
				last[name] = (e['id'], after)
	return out

# - Edits -------------------------------
def load_edits(folder):
	return read_json(os.path.join(folder, EDITS_FILE), None) or {'format': model.FORMAT_VERSION, 'steps': {}, 'glyphs': {}}

def save_edits(folder, edits):
	edits = dict(edits)
	edits['format'] = model.FORMAT_VERSION
	edits['saved'] = model.now_iso()
	write_json_atomic(os.path.join(folder, EDITS_FILE), edits)
	return edits
