ardour {
	["type"]    = "dsp",
	["name"]    = "HypnoMix Turnaround",
	["category"] = "Effect",
	["license"] = "MIT",
	["author"]  = "HypnoMix",
	["description"] = [[Real-time phrase-end turnaround, glitch, and fill engine for HypnoMix Studio
matching hypnomix_turnaround.jsfx and hypnomix/session/turnaround_fx.py. Captures the track's own audio
into a preallocated C ring buffer (DspShm) and plays seeded phrase-end fills synced to Studio's transport:
repeat, roll, reverse, tape stop, half-time, drop, filter sweep, gate, crush, echo, and rearrange.
Low frequencies under 150 Hz are kept steady when Keep Lows is enabled.]]
}

function dsp_ioconfig ()
	return {
		{ audio_in = 2, audio_out = 2 },
	}
end

function dsp_options ()
	return { time_info = true }
end

function dsp_params ()
	return {
		{ ["type"] = "input", name = "Phrase",              min = 1,    max = 32,     default = 4,     integer = true, unit = "bars" },
		{ ["type"] = "input", name = "Where",               min = 1,    max = 32,     default = 8,     integer = true, unit = "steps" },
		{ ["type"] = "input", name = "Grow (2x / 4x)",      min = 0,    max = 1,      default = 1,     toggled = true },
		{ ["type"] = "input", name = "Chance",              min = 0.0,  max = 1.0,    default = 0.75 },
		{ ["type"] = "input", name = "Level",               min = 1,    max = 3,      default = 2,     enum = true,
		  scalepoints = { ["Gentle"] = 1, ["Medium"] = 2, ["Wild"] = 3 } },
		{ ["type"] = "input", name = "Seed",                min = 0,    max = 100000, default = 1,     integer = true },
		{ ["type"] = "input", name = "Evolve",              min = 0,    max = 64,     default = 1,     integer = true, unit = "phrases" },
		{ ["type"] = "input", name = "Offset",              min = 0,    max = 64,     default = 0,     integer = true, unit = "bars" },
		{ ["type"] = "input", name = "Keep Lows (<150 Hz)", min = 0,    max = 1,      default = 1,     toggled = true },
		{ ["type"] = "input", name = "Wet Mix",             min = 0.0,  max = 1.0,    default = 1.0 },
		{ ["type"] = "input", name = "Fill Now",            min = 0,    max = 1000,   default = 0,     integer = true },
		{ ["type"] = "input", name = "Weight: Repeat",      min = 0,    max = 10,     default = 3,     integer = true },
		{ ["type"] = "input", name = "Weight: Roll",        min = 0,    max = 10,     default = 2,     integer = true },
		{ ["type"] = "input", name = "Weight: Reverse",     min = 0,    max = 10,     default = 2,     integer = true },
		{ ["type"] = "input", name = "Weight: Tape Stop",   min = 0,    max = 10,     default = 1,     integer = true },
		{ ["type"] = "input", name = "Weight: Half-Time",   min = 0,    max = 10,     default = 1,     integer = true },
		{ ["type"] = "input", name = "Weight: Drop",        min = 0,    max = 10,     default = 2,     integer = true },
		{ ["type"] = "input", name = "Weight: Filter Sweep",min = 0,    max = 10,     default = 2,     integer = true },
		{ ["type"] = "input", name = "Weight: Gate",        min = 0,    max = 10,     default = 1,     integer = true },
		{ ["type"] = "input", name = "Weight: Crush",       min = 0,    max = 10,     default = 0,     integer = true },
		{ ["type"] = "input", name = "Weight: Echo",        min = 0,    max = 10,     default = 1,     integer = true },
		{ ["type"] = "input", name = "Weight: Rearrange",   min = 0,    max = 10,     default = 2,     integer = true },
		{ ["type"] = "input", name = "Preset",              min = 0,    max = 7,      default = 0,     enum = true,
		  scalepoints = {
			["Custom"] = 0,
			["Subtle Groove"] = 1,
			["Club Build"] = 2,
			["Dub Throw"] = 3,
			["Glitch Hop"] = 4,
			["Trance Lift"] = 5,
			["Vinyl DJ"] = 6,
			["Wild Break"] = 7,
		  } },
		{ ["type"] = "input", name = "Tempo (BPM)",         min = 40.0, max = 240.0,  default = 120.0, unit = "BPM" },
	}
end

