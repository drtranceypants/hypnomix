ardour {
	["type"]        = "dsp",
	["name"]        = "HypnoMix Dubstep",
	["category"]    = "Effect",
	["license"]     = "MIT",
	["author"]      = "HypnoMix",
	["description"] = [[Dedicated live Dubstep FX & sound-design rack for HypnoMix Studio:
LR4 mono-sub split crossover (80-200 Hz) with clean sub weight & 2nd-harmonic laptop exciter,
pre-filter asymmetric grit/wavefold/hard-clip/bitcrush saturation,
tempo-synced 24 dB/oct ZDF-SVF wobble filter (1/1 to 1/16T + built-in rhythmic auto-pump: 1/1 downbeats, upbeat surge, max division on last upbeat),
dual-formant talking vowel growl ('Oo -> Ah -> Yai -> Ee'),
metallic resonant comb filter + 4-stage allpass phase disperser,
3-band OTT upward/downward multiband squash with mud-scoop & air polish,
half-time 1/2-bar sidechain pump with drum transient keep,
rhythmic dubstep stutter chop, bandpassed stereo dub-throw delay,
high-passed pre-drop cavern reverb, M/S hyper-width above sub, and studio soft-ceiling.]]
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
		-- 1..12: Primary Dubstep Performance Knobs
		{ ["type"] = "input", name = "Wobble Depth",       min = 0.0,   max = 1.0,   default = 0.78 },
		{ ["type"] = "input", name = "Wobble Rate",        min = 0,     max = 7,     default = 4,     enum = true,
		  scalepoints = { ["1/1"] = 0, ["1/2"] = 1, ["1/4"] = 2, ["1/4T"] = 3, ["1/8"] = 4, ["1/8T"] = 5, ["1/16"] = 6, ["1/16T"] = 7 } },
		{ ["type"] = "input", name = "Wobble Resonance",   min = 0.0,   max = 1.0,   default = 0.72 },
		{ ["type"] = "input", name = "Formant Growl",      min = 0.0,   max = 1.0,   default = 0.68 },
		{ ["type"] = "input", name = "Vowel Morph",        min = 0.0,   max = 1.0,   default = 0.52 },
		{ ["type"] = "input", name = "Pre-Grit / Crunch",  min = 0.0,   max = 1.0,   default = 0.62 },
		{ ["type"] = "input", name = "Metallic Comb",      min = 0.0,   max = 1.0,   default = 0.08 },
		{ ["type"] = "input", name = "Phase Disperser",    min = 0.0,   max = 1.0,   default = 0.42 },
		{ ["type"] = "input", name = "OTT Squash",         min = 0.0,   max = 1.0,   default = 0.66 },
		{ ["type"] = "input", name = "Half-Time Pump",     min = 0.0,   max = 1.0,   default = 0.64 },
		{ ["type"] = "input", name = "Dubstep Chop",       min = 0.0,   max = 1.0,   default = 0.00 },
		{ ["type"] = "input", name = "Dub Throw Delay",    min = 0.0,   max = 1.0,   default = 0.16 },
		-- 13..16: Space, Width, Sub & Master
		{ ["type"] = "input", name = "Cavern Reverb",      min = 0.0,   max = 1.0,   default = 0.08 },
		{ ["type"] = "input", name = "Hyper Width",        min = 0.0,   max = 1.0,   default = 0.42 },
		{ ["type"] = "input", name = "Sub Weight",         min = 0.0,   max = 1.0,   default = 0.72 },
		{ ["type"] = "input", name = "Dry/Wet Mix",        min = 0.0,   max = 1.0,   default = 0.90 },
		-- 17..28: Character, Sync, Target & Rhythmic Auto Pump
		{ ["type"] = "input", name = "Sub Split Hz",       min = 70.0,  max = 200.0, default = 105.0, unit = "Hz" },
		{ ["type"] = "input", name = "Apply To",           min = 0,     max = 3,     default = 0,     enum = true,
		  scalepoints = { ["Full Mix"] = 0, ["Bass + Mid (<2.5k)"] = 1, ["Growl Band (<1.2k)"] = 2, ["No Vocals (Scoop)"] = 3 } },
		{ ["type"] = "input", name = "Wobble Shape",       min = 0,     max = 3,     default = 1,     enum = true,
		  scalepoints = { ["Sine"] = 0, ["Saw-Down (Wub)"] = 1, ["Ramp-Up (Yuh)"] = 2, ["Square"] = 3 } },
		{ ["type"] = "input", name = "Grit Mode",          min = 0,     max = 3,     default = 1,     enum = true,
		  scalepoints = { ["Tube Growl"] = 0, ["Wavefold"] = 1, ["Hard Clip"] = 2, ["Bitcrush"] = 3 } },
		{ ["type"] = "input", name = "Comb Tune (Hz)",     min = 45.0,  max = 420.0, default = 215.0, unit = "Hz" },
		{ ["type"] = "input", name = "Pump Rate",          min = 0,     max = 2,     default = 0,     enum = true,
		  scalepoints = { ["Half-Time 1/2"] = 0, ["Quarter 1/4"] = 1, ["Eighth 1/8"] = 2 } },
		{ ["type"] = "input", name = "Chop Division",      min = 0,     max = 3,     default = 2,     enum = true,
		  scalepoints = { ["1/8"] = 0, ["1/8T"] = 1, ["1/16"] = 2, ["1/32"] = 3 } },
		{ ["type"] = "input", name = "Delay Division",     min = 0,     max = 3,     default = 1,     enum = true,
		  scalepoints = { ["1/8"] = 0, ["3/16"] = 1, ["1/4"] = 2, ["1/8T"] = 3 } },
		{ ["type"] = "input", name = "Delay Feedback",     min = 0.0,   max = 0.88,  default = 0.44 },
		{ ["type"] = "input", name = "Tempo (BPM)",        min = 60.0,  max = 220.0, default = 140.0, unit = "BPM" },
		{ ["type"] = "input", name = "Auto Wobble Pump",   min = 0,     max = 1,     default = 1,     toggled = true },
		{ ["type"] = "input", name = "Auto Last Upbeat",   min = 0.0,   max = 1.0,   default = 0.88 },
		{ ["type"] = "input", name = "Auto 1/1 Rest",      min = 0.0,   max = 0.85,  default = 0.25 },
		{ ["type"] = "input", name = "Auto Return 1/1",    min = 0,     max = 1,     default = 0,     enum = true,
		  scalepoints = { ["Beats 1 & 3"] = 0, ["Beat 1 (4-Beat)"] = 1 } },
	}
