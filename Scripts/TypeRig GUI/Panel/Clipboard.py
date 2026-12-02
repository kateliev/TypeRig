#FLM: TR: Clipboard
# SPDX-License-Identifier: AGPL-3.0-only
# -----------------------------------------------------------
# (C) Vassil Kateliev, 2017-2025 	(http://www.kateliev.com)
# (C) Karandash Type Foundry 		(http://www.karandash.eu)
#------------------------------------------------------------

# No warranties. By using this you agree
# that you use it at your own risk!

# - Dependencies -----------------
from __future__ import absolute_import, print_function
import os
import random
from math import radians
from itertools import groupby
from collections import OrderedDict

import fontlab as fl6
from PythonQt import QtCore, QtGui

from typerig.proxy.fl.objects.font import pFont
from typerig.proxy.fl.objects.node import eNode, eNodesContainer
from typerig.core.objects.transform import Transform, TransformOrigin

# - Align-state → TransformOrigin mapping (shared between delta and scale-fit paste)
_ALIGN_STATE_TO_ORIGIN = {
	'LT': TransformOrigin.TOP_LEFT,
	'RT': TransformOrigin.TOP_RIGHT,
	'CE': TransformOrigin.CENTER,
	'LB': TransformOrigin.BOTTOM_LEFT,
	'RB': TransformOrigin.BOTTOM_RIGHT,
}
from typerig.proxy.fl.objects.glyph import eGlyph

# - Core TypeRig objects for storage
from typerig.core.objects.glyph import Glyph
from typerig.core.objects.layer import Layer
from typerig.core.objects.shape import Shape
from typerig.core.objects.contour import Contour
from typerig.core.objects.node import Node
from typerig.core.algo.contour_replace import plan_contour_replace, apply_replace_step, contour_structure

from typerig.core.base.message import *
from typerig.proxy.fl.actions.contour import TRContourActionCollector
from typerig.proxy.fl.actions.draw import TRDrawActionCollector
from typerig.proxy.fl.actions.node import TRNodeActionCollector
from typerig.proxy.fl.application.app import pWorkspace
from typerig.proxy.fl.gui.widgets import getTRIconFontPath, getTRIconFont, TRTransformCtrl, CustomLabel, CustomPushButton, TRFlowLayout
from typerig.proxy.fl.gui.styles import css_tr_button, css_tr_button_dark
from typerig.proxy.fl.gui.drawing import TRDrawIcon

# - Init -------------------------------
global pLayers
global pMode
pLayers = (True, True, False, False)
pMode = 0
app_name, app_version = 'TypeRig | Contour', '4.6'

fileFormats = 'TypeRig XML data (*.xml);;'
delta_app_id_key = 'com.typerig.delta.machine.axissetup'
delta_axis_group_name = 'Virtual Axis'
delta_axis_target_name = 'Target Layers'
exclude_attrs = ['transform', 'g2'] # Exclude some elements for more compact files

cfg_addon_reversed = ' (Reversed)'
cfg_addon_partial = ' (Partial)'

TRToolFont_path = getTRIconFontPath()
font_loaded = QtGui.QFontDatabase.addApplicationFont(TRToolFont_path)
families = QtGui.QFontDatabase.applicationFontFamilies(font_loaded)
TRFont = QtGui.QFont(families[0], 20)
TRFont.setPixelSize(20)

# -- Helpers ------------------------------
def get_modifier(keyboard_modifier=QtCore.Qt.AltModifier):
	modifiers = QtGui.QApplication.keyboardModifiers()
	return modifiers == keyboard_modifier

def _apply_flip_inplace(tr_layer, flip_h, flip_v):
	'''Mirror layer around its own bounds center on requested axes.'''
	if not (flip_h or flip_v):
		return
	src = tr_layer.bounds
	cx = (src.x + src.xmax) / 2.0
	cy = (src.y + src.ymax) / 2.0
	sx = -1.0 if flip_h else 1.0
	sy = -1.0 if flip_v else 1.0
	for node in tr_layer.nodes:
		node.x = (node.x - cx) * sx + cx
		node.y = (node.y - cy) * sy + cy

def _scale_fit_layer_inplace(tr_layer, target_bounds, flip_h=False, flip_v=False):
	'''Unconstrained affine scale of layer to fit target_bounds, around its own
	bounds center. Optional mirror via flip_h/flip_v (sign of scale factors).'''
	src = tr_layer.bounds
	if src.width == 0 or src.height == 0:
		return
	sx = target_bounds.width / float(src.width)
	sy = target_bounds.height / float(src.height)
	if flip_h: sx = -sx
	if flip_v: sy = -sy
	cx = (src.x + src.xmax) / 2.0
	cy = (src.y + src.ymax) / 2.0
	for node in tr_layer.nodes:
		node.x = (node.x - cx) * sx + cx
		node.y = (node.y - cy) * sy + cy

def _align_layer_to_bounds(tr_layer, target_bounds, align_origin):
	'''Align layer's align_origin point onto target_bounds' same align_origin point.'''
	code = align_origin.code
	target_xy = target_bounds.align_matrix.get(code)
	if target_xy is None:
		target_xy = (target_bounds.x + target_bounds.width / 2.0,
					 target_bounds.y + target_bounds.height / 2.0)
	tr_layer.align_to(target_xy, mode=(align_origin, align_origin), align=(True, True))

def flNodes_to_trContour(fl_nodes, is_closed):
	'''Convert list of flNodes to trContour (core Contour object) for partial paths'''
	tr_nodes = []
	for fl_node in fl_nodes:
		tr_node = Node(fl_node.x, fl_node.y, type=fl_node.type, smooth=fl_node.smooth)
		tr_nodes.append(tr_node)
	
	return Contour(tr_nodes, closed=is_closed, proxy=False)

def trNodes_to_flContour(tr_nodes, is_closed):
	'''Convert trContour (core Contour object) back to flContour'''
	fl_nodes = []
	
	for tr_node in tr_nodes:
		fl_node = fl6.flNode(QtCore.QPointF(tr_node.x, tr_node.y), nodeType=tr_node.type)
		fl_node.smooth = tr_node.smooth
		fl_nodes.append(fl_node)
	
	fl_contour = fl6.flContour(fl_nodes, closed=is_closed)
	fl_contour_nodes = fl_contour.nodes()

	# - Accurately transfer the smooth flag: 
	# -- It seems FL requires this to be done,
	# -- when nodes are organized in contour,
	# -- not standalone.
	for nid in range(len(fl_contour_nodes)):
		if tr_nodes[nid].smooth:
			fl_contour_nodes[nid].smooth = True

	return fl_contour

