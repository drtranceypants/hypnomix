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


ZOOM_PCTS = (70, 80, 90, 100, 110, 120, 130)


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


def poll_until(fn, timeout: float = 10.0, interval: float = 0.25):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        try:
            res = fn()
            if res:
                return res
            last = res
        except Exception:
            pass
        time.sleep(interval)
    return last


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--app", default="/Applications/Hypnomix.app")
    ap.add_argument("--shots-dir", default="/tmp/hx-mac-shots")
    ap.add_argument("--port", type=int, default=8791)
    ap.add_argument("--open-session", default="", help="Optional session folder or session file to open via the live engine")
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
        time.sleep(0.8)

        # 1b. Verify app boots straight into /daw/ when Studio engine is installed
        boot_loc = drv.eval_json("return { path: location.pathname, href: location.href };")
        check(
            "Boot defaults straight into /daw/ when engine is installed",
            boot_loc["path"].startswith("/daw"),
            f"path={boot_loc['path']}",
        )

        # 2. Standalone App (`/`) dark theme + 100% default zoom (--ui-scale: 1.50)
        drv.call("navigate", path="/")
        time.sleep(2.0)
        standalone = drv.eval_json("""
            const cs = getComputedStyle(document.documentElement);
            const bodyBg = getComputedStyle(document.body).backgroundColor;
            return {
                url: location.pathname,
                theme: document.documentElement.dataset.theme || '',
                uiZoom: document.documentElement.dataset.uiZoom || '',
                uiScale: parseFloat(cs.getPropertyValue('--ui-scale')) || 0,
                bodyBg,
                title: document.title,
            };
        """)
        drv.snapshot(shots / "01-standalone.png")
        is_dark = (
            "rgb(24, 23, 21)" in standalone["bodyBg"]
            or "rgb(20, 18, 16)" in standalone["bodyBg"]
            or "rgb(11, 14, 20)" in standalone["bodyBg"]
            or standalone["theme"] in ("dark", "midnight", "slate")
        )
        check("Standalone dark Studio theme", is_dark, f"theme={standalone['theme']} bg={standalone['bodyBg']}")
        check(
            "Standalone default zoom 100% (--ui-scale 1.50)",
            abs(standalone["uiScale"] - 1.50) < 0.04 and standalone["uiZoom"] in ("", "100"),
            f"uiScale={standalone['uiScale']} uiZoom={standalone['uiZoom']}",
        )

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
        want_sess_name = Path(args.open_session).stem if args.open_session else ""
        daw_ready = poll_until(lambda: (lambda st: st if (st and st.get("connected") and not st.get("noengVisible") and st.get("tracks", 0) > 0 and (not want_sess_name or st.get("sessionName") == want_sess_name)) else None)(drv.eval_json("""
            const s = window.HX && HX.S && HX.S.session;
            const noeng = document.getElementById('noEngine') || document.getElementById('noeng');
            const noengVisible = !!(noeng && !noeng.hidden);
            return {
                hasHX: !!window.HX,
                connected: !!(window.HX && HX.mcp && HX.mcp.connected),
                noengVisible,
                sessionName: s ? s.name : '',
                tracks: s ? s.tracks.length : 0,
                returns: s ? s.returns.length : 0,
            };
        """)), timeout=45.0, interval=0.8)
        check("DAW connected to live engine", bool(daw_ready), str(daw_ready))
        time.sleep(2.0)

        # 4. DAW default zoom 100% (#btnZoomVal == '100%' and --ui-scale == 1.50)
        daw_zoom0 = drv.eval_json("""
            if (HX.setUiZoomPct) HX.setUiZoomPct(100);
            const zv = document.getElementById('btnZoomVal');
            return {
                zoomText: zv ? zv.textContent.trim() : '',
                uiScale: parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--ui-scale')) || 0,
            };
        """)
        check(
            "DAW default zoom 100% (--ui-scale 1.50)",
            daw_zoom0["zoomText"] == "100%" and abs(daw_zoom0["uiScale"] - 1.50) <= 0.02,
            f"zoomText={daw_zoom0['zoomText']!r} uiScale={daw_zoom0['uiScale']}",
        )

        # 5. Sweep ALL 7 zoom modes (70%, 80%, 90%, 100%, 110%, 120%, 130%)
        for pct in ZOOM_PCTS:
            expected_scale = round(1.5 * (pct / 100.0), 3)
            drv.eval_json(f"HX.setUiZoomPct({pct}); return true;")
            time.sleep(0.2)
            z = drv.eval_json("""
                const row = document.getElementById('topbarRow1');
                const left = document.getElementById('topbarLeft');
                const tabs = document.getElementById('viewTabs');
                const right = document.getElementById('topbarRight');
                const meter = document.getElementById('topMasterMeter');
                const tmm = document.querySelector('#topMasterMeter .tmm-val');
                const zv = document.getElementById('btnZoomVal');
                const ll = document.getElementById('btnLowLatency');

                const rRow = row ? row.getBoundingClientRect() : null;
                const rLeft = left ? left.getBoundingClientRect() : null;
                const rTabs = tabs ? tabs.getBoundingClientRect() : null;
                const rRight = right ? right.getBoundingClientRect() : null;
                const rMeter = meter ? meter.getBoundingClientRect() : null;

                const tabBtns = tabs ? [...tabs.querySelectorAll('button:not([hidden])')].filter(b => b.getBoundingClientRect().width > 10) : [];
                const tabTops = tabBtns.map(b => b.getBoundingClientRect().top);
                const tabsSingleRow = tabTops.length > 0 && (Math.max(...tabTops) - Math.min(...tabTops) <= 4);
                const rowSingleRow = !!(rRow && rTabs && rLeft && rRight
                    && Math.abs((rLeft.top + rLeft.height/2) - (rTabs.top + rTabs.height/2)) <= 10
                    && Math.abs((rRight.top + rRight.height/2) - (rTabs.top + rTabs.height/2)) <= 10
                    && rRow.height <= 90);
                const moreLeft = document.querySelector('#topbarLeft > .hx-more-wrap:not([hidden]) .hx-more-btn');
                const rMoreLeft = moreLeft ? moreLeft.getBoundingClientRect() : null;
                const moreLeftOk = !moreLeft || (
                    moreLeft.textContent.trim() === 'Tools ▾'
                    && moreLeft.scrollWidth <= moreLeft.clientWidth + 2
                    && rMoreLeft.right <= rLeft.right + 1
                    && rMoreLeft.right <= rTabs.left - 6
                );
                const overlapLeft = !!(rLeft && rTabs && (rLeft.right > rTabs.left + 2 || !moreLeftOk));
                const overlapRight = !!(rRight && rTabs && rTabs.right > rRight.left + 2);
                const centerErr = (rRow && rTabs) ? Math.abs((rTabs.left + rTabs.width/2) - (rRow.left + rRow.width/2)) : 999;

                const meterInLeft = !!(left && meter && left.contains(meter) && rMeter && rLeft && rTabs && rMeter.right <= rLeft.right + 2 && rMeter.right <= rTabs.left + 2);
                const tmmCS = tmm ? getComputedStyle(tmm) : null;
                const tmmVisible = !!(tmm && tmmCS && tmmCS.display !== 'none' && tmm.getBoundingClientRect().width > 5);
                const tmmUnclipped = !!(tmm && tmmVisible && tmm.scrollWidth <= tmm.clientWidth + 2);

                // LL button check: toggle on, inspect text, fixed width, .on class and color, then restore
                const wasOn = !!(ll && ll.classList.contains('on'));
                if (wasOn && HX.lowLatency) HX.lowLatency.setEnabled(false);
                const llOffText = ll ? ll.textContent.trim() : '';
                const llOffW = ll ? ll.getBoundingClientRect().width : 0;
                const llOffBg = ll ? getComputedStyle(ll).backgroundColor : '';
                const llOffCol = ll ? getComputedStyle(ll).color : '';
                if (HX.lowLatency) HX.lowLatency.setEnabled(true);
                const llOnText = ll ? ll.textContent.trim() : '';
                const llOnW = ll ? ll.getBoundingClientRect().width : 0;
                const llOnCls = !!(ll && ll.classList.contains('on'));
                const llOnPressed = ll ? ll.getAttribute('aria-pressed') : '';
                const llOnBg = ll ? getComputedStyle(ll).backgroundColor : '';
                const llOnCol = ll ? getComputedStyle(ll).color : '';
                if (HX.lowLatency) HX.lowLatency.setEnabled(wasOn);

                return {
                    uiScale: parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--ui-scale')) || 0,
                    zoomText: zv ? zv.textContent.trim() : '',
                    rowSingleRow,
                    tabsSingleRow,
                    visibleTabs: tabBtns.length,
                    centerErr: Math.round(centerErr),
                    overlapLeft,
                    overlapRight,
                    meterInLeft,
                    tmmVisible,
                    tmmUnclipped,
                    tmmScrollW: tmm ? tmm.scrollWidth : 0,
                    tmmClientW: tmm ? tmm.clientWidth : 0,
                    llOffText,
                    llOnText,
                    llOffW: Math.round(llOffW * 10) / 10,
                    llOnW: Math.round(llOnW * 10) / 10,
                    llOnCls,
                    llOnPressed,
                    llColorChanged: (llOnBg !== llOffBg) || (llOnCol !== llOffCol),
                    llOffBg,
                    llOnBg,
                };
            """)
            check(
                f"Zoom {pct}%: scale={expected_scale:.2f} & readout",
                abs(z["uiScale"] - expected_scale) <= 0.02 and z["zoomText"] == f"{pct}%",
                f"uiScale={z['uiScale']} text={z['zoomText']!r}",
            )
            check(
                f"Zoom {pct}%: topbar single-row, centered, no overlap",
                z["rowSingleRow"] and z["tabsSingleRow"] and z["visibleTabs"] >= 6 and z["centerErr"] <= 16 and not z["overlapLeft"] and not z["overlapRight"],
                f"row1={z['rowSingleRow']} tabs1={z['tabsSingleRow']} tabs={z['visibleTabs']} centerErr={z['centerErr']}px ovL={z['overlapLeft']} ovR={z['overlapRight']}",
            )
            check(
                f"Zoom {pct}%: Master meter in #topbarLeft & .tmm-val unclipped",
                z["meterInLeft"] and z["tmmUnclipped"],
                f"inLeft={z['meterInLeft']} vis={z['tmmVisible']} scroll={z['tmmScrollW']}<=client={z['tmmClientW']}",
            )
            check(
                f"Zoom {pct}%: LL button fixed width & active .on color",
                z["llOffText"] == "LL" and z["llOnText"] == "LL" and abs(z["llOnW"] - z["llOffW"]) <= 1.5 and z["llOnCls"] and z["llOnPressed"] == "true" and z["llColorChanged"],
                f"w={z['llOffW']}->{z['llOnW']} cls={z['llOnCls']} bg={z['llOffBg']}->{z['llOnBg']}",
            )

        # Reset zoom back to 100%
        drv.eval_json("HX.setUiZoomPct(100); return true;")
        time.sleep(0.3)

        # 6. Arrange view: groups folded by default + click .grp-fold unfolds & folds, zoom slider & Fit, playback jitter, bottom minimize
        grp_init = drv.eval_json("""
            HX.setView('arrange');
            const list = (HX.groups && HX.groups.list) ? HX.groups.list : [];
            const headersBefore = document.querySelectorAll('#viewArrange .th:not(.master):not(.return)').length;
            return {
                groupsCount: list.length,
                groupsFolded: list.filter(g => g.folded).length,
                headersBefore,
                hasFoldBtn: !!document.querySelector('#viewArrange .grp-fold'),
            };
        """)
        if grp_init["groupsCount"] > 0:
            init_folded = grp_init["groupsFolded"]
            check(
                "Arrange: grouped tracks honor folded state",
                init_folded >= 1,
                f"{init_folded}/{grp_init['groupsCount']} folded",
            )
            if grp_init["hasFoldBtn"]:
                drv.eval_json("const b = document.querySelector('#viewArrange .grp-fold'); if (b) b.click(); return true;")
                unfolded = poll_until(lambda: (lambda r: r if r["foldedCount"] != init_folded and r["headersAfter"] != grp_init["headersBefore"] else None)(drv.eval_json("""
                    const list = (HX.groups && HX.groups.list) ? HX.groups.list : [];
                    return {
                        foldedCount: list.filter(g => g.folded).length,
                        headersAfter: document.querySelectorAll('#viewArrange .th:not(.master):not(.return)').length,
                    };
                """)), timeout=4.0, interval=0.2)
                check(
                    "Arrange: clicking .grp-fold toggles group tracks",
                    bool(unfolded),
                    f"before={grp_init['headersBefore']} after={unfolded}",
                )
                drv.eval_json("const b = document.querySelector('#viewArrange .grp-fold'); if (b) b.click(); return true;")
                refolded = poll_until(lambda: (lambda r: r if r["foldedCount"] == init_folded and r["headersAfter"] == grp_init["headersBefore"] else None)(drv.eval_json("""
                    const list = (HX.groups && HX.groups.list) ? HX.groups.list : [];
                    return {
                        foldedCount: list.filter(g => g.folded).length,
                        headersAfter: document.querySelectorAll('#viewArrange .th:not(.master):not(.return)').length,
                    };
                """)), timeout=4.0, interval=0.2)
                check(
                    "Arrange: clicking .grp-fold again restores group tracks",
                    bool(refolded),
                    f"before={grp_init['headersBefore']} refolded={refolded}",
                )

        arr = drv.eval_json("""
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
            return { z0, zAfterSlider, zAfterFit };
        """)
        time.sleep(0.3)
        drv.snapshot(shots / "02-arrange.png")
        check(
            "Arrange: zoom slider & Fit work",
            abs(arr["zAfterSlider"] - arr["z0"]) > 0.2 and abs(arr["zAfterFit"] - arr["zAfterSlider"]) > 0.2,
            f"z0={arr['z0']:.2f} -> slider={arr['zAfterSlider']:.2f} -> fit={arr['zAfterFit']:.2f}",
        )

        # Playback topbar stability check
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
            return { xAfter, playing: !!(HX.T && HX.T.playing) };
        """)
        check(
            "Arrange: topbar stable during playback (no jitter)",
            abs(play_after["xAfter"] - play_check["xBefore"]) <= 1.5,
            f"dx={play_after['xAfter'] - play_check['xBefore']:.1f}px",
        )

        # Bottom bar minimize expands Arrange height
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
        check(
            "Arrange: minimizing bottom bar expands Arrange height",
            min_after["hMin"] > min_check["hOpen"] + 80,
            f"open={min_check['hOpen']:.0f}px -> minimized={min_after['hMin']:.0f}px",
        )

        # Stop playback before Session/Mixer checks
        drv.eval_json("if (HX.T && HX.T.playing && HX.toggle) HX.toggle(); return true;")
        time.sleep(0.3)

        # 7. Session view: hides folded group member tracks, scene launch & Fit button work
        drv.eval_json("HX.setView('session'); return true;")
        time.sleep(0.7)
        sess_info = drv.eval_json("""
            const colIds = [...document.querySelectorAll('#viewSession .col-h[data-tid]')].map(e => e.dataset.tid);
            const foldedMemberIds = [];
            for (const g of ((HX.groups && HX.groups.list) || [])) {
                if (g.folded && g.busId) {
                    for (const m of (g.members || [])) foldedMemberIds.push(m.trackId);
                }
            }
            const hiddenRespected = foldedMemberIds.every(id => !colIds.includes(id));
            const sl = document.getElementById('sesWidthSlider');
            if (sl) { sl.value = '84'; sl.dispatchEvent(new Event('input', { bubbles: true })); }
            const wSlid = (() => { const c = document.querySelector('#viewSession .col-h[data-tid]'); return c ? Math.round(c.getBoundingClientRect().width) : 0; })();
            const fitBtn = document.getElementById('sesWidthFitBtn');
            if (fitBtn) fitBtn.click();
            const wFit = (() => { const c = document.querySelector('#viewSession .col-h[data-tid]'); return c ? Math.round(c.getBoundingClientRect().width) : 0; })();
            const scn = document.querySelector('#viewSession .scene');
            if (scn) scn.click();
            return {
                colCount: colIds.length,
                foldedMembersCount: foldedMemberIds.length,
                hiddenRespected,
                hasFitBtn: !!fitBtn,
                wSlid,
                wFit,
                hasScene: !!scn,
            };
        """)
        time.sleep(0.4)
        drv.snapshot(shots / "03-session.png")
        drv.eval_json("if (HX.stopAllClips) HX.stopAllClips(); if (HX.T && HX.T.playing && HX.toggle) HX.toggle(); return true;")
        time.sleep(0.3)
        check(
            "Session: hides folded group member tracks",
            sess_info["hiddenRespected"],
            f"cols={sess_info['colCount']} foldedMembers={sess_info['foldedMembersCount']}",
        )
        check(
            "Session: Fit button & scene launch work",
            sess_info["hasFitBtn"] and sess_info["hasScene"] and sess_info["colCount"] > 0,
            f"wSlid={sess_info['wSlid']}px -> wFit={sess_info['wFit']}px cols={sess_info['colCount']}",
        )

        # 8. Mixer view: inserts <= 4 + Add slots, sends on all tracks, Fit, + Add picker viewport/Escape, ACE EQ opens bottom, external opens native window
        drv.eval_json("HX.setView('mixer'); return true;")
        time.sleep(0.6)
        mixer_info = drv.eval_json("""
            const strips = [...document.querySelectorAll('#viewMixer .strip:not(.master):not(.return)')];
            const maxIns = strips.reduce((m, s) => Math.max(m, s.querySelectorAll('.s-ins .ins, .s-ins .ins-pager').length), 0);
            const emptyTexts = [...document.querySelectorAll('#viewMixer .strip .ins.empty')].slice(0, 6).map(e => e.textContent.trim());
            const sendsCounts = strips.slice(0, 8).map(s => s.querySelectorAll('.s-sends .send-top').length);
            const labels = [...document.querySelectorAll('#viewMixer .strip:not(.master):not(.return) .send-lbl .sl-short')].slice(0, 6).map(e => e.textContent.trim());
            const sl = document.getElementById('mixWidthSlider');
            if (sl) { sl.value = '156'; sl.dispatchEvent(new Event('input', { bubbles: true })); }
            const firstW = strips[0] ? Math.round(strips[0].getBoundingClientRect().width) : 0;
            const fitBtn = document.getElementById('mixWidthFitBtn');
            if (fitBtn) fitBtn.click();
            const fitW = strips[0] ? Math.round(strips[0].getBoundingClientRect().width) : 0;
            if (sl) { sl.value = '116'; sl.dispatchEvent(new Event('input', { bubbles: true })); }
            const addBtn = document.querySelector('#viewMixer .strip .ins.empty');
            if (addBtn) addBtn.click();
            const pick = document.querySelector('.hx-pick');
            const pr = pick ? pick.getBoundingClientRect() : null;
            const pickInBounds = !!(pr && pr.top >= 0 && pr.left >= 0 && pr.right <= window.innerWidth + 1 && pr.bottom <= window.innerHeight + 1);
            // Press Escape to close picker
            document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
            const pickClosedOnEsc = !document.querySelector('.hx-pick');
            return {
                stripCount: strips.length,
                maxIns,
                emptyTexts,
                sendsCounts,
                labels,
                firstW,
                fitW,
                pickInBounds,
                pickClosedOnEsc,
                pickRect: pr ? { top: Math.round(pr.top), left: Math.round(pr.left), bottom: Math.round(pr.bottom), right: Math.round(pr.right) } : null,
                winH: window.innerHeight,
                winW: window.innerWidth,
            };
        """)
        drv.snapshot(shots / "04-mixer.png")
        check("Mixer: insert slots <= 4 with + Add slots", mixer_info["maxIns"] <= 4 and any("+ Add" in t for t in mixer_info["emptyTexts"]), f"maxIns={mixer_info['maxIns']} empty={mixer_info['emptyTexts'][:3]}")
        check(
            "Mixer: sends present on all tracks",
            all(c >= 2 for c in mixer_info["sendsCounts"]) and any(("Rev" in l or "Dly" in l or "Reverb" in l or "Delay" in l) for l in mixer_info["labels"]),
            f"sendsCounts={mixer_info['sendsCounts']} labels={mixer_info['labels']}",
        )
        check("Mixer: Fit button resizes strips", mixer_info["fitW"] < mixer_info["firstW"] or mixer_info["fitW"] <= 60, f"firstW={mixer_info['firstW']} -> fitW={mixer_info['fitW']}")
        check("Mixer: + Add picker inside viewport & closes on Escape", mixer_info["pickInBounds"] and mixer_info["pickClosedOnEsc"], f"inBounds={mixer_info['pickInBounds']} escClosed={mixer_info['pickClosedOnEsc']} rect={mixer_info['pickRect']}")

        # Clicking stock ACE EQ in Mixer opens bottom device bar
        eq_click = drv.eval_json("""
            const app = document.getElementById('app');
            if (app && !app.classList.contains('bottom-min') && HX.toggleBottom) HX.toggleBottom();
            const ins = [...document.querySelectorAll('#viewMixer .strip .ins:not(.empty)')].find(el => /ace\s*eq/i.test(el.textContent));
            if (ins) ins.click();
            return { foundEqIns: !!ins };
        """)
        time.sleep(0.5)
        eq_opened = drv.eval_json("""
            const app = document.getElementById('app');
            return {
                bottomOpen: !!(app && !app.classList.contains('bottom-min')),
                bottomTab: HX.S.ui.bottom,
                hasEqCanvas: !!document.querySelector('#devices .sv-eq-canvas'),
            };
        """)
        check(
            "Mixer: clicking stock ACE EQ opens bottom device bar",
            (not eq_click["foundEqIns"]) or (eq_opened["bottomOpen"] and eq_opened["bottomTab"] == "devices" and eq_opened["hasEqCanvas"]),
            f"click={eq_click} opened={eq_opened}",
        )

        # Clicking external plugin opens native macOS window (CGWindowListCopyWindowInfo)
        ext_info = drv.eval_json("""
            const extIns = [...document.querySelectorAll('#viewMixer .strip .ins:not(.empty)')].find(el => {
                const info = el.dataset.info || '';
                return /open plug-in window/i.test(info);
            });
            if (extIns) {
                extIns.click();
                return { via: 'mixer-ins', label: extIns.textContent.trim() };
            }
            HX.select(HX.S.session.master.id);
            HX.S.ui.bottom = 'devices';
            HX.emit('bottom');
            const extBtn = document.querySelector('#devices .dev-ext-open');
            if (extBtn) extBtn.click();
            return { via: extBtn ? 'dev-ext-open' : 'none', label: extBtn ? extBtn.textContent.trim() : '' };
        """)
        if ext_info["via"] != "none":
            eng_wins = poll_until(lambda: (lambda w: w if len(w) > 0 else None)(check_engine_onscreen_windows()), timeout=4.0, interval=0.3) or []
            check("Mixer/Devices: external plug-in opens native macOS window", len(eng_wins) > 0, f"via={ext_info['via']} wins={eng_wins}")
            # Close native editor window neatly
            drv.eval_json("const b = document.querySelector('#devices .dev-ext-open.open'); if (b) b.click(); return true;")
            time.sleep(0.4)

        # 9. Devices & ACE EQ: Post-EQ visualizer silent when stopped, active during playback, silent immediately after Stop; Drum Rack 16 pads
        drv.call("activate")
        time.sleep(0.25)
        drv.eval_json("""
            if (HX.T && HX.T.playing && HX.stop) HX.stop();
            if (HX.S && HX.S.session && HX.S.session.loop && HX.S.session.loop.on && HX.toggleLoop) HX.toggleLoop();
            const master = HX.S.session.master;
            const tracks = HX.allTracks ? HX.allTracks() : [master];
            const eqTrack = (tracks.find(t => t && t.kind !== 'master' && (t.devices || []).some(d => /ace\\s*eq/i.test(d.name)))
                || ((master && (master.devices || []).some(d => /ace\\s*eq/i.test(d.name))) ? master : tracks[0]));
            if (eqTrack) HX.select(eqTrack.id);
            if (HX.locate) HX.locate(160);
            const app = document.getElementById('app');
            if (app && app.classList.contains('bottom-min') && HX.toggleBottom) HX.toggleBottom();
            HX.S.ui.bottom = 'devices';
            HX.emit('bottom');
            if (HX.liveDevices && HX.liveDevices.syncWatches && eqTrack) HX.liveDevices.syncWatches(eqTrack);
            return true;
        """)
        time.sleep(0.8)
        drv.snapshot(shots / "05-devices-ace-eq.png")

        def sample_eq_viz():
            return drv.eval_json("""
                const cv = document.querySelector('#devices .sv-eq-canvas');
                if (!cv) return { ok: false };
                const ctx = cv.getContext('2d');
                const w = cv.width, h = cv.height;
                // Sample bottom spectrum zone (76%..90% height) across width to capture Post-EQ analyzer trace/fill
                const y0 = Math.floor(h * 0.76), y1 = Math.floor(h * 0.90);
                const x0 = Math.floor(w * 0.08), x1 = Math.floor(w * 0.86);
                let data = [];
                if (ctx && w > 20 && h > 20 && x1 > x0 && y1 > y0) {
                    const img = ctx.getImageData(x0, y0, x1 - x0, y1 - y0).data;
                    const step = Math.max(4, Math.floor(img.length / 400) * 4);
                    for (let i = 0; i < img.length; i += step) {
                        data.push(img[i], img[i + 1], img[i + 2]);
                    }
                }
                return {
                    ok: w > 100 && h > 40,
                    w, h,
                    playing: !!(HX.T && HX.T.playing),
                    rolling: !!(HX.liveDevices && HX.liveDevices.isRolling && HX.liveDevices.isRolling()),
                    tapCount: (HX.liveDevices && HX.liveDevices.tapState) ? HX.liveDevices.tapState.size : 0,
                    samples: data,
                };
            """)

        eq_stopped = sample_eq_viz()
        drv.call("activate")
        drv.eval_json("if (HX.play) HX.play(160); else if (HX.toggle) HX.toggle(); return true;")
        eq_playing = poll_until(
            lambda: (lambda s: s if s.get("playing") and (s.get("rolling") or pixel_diff(eq_stopped, s) > 0) else None)(sample_eq_viz()),
            timeout=3.5,
            interval=0.25,
        ) or sample_eq_viz()
        drv.eval_json("if (HX.stop) HX.stop(); else if (HX.toggle) HX.toggle(); return true;")
        eq_after_stop = poll_until(
            lambda: (lambda s: s if (not s.get("playing")) and (not s.get("rolling")) and s.get("tapCount") == 0 else None)(sample_eq_viz()),
            timeout=2.5,
            interval=0.2,
        ) or sample_eq_viz()

        def pixel_diff(a, b):
            sa, sb = a.get("samples", []), b.get("samples", [])
            n = min(len(sa), len(sb))
            if n == 0:
                return 0
            return sum(1 for i in range(n) if abs(sa[i] - sb[i]) > 6)

        diff_play = pixel_diff(eq_stopped, eq_playing)
        diff_stop = pixel_diff(eq_stopped, eq_after_stop)
        check(
            "Devices: ACE EQ Post-EQ visualizer silent when stopped -> active playing -> silent after Stop",
            eq_stopped["ok"] and (not eq_stopped["playing"]) and (not eq_stopped["rolling"]) and eq_stopped["tapCount"] == 0
            and eq_playing["playing"] and (eq_playing["rolling"] or diff_play > 0)
            and (not eq_after_stop["playing"]) and (not eq_after_stop["rolling"]) and eq_after_stop["tapCount"] == 0 and diff_stop <= 4,
            f"stopped(roll={eq_stopped['rolling']},tap={eq_stopped['tapCount']}) -> play(roll={eq_playing['rolling']},tap={eq_playing['tapCount']},diff={diff_play}) -> stop(roll={eq_after_stop['rolling']},tap={eq_after_stop['tapCount']},diffBase={diff_stop})",
        )

        # Drum Rack 16 pads fit cleanly without clipping
        drum_res = drv.eval_json("""
            const tracks = HX.S.session.tracks || [];
            const dt = tracks.find(t => HX.drumRack && HX.drumRack.isDrumTrack(t));
            if (!dt) return { found: false };
            HX.select(dt.id);
            HX.S.ui.bottom = 'devices';
            HX.emit('bottom');
            const ch = document.querySelector('#devices .dev-chain, #devices .chain');
            const dev = document.getElementById('devices');
            const rack = document.querySelector('#devices .drum-rack');
            if (rack) rack.scrollIntoView({ block: 'nearest', inline: 'nearest' });
            else if (ch) ch.scrollLeft = 0;
            const pads = [...document.querySelectorAll('#devices .drum-rack .dr-pad')];
            const drRect = dev ? dev.getBoundingClientRect() : null;
            const rRect = rack ? rack.getBoundingClientRect() : null;
            const padsFit = !!(drRect && rRect && pads.length === 16 && pads.every(p => {
                const pr = p.getBoundingClientRect();
                return pr.width > 12 && pr.height > 12 && pr.top >= drRect.top - 2 && pr.bottom <= drRect.bottom + 2 && pr.left >= drRect.left - 2 && pr.right <= drRect.right + 2;
            }));
            const noScrollClip = !!(rack && rack.scrollHeight <= rack.clientHeight + 4 && rack.scrollWidth <= rack.clientWidth + 4);
            return { found: true, track: dt.name, padCount: pads.length, padsFit, noScrollClip };
        """)
        if drum_res["found"]:
            check(
                "Devices: Drum Rack 16 pads fit cleanly without clipping",
                drum_res["padCount"] == 16 and drum_res["padsFit"] and drum_res["noScrollClip"],
                str(drum_res),
            )
        else:
            # Verify Drum Rack card builder if session had no drum track
            fallback_dr = drv.eval_json("""
                const t = { id: '__dr_test', name: 'Drums', kind: 'midi', color: '#e06c75', devices: [] };
                const card = HX.drumRack ? HX.drumRack.buildCard(t) : null;
                return { built: !!card, pads: card ? card.querySelectorAll('.dr-pad').length : 0 };
            """)
            check(
                "Devices: Drum Rack 16 pads (fallback builder, no drum track in session)",
                fallback_dr["built"] and fallback_dr["pads"] == 16,
                str(fallback_dr),
            )

        # 10. Clip & MIDI Editors
        audio_clip_res = drv.eval_json("""
            const tracks = HX.S.session.tracks || [];
            let hit = null;
            for (const t of tracks) {
                if (t.kind === 'audio' && (t.clips || []).length) {
                    hit = { t, c: t.clips[0] };
                    break;
                }
            }
            if (!hit) return { found: false };
            HX.select(hit.t.id, hit.c.id);
            HX.S.ui.bottom = 'clip';
            HX.emit('bottom');
            const tabs = [...document.querySelectorAll('#devices .clip-stab')].map(b => b.textContent.trim());
            return {
                found: true,
                track: hit.t.name,
                clip: hit.c.name,
                bottomTab: HX.S.ui.bottom,
                tabs,
                hasAudio: tabs.some(x => x === 'Audio'),
                hasTrans: tabs.some(x => x === 'Trans'),
                hasTune: tabs.some(x => x === 'Tune'),
                hasEnv: tabs.some(x => x === 'Env'),
                fxAllowed: !(HX.regionFx && HX.regionFx.hidden && HX.regionFx.hidden()),
                hasFx: tabs.some(x => x.startsWith('FX')),
            };
        """)
        if audio_clip_res["found"]:
            check(
                "Clip Editor: audio clip opens Audio/Trans/Tune/Env/FX tabs",
                audio_clip_res["bottomTab"] == "clip"
                and audio_clip_res["hasAudio"]
                and audio_clip_res["hasTrans"]
                and audio_clip_res["hasTune"]
                and audio_clip_res["hasEnv"]
                and (not audio_clip_res["fxAllowed"] or audio_clip_res["hasFx"]),
                str(audio_clip_res),
            )

        midi_clip_res = drv.eval_json("""
            const tracks = HX.S.session.tracks || [];
            let hit = null;
            for (const t of tracks) {
                if (t.kind === 'midi' && (t.clips || []).length) {
                    hit = { t, c: t.clips[0] };
                    break;
                }
            }
            if (!hit) return { found: false };
            HX.select(hit.t.id, hit.c.id);
            HX.S.ui.bottom = 'clip';
            HX.emit('bottom');
            const pr = document.querySelector('#devices .pr-wrap');
            const cvs = pr ? [...pr.querySelectorAll('canvas')] : [];
            const prRect = pr ? pr.getBoundingClientRect() : null;
            return {
                found: true,
                track: hit.t.name,
                clip: hit.c.name,
                hasPr: !!pr,
                canvasCount: cvs.length,
                prW: prRect ? Math.round(prRect.width) : 0,
                prH: prRect ? Math.round(prRect.height) : 0,
            };
        """)
        if midi_clip_res["found"]:
            check(
                "MIDI Editor: selecting MIDI clip opens Piano Roll cleanly",
                midi_clip_res["hasPr"] and midi_clip_res["canvasCount"] >= 1 and midi_clip_res["prW"] > 100 and midi_clip_res["prH"] > 60,
                str(midi_clip_res),
            )

        # 11. Review: #rvGoogleListener / #rvListenerModels with Audio Flamingo 3 & Instructions, .rv-bar buttons not clipped
        drv.eval_json("HX.setView('review'); return true;")
        time.sleep(0.6)
        rev_info = drv.eval_json("""
            const gListener = document.getElementById('rvGoogleListener');
            const mGroups = document.getElementById('rvListenerModels');
            const wikiBtn = document.getElementById('btnListenerWiki');
            const chips = mGroups ? [...mGroups.querySelectorAll('.rv-mchip-n')].map(e => e.textContent.trim()) : [];
            const bar = document.querySelector('#viewReview .rv-bar');
            const barRect = bar ? bar.getBoundingClientRect() : null;
            const btns = bar ? [...bar.querySelectorAll('button')] : [];
            const unclipped = !!(barRect && btns.length > 0 && btns.every(b => {
                const br = b.getBoundingClientRect();
                return br.height <= barRect.height + 2 && br.top >= barRect.top - 2 && br.bottom <= barRect.bottom + 2;
            }));
            return {
                hasListener: !!gListener,
                hasModels: !!mGroups,
                hasFlamingo3: chips.includes('Audio Flamingo 3'),
                hasInstructions: !!(wikiBtn && wikiBtn.textContent.trim() === 'Instructions'),
                unclipped,
                barH: barRect ? Math.round(barRect.height) : 0,
                btnHs: btns.map(b => Math.round(b.getBoundingClientRect().height)),
            };
        """)
        drv.snapshot(shots / "06-review.png")
        check(
            "Review: renders AI Listeners (Audio Flamingo 3 & Instructions) without clipping .rv-bar",
            rev_info["hasListener"] and rev_info["hasModels"] and rev_info["hasFlamingo3"] and rev_info["hasInstructions"] and rev_info["unclipped"],
            str(rev_info),
        )
        rev_grouped = poll_until(lambda: (lambda r: r if r and (r.get("hasGroups") or r.get("hasEmpty") or not r.get("connected")) else None)(drv.eval_json("""
            const connected = !!(HX.mcp && HX.mcp.connected);
            const groups = [...document.querySelectorAll('#viewReview .rv-group')];
            const empty = document.querySelector('#viewReview .rv-empty');
            const bar = document.querySelector('#viewReview .rv-bar');
            const strSeg = document.querySelector('#viewReview .rv-str-seg');
            const strBtns = strSeg ? [...strSeg.querySelectorAll('button')].map(b => b.textContent.trim()) : [];
            return {
                connected,
                hasGroups: groups.length > 0,
                hasEmpty: !!empty,
                groupCount: groups.length,
                hasViewToggle: !!document.querySelector('#viewReview .rv-view-seg'),
                hasStrengthPresets: strBtns.includes('Low') && strBtns.includes('Med') && strBtns.includes('High'),
                hasStrengthSlider: !!document.querySelector('#viewReview .rv-str-slider[type="range"]'),
                hasGroupApprove: !!(document.querySelector('#viewReview .rv-grp-approve') || document.querySelector('#viewReview .rv-approve-all')),
                hasRealReview: !!HX.realReview,
                hasBar: !!bar,
            };
        """)), timeout=2.0, interval=0.25) or {}
        if rev_grouped.get("hasGroups"):
            check(
                "Review: grouped mode renders groups, view toggle, strength presets/slider, and batch approve",
                rev_grouped.get("groupCount", 0) >= 3
                and rev_grouped.get("hasViewToggle")
                and rev_grouped.get("hasStrengthPresets")
                and rev_grouped.get("hasStrengthSlider")
                and rev_grouped.get("hasGroupApprove"),
                str(rev_grouped),
            )
        else:
            check(
                "Review: realReview and .rv-bar rendered cleanly (no scanned findings)",
                bool(rev_grouped.get("hasRealReview") and rev_grouped.get("hasBar")),
                str(rev_grouped),
            )

        # 11b. Thin Review Scanners strip + Thin bottom Assistant bar + Topbar menus + Shrinkable bottom bar
        polish_checks = drv.eval_json("""
            const gListener = document.getElementById('rvGoogleListener');
            const glH = gListener ? Math.round(gListener.getBoundingClientRect().height) : 999;
            const asEl = document.getElementById('assistant');
            const asH = asEl ? Math.round(asEl.getBoundingClientRect().height) : 999;
            const bSet = document.getElementById('btnSettings');
            const bFile = document.getElementById('btnFileMenu');
            const setLeftOfFile = !!(bSet && bFile && bSet.getBoundingClientRect().right <= bFile.getBoundingClientRect().left + 4);
            const menuIds = ['btnFileMenu', 'btnEditMenu', 'btnCreateMenu', 'btnViewMenu', 'btnOptionsMenu', 'btnHelpMenu'];
            const allMenusPresent = menuIds.every(id => !!document.getElementById(id));
            return { glH, asH, setLeftOfFile, allMenusPresent };
        """)
        check(
            "Review & Topbar: ultra-thin AI Scanners strip, thin collapsed Assistant bar, Settings left of File & 6 menus",
            polish_checks["glH"] <= 62 and polish_checks["asH"] <= 72 and polish_checks["setLeftOfFile"] and polish_checks["allMenusPresent"],
            str(polish_checks),
        )

        # Shrinkable bottom Devices bar check (84px skinny mode -> restore)
        shrink_res = drv.eval_json("""
            HX.setView('arrange');
            const app = document.getElementById('app');
            if (app.classList.contains('bottom-min') && HX.toggleBottom) HX.toggleBottom();
            const prevVar = app.style.getPropertyValue('--bottom-h');
            app.style.setProperty('--bottom-h', '84px');
            return { prevVar };
        """)
        time.sleep(0.35)
        shrink_measured = drv.eval_json("""
            const app = document.getElementById('app');
            const dev = document.getElementById('devices');
            const h = dev ? Math.round(dev.getBoundingClientRect().height) : 999;
            const density = dev ? (dev.dataset.density || '') : '';
            if (app) app.style.removeProperty('--bottom-h');
            return { h, density };
        """)
        check(
            "Devices: bottom bar shrinks cleanly to ~84px skinny density",
            shrink_measured["h"] <= 96 and shrink_measured["density"] in ("skinny", "compact"),
            str(shrink_measured),
        )

        # 12. DJ Mode: connects live to Entrancer (28 params), bottom bar minimized by default, Tracks & Files player tab works, dblclick macro opens device bar
        drv.eval_json("HX.setView('dj'); return true;")
        dj_conn = poll_until(lambda: (lambda r: r if r and r.get("connected") else None)(drv.eval_json("""
            const app = document.getElementById('app');
            return {
                connected: !!(HX.djState && HX.djState.connected),
                trackId: HX.djEngine ? HX.djEngine.trackId : null,
                pluginIndex: HX.djEngine ? HX.djEngine.pluginIndex : null,
                bottomMin: !!(app && app.classList.contains('bottom-min')),
            };
        """)), timeout=6.0, interval=0.3)
        dj_params_count = 0
        if dj_conn and dj_conn.get("connected"):
            drv.eval_json("""
                window.__hxDjDescCount = -1;
                HX.mcp.call('plugin_get_description', { id: HX.djEngine.trackId, pluginIndex: HX.djEngine.pluginIndex })
                  .then(d => { window.__hxDjDescCount = (d && d.parameters) ? d.parameters.length : 0; })
                  .catch(() => { window.__hxDjDescCount = -2; });
                return true;
            """)
            dj_params_count = poll_until(lambda: (lambda v: v if isinstance(v, int) and v >= 0 else None)(drv.eval_json("return window.__hxDjDescCount;")), timeout=4.0, interval=0.15) or 0
        drv.snapshot(shots / "07-dj.png")
        check(
            "DJ Mode: connected live to Entrancer with 28 params & bottom bar minimized by default",
            bool(dj_conn and dj_conn.get("connected") and dj_conn.get("bottomMin") and dj_params_count == 28),
            f"conn={dj_conn} params={dj_params_count}",
        )

        # Verify DJ Track Player & File Browser tab (`Tracks & Files`)
        dj_player_info = drv.eval_json("""
            const tabBtn = document.getElementById('djTabPlayer');
            if (tabBtn) tabBtn.click();
            const strip = document.getElementById('djPlayerStrip');
            const sr = strip ? strip.getBoundingClientRect() : null;
            const subTabs = strip ? [...strip.querySelectorAll('[data-player-tab]')].map(b => b.dataset.playerTab) : [];
            const trackRows = strip ? strip.querySelectorAll('.dj-tp-row').length : 0;
            return {
                hasBtn: !!tabBtn,
                peek: document.getElementById('app').dataset.djPeek,
                visible: !!(sr && sr.height >= 140 && sr.width >= 400),
                subTabs,
                trackRows,
            };
        """)
        drv.snapshot(shots / "07b-dj-player.png")
        drv.eval_json("const arrBtn = document.querySelector('#viewDj [data-peek=\"arrange\"]'); if (arrBtn) arrBtn.click(); return true;")
        check(
            "DJ Mode: Tracks & Files player/browser tab renders session tracks, songs & file browser",
            dj_player_info["hasBtn"]
            and dj_player_info["peek"] == "player"
            and dj_player_info["visible"]
            and dj_player_info["subTabs"] == ["in_session", "songs", "files"]
            and dj_player_info["trackRows"] > 0,
            str(dj_player_info),
        )

        # Double-click macro knob opens bottom device bar
        drv.eval_json("""
            const dial = document.querySelector('#viewDj .dj-rotary, #viewDj .dj-dial');
            if (dial) dial.dispatchEvent(new MouseEvent('dblclick', { bubbles: true, cancelable: true }));
            return true;
        """)
        time.sleep(0.4)
        dj_after_dbl = drv.eval_json("""
            const app = document.getElementById('app');
            return {
                bottomOpen: !!(app && !app.classList.contains('bottom-min')),
                bottomTab: HX.S.ui.bottom,
            };
        """)
        check(
            "DJ Mode: double-clicking macro opens bottom device bar",
            dj_after_dbl["bottomOpen"] and dj_after_dbl["bottomTab"] == "devices",
            str(dj_after_dbl),
        )
        drv.eval_json("HX.setView('arrange'); return true;")
        time.sleep(0.3)

        # 13. Knobs bottom popup: clicking #togControls opens .knobs-dock with 16 knobs in a single row, closes cleanly
        knobs_open = drv.eval_json("""
            const btn = document.getElementById('togControls');
            if (btn) btn.click();
            const dock = document.querySelector('.ctl-pop.knobs-dock');
            const body = dock ? dock.querySelector('.knobs-row-body') : null;
            const grid = dock ? dock.querySelector('.br-fx-grid') : null;
            const cards = dock ? [...dock.querySelectorAll('.br-fx-card')] : [];
            const tops = cards.map(c => Math.round(c.getBoundingClientRect().top));
            const singleRow = cards.length === 16 && (Math.max(...tops) - Math.min(...tops) <= 4);
            const fitsWidth = !!(body && grid && grid.scrollWidth <= body.clientWidth + 4);
            return {
                open: !!(dock && !dock.hidden && document.getElementById('app').classList.contains('knobs-open')),
                count: cards.length,
                singleRow,
                fitsWidth,
                scrollW: grid ? grid.scrollWidth : 0,
                clientW: body ? body.clientWidth : 0,
            };
        """)
        drv.snapshot(shots / "08-knobs-dock.png")
        knobs_closed = drv.eval_json("""
            const btn = document.getElementById('togControls');
            if (btn) btn.click();
            const dock = document.querySelector('.ctl-pop.knobs-dock');
            return {
                closed: !!(!dock || dock.hidden) && !document.getElementById('app').classList.contains('knobs-open'),
            };
        """)
        check(
            "Knobs popup: #togControls opens .knobs-dock with 16 single-row knobs & closes cleanly",
            knobs_open["open"] and knobs_open["count"] == 16 and knobs_open["singleRow"] and knobs_open["fitsWidth"] and knobs_closed["closed"],
            f"open={knobs_open} closed={knobs_closed}",
        )

        # 14. Settings modal (Generative Music tab) & App Overlay (Store / Wiki / Setup)
        settings_res = drv.eval_json("""
            if (HX.settings) HX.settings.open();
            const ov = document.getElementById('settingsOverlay');
            const genBtn = ov ? ov.querySelector('[data-tab="generative"]') : null;
            if (genBtn) genBtn.click();
            const titleEl = ov ? ov.querySelector('.st-pane-title') : null;
            const ok = !!(ov && !ov.hidden && genBtn && titleEl && /generative/i.test(titleEl.textContent));
            if (HX.settings) HX.settings.close();
            const closed = !!(ov && ov.hidden);
            return { hasGenTab: !!genBtn, paneTitle: titleEl ? titleEl.textContent : '', ok, closed };
        """)
        check("Settings: has Generative Music tab & closes cleanly", settings_res["ok"] and settings_res["closed"], str(settings_res))

        # App Overlay: Store (MPE partial dashed badge)
        drv.eval_json("HX.openAppOverlay('store'); return true;")
        store_res = poll_until(lambda: (lambda r: r if r and r.get("count", 0) > 0 else None)(drv.eval_json("""
            const ov = document.getElementById('appOverlay');
            const partial = ov ? [...ov.querySelectorAll('.hx-ov-mpe-partial')] : [];
            const dashed = partial.some(el => getComputedStyle(el).borderTopStyle === 'dashed' && el.textContent.trim() === 'MPE (partial)');
            return {
                open: !!(ov && !ov.hidden),
                count: ov ? ov.querySelectorAll('.hx-ov-card').length : 0,
                partialCount: partial.length,
                dashed,
            };
        """)), timeout=5.0, interval=0.25)
        check("App Overlay Store: shows MPE (partial) dashed badge", bool(store_res and store_res.get("open") and store_res.get("dashed")), str(store_res))

        # App Overlay: Wiki (renders cleanly without overlap)
        drv.eval_json("HX.openAppOverlay('wiki'); return true;")
        wiki_res = poll_until(lambda: (lambda r: r if r and r.get("links", 0) > 0 and r.get("h1") else None)(drv.eval_json("""
            const shell = document.querySelector('#appOverlay .hx-wiki-shell');
            const kids = shell ? [...shell.children] : [];
            const r0 = kids[0] ? kids[0].getBoundingClientRect() : null;
            const r1 = kids[1] ? kids[1].getBoundingClientRect() : null;
            const noOverlap = !!(r0 && r1 && r0.right <= r1.left + 2 && r1.width > 200);
            const h1 = document.querySelector('#appOverlay .hx-wiki-h1');
            return {
                hasShell: !!shell,
                links: document.querySelectorAll('#appOverlay .hx-wiki-link').length,
                h1: h1 ? h1.textContent.trim() : '',
                noOverlap,
            };
        """)), timeout=5.0, interval=0.25)
        check("App Overlay Wiki: renders cleanly without overlap", bool(wiki_res and wiki_res.get("noOverlap")), str(wiki_res))

        # App Overlay: Setup (5-column mode grid)
        drv.eval_json("HX.openAppOverlay('setup'); return true;")
        setup_res = poll_until(lambda: (lambda r: r if r and r.get("cards", 0) >= 5 else None)(drv.eval_json("""
            const grid = document.querySelector('#appOverlay .hx-ov-grid-5');
            const cards = grid ? [...grid.querySelectorAll('.hx-ov-pick')] : [];
            const tops = cards.slice(0, 5).map(c => Math.round(c.getBoundingClientRect().top));
            const fiveCols = cards.length >= 5 && (Math.max(...tops) - Math.min(...tops) <= 6);
            return { hasGrid: !!grid, cards: cards.length, fiveCols, tops };
        """)), timeout=5.0, interval=0.25)
        drv.snapshot(shots / "09-overlay-setup.png")
        drv.eval_json("HX.closeAppOverlay(); return true;")
        check("App Overlay Setup: shows 5-column mode grid", bool(setup_res and setup_res.get("fiveCols")), str(setup_res))

        # 15. MIDI instruments & drum kits sanity check
        tracks_check = drv.eval_json("""
            const midiTracks = (HX.S.session.tracks || []).filter(t => t.kind === 'midi');
            const withInst = midiTracks.filter(t => (t.devices || []).length > 0);
            return {
                midiCount: midiTracks.length,
                withInstCount: withInst.length,
                sample: withInst.slice(0, 4).map(t => ({ name: t.name, devs: (t.devices || []).map(d => d.name) })),
            };
        """)
        check(
            "MIDI tracks have instruments / drum kits loaded",
            tracks_check["midiCount"] == 0 or tracks_check["withInstCount"] > 0,
            str(tracks_check),
        )

        # Ensure transport stopped cleanly
        drv.eval_json("if (HX.T && HX.T.playing && HX.toggle) HX.toggle(); return true;")

        # 16. Import mode dialog: shows all 3 import options inside viewport, cancels cleanly to null
        import_dlg_open = drv.eval_json("""
            window.__hxImportDlgRes = '__pending__';
            HX.askImportMode('/tmp/DemoProject.als', false).then((v) => { window.__hxImportDlgRes = v; });
            const ov = document.querySelector('.hx-import-ov');
            const dlg = ov ? ov.querySelector('.hx-import-dlg') : null;
            const radios = dlg ? [...dlg.querySelectorAll('input[type="radio"][name="hxImportMode"]')] : [];
            const vals = radios.map(r => r.value);
            const r = dlg ? dlg.getBoundingClientRect() : null;
            const inViewport = !!(r && r.width > 100 && r.height > 100 && r.left >= 0 && r.top >= 0 && r.right <= window.innerWidth + 1 && r.bottom <= window.innerHeight + 1);
            return { open: !!ov, vals, defaultVal: (radios.find(x => x.checked) || {}).value || null, inViewport };
        """)
        import_dlg_closed = drv.eval_json("""
            const ov = document.querySelector('.hx-import-ov');
            const cancelBtn = ov ? [...ov.querySelectorAll('button')].find(b => b.textContent.trim() === 'Cancel') : null;
            if (cancelBtn) cancelBtn.click();
            return { closed: !document.querySelector('.hx-import-ov') };
        """)
        import_dlg_res = poll_until(
            lambda: (lambda r: r if (isinstance(r, dict) and r.get("done")) else None)(
                drv.eval_json("return { done: window.__hxImportDlgRes !== '__pending__', val: window.__hxImportDlgRes };")
            ),
            timeout=2.0,
            interval=0.05,
        )
        check(
            "ImportModeDialog: 3 modes visible inside viewport & cancels cleanly to null",
            bool(
                import_dlg_open.get("open")
                and import_dlg_open.get("vals") == ["full", "stems-wet", "stems-dry"]
                and import_dlg_open.get("defaultVal") == "full"
                and import_dlg_open.get("inViewport")
                and import_dlg_closed.get("closed")
                and isinstance(import_dlg_res, dict)
                and import_dlg_res.get("done")
                and import_dlg_res.get("val") is None
            ),
            f"open={import_dlg_open} closed={import_dlg_closed} res={import_dlg_res}",
        )

        # 17. Zero uncaught WKWebView JS errors across entire sweep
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
