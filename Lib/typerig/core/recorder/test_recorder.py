# MODULE: TypeRig / Core / Recorder / Tests
# -----------------------------------------------------------
# Synthetic-data tests of the recorder core (no FontLab).
#   python Lib/typerig/core/recorder/test_recorder.py
#   python -m pytest Lib/typerig/core/recorder/test_recorder.py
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

import hashlib
import io
import json
import os
import shutil
import sys
import tempfile

_LIB = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
if _LIB not in sys.path: sys.path.insert(0, _LIB)

from typerig.core.recorder import model, store, clean, diff as rdiff

# - Init --------------------------------
__version__ = '1.0.0'

# - Builders ----------------------------
SQUARE = [(0, 0), (100, 0), (100, 100), (0, 100)]

def layer(name, points=SQUARE, adv=500, dx=0, dy=0, moved=None):
	'''A one-contour layer; moved: {node index: (dx, dy)}.'''
	nodes = []
	for i, (x, y) in enumerate(points):
		mx, my = (moved or {}).get(i, (0, 0))
		nodes.append(model.make_node(x + dx + mx, y + dy + my, 'on'))
	el = model.make_element([model.make_contour(nodes)], name='')
	return model.make_layer(name, flags=['master'], adv=adv, elements=[el])

def gstate(name, layers):
	'''(map, objs) for a glyph from [layer state].'''
	keys = model.layer_keys([l['name'] for l in layers])
	gobj = model.make_glyph(name, layers=keys)
	return model.glyph_state(gobj, dict(zip(keys, layers)))

class Rec(object):
	'''Writes a synthetic session into a temp folder.'''
	def __init__(self, folder=None):
		self.folder = folder or tempfile.mkdtemp(prefix='trrec_')
		self.w = store.SessionWriter(self.folder, {'name': 'test', 'font': {'name': 'Test', 'path': '-'}})
		self.cur = {}

	def start(self, glyphs):
		entries, objs = [], {}
		for name, layers in glyphs.items():
			smap, o = gstate(name, layers)
			objs.update(o)
			self.cur[name] = smap
			entries.append(model.glyph_entry(name, None, smap))
		self.w.put_event(model.make_event(self.w.new_id(), 'start', 'start', glyphs=entries), objs)

	def step(self, kind, title, changes, before=None, **kw):
		'''changes: {glyph: [layer states]} -> one event; returns its id.'''
		entries, objs = [], {}
		for name, layers in changes.items():
			smap, o = gstate(name, layers)
			objs.update(o)
			b = self.cur.get(name) if before is None else before.get(name, self.cur.get(name))
			entries.append(model.glyph_entry(name, b, smap))
			self.cur[name] = smap
		eid = self.w.new_id()
		self.w.put_event(model.make_event(eid, kind, title, glyphs=entries, **kw), objs)
		return eid

	def marker(self, note):
		self.w.put_event(model.make_event(self.w.new_id(), 'marker', 'marker', note=note))

	def stop(self):
		self.w.close()
		return store.load_session(self.folder)

def _cleanup(folder):
	shutil.rmtree(folder, ignore_errors=True)

def _file_hashes(folder):
	out = {}
	for name in sorted(os.listdir(folder)):
		if os.path.isdir(os.path.join(folder, name)): continue
		with open(os.path.join(folder, name), 'rb') as fh:
			out[name] = hashlib.sha1(fh.read()).hexdigest()
	return out

# - Model -------------------------------
def test_hash_stability():
	a = {'b': [1.0, 2.5], 'a': {'y': 'x', 'x': None}}
	b = {'a': {'x': None, 'y': 'x'}, 'b': [1.0, 2.5]}
	assert model.state_hash(a) == model.state_hash(b)
	l1 = layer('Black')
	l2 = json.loads(json.dumps(layer('Black')))		# through a file and back
	assert model.state_hash(l1) == model.state_hash(l2)
	# rounding and negative zero
	assert model.make_node(-0.0, 1.000049, 'on') == model.make_node(0, 1.0, 'on')
	assert model.rnd(1.23456789) == 1.2346
	assert model.state_hash(layer('Black', dx=0.00001)) == model.state_hash(layer('Black'))
	assert model.state_hash(layer('Black', dx=0.001)) != model.state_hash(layer('Black'))
	# known value: the format is a contract, a silent change must fail here
	assert model.state_hash({'a': 1}) == hashlib.sha1(b'{"a":1}').hexdigest()

