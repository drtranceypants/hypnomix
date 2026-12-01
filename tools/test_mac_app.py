#!/usr/bin/env python3
"""Real macOS App (WKWebView + live hypnomix-engine) E2E verification harness.

Unlike headless Chromium against mock data, this drives the ACTUAL installed
`/Applications/Hypnomix.app` native Swift `WKWebView` connected to the live
CoreAudio `hypnomix-engine`, capturing WebKit JS errors, native `WKWebView`
screenshots, and real macOS plugin editor window checks (`CGWindowListCopyWindowInfo`).

Usage:
    python3 tools/test_mac_app.py [--app /Applications/Hypnomix.app] [--shots-dir /tmp/hx-mac-shots] [--keep-open]
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path


class MacAppDriver:
    def __init__(self, test_dir: Path):
        self.test_dir = test_dir
        self.cmd_path = test_dir / "cmd.json"
        self.res_path = test_dir / "res.json"

    def call(self, op: str, timeout: float = 20.0, **kwargs):
        cid = uuid.uuid4().hex[:12]
        if self.res_path.exists():
            self.res_path.unlink()
        tmp = self.test_dir / "cmd.tmp.json"
        payload = {"id": cid, "op": op, **kwargs}
        tmp.write_text(json.dumps(payload), encoding="utf-8")
        tmp.rename(self.cmd_path)
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self.res_path.exists():
                try:
                    data = json.loads(self.res_path.read_text(encoding="utf-8"))
                except Exception:
                    time.sleep(0.05)
                    continue
                if data.get("id") == cid:
                    self.res_path.unlink(missing_ok=True)
                    return data
            time.sleep(0.05)
        raise TimeoutError(f"WKWebView bridge timed out on op={op}")

    def eval_json(self, js_expr: str, timeout: float = 15.0):
        wrapped = f"JSON.stringify((function(){{ {js_expr} }})())"
        r = self.call("eval", timeout=timeout, js=wrapped)
        if not r.get("ok"):
            raise RuntimeError(f"JS eval error: {r.get('error')}")
        val = r.get("value")
        return json.loads(val) if isinstance(val, str) else val

    def snapshot(self, out_path: Path):
        out_path.parent.mkdir(parents=True, exist_ok=True)
        r = self.call("snapshot", path=str(out_path))
        if not r.get("ok"):
            raise RuntimeError(f"Snapshot failed: {r.get('error')}")
        return r


def check_engine_onscreen_windows():
    """Return list of visible macOS windows owned by hypnomix-engine."""
    swift = r'''
import CoreGraphics
import Foundation
let list = CGWindowListCopyWindowInfo([.optionOnScreenOnly], kCGNullWindowID) as? [[String: Any]] ?? []
var out: [[String: Any]] = []
for w in list {
    let owner = w[kCGWindowOwnerName as String] as? String ?? ""
    if owner.lowercased().contains("hypnomix-engine") {
        let b = w[kCGWindowBounds as String] as? [String: Any] ?? [:]
        out.append([
            "owner": owner,
            "name": w[kCGWindowName as String] as? String ?? "",
            "width": b["Width"] ?? 0,
            "height": b["Height"] ?? 0,
        ])
    }
}
if let d = try? JSONSerialization.data(withJSONObject: out), let s = String(data: d, encoding: .utf8) {
    print(s)
}
'''
    out = subprocess.check_output(["swift", "-e", swift], text=True, timeout=15).strip()
    return json.loads(out) if out else []


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--app", default="/Applications/Hypnomix.app")
    ap.add_argument("--shots-dir", default="/tmp/hx-mac-shots")
    ap.add_argument("--port", type=int, default=8791)
    ap.add_argument("--open-session", default="", help="Optional session folder or .ardour file to open via the live engine")
    ap.add_argument("--keep-open", action="store_true")
    args = ap.parse_args()

    app_bin = Path(args.app) / "Contents/MacOS/Hypnomix"
    if not app_bin.is_file():
        print(f"FAIL: app binary not found at {app_bin}", file=sys.stderr)
        return 2

    shots = Path(args.shots_dir)
    shots.mkdir(parents=True, exist_ok=True)
    test_dir = Path(tempfile.mkdtemp(prefix="hx-mac-test-"))
    env = os.environ.copy()
    env["HYPNOMIX_TEST_DIR"] = str(test_dir)
    env["HYPNOMIX_PORT"] = str(args.port)

    proc = subprocess.Popen([str(app_bin)], env=env)
    drv = MacAppDriver(test_dir)
    results = []

    def check(name, ok, detail=""):
        results.append((name, bool(ok), detail))
        status = "PASS" if ok else "FAIL"
        print(f"[{status}] {name}" + (f" — {detail}" if detail else ""))

    try:
        # 1. Wait for WKWebView bridge to answer
        t0 = time.time()
        while time.time() - t0 < 30:
            try:
                p = drv.call("ping", timeout=2.0)
                if p.get("ok"):
                    break
            except Exception:
                time.sleep(0.25)
        else:
            raise RuntimeError("Hypnomix.app WKWebView bridge did not respond within 30s")

        drv.call("resize", width=1520, height=960)
        time.sleep(0.5)

        # 2. Standalone App (non-DAW `/`) dark theme + 150% default zoom
        drv.call("navigate", path="/")
        time.sleep(2.0)
        standalone = drv.eval_json("""
            const cs = getComputedStyle(document.documentElement);
            const bodyBg = getComputedStyle(document.body).backgroundColor;
            return {
                url: location.pathname,
                theme: document.documentElement.dataset.theme || '',
                uiScale: parseFloat(cs.getPropertyValue('--ui-scale')) || 0,
                bodyBg,
                title: document.title,
            };
        """)
        drv.snapshot(shots / "01-standalone.png")
        is_dark = "rgb(20, 18, 16)" in standalone["bodyBg"] or "rgb(11, 14, 20)" in standalone["bodyBg"] or standalone["theme"] in ("dark", "midnight", "slate")
        check("Standalone dark Studio theme", is_dark, f"theme={standalone['theme']} bg={standalone['bodyBg']}")
        check("Standalone default zoom 150%", abs(standalone["uiScale"] - 1.5) < 0.06, f"uiScale={standalone['uiScale']}")

        # 3. Navigate to `/daw/` and optionally open a real session on the live engine
        drv.call("navigate", path="/daw/")
        time.sleep(2.5)
        if args.open_session:
            sess_path = str(Path(args.open_session).expanduser())
            drv.eval_json(f"""
                if (window.HX && HX.menuSession) {{
                    HX.menuSession({{ op: 'open', path: {json.dumps(sess_path)} }});
                }}
                return true;
            """)
        deadline = time.time() + 45
        daw_ready = None
        while time.time() < deadline:
            try:
                st = drv.eval_json("""
                    const s = window.HX && HX.S && HX.S.session;
                    const noeng = document.getElementById('noeng');
                    const noengVisible = !!(noeng && !noeng.hidden);
                    return {
                        hasHX: !!window.HX,
                        connected: !!(window.HX && HX.mcp && HX.mcp.connected),
                        noengVisible,
                        sessionName: s ? s.name : '',
                        tracks: s ? s.tracks.length : 0,
                        returns: s ? s.returns.length : 0,
                    };
                """)
                if st and st.get("connected") and not st.get("noengVisible") and st.get("tracks", 0) > 0:
                    daw_ready = st
                    break
            except Exception:
                pass
            time.sleep(0.8)
        check("DAW connected to live engine", bool(daw_ready), str(daw_ready))
        time.sleep(2.0)

        # 4. Topbar view tabs centered + all 6 tabs unobstructed + fixed-width CPU & Master meters + default zoom 150%
        topbar = drv.eval_json("""
            const row = document.getElementById('topbarRow1');
            const left = document.getElementById('topbarLeft');
            const tabs = document.getElementById('viewTabs');
            const right = document.getElementById('topbarRight');
            const cpu = document.getElementById('cpuPct');
            const tmm = document.querySelector('#topMasterMeter .tmm-val');
            const rRow = row ? row.getBoundingClientRect() : null;
            const rLeft = left ? left.getBoundingClientRect() : null;
            const rTabs = tabs ? tabs.getBoundingClientRect() : null;
            const rRight = right ? right.getBoundingClientRect() : null;
            const tabBtns = tabs ? [...tabs.querySelectorAll('button:not([hidden])')] : [];
            const visibleTabs = tabBtns.filter(b => b.getBoundingClientRect().width > 10).map(b => b.textContent.trim().split(' ')[0]);
            const overlapLeft = !!(rLeft && rTabs && rLeft.right > rTabs.left + 2);
            const overlapRight = !!(rRight && rTabs && rRight.left < rTabs.right - 2);
            const centerErr = (rRow && rTabs) ? Math.abs((rTabs.left + rTabs.width/2) - (rRow.left + rRow.width/2)) : 999;
            return {
                centerErr: Math.round(centerErr),
                visibleTabs,
                overlapLeft,
                overlapRight,
                uiScale: parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--ui-scale')) || 0,
                cpuW: cpu ? Math.round(cpu.getBoundingClientRect().width) : 0,
                tmmW: tmm ? Math.round(tmm.getBoundingClientRect().width) : 0,
                groupsCount: (HX.groups && HX.groups.list) ? HX.groups.list.length : 0,
                groupsFolded: (HX.groups && HX.groups.list) ? HX.groups.list.filter(g => g.folded).length : 0,
            };
        """)
        check("Topbar viewTabs centered & unobstructed",
              topbar["centerErr"] <= 14 and len(topbar["visibleTabs"]) >= 6 and not topbar["overlapLeft"] and not topbar["overlapRight"],
              f"centerErr={topbar['centerErr']}px tabs={topbar['visibleTabs']} ovL={topbar['overlapLeft']} ovR={topbar['overlapRight']}")
        check("DAW default zoom 150%", abs(topbar["uiScale"] - 1.5) < 0.06, f"uiScale={topbar['uiScale']}")
        if topbar["groupsCount"] > 0:
            check("Grouped tracks folded by default", topbar["groupsFolded"] == topbar["groupsCount"],
                  f"{topbar['groupsFolded']}/{topbar['groupsCount']} groups folded")

        # 5. Arrange view: rAF loop alive, zoom slider works, Fit button works, bottom minimize expands Arrange
        arr = drv.eval_json("""
            HX.setView('arrange');
            const z0 = HX.S.ui.zoom;
            const slider = document.getElementById('arrWidthSlider');
            if (slider) {
                slider.value = '80';
                slider.dispatchEvent(new Event('input', { bubbles: true }));
            }
            const zAfterSlider = HX.S.ui.zoom;
            const fitBtn = document.getElementById('zoomFitBtn');
            if (fitBtn) fitBtn.click();
            const zAfterFit = HX.S.ui.zoom;
            const arrEl = document.getElementById('viewArrange');
            const hBefore = arrEl ? arrEl.getBoundingClientRect().height : 0;
            return { z0, zAfterSlider, zAfterFit, hBefore };
        """)
        time.sleep(0.3)
        drv.snapshot(shots / "02-arrange.png")
        check("Arrange zoom slider & Fit work", abs(arr["zAfterSlider"] - arr["z0"]) > 0.2 and abs(arr["zAfterFit"] - arr["zAfterSlider"]) > 0.2,
              f"z0={arr['z0']:.2f} -> slider={arr['zAfterSlider']:.2f} -> fit={arr['zAfterFit']:.2f}")

        # Verify rAF frame loop is running during live playback & meters don't shift topbar
        play_check = drv.eval_json("""
            const tabs = document.getElementById('viewTabs');
            const xBefore = tabs ? tabs.getBoundingClientRect().left : 0;
            if (HX.T && !HX.T.playing && HX.toggle) HX.toggle();
            return { xBefore, playing: !!(HX.T && HX.T.playing) };
        """)
        time.sleep(1.0)
        play_after = drv.eval_json("""
            const tabs = document.getElementById('viewTabs');
            const xAfter = tabs ? tabs.getBoundingClientRect().left : 0;
            const tr = HX.S.session.tracks.find(t => (t.devices||[]).some(d => /eq/i.test(d.name))) || HX.S.session.master;
            if (tr) HX.select(tr.id);
            return { xAfter, playing: !!(HX.T && HX.T.playing), selTrack: tr ? tr.name : '' };
        """)
        check("Topbar stable during playback (no meter jitter)", abs(play_after["xAfter"] - play_check["xBefore"]) <= 1.5,
              f"dx={play_after['xAfter'] - play_check['xBefore']:.1f}px")

        # Bottom toolbar minimize expands main view downward
        min_check = drv.eval_json("""
            const arrEl = document.getElementById('viewArrange');
            const hOpen = arrEl ? arrEl.getBoundingClientRect().height : 0;
            const app = document.getElementById('app');
            if (!app.classList.contains('bottom-min') && HX.toggleBottom) HX.toggleBottom();
            if (!app.classList.contains('dock-min') && HX.toggleDock) HX.toggleDock();
            return { hOpen };
        """)
        time.sleep(0.3)
        min_after = drv.eval_json("""
            const arrEl = document.getElementById('viewArrange');
            const hMin = arrEl ? arrEl.getBoundingClientRect().height : 0;
            const app = document.getElementById('app');
            if (app.classList.contains('bottom-min') && HX.toggleBottom) HX.toggleBottom();
            if (app.classList.contains('dock-min') && HX.toggleDock) HX.toggleDock();
            return { hMin };
        """)
        check("Bottom minimize expands main view", min_after["hMin"] > min_check["hOpen"] + 80,
              f"open={min_check['hOpen']:.0f}px -> minimized={min_after['hMin']:.0f}px")

        # 6. Mixer view: sends on every track (Rev/Dly), capped inserts <= 4, Fit works, + Add plugin inside viewport
        drv.eval_json("HX.setView('mixer'); return true;")
        time.sleep(0.6)
        mixer_info = drv.eval_json("""
            const strips = [...document.querySelectorAll('#viewMixer .strip:not(.master):not(.return)')];
            const maxIns = strips.reduce((m, s) => Math.max(m, s.querySelectorAll('.s-ins .ins, .s-ins .ins-pager').length), 0);
            const sendsCounts = strips.slice(0, 8).map(s => s.querySelectorAll('.s-sends .send-top').length);
            const labels = [...document.querySelectorAll('#viewMixer .strip:not(.master):not(.return) .send-lbl .sl-short')].slice(0, 6).map(e => e.textContent);
            const firstW = strips[0] ? Math.round(strips[0].getBoundingClientRect().width) : 0;
            const fitBtn = document.getElementById('mixWidthFitBtn');
            if (fitBtn) fitBtn.click();
            const fitW = strips[0] ? Math.round(strips[0].getBoundingClientRect().width) : 0;
            // Reset back to comfortable 116px and test + Add plugin popup bounds
            const sl = document.getElementById('mixWidthSlider');
            if (sl) { sl.value = '116'; sl.dispatchEvent(new Event('input', { bubbles: true })); }
            const addBtn = document.querySelector('#viewMixer .strip .ins.empty');
            if (addBtn) addBtn.click();
            const pick = document.querySelector('.hx-pick');
            const pr = pick ? pick.getBoundingClientRect() : null;
            const pickInBounds = !!(pr && pr.top >= 0 && pr.left >= 0 && pr.right <= window.innerWidth + 1 && pr.bottom <= window.innerHeight + 1);
            return {
                stripCount: strips.length,
                maxIns,
                sendsCounts,
                labels,
                firstW,
                fitW,
                pickInBounds,
                pickRect: pr ? { top: Math.round(pr.top), left: Math.round(pr.left), bottom: Math.round(pr.bottom), right: Math.round(pr.right) } : null,
                winH: window.innerHeight,
                winW: window.innerWidth,
            };
        """)
        time.sleep(0.3)
        drv.snapshot(shots / "03-mixer-popup.png")
        drv.eval_json("const p = document.querySelector('.hx-pick'); if (p) p.remove(); return true;")
        drv.snapshot(shots / "04-mixer.png")
        check("Mixer insert slots capped <= 4", mixer_info["maxIns"] <= 4, f"maxIns={mixer_info['maxIns']}")
        check("Mixer sends present on all tracks", all(c >= 2 for c in mixer_info["sendsCounts"]),
              f"sendsCounts={mixer_info['sendsCounts']} labels={mixer_info['labels']}")
        check("Mixer Fit button resizes strips", mixer_info["fitW"] < mixer_info["firstW"] or mixer_info["fitW"] <= 60,
              f"firstW={mixer_info['firstW']} -> fitW={mixer_info['fitW']}")
        check("Mixer + Add plugin popup stays inside viewport", mixer_info["pickInBounds"],
              f"rect={mixer_info['pickRect']} win={mixer_info['winW']}x{mixer_info['winH']}")

        # 7. Devices chain at 150% zoom: ACE EQ reactive visualizer + External plug-in window opens ON SCREEN
        dev_info = drv.eval_json("""
            HX.select(HX.S.session.master.id);
            HX.S.ui.bottom = 'devices';
            HX.emit('bottom');
            return {
                masterDevs: (HX.S.session.master.devices || []).map(d => d.name),
            };
        """)
        time.sleep(0.8)
        drv.snapshot(shots / "05-master-devices-ext.png")
        ext_card = drv.eval_json("""
            const chain = document.querySelector('#devices .dev-chain');
            const cr = chain ? chain.getBoundingClientRect() : null;
            const extBtn = document.querySelector('#devices .dev-ext-open');
            const eqCv = document.querySelector('#devices .sv-eq-canvas');
            const eqOk = !!(eqCv && eqCv.width > 100 && eqCv.height > 40);
            const overflowY = chain ? (chain.scrollHeight > chain.clientHeight + 8) : false;
            return {
                hasExtBtn: !!extBtn,
                extText: extBtn ? extBtn.textContent : '',
                eqOk,
                overflowY,
                chainH: cr ? Math.round(cr.height) : 0,
            };
        """)
        check("Bottom device chain has no vertical overflow at 150%", not ext_card["overflowY"],
              f"chainH={ext_card['chainH']}px")
        check("Master ACE EQ canvas rendered", ext_card["eqOk"])
        check("External plug-in shows sleek Open Window card", ext_card["hasExtBtn"],
              f"btn={ext_card['extText']!r}")

        # Click Open Window on external plug-in and verify native macOS window is ON SCREEN!
        if ext_card["hasExtBtn"]:
            drv.eval_json("const b = document.querySelector('#devices .dev-ext-open'); if (b) b.click(); return true;")
            time.sleep(1.5)
            eng_wins = check_engine_onscreen_windows()
            check("External plug-in native editor window visible ON SCREEN", len(eng_wins) > 0, str(eng_wins))
            # Close it neatly so it doesn't clutter
            drv.eval_json("const b = document.querySelector('#devices .dev-ext-open.open'); if (b) b.click(); return true;")
            time.sleep(0.4)

        # 8. MIDI instruments & drum kits loaded on MIDI tracks
        tracks_check = drv.eval_json("""
            const midiTracks = (HX.S.session.tracks || []).filter(t => t.kind === 'midi');
            const withInst = midiTracks.filter(t => (t.devices || []).length > 0);
            return {
                midiCount: midiTracks.length,
                withInstCount: withInst.length,
                sample: withInst.slice(0, 4).map(t => ({ name: t.name, devs: (t.devices || []).map(d => d.name) })),
            };
        """)
        check("MIDI tracks have instruments / drum kits loaded",
              tracks_check["midiCount"] == 0 or tracks_check["withInstCount"] > 0,
              str(tracks_check))

        # Stop playback cleanly
        drv.eval_json("if (HX.T && HX.T.playing && HX.toggle) HX.toggle(); return true;")

        # 9. Zero WKWebView JS errors
        errs = drv.call("errors").get("errors", [])
        check("Zero uncaught WKWebView JS errors", len(errs) == 0, str(errs[:5]))

        failed = [r for r in results if not r[1]]
        print(f"\nSUMMARY: {len(results) - len(failed)}/{len(results)} passed. Screenshots in {shots}")
        return 1 if failed else 0
    finally:
        if not args.keep_open:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()


if __name__ == "__main__":
    sys.exit(main())