function presets ()
	return {
		{
			name = "Subtle Groove",
			params = {
				["Phrase"] = 8, ["Where"] = 4, ["Grow (2x / 4x)"] = 1, ["Chance"] = 0.55,
				["Level"] = 1, ["Evolve"] = 2, ["Wet Mix"] = 0.75, ["Preset"] = 0,
				["Weight: Repeat"] = 3, ["Weight: Roll"] = 0, ["Weight: Reverse"] = 1,
				["Weight: Tape Stop"] = 0, ["Weight: Half-Time"] = 0, ["Weight: Drop"] = 1,
				["Weight: Filter Sweep"] = 3, ["Weight: Gate"] = 0, ["Weight: Crush"] = 0,
				["Weight: Echo"] = 2, ["Weight: Rearrange"] = 0,
			},
		},
		{
			name = "Club Build",
			params = {
				["Phrase"] = 4, ["Where"] = 8, ["Grow (2x / 4x)"] = 1, ["Chance"] = 0.80,
				["Level"] = 2, ["Evolve"] = 1, ["Wet Mix"] = 1.0, ["Preset"] = 0,
				["Weight: Repeat"] = 3, ["Weight: Roll"] = 4, ["Weight: Reverse"] = 1,
				["Weight: Tape Stop"] = 0, ["Weight: Half-Time"] = 0, ["Weight: Drop"] = 2,
				["Weight: Filter Sweep"] = 3, ["Weight: Gate"] = 0, ["Weight: Crush"] = 0,
				["Weight: Echo"] = 2, ["Weight: Rearrange"] = 0,
			},
		},
		{
			name = "Dub Throw",
			params = {
				["Phrase"] = 8, ["Where"] = 8, ["Grow (2x / 4x)"] = 0, ["Chance"] = 0.70,
				["Level"] = 1, ["Evolve"] = 1, ["Wet Mix"] = 0.90, ["Preset"] = 0,
				["Weight: Repeat"] = 0, ["Weight: Roll"] = 0, ["Weight: Reverse"] = 0,
				["Weight: Tape Stop"] = 0, ["Weight: Half-Time"] = 0, ["Weight: Drop"] = 1,
				["Weight: Filter Sweep"] = 2, ["Weight: Gate"] = 0, ["Weight: Crush"] = 0,
				["Weight: Echo"] = 5, ["Weight: Rearrange"] = 0,
			},
		},
		{
			name = "Glitch Hop",
			params = {
				["Phrase"] = 4, ["Where"] = 8, ["Grow (2x / 4x)"] = 1, ["Chance"] = 0.85,
				["Level"] = 2, ["Evolve"] = 1, ["Wet Mix"] = 1.0, ["Preset"] = 0,
				["Weight: Repeat"] = 3, ["Weight: Roll"] = 0, ["Weight: Reverse"] = 3,
				["Weight: Tape Stop"] = 0, ["Weight: Half-Time"] = 0, ["Weight: Drop"] = 0,
				["Weight: Filter Sweep"] = 0, ["Weight: Gate"] = 3, ["Weight: Crush"] = 2,
				["Weight: Echo"] = 0, ["Weight: Rearrange"] = 3,
			},
		},
		{
			name = "Trance Lift",
			params = {
				["Phrase"] = 8, ["Where"] = 16, ["Grow (2x / 4x)"] = 1, ["Chance"] = 0.80,
				["Level"] = 2, ["Evolve"] = 2, ["Wet Mix"] = 0.95, ["Preset"] = 0,
				["Weight: Repeat"] = 0, ["Weight: Roll"] = 3, ["Weight: Reverse"] = 0,
				["Weight: Tape Stop"] = 0, ["Weight: Half-Time"] = 0, ["Weight: Drop"] = 0,
				["Weight: Filter Sweep"] = 4, ["Weight: Gate"] = 3, ["Weight: Crush"] = 0,
				["Weight: Echo"] = 3, ["Weight: Rearrange"] = 0,
			},
		},
		{
			name = "Vinyl DJ",
			params = {
				["Phrase"] = 4, ["Where"] = 8, ["Grow (2x / 4x)"] = 1, ["Chance"] = 0.75,
				["Level"] = 2, ["Evolve"] = 1, ["Wet Mix"] = 1.0, ["Preset"] = 0,
				["Weight: Repeat"] = 0, ["Weight: Roll"] = 0, ["Weight: Reverse"] = 1,
				["Weight: Tape Stop"] = 4, ["Weight: Half-Time"] = 3, ["Weight: Drop"] = 2,
				["Weight: Filter Sweep"] = 2, ["Weight: Gate"] = 0, ["Weight: Crush"] = 0,
				["Weight: Echo"] = 0, ["Weight: Rearrange"] = 0,
			},
		},
		{
			name = "Wild Break",
			params = {
				["Phrase"] = 4, ["Where"] = 16, ["Grow (2x / 4x)"] = 1, ["Chance"] = 0.95,
				["Level"] = 3, ["Evolve"] = 1, ["Wet Mix"] = 1.0, ["Preset"] = 0,
				["Weight: Repeat"] = 3, ["Weight: Roll"] = 3, ["Weight: Reverse"] = 2,
				["Weight: Tape Stop"] = 2, ["Weight: Half-Time"] = 2, ["Weight: Drop"] = 2,
				["Weight: Filter Sweep"] = 2, ["Weight: Gate"] = 2, ["Weight: Crush"] = 2,
				["Weight: Echo"] = 2, ["Weight: Rearrange"] = 3,
			},
		},
	}