def test_layer_keys_duplicates():
	assert model.layer_keys(['A', 'B', 'A', 'A']) == ['A', 'B', 'A [2]', 'A [3]']
	assert model.layer_keys(['A', 'A [2]', 'A']) == ['A', 'A [2]', 'A [3]']
	assert model.is_generated_layer('#instance') and not model.is_generated_layer('Black')

def test_layer_dedup_in_store():
	r = Rec()
	try:
		r.start({'n': [layer('Black'), layer('Bold')]})
		# Bold changes, Black does not: Black's state is not written again
		r.step('manual', '', {'n': [layer('Black'), layer('Bold', dx=10)]})
		r.step('manual', '', {'n': [layer('Black'), layer('Bold', dx=20)]})
		s = r.stop()
		rows, _ = store.read_jsonl(os.path.join(r.folder, store.STATES_FILE))
		hashes = [row['h'] for row in rows]
		assert len(hashes) == len(set(hashes))
		black = model.state_hash(layer('Black'))
		assert hashes.count(black) == 1
		# glyph obj (1) + Black + Bold x3
		assert len(hashes) == 5, len(hashes)
		assert s.resolve(s.events[2]['glyphs'][0]['after'])['Black'] == layer('Black')
	finally:
		_cleanup(r.folder)

def test_describe_value():
	class Live(object):
		def objectName(self): return 'panel_main'
		def __repr__(self): raise RuntimeError('never call repr')
	d = model.describe_value({'a': (1, 2.5, 'x'), 'w': Live(), 'n': float('nan')})
	assert d == {'a': [1, 2.5, 'x'], 'w': {'type': 'Live', 'name': 'panel_main'}, 'n': 'nan'}

# - Store -------------------------------
def test_truncated_last_line():
	r = Rec()
	try:
		r.start({'n': [layer('Black')]})
		r.step('manual', '', {'n': [layer('Black', dx=5)]})
		r.w.close()
		with io.open(os.path.join(r.folder, store.EVENTS_FILE), 'a', encoding='utf-8') as fh:
			fh.write('{"id": 2, "kind": "manu')		# crash in the middle of a line
		s = store.load_session(r.folder)
		assert len(s.events) == 2
		assert any('broken last line' in w for w in s.warnings), s.warnings
		assert s.complete
	finally:
		_cleanup(r.folder)

def test_missing_stop():
	r = Rec()
	try:
		r.start({'n': [layer('Black')]})
		r.step('manual', '', {'n': [layer('Black', dx=5)]})
		# no close(): FontLab crashed while recording
		r.w._events.close(); r.w._states.close()
		s = store.load_session(r.folder)
		assert not s.complete
		assert any('no stop time' in w for w in s.warnings)
		assert len(s.steps()) == 1
		clean.export(r.folder)		# export still works
	finally:
		_cleanup(r.folder)

def test_resume_writer_ids():
	r = Rec()
	try:
		r.start({'n': [layer('Black')]})
		r.w.close()
		w2 = store.SessionWriter(r.folder, {'name': 'again'})
		assert w2.new_id() == 1
		w2.close()
	finally:
		_cleanup(r.folder)

def test_invariant_violation():
	r = Rec()
	try:
		r.start({'n': [layer('Black')]})
		r.step('action', 'a', {'n': [layer('Black', dx=10)]})
		# a lost manual move: the next step starts from a state nobody recorded
		lost_before, _ = gstate('n', [layer('Black', dx=30)])
		eid = r.step('action', 'b', {'n': [layer('Black', dx=40)]}, before={'n': lost_before})
		s = r.stop()
		v = store.check_invariant(s.events)
		assert len(v) == 1 and v[0]['event'] == eid and v[0]['glyph'] == 'n', v
		assert v[0]['layers'] == ['Black'] and v[0]['reason'] == 'lost change'
		assert store.check_invariant(s.events[:2]) == []
	finally:
		_cleanup(r.folder)

# - Diff --------------------------------
def test_diff_groups_equal_moves():
	a = layer('Black')
	b = layer('Black', moved={0: (-8, 0), 3: (-8, 0), 1: (0, 2)})
	ch = rdiff.diff_layer(a, b)
	moves = [c for c in ch if c['what'] == 'move']
	assert len(moves) == 2
	assert moves[0]['dx'] == -8 and len(moves[0]['nodes']) == 2
	assert rdiff.describe(moves[0]) == '2 nodes, x -8'
	assert rdiff.describe(moves[1]) == '1 node, y +2'

