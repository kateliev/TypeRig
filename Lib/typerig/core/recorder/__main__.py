# MODULE: TypeRig / Core / Recorder / Command line
# -----------------------------------------------------------
#   python -m typerig.core.recorder review <session folder> [--no-browser]
#   python -m typerig.core.recorder export <session folder> [--no-core] [--out DIR | --zip FILE]
#   python -m typerig.core.recorder check  <session folder>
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

import argparse
import os
import sys

# - Init --------------------------------
__version__ = '1.0.0'

# - Commands ----------------------------
def cmd_check(folder):
	from typerig.core.recorder import store, clean
	session = store.load_session(folder)
	print('Session: {}'.format(folder))
	print('Events: {} ({} steps)'.format(len(session.events), len(session.steps())))
	for w in session.warnings:
		print('Warning: {}'.format(w))
	violations = store.check_invariant(session.events)
	for v in violations:
		print('Invariant: glyph {glyph} step {event} (previous {previous}): {reason} {layers}'.format(**v))
	for s in clean.suggest_removals(session):
		print('Suggest removal: steps {} ({})'.format(', '.join(str(i) for i in s['ids']), s['reason']))
	return 1 if violations else 0

def cmd_export(folder, core_xml=True, out=None, zip_path=None):
	from typerig.core.recorder import clean
	if zip_path:
		data, _, name = clean.export_zip(folder, core_xml=core_xml)
		if os.path.isdir(zip_path): zip_path = os.path.join(zip_path, name)
		with open(zip_path, 'wb') as fh:
			fh.write(data)
		print(os.path.abspath(zip_path))
		return 0
	for path in clean.export(folder, core_xml=core_xml, out=out):
		print(path)
	return 0

def cmd_review(folder, open_browser=True, port=0):
	from typerig.core.recorder import review
	review.serve(folder, open_browser=open_browser, port=port)
	return 0

def main(argv=None):
	parser = argparse.ArgumentParser(prog='python -m typerig.core.recorder', description='TypeRig Recorder: review and export a recorded session.')
	parser.add_argument('command', choices=('review', 'export', 'check'))
	parser.add_argument('folder', help='session folder')
	parser.add_argument('--no-browser', action='store_true', help='review: print the address only')
	parser.add_argument('--port', type=int, default=0, help='review: port (default: random)')
	parser.add_argument('--no-core', action='store_true', help='export: skip the TypeRig core XML files')
	parser.add_argument('--out', help='export: folder for the files (default: the session folder)')
	parser.add_argument('--zip', dest='zip_path', help='export: write one zip instead (a file path, or a folder for <session>-export.zip)')
	args = parser.parse_args(argv)

	folder = os.path.abspath(args.folder)
	if not os.path.isdir(folder):
		parser.error('not a folder: {}'.format(folder))
	if args.command == 'check': return cmd_check(folder)
	if args.command == 'export': return cmd_export(folder, not args.no_core, args.out, args.zip_path)
	return cmd_review(folder, not args.no_browser, args.port)

if __name__ == '__main__':
	sys.exit(main())