end

local PI = math.pi
local TWO_PI = 2.0 * math.pi
local DENORM = 1e-30
local NUM_FX = 11
local SVF_CTRL_STRIDE = 16

-- Capture ring sizing: at 40 BPM, 1 bar = 6.0 s; worst-case fill delay (reverse/rearrange) is 1.5 bars = 9.0 s.
-- Allocate 12.0 s stereo main ring (2 full bars at 40 BPM) and 1.5 s stereo echo ring (3/16 = 1.125 s at 40 BPM).
local BUF_SECONDS = 12.0
local EBUF_SECONDS = 1.5

local srate = 48000.0
local buf_n = math.ceil(48000.0 * BUF_SECONDS) + 16
local ebuf_n = math.ceil(48000.0 * EBUF_SECONDS) + 16

-- C-allocated stereo ring buffers via ARDOUR.DSP.DspShm (zero Lua RT heap)
local cmem = nil
local buf_l, buf_r = nil, nil
local ebuf_l, ebuf_r = nil, nil
local widx = 1
local eidx = 1

-- Preallocated scratch arrays (never allocated inside dsp_run)
local wts = { 3, 2, 2, 1, 1, 2, 2, 1, 0, 1, 2 }
local seg_sa = { 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0 }
local seg_sl = { 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0 }
local seg_fx = { 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0 }
local seg_sp = { 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0 }
local nseg = 0

-- Transport and trigger state
local prev_beat_int = -1
local prev_sample_end = -1
local run_beat = 0.0
local fill_inited = false
local lastfill = 0
local armed = false
local mstart = -1
local mlen = 0
local inwin_prev = false

-- 150 Hz 2-pole Butterworth low-pass coefficients and state
local lp_b0, lp_b1, lp_a1, lp_a2 = 0.0, 0.0, 0.0, 0.0
local lx1, lx2, ly1, ly2 = 0.0, 0.0, 0.0, 0.0
local rx1, rx2, ry1, ry2 = 0.0, 0.0, 0.0, 0.0

-- SVF filter sweep state (2-pole TPT SVF, Q = 0.9)
local fl1, fl2, fr1, fr2 = 0.0, 0.0, 0.0, 0.0
local svf_a1, svf_a2, svf_a3 = 0.0, 0.0, 0.0
local svf_k = 1.0 / 0.9
local svf_cnt = 0

-- Crush sample-and-hold state
local hl, hr, hcount = 0.0, 0.0, 0

-- Echo 4 kHz low-pass state
local echo_lpa = 0.4
local elp_l, elp_r = 0.0, 0.0

local function flush_denorm (v)
	if v < DENORM and v > -DENORM then return 0.0 end
	return v
end

local function clamp (v, lo, hi)
	if v < lo then return lo end
	if v > hi then return hi end
	return v
end

local function fmod (a, b)
	return a - math.floor(a / b) * b
end

local function pm_next (state)
	local s = state * 16807.0
	return s - math.floor(s / 2147483647.0) * 2147483647.0
end

-- Read from 1-based C float ring buffer at 0-based floating index `pos0`
local function read_buf (buf, size, pos0)
	local p = pos0 - math.floor(pos0 / size) * size
	if p < 0.0 then
		p = p + size
	elseif p >= size then
		p = p - size
	end
	local i0 = math.floor(p)
	if i0 < 0 then
		i0 = 0
	elseif i0 >= size then
		i0 = size - 1
	end
	local frac = p - i0
	local i1 = i0 + 1
	if i1 >= size then i1 = 0 end
	return buf[i0 + 1] * (1.0 - frac) + buf[i1 + 1] * frac
end