def test_diff_near_moves_grouped():
	# a dragged on-curve node and its handles: almost the same offset
	a = layer('Black')
	b = layer('Black', moved={0: (2.8949, 36.5447), 1: (3.6416, 36.8333), 2: (2.8855, 36.5706), 3: (-20, 0)})
	moves = [c for c in rdiff.diff_layer(a, b) if c['what'] == 'move']
	assert len(moves) == 2, moves
	near = [c for c in moves if c.get('approx')][0]
	assert len(near['nodes']) == 3 and len(near['deltas']) == 3
	assert rdiff.describe(near) == '3 nodes, x ~+3.1 y ~+36.6', rdiff.describe(near)
	assert [c for c in moves if not c.get('approx')][0]['dx'] == -20

def test_diff_start_and_direction():
	a = layer('Black')
	b = layer('Black', points=SQUARE[2:] + SQUARE[:2])
	assert [c['what'] for c in rdiff.diff_layer(a, b)] == ['start']
	c = layer('Black', points=list(reversed(SQUARE)))
	assert [x['what'] for x in rdiff.diff_layer(a, c)] == ['direction']

def test_diff_glyph_groups_layers():
	m0, o0 = gstate('n', [layer('Black'), layer('Bold')])
	m1, o1 = gstate('n', [layer('Black', dx=-8), layer('Bold', dx=-8)])
	states = dict(o0); states.update(o1)
	d = rdiff.diff_glyph(states, m0, m1)
	assert d['text'] == ['4 nodes, x -8, layers Black, Bold'], d['text']
	assert rdiff.changed_nodes(d['layers']['Black']) == [[0, 0, 0], [0, 0, 1], [0, 0, 2], [0, 0, 3]]

# - Suggestions -------------------------
def test_wrong_tool_then_undo_suggested():
	r = Rec()
	try:
		r.start({'n': [layer('Black')]})
		a = r.step('action', 'good', {'n': [layer('Black', dx=10)]})
		wrong = r.step('action', 'wrong tool', {'n': [layer('Black', dx=10, moved={0: (5, 5)})]})
		undo = r.step('undo', 'Undo wrong tool', {'n': [layer('Black', dx=10)]})
		b = r.step('action', 'good 2', {'n': [layer('Black', dx=20)]})
		s = r.stop()
		sug = clean.suggest_removals(s)
		assert [x['ids'] for x in sug] == [[wrong, undo]], sug
		assert 'undone' in sug[0]['reason']
		# removing the suggested run is clean: no discontinuity
		edits = {'steps': {str(wrong): {'decision': 'remove'}, str(undo): {'decision': 'remove'}}}
		out = clean.apply_edits(s, edits)
		assert [st['ids'] for st in out['steps']] == [[a], [b]]
		assert not any(st['discontinuity'] for st in out['steps'])
	finally:
		_cleanup(r.folder)

def test_overlapping_ranges_longest_wins():
	r = Rec()
	try:
		r.start({'n': [layer('Black')]})
		s1 = r.step('manual', '', {'n': [layer('Black', dx=5)]})		# A -> B
		s2 = r.step('manual', '', {'n': [layer('Black')]})				# B -> A   (s1..s2 net zero)
		s3 = r.step('manual', '', {'n': [layer('Black', dx=5)]})		# A -> B   (s2..s3 net zero: B -> B)
		s4 = r.step('manual', '', {'n': [layer('Black', dx=9)]})		# B -> C
		s = r.stop()
		sug = clean.suggest_removals(s)
		# candidates: [s1,s2], [s2,s3]; overlapping and equally long -> earliest; none contains s4
		assert len(sug) == 1 and sug[0]['ids'] == [s1, s2], sug

		r2 = Rec()
		r2.start({'n': [layer('Black')]})
		t1 = r2.step('manual', '', {'n': [layer('Black', dx=5)]})		# A -> B
		t2 = r2.step('manual', '', {'n': [layer('Black', dx=7)]})		# B -> C
		t3 = r2.step('manual', '', {'n': [layer('Black', dx=5)]})		# C -> B  (t2..t3)
		t4 = r2.step('manual', '', {'n': [layer('Black')]})				# B -> A  (t1..t4, longest)
		s2_ = r2.stop()
		sug2 = clean.suggest_removals(s2_)
		assert [x['ids'] for x in sug2] == [[t1, t2, t3, t4]], sug2
		_cleanup(r2.folder)
	finally:
		_cleanup(r.folder)