end

local PI = math.pi
local TWO_PI = 2.0 * math.pi
local DENORM = 1e-28
local CTRL_BLOCK = 32
local cav_toggle = false
local cav_out_l, cav_out_r = 0.0, 0.0

-- Cycles per beat for wobble divisions: 1/1, 1/2, 1/4, 1/4T, 1/8, 1/8T, 1/16, 1/16T
local DIV_CPB = { 0.25, 0.5, 1.0, 1.5, 2.0, 3.0, 4.0, 6.0 }
local CHOP_CPB = { 2.0, 3.0, 4.0, 8.0 }
local DLY_BEATS = { 0.5, 0.75, 1.0, 1.0 / 3.0 }
local PUMP_MULT = { 0.5, 1.0, 2.0 }

local srate = 48000.0
local warmup_len = 512
local warmup_pos = 0
local beat_phase = 0.0
local lfo_phase = 0.0
local lfo_smooth = 0.5
local chop_phase = 0.0

-- Smoothed params (16 primary controls)
local sm = { 0.58, 4.0, 0.55, 0.42, 0.45, 0.40, 0.18, 0.30, 0.45, 0.42, 0.0, 0.18, 0.12, 0.35, 0.52, 0.82 }

-- Sub-split 2-pole cascaded (LR4) lowpass states per channel
local sub_lp1_l, sub_lp2_l, sub_lp1_r, sub_lp2_r = 0.0, 0.0, 0.0, 0.0
-- Apply-to band split lowpass states
local tgt_lp_l, tgt_lp_r = 0.0, 0.0
local vox_bp1_l, vox_bp2_l, vox_bp1_r, vox_bp2_r = 0.0, 0.0, 0.0, 0.0

-- Cascaded 24 dB/oct ZDF-SVF wobble filter states (2 stages x L/R)
local wf_ic1_l, wf_ic2_l, wf_ic3_l, wf_ic4_l = 0.0, 0.0, 0.0, 0.0
local wf_ic1_r, wf_ic2_r, wf_ic3_r, wf_ic4_r = 0.0, 0.0, 0.0, 0.0

-- Dual talking formant SVF bandpass states (F1 & F2 x L/R)
local fm1_ic1_l, fm1_ic2_l, fm1_ic1_r, fm1_ic2_r = 0.0, 0.0, 0.0, 0.0
local fm2_ic1_l, fm2_ic2_l, fm2_ic1_r, fm2_ic2_r = 0.0, 0.0, 0.0, 0.0

-- 4-stage allpass phase disperser states per channel
local disp_z_l = { 0.0, 0.0, 0.0, 0.0 }
local disp_z_r = { 0.0, 0.0, 0.0, 0.0 }

-- Metallic comb, dub delay & cavern FDN buffers (backed by native ARDOUR.DSP.DspShm -> zero Lua heap)
local cmem = nil
local COMB_MAX = 2048
local comb_buf_l, comb_buf_r = nil, nil
local comb_idx = 1

-- OTT 3-band crossover + envelope followers
local ott_lo_l, ott_lo_r, ott_hi_l, ott_hi_r = 0.0, 0.0, 0.0, 0.0
local ott_env_lo, ott_env_mid, ott_env_hi = 0.05, 0.05, 0.05

-- Transient envelope for drum-preserving half-time pump
local tr_fast, tr_slow = 0.0, 0.0

-- Dub throw stereo delay lines (max 2.5s)
local DLY_MAX = 128000
local dly_buf_l, dly_buf_r = nil, nil
local dly_idx = 1
local dly_lp_l, dly_lp_r, dly_hp_l, dly_hp_r = 0.0, 0.0, 0.0, 0.0

-- Cavern 4-line Hadamard FDN reverb
local FDN_MAX = 8192
local fdn_lens = { 1487, 2111, 2903, 3889 }
local fdn_bufs = { {}, {}, {}, {} }
local fdn_pos  = { 1, 1, 1, 1 }
local fdn_lp   = { 0.0, 0.0, 0.0, 0.0 }
local cav_hp_l, cav_hp_r = 0.0, 0.0

local function clamp (v, lo, hi)
	if v ~= v or v < lo then return lo end
	if v > hi then return hi end
	return v
end

local function tanh_fast (x)
	if x > 3.0 then return 1.0 end
	if x < -3.0 then return -1.0 end
	local x2 = x * x
	return x * (27.0 + x2) / (27.0 + 9.0 * x2)
end

local function soft_ceiling (x)
	if x ~= x or x == math.huge or x == -math.huge then return 0.0 end
	local ax = x < 0.0 and -x or x
	if ax <= 0.78 then return x end
	local ov = ax - 0.78
	local y = 0.78 + 0.18 * (ov / (0.18 + ov))
	return x < 0.0 and -y or y
end

