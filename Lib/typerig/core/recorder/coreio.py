# MODULE: TypeRig / Core / Recorder / Core IO
# -----------------------------------------------------------
# Recorder states -> TypeRig core objects (Glyph, Layer, Shape,
# Contour, Node, Anchor, Guideline) -> core XML.
#
# The objects are the ones trGlyph.eject() gives inside FontLab,
# built after recording from the recorded states, so the cost is
# paid at export, not while recording. Load a written file with
#     Glyph.from_XML(open(path, encoding='utf-8').read())
#
# Mapping follows trGlyph.eject(): element name = shape data name,
# else flShape.name; glyph mark = hex colour of FontLab's hue (no
# mark when the hue is 0); a component ("glyph:<name>") becomes
# Shape.component. Data core has no attribute for goes to lib
# (keys in core/base/lib_keys.py): layer flags, metrics
# expressions, the FontLab element name and shape data name.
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
import os
import re
import xml.etree.ElementTree as ET

from typerig.core.base.lib_keys import RECORDER_LAYER_FLAGS_LIB_KEY, RECORDER_LAYER_METRICS_LIB_KEY, RECORDER_ELEMENT_LIB_KEY
from typerig.core.func.string import hue_to_hex
from typerig.core.objects.anchor import Anchor
from typerig.core.objects.contour import Contour
from typerig.core.objects.glyph import Glyph
from typerig.core.objects.guideline import Guideline
from typerig.core.objects.layer import Layer
from typerig.core.objects.node import Node
from typerig.core.objects.shape import Shape
from typerig.core.objects.transform import Transform
from typerig.core.recorder import model

# - Init --------------------------------
__version__ = '1.0.0'

CORE_FOLDER = 'core'
COMPONENT_PREFIX = 'glyph:'

LOAD_HINT = "from typerig.core.objects.glyph import Glyph; glyph = Glyph.from_XML(open(path, encoding='utf-8').read())"

# - Builders ----------------------------
def to_node(n):
	return Node(n[0], n[1], type=n[2], smooth=bool(n[3]), name=n[4] if len(n) > 4 else None)

def to_shape(el):
	contours = [Contour([to_node(n) for n in c['nodes']], closed=c['closed']) for c in el.get('contours') or []]
	ref = el.get('ref') or ''
	component = ref[len(COMPONENT_PREFIX):] if ref.startswith(COMPONENT_PREFIX) else None
	kwargs = {
		'name': (ref if ref and component is None else '') or el.get('name') or '',
		'lib': {RECORDER_ELEMENT_LIB_KEY: {'name': el.get('name') or '', 'ref': ref}},
	}
	if el.get('tx'): kwargs['transform'] = Transform(*el['tx'])
	if component: kwargs['component'] = component
	return Shape(contours, **kwargs)

def to_layer(st):
	'''Recorder layer state -> core Layer.'''
	lib = {}
	if st.get('flags'): lib[RECORDER_LAYER_FLAGS_LIB_KEY] = list(st['flags'])
	if st.get('metrics'): lib[RECORDER_LAYER_METRICS_LIB_KEY] = dict(st['metrics'])
	kwargs = {'name': st['name'], 'width': st['adv'], 'lib': lib,
			  'anchors': [Anchor(a[1], a[2], name=a[0]) for a in st.get('anchors') or []],
			  'guidelines': [Guideline(g[1], g[2], angle=g[3], name=g[0]) for g in st.get('guides') or []]}
	if st.get('advh') is not None: kwargs['height'] = st['advh']
	return Layer([to_shape(el) for el in st.get('elements') or []], **kwargs)

def to_glyph(states, smap):
	'''Glyph state map {layer key: hash, '@glyph': hash} -> core Glyph, layers in FontLab order.'''
	gobj = states[smap[model.GLYPH_KEY]]
	keys = gobj.get('layers') or [k for k in smap if k != model.GLYPH_KEY]
	layers = [to_layer(states[smap[k]]) for k in keys if k in smap and smap[k] in states]
	hue = gobj.get('mark') or 0
	return Glyph(layers, name=gobj['name'], unicodes=list(gobj.get('unicodes') or []),
				 mark=hue_to_hex(hue) if hue else None)

def glyph_xml(states, smap):
	'''Core XML text (indented, UTF-8, no declaration: Glyph.from_XML parses a str,
	and ElementTree refuses a str that carries an encoding declaration).'''
	elem = ET.fromstring(to_glyph(states, smap).to_XML())
	if hasattr(ET, 'indent'): ET.indent(elem, space='\t')
	return ET.tostring(elem, encoding='unicode') + '\n'

# - Files -------------------------------
def file_name(glyph_name, smap):
	'''<glyph>.<12 hex of the state map hash>.xml: one file per distinct state.'''
	safe = re.sub(r'[^\w.\-]+', '_', str(glyph_name), flags=re.UNICODE).strip('.') or 'glyph'
	return '{}.{}.xml'.format(safe[:80], model.state_hash(smap)[:12])

def render_states(states, smaps):
	'''Core XML for each (glyph name, state map), in memory.
	Returns ({canonical state map: relative path}, {relative path: XML text}).'''
	paths, files = {}, {}
	for glyph_name, smap in smaps:
		key = model.canonical(smap)
		if key in paths: continue
		rel = CORE_FOLDER + '/' + file_name(glyph_name, smap)
		files[rel] = glyph_xml(states, smap)
		paths[key] = rel
	return paths, files

def write_states(folder, states, smaps):
	'''Write core XML for each (glyph name, state map) into <folder>/core/.
	Earlier XML files there are removed first (the folder is the export's own).
	Returns {canonical state map: relative path}.'''
	paths, files = render_states(states, smaps)
	clear_core(folder)
	for rel, text in files.items():
		with io.open(os.path.join(folder, rel), 'w', encoding='utf-8', newline='\n') as fh:
			fh.write(text)
	return paths

def clear_core(folder):
	'''Empty (or create) <folder>/core/ of earlier XML files.'''
	out_dir = os.path.join(folder, CORE_FOLDER)
	if os.path.isdir(out_dir):
		for name in os.listdir(out_dir):
			if name.endswith('.xml'): os.remove(os.path.join(out_dir, name))
	else:
		os.makedirs(out_dir)