def test_multi_glyph_steps():
	r = Rec()
	try:
		r.start({'n': [layer('Black')], 'o': [layer('Black', points=SQUARE[1:] + SQUARE[:1])]})
		o0 = layer('Black', points=SQUARE[1:] + SQUARE[:1])
		# step touches n and o; the undo restores only n -> not net zero for o
		m1 = r.step('action', 'both', {'n': [layer('Black', dx=3)], 'o': [layer('Black', dx=3)]})
		m2 = r.step('undo', 'undo n only', {'n': [layer('Black')]})
		s = r.stop()
		assert clean.suggest_removals(s) == []

		r2 = Rec()
		r2.start({'n': [layer('Black')], 'o': [o0]})
		k1 = r2.step('action', 'both', {'n': [layer('Black', dx=3)], 'o': [layer('Black', dx=3)]})
		k2 = r2.step('manual', 'other glyph', {'x': [layer('Black')]})
		k3 = r2.step('undo', 'undo both', {'n': [layer('Black')], 'o': [o0]})
		s2_ = r2.stop()
		sug = clean.suggest_removals(s2_)
		assert [x['ids'] for x in sug] == [[k1, k3]], sug
		assert sug[0]['glyphs'] == ['n', 'o']
		_cleanup(r2.folder)
	finally:
		_cleanup(r.folder)

# - Edits -------------------------------
def test_merge():
	r = Rec()
	try:
		r.start({'n': [layer('Black')]})
		m1 = r.step('action', 'mistake', {'n': [layer('Black', dx=50)]})
		m2 = r.step('manual', 'repair', {'n': [layer('Black', dx=12)]})
		m3 = r.step('action', 'next', {'n': [layer('Black', dx=20)]})
		s = r.stop()
		edits = {'steps': {str(m1): {'decision': 'merge', 'why': 'move stem'}, str(m2): {'title': 'move stem by 12'}}}
		out = clean.apply_edits(s, edits)
		assert [st['ids'] for st in out['steps']] == [[m1, m2], [m3]]
		merged = out['steps'][0]
		assert merged['kind'] == 'merged' and merged['title'] == 'move stem by 12'
		assert merged['why'] == 'move stem'
		g = merged['glyphs'][0]
		assert g['before'] == s.by_id[m1]['glyphs'][0]['before']
		assert g['after'] == s.by_id[m2]['glyphs'][0]['after']
		assert not merged['discontinuity'] and not out['steps'][1]['discontinuity']
		assert [p['id'] for p in merged['parts']] == [m1, m2]
	finally:
		_cleanup(r.folder)

def test_discontinuity_after_unclean_removal():
	r = Rec()
	try:
		r.start({'n': [layer('Black')], 'o': [layer('Black')]})
		a = r.step('action', 'a', {'n': [layer('Black', dx=10)]})
		b = r.step('manual', 'b', {'o': [layer('Black', dx=3)]})
		c = r.step('action', 'c', {'n': [layer('Black', dx=20)]})
		s = r.stop()
		out = clean.apply_edits(s, {'steps': {str(a): {'decision': 'remove'}}})
		by = {st['ids'][0]: st for st in out['steps']}
		assert by[c]['discontinuity'] is True		# a's effect remains in c's before
		assert by[b]['discontinuity'] is False		# o was never touched by a
		assert out['removed'] == [a]
		# removing the first step of a glyph is also caught (baseline = start state)
		cl = clean.build_clean(s, {'steps': {str(a): {'decision': 'remove'}}})
		assert [st['discontinuity'] for st in cl['steps']] == [False, True]
	finally:
		_cleanup(r.folder)

