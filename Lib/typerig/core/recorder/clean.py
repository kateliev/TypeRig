# MODULE: TypeRig / Core / Recorder / Clean
# -----------------------------------------------------------
# Review logic and export of a recorded session.
#
# Suggestions: a run of steps that changed nothing in the end
# (wrong tool, then Undo) is found from the states alone: for a
# glyph, the state after step k equals the state before step j.
# For steps that touch several glyphs the run must be net-zero
# for every glyph it touches. Overlapping runs: the longest wins.
#
# Edits (edits.json) are decisions per step: keep, remove,
# merge (with the next kept step), a new title, a "why", and
# "only this glyph"; per glyph: control. events.jsonl is never
# changed. A removal that is not net-zero leaves its effect in
# every later state: the next kept step of that glyph gets
# "discontinuity": true in the export.
#
# Export: clean.json (the contract for the analysis) and
# summary.md (one line per step, short enough for a chat).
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
from typerig.core.recorder import store
from typerig.core.recorder import diff as rdiff

# - Init --------------------------------
__version__ = '1.0.0'

CLEAN_FILE = 'clean.json'
SUMMARY_FILE = 'summary.md'

DECISIONS = ('keep', 'remove', 'merge')

# - Sequences ---------------------------
def glyph_sequences(steps):
	'''{glyph: [(event id, before, after)]} in event order.'''
	seqs = {}
	for e in steps:
		for g in e.get('glyphs') or []:
			seqs.setdefault(g['name'], []).append((e['id'], g.get('before'), g.get('after')))
	return seqs

def _touches(steps):
	'''{event id: [glyph names]}'''
	return {e['id']: [g['name'] for g in e.get('glyphs') or []] for e in steps}

def _net_zero(ids, seqs, touches):
	'''True if removing the event ids leaves every glyph they touch unchanged:
	for each such glyph its events in ids are one contiguous block of its own
	sequence, and the block's first before equals its last after.'''
	ids = set(ids)
	glyphs = set(n for i in ids for n in touches.get(i, []))
	for name in glyphs:
		seq = seqs[name]
		pos = [k for k, item in enumerate(seq) if item[0] in ids]
		if not pos: continue
		if pos[-1] - pos[0] + 1 != len(pos): return False
		before, after = seq[pos[0]][1], seq[pos[-1]][2]
		if not model.same_state(before, after): return False
	return True

# - Suggestions -------------------------
def suggest_removals(session_or_steps):
	'''Runs of steps that changed nothing in the end, longest first wins.
	Returns [{'ids': [...], 'glyphs': [...], 'reason': str}] by first id.'''
	steps = session_or_steps.steps() if hasattr(session_or_steps, 'steps') else list(session_or_steps)
	steps = [e for e in steps if e.get('kind') in model.CHANGE_KINDS]
	seqs = glyph_sequences(steps)
	touches = _touches(steps)
	candidates = set()

	for name, seq in seqs.items():
		for j in range(len(seq)):
			before_j = seq[j][1]
			if before_j is None: continue
			for k in range(j, len(seq)):
				if model.same_state(seq[k][2], before_j):
					ids = frozenset(item[0] for item in seq[j:k + 1])
					if _net_zero(ids, seqs, touches): candidates.add(ids)

	# - Drop runs inside larger runs, then pick the longest of overlapping ones
	ordered = sorted(candidates, key=lambda s: (-len(s), min(s)))
	chosen, used = [], set()
	for ids in ordered:
		if ids & used: continue
		chosen.append(ids)
		used |= ids

	out = []
	for ids in sorted(chosen, key=min):
		glyphs = sorted(set(n for i in ids for n in touches[i]))
		kinds = [e['kind'] for e in steps if e['id'] in ids]
		reason = 'net zero: state after step {} equals state before step {}'.format(max(ids), min(ids))
		if 'undo' in kinds: reason += ' (undone)'
		out.append({'ids': sorted(ids), 'glyphs': glyphs, 'reason': reason})
	return out

# - Edits -------------------------------
def step_edit(edits, eid):
	e = (edits or {}).get('steps', {}).get(str(eid)) or {}
	d = e.get('decision', 'keep')
	return d if d in DECISIONS else 'keep', e

