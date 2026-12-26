"""DSP regression tests for HypnoDAW's bundled Lua DSP plug-ins:
  - hypnomix/ardour/lua/hypnomix_dubstep.lua
  - hypnomix/ardour/lua/hypnomix_genre.lua
  - hypnomix/ardour/lua/hypnomix_entrancer.lua

Verifies every wave-2 DSP fix offline via LuaJIT (for Dubstep & Genre) and standard Lua 5.x
(for Entrancer, which exceeds LuaJIT's 60-upvalue limit and targets Studio's embedded Lua 5.3).
"""
import math
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parent.parent
LUA_DIR = REPO / "hypnomix" / "ardour" / "lua"
DUBSTEP_LUA = LUA_DIR / "hypnomix_dubstep.lua"
GENRE_LUA = LUA_DIR / "hypnomix_genre.lua"
ENTRANCER_LUA = LUA_DIR / "hypnomix_entrancer.lua"

LUAJIT = shutil.which("luajit") or ("/opt/homebrew/bin/luajit" if os.path.exists("/opt/homebrew/bin/luajit") else None)
LUA5 = shutil.which("lua") or ("/opt/homebrew/bin/lua" if os.path.exists("/opt/homebrew/bin/lua") else None)
LUAC = shutil.which("luac") or ("/opt/homebrew/bin/luac" if os.path.exists("/opt/homebrew/bin/luac") else None)

_RUNNER_LUAJIT = r"""
local ffi = require("ffi")
local plugin, inp, outp = arg[1], arg[2], arg[3]
local sr, bpm = tonumber(arg[4]), tonumber(arg[5])
local pstr, blkstr = arg[6] or "", arg[7] or "512"
local notime = (arg[8] == "notime")

local blks = {}
for b in string.gmatch(blkstr, "%d+") do blks[#blks + 1] = tonumber(b) end
if #blks == 0 then blks[1] = 512 end
local max_blk = 0
for _, b in ipairs(blks) do if b > max_blk then max_blk = b end end

ardour = function() end
local function zeros(n) local t = {} for i = 1, n do t[i] = 0.0 end return t end
local slices = {}
ARDOUR = {
	DSP = { DspShm = function(n)
		local o = {}
		function o:clear() for _, t in ipairs(slices) do for i = 1, #t do t[i] = 0.0 end end end
		function o:to_float(off)
			local t = zeros(n - off)
			slices[#slices + 1] = t
			return { array = function() return t end }
		end
		return o
	end },
	DataType = function() return "audio" end,
	ChanMapping = { Invalid = -1 },
}
dofile(plugin)

local params = dsp_params()
local ctrl = {}
for i, p in ipairs(params) do ctrl[i] = p.default end
local changes = {}
for k, v, at in string.gmatch(pstr, "(%d+)=([%-%d%.e]+)@?([%d%.]*)") do
	local port, val = tonumber(k) + 1, tonumber(v)
	if at ~= "" then changes[#changes + 1] = { t = tonumber(at), port = port, val = val }
	else ctrl[port] = val end
end
table.sort(changes, function(a, b) return a.t < b.t end)
CtrlPorts = { array = function() return ctrl end }

local f = assert(io.open(inp, "rb")); local data = f:read("*a"); f:close()
local n = math.floor(#data / 8)
local src = ffi.cast("const float*", data)
local dst = ffi.new("float[?]", n * 2)
dsp_init(sr)

local il, ir, ol, or_ = zeros(max_blk), zeros(max_blk), zeros(max_blk), zeros(max_blk)
local chans = { il, ir, ol, or_ }
local bufs = { get_audio = function(_, c) return { data = function() return { array = function() return chans[c + 1] end } end } end }
local in_map = { get = function(_, _, i) return i end }
local out_map = { get = function(_, _, i) return i + 2 end }
local ins = { { array = function() return il end }, { array = function() return ir end } }
local outs = { { array = function() return ol end }, { array = function() return or_ end } }

local use_runmap = (type(dsp_runmap) == "function")
local bps = bpm / (60.0 * sr)
local pos, ci, bi = 0, 1, 1
local t0 = os.clock()
while pos < n do
	local m = math.min(blks[bi], n - pos)
	bi = bi + 1; if bi > #blks then bi = 1 end
	while changes[ci] and changes[ci].t * sr <= pos do ctrl[changes[ci].port] = changes[ci].val; ci = ci + 1 end
	for i = 1, m do il[i] = src[(pos + i - 1) * 2]; ir[i] = src[(pos + i - 1) * 2 + 1] end
	if notime then
		time = nil
	else
		time = { tempo = bpm, beat = pos * bps, beat_end = (pos + m) * bps, beats_per_bar = 4.0, sample = pos, sample_end = pos + m }
	end
	if use_runmap then
		dsp_runmap(bufs, in_map, out_map, m, 0)
	else
		dsp_run(ins, outs, m)
	end
	for i = 1, m do dst[(pos + i - 1) * 2] = ol[i]; dst[(pos + i - 1) * 2 + 1] = or_[i] end
	pos = pos + m
end
io.stderr:write(string.format("rt_factor=%.4f\n", (os.clock() - t0) / (n / sr)))
local o = assert(io.open(outp, "wb")); o:write(ffi.string(dst, n * 8)); o:close()
"""