def test_edits_never_change_original_files():
	r = Rec()
	try:
		r.start({'n': [layer('Black')]})
		a = r.step('action', 'a', {'n': [layer('Black', dx=10)]})
		r.marker('stem done')
		b = r.step('action', 'b', {'n': [layer('Black', dx=20)]})
		s = r.stop()
		before = _file_hashes(r.folder)
		store.save_edits(r.folder, {'steps': {str(a): {'decision': 'remove', 'why': 'oops'}}, 'glyphs': {'n': {'control': True}}})
		clean_path, summary_path = clean.export(r.folder)
		after = _file_hashes(r.folder)
		for name in (store.SESSION_FILE, store.STATES_FILE, store.EVENTS_FILE):
			assert before[name] == after[name], name
		assert set(after) - set(before) == {store.EDITS_FILE, clean.CLEAN_FILE, clean.SUMMARY_FILE}
		assert os.path.isdir(os.path.join(r.folder, 'core'))
		# decisions can be taken back: an empty edits file gives every step again
		store.save_edits(r.folder, {'steps': {}, 'glyphs': {}})
		cl = clean.build_clean(store.load_session(r.folder))
		assert [st['ids'] for st in cl['steps']] == [[a], [b]]
		assert _file_hashes(r.folder)[store.EVENTS_FILE] == before[store.EVENTS_FILE]
	finally:
		_cleanup(r.folder)

def test_export_content():
	r = Rec()
	try:
		r.start({'n': [layer('Black'), layer('Bold')]})
		a = r.step('action', 'contour_bool', {'n': [layer('Black', dx=-8), layer('Bold')]},
				   source={'class': 'TRContourActionCollector', 'file': 'typerig/proxy/fl/actions/contour.py'},
				   args={'pMode': 0, 'pLayers': [True, False, False, False], 'operation': 'subtract'})
		r.marker('first stem')
		b = r.step('manual', '', {'n': [layer('Black', dx=-8, moved={1: (0, 4)}), layer('Bold')]})
		s = r.stop()
		store.save_edits(r.folder, {'steps': {str(b): {'why': 'fix the join'}}, 'glyphs': {'o': {'control': True}}})
		clean_path, summary_path = clean.export(r.folder)
		with io.open(clean_path, encoding='utf-8') as fh: cl = json.load(fh)
		assert cl['format'] == model.FORMAT_VERSION
		assert cl['conventions']['node_types']['curve'].startswith('cubic off-curve handle')
		assert [st['n'] for st in cl['steps']] == [1, 2]
		g = cl['steps'][0]['glyphs'][0]
		assert g['text'] == ['4 nodes, x -8, layer Black'], g['text']
		for smap in (g['before'], g['after']):
			for h in smap.values(): assert h in cl['states']
		assert cl['markers'][0]['after_step'] == 1
		assert cl['glyphs']['o'] == {'control': True, 'steps': []}
		with io.open(summary_path, encoding='utf-8') as fh: md = fh.read()
		assert '1. [action] contour_bool (operation="subtract")' in md
		assert 'why: fix the join' in md and '-- marker: first stem' in md
		assert 'Control glyphs' in md
	finally:
		_cleanup(r.folder)

# - Core XML ----------------------------
def test_core_xml_round_trip():
	from typerig.core.recorder import coreio
	from typerig.core.objects.glyph import Glyph
	from typerig.core.base.lib_keys import RECORDER_LAYER_FLAGS_LIB_KEY, RECORDER_LAYER_METRICS_LIB_KEY, RECORDER_ELEMENT_LIB_KEY
	nodes = [model.make_node(0, 0, 'on', True, 'start'), model.make_node(20, 50, 'curve'), model.make_node(80, 50, 'curve'),
			 model.make_node(100, 0, 'on'), model.make_node(50, -30, 'off')]
	outline = model.make_element([model.make_contour(nodes, True)], name='stem', ref='stem data', tx=[1, 0, 0.2, 1, 10, -5])
	comp = model.make_element([], name='', ref='glyph:acute', tx=[1, 0, 0, 1, 120, 600])
	black = model.make_layer('Black', ['master'], 560, None, {'left': '=n', 'right': ''}, [outline, comp], [['top', 280, 700]], [['g', 0, 500, 0]])
	mask = model.make_layer('mask.Black', ['mask', 'service'], 560, 900, {}, [], [], [])
	smap, objs = model.glyph_state(model.make_glyph('n', [110], 241, ['Black', 'mask.Black']), {'Black': black, 'mask.Black': mask})

	g = Glyph.from_XML(coreio.glyph_xml(objs, smap))
	assert g.name == 'n' and list(g.unicodes) == [110] and g.mark
	assert [l.name for l in g.layers] == ['Black', 'mask.Black']
	lb = g.layers[0]
	assert lb.advance_width == 560
	assert lb.lib[RECORDER_LAYER_FLAGS_LIB_KEY] == ['master'] and lb.lib[RECORDER_LAYER_METRICS_LIB_KEY] == {'left': '=n'}
	s0, s1 = lb.shapes
	assert s0.name == 'stem data' and s0.lib[RECORDER_ELEMENT_LIB_KEY] == {'name': 'stem', 'ref': 'stem data'}
	assert [(n.x, n.y, n.type, bool(n.smooth)) for n in s0.contours[0].nodes] == [(0, 0, 'on', True), (20, 50, 'curve', False), (80, 50, 'curve', False), (100, 0, 'on', False), (50, -30, 'off', False)]
	assert s0.contours[0].nodes[0].name == 'start' and s0.contours[0].closed
	assert s1.component == 'acute' and s1.transform.applyTransformation(0, 0) == (120.0, 600.0)
	assert s0.transform.applyTransformation(0, 10) == (12.0, 5.0)
	assert [(a.name, a.x, a.y) for a in lb.anchors] == [('top', 280, 700)]
	assert g.layers[1].advance_height == 900