def apply_edits(session, edits):
	'''Kept steps with the decisions applied. Returns
		{'steps': [...], 'removed': [ids], 'warnings': [...]}
	Each step: ids, kind, title, why, only_this_glyph, parts (merged), glyphs
	[{name, before, after, discontinuity}], discontinuity, plus the fields of
	its (first) event.'''
	steps = session.steps()
	warnings = []
	removed, groups, current = [], [], []

	for e in steps:
		decision, _ = step_edit(edits, e['id'])
		if decision == 'remove':
			removed.append(e['id'])
			continue
		current.append(e)
		if decision == 'merge': continue
		groups.append(current)
		current = []
	if current:
		warnings.append('step {} is marked "merge with next" but no later step is kept; kept alone'.format(current[-1]['id']))
		groups.append(current)

	# - Baseline per glyph: start event, else the before of its first step
	baseline = {}
	for e in session.events:
		if e.get('kind') == 'start':
			for g in e.get('glyphs') or []:
				if g.get('after') is not None: baseline.setdefault(g['name'], g['after'])
	for e in steps:
		for g in e.get('glyphs') or []:
			if g['name'] not in baseline and g.get('before') is not None:
				baseline[g['name']] = g['before']

	last = dict(baseline)
	out = []
	for group in groups:
		step = _merge_group(group, edits)
		step['discontinuity'] = False
		for g in step['glyphs']:
			prev = last.get(g['name'])
			g['discontinuity'] = prev is not None and g['before'] is not None and g['before'] != prev
			if g['discontinuity']: step['discontinuity'] = True
			if g['after'] is not None: last[g['name']] = g['after']
		out.append(step)

	return {'steps': out, 'removed': removed, 'warnings': warnings}

_CARRY = ('t', 'source', 'args', 'ui', 'history', 'active_layer', 'selection_before', 'note', 'error', 'truncated')

def _merge_group(group, edits):
	first, final = group[0], group[-1]
	step = {'ids': [e['id'] for e in group]}
	for key in _CARRY:
		step[key] = first.get(key)
	step['t_end'] = final.get('t_end') or final.get('t')
	step['selection_after'] = final.get('selection_after')

	titles, whys, only = [], [], False
	for e in group:
		_, ed = step_edit(edits, e['id'])
		titles.append(ed.get('title') or e.get('title') or ('manual edit' if e.get('kind') == 'manual' else e.get('kind')))
		if ed.get('why'): whys.append(ed['why'])
		only = only or bool(ed.get('only_this_glyph'))

	if len(group) == 1:
		step['kind'] = first['kind']
		step['title'] = titles[0]
		step['original_title'] = first.get('title')
	else:
		_, last_edit = step_edit(edits, final['id'])
		step['kind'] = 'merged'
		step['title'] = last_edit.get('title') or ' + '.join(titles)
		step['parts'] = [{'id': e['id'], 'kind': e['kind'], 'title': e.get('title'), 'source': e.get('source'),
						  'args': e.get('args'), 'ui': e.get('ui'), 'error': e.get('error')} for e in group]
		step['error'] = next((e.get('error') for e in group if e.get('error')), None)
		step['truncated'] = any(e.get('truncated') for e in group)
		notes = [e.get('note') for e in group if e.get('note')]
		step['note'] = ' | '.join(notes)
	step['why'] = ' | '.join(whys)
	step['only_this_glyph'] = only

	glyphs = []
	index = {}
	for e in group:
		for g in e.get('glyphs') or []:
			if g['name'] not in index:
				index[g['name']] = len(glyphs)
				glyphs.append({'name': g['name'], 'before': g.get('before'), 'after': g.get('after')})
			else:
				glyphs[index[g['name']]]['after'] = g.get('after')
	step['glyphs'] = glyphs
	return step