-- Rhythmic Dubstep Auto division index (1..8) from beat position:
-- Downbeats lock to 1/1 (idx 1), upbeats surge, last upbeat of the bar hits highest divisions!
local function auto_wobble_div_cpb (beat, base_idx, last_upbeat_push, rest_prob, ret_mode)
	local bar_beat = beat - math.floor(beat / 4.0) * 4.0
	local cycle_beats = (ret_mode >= 0.5) and 4.0 or 2.0
	local cyc_idx = math.floor(beat / cycle_beats)
	local ph = (beat - cyc_idx * cycle_beats) / cycle_beats

	-- Deterministic per-cycle variation
	local h1 = math.abs(math.sin(cyc_idx * 127.1 + 311.7) * 43758.5453)
	h1 = h1 - math.floor(h1)
	local h2 = math.abs(math.sin(cyc_idx * 269.5 + 183.3) * 43758.5453)
	h2 = h2 - math.floor(h2)

	-- Downbeat lock: always 1/1 right on the downbeat (first 22% of cycle)
	if ph < 0.22 then
		return DIV_CPB[1]
	end

	-- Last upbeat of the 4-beat bar (beat 3.0..3.92): push toward highest divisions!
	if bar_beat >= 3.0 and bar_beat < 3.92 and last_upbeat_push > 0.05 then
		local surge = (bar_beat - 3.0) / 0.92
		local target_idx = math.floor(5.0 + surge * last_upbeat_push * 3.0 + 0.5)
		if target_idx < base_idx then target_idx = base_idx end
		if target_idx > 8 then target_idx = 8 end
		return DIV_CPB[target_idx]
	end

	-- Occasional 1/1 rest bar for breathing room
	if h1 < rest_prob then
		return DIV_CPB[1]
	end

	-- Mid-bar upbeat surge: ramp from 1/4 -> base_idx -> upbeat peak, snap back to 1/1 at end
	if ph > 0.92 then
		return DIV_CPB[1]
	end
	local u = (ph - 0.22) / 0.70
	local curve = math.sin(u * PI)
	local max_idx = math.min(8, math.max(base_idx, math.floor(4.0 + last_upbeat_push * (2.5 + 1.5 * h2))))
	local idx = math.floor(1.0 + curve * (max_idx - 1.0) + 0.5)
	if idx < 1 then idx = 1 elseif idx > 8 then idx = 8 end
	return DIV_CPB[idx]
end

function dsp_init (rate)
	srate = (rate and rate > 0) and rate or 48000.0
	warmup_len = math.floor(srate * 0.012)
	warmup_pos = 0
	beat_phase, lfo_phase, lfo_smooth, chop_phase = 0.0, 0.0, 0.5, 0.0
	cav_toggle, cav_out_l, cav_out_r = false, 0.0, 0.0

	COMB_MAX = math.max(2048, math.ceil(srate / 30.0) + 32)
	DLY_MAX = math.max(96000, math.ceil(srate * 2.5) + 32)
	local sr_scale = srate / 48000.0
	fdn_lens = {
		math.floor(1487 * sr_scale + 0.5),
		math.floor(2111 * sr_scale + 0.5),
		math.floor(2903 * sr_scale + 0.5),
		math.floor(3889 * sr_scale + 0.5),
	}
	FDN_MAX = fdn_lens[4] + 64

	local total = 2 * COMB_MAX + 2 * DLY_MAX + 4 * FDN_MAX
	cmem = ARDOUR.DSP.DspShm(total)
	cmem:clear()
	local off = 0
	comb_buf_l = cmem:to_float(off):array(); off = off + COMB_MAX
	comb_buf_r = cmem:to_float(off):array(); off = off + COMB_MAX
	dly_buf_l  = cmem:to_float(off):array(); off = off + DLY_MAX
	dly_buf_r  = cmem:to_float(off):array(); off = off + DLY_MAX
	for k = 1, 4 do
		fdn_bufs[k] = cmem:to_float(off):array(); off = off + FDN_MAX
		fdn_pos[k] = 1
		fdn_lp[k] = 0.0
	end
	comb_idx = 1
	dly_idx = 1
end

