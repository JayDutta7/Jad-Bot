"""Frontend JavaScript tests executing ui/app.js in macOS JavaScriptCore (when available)."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest

JSC_BIN = "/System/Library/Frameworks/JavaScriptCore.framework/Versions/Current/Helpers/jsc"
UI_APP_JS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "ui", "app.js")


@unittest.skipUnless(os.path.exists(JSC_BIN), "macOS JavaScriptCore (jsc) binary not available")
class TestFrontendJavaScriptStability(unittest.TestCase):

    def _run_js_harness(self, scenario_js: str) -> dict:
        with open(UI_APP_JS, "r", encoding="utf-8") as f:
            app_source = f.read()

        harness = f"""
        const _elements = {{}};
        function makeEl(id) {{
          return {{
            id,
            textContent: '',
            innerHTML: '',
            value: '',
            placeholder: '',
            title: '',
            className: '',
            style: {{}},
            width: 400,
            height: 400,
            scrollHeight: 100,
            scrollTop: 0,
            _listeners: {{}},
            classList: {{
              _set: new Set(),
              add(c) {{ this._set.add(c); }},
              remove(c) {{ this._set.delete(c); }},
              contains(c) {{ return this._set.has(c); }},
            }},
            addEventListener(ev, fn) {{
              this._listeners[ev] = this._listeners[ev] || [];
              this._listeners[ev].push(fn);
            }},
            dispatchEvent(ev) {{
              const list = this._listeners[ev.type] || [];
              for (const fn of list) fn(ev);
            }},
            appendChild() {{}},
            remove() {{}},
            focus() {{}},
            click() {{ this.dispatchEvent({{ type: 'click', preventDefault() {{}} }}); }},
            pause() {{}},
            play() {{ return Promise.resolve(); }},
            getContext() {{
              return {{
                clearRect() {{}}, beginPath() {{}}, stroke() {{}}, moveTo() {{}}, lineTo() {{}},
                closePath() {{}}, arc() {{}}, fill() {{}},
              }};
            }},
            getAttribute(name) {{
              if (name === 'content' && id === 'meta_token') return 'unit-test-token';
              return '';
            }},
          }};
        }}

        const document = {{
          hidden: false,
          documentElement: {{ setAttribute() {{}}, style: {{}} }},
          body: {{ setAttribute() {{}} }},
          activeElement: null,
          getElementById(id) {{
            if (!_elements[id]) _elements[id] = makeEl(id);
            return _elements[id];
          }},
          querySelector(sel) {{
            if (sel === 'meta[name="jad-api-token"]') return makeEl('meta_token');
            return null;
          }},
          createElement(tag) {{ return makeEl(tag + '_' + Math.random()); }},
          addEventListener() {{}},
        }};

        const _fetchCalls = [];
        let _mockFetchImpl = async (url, opts) => {{
          _fetchCalls.push({{ url, opts }});
          return {{
            ok: true,
            status: 200,
            headers: {{ get: () => 'application/json' }},
            json: async () => ({{}}),
          }};
        }};

        function fetch(url, opts) {{
          return _mockFetchImpl(url, opts || {{}});
        }}

        class Event {{
          constructor(type, opts) {{ this.type = type; }}
          preventDefault() {{}}
        }}
        class AbortController {{
          constructor() {{ this.signal = {{}}; }}
          abort() {{}}
        }}

        const window = {{
          innerWidth: 1200,
          innerHeight: 800,
          addEventListener() {{}},
          SpeechRecognition: undefined,
          webkitSpeechRecognition: undefined,
          AudioContext: undefined,
          webkitAudioContext: undefined,
        }};
        const navigator = {{ geolocation: null }};
        const localStorage = {{ getItem() {{ return null; }}, setItem() {{}} }};
        const console = {{ log() {{}}, warn() {{}}, error() {{}} }};
        function setInterval() {{ return 1; }}
        function clearInterval() {{}}
        function setTimeout() {{ return 1; }}
        function clearTimeout() {{}}
        function requestAnimationFrame() {{}}

        {app_source}

        (async () => {{
          try {{
            {scenario_js}
          }} catch (e) {{
            print(JSON.stringify({{ fatal: String(e && e.stack ? e.stack : e) }}));
          }}
        }})();
        """

        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as tf:
            tf.write(harness)
            js_path = tf.name

        try:
            proc = subprocess.run([JSC_BIN, js_path], capture_output=True, text=True, timeout=10)
            self.assertEqual(proc.returncode, 0, f"jsc failed: {proc.stderr}")
            lines = [line.strip() for line in proc.stdout.strip().splitlines() if line.strip()]
            self.assertTrue(lines, f"No output from jsc. stderr={proc.stderr}")
            result = json.loads(lines[-1])
            self.assertNotIn("fatal", result, f"JS runtime error: {result.get('fatal')}")
            return result
        finally:
            if os.path.exists(js_path):
                os.remove(js_path)

    def test_offline_weather_and_api_token_header_and_dedupe(self):
        """Verifies loadWeather handles unavailable/cached/live states, sends X-JAD-Token, and prevents duplicates."""
        scenario = """
        const scenario_runner = async () => {
          // Let top-level boot fetches settle first so STATE.inFlight is clean
          await Promise.resolve();
          await Promise.resolve();
          await Promise.resolve();
          STATE.inFlight.clear();
          _fetchCalls.length = 0;

          // 1. Test offline/unavailable weather state
          _mockFetchImpl = async (url, opts) => {
            _fetchCalls.push({ url, headers: opts.headers || {} });
            return {
              ok: true,
              status: 200,
              headers: { get: () => 'application/json' },
              json: async () => ({
                status: 'unavailable',
                data_status: 'unavailable',
                location: 'Kolkata',
                temp_c: null,
                spoken_text: 'Live weather telemetry is unavailable.'
              }),
            };
          };
          await loadWeather();
          const unavailableText = DOM.weatherTemp.textContent;

          // 2. Test cached weather state
          _mockFetchImpl = async (url, opts) => {
            _fetchCalls.push({ url, headers: opts.headers || {} });
            return {
              ok: true,
              status: 200,
              headers: { get: () => 'application/json' },
              json: async () => ({
                status: 'cached',
                data_status: 'cached',
                location: 'Kolkata',
                temp_c: '29',
                condition: 'Clear',
                last_updated: '2026-11-29T19:00:00+05:30',
                spoken_text: 'Cached report'
              }),
            };
          };
          await loadWeather();
          const cachedText = DOM.weatherTemp.textContent;

          // 3. Test failed network request on chat / apiFetch throws cleanly without faking success
          _mockFetchImpl = async () => {
            return {
              ok: false,
              status: 401,
              headers: { get: () => 'application/json' },
              json: async () => ({ error: 'Unauthorized' }),
            };
          };
          let chatErrStatus = null;
          try {
            await apiFetch('/api/chat', { method: 'POST', body: JSON.stringify({ message: 'hi' }) }, 'test-key');
          } catch (e) {
            chatErrStatus = e.status;
          }

          // 4. Test duplicate in-flight protection
          STATE.inFlight.add('dup-action');
          let dupBlocked = false;
          try {
            await apiFetch('/api/weather', {}, 'dup-action');
          } catch (e) {
            dupBlocked = (e.code === 'IN_FLIGHT');
          }
          STATE.inFlight.delete('dup-action');

          // 5. Verify mic click when SpeechRecognition is undefined does not throw
          let micClickSafe = true;
          try {
            toggleMicCommand();
          } catch (e) {
            micClickSafe = false;
          }

          const tokenHeadersSent = _fetchCalls.every(c => c.headers && c.headers['X-JAD-Token'] === 'unit-test-token');
          print(JSON.stringify({
            unavailableText,
            cachedText,
            chatErrStatus,
            dupBlocked,
            micClickSafe,
            tokenHeadersSent,
            agentStateAfterInit: STATE.agentState
          }));
        };
        await scenario_runner();
        """
        res = self._run_js_harness(scenario)
        self.assertIn("Unavailable", res["unavailableText"])
        self.assertIn("[Cached]", res["cachedText"])
        self.assertEqual(res["chatErrStatus"], 401)
        self.assertTrue(res["dupBlocked"])
        self.assertTrue(res["micClickSafe"])
        self.assertTrue(res["tokenHeadersSent"])


if __name__ == "__main__":
    unittest.main()