_RUNNER_LUA5 = r"""
local plugin, inp, outp = arg[1], arg[2], arg[3]
local sr, bpm = tonumber(arg[4]), tonumber(arg[5])
local pstr, blkstr = arg[6] or "", arg[7] or "512"
local notime = (arg[8] == "notime")

local blks = {}
for b in string.gmatch(blkstr, "%d+") do blks[#blks + 1] = tonumber(b) end
if #blks == 0 then blks[1] = 512 end
local max_blk = 0
for _, b in ipairs(blks) do if b > max_blk then max_blk = b end end

ardour = function() end
local function zeros(n) local t = {} for i = 1, n do t[i] = 0.0 end return t end
local slices = {}
ARDOUR = {
	DSP = { DspShm = function(n)
		local o = {}
		function o:clear() for _, t in ipairs(slices) do for i = 1, #t do t[i] = 0.0 end end end
		function o:to_float(off)
			local t = zeros(n - off)
			slices[#slices + 1] = t
			return { array = function() return t end }
		end
		return o
	end },
	DataType = function() return "audio" end,
	ChanMapping = { Invalid = -1 },
}
dofile(plugin)

local params = dsp_params()
local ctrl = {}
for i, p in ipairs(params) do ctrl[i] = p.default end
local changes = {}
for k, v, at in string.gmatch(pstr, "(%d+)=([%-%d%.e]+)@?([%d%.]*)") do
	local port, val = tonumber(k) + 1, tonumber(v)
	if at ~= "" then changes[#changes + 1] = { t = tonumber(at), port = port, val = val }
	else ctrl[port] = val end
end
table.sort(changes, function(a, b) return a.t < b.t end)
CtrlPorts = { array = function() return ctrl end }

local f = assert(io.open(inp, "rb")); local data = f:read("*a"); f:close()
local n = math.floor(#data / 8)
local unpack, pack = string.unpack, string.pack
local sl, sr_in = {}, {}
local idx = 1
for i = 1, n do
	local a, b
	a, b, idx = unpack("<ff", data, idx)
	sl[i] = a; sr_in[i] = b
end

dsp_init(sr)
local il, ir, ol, or_ = zeros(max_blk), zeros(max_blk), zeros(max_blk), zeros(max_blk)
local chans = { il, ir, ol, or_ }
local bufs = { get_audio = function(_, c) return { data = function() return { array = function() return chans[c + 1] end } end } end }
local in_map = { get = function(_, _, i) return i end }
local out_map = { get = function(_, _, i) return i + 2 end }
local ins = { { array = function() return il end }, { array = function() return ir end } }
local outs = { { array = function() return ol end }, { array = function() return or_ end } }

local use_runmap = (type(dsp_runmap) == "function")
local bps = bpm / (60.0 * sr)
local out_chunks = {}
local pos, ci, bi = 0, 1, 1
local t0 = os.clock()
while pos < n do
	local m = math.min(blks[bi], n - pos)
	bi = bi + 1; if bi > #blks then bi = 1 end
	while changes[ci] and changes[ci].t * sr <= pos do ctrl[changes[ci].port] = changes[ci].val; ci = ci + 1 end
	for i = 1, m do il[i] = sl[pos + i]; ir[i] = sr_in[pos + i] end
	if notime then
		time = nil
	else
		time = { tempo = bpm, beat = pos * bps, beat_end = (pos + m) * bps, beats_per_bar = 4.0, sample = pos, sample_end = pos + m }
	end
	if use_runmap then
		dsp_runmap(bufs, in_map, out_map, m, 0)
	else
		dsp_run(ins, outs, m)
	end
	local buf = {}
	for i = 1, m do buf[i] = pack("<ff", ol[i], or_[i]) end
	out_chunks[#out_chunks + 1] = table.concat(buf)
	pos = pos + m
end
io.stderr:write(string.format("rt_factor=%.4f\n", (os.clock() - t0) / (n / sr)))
local o = assert(io.open(outp, "wb")); o:write(table.concat(out_chunks)); o:close()
"""


def _db(v):
    if v <= 0.0:
        return -float("inf")
    return 20.0 * math.log10(float(v))


def _rms(x):
    return float(np.sqrt(np.mean(x.astype(np.float64) ** 2)))


def _band_peak_rms_db(sig, sr, flo, fhi):
    s = sig.astype(np.float64)
    w = np.hanning(len(s))
    spec = np.abs(np.fft.rfft(s * w)) / (np.sum(w) / 2.0)
    freqs = np.fft.rfftfreq(len(s), 1.0 / sr)
    mask = (freqs >= flo) & (freqs <= fhi)
    return _db(float(np.max(spec[mask]))), _db(float(np.sqrt(np.mean(spec[mask] ** 2))))


def _centroid_hz(sig, sr, top=1e9):
    s = sig.astype(np.float64)
    w = np.hanning(len(s))
    mag = np.abs(np.fft.rfft(s * w))
    freqs = np.fft.rfftfreq(len(s), 1.0 / sr)
    mag = mag * (freqs < top)
    return float(np.sum(freqs * mag) / (np.sum(mag) + 1e-20))


def _run_plugin(plugin_path, x, sr=48000, bpm=140.0, params="", blocks="512", use_lua5=False, notime=False):
    exe = LUA5 if use_lua5 else (LUAJIT or LUA5)
    runner_src = _RUNNER_LUA5 if (use_lua5 or exe == LUA5) else _RUNNER_LUAJIT
    with tempfile.TemporaryDirectory(prefix="hx-lua-dsp-") as td:
        td_p = Path(td)
        runner = td_p / "run.lua"
        inp = td_p / "in.f32"
        outp = td_p / "out.f32"
        runner.write_text(runner_src, encoding="utf-8")
        x.astype("<f4").tofile(inp)
        cmd = [exe, str(runner), str(plugin_path), str(inp), str(outp), str(sr), str(bpm), params, blocks]
        if notime:
            cmd.append("notime")
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=120)
        if r.returncode != 0:
            raise RuntimeError(f"Lua DSP run failed ({plugin_path.name}): {r.stderr}")
        y = np.fromfile(outp, dtype="<f4").reshape(-1, 2)
        rt = float(r.stderr.strip().split("rt_factor=")[1].split()[0])
        return y, rt


class TestLuaDspSyntax(unittest.TestCase):
    def test_all_three_lua_plugins_compile_cleanly(self):
        if LUAC:
            for p in (DUBSTEP_LUA, GENRE_LUA, ENTRANCER_LUA):
                r = subprocess.run([LUAC, "-p", str(p)], capture_output=True, text=True, encoding="utf-8")
                self.assertEqual(r.returncode, 0, f"{p.name}: {r.stderr}")
        if LUAJIT:
            for p in (DUBSTEP_LUA, GENRE_LUA):
                r = subprocess.run([LUAJIT, "-bl", str(p)], capture_output=True, text=True, encoding="utf-8")
                self.assertEqual(r.returncode, 0, f"{p.name}: {r.stderr}")