# - Sub widgets ------------------------
class TRContourCopy(QtGui.QWidget):
	# - Align Contours
	def __init__(self):
		super(TRContourCopy, self).__init__()

		# - Init
		self.active_font = pFont()
		lay_main = QtGui.QVBoxLayout()
		self.contour_clipboard = {}  # Stores trGlyph objects
		self.node_align_state = 'LT'
		
		# Icon size cycling for grid mode
		self.icon_sizes = [48, 64, 96, 128]
		self.current_icon_size_index = 0

		# -- Listview
		self.lst_contours = QtGui.QListView()
		self.mod_contours = QtGui.QStandardItemModel(self.lst_contours)
		self.lst_contours.setMinimumHeight(350)
		self.lst_contours.setModel(self.mod_contours)
		self.mod_contours.itemChanged.connect(self.__on_item_renamed)
		
		# -- Quick Tool buttons
		box_contour_copy = QtGui.QGroupBox()
		box_contour_copy.setObjectName('box_group')
		
		lay_contour_copy = TRFlowLayout(spacing=7)	# Row 1: copy / paste actions
		lay_contour_opt = TRFlowLayout(spacing=7)	# Row 2: paste option toggles

		# - Two rows, spaced like the wrapped lines of one TRFlowLayout: no margins
		# (TRFlowLayout has none, the box style pads) and the same line gap.
		lay_contour_box = QtGui.QVBoxLayout()
		lay_contour_box.setContentsMargins(0, 0, 0, 0)
		lay_contour_box.setSpacing(7 + self.style().layoutSpacing(QtGui.QSizePolicy.PushButton, QtGui.QSizePolicy.PushButton, QtCore.Qt.Vertical))

		tooltip_button = "Copy selected contours to bank"
		self.btn_copy_contour = CustomPushButton("clipboard_copy", tooltip=tooltip_button, obj_name='btn_panel')
		lay_contour_copy.addWidget(self.btn_copy_contour)
		self.btn_copy_contour.clicked.connect(self.copy_contour)

		tooltip_button = "Paste selected contours from bank\nALT + Click: Paste to mask\nShift + Click: Paste to new shape\nReplace mode on: replace the selected contours"
		self.btn_paste_contour = CustomPushButton("clipboard_paste", tooltip=tooltip_button, obj_name='btn_panel')
		lay_contour_copy.addWidget(self.btn_paste_contour)
		self.btn_paste_contour.clicked.connect(lambda: self.paste_contour())

		tooltip_button = "Remove selected items from contour bank"
		self.btn_clear = CustomPushButton("clipboard_clear", tooltip=tooltip_button, obj_name='btn_panel')
		lay_contour_copy.addWidget(self.btn_clear)
		self.btn_clear.clicked.connect(self.__clear_selected)

		tooltip_button =  "Paste nodes over selection\nALT + Click: Overwrite"
		self.btn_paste_nodes = CustomPushButton("clipboard_paste_nodes", checkable=False, checked=False, tooltip=tooltip_button, obj_name='btn_panel')
		lay_contour_copy.addWidget(self.btn_paste_nodes)
		self.btn_paste_nodes.clicked.connect(lambda: self.paste_nodes(overwrite=get_modifier()))
		
		tooltip_button =  "Trace nodes for selected path items"
		self.btn_trace = CustomPushButton("node_trace", tooltip=tooltip_button, obj_name='btn_panel')
		lay_contour_copy.addWidget(self.btn_trace)
		self.btn_trace.clicked.connect(self.paste_path)

		tooltip_button =  "Auto close traced contour"
		self.opt_trace_close = CustomPushButton("contour_close", checkable=True, checked=True, tooltip=tooltip_button, obj_name='btn_panel_opt')
		lay_contour_opt.addWidget(self.opt_trace_close)

		tooltip_button =  "Round coordinates"
		self.opt_round = CustomPushButton("node_round", checkable=True, checked=False, tooltip=tooltip_button, obj_name='btn_panel_opt')
		lay_contour_opt.addWidget(self.opt_round)

		tooltip_button =  "Use Delta Machine to fit pasted contours into selected shape bounds"
		self.opt_delta_machine = CustomPushButton("delta_machine", checkable=True, checked=False, tooltip=tooltip_button, obj_name='btn_panel_opt')
		lay_contour_opt.addWidget(self.opt_delta_machine)

		tooltip_button =  "Scale/Fit: unconstrained affine fit of pasted contours into selected shape bounds (no delta compensation)"
		self.opt_scale_fit = CustomPushButton("node_target_expand", checkable=True, checked=False, tooltip=tooltip_button, obj_name='btn_panel_opt')
		lay_contour_opt.addWidget(self.opt_scale_fit)

		tooltip_button =  "Replace mode: < Paste contours > replaces the selected contours.\nThe selected clipboard contours are placed as a whole (Delta / Scale/Fit / align),\nmatched one to one with the selected contours (position, size, nesting)\nand written over them in place: same order, direction and nearest start.\nBad matches are skipped."
		self.opt_replace = CustomPushButton("select_swap", checkable=True, checked=False, tooltip=tooltip_button, obj_name='btn_panel_opt')
		lay_contour_opt.addWidget(self.opt_replace)


		lay_contour_box.addLayout(lay_contour_copy)
		lay_contour_box.addLayout(lay_contour_opt)
		box_contour_copy.setLayout(lay_contour_box)
		lay_main.addWidget(box_contour_copy)

		# -- Copy/Inject nodes
		box_options_copy = QtGui.QGroupBox()
		box_options_copy.setObjectName('box_group')

		lay_options_copy = TRFlowLayout(spacing=7)

		# --- Options
		grp_copy_nodes_options = QtGui.QButtonGroup(self)
		grp_copy_nodes_options.setExclusive(True)

		tooltip_button =  "Node Paste: Align Top Left"
		self.chk_paste_top_left = CustomPushButton("node_align_top_left", checkable=True, checked=True, tooltip=tooltip_button, obj_name='btn_panel_opt')
		grp_copy_nodes_options.addButton(self.chk_paste_top_left)
		lay_options_copy.addWidget(self.chk_paste_top_left)
		self.chk_paste_top_left.clicked.connect(lambda: self.__set_align_state('LT'))

		tooltip_button =  "Node Paste: Align Top Right"
		self.chk_paste_top_right = CustomPushButton("node_align_top_right", checkable=True, checked=False, tooltip=tooltip_button, obj_name='btn_panel_opt')
		grp_copy_nodes_options.addButton(self.chk_paste_top_right)
		lay_options_copy.addWidget(self.chk_paste_top_right)
		self.chk_paste_top_right.clicked.connect(lambda: self.__set_align_state('RT'))

		tooltip_button =  "Node Paste: Align Center"
		self.chk_paste_center = CustomPushButton("node_center", checkable=True, checked=False, tooltip=tooltip_button, obj_name='btn_panel_opt')
		grp_copy_nodes_options.addButton(self.chk_paste_center)
		lay_options_copy.addWidget(self.chk_paste_center)
		self.chk_paste_center.clicked.connect(lambda: self.__set_align_state('CE'))

		tooltip_button =  "Node Paste: Align Bottom Left"
		self.chk_paste_bottom_left = CustomPushButton("node_align_bottom_left", checkable=True, checked=False, tooltip=tooltip_button, obj_name='btn_panel_opt')
		grp_copy_nodes_options.addButton(self.chk_paste_bottom_left)
		lay_options_copy.addWidget(self.chk_paste_bottom_left)
		self.chk_paste_bottom_left.clicked.connect(lambda: self.__set_align_state('LB'))

		tooltip_button =  "Node Paste: Align Bottom Right"
		self.chk_paste_bottom_right = CustomPushButton("node_align_bottom_right", checkable=True, checked=False, tooltip=tooltip_button, obj_name='btn_panel_opt')
		grp_copy_nodes_options.addButton(self.chk_paste_bottom_right)
		lay_options_copy.addWidget(self.chk_paste_bottom_right)
		self.chk_paste_bottom_right.clicked.connect(lambda: self.__set_align_state('RB'))

		tooltip_button =  "Node Paste: Flip horizontally"
		self.chk_paste_flip_h = CustomPushButton("flip_horizontal", checkable=True, checked=False, tooltip=tooltip_button, obj_name='btn_panel_opt')
		lay_options_copy.addWidget(self.chk_paste_flip_h)

		tooltip_button =  "Node Paste: Flip vertically"
		self.chk_paste_flip_v = CustomPushButton("flip_vertical", checkable=True, checked=False, tooltip=tooltip_button, obj_name='btn_panel_opt')
		lay_options_copy.addWidget(self.chk_paste_flip_v)

		tooltip_button =  "Reverse contours/nodes for selected items"
		self.btn_reverse = CustomPushButton("contour_reverse", tooltip=tooltip_button, obj_name='btn_panel')
		lay_options_copy.addWidget(self.btn_reverse)
		self.btn_reverse.clicked.connect(self.__reverse_selected)

		box_options_copy.setLayout(lay_options_copy)
		lay_main.addWidget(box_options_copy)

		# -- Add contour list widget
		lay_main.addWidget(self.lst_contours)

		# -- Save and load 
		box_contour_save = QtGui.QGroupBox()
		box_contour_save.setObjectName('box_group')
		
		lay_options_main = TRFlowLayout(spacing=7)

		tooltip_button = "Save clipboard"
		self.btn_clipboard_save = CustomPushButton("file_save", tooltip=tooltip_button, obj_name='btn_panel')
		lay_options_main.addWidget(self.btn_clipboard_save)
		self.btn_clipboard_save.clicked.connect(self.clipboard_save)

		tooltip_button = "Load clipboard"
		self.btn_clipboard_load = CustomPushButton("file_open", tooltip=tooltip_button, obj_name='btn_panel')
		lay_options_main.addWidget(self.btn_clipboard_load)
		self.btn_clipboard_load.clicked.connect(self.clipboard_load)

		tooltip_button = "Reset contour bank"
		self.btn_reset = CustomPushButton("close", tooltip=tooltip_button, obj_name='btn_panel')
		lay_options_main.addWidget(self.btn_reset)
		self.btn_reset.clicked.connect(self.__reset)

		tooltip_button = "Toggle view mode"
		self.btn_toggle_view = CustomPushButton("view_icons", checkable=True, checked=False, tooltip=tooltip_button, obj_name='btn_panel_opt')
		lay_options_main.addWidget(self.btn_toggle_view)
		self.btn_toggle_view.clicked.connect(self.__toggle_list_view_mode)

		tooltip_button = "Cycle icon size (Grid mode only)"
		self.btn_icon_size = CustomPushButton("search", tooltip=tooltip_button, obj_name='btn_panel')
		lay_options_main.addWidget(self.btn_icon_size)
		self.btn_icon_size.clicked.connect(self.__cycle_icon_size)

		box_contour_save.setLayout(lay_options_main)
		lay_main.addWidget(box_contour_save)

		# - Build
		self.__toggle_list_view_mode()
		self.setLayout(lay_main)

	# -- Functions --------------------------
	def __reset(self):
		self.mod_contours.removeRows(0, self.mod_contours.rowCount())
		self.contour_clipboard = {}

	def __set_align_state(self, align_state):
		self.node_align_state = align_state

	def __prep_delta_parameters(self, tr_glyph):
		# -- Look for Delta Machine Axis data in font's lib
		# NOTE: Build the virtual axis strictly from the 'Virtual Axis' group
		# (the masters that define the interpolation basis) and preserve their
		# declared order — DeltaScale is a piecewise interpolator over the stem
		# dimension and requires monotonic ordering. A previous implementation
		# unioned Virtual Axis + Target Layers via set(), which both collapsed
		# the two semantically-distinct groups and randomised master order
		# (hash-based), producing wrong per-layer paste locations. 
		# V 4.3 added back target layers as source of stem values for layers
		# not present in the axis setup.

		# - Process Axis
		font_lib = self.active_font.fl.packageLib
		raw_axis_data = font_lib[delta_app_id_key][delta_axis_group_name]

		axis_data = OrderedDict()
		for layer_name, stx, sty, sx, sy, color in raw_axis_data:
			axis_data[layer_name] = (float(stx), float(sty))

		# - Process targets: Added as bugfix for clipboard not able to find stem values for layers ouside the axis
		raw_target_data = font_lib[delta_app_id_key][delta_axis_target_name]
		target_data = OrderedDict()
		for layer_name, stx, sty, sx, sy, color in raw_target_data:
			target_data[layer_name] = (float(stx), float(sty))

		# -- Enforce monotonic master order by stx so DeltaScale gets a
		# -- well-formed axis even if the user reordered rows in the tree.
		axis_data = OrderedDict(sorted(axis_data.items(), key=lambda kv: kv[1][0]))

		# -- The axis is built from the clipboard item, so every axis master
		# -- must have been lifted. Pasting can still go to fewer layers.
		missing = [layer_name for layer_name in axis_data.keys() if tr_glyph.layer(layer_name) is None]
		if len(missing):
			output(3, app_name, '< Delta Machine > needs the item lifted in all axis masters. Missing: {}.'.format('; '.join(missing)))
			return None, axis_data, target_data

		# -- Prepare virtual axis
		for layer_name, stems in axis_data.items():
			tr_glyph.layer(layer_name).stems = stems

		virtual_axis = tr_glyph.virtual_axis(list(axis_data.keys()))

		return virtual_axis, axis_data, target_data

	def __paste_layers(self, tr_glyph, wLayers):
		'''Clipboard layers limited to the layers chosen in the masthead.
		An item lifted in all masters can be pasted to one or a few layers.'''
		return [tr_layer for tr_layer in tr_glyph.layers if tr_layer.name in wLayers]

	def __collect_target_bounds(self, wGlyph, wLayers):
		'''Collect per-layer bounds of the active glyph's node selection.
		Returns {layer_name: Bounds or None}. Used by < Scale/Fit > paste.'''
		target_bounds = {}
		for layer_name in wLayers:
			layer_selection = wGlyph.selectedNodes(layer_name)
			if len(layer_selection):
				target_bounds[layer_name] = eNodesContainer(layer_selection).bounds
			else:
				target_bounds[layer_name] = None
		return target_bounds

	def __clear_selected(self):
		gallery_selection = [qidx.row() for qidx in self.lst_contours.selectedIndexes()]
		
		# - Get UIDs before removing to clean up clipboard
		uids_to_remove = []
		for idx in gallery_selection:
			item = self.mod_contours.item(idx)
			if item:
				uid = item.data(QtCore.Qt.UserRole + 1000)
				uids_to_remove.append(uid)
		
		# - Remove from model
		for idx in sorted(gallery_selection, reverse=True):
			self.mod_contours.removeRow(idx)
		
		# - Clean up clipboard
		for uid in uids_to_remove:
			if uid in self.contour_clipboard:
				del self.contour_clipboard[uid]

	def __cycle_icon_size(self):
		'''Cycle through icon sizes in grid mode only'''
		if self.btn_toggle_view.isChecked():
			# Advance to next size
			self.current_icon_size_index = (self.current_icon_size_index + 1) % len(self.icon_sizes)
			new_size = self.icon_sizes[self.current_icon_size_index]
			
			# Calculate grid size (icon size + padding)
			grid_size = new_size + 16
			
			# Apply new sizes
			self.lst_contours.setIconSize(QtCore.QSize(new_size, new_size))
			self.lst_contours.setGridSize(QtCore.QSize(grid_size, grid_size + 8))

	def __toggle_list_view_mode(self):
		if self.btn_toggle_view.isChecked():
			self.lst_contours.setViewMode(QtGui.QListView.IconMode)
			self.lst_contours.setResizeMode(QtGui.QListView.Adjust)
			
			self.lst_contours.setMovement(QtGui.QListView.Snap)
			self.lst_contours.setDragDropMode(QtGui.QAbstractItemView.InternalMove)
			self.lst_contours.setSelectionMode(QtGui.QAbstractItemView.ExtendedSelection)
			self.lst_contours.setDropIndicatorShown(True)
			self.lst_contours.setAcceptDrops(True)
			self.lst_contours.setDefaultDropAction(QtCore.Qt.MoveAction)
			
			# Use current icon size from cycling
			current_size = self.icon_sizes[self.current_icon_size_index]
			grid_size = current_size + 16
			self.lst_contours.setIconSize(QtCore.QSize(current_size, current_size))
			self.lst_contours.setGridSize(QtCore.QSize(grid_size, grid_size + 8))
			self.lst_contours.setSpacing(10)
		else:
			self.lst_contours.setViewMode(QtGui.QListView.ListMode)
			self.lst_contours.setResizeMode(QtGui.QListView.Adjust)
			self.lst_contours.setSelectionMode(QtGui.QAbstractItemView.ExtendedSelection)
			self.lst_contours.setDragDropMode(QtGui.QAbstractItemView.InternalMove)
			self.lst_contours.setDefaultDropAction(QtCore.Qt.MoveAction)
			
			self.lst_contours.setIconSize(QtCore.QSize(18, 18))
			self.lst_contours.setGridSize(QtCore.QSize()) 
			self.lst_contours.setSpacing(1)

	def __on_item_renamed(self, item):
		uid = item.data(QtCore.Qt.UserRole + 1000)
		
		if uid in self.contour_clipboard:
			# Extract the new name from item text
			item_text = item.text()
			
			# Parse format: "Name | N Nodes (Type)"
			if '|' in item_text:
				new_name = item_text.split('|')[0].strip()
			else:
				new_name = item_text.strip()
			
			# Update tr_glyph name
			tr_glyph = self.contour_clipboard[uid]
			tr_glyph.name = new_name

	def __create_list_item(self, uid, tr_glyph, fl_glyph=None, selection_dict=None):
		# - Extract data from first layer (all layers are isomorphic)
		first_layer = tr_glyph.layers[0]
		first_shape = first_layer.shapes[0]
		first_contour = first_shape.contours[0]
		
		# - Determine if partial from first contour
		is_partial = not first_contour.closed
		
		# - Calculate node count from first layer
		draw_count = len(first_layer.nodes)
		
		# - Determine color based on layer count
		masters_count = len(self.active_font.masters())
		layer_count = len(tr_glyph.layers)
		
		if layer_count == masters_count:
			conditional_color = 'green'
		elif layer_count == 1:
			conditional_color = 'red'
		else:
			conditional_color = 'blue'
		
		# - Create text label
		contour_type = 'Partial' if is_partial else 'Closed'
		new_item = QtGui.QStandardItem('{} | {} Nodes ({} Contour)'.format(tr_glyph.name, draw_count, contour_type))
		
		# - Create icon
		if fl_glyph is not None and selection_dict is not None:
			# - Copy operation: use current glyph contours
			draw_contours = [fl_glyph.contours()[cid] for cid in selection_dict.keys()]
			use_selection = fl_glyph.selectedNodes() if is_partial else None
		else:
			# - Load operation: convert tr_glyph to flContours
			draw_contours = []
			open_contours = []

			for shape in first_layer.shapes:
				for tr_contour in shape.contours:
					fl_contour = trNodes_to_flContour(tr_contour.nodes, is_closed=tr_contour.closed)
					
					if not tr_contour.closed:
						fl_contour.closed = True
						open_contours += fl_contour.nodes()
					
					draw_contours.append(fl_contour)

			use_selection = open_contours
		
		# Draw icon
		use_background = 'LightGray'
		new_icon = TRDrawIcon(draw_contours, selection=use_selection, foreground=conditional_color,	background=use_background)
		new_item.setIcon(new_icon)
		
		# Set item data
		new_item.setData(uid, QtCore.Qt.UserRole + 1000)
		new_item.setData(is_partial, QtCore.Qt.UserRole + 1001)
		new_item.setDropEnabled(False)
		new_item.setSelectable(True)
		
		return new_item

	def __reverse_selected(self):
		gallery_selection = [self.lst_contours.model().itemFromIndex(qidx) for qidx in self.lst_contours.selectedIndexes()]
		
		for clipboard_item in gallery_selection:
			item_uid = clipboard_item.data(QtCore.Qt.UserRole + 1000)
			clipboard_glyph = self.contour_clipboard[item_uid]
			
			# Reverse all contours in all layers
			for layer in clipboard_glyph.layers:
				for shape in layer.shapes:
					for contour in shape.contours:
						contour.reverse()

			# Modify caption
			if cfg_addon_reversed in clipboard_item.text():
				new_caption = clipboard_item.text().replace(cfg_addon_reversed, '')
			else:
				new_caption = clipboard_item.text() + cfg_addon_reversed

			clipboard_item.setText(new_caption)

	def copy_contour(self):
		'''Copy selected contours or partial paths to clipboard as trGlyph objects.'''
		# - Init
		wGlyph = eGlyph()
		current_contours = wGlyph.contours()
		process_layers = wGlyph._prepareLayers(pLayers)
		
		# - Build initial contour information
		selection_tuples = wGlyph.selectedAtContours()
		selection = {}
		is_partial = False
		
		for cid, node_selection in groupby(selection_tuples, lambda x:x[0]):
			node_list = []

			if not current_contours[cid].isAllNodesSelected():
				node_list = [node[1] for node in node_selection]
				is_partial = True

			selection[cid] = node_list

		# - Process
		if len(selection.keys()):

			# -- Create trGlyph structure for storage
			tr_glyph = Glyph(name=wGlyph.name)
			
			for layer_name in process_layers:
				# Create layer
				tr_layer = Layer(name=layer_name)
				
				# Get all contours from this layer
				all_contours = wGlyph.contours(layer_name)
				
				if not is_partial:
					stored_contours = []

					# - Store whole contours
					for cid in selection.keys():
						fl_contour = all_contours[cid]
						tr_contour = flNodes_to_trContour(fl_contour.nodes(), True)
						stored_contours.append(tr_contour)
						
					# - Create a shape containing the contours
					tr_shape = Shape(stored_contours)
					tr_layer.append(tr_shape)
				else:
					# - Store partial path as a single contour
					partial_nodes = []
					for cid, node_list in selection.items():
						contour_nodes = all_contours[cid].nodes()
						
						for nid in node_list:
							fl_node = contour_nodes[nid]
							# Ensure no start nodes end up in the clipboard
							if nid == 0 or nid == len(node_list) - 1:
								fl_node = fl6.flNode(fl_node.position, nodeType=fl_node.type)
							
							partial_nodes.append(fl_node)
					
					# - Create single contour from partial nodes
					tr_contour = flNodes_to_trContour(partial_nodes, False)
					tr_shape = Shape([tr_contour])
					tr_layer.append(tr_shape)
				
				tr_glyph.append(tr_layer)

			# - Generate unique identifier and store
			copy_uid = hash(random.getrandbits(128))
			self.contour_clipboard[copy_uid] = tr_glyph
						
			new_item =  self.__create_list_item(uid=copy_uid, tr_glyph=tr_glyph, fl_glyph=wGlyph, selection_dict=selection)
			self.mod_contours.appendRow(new_item)

			output(0, app_name, 'Copy contours; Glyph: %s; Layers: %s;' %(wGlyph.name, '; '.join(process_layers)))
		
	def paste_nodes(self, overwrite=False):
		'''Paste nodes over selection using node action collector.'''
		wGlyph = eGlyph()
		wLayers = wGlyph._prepareLayers(pLayers)
		gallery_selection = [self.lst_contours.model().itemFromIndex(qidx) for qidx in self.lst_contours.selectedIndexes()]
		do_delta = self.opt_delta_machine.isChecked()

		if len(gallery_selection):
			clipboard_item = gallery_selection[0]
			paste_uid = clipboard_item.data(QtCore.Qt.UserRole + 1000)
			tr_glyph = self.contour_clipboard[paste_uid]

			# - Paste with Delta Machine enabled
			if do_delta:
				virtual_axis, axis_data, target_data = self.__prep_delta_parameters(tr_glyph)
				target_bounds = self.__collect_target_bounds(wGlyph, wLayers)
				if virtual_axis is None: do_delta = False

			# - Paste: only to the layers chosen in the masthead
			paste_data = {}
			for tr_layer in self.__paste_layers(tr_glyph, wLayers):
				# - Paste with Delta Machine enabled
				if do_delta:
					current_bounds = target_bounds.get(tr_layer.name)
					if current_bounds is None:
						output(3, app_name, '< Delta Machine > skipped for layer "{}" — no target selection.'.format(tr_layer.name))
						process_layer = tr_layer
					else:
						print(f'{app_name}: Working in < Delta Machine > mode')
						
						if tr_layer.name in axis_data:
							tr_layer.stems = (axis_data[tr_layer.name])
						elif  tr_layer.name in target_data:
							tr_layer.stems = (target_data[tr_layer.name])
						else:
							output(3, app_name, '< Delta Machine > skipped for layer "{}" — no stem information provided.'.format(tr_layer.name))
							continue

						process_layer = tr_layer.scale_with_axis(virtual_axis, current_bounds.width, current_bounds.height)
				else:
					process_layer = tr_layer

				fl_contour = trNodes_to_flContour(process_layer.nodes, is_closed=False)
				paste_data[tr_layer.name] = eNodesContainer(fl_contour.nodes())

			if not len(paste_data):
				output(3, app_name, 'Nothing to paste: the item has none of the chosen layers ({}).'.format('; '.join(wLayers)))
				return

			TRNodeActionCollector.nodes_paste(wGlyph, list(paste_data.keys()), paste_data, self.node_align_state, (self.chk_paste_flip_h.isChecked(), self.chk_paste_flip_v.isChecked(), False, False, overwrite, False))
			
			if self.opt_round.isChecked():
				TRNodeActionCollector.node_round(pMode, pLayers, True, True)
	
	def __place_layer(self, tr_layer, current_bounds, delta_args, do_scale_fit):
		'''Place one clipboard layer (all its contours as a whole) for pasting.
		delta_args: (virtual_axis, axis_data, target_data) for Delta Machine, or None.
		- Delta Machine: fit into current_bounds with the virtual axis;
		- Scale/Fit: affine fit into current_bounds;
		- neither: keep size; align to current_bounds if there is a selection.
		Flip and align options apply in all three modes.
		Returns a new layer, or None if this layer must be skipped.'''
		align_origin = _ALIGN_STATE_TO_ORIGIN.get(self.node_align_state, TransformOrigin.CENTER)
		flip_h = self.chk_paste_flip_h.isChecked()
		flip_v = self.chk_paste_flip_v.isChecked()

		if delta_args is not None:
			virtual_axis, axis_data, target_data = delta_args

			if current_bounds is None:
				output(3, app_name, '< Delta Machine > skipped for layer "{}" — no target selection.'.format(tr_layer.name))
				return None

			print(f'{app_name}: Working in < Delta Machine > mode')

			if tr_layer.name in axis_data:
				tr_layer.stems = (axis_data[tr_layer.name])
			elif tr_layer.name in target_data:
				tr_layer.stems = (target_data[tr_layer.name])
			else:
				output(3, app_name, '< Delta Machine > skipped for layer "{}" — no stem information provided.'.format(tr_layer.name))
				return None

			process_layer = tr_layer.scale_with_axis(virtual_axis, current_bounds.width, current_bounds.height, transform_origin=TransformOrigin.CENTER)
			_apply_flip_inplace(process_layer, flip_h, flip_v)
			_align_layer_to_bounds(process_layer, current_bounds, align_origin)

		elif do_scale_fit:
			if current_bounds is None:
				output(3, app_name, '< Scale/Fit > skipped for layer "{}" — no target selection.'.format(tr_layer.name))
				return None

			print(f'{app_name}: Working in < Scale/Fit > mode')
			process_layer = tr_layer.clone()
			_scale_fit_layer_inplace(process_layer, current_bounds, flip_h, flip_v)
			_align_layer_to_bounds(process_layer, current_bounds, align_origin)

		else:
			# - Plain paste: no fitting. Flip in place; if there is a
			# - selection, align to it with the chosen align option.
			process_layer = tr_layer.clone()
			_apply_flip_inplace(process_layer, flip_h, flip_v)

			if current_bounds is not None:
				_align_layer_to_bounds(process_layer, current_bounds, align_origin)

		return process_layer

	def __combine_items(self, gallery_selection):
		'''All selected clipboard items as one group: a Glyph with one layer
		per layer name that every item has. Partial paths are left out.'''
		items = []
		for clipboard_item in gallery_selection:
			if clipboard_item.data(QtCore.Qt.UserRole + 1001):
				output(3, app_name, '< Partial path > not suitable for < Replace > operation!')
				continue
			items.append(self.contour_clipboard[clipboard_item.data(QtCore.Qt.UserRole + 1000)])

		if not len(items): return None
		if len(items) == 1: return items[0]

		combined = Glyph(name=' + '.join(item.name for item in items))
		for tr_layer in items[0].layers:
			if any(item.layer(tr_layer.name) is None for item in items[1:]): continue
			# - Rebuild from plain nodes: clone() deep-copies the parent item too
			contours = [Contour([Node(node.x, node.y, type=node.type, smooth=node.smooth) for node in contour.nodes], closed=contour.closed, proxy=False)
						for item in items for contour in item.layer(tr_layer.name).contours]
			new_layer = Layer(name=tr_layer.name)
			new_layer.append(Shape(contours))
			combined.append(new_layer)

		return combined

	def replace_contours(self):
		'''< Replace mode >: replace the selected contours with the selected
		clipboard contours. The clipboard group is placed as a whole (Delta,
		Scale/Fit or align), then each clipboard contour is matched to one
		selected contour and written over it in place. Contour order stays
		the same, so the layers stay compatible when all masters are done.
		Pairing, direction and start are decided on one layer and used on all.'''
		do_delta = self.opt_delta_machine.isChecked()
		do_scale_fit = self.opt_scale_fit.isChecked() and not do_delta

		wGlyph = eGlyph()
		wLayers = wGlyph._prepareLayers(pLayers)
		gallery_selection = [self.lst_contours.model().itemFromIndex(qidx) for qidx in self.lst_contours.selectedIndexes()]
		if not len(gallery_selection): return

		# - Targets: whole selected contours, by index (the same on every layer)
		current_contours = wGlyph.contours()
		target_cids = sorted(set(cid for cid, nid in wGlyph.selectedAtContours()))

		if not len(target_cids) or any(not current_contours[cid].isAllNodesSelected() for cid in target_cids):
			output(3, app_name, '< Replace > needs whole contours selected.')
			return

		# - Source: all selected items as one group
		src_glyph = self.__combine_items(gallery_selection)
		if src_glyph is None: return

		paste_layers = self.__paste_layers(src_glyph, wLayers)
		if not len(paste_layers):
			output(3, app_name, 'Nothing replaced: the items have none of the chosen layers ({}).'.format('; '.join(wLayers)))
			return

		target_bounds = self.__collect_target_bounds(wGlyph, [tr_layer.name for tr_layer in paste_layers])

		delta_args = None
		if do_delta:
			virtual_axis, axis_data, target_data = self.__prep_delta_parameters(src_glyph)
			if virtual_axis is not None: delta_args = (virtual_axis, axis_data, target_data)

		# - Place the group on every layer
		placed = OrderedDict()
		for tr_layer in paste_layers:
			process_layer = self.__place_layer(tr_layer, target_bounds.get(tr_layer.name), delta_args, do_scale_fit)
			if process_layer is not None:
				placed[tr_layer.name] = process_layer

		if not len(placed): return

		# - Plan once, on the active layer if possible
		def layer_targets(layer_name):
			layer_contours = wGlyph.contours(layer_name)
			return [flNodes_to_trContour(layer_contours[cid].nodes(), True) for cid in target_cids]

		active_name = wGlyph.activeLayer().name
		ref_name = active_name if active_name in placed else list(placed.keys())[0]

		# - Masters that are not replaced (active-layer or selected-layers mode,
		# - or a layer that was skipped). To keep them compatible, every new
		# - contour must have the node structure of its target there.
		untouched = [layer.name for layer in wGlyph.masters() if layer.name not in placed]
		required = None

		if len(untouched):
			keep_name = untouched[0]
			keep_contours = wGlyph.contours(keep_name)

			if len(keep_contours) <= max(target_cids):
				output(3, app_name, '< Replace > skipped: master "{}" has fewer contours than the selection.'.format(keep_name))
				return

			required = [contour_structure(flNodes_to_trContour(keep_contours[cid].nodes(), True)) for cid in target_cids]

			for other_name in untouched[1:]:
				other_contours = wGlyph.contours(other_name)
				if len(other_contours) <= max(target_cids) or [contour_structure(flNodes_to_trContour(other_contours[cid].nodes(), True)) for cid in target_cids] != required:
					output(3, app_name, '< Replace > masters "{}" and "{}" already differ at the selection; keeping "{}" compatible.'.format(keep_name, other_name, keep_name))

		try:
			steps, rejected = plan_contour_replace(layer_targets(ref_name), placed[ref_name].contours, required=required)
		except ValueError as error:
			output(3, app_name, '< Replace > skipped: contours do not match. {}'.format(error))
			return

		for t_idx, s_idx, cost, reason in rejected:
			if reason == 'structure':
				output(3, app_name, '< Replace > skipped selected contour {}: clipboard contour {} has other nodes than master "{}"; it would break compatibility.'.format(target_cids[t_idx], s_idx, untouched[0]))
			else:
				output(3, app_name, '< Replace > bad match skipped: selected contour {} with clipboard contour {} (cost {:.2f}).'.format(target_cids[t_idx], s_idx, cost))

		if not len(steps): return

		# - Other layers should pair the same way. Warn if they do not.
		ref_pairs = set((step.target, step.source) for step in steps)
		for layer_name, process_layer in placed.items():
			if layer_name == ref_name: continue
			try:
				other_steps, _ = plan_contour_replace(layer_targets(layer_name), process_layer.contours, max_cost=float('inf'))
				if not ref_pairs.issubset(set((step.target, step.source) for step in other_steps)):
					output(3, app_name, '< Replace > layer "{}" would pair differently; using the pairing of "{}".'.format(layer_name, ref_name))
			except ValueError:
				output(3, app_name, '< Replace > layer "{}" does not match on its own; using the pairing of "{}".'.format(layer_name, ref_name))

		# - Replace in place
		for layer_name, process_layer in placed.items():
			layer_contours = wGlyph.contours(layer_name)
			source_contours = process_layer.contours

			for step in steps:
				new_contour = apply_replace_step(source_contours[step.source], step)
				layer_contours[target_cids[step.target]].assign(trNodes_to_flContour(new_contour.nodes, is_closed=True))

		if self.opt_round.isChecked():
			TRNodeActionCollector.node_round(pMode, pLayers, True, True)

		wGlyph.updateObject(wGlyph.fl, 'Replace contours; Glyph: %s; Layers: %s' %(wGlyph.name, '; '.join(placed.keys())))

		# - Final check against the masters that were not replaced
		if len(untouched):
			keep_layer = wGlyph.layer(untouched[0])
			broken = [layer_name for layer_name in placed.keys() if not wGlyph.layer(layer_name).isCompatible(keep_layer, True)]
			if len(broken):
				output(3, app_name, '< Replace > layers not compatible with "{}" after replace: {}.'.format(untouched[0], '; '.join(broken)))

	def paste_contour(self):
		'''Paste whole contours from clipboard.'''
		if self.opt_replace.isChecked():
			return self.replace_contours()

		# - Init
		modifiers = QtGui.QApplication.keyboardModifiers()
		do_delta = self.opt_delta_machine.isChecked()
		do_scale_fit = self.opt_scale_fit.isChecked() and not do_delta  # delta wins if both checked

		wGlyph = eGlyph()
		wLayers = wGlyph._prepareLayers(pLayers)

		gallery_selection = [self.lst_contours.model().itemFromIndex(qidx) for qidx in self.lst_contours.selectedIndexes()]
		selection_tuples = wGlyph.selectedAtShapes()
		selected_shape_index = selection_tuples[0][0] if len(selection_tuples) else 0

		# - Selection bounds per layer. Collected once, before any contour
		# - is added, so that later items see the same target.
		target_bounds = self.__collect_target_bounds(wGlyph, wLayers)

		# - Process
		if len(gallery_selection):
			pasted_layers = set()

			for clipboard_item in gallery_selection:
				paste_uid = clipboard_item.data(QtCore.Qt.UserRole + 1000)
				is_partial = clipboard_item.data(QtCore.Qt.UserRole + 1001)
				tr_glyph = self.contour_clipboard[paste_uid]

				if is_partial:
					output(3, app_name, '< Partial path > not suitable for < Paste contours > operation!')
					continue

				# - Prep virtual axis (per item: the axis is built from the item)
				item_delta = do_delta
				virtual_axis = axis_data = target_data = None

				if item_delta:
					virtual_axis, axis_data, target_data = self.__prep_delta_parameters(tr_glyph)
					if virtual_axis is None: item_delta = False

				# - Only the layers chosen in the masthead
				for tr_layer in self.__paste_layers(tr_glyph, wLayers):
					layer_name = tr_layer.name

					work_layer = wGlyph.layer(layer_name) # Get destination layer or mask

					if modifiers == QtCore.Qt.AltModifier:
						work_layer = wGlyph.mask(layer_name, force_create=True)
						layer_name = work_layer.name

					if work_layer is not None:
						fl_contours = []
						delta_args = (virtual_axis, axis_data, target_data) if item_delta else None
						process_layer = self.__place_layer(tr_layer, target_bounds.get(tr_layer.name), delta_args, do_scale_fit)
						if process_layer is None: continue

						for tr_shape in process_layer.shapes:
							for tr_contour in tr_shape.contours:
								fl_contour = trNodes_to_flContour(tr_contour.nodes, is_closed=tr_contour.closed)
								fl_contours.append(fl_contour)

						if modifiers == QtCore.Qt.ShiftModifier or len(wGlyph.shapes(layer_name)) == 0:
							selected_shape = fl6.flShape()
							work_layer.addShape(selected_shape)
						else:
							selected_shape = wGlyph.shapes(layer_name)[selected_shape_index]

						selected_shape.addContours(fl_contours, True)
						pasted_layers.add(layer_name)

			if not len(pasted_layers):
				output(3, app_name, 'Nothing pasted: no item has any of the chosen layers ({}).'.format('; '.join(wLayers)))
				return

			if self.opt_round.isChecked():
				TRNodeActionCollector.node_round(pMode, pLayers, True, True)

			wGlyph.updateObject(wGlyph.fl, 'Paste contours; Glyph: %s; Layers: %s' %(wGlyph.name, '; '.join(sorted(pasted_layers))))

	def paste_path(self):
		'''Paste partial path (trace nodes).'''
		# - Init
		wGlyph = eGlyph()
		wLayers = wGlyph._prepareLayers(pLayers)
		gallery_selection = [self.lst_contours.model().itemFromIndex(qidx) for qidx in self.lst_contours.selectedIndexes()]

		# - Process
		if len(gallery_selection):
			combined_data = {}
			
			for clipboard_item in gallery_selection:
				paste_uid = clipboard_item.data(QtCore.Qt.UserRole + 1000)
				tr_glyph = self.contour_clipboard[paste_uid]

				for tr_layer in tr_glyph.layers:
					combined_data.setdefault(tr_layer.name, []).extend(tr_layer.nodes)

			for layer_name, tr_nodes in combined_data.items():
				work_layer = wGlyph.layer(layer_name)

				if work_layer is not None:
					new_contour = trNodes_to_flContour(tr_nodes, is_closed=self.opt_trace_close.isChecked())

					try:
						selected_shape = wGlyph.shapes(layer_name)[0]
					
					except IndexError:
						selected_shape = fl6.flShape()
						work_layer.addShape(selected_shape)

					selected_shape.addContours([new_contour], True)
			
			if self.opt_round.isChecked():
				TRNodeActionCollector.node_round(pMode, pLayers, True, True)

			wGlyph.updateObject(wGlyph.fl, 'Paste path; Glyph: %s; Layers: %s' %(wGlyph.name, '; '.join(wLayers)))

	# -- File operations
	def clipboard_save(self):
		'''Save clipboard to XML or binary file.'''
		fontPath = os.path.split(self.active_font.fg.path)[0]
		fname = QtGui.QFileDialog.getSaveFileName(self, 'Save clipboard data to file', fontPath, fileFormats)

		if fname != None:
			try:
				# Save as XML
				with open(fname, 'w') as exportFile:
					# Create root structure
					xml_data = '<?xml version="1.0" encoding="UTF-8"?><clipboard>'
					
					for uid, tr_glyph in self.contour_clipboard.items():
						xml_data += '<item uid="{}">'.format(uid)
						xml_data += tr_glyph.to_XML(exclude_attrs)
						xml_data += '</item>'
					
					xml_data += '</clipboard>'
					exportFile.write(xml_data)
				
				output(7, app_name, 'Font: %s; Clipboard data saved to XML: %s.' %(self.active_font.name, fname))
				
			except Exception as e:
				output(4, app_name, 'Error saving clipboard: %s' % str(e))
				
	def clipboard_load(self):
		'''Load clipboard from XML'''
		fontPath = os.path.split(self.active_font.fg.path)[0]
		fname = QtGui.QFileDialog.getOpenFileName(self, 'Load clipboard data from file', fontPath, fileFormats)
			
		if fname != None:
			try:
				# Load from XML
				with open(fname, 'r') as importFile:
					xml_content = importFile.read()
				
				# Parse XML (simplified parsing)
				import xml.etree.ElementTree as ET
				root = ET.fromstring(xml_content)
				
				self.contour_clipboard = {}
				
				for item in root.findall('item'):
					uid = int(item.get('uid'))
					glyph_elem = item.find('glyph')
					
					if glyph_elem is not None:
						# Reconstruct trGlyph from XML
						tr_glyph = Glyph.from_XML(ET.tostring(glyph_elem, encoding='unicode'))
						self.contour_clipboard[uid] = tr_glyph
						
						# Add to gallery
						'''
						glyph_name = tr_glyph.name if tr_glyph.name else 'Unnamed'
						layer_count = len(tr_glyph.layers)
						contour_count = sum(len(shape.contours) for layer in tr_glyph.layers for shape in layer.shapes)
						
						new_item = QtGui.QStandardItem('{} | {} Layers | {} Contours'.format(glyph_name, layer_count, contour_count))
						new_item.setData(uid, QtCore.Qt.UserRole + 1000)
						new_item.setDropEnabled(False)
						new_item.setSelectable(True)
						'''

						new_item = self.__create_list_item(uid=uid, tr_glyph=tr_glyph)
						self.mod_contours.appendRow(new_item)
				
				output(6, app_name, 'Font: %s; Clipboard loaded from XML: %s.' %(self.active_font.name, fname))
			
			except Exception as e:
				output(4, app_name, 'Error loading clipboard: %s' % str(e))


# - Tabs -------------------------------
class tool_tab(QtGui.QWidget):
	def __init__(self):
		super(tool_tab, self).__init__()

		# - Init
		set_stylesheet = css_tr_button_dark if fl6.flPreferences().isDark else css_tr_button
		self.setStyleSheet(set_stylesheet)
		
		layoutV = QtGui.QVBoxLayout()
		layoutV.setContentsMargins(0, 0, 0, 0)
		
		# - Add widgets to main dialog 
		layoutV.addWidget(TRContourCopy())

		# - Build 
		self.setLayout(layoutV)

# - Test ----------------------
if __name__ == '__main__':
	test = tool_tab()
	test.setWindowTitle('%s %s' %(app_name, app_version))
	test.setGeometry(100, 100, 300, 400)
	test.setWindowFlags(QtCore.Qt.WindowStaysOnTopHint) # Always on top!!
	
	test.show()