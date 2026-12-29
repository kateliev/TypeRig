# MODULE: TypeRig / Core / Recorder / Review
# -----------------------------------------------------------
# Local review page for a finished (or interrupted) session.
#
#   python -m typerig.core.recorder review <session folder>
#
# Serves one page (review.html, next to this file) on
# 127.0.0.1, random port, random token; no CDN, no external
# requests. The page reads the session and writes edits.json.
# Export builds clean.json, summary.md and core/*.xml in memory
# and hands them to the browser as one zip, saved where the user
# chooses; nothing is written to the session folder by it.
# events.jsonl and states.jsonl are never changed. Standard
# library only; runs outside FontLab.
#
# Requests must carry the token (?t=... or X-Review-Token) and a
# Host of 127.0.0.1 / localhost on our port (no DNS rebinding).
# The server stops on "Close" in the page or after 2 hours idle.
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
import secrets
import threading
import time
import webbrowser

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

from typerig.core.recorder import model, store, clean
from typerig.core.recorder import diff as rdiff

# - Init --------------------------------
__version__ = '1.0.0'

PAGE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'review.html')
IDLE_LIMIT = 2 * 3600		# seconds without requests before the server stops
MAX_BODY = 8 * 1024 * 1024

# - Data for the page -------------------
def session_payload(folder):
	'''Everything the page needs, as one JSON-ready dict.'''
	session = store.load_session(folder)
	edits = store.load_edits(folder)
	used = set()
	events = []
	for e in session.events:
		ev = dict(e)
		glyphs = []
		for g in e.get('glyphs') or []:
			d = rdiff.diff_glyph(session.states, g.get('before'), g.get('after'))
			changed = {k: rdiff.changed_nodes(v) for k, v in d['layers'].items()}
			glyphs.append(dict(g, text=d['text'], changed=changed, changed_layers=list(d['layers'].keys())))
			for smap in (g.get('before'), g.get('after')):
				used.update((smap or {}).values())
		ev['glyphs'] = glyphs
		events.append(ev)
	return {
		'folder': folder,
		'meta': session.meta,
		'events': events,
		'states': {h: session.states[h] for h in used if h in session.states},
		'suggestions': clean.suggest_removals(session),
		'invariant': store.check_invariant(session.events),
		'warnings': session.warnings,
		'edits': edits,
		'applied': applied_summary(session, edits),
	}

def applied_summary(session, edits):
	'''Result of the decisions for the page: removed ids, merged groups,
	discontinuities {id of first event of the kept step: [glyphs]}.'''
	applied = clean.apply_edits(session, edits)
	disc = {}
	groups = []
	for st in applied['steps']:
		groups.append(st['ids'])
		bad = [g['name'] for g in st['glyphs'] if g.get('discontinuity')]
		if bad: disc[str(st['ids'][0])] = bad
	return {'removed': applied['removed'], 'groups': groups, 'discontinuity': disc, 'warnings': applied['warnings']}

def _clean_edits(data):
	'''Keep only known fields of posted edits.'''
	out = {'steps': {}, 'glyphs': {}}
	for k, v in (data.get('steps') or {}).items():
		if not isinstance(v, dict): continue
		item = {}
		if v.get('decision') in clean.DECISIONS and v.get('decision') != 'keep': item['decision'] = v['decision']
		for key in ('title', 'why'):
			if isinstance(v.get(key), str) and v[key].strip(): item[key] = v[key].strip()[:2000]
		if v.get('only_this_glyph'): item['only_this_glyph'] = True
		if item: out['steps'][str(int(k))] = item
	for k, v in (data.get('glyphs') or {}).items():
		if isinstance(v, dict) and v.get('control'): out['glyphs'][str(k)] = {'control': True}
	return out

# - Server ------------------------------
class ReviewServer(ThreadingHTTPServer):
	daemon_threads = True

	def __init__(self, folder, port=0):
		self.folder = folder
		self.token = secrets.token_urlsafe(18)
		self.last_request = time.time()
		self.lock = threading.Lock()
		self.export_cache = None		# (zip bytes, file name) of the last export
		ThreadingHTTPServer.__init__(self, ('127.0.0.1', port), ReviewHandler)

	@property
	def url(self):
		return 'http://127.0.0.1:{}/?t={}'.format(self.server_address[1], self.token)

class ReviewHandler(BaseHTTPRequestHandler):
	server_version = 'TypeRigReview/' + __version__

	def log_message(self, fmt, *args):
		pass		# quiet: the terminal shows the address only

	# - Checks --------------------------
	def _allowed(self):
		port = self.server.server_address[1]
		host = (self.headers.get('Host') or '').lower()
		if host not in ('127.0.0.1:{}'.format(port), 'localhost:{}'.format(port)):
			return False
		query = parse_qs(urlparse(self.path).query)
		token = (query.get('t') or [None])[0] or self.headers.get('X-Review-Token')
		return token is not None and secrets.compare_digest(token, self.server.token)

	def _send(self, code, body, ctype='application/json; charset=utf-8', filename=None):
		if isinstance(body, (dict, list)):
			body = json.dumps(body, ensure_ascii=False).encode('utf-8')
		elif isinstance(body, str):
			body = body.encode('utf-8')
		self.send_response(code)
		self.send_header('Content-Type', ctype)
		self.send_header('Content-Length', str(len(body)))
		if filename:
			self.send_header('Content-Disposition', 'attachment; filename="{}"'.format(filename.replace('"', '')))
		self.send_header('Cache-Control', 'no-store')
		self.send_header('X-Content-Type-Options', 'nosniff')
		self.send_header('Referrer-Policy', 'no-referrer')
		self.send_header('Content-Security-Policy', "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; img-src 'self' data:")
		self.end_headers()
		self.wfile.write(body)

	def _body(self):
		n = int(self.headers.get('Content-Length') or 0)
		if n > MAX_BODY: raise ValueError('request too large')
		return json.loads(self.rfile.read(n).decode('utf-8') or '{}')

	# - Routes --------------------------
	def do_GET(self):
		self.server.last_request = time.time()
		if not self._allowed(): return self._send(403, {'error': 'forbidden'})
		path = urlparse(self.path).path
		try:
			if path == '/':
				with io.open(PAGE, 'r', encoding='utf-8') as fh:
					page = fh.read().replace('__REVIEW_TOKEN__', self.server.token)
				return self._send(200, page, 'text/html; charset=utf-8')
			if path == '/api/session':
				with self.server.lock:
					return self._send(200, session_payload(self.server.folder))
			if path == '/api/export.zip':
				cache = self.server.export_cache
				if cache is None: return self._send(404, {'error': 'no export built yet'})
				return self._send(200, cache[0], 'application/zip', filename=cache[1])
		except Exception as e:
			return self._send(500, {'error': repr(e)})
		return self._send(404, {'error': 'not found'})

	def do_POST(self):
		self.server.last_request = time.time()
		if not self._allowed(): return self._send(403, {'error': 'forbidden'})
		path = urlparse(self.path).path
		try:
			if path == '/api/edits':
				data = _clean_edits(self._body())
				with self.server.lock:
					saved = store.save_edits(self.server.folder, data)
					session = store.load_session(self.server.folder)
					return self._send(200, {'edits': saved, 'applied': applied_summary(session, saved)})
			if path == '/api/export':
				with self.server.lock:
					data, summary, name = clean.export_zip(self.server.folder)
					self.server.export_cache = (data, name)
				return self._send(200, {'filename': name, 'size': len(data), 'summary': summary})
			if path == '/api/close':
				self._send(200, {'ok': True})
				threading.Thread(target=self.server.shutdown, daemon=True).start()
				return
		except Exception as e:
			return self._send(500, {'error': repr(e)})
		return self._send(404, {'error': 'not found'})

def _idle_watch(server):
	while True:
		time.sleep(60)
		if time.time() - server.last_request > IDLE_LIMIT:
			server.shutdown()
			return

def serve(folder, open_browser=True, port=0, ready=None):
	'''Run the review server until the page closes it (blocking).
	ready: optional callback(server) once listening (tests).'''
	server = ReviewServer(os.path.abspath(folder), port)
	print('TypeRig Recorder review: {}'.format(server.url))
	print('Session: {}'.format(server.folder))
	print('Close the page with "Close review" or press Ctrl+C here.')
	threading.Thread(target=_idle_watch, args=(server,), daemon=True).start()
	if ready is not None: ready(server)
	if open_browser:
		try:
			webbrowser.open(server.url)
		except Exception:
			pass
	try:
		server.serve_forever()
	except KeyboardInterrupt:
		pass
	finally:
		server.server_close()
	return server