# - Export ------------------------------
def build_clean(session, edits=None):
	'''The clean.json document as a dict.'''
	edits = edits if edits is not None else store.load_edits(session.folder)
	applied = apply_edits(session, edits)
	controls = {name for name, g in (edits.get('glyphs') or {}).items() if g.get('control')}

	used_states = set()
	glyph_index = {}
	steps_out = []
	for n, step in enumerate(applied['steps'], 1):
		step = dict(step)
		step['n'] = n
		for g in step['glyphs']:
			d = rdiff.diff_glyph(session.states, g['before'], g['after'])
			g['diff'] = {'layers': d['layers'], 'glyph': d['glyph']}
			g['text'] = d['text']
			g['control'] = g['name'] in controls
			for smap in (g['before'], g['after']):
				used_states.update((smap or {}).values())
			glyph_index.setdefault(g['name'], []).append(n)
		steps_out.append(step)

	# - Markers, placed after the last kept step that precedes them
	markers = []
	kept_ids = [(s['n'], max(s['ids'])) for s in steps_out]
	for e in session.events:
		if e.get('kind') != 'marker': continue
		after = 0
		for n, last_id in kept_ids:
			if last_id < e['id']: after = n
		markers.append({'id': e['id'], 't': e.get('t'), 'title': e.get('title'), 'note': e.get('note'), 'after_step': after})

	glyphs = {}
	for name in sorted(set(glyph_index) | controls):
		glyphs[name] = {'control': name in controls, 'steps': glyph_index.get(name, [])}

	warnings = list(session.warnings) + applied['warnings']
	violations = store.check_invariant(session.events)
	if violations:
		warnings.append('{} invariant violation(s): a change may have been lost'.format(len(violations)))

	return {
		'format': model.FORMAT_VERSION,
		'conventions': model.CONVENTIONS,
		'session': session.meta,
		'source_events': len(session.events),
		'glyphs': glyphs,
		'steps': steps_out,
		'removed': applied['removed'],
		'markers': markers,
		'states': {h: session.states[h] for h in sorted(used_states) if h in session.states},
		'invariant': violations,
		'warnings': warnings,
	}

def _short_args(args, limit=4):
	if not isinstance(args, dict): return ''
	parts = []
	for k, v in args.items():
		if k in ('pMode', 'pLayers', 'parent') or isinstance(v, dict): continue
		if isinstance(v, (list, tuple)) and len(v) > 4: continue
		parts.append('{}={}'.format(k, json.dumps(v, ensure_ascii=False)))
	if len(parts) > limit: parts = parts[:limit] + ['...']
	return ', '.join(parts)

def build_summary(clean):
	'''summary.md text: one line per kept step.'''
	meta = clean.get('session') or {}
	lines = ['# Recording: {}'.format(meta.get('name') or os.path.basename(str(meta.get('folder', ''))) or '-'), '']
	font = meta.get('font') or {}
	lines.append('- Font: {} ({})'.format(font.get('name', '-'), font.get('path', '-')))
	lines.append('- Time: {} to {}'.format(meta.get('start', '-'), meta.get('stop') or 'not stopped'))
	controls = [n for n, g in clean['glyphs'].items() if g.get('control')]
	lines.append('- Steps kept: {}; removed: {}{}'.format(len(clean['steps']), len(clean['removed']),
					' (ids {})'.format(', '.join(str(i) for i in clean['removed'])) if clean['removed'] else ''))
	names = list(clean['glyphs'])
	lines.append('- Glyphs ({}): {}{}'.format(len(names), ', '.join(names[:20]) or '-', ' +{} more'.format(len(names) - 20) if len(names) > 20 else ''))
	if controls: lines.append('- Control glyphs (check rules, do not derive them): {}'.format(', '.join(controls)))
	if clean.get('core'):
		lines.append('- Core XML: {} file(s) in {}/ (core_before / core_after of each step in clean.json)'.format(clean['core']['files'], clean['core']['folder']))
	for w in clean.get('warnings') or []:
		lines.append('- Warning: {}'.format(w))
	lines.append('')

	markers = {}
	for m in clean.get('markers') or []:
		markers.setdefault(m['after_step'], []).append(m)

	def marker_lines(n):
		for m in markers.get(n, []):
			lines.append('   -- marker: {}'.format(m.get('note') or m.get('title') or ''))

	marker_lines(0)
	for s in clean['steps']:
		head = '{}. [{}] {}'.format(s['n'], s['kind'], s['title'] or '-')
		args = _short_args(s.get('args'))
		if args: head += ' ({})'.format(args)
		ui = s.get('ui') or {}
		if ui.get('control') and ui.get('control') != s['title']:
			head += ' via {}/{}'.format(ui.get('panel') or '-', ui['control'])
		flags = []
		if s.get('only_this_glyph'): flags.append('only this glyph')
		if s.get('discontinuity'): flags.append('DISCONTINUITY')
		if s.get('error'): flags.append('error: {}'.format(str(s['error'])[:60]))
		if s.get('truncated'): flags.append('glyph list truncated')
		if len(s['ids']) > 1: flags.append('merged {}'.format('+'.join(str(i) for i in s['ids'])))
		else: flags.append('id {}'.format(s['ids'][0]))
		glyph_text = []
		many = len(s['glyphs']) > 3
		for g in s['glyphs'][:1 if many else 3]:
			mark = ' (control)' if g.get('control') else ''
			glyph_text.append('{}{}: {}'.format(g['name'], mark, rdiff.summary_line({'text': g['text']}, 1 if many else 3) if g['text'] else 'no change'))
		if many:
			others = [g['name'] for g in s['glyphs'][1:]]
			glyph_text.append('+{} glyphs ({}{})'.format(len(others), ', '.join(others[:4]), ', ...' if len(others) > 4 else ''))
		line = head + ' -- ' + ' | '.join(glyph_text)
		if s.get('why'): line += ' -- why: ' + s['why']
		line += ' [{}]'.format('; '.join(flags))
		lines.append(line)
		marker_lines(s['n'])
	lines.append('')
	return '\n'.join(lines)