function dsp_init (rate)
	srate = (rate and rate > 0) and rate or 48000.0
	buf_n = math.ceil(srate * BUF_SECONDS) + 16
	ebuf_n = math.ceil(srate * EBUF_SECONDS) + 16

	local w0 = TWO_PI * 150.0 / srate
	local cs = math.cos(w0)
	local al = math.sin(w0) / (2.0 * 0.70710678)
	local a0 = 1.0 + al
	lp_b0 = (1.0 - cs) * 0.5 / a0
	lp_b1 = (1.0 - cs) / a0
	lp_a1 = -2.0 * cs / a0
	lp_a2 = (1.0 - al) / a0

	echo_lpa = 1.0 - math.exp(-TWO_PI * 4000.0 / srate)

	lx1, lx2, ly1, ly2 = 0.0, 0.0, 0.0, 0.0
	rx1, rx2, ry1, ry2 = 0.0, 0.0, 0.0, 0.0
	fl1, fl2, fr1, fr2 = 0.0, 0.0, 0.0, 0.0
	svf_a1, svf_a2, svf_a3 = 0.0, 0.0, 0.0
	svf_cnt = 0
	hl, hr, hcount = 0.0, 0.0, 0
	elp_l, elp_r = 0.0, 0.0

	prev_beat_int = -1
	prev_sample_end = -1
	run_beat = 0.0
	fill_inited = false
	lastfill = 0
	armed = false
	mstart = -1
	mlen = 0
	inwin_prev = false
	nseg = 0

	cmem = ARDOUR.DSP.DspShm(2 * buf_n + 2 * ebuf_n)
	cmem:clear()
	buf_l  = cmem:to_float(0):array()
	buf_r  = cmem:to_float(buf_n):array()
	ebuf_l = cmem:to_float(2 * buf_n):array()
	ebuf_r = cmem:to_float(2 * buf_n + ebuf_n):array()
	widx = 1
	eidx = 1
end