function dsp_run (ins, outs, n_samples)
	if n_samples <= 0 then return end
	local ctrl = CtrlPorts:array()
	local in_l = ins[1]:array()
	local in_r = (ins[2] and ins[2]:array()) or in_l
	local out_l = outs[1]:array()
	local out_r = (outs[2] and outs[2]:array()) or out_l

	local sin, cos, tan, abs, floor, sqrt = math.sin, math.cos, math.tan, math.abs, math.floor, math.sqrt

	-- Read target controls
	local t_wobble    = clamp(ctrl[1]  or 0.58, 0.0, 1.0)
	local t_wob_rate  = floor(clamp(ctrl[2]  or 4, 0, 7) + 0.5) + 1
	local t_wob_res   = clamp(ctrl[3]  or 0.55, 0.0, 1.0)
	local t_formant   = clamp(ctrl[4]  or 0.42, 0.0, 1.0)
	local t_vowel     = clamp(ctrl[5]  or 0.45, 0.0, 1.0)
	local t_grit      = clamp(ctrl[6]  or 0.40, 0.0, 1.0)
	local t_comb      = clamp(ctrl[7]  or 0.18, 0.0, 1.0)
	local t_disp      = clamp(ctrl[8]  or 0.30, 0.0, 1.0)
	local t_ott       = clamp(ctrl[9]  or 0.45, 0.0, 1.0)
	local t_pump      = clamp(ctrl[10] or 0.42, 0.0, 1.0)
	local t_chop      = clamp(ctrl[11] or 0.00, 0.0, 1.0)
	local t_delay     = clamp(ctrl[12] or 0.18, 0.0, 1.0)
	local t_cavern    = clamp(ctrl[13] or 0.12, 0.0, 1.0)
	local t_width     = clamp(ctrl[14] or 0.35, 0.0, 1.0)
	local t_sub_wt    = clamp(ctrl[15] or 0.52, 0.0, 1.0)
	local t_mix       = clamp(ctrl[16] or 0.82, 0.0, 1.0)

	local sub_hz      = clamp(ctrl[17] or 125.0, 70.0, 200.0)
	local apply_to    = floor(clamp(ctrl[18] or 0, 0, 3) + 0.5)
	local wob_shape   = floor(clamp(ctrl[19] or 1, 0, 3) + 0.5)
	local grit_mode   = floor(clamp(ctrl[20] or 0, 0, 3) + 0.5)
	local comb_hz     = clamp(ctrl[21] or 130.0, 45.0, 420.0)
	local pump_rate_i = floor(clamp(ctrl[22] or 0, 0, 2) + 0.5) + 1
	local chop_div_i  = floor(clamp(ctrl[23] or 2, 0, 3) + 0.5) + 1
	local dly_div_i   = floor(clamp(ctrl[24] or 1, 0, 3) + 0.5) + 1
	local dly_fb      = clamp(ctrl[25] or 0.44, 0.0, 0.88)
	local bpm         = clamp(ctrl[26] or 140.0, 60.0, 220.0)
	local auto_on     = (ctrl[27] or 1) >= 0.5
	local auto_push   = clamp(ctrl[28] or 0.88, 0.0, 1.0)
	local auto_rest   = clamp(ctrl[29] or 0.25, 0.0, 0.85)
	local auto_ret    = ctrl[30] or 0

	-- Host transport sync
	if time ~= nil then
		if time.tempo ~= nil and time.tempo >= 40.0 and time.tempo <= 240.0 then
			bpm = time.tempo
		end
		if time.beat ~= nil and time.beat_end ~= nil and time.beat_end > time.beat then
			beat_phase = time.beat
		end
	end

	local beats_per_samp = bpm / (60.0 * srate)
	local sub_a = 1.0 - math.exp(-TWO_PI * sub_hz / srate)
	local tgt_cut = (apply_to == 1) and 2500.0 or 1200.0
	local tgt_a = 1.0 - math.exp(-TWO_PI * tgt_cut / srate)
	local ott_lo_a = 1.0 - math.exp(-TWO_PI * 200.0 / srate)
	local ott_hi_a = 1.0 - math.exp(-TWO_PI * 2600.0 / srate)
	local cav_hp_a = 1.0 - math.exp(-TWO_PI * 280.0 / srate)
	local dly_lp_a = 1.0 - math.exp(-TWO_PI * 3600.0 / srate)
	local dly_hp_a = 1.0 - math.exp(-TWO_PI * 320.0 / srate)

	local comb_delay_samp = clamp(srate / comb_hz, 16.0, COMB_MAX - 4.0)
	local dly_samp = clamp((60.0 / bpm) * DLY_BEATS[dly_div_i] * srate, 64.0, DLY_MAX - 4.0)
	local pump_m = PUMP_MULT[pump_rate_i]
	local chop_cpb = CHOP_CPB[chop_div_i]

	-- Fast bypass check
	if t_mix < 0.001 then
		for i = 1, n_samples do
			out_l[i] = in_l[i]
			out_r[i] = in_r[i]
		end
		return
	end

	local pos = 1
	while pos <= n_samples do
		local blk_end = pos + CTRL_BLOCK - 1
		if blk_end > n_samples then blk_end = n_samples end
		local blk = blk_end - pos + 1

		-- Smooth primary controls at control-block rate
		local k_sm = 0.08
		sm[1]  = sm[1]  + k_sm * (t_wobble  - sm[1])
		sm[3]  = sm[3]  + k_sm * (t_wob_res - sm[3])
		sm[4]  = sm[4]  + k_sm * (t_formant - sm[4])
		sm[5]  = sm[5]  + k_sm * (t_vowel   - sm[5])
		sm[6]  = sm[6]  + k_sm * (t_grit    - sm[6])
		sm[7]  = sm[7]  + k_sm * (t_comb    - sm[7])
		sm[8]  = sm[8]  + k_sm * (t_disp    - sm[8])
		sm[9]  = sm[9]  + k_sm * (t_ott     - sm[9])
		sm[10] = sm[10] + k_sm * (t_pump    - sm[10])
		sm[11] = sm[11] + k_sm * (t_chop    - sm[11])
		sm[12] = sm[12] + k_sm * (t_delay   - sm[12])
		sm[13] = sm[13] + k_sm * (t_cavern  - sm[13])
		sm[14] = sm[14] + k_sm * (t_width   - sm[14])
		sm[15] = sm[15] + k_sm * (t_sub_wt  - sm[15])
		sm[16] = sm[16] + k_sm * (t_mix     - sm[16])

		local wobble  = sm[1]
		local wob_res = sm[3]
		local formant = sm[4]
		local vowel   = sm[5]
		local grit    = sm[6]
		local comb_m  = sm[7]
		local disp_m  = sm[8]
		local ott_m   = sm[9]
		local pump_m_amt = sm[10]
		local chop_m  = sm[11]
		local dly_m   = sm[12]
		local cav_m   = sm[13]
		local wid_m   = sm[14]
		local sub_wt  = sm[15]
		local mix_wet = sm[16]
		local mix_dry = 1.0 - mix_wet

		-- Rhythmic Wobble LFO rate (auto pump or manual division)
		local cpb = auto_on
			and auto_wobble_div_cpb(beat_phase, t_wob_rate, auto_push, auto_rest, auto_ret)
			or DIV_CPB[t_wob_rate]
		lfo_phase = lfo_phase + beats_per_samp * blk * cpb
		lfo_phase = lfo_phase - floor(lfo_phase)

				-- Wobble LFO waveform (0..1, clickless smoothed)
		local raw_lfo
		if wob_shape == 0 then
			raw_lfo = 0.5 - 0.5 * cos(TWO_PI * lfo_phase)
		elseif wob_shape == 1 then
			if lfo_phase < 0.06 then
				raw_lfo = 0.5 - 0.5 * cos(PI * (lfo_phase / 0.06))
			else
				local p = (1.0 - lfo_phase) / 0.94
				raw_lfo = p * p
			end
		elseif wob_shape == 2 then
			if lfo_phase > 0.94 then
				raw_lfo = 0.5 + 0.5 * cos(PI * ((lfo_phase - 0.94) / 0.06))
			else
				local p = lfo_phase / 0.94
				raw_lfo = p * p
			end
		else
			raw_lfo = 0.5 + 0.5 * tanh_fast(6.0 * sin(TWO_PI * lfo_phase))
		end
		lfo_smooth = lfo_smooth + 0.35 * (raw_lfo - lfo_smooth)
		local lfo_01 = lfo_smooth

		-- ZDF-SVF wobble filter coefficients (95 Hz <-> 6400 Hz)
		local wob_norm = (1.0 - wobble) + wobble * lfo_01
		local wob_fc = clamp(95.0 * (68.0 ^ wob_norm), 80.0, 0.42 * srate)
		local wf_g = tan(PI * wob_fc / srate)
		local wf_k = 1.85 - wob_res * 1.48 -- Q up to ~2.7 (punchy, never blows up)
		local wf_a1 = 1.0 / (1.0 + wf_g * (wf_g + wf_k))
		local wf_a2 = wf_g * wf_a1
		local wf_a3 = wf_g * wf_a2

		-- Dual talking formant frequencies synced to wobble + vowel morph
		local vpos = clamp(vowel * 0.55 + lfo_01 * 0.45 * wobble + (1.0 - wobble) * vowel * 0.45, 0.0, 1.0)
		local f1_hz = 280.0 * ((840.0 / 280.0) ^ vpos)
		local f2_hz = 860.0 * ((2450.0 / 860.0) ^ vpos)
		local f1_g = tan(PI * clamp(f1_hz, 120.0, 0.40 * srate) / srate)
		local f1_k = 0.24
		local f1_a1 = 1.0 / (1.0 + f1_g * (f1_g + f1_k))
		local f1_a2 = f1_g * f1_a1
		local f1_a3 = f1_g * f1_a2

		local f2_g = tan(PI * clamp(f2_hz, 300.0, 0.40 * srate) / srate)
		local f2_k = 0.22
		local f2_a1 = 1.0 / (1.0 + f2_g * (f2_g + f2_k))
		local f2_a2 = f2_g * f2_a1
		local f2_a3 = f2_g * f2_a2

		-- Disperser allpass coefficient
		local disp_a = 0.35 + disp_m * 0.52

		-- Half-time sidechain pump envelope (beats 1 & 3 in 1/2 mode)
		local p_ph = (beat_phase * pump_m)
		p_ph = p_ph - floor(p_ph)
		local duck = 1.0
		if pump_m_amt > 0.005 then
			local env
			if p_ph < 0.015 then
				env = 0.5 + 0.5 * cos(PI * (p_ph / 0.015))
			else
				local rec = clamp((p_ph - 0.015) / 0.28, 0.0, 1.0)
				env = 0.5 - 0.5 * cos(PI * rec)
			end
			duck = (1.0 - pump_m_amt * 0.88) + (pump_m_amt * 0.88) * env
		end

		-- Rhythmic stutter chop gate
		chop_phase = chop_phase + beats_per_samp * blk * chop_cpb
		chop_phase = chop_phase - floor(chop_phase)
		local chop_g = 1.0
		if chop_m > 0.01 then
			local open = (chop_phase < (0.62 - chop_m * 0.22)) and 1.0 or 0.0
			chop_g = (1.0 - chop_m) + chop_m * open
		end

		-- Pre-grit drive amount
		local drive_g = 1.0 + grit * 7.5
		local drive_trim = 1.0 / (1.0 + grit * 0.72)

		-- Sub boost & 2nd harmonic warmth
		local sub_gain = 1.0 + sub_wt * 1.45

		-- OTT band gains (computed at block rate from envelopes)
		local ott_g_lo, ott_g_mid, ott_g_hi = 1.0, 1.0, 1.0
		if ott_m > 0.01 then
			local function ott_gain (env, target, up_r, dn_r)
				local e = env < 0.0005 and 0.0005 or env
				local ratio = target / e
				local g = (ratio > 1.0) and (ratio ^ up_r) or (ratio ^ dn_r)
				return clamp(g, 0.28, 3.2)
			end
			ott_g_lo  = 1.0 + ott_m * (ott_gain(ott_env_lo,  0.22, 0.34, 0.58) - 1.0)
			ott_g_mid = 1.0 + ott_m * (ott_gain(ott_env_mid, 0.18, 0.38, 0.62) - 1.0) * 0.92
			ott_g_hi  = 1.0 + ott_m * (ott_gain(ott_env_hi,  0.14, 0.36, 0.52) - 1.0) * 1.06
		end

		-- Cavern reverb decay
		local fdn_fb = 0.72 + cav_m * 0.22

		for s = pos, blk_end do
			local raw_l = in_l[s]
			local raw_r = in_r[s]

			-- 0. LR4-style Sub Split (mono sub < Sub Split Hz)
			sub_lp1_l = sub_lp1_l + sub_a * (raw_l - sub_lp1_l)
			sub_lp2_l = sub_lp2_l + sub_a * (sub_lp1_l - sub_lp2_l)
			sub_lp1_r = sub_lp1_r + sub_a * (raw_r - sub_lp1_r)
			sub_lp2_r = sub_lp2_r + sub_a * (sub_lp1_r - sub_lp2_r)

			local sub_mono = 0.5 * (sub_lp2_l + sub_lp2_r)
			local hi_l = raw_l - sub_lp2_l
			local hi_r = raw_r - sub_lp2_r

			-- Apply-To routing: separate untouched highs/vocals if requested
			local proc_l, proc_r = hi_l, hi_r
			local keep_l, keep_r = 0.0, 0.0
			if apply_to == 1 or apply_to == 2 then
				tgt_lp_l = tgt_lp_l + tgt_a * (hi_l - tgt_lp_l)
				tgt_lp_r = tgt_lp_r + tgt_a * (hi_r - tgt_lp_r)
				proc_l = tgt_lp_l
				proc_r = tgt_lp_r
				keep_l = hi_l - tgt_lp_l
				keep_r = hi_r - tgt_lp_r
			elseif apply_to == 3 then
				-- Keep center vocal presence clean (mid-side split)
				local mid_c = 0.5 * (hi_l + hi_r)
				local side_c = 0.5 * (hi_l - hi_r)
				vox_bp1_l = vox_bp1_l + 0.14 * (mid_c - vox_bp1_l)
				vox_bp2_l = vox_bp2_l + 0.03 * (vox_bp1_l - vox_bp2_l)
				local vox_keep = (vox_bp1_l - vox_bp2_l) * 0.72
				keep_l = vox_keep
				keep_r = vox_keep
				proc_l = (mid_c - vox_keep) + side_c
				proc_r = (mid_c - vox_keep) - side_c
			end

			-- 1. Pre-Filter Grit / Crunch (generates rich harmonics BEFORE wobble & formant!)
			if grit > 0.01 then
				local gl, gr = proc_l * drive_g, proc_r * drive_g
				if grit_mode == 0 then
					-- Asymmetric Tube Growl
					gl = tanh_fast(gl + 0.16 * gl * gl) * drive_trim
					gr = tanh_fast(gr + 0.16 * gr * gr) * drive_trim
				elseif grit_mode == 1 then
					-- Wavefold metallic dubstep harmonics
					gl = sin(clamp(gl * 1.35, -3.14, 3.14)) * drive_trim * 1.15
					gr = sin(clamp(gr * 1.35, -3.14, 3.14)) * drive_trim * 1.15
				elseif grit_mode == 2 then
					-- Hard Clip
					gl = clamp(gl * 0.85, -0.78, 0.78) * drive_trim * 1.25
					gr = clamp(gr * 0.85, -0.78, 0.78) * drive_trim * 1.25
				else
					-- Bitcrush grit
					local steps = 6.0 + (1.0 - grit) * 26.0
					gl = (floor(tanh_fast(gl) * steps + 0.5) / steps) * drive_trim * 1.15
					gr = (floor(tanh_fast(gr) * steps + 0.5) / steps) * drive_trim * 1.15
				end
				proc_l = proc_l * (1.0 - grit * 0.85) + gl * (grit * 0.85)
				proc_r = proc_r * (1.0 - grit * 0.85) + gr * (grit * 0.85)
			end

			-- 2. Cascaded 24 dB/oct ZDF-SVF Rhythmic Wobble Filter
			if wobble > 0.01 then
				-- Stage 1 L/R
				local v3_l = proc_l - wf_ic2_l
				local v1_l = wf_a1 * wf_ic1_l + wf_a2 * v3_l
				local v2_l = wf_ic2_l + wf_a2 * wf_ic1_l + wf_a3 * v3_l
				wf_ic1_l = 2.0 * v1_l - wf_ic1_l
				wf_ic2_l = 2.0 * v2_l - wf_ic2_l

				local v3_r = proc_r - wf_ic2_r
				local v1_r = wf_a1 * wf_ic1_r + wf_a2 * v3_r
				local v2_r = wf_ic2_r + wf_a2 * wf_ic1_r + wf_a3 * v3_r
				wf_ic1_r = 2.0 * v1_r - wf_ic1_r
				wf_ic2_r = 2.0 * v2_r - wf_ic2_r

				-- Stage 2 L/R (cascaded 24 dB/oct)
				local w3_l = v2_l - wf_ic4_l
				local w1_l = wf_a1 * wf_ic3_l + wf_a2 * w3_l
				local w2_l = wf_ic4_l + wf_a2 * wf_ic3_l + wf_a3 * w3_l
				wf_ic3_l = 2.0 * w1_l - wf_ic3_l
				wf_ic4_l = 2.0 * w2_l - wf_ic4_l

				local w3_r = v2_r - wf_ic4_r
				local w1_r = wf_a1 * wf_ic3_r + wf_a2 * w3_r
				local w2_r = wf_ic4_r + wf_a2 * wf_ic3_r + wf_a3 * w3_r
				wf_ic3_r = 2.0 * w1_r - wf_ic3_r
				wf_ic4_r = 2.0 * w2_r - wf_ic4_r

				proc_l = proc_l * (1.0 - wobble) + w2_l * wobble
				proc_r = proc_r * (1.0 - wobble) + w2_r * wobble
			end

			-- 3. Dual Talking Formant / Growl Filter ('Oo -> Ah -> Yai -> Ee')
			if formant > 0.01 then
				local u3_l = proc_l - fm1_ic2_l
				local u1_l = f1_a1 * fm1_ic1_l + f1_a2 * u3_l
				local u2_l = fm1_ic2_l + f1_a2 * fm1_ic1_l + f1_a3 * u3_l
				fm1_ic1_l = 2.0 * u1_l - fm1_ic1_l
				fm1_ic2_l = 2.0 * u2_l - fm1_ic2_l

				local u3_r = proc_r - fm1_ic2_r
				local u1_r = f1_a1 * fm1_ic1_r + f1_a2 * u3_r
				local u2_r = fm1_ic2_r + f1_a2 * fm1_ic1_r + f1_a3 * u3_r
				fm1_ic1_r = 2.0 * u1_r - fm1_ic1_r
				fm1_ic2_r = 2.0 * u2_r - fm1_ic2_r

				local q3_l = proc_l - fm2_ic2_l
				local q1_l = f2_a1 * fm2_ic1_l + f2_a2 * q3_l
				local q2_l = fm2_ic2_l + f2_a2 * fm2_ic1_l + f2_a3 * q3_l
				fm2_ic1_l = 2.0 * q1_l - fm2_ic1_l
				fm2_ic2_l = 2.0 * q2_l - fm2_ic2_l

				local q3_r = proc_r - fm2_ic2_r
				local q1_r = f2_a1 * fm2_ic1_r + f2_a2 * q3_r
				local q2_r = fm2_ic2_r + f2_a2 * fm2_ic1_r + f2_a3 * q3_r
				fm2_ic1_r = 2.0 * q1_r - fm2_ic1_r
				fm2_ic2_r = 2.0 * q2_r - fm2_ic2_r

				local talk_l = tanh_fast((u1_l * 1.55 + q1_l * 1.25) * 1.25)
				local talk_r = tanh_fast((u1_r * 1.55 + q1_r * 1.25) * 1.25)
				proc_l = proc_l * (1.0 - formant * 0.65) + talk_l * (formant * 0.88)
				proc_r = proc_r * (1.0 - formant * 0.65) + talk_r * (formant * 0.88)
			end

			-- 4. Metallic Comb Filter + 4-stage Allpass Phase Disperser
			if comb_m > 0.01 then
				local r_idx = comb_idx - floor(comb_delay_samp)
				if r_idx < 1 then r_idx = r_idx + COMB_MAX end
				local cl = comb_buf_l[r_idx]
				local cr = comb_buf_r[r_idx]
				local cfb = 0.25 + comb_m * 0.58
				comb_buf_l[comb_idx] = tanh_fast(proc_l + cl * cfb)
				comb_buf_r[comb_idx] = tanh_fast(proc_r + cr * cfb)
				comb_idx = comb_idx + 1
				if comb_idx > COMB_MAX then comb_idx = 1 end
				proc_l = proc_l * (1.0 - comb_m * 0.45) + cl * (comb_m * 0.72)
				proc_r = proc_r * (1.0 - comb_m * 0.45) + cr * (comb_m * 0.72)
			end

			if disp_m > 0.01 then
				local xl, xr = proc_l, proc_r
				for st = 1, 4 do
					local yl = -disp_a * xl + disp_z_l[st]
					disp_z_l[st] = xl + disp_a * yl
					xl = yl
					local yr = -disp_a * xr + disp_z_r[st]
					disp_z_r[st] = xr + disp_a * yr
					xr = yr
				end
				proc_l = proc_l * (1.0 - disp_m * 0.65) + xl * (disp_m * 0.65)
				proc_r = proc_r * (1.0 - disp_m * 0.65) + xr * (disp_m * 0.65)
			end

			-- 5. 3-Band OTT Multiband Upward/Downward Squash
			if ott_m > 0.01 then
				ott_lo_l = ott_lo_l + ott_lo_a * (proc_l - ott_lo_l)
				ott_lo_r = ott_lo_r + ott_lo_a * (proc_r - ott_lo_r)
				ott_hi_l = ott_hi_l + ott_hi_a * (proc_l - ott_hi_l)
				ott_hi_r = ott_hi_r + ott_hi_a * (proc_r - ott_hi_r)

				local b_lo_l, b_lo_r = ott_lo_l, ott_lo_r
				local b_mid_l, b_mid_r = ott_hi_l - ott_lo_l, ott_hi_r - ott_lo_r
				local b_hi_l, b_hi_r = proc_l - ott_hi_l, proc_r - ott_hi_r

				local al = 0.5 * (abs(b_lo_l) + abs(b_lo_r))
				local am = 0.5 * (abs(b_mid_l) + abs(b_mid_r))
				local ah = 0.5 * (abs(b_hi_l) + abs(b_hi_r))
				ott_env_lo  = ott_env_lo  + (al > ott_env_lo  and 0.008 or 0.0005) * (al - ott_env_lo)
				ott_env_mid = ott_env_mid + (am > ott_env_mid and 0.008 or 0.0005) * (am - ott_env_mid)
				ott_env_hi  = ott_env_hi  + (ah > ott_env_hi  and 0.010 or 0.0006) * (ah - ott_env_hi)

				proc_l = b_lo_l * ott_g_lo + b_mid_l * ott_g_mid + b_hi_l * ott_g_hi
				proc_r = b_lo_r * ott_g_lo + b_mid_r * ott_g_mid + b_hi_r * ott_g_hi
			end

			-- Recombine untouched highs/vocals from Apply-To split
			proc_l = proc_l + keep_l
			proc_r = proc_r + keep_r

			-- 6. M/S Hyper Width (strictly above Sub Split Hz)
			if wid_m > 0.01 then
				local m = 0.5 * (proc_l + proc_r)
				local sd = 0.5 * (proc_l - proc_r) * (1.0 + wid_m * 1.15)
				proc_l = m + sd
				proc_r = m - sd
			end

			-- 7. Sub Weight + warm 2nd harmonic exciter (laptop/phone bass translation)
			local sub_out = sub_mono * sub_gain
			if sub_wt > 0.01 then
				local harm2 = tanh_fast(sub_mono * 2.2) * sub_wt * 0.22
				sub_out = tanh_fast(sub_out) + harm2 * 0.45
			end

			-- 8. Half-Time Sidechain Pump (with drum-transient preserve) + Stutter Chop
			local in_amp = 0.5 * (abs(raw_l) + abs(raw_r))
			tr_fast = tr_fast + (in_amp > tr_fast and 0.025 or 0.0012) * (in_amp - tr_fast)
			tr_slow = tr_slow + (in_amp > tr_slow and 0.001 or 0.0002) * (in_amp - tr_slow)
			local tr_keep = clamp((tr_fast - tr_slow * 1.35) * 4.0, 0.0, 0.72)
			local eff_duck = duck + tr_keep * (1.0 - duck)

			local bus_l = (proc_l * eff_duck * chop_g) + (sub_out * (0.35 + 0.65 * eff_duck))
			local bus_r = (proc_r * eff_duck * chop_g) + (sub_out * (0.35 + 0.65 * eff_duck))

			-- 9. Bandpassed Stereo Dub Throw Delay
			if dly_m > 0.01 then
				local dr_idx = dly_idx - floor(dly_samp)
				if dr_idx < 1 then dr_idx = dr_idx + DLY_MAX end
				local dl = dly_buf_l[dr_idx]
				local dr = dly_buf_r[dr_idx]
				dly_lp_l = dly_lp_l + dly_lp_a * (dl - dly_lp_l)
				dly_lp_r = dly_lp_r + dly_lp_a * (dr - dly_lp_r)
				dly_hp_l = dly_hp_l + dly_hp_a * (dly_lp_l - dly_hp_l)
				dly_hp_r = dly_hp_r + dly_hp_a * (dly_lp_r - dly_hp_r)
				local fbl = dly_lp_l - dly_hp_l
				local fbr = dly_lp_r - dly_hp_r
				-- Ping-pong cross-feedback
				dly_buf_l[dly_idx] = tanh_fast(proc_l * 0.65 + fbr * dly_fb)
				dly_buf_r[dly_idx] = tanh_fast(proc_r * 0.65 + fbl * dly_fb)
				dly_idx = dly_idx + 1
				if dly_idx > DLY_MAX then dly_idx = 1 end
				bus_l = bus_l + fbl * dly_m * 0.72
				bus_r = bus_r + fbr * dly_m * 0.72
			end

			-- 10. High-Passed Pre-Drop Cavern Reverb (2x-downsampled 4-line Hadamard FDN for low Lua CPU)
			if cav_m > 0.01 then
				cav_toggle = not cav_toggle
				if cav_toggle then
					cav_hp_l = cav_hp_l + cav_hp_a * (proc_l - cav_hp_l)
					cav_hp_r = cav_hp_r + cav_hp_a * (proc_r - cav_hp_r)
					local ci_l = proc_l - cav_hp_l
					local ci_r = proc_r - cav_hp_r
					local y1 = fdn_bufs[1][fdn_pos[1]]
					local y2 = fdn_bufs[2][fdn_pos[2]]
					local y3 = fdn_bufs[3][fdn_pos[3]]
					local y4 = fdn_bufs[4][fdn_pos[4]]
					fdn_lp[1] = fdn_lp[1] + 0.35 * (y1 - fdn_lp[1])
					fdn_lp[2] = fdn_lp[2] + 0.35 * (y2 - fdn_lp[2])
					fdn_lp[3] = fdn_lp[3] + 0.35 * (y3 - fdn_lp[3])
					fdn_lp[4] = fdn_lp[4] + 0.35 * (y4 - fdn_lp[4])
					local a, b, c, d = fdn_lp[1], fdn_lp[2], fdn_lp[3], fdn_lp[4]
					local h1 = 0.5 * (a + b + c + d) * fdn_fb
					local h2 = 0.5 * (a - b + c - d) * fdn_fb
					local h3 = 0.5 * (a + b - c - d) * fdn_fb
					local h4 = 0.5 * (a - b - c + d) * fdn_fb
					fdn_bufs[1][fdn_pos[1]] = ci_l * 0.5 + h1
					fdn_bufs[2][fdn_pos[2]] = ci_r * 0.5 + h2
					fdn_bufs[3][fdn_pos[3]] = ci_l * 0.5 + h3
					fdn_bufs[4][fdn_pos[4]] = ci_r * 0.5 + h4
					for k = 1, 4 do
						fdn_pos[k] = fdn_pos[k] + 1
						if fdn_pos[k] > fdn_lens[k] then fdn_pos[k] = 1 end
					end
					cav_out_l = (y1 + y3) * 0.38 * cav_m
					cav_out_r = (y2 + y4) * 0.38 * cav_m
				end
				bus_l = bus_l + cav_out_l
				bus_r = bus_r + cav_out_r
			end

			-- Master Wet/Dry + Soft Ceiling
			local final_l = soft_ceiling(raw_l * mix_dry + bus_l * mix_wet)
			local final_r = soft_ceiling(raw_r * mix_dry + bus_r * mix_wet)

			if warmup_pos < warmup_len then
				warmup_pos = warmup_pos + 1
				local w = 0.5 - 0.5 * cos(PI * (warmup_pos / warmup_len))
				out_l[s] = raw_l + w * (final_l - raw_l)
				out_r[s] = raw_r + w * (final_r - raw_r)
			else
				out_l[s] = final_l
				out_r[s] = final_r
			end
		end

		beat_phase = beat_phase + beats_per_samp * blk
		pos = blk_end + 1
	end

	-- Denormal cleanup once per buffer
	if abs(sub_lp1_l) < DENORM then sub_lp1_l = 0.0 end
	if abs(sub_lp2_l) < DENORM then sub_lp2_l = 0.0 end
	if abs(sub_lp1_r) < DENORM then sub_lp1_r = 0.0 end
	if abs(sub_lp2_r) < DENORM then sub_lp2_r = 0.0 end
	if abs(wf_ic1_l)  < DENORM then wf_ic1_l  = 0.0 end
	if abs(wf_ic2_l)  < DENORM then wf_ic2_l  = 0.0 end
	if abs(wf_ic3_l)  < DENORM then wf_ic3_l  = 0.0 end
	if abs(wf_ic4_l)  < DENORM then wf_ic4_l  = 0.0 end
	if abs(wf_ic1_r)  < DENORM then wf_ic1_r  = 0.0 end
	if abs(wf_ic2_r)  < DENORM then wf_ic2_r  = 0.0 end
	if abs(wf_ic3_r)  < DENORM then wf_ic3_r  = 0.0 end
	if abs(wf_ic4_r)  < DENORM then wf_ic4_r  = 0.0 end
end