def add_core_xml(clean):
	'''Render every glyph state the kept steps use as TypeRig core XML
	(core/<glyph>.<hash>.xml) and reference it from the steps as
	core_before / core_after (None when a state is unknown or incomplete).
	Returns {relative path: XML text}; nothing is written.'''
	from typerig.core.recorder import coreio
	states = clean['states']
	smaps = []
	for st in clean['steps']:
		for g in st['glyphs']:
			for key in ('before', 'after'):
				smap = g.get(key)
				if smap and all(h in states for h in smap.values()): smaps.append((g['name'], smap))
	paths, files = coreio.render_states(states, smaps)
	missing = 0
	for st in clean['steps']:
		for g in st['glyphs']:
			for key in ('before', 'after'):
				smap = g.get(key)
				g['core_' + key] = paths.get(model.canonical(smap)) if smap else None
				if smap and g['core_' + key] is None: missing += 1
	clean['core'] = {
		'format': 'TypeRig core Glyph XML (typerig.core.objects.glyph.Glyph), one file per distinct glyph state',
		'folder': coreio.CORE_FOLDER,
		'files': len(files),
		'load': coreio.LOAD_HINT,
		'lib_keys': 'FontLab data without a core attribute: see typerig/core/base/lib_keys.py (RECORDER_*)',
	}
	if missing: clean['warnings'].append('{} glyph state(s) could not be written as core XML (states missing)'.format(missing))
	return files

def build_export(folder, core_xml=True):
	'''The whole export in memory: (clean dict, {relative path: text}) with
	clean.json, summary.md and (core_xml) core/*.xml. Paths in it are relative.'''
	session = store.load_session(folder)
	clean = build_clean(session)
	files = add_core_xml(clean) if core_xml else {}
	files[CLEAN_FILE] = json.dumps(clean, ensure_ascii=False, indent=1) + '\n'
	files[SUMMARY_FILE] = build_summary(clean)
	return clean, files

def export(folder, core_xml=True, out=None):
	'''Write the export into out (default: the session folder). Returns the
	paths of clean.json and summary.md.'''
	from typerig.core.recorder import coreio
	clean, files = build_export(folder, core_xml)
	out = os.path.abspath(out or folder)
	if not os.path.isdir(out): os.makedirs(out)
	if core_xml: coreio.clear_core(out)
	for rel, text in files.items():
		path = os.path.join(out, *rel.split('/'))
		tmp = path + '.tmp'
		with io.open(tmp, 'w', encoding='utf-8', newline='\n') as fh:
			fh.write(text)
		os.replace(tmp, path)
	return os.path.join(out, CLEAN_FILE), os.path.join(out, SUMMARY_FILE)

def export_name(folder):
	'''Base name for an export of this session: <session folder name>-export.'''
	return os.path.basename(os.path.normpath(folder)) + '-export'

def export_zip(folder, core_xml=True):
	'''The export as zip bytes, every file under one top folder <session>-export/.
	Returns (zip bytes, summary text, file name).'''
	import zipfile
	clean, files = build_export(folder, core_xml)
	top = export_name(folder)
	buf = io.BytesIO()
	with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zf:
		for rel in sorted(files):
			zf.writestr(top + '/' + rel, files[rel].encode('utf-8'))
	return buf.getvalue(), files[SUMMARY_FILE], top + '.zip'