function dsp_run (ins, outs, n_samples)
	if n_samples <= 0 then return end

	local floor, tan, min, max = math.floor, math.tan, math.min, math.max
	local ctrl = CtrlPorts:array()

	local p_phrase   = max(1, floor((ctrl[1] or 4) + 0.5))
	local p_where    = max(1, floor((ctrl[2] or 8) + 0.5))
	local p_grow     = (ctrl[3] or 1) >= 0.5
	local p_chance   = clamp(ctrl[4] or 0.75, 0.0, 1.0)
	local p_level    = clamp(floor((ctrl[5] or 2) + 0.5), 1, 3)
	local p_seed     = max(0, floor((ctrl[6] or 1) + 0.5))
	local p_evolve   = max(0, floor((ctrl[7] or 1) + 0.5))
	local p_offset   = max(0, floor((ctrl[8] or 0) + 0.5))
	local p_keeplows = (ctrl[9] or 1) >= 0.5
	local p_wet      = clamp(ctrl[10] or 1.0, 0.0, 1.0)
	local p_fillnow  = max(0, floor((ctrl[11] or 0) + 0.5))

	local w1  = max(0, floor((ctrl[12] or 3) + 0.5))
	local w2  = max(0, floor((ctrl[13] or 2) + 0.5))
	local w3  = max(0, floor((ctrl[14] or 2) + 0.5))
	local w4  = max(0, floor((ctrl[15] or 1) + 0.5))
	local w5  = max(0, floor((ctrl[16] or 1) + 0.5))
	local w6  = max(0, floor((ctrl[17] or 2) + 0.5))
	local w7  = max(0, floor((ctrl[18] or 2) + 0.5))
	local w8  = max(0, floor((ctrl[19] or 1) + 0.5))
	local w9  = max(0, floor((ctrl[20] or 0) + 0.5))
	local w10 = max(0, floor((ctrl[21] or 1) + 0.5))
	local w11 = max(0, floor((ctrl[22] or 2) + 0.5))

	local p_preset = floor((ctrl[23] or 0) + 0.5)
	if p_preset == 1 then
		-- Subtle Groove
		p_phrase = 8; p_where = 4; p_grow = true; p_chance = 0.55; p_level = 1; p_evolve = 2; p_wet = 0.75
		w1 = 3; w2 = 0; w3 = 1; w4 = 0; w5 = 0; w6 = 1; w7 = 3; w8 = 0; w9 = 0; w10 = 2; w11 = 0
	elseif p_preset == 2 then
		-- Club Build
		p_phrase = 4; p_where = 8; p_grow = true; p_chance = 0.80; p_level = 2; p_evolve = 1; p_wet = 1.0
		w1 = 3; w2 = 4; w3 = 1; w4 = 0; w5 = 0; w6 = 2; w7 = 3; w8 = 0; w9 = 0; w10 = 2; w11 = 0
	elseif p_preset == 3 then
		-- Dub Throw
		p_phrase = 8; p_where = 8; p_grow = false; p_chance = 0.70; p_level = 1; p_evolve = 1; p_wet = 0.90
		w1 = 0; w2 = 0; w3 = 0; w4 = 0; w5 = 0; w6 = 1; w7 = 2; w8 = 0; w9 = 0; w10 = 5; w11 = 0
	elseif p_preset == 4 then
		-- Glitch Hop
		p_phrase = 4; p_where = 8; p_grow = true; p_chance = 0.85; p_level = 2; p_evolve = 1; p_wet = 1.0
		w1 = 3; w2 = 0; w3 = 3; w4 = 0; w5 = 0; w6 = 0; w7 = 0; w8 = 3; w9 = 2; w10 = 0; w11 = 3
	elseif p_preset == 5 then
		-- Trance Lift
		p_phrase = 8; p_where = 16; p_grow = true; p_chance = 0.80; p_level = 2; p_evolve = 2; p_wet = 0.95
		w1 = 0; w2 = 3; w3 = 0; w4 = 0; w5 = 0; w6 = 0; w7 = 4; w8 = 3; w9 = 0; w10 = 3; w11 = 0
	elseif p_preset == 6 then
		-- Vinyl DJ
		p_phrase = 4; p_where = 8; p_grow = true; p_chance = 0.75; p_level = 2; p_evolve = 1; p_wet = 1.0
		w1 = 0; w2 = 0; w3 = 1; w4 = 4; w5 = 3; w6 = 2; w7 = 2; w8 = 0; w9 = 0; w10 = 0; w11 = 0
	elseif p_preset == 7 then
		-- Wild Break
		p_phrase = 4; p_where = 16; p_grow = true; p_chance = 0.95; p_level = 3; p_evolve = 1; p_wet = 1.0
		w1 = 3; w2 = 3; w3 = 2; w4 = 2; w5 = 2; w6 = 2; w7 = 2; w8 = 2; w9 = 2; w10 = 2; w11 = 3
	end

	wts[1] = w1; wts[2] = w2; wts[3] = w3; wts[4] = w4; wts[5] = w5; wts[6] = w6
	wts[7] = w7; wts[8] = w8; wts[9] = w9; wts[10] = w10; wts[11] = w11

	local bpm = clamp(ctrl[24] or 120.0, 40.0, 240.0)
	local running = false
	local cur_beat = 0.0
	local beat_inc = 0.0

	if type(time) == "table" then
		if time.tempo ~= nil and time.tempo >= 40.0 and time.tempo <= 240.0 then
			bpm = time.tempo
		elseif time.beat ~= nil and time.beat_end ~= nil then
			local dbeat = time.beat_end - time.beat
			if dbeat > 0.0 then
				local host_bpm = (dbeat / n_samples) * srate * 60.0
				if host_bpm >= 40.0 and host_bpm <= 240.0 then
					bpm = host_bpm
				end
			end
		end
		local has_samples = (time.sample ~= nil and time.sample_end ~= nil)
		local rolling = (has_samples and time.sample_end > time.sample)
			or (time.beat ~= nil and time.beat_end ~= nil and time.beat_end > time.beat)
		if rolling and time.beat ~= nil then
			running = true
			beat_inc = bpm / (srate * 60.0)
			if has_samples and prev_sample_end >= 0 and time.sample == prev_sample_end and math.abs(run_beat - time.beat) < 0.002 then
				cur_beat = run_beat
			else
				cur_beat = time.beat
			end
			if has_samples then
				prev_sample_end = time.sample_end
			else
				prev_sample_end = -1
			end
		else
			prev_sample_end = -1
		end
	else
		prev_sample_end = -1
	end

	local spb = srate * 60.0 / bpm
	local stp = spb * 0.25
	local bar = stp * 16.0
	local fade_s = 0.003 * srate
	local rfade = 0.002 * srate
	local edl = clamp(3.0 * stp, 1.0, ebuf_n - 2)
	local cyc = p_phrase * 16
	local off_steps = p_offset * 16

	if not fill_inited then
		lastfill = p_fillnow
		fill_inited = true
	elseif p_fillnow ~= lastfill then
		lastfill = p_fillnow
		armed = true
	end

	local in_l  = ins[1]:array()
	local in_r  = ins[2]:array()
	local out_l = outs[1]:array()
	local out_r = outs[2]:array()

	-- Localize hot state for tight inner loop
	local _buf_l, _buf_r = buf_l, buf_r
	local _ebuf_l, _ebuf_r = ebuf_l, ebuf_r
	local _buf_n, _ebuf_n = buf_n, ebuf_n
	local _widx, _eidx = widx, eidx

	local _lx1, _lx2, _ly1, _ly2 = lx1, lx2, ly1, ly2
	local _rx1, _rx2, _ry1, _ry2 = rx1, rx2, ry1, ry2
	local _lp_b0, _lp_b1, _lp_a1, _lp_a2 = lp_b0, lp_b1, lp_a1, lp_a2

	local _fl1, _fl2, _fr1, _fr2 = fl1, fl2, fr1, fr2
	local _svf_a1, _svf_a2, _svf_a3 = svf_a1, svf_a2, svf_a3
	local _svf_k = svf_k
	local _svf_cnt = svf_cnt

	local _hl, _hr, _hcount = hl, hr, hcount
	local _elp_l, _elp_r = elp_l, elp_r
	local _echo_lpa = echo_lpa

	local _prev_beat_int = prev_beat_int
	local _armed = armed
	local _mstart = mstart
	local _mlen = mlen
	local _inwin_prev = inwin_prev
	local _nseg = nseg

	for s = 1, n_samples do
		local beat_int = floor(cur_beat)
		local wrapped = (beat_int ~= _prev_beat_int) and (_prev_beat_int >= 0)
		_prev_beat_int = beat_int
		local posst = cur_beat * 4.0

		-- Keep Lows: 150 Hz 2-pole Butterworth LP; effects act on hi = x - lo
		local dry_l = in_l[s]
		local dry_r = in_r[s]
		local lol = _lp_b0 * dry_l + _lp_b1 * _lx1 + _lp_b0 * _lx2 - _lp_a1 * _ly1 - _lp_a2 * _ly2
		_lx2 = _lx1; _lx1 = dry_l; _ly2 = _ly1; _ly1 = lol
		local lor = _lp_b0 * dry_r + _lp_b1 * _rx1 + _lp_b0 * _rx2 - _lp_a1 * _ry1 - _lp_a2 * _ry2
		_rx2 = _rx1; _rx1 = dry_r; _ry2 = _ry1; _ry1 = lor
		if not p_keeplows then
			lol = 0.0
			lor = 0.0
		end
		local hil = dry_l - lol
		local hir = dry_r - lor

		_buf_l[_widx] = hil
		_buf_r[_widx] = hir

		-- Phrase window or manual "Fill Now" window
		local rel = posst - off_steps
		local cidx = floor(rel / cyc)
		local pin = rel - cidx * cyc
		local k1 = cidx + 1
		local wwin = p_where
		local lvl = p_level
		if p_grow and fmod(k1, 4) == 0 then
			wwin = wwin * 4
			lvl = lvl + 2
		elseif p_grow and fmod(k1, 2) == 0 then
			wwin = wwin * 2
			lvl = lvl + 1
		end
		if wwin > 32 then wwin = 32 end
		if wwin > cyc then wwin = cyc end
		if lvl > 3 then lvl = 3 end

		local tst = pin - (cyc - wwin)
		local inwin = running and (rel >= 0.0) and (tst >= 0.0)
		local fidx = cidx
		local force = false

		if _armed and wrapped and running then
			_armed = false
			_mstart = floor(posst + 0.5)
			_mlen = p_where
		end
		if (_mstart >= 0) and running and (posst >= _mstart) and (posst < _mstart + _mlen) then
			inwin = true
			tst = posst - _mstart
			wwin = _mlen
			lvl = p_level
			fidx = 100000 + p_fillnow
			force = true
		elseif (_mstart >= 0) and ((not running) or (posst >= _mstart + _mlen)) then
			_mstart = -1
			_inwin_prev = false
		end

		-- Generate seeded fill pattern on window entry (Park-Miller, matching turnaround_fx.pattern)
		if inwin and not _inwin_prev then
			local ep = (p_evolve >= 1) and floor(fidx / p_evolve) or 0
			local st = 1.0 + fmod(p_seed * 7919.0 + ep * 104729.0, 2147483646.0)
			if st < 1.0 then st = st + 2147483646.0 end
			st = pm_next(st)
			st = pm_next(st)
			st = pm_next(st)
			st = pm_next(st)
			local r = st / 2147483647.0
			local act = (r < p_chance) or force
			local n = 0
			if act then
				st = pm_next(st)
				r = st / 2147483647.0
				local k = 1 + floor(r * lvl)
				local pos = wwin
				local prev_fx = 0
				for j = 0, k - 1 do
					if pos > 0 then
						st = pm_next(st)
						r = st / 2147483647.0
						local sgl = 8
						if r < 0.125 then
							sgl = 1
						elseif r < 0.5 then
							sgl = 2
						elseif r < 0.875 then
							sgl = 4
						end
						if (j == 0) and (wwin >= 8) and (sgl < 2) then
							sgl = 2
						end
						if sgl > pos then sgl = pos end

						local tot = 0
						for ei = 1, NUM_FX do
							if ei ~= prev_fx then tot = tot + wts[ei] end
						end
						local ex = prev_fx
						if tot <= 0 then
							tot = 0
							for ei = 1, NUM_FX do
								tot = tot + wts[ei]
							end
							ex = -1
						end

						st = pm_next(st)
						r = st / 2147483647.0
						local pick = 0
						local acc = 0.0
						local tgt = r * tot
						for ei = 1, NUM_FX do
							local we = (ei == ex) and 0 or wts[ei]
							if (pick == 0) and (we > 0) then
								acc = acc + we
								if tgt < acc then pick = ei end
							end
						end
						if pick == 0 then
							for ei = 1, NUM_FX do
								if (wts[ei] > 0) and (ei ~= ex) then pick = ei end
							end
						end

						st = pm_next(st)
						local p = st / 2147483647.0
						if pick > 0 and n < 16 then
							n = n + 1
							seg_sa[n] = pos - sgl
							seg_sl[n] = sgl
							seg_fx[n] = pick
							seg_sp[n] = p
						end
						prev_fx = pick
						pos = pos - sgl

						st = pm_next(st)
						r = st / 2147483647.0
						if r < (0.5 - 0.15 * lvl) then
							st = pm_next(st)
							r = st / 2147483647.0
							local gp = (r < 0.5) and 2 or 4
							pos = pos - gp
							if pos < 0 then pos = 0 end
						end
					end
				end
			end
			_nseg = n
		end
		_inwin_prev = inwin

		-- Active segment lookup
		local fx, sst, sln, sp = 0, 0.0, 0.0, 0.0
		if inwin then
			for si = 1, _nseg do
				local sa = seg_sa[si]
				local sl_step = seg_sl[si]
				if (tst >= sa) and (tst < sa + sl_step) then
					fx = seg_fx[si]
					sst = sa
					sln = sl_step
					sp = seg_sp[si]
				end
			end
		end

		local wl = hil
		local wr = hir
		local env = 0.0
		local ein_l = 0.0
		local ein_r = 0.0

		if fx > 0 then
			local seg_len = sln * stp
			local seg_t = (tst - sst) * stp
			local e1 = seg_t / fade_s
			local e2 = (seg_len - seg_t) / fade_s
			env = e1 < e2 and e1 or e2
			if env < 0.0 then env = 0.0 elseif env > 1.0 then env = 1.0 end

			if fx == 1 or fx == 2 then
				-- 1: repeat, 2: roll
				local sl = 2.0 * stp
				if fx == 1 then
					if sp < 0.3333333 then
						sl = 2.0 * stp
					elseif sp < 0.6666667 then
						sl = stp
					else
						sl = stp * 0.5
					end
				else
					if seg_t >= 0.75 * seg_len then
						sl = stp * 0.5
					elseif seg_t >= 0.5 * seg_len then
						sl = stp
					end
				end
				local q = fmod(seg_t, sl)
				local dl = seg_t - q
				local nrep = floor(seg_t / sl)
				local gain = (fx == 1) and (0.92 ^ nrep) or (0.8 + 0.2 * seg_t / max(1.0, seg_len))
				local jenv
				if nrep < 1 then
					jenv = clamp((sl - q) / rfade, 0.0, 1.0)
				else
					local je1 = q / rfade
					local je2 = (sl - q) / rfade
					jenv = clamp(je1 < je2 and je1 or je2, 0.0, 1.0)
				end
				local ri = (_widx - 1) - (dl > 0.0 and dl or 0.0)
				local g = gain * jenv
				wl = read_buf(_buf_l, _buf_n, ri) * g
				wr = read_buf(_buf_r, _buf_n, ri) * g
			elseif fx == 3 then
				-- 3: reverse
				local dl = bar - seg_len + 2.0 * seg_t
				local ri = (_widx - 1) - (dl > 0.0 and dl or 0.0)
				wl = read_buf(_buf_l, _buf_n, ri)
				wr = read_buf(_buf_r, _buf_n, ri)
			elseif fx == 4 then
				-- 4: tape stop
				local nx = seg_t / max(1.0, seg_len)
				local rem = 1.0 - nx
				if rem < 0.0 then rem = 0.0 end
				local dl = seg_t - seg_len * (1.0 - (rem ^ 2.5)) / 2.5
				local ri = (_widx - 1) - (dl > 0.0 and dl or 0.0)
				wl = read_buf(_buf_l, _buf_n, ri)
				wr = read_buf(_buf_r, _buf_n, ri)
			elseif fx == 5 then
				-- 5: half-time
				local dl = 0.5 * seg_t
				local ri = (_widx - 1) - (dl > 0.0 and dl or 0.0)
				wl = read_buf(_buf_l, _buf_n, ri)
				wr = read_buf(_buf_r, _buf_n, ri)
			elseif fx == 6 then
				-- 6: drop
				local dg = 0.0
				if sp < 0.5 then
					dg = clamp(1.0 - (seg_t - 0.5 * seg_len) / fade_s, 0.0, 1.0)
				end
				wl = hil * dg
				wr = hir * dg
			elseif fx == 7 then
				-- 7: filter sweep (2-pole TPT SVF, Q = 0.9; coefficients updated every 16 samples)
				if _svf_cnt <= 0 then
					local nx = seg_t / max(1.0, seg_len)
					local fc = (sp < 0.5) and (18000.0 * ((400.0 / 18000.0) ^ nx)) or (30.0 * ((1500.0 / 30.0) ^ nx))
					if fc > srate * 0.45 then fc = srate * 0.45 end
					local svf_g = tan(PI * fc / srate)
					_svf_a1 = 1.0 / (1.0 + svf_g * (svf_g + _svf_k))
					_svf_a2 = svf_g * _svf_a1
					_svf_a3 = svf_g * _svf_a2
					_svf_cnt = SVF_CTRL_STRIDE
				end
				_svf_cnt = _svf_cnt - 1

				local v3l = hil - _fl2
				local v1l = _svf_a1 * _fl1 + _svf_a2 * v3l
				local v2l = _fl2 + _svf_a2 * _fl1 + _svf_a3 * v3l
				_fl1 = 2.0 * v1l - _fl1
				_fl2 = 2.0 * v2l - _fl2

				local v3r = hir - _fr2
				local v1r = _svf_a1 * _fr1 + _svf_a2 * v3r
				local v2r = _fr2 + _svf_a2 * _fr1 + _svf_a3 * v3r
				_fr1 = 2.0 * v1r - _fr1
				_fr2 = 2.0 * v2r - _fr2

				if sp < 0.5 then
					wl = v2l
					wr = v2r
				else
					wl = hil - _svf_k * v1l - v2l
					wr = hir - _svf_k * v1r - v2r
				end
			elseif fx == 8 then
				-- 8: gate
				local gs = (sp < 0.5) and stp or (stp * 0.5)
				local gq = fmod(seg_t, gs)
				local half_gs = gs * 0.5
				local ge = 0.0
				if gq < half_gs then
					local ge1 = gq / rfade
					local ge2 = (half_gs - gq) / rfade
					ge = clamp(ge1 < ge2 and ge1 or ge2, 0.0, 1.0)
				end
				wl = hil * ge
				wr = hir * ge
			elseif fx == 9 then
				-- 9: crush
				local hn = (sp < 0.5) and 8 or 16
				if _hcount <= 0 then
					_hl = floor(hil * 128.0) / 128.0
					_hr = floor(hir * 128.0) / 128.0
					_hcount = hn
				end
				_hcount = _hcount - 1
				wl = 0.5 * hil + 0.5 * _hl
				wr = 0.5 * hir + 0.5 * _hr
			elseif fx == 10 then
				-- 10: echo (3/16 delay, feedback 0.45, LP 4 kHz, rings on past window)
				ein_l = hil * env
				ein_r = hir * env
			elseif fx == 11 then
				-- 11: rearrange
				local roff = (sp < 0.3333333) and -4.0 or ((sp < 0.6666667) and -8.0 or 4.0)
				local dl = bar - roff * stp
				local ri = (_widx - 1) - (dl > 0.0 and dl or 0.0)
				wl = read_buf(_buf_l, _buf_n, ri)
				wr = read_buf(_buf_r, _buf_n, ri)
			end
		end

		if fx ~= 7 then
			_fl1, _fl2, _fr1, _fr2 = 0.0, 0.0, 0.0, 0.0
			_svf_cnt = 0
		end

		-- Echo delay line always runs so tails ring smoothly past the phrase end
		local er_pos = (_eidx - 1) - edl
		local el = read_buf(_ebuf_l, _ebuf_n, er_pos)
		local er = read_buf(_ebuf_r, _ebuf_n, er_pos)
		_elp_l = _elp_l + (el - _elp_l) * _echo_lpa
		_elp_r = _elp_r + (er - _elp_r) * _echo_lpa
		_ebuf_l[_eidx] = ein_l + 0.45 * _elp_l
		_ebuf_r[_eidx] = ein_r + 0.45 * _elp_r

		_eidx = _eidx + 1
		if _eidx > _ebuf_n then _eidx = 1 end
		_widx = _widx + 1
		if _widx > _buf_n then _widx = 1 end

		local amt = env * p_wet
		out_l[s] = lol + hil * (1.0 - amt) + wl * amt + _elp_l * p_wet
		out_r[s] = lor + hir * (1.0 - amt) + wr * amt + _elp_r * p_wet

		if running then
			cur_beat = cur_beat + beat_inc
		end
	end

	-- Denormal flush once per audio block on recursive filter states
	lx1 = flush_denorm(_lx1); lx2 = flush_denorm(_lx2)
	ly1 = flush_denorm(_ly1); ly2 = flush_denorm(_ly2)
	rx1 = flush_denorm(_rx1); rx2 = flush_denorm(_rx2)
	ry1 = flush_denorm(_ry1); ry2 = flush_denorm(_ry2)
	fl1 = flush_denorm(_fl1); fl2 = flush_denorm(_fl2)
	fr1 = flush_denorm(_fr1); fr2 = flush_denorm(_fr2)
	elp_l = flush_denorm(_elp_l); elp_r = flush_denorm(_elp_r)

	svf_a1, svf_a2, svf_a3 = _svf_a1, _svf_a2, _svf_a3
	svf_cnt = _svf_cnt
	hl, hr, hcount = _hl, _hr, _hcount
	widx, eidx = _widx, _eidx

	prev_beat_int = _prev_beat_int
	run_beat = cur_beat
	armed = _armed
	mstart = _mstart
	mlen = _mlen
	inwin_prev = _inwin_prev
	nseg = _nseg
end