def test_export_writes_core_xml():
	from typerig.core.objects.glyph import Glyph
	r = Rec()
	try:
		r.start({'n': [layer('Black')]})
		a = r.step('action', 'a', {'n': [layer('Black', dx=10)]})
		b = r.step('action', 'b', {'n': [layer('Black', dx=20)]})
		r.stop()
		clean_path, _ = clean.export(r.folder)
		with io.open(clean_path, encoding='utf-8') as fh: cl = json.load(fh)
		g1, g2 = cl['steps'][0]['glyphs'][0], cl['steps'][1]['glyphs'][0]
		assert g1['core_after'] == g2['core_before']		# one file per distinct state
		assert cl['core']['files'] == 3 and len(os.listdir(os.path.join(r.folder, 'core'))) == 3
		with io.open(os.path.join(r.folder, g2['core_after']), encoding='utf-8') as fh:
			glyph = Glyph.from_XML(fh.read())		# exactly the load hint written into clean.json
		assert [n.x for n in glyph.layers[0].shapes[0].contours[0].nodes] == [20, 120, 120, 20]
		# a re-export after a removal leaves no stale files
		store.save_edits(r.folder, {'steps': {str(a): {'decision': 'remove'}}})
		clean.export(r.folder)
		assert len(os.listdir(os.path.join(r.folder, 'core'))) == 2
	finally:
		_cleanup(r.folder)

# - Review server -----------------------
def test_review_server():
	import threading
	import http.client
	from typerig.core.recorder import review
	r = Rec()
	try:
		r.start({'n': [layer('Black')]})
		a = r.step('action', 'wrong', {'n': [layer('Black', dx=5)]})
		b = r.step('undo', 'Undo wrong', {'n': [layer('Black')]})
		r.stop()
		events_hash = _file_hashes(r.folder)[store.EVENTS_FILE]
		box = {}
		t = threading.Thread(target=review.serve, args=(r.folder,), kwargs={'open_browser': False, 'ready': lambda s: box.update(s=s)}, daemon=True)
		t.start()
		for _ in range(100):
			if 's' in box: break
			import time; time.sleep(0.02)
		srv = box['s']
		port, token = srv.server_address[1], srv.token

		def call(method, path, body=None, host='127.0.0.1:%d' % port, tok=True):
			c = http.client.HTTPConnection('127.0.0.1', port, timeout=5)
			p = path + ('?t=' + token if tok else '')
			c.request(method, p, body=json.dumps(body) if body is not None else None, headers={'Host': host})
			resp = c.getresponse()
			data = resp.read().decode('utf-8')
			c.close()
			return resp.status, data

		assert call('GET', '/', tok=False)[0] == 403
		assert call('GET', '/', host='evil.example:%d' % port)[0] == 403
		status, page = call('GET', '/')
		assert status == 200 and token in page and 'http://' not in page.split('<script>')[1].replace('http://www.w3.org/2000/svg', '')
		status, data = call('GET', '/api/session')
		payload = json.loads(data)
		assert status == 200 and [s['ids'] for s in payload['suggestions']] == [[a, b]]
		status, data = call('POST', '/api/edits', {'steps': {str(a): {'decision': 'remove', 'why': 'wrong tool'}, str(b): {'decision': 'remove'}}, 'glyphs': {'n': {'control': True}}})
		assert status == 200 and json.loads(data)['applied']['removed'] == [a, b]
		status, data = call('POST', '/api/export', {})
		info = json.loads(data)
		assert status == 200 and 'Steps kept: 0; removed: 2' in info['summary']
		assert info['filename'] == os.path.basename(r.folder) + '-export.zip'
		c = http.client.HTTPConnection('127.0.0.1', port, timeout=5)
		c.request('GET', '/api/export.zip?t=' + token, headers={'Host': '127.0.0.1:%d' % port})
		resp = c.getresponse(); zbytes = resp.read(); c.close()
		assert resp.status == 200 and 'attachment' in resp.getheader('Content-Disposition')
		import zipfile
		names = zipfile.ZipFile(io.BytesIO(zbytes)).namelist()
		top = info['filename'][:-4] + '/'
		assert top + 'clean.json' in names and top + 'summary.md' in names, names
		assert not os.path.exists(os.path.join(r.folder, clean.CLEAN_FILE))		# the page writes no export into the session
		assert call('GET', '/api/export.zip', tok=False)[0] == 403
		assert _file_hashes(r.folder)[store.EVENTS_FILE] == events_hash
		assert call('POST', '/api/close', {})[0] == 200
		t.join(5)
		assert not t.is_alive()
	finally:
		_cleanup(r.folder)