@unittest.skipUnless(LUAJIT or LUA5, "luajit or lua not installed")
class TestDubstepLuaDsp(unittest.TestCase):
    def test_nan_and_inf_inputs_do_not_poison_output(self):
        sr = 48000
        t = np.arange(sr * 3) / sr
        x = np.stack([0.3 * np.sin(2 * np.pi * 60 * t), 0.3 * np.sin(2 * np.pi * 60 * t)], axis=1).astype(np.float32)
        x[9600, 0] = np.nan
        x[9601, 1] = np.inf
        x[9602, 0] = -np.inf
        y, _ = _run_plugin(DUBSTEP_LUA, x, sr=sr, bpm=140.0)
        nf = int(np.sum(~np.isfinite(y)))
        print(f"[dubstep NaN/Inf] non_finite={nf}/{y.size} (was 134400/134400 L tail)")
        self.assertEqual(nf, 0, "NaN/Inf spike must produce 0 non-finite samples")
        self.assertGreater(_rms(y[sr:]), 0.05, "Signal must recover cleanly after sanitized spike")

    def test_every_kind_of_style_plays_level_with_the_bass_or_a_little_under(self):
        # each made the bass up to 16 LU louder: the growl had one fixed level, however quiet the track was
        from hypnomix.core.dsp import lufs
        sr = 48000
        t = np.arange(sr * 10) / sr
        f = np.array([55.0, 55.0, 65.4, 49.0])[(t // 1.5).astype(int) % 4]
        ph = 2 * np.pi * np.cumsum(f) / sr
        bass = sum(np.sin(k * ph) / k for k in range(1, 12)) * (1.0 - 0.7 * ((t % 0.75) / 0.75))
        hats = 0.25 * np.random.default_rng(1).normal(size=len(t)) * np.exp(-(t % 0.25) * 60.0)
        styles = {
            "talking": "0=0.88,1=3,2=0.72,3=0.88,4=0.66,5=0.76,6=0.34,7=0.68,8=0.74,9=0.44,19=1,30=1,31=0.86,33=0.84,36=0.86,37=0.55,38=0.9",
            "tearout": "0=0.9,1=5,2=0.68,3=0.64,4=0.76,5=0.82,6=0.52,7=0.72,8=0.74,19=2,28=0.94,30=8,31=0.88,33=0.86,36=0.9,38=0.92",
            "deep": "0=0.78,1=2,2=0.44,3=0.18,5=0.28,7=0.24,8=0.34,11=0.34,12=0.18,18=0,30=12,36=0.68",
        }
        for name, params in styles.items():
            for place, song, apply_to in (("bass track", bass, 0), ("whole mix", bass + hats, 2)):
                for peak_db in (-3.0, -13.4, -24.0):
                    one = song / np.abs(song).max() * 10 ** (peak_db / 20)
                    x = np.stack([one, one], axis=1).astype(np.float32)
                    y, _ = _run_plugin(DUBSTEP_LUA, x, sr=sr, bpm=120.0, params=f"{params},17={apply_to}")
                    lu, pk = lufs(y, sr) - lufs(x, sr), _db(np.abs(y).max()) - _db(np.abs(x).max())
                    print(f"[dubstep level] {name} {place} {peak_db}: {lu:+.2f} LU, peak {pk:+.2f} dB")
                    with self.subTest(style=name, place=place, peak=peak_db):
                        self.assertLessEqual(lu, 0.0)
                        self.assertGreaterEqual(lu, -3.0)
                        self.assertLess(pk, 1.0)

    def test_silence_produces_exact_zero_no_thump(self):
        sr = 48000
        sil = np.zeros((sr * 2, 2), dtype=np.float32)
        for gm in (0, 1, 2, 3):
            y, _ = _run_plugin(DUBSTEP_LUA, sil, sr=sr, bpm=140.0, params=f"19={gm}")
            peak = float(np.abs(y).max())
            if gm == 0:
                print(f"[dubstep silence] grit_mode=0 peak={_db(peak):.2f} dBFS (was -53.35 dBFS)")
            self.assertEqual(peak, 0.0, f"grit_mode={gm} silence peak={_db(peak):.2f} dBFS (expected -inf)")

    def test_stereo_left_only_high_tone_has_no_wobble_crosstalk(self):
        sr = 48000
        t = np.arange(sr * 2) / sr
        x = np.zeros((sr * 2, 2), dtype=np.float32)
        x[:, 0] = 0.5 * np.sin(2 * np.pi * 1500.0 * t)
        # Apply To=Full Track (0), Formant=0, OTT=0, Delay=0, Cavern=0, Width=0, Growl Level=0
        y, _ = _run_plugin(DUBSTEP_LUA, x, sr=sr, bpm=140.0, params="17=0,3=0,8=0,11=0,12=0,13=0,37=0")
        r_rms_db = _db(_rms(y[sr // 2:, 1]))
        r_pk_db = _db(float(np.abs(y[sr // 2:, 1]).max()))
        l_rms_db = _db(_rms(y[sr // 2:, 0]))
        print(f"[dubstep L->R 1500Hz] R rms={r_rms_db:.2f} dBFS, R peak={r_pk_db:.2f} dBFS (was -20.41 / -7.71 dBFS)")
        self.assertGreater(l_rms_db, -25.0, "Left channel should still carry the wobbled tone")
        self.assertLess(r_rms_db, -70.0, f"Right channel crosstalk too high: {r_rms_db:.2f} dBFS RMS")
        self.assertLess(r_pk_db, -65.0, f"Right channel crosstalk peak too high: {r_pk_db:.2f} dBFS")

    def test_asymmetric_growl_dc_offset_blocked(self):
        sr = 48000
        t = np.arange(sr * 3) / sr
        x = np.stack([0.45 * np.sin(2 * np.pi * 65 * t), 0.45 * np.sin(2 * np.pi * 65 * t)], axis=1).astype(np.float32)
        for gm in (0, 1, 2, 3):
            y, _ = _run_plugin(DUBSTEP_LUA, x, sr=sr, bpm=140.0,
                               params=f"26=0,0=0,19={gm},5=0.9,37=0.8,9=0,11=0,12=0,39=0")
            dc_l_db = _db(abs(float(np.mean(y[sr:, 0].astype(np.float64)))))
            dc_r_db = _db(abs(float(np.mean(y[sr:, 1].astype(np.float64)))))
            print(f"[dubstep DC grit_mode={gm}] L={dc_l_db:.2f} dBFS, R={dc_r_db:.2f} dBFS")
            self.assertLessEqual(dc_l_db, -60.0, f"grit_mode={gm} L DC={dc_l_db:.2f} dBFS")
            self.assertLessEqual(dc_r_db, -60.0, f"grit_mode={gm} R DC={dc_r_db:.2f} dBFS")

    def test_cavern_reverb_eliminates_nyquist_zero_stuffing_image(self):
        sr = 48000
        t = np.arange(sr * 3) / sr
        x = np.stack([0.35 * np.sin(2 * np.pi * 80 * t), 0.35 * np.sin(2 * np.pi * 80 * t)], axis=1).astype(np.float32)
        y_off, _ = _run_plugin(DUBSTEP_LUA, x, sr=sr, bpm=140.0, params="12=0.0,11=0.0,37=0.8")
        y_on, _ = _run_plugin(DUBSTEP_LUA, x, sr=sr, bpm=140.0, params="12=0.8,11=0.0,37=0.8")
        wet_rms = _rms(y_on[sr:] - y_off[sr:])
        pk_on, rms_on = _band_peak_rms_db(y_on[sr:, 0], sr, 20000.0, 24000.0)
        print(f"[dubstep cavern 20-24kHz] wet_rms={wet_rms:.4f}, peak={pk_on:.2f} dBFS, rms={rms_on:.2f} dBFS (was -45.16 / -78.10 dBFS)")
        self.assertGreater(wet_rms, 0.01, "Cavern reverb must be audible")
        self.assertLess(pk_on, -85.0, f"Cavern 20-24kHz image peak too high: {pk_on:.2f} dBFS")
        self.assertLess(rms_on, -105.0, f"Cavern 20-24kHz image RMS too high: {rms_on:.2f} dBFS")

    def test_block_size_and_sample_rate_invariance(self):
        sr = 48000
        t4 = np.arange(sr * 4) / sr
        x4 = np.stack([0.45 * np.sin(2 * np.pi * 55 * t4), 0.45 * np.sin(2 * np.pi * 55 * t4)], axis=1).astype(np.float32)
        y512, _ = _run_plugin(DUBSTEP_LUA, x4, sr=sr, bpm=140.0, params="11=0.5,12=0.0", blocks="512")
        yprm, _ = _run_plugin(DUBSTEP_LUA, x4, sr=sr, bpm=140.0, params="11=0.5,12=0.0", blocks="13,29,37,61,127,251")
        rms_diff_db = _db(_rms(y512 - yprm))
        self.assertLess(rms_diff_db, -53.0, f"512 vs prime block RMS diff too high: {rms_diff_db:.2f} dBFS")

        cents = []
        for sr_t, blk in ((48000, "512"), (96000, "1024")):
            tt = np.arange(sr_t * 3) / sr_t
            xx = np.stack([0.4 * np.sin(2 * np.pi * 80 * tt), 0.4 * np.sin(2 * np.pi * 80 * tt)], axis=1).astype(np.float32)
            yy, _ = _run_plugin(DUBSTEP_LUA, xx, sr=sr_t, bpm=140.0,
                                params="26=0,0=0.8,5=0.8,11=1.0,24=0.80,12=0,38=0.9", blocks=blk)
            # what can be heard: at 96 kHz the soft ceiling also writes overtones above 24 kHz, which 48 kHz cannot hold
            cents.append(_centroid_hz(yy[sr_t:, 0], sr_t, top=20000.0))
        print(f"[dubstep blk/SR] 512vPrime={rms_diff_db:.2f} dBFS (was -51.68), centroid 48k={cents[0]:.1f}Hz vs 96k={cents[1]:.1f}Hz")
        self.assertLess(abs(cents[1] - cents[0]), 40.0, f"48k vs 96k centroid diverged: {cents[0]:.1f} vs {cents[1]:.1f} Hz")


@unittest.skipUnless(LUAJIT or LUA5, "luajit or lua not installed")
class TestGenreLuaDsp(unittest.TestCase):
    def test_a_style_is_never_louder_than_the_bass_it_works_on(self):
        # drive and echoes brought a bass up by as much as 4 LU: only the wet sound was matched, and not by ear weight
        from hypnomix.core.dsp import lufs
        sr = 48000
        t = np.arange(sr * 10) / sr
        ph = 2 * np.pi * np.cumsum(np.array([55.0, 55.0, 65.4, 49.0])[(t // 1.5).astype(int) % 4]) / sr
        one = np.sin(ph) * (1.0 - 0.7 * ((t % 0.75) / 0.75)) * 0.25
        x = np.stack([one, one], axis=1).astype(np.float32)
        for genre in (0, 8, 9, 15, 16, 17):
            y, _ = _run_plugin(GENRE_LUA, x, sr=sr, bpm=120.0, params=f"0={genre},9=120")
            lu = lufs(y, sr) - lufs(x, sr)
            print(f"[genre level] {genre}: {lu:+.2f} LU")
            with self.subTest(genre=genre):
                self.assertLessEqual(lu, 0.05)
                self.assertGreaterEqual(lu, -3.0)

    def test_shimmer_reverb_click_free(self):
        sr = 48000
        t = np.arange(sr * 4) / sr
        x = np.stack([0.25 * np.sin(2 * np.pi * 440 * t), 0.25 * np.sin(2 * np.pi * 440 * t)], axis=1).astype(np.float32)
        for gidx, name in ((16, "ambient"), (6, "edm"), (17, "shoegaze")):
            with self.subTest(genre=name):
                p = f"0={gidx},1=0,7=0,11=-1,12=-1,13=-1,14=-1,15=-1,16=-1,17=1.0,18=-1,20=-1,21=-1"
                y, _ = _run_plugin(GENRE_LUA, x, sr=sr, bpm=120.0, params=p)
                d2 = np.abs(np.diff(y[sr:, 0].astype(np.float64), n=2))
                max_d2 = float(d2.max())
                med_d2 = float(np.median(d2))
                ratio = max_d2 / (med_d2 + 1e-12)
                _, hf_rms = _band_peak_rms_db(y[sr:, 0], sr, 12000.0, 23500.0)
                print(f"[genre shimmer {name}] max|d2|={max_d2:.6f}, ratio={ratio:.1f}x, HF={hf_rms:.2f} dBFS")
                self.assertLess(max_d2, 0.005, f"{name} shimmer max|d2|={max_d2:.6f}")
                self.assertLess(ratio, 10.0, f"{name} shimmer spike ratio={ratio:.1f}x")
                self.assertLess(hf_rms, -120.0, f"{name} shimmer HF click floor={hf_rms:.2f} dBFS")

    def test_delay_slew_and_startup_block_size_invariance(self):
        sr = 48000
        t = np.arange(sr * 2) / sr
        x = np.stack([0.25 * np.sin(2 * np.pi * 440 * t), 0.25 * np.sin(2 * np.pi * 440 * t)], axis=1).astype(np.float32)
        y512, _ = _run_plugin(GENRE_LUA, x, sr=sr, bpm=124.0, params="0=0,1=1", blocks="512")
        yprm, _ = _run_plugin(GENRE_LUA, x, sr=sr, bpm=124.0, params="0=0,1=1", blocks="13,29,37,61,127,251")
        full_rms_db = _db(_rms(y512 - yprm))
        peak_db = _db(float(np.abs(y512 - yprm).max()))
        self.assertLess(full_rms_db, -80.0, f"Genre 512 vs prime RMS diff={full_rms_db:.2f} dBFS")
        self.assertLess(peak_db, -50.0, f"Genre 512 vs prime peak diff={peak_db:.2f} dBFS")

        # Mid-run BPM change with delay active (free-running clock) must slew smoothly and match across block sizes
        p_bpm = "0=0,1=0,7=0,9=120,9=150@0.5,16=0.8,11=-1,13=-1,17=-1,18=-1,21=-1"
        yd512, _ = _run_plugin(GENRE_LUA, x, sr=sr, bpm=120.0, params=p_bpm, blocks="512", notime=True)
        yd128, _ = _run_plugin(GENRE_LUA, x, sr=sr, bpm=120.0, params=p_bpm, blocks="128", notime=True)
        # 512 and 128 both hit 0.5*48000 = 24000? 24000/128=187.5; use 256 vs 64 (both divide 24000 evenly? 24000/64=375, 24000/32=750, 24000/16=1500)
        yd16, _ = _run_plugin(GENRE_LUA, x, sr=sr, bpm=120.0, params=p_bpm, blocks="16", notime=True)
        yd64, _ = _run_plugin(GENRE_LUA, x, sr=sr, bpm=120.0, params=p_bpm, blocks="64", notime=True)
        dly_diff_db = _db(_rms(yd64 - yd16))
        print(f"[genre blk/delay] 512vPrime rms={full_rms_db:.2f} / pk={peak_db:.2f} dBFS (was -59.60/-20.60), dly64v16={dly_diff_db:.2f} dBFS")
        self.assertLess(dly_diff_db, -75.0, f"Delay slew block-size diff (64 vs 16)={dly_diff_db:.2f} dBFS")
        # Confirm DL.ds is per-sample in source (not -m / (0.06 * sr))
        src = GENRE_LUA.read_text(encoding="utf-8")
        self.assertIn("DL.ds = 1.0 - exp(-1.0 / (0.06 * sr))", src)

    def test_limiter_release_sample_rate_invariance(self):
        vals = []
        for sr_t, blk in ((48000, "512"), (96000, "1024")):
            tt = np.arange(sr_t) / sr_t
            xx = np.stack([0.2 * np.sin(2 * np.pi * 1000 * tt), 0.2 * np.sin(2 * np.pi * 1000 * tt)], axis=1).astype(np.float32)
            xx[int(0.20 * sr_t):int(0.22 * sr_t)] *= 25.0
            yy, _ = _run_plugin(GENRE_LUA, xx, sr=sr_t, bpm=120.0, params="0=16,1=0,2=0,6=0,7=0,22=-1.0", blocks=blk)
            early = _db(_rms(yy[int(0.24 * sr_t):int(0.28 * sr_t), 0]))
            mid = _db(_rms(yy[int(0.28 * sr_t):int(0.34 * sr_t), 0]))
            vals.append((early, mid))
        print(f"[genre limiter SR] 48k={vals[0][0]:.2f}/{vals[0][1]:.2f} vs 96k={vals[1][0]:.2f}/{vals[1][1]:.2f} dBFS")
        self.assertLess(abs(vals[0][0] - vals[1][0]), 0.25, f"Limiter @20-60ms SR mismatch: 48k={vals[0][0]:.2f} vs 96k={vals[1][0]:.2f}")
        self.assertLess(abs(vals[0][1] - vals[1][1]), 0.25, f"Limiter @60-120ms SR mismatch: 48k={vals[0][1]:.2f} vs 96k={vals[1][1]:.2f}")

    def test_drive_oversampling_suppresses_aliasing(self):
        sr = 48000
        t = np.arange(sr * 2) / sr
        x11 = np.stack([0.5 * np.sin(2 * np.pi * 11000 * t), 0.5 * np.sin(2 * np.pi * 11000 * t)], axis=1).astype(np.float32)
        x15 = np.stack([0.5 * np.sin(2 * np.pi * 15000 * t), 0.5 * np.sin(2 * np.pi * 15000 * t)], axis=1).astype(np.float32)
        for gidx, gname in ((0, "tape"), (7, "tube"), (1, "softclip"), (3, "fuzz")):
            with self.subTest(drive=gname):
                p = f"0={gidx},1=0,2=1.0,7=0,11=1.0,12=-1,13=-1,14=-1,15=-1,16=-1,17=-1,18=-1,20=-1,21=-1"
                y11, rt11 = _run_plugin(GENRE_LUA, x11, sr=sr, bpm=120.0, params=p)
                y15, _ = _run_plugin(GENRE_LUA, x15, sr=sr, bpm=120.0, params=p)
                a15_pk, _ = _band_peak_rms_db(y11[sr // 2:, 0], sr, 14800.0, 15200.0)
                a3_pk, _ = _band_peak_rms_db(y15[sr // 2:, 0], sr, 2800.0, 3200.0)
                print(f"[genre drive {gname}] 11k->15k={a15_pk:.2f} dBFS, 15k->3k={a3_pk:.2f} dBFS, rt={rt11:.4f}")
                self.assertLess(a15_pk, -65.0, f"{gname} 11k->15k alias={a15_pk:.2f} dBFS")
                self.assertLess(a3_pk, -55.0, f"{gname} 15k->3k alias={a3_pk:.2f} dBFS")
                if rt11 >= 0.35:                                # CPU time inflates on a busy shared runner: measure once more
                    rt11 = min(rt11, _run_plugin(GENRE_LUA, x11, sr=sr, bpm=120.0, params=p)[1])
                self.assertLess(rt11, 0.35, f"{gname} rt_factor={rt11:.4f}")


@unittest.skipUnless(LUA5, "lua 5.x not installed")
class TestEntrancerLuaDsp(unittest.TestCase):
    @staticmethod
    def _beat_signal(sr, sec=2.0):
        beat_n = sr // 2
        t = np.arange(int(sr * sec)) / sr
        pad = 0.20 * np.sin(2 * np.pi * 330.0 * t)
        kicks = np.zeros_like(t)
        for b in range(int(sec * 2)):
            i0 = b * beat_n
            ln = min(int(0.08 * sr), len(t) - i0)
            lt = np.arange(ln) / sr
            kicks[i0:i0 + ln] = 0.65 * np.exp(-lt * 45.0) * np.sin(2 * np.pi * 65.0 * lt)
        return np.stack([pad + kicks, pad + kicks], axis=1).astype(np.float32)

    def test_tenv_persistence_and_kick_detector_block_invariance(self):
        sr = 48000
        x = self._beat_signal(sr, sec=2.0)
        ep = "13=0.8,34=1,35=1,7=0.4,8=6,16=0"
        y512, _ = _run_plugin(ENTRANCER_LUA, x, sr=sr, bpm=120.0, params=ep, blocks="512", use_lua5=True)
        yprm, _ = _run_plugin(ENTRANCER_LUA, x, sr=sr, bpm=120.0, params=ep, blocks="13,29,37,61,127,251", use_lua5=True)
        rms_diff_db = _db(_rms(y512 - yprm))
        pk_diff_db = _db(float(np.abs(y512 - yprm).max()))
        print(f"[entrancer blk] 512vPrime rms={rms_diff_db:.2f} dBFS, peak={pk_diff_db:.2f} dBFS (was -64.61/-42.26)")
        self.assertLess(rms_diff_db, -85.0, f"Entrancer 512 vs prime RMS diff={rms_diff_db:.2f} dBFS")
        self.assertLess(pk_diff_db, -60.0, f"Entrancer 512 vs prime peak diff={pk_diff_db:.2f} dBFS")

        # Confirm sm_p11 fallback constant matches smooth_pump_blk (0.034)
        src = ENTRANCER_LUA.read_text(encoding="utf-8")
        self.assertNotIn("0.036 * srate", src)
        self.assertIn("sm_p11 = 1.0 - math.exp(-blk / math.max(0.034 * srate, 1.0))", src)

    def test_kick_detector_and_pump_sample_rate_invariance(self):
        envs = []
        for sr_t, blk in ((48000, "512"), (96000, "1024")):
            x = self._beat_signal(sr_t, sec=2.0)
            y, _ = _run_plugin(ENTRANCER_LUA, x, sr=sr_t, bpm=120.0,
                               params="13=0.8,34=1,35=1,16=0", blocks=blk, use_lua5=True)
            # Measure RMS during trough (beat 3 + 50..120ms) and swell (beat 3 + 250..450ms)
            b3 = int(1.5 * sr_t)
            trough = _db(_rms(y[b3 + int(0.05 * sr_t):b3 + int(0.12 * sr_t), 0]))
            swell = _db(_rms(y[b3 + int(0.25 * sr_t):b3 + int(0.45 * sr_t), 0]))
            envs.append((trough, swell))
        print(f"[entrancer auto-beat SR] 48k={envs[0][0]:.2f}/{envs[0][1]:.2f} vs 96k={envs[1][0]:.2f}/{envs[1][1]:.2f} dBFS")
        self.assertLess(abs(envs[0][0] - envs[1][0]), 0.8, f"Auto-beat pump trough 48k={envs[0][0]:.2f} vs 96k={envs[1][0]:.2f}")
        self.assertLess(abs(envs[0][1] - envs[1][1]), 0.8, f"Auto-beat pump swell 48k={envs[0][1]:.2f} vs 96k={envs[1][1]:.2f}")

    def test_half_rate_reverb_aaf_suppresses_15khz_aliasing(self):
        sr = 48000
        t = np.arange(sr * 2) / sr
        x15 = np.stack([0.5 * np.sin(2 * np.pi * 15000.0 * t), 0.5 * np.sin(2 * np.pi * 15000.0 * t)], axis=1).astype(np.float32)
        for rmode, rname in ((0, "Hall"), (1, "Plate"), (2, "Shimmer")):
            with self.subTest(reverb_mode=rname):
                yr, _ = _run_plugin(ENTRANCER_LUA, x15, sr=sr, bpm=120.0,
                                    params=f"5=0.8,6=0.7,16=0,21={rmode}", blocks="512", use_lua5=True)
                pk9, rms9 = _band_peak_rms_db(yr[sr // 2:, 0], sr, 8800.0, 9200.0)
                print(f"[entrancer reverb AAF {rname}] 15k->9k alias pk={pk9:.2f} dBFS, rms={rms9:.2f} dBFS")
                self.assertLess(pk9, -85.0, f"{rname} 15kHz->9kHz alias peak={pk9:.2f} dBFS")
                self.assertLess(rms9, -95.0, f"{rname} 15kHz->9kHz alias RMS={rms9:.2f} dBFS")

        # Verify in-band 2 kHz reverb remains intact
        x2k = np.stack([0.3 * np.sin(2 * np.pi * 2000.0 * t), 0.3 * np.sin(2 * np.pi * 2000.0 * t)], axis=1).astype(np.float32)
        yr2, _ = _run_plugin(ENTRANCER_LUA, x2k, sr=sr, bpm=120.0, params="5=0.8,6=0.7,16=0,21=0", blocks="512", use_lua5=True)
        self.assertGreater(_db(_rms(yr2[sr // 2:, 0])), -20.0, "In-band 2 kHz reverb output should stay strong")


if __name__ == "__main__":
    unittest.main()