def test_export_out_and_zip():
	import zipfile
	r = Rec()
	out = tempfile.mkdtemp(prefix='trrec_out_')
	try:
		r.start({'n': [layer('Black')]})
		r.step('action', 'a', {'n': [layer('Black', dx=10)]})
		r.stop()
		clean_path, summary_path = clean.export(r.folder, out=out)
		assert os.path.dirname(clean_path) == os.path.abspath(out) and os.path.isfile(summary_path)
		assert os.path.isdir(os.path.join(out, 'core'))
		assert not os.path.exists(os.path.join(r.folder, clean.CLEAN_FILE))
		data, summary, name = clean.export_zip(r.folder)
		names = zipfile.ZipFile(io.BytesIO(data)).namelist()
		assert name.endswith('-export.zip') and any(n.endswith('.xml') and '/core/' in n for n in names)
		assert 'Steps kept: 1' in summary
	finally:
		_cleanup(r.folder); shutil.rmtree(out, ignore_errors=True)

# - Confidentiality ---------------------
def test_recordings_ignored_by_git():
	import subprocess
	repo = tempfile.mkdtemp(prefix='trrec_repo_')
	try:
		root = os.path.join(repo, 'sources', 'MyFont.recordings')
		r = Rec(os.path.join(root, '251229-120000-test'))
		r.start({'n': [layer('Black')]})
		r.step('manual', '', {'n': [layer('Black', dx=5)]})
		r.stop()
		clean.export(r.folder)
		for folder in (root, r.folder):
			with io.open(os.path.join(folder, store.GITIGNORE_FILE), encoding='utf-8') as fh:
				assert fh.read().rstrip().endswith('*')
		# an existing .gitignore is never replaced
		assert store.protect_folder(root) is False
		try:
			subprocess.run(['git', 'init', '-q', repo], check=True, capture_output=True)
		except (OSError, subprocess.CalledProcessError):
			print('SKIP git check (git not available)')
			return
		with io.open(os.path.join(repo, 'sources', 'MyFont.vfc'), 'w') as fh: fh.write('font')
		out = subprocess.run(['git', '-C', repo, 'status', '--porcelain', '--untracked-files=all'], check=True, capture_output=True, text=True).stdout
		assert 'MyFont.vfc' in out and 'recordings' not in out, out
		out = subprocess.run(['git', '-C', repo, 'add', '--dry-run', '-A'], check=True, capture_output=True, text=True).stdout
		assert 'recordings' not in out, out
	finally:
		shutil.rmtree(repo, ignore_errors=True)

# - Run ---------------------------------
if __name__ == '__main__':
	failures = 0
	for name, fn in sorted(globals().items()):
		if name.startswith('test_') and callable(fn):
			try:
				fn()
				print('PASS', name)
			except AssertionError as e:
				failures += 1
				print('FAIL', name, e)
			except Exception as e:
				failures += 1
				import traceback; traceback.print_exc()
				print('ERROR', name, repr(e))
	print('\n%d failure(s)' % failures)
	sys.exit(1 if failures else 0)
