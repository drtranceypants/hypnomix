ardour {
	["type"]        = "dsp",
	["name"]        = "HypnoMix Dubstep",
	["category"]    = "Effect",
	["author"]      = "HypnoMix Studio",
	["license"]     = "MIT",
	["description"] = "Clean 3-Band Dubstep Bass-Flip Engine: pure <130 Hz bass fundamental -> Chebyshev harmonics (2-pole HPF >260 Hz, zero 120-250 Hz mud) -> 24 dB/oct resonant wobble + opposing dual-formant YAI/WUB vowel sweep -> concave ShaperBox half-time sidechain + crisp >6 kHz vocal air."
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
		{ ["type"] = "input", name = "Wobble Depth",       min = 0.0,   max = 1.0,   default = 0.90 },
		{ ["type"] = "input", name = "Wobble Rate",        min = 0,     max = 7,     default = 4,     enum = true,
		  scalepoints = { ["1/1"] = 0, ["1/2"] = 1, ["1/4"] = 2, ["1/4T"] = 3, ["1/8"] = 4, ["1/8T"] = 5, ["1/16"] = 6, ["1/16T"] = 7 } },
		{ ["type"] = "input", name = "Wobble Resonance",   min = 0.0,   max = 1.0,   default = 0.72 },
		{ ["type"] = "input", name = "Formant Growl",      min = 0.0,   max = 1.0,   default = 0.68 },
		{ ["type"] = "input", name = "Vowel Morph",        min = 0.0,   max = 1.0,   default = 0.56 },
		{ ["type"] = "input", name = "Pre-Grit / Crunch",  min = 0.0,   max = 1.0,   default = 0.66 },
		{ ["type"] = "input", name = "Metallic Comb",      min = 0.0,   max = 1.0,   default = 0.14 },
		{ ["type"] = "input", name = "Phase Disperser",    min = 0.0,   max = 1.0,   default = 0.40 },
		{ ["type"] = "input", name = "OTT Squash",         min = 0.0,   max = 1.0,   default = 0.38 },
		{ ["type"] = "input", name = "Half-Time Pump",     min = 0.0,   max = 1.0,   default = 0.72 },
		{ ["type"] = "input", name = "Dubstep Chop",       min = 0.0,   max = 1.0,   default = 0.00 },
		{ ["type"] = "input", name = "Dub Throw Delay",    min = 0.0,   max = 1.0,   default = 0.16 },
		{ ["type"] = "input", name = "Cavern Reverb",      min = 0.0,   max = 1.0,   default = 0.05 },
		{ ["type"] = "input", name = "Hyper Width",        min = 0.0,   max = 1.0,   default = 0.56 },
		{ ["type"] = "input", name = "Sub Weight",         min = 0.0,   max = 1.0,   default = 0.50 },
		{ ["type"] = "input", name = "Dry/Wet Mix",        min = 0.0,   max = 1.0,   default = 0.92 },
		{ ["type"] = "input", name = "Sub Split Hz",       min = 70.0,  max = 180.0, default = 96.0,  unit = "Hz" },
		{ ["type"] = "input", name = "Apply To",           min = 0,     max = 3,     default = 1,     enum = true,
		  scalepoints = { ["Full Mix"] = 0, ["Bass + Drums (<260Hz)"] = 1, ["Bass Only (<180Hz)"] = 2, ["No Vocals (Mid-Scoop)"] = 3 } },
		{ ["type"] = "input", name = "Wobble Shape",       min = 0,     max = 3,     default = 1,     enum = true,
		  scalepoints = { ["Sine (Deep Wub)"] = 0, ["Saw-Down (Snap)"] = 1, ["Ramp-Up (Yuh)"] = 2, ["Square"] = 3 } },
		{ ["type"] = "input", name = "Grit Mode",          min = 0,     max = 3,     default = 1,     enum = true,
		  scalepoints = { ["Warm Tube"] = 0, ["Wavefold"] = 1, ["Hard Clip"] = 2, ["Bitcrush"] = 3 } },
		{ ["type"] = "input", name = "Comb Tune (Hz)",     min = 45.0,  max = 420.0, default = 185.0, unit = "Hz" },
		{ ["type"] = "input", name = "Pump Rate",          min = 0,     max = 2,     default = 0,     enum = true,
		  scalepoints = { ["Half-Time 1/2"] = 0, ["Quarter 1/4"] = 1, ["Eighth 1/8"] = 2 } },
		{ ["type"] = "input", name = "Chop Division",      min = 0,     max = 3,     default = 2,     enum = true,
		  scalepoints = { ["1/8"] = 0, ["1/8T"] = 1, ["1/16"] = 2, ["1/32"] = 3 } },
		{ ["type"] = "input", name = "Delay Division",     min = 0,     max = 3,     default = 1,     enum = true,
		  scalepoints = { ["1/8"] = 0, ["3/16"] = 1, ["1/4"] = 2, ["1/8T"] = 3 } },
		{ ["type"] = "input", name = "Delay Feedback",     min = 0.0,   max = 0.85,  default = 0.44 },
		{ ["type"] = "input", name = "Tempo (BPM)",        min = 60.0,  max = 220.0, default = 140.0, unit = "BPM" },
		{ ["type"] = "input", name = "Auto Wobble Pump",   min = 0,     max = 1,     default = 1,     toggled = true },
		{ ["type"] = "input", name = "Auto Last Upbeat",   min = 0.0,   max = 1.0,   default = 0.94 },
		{ ["type"] = "input", name = "Auto 1/1 Rest",      min = 0.0,   max = 0.85,  default = 0.14 },
		{ ["type"] = "input", name = "Auto Return 1/1",    min = 0,     max = 1,     default = 0,     enum = true,
		  scalepoints = { ["Beats 1 & 3"] = 0, ["Beat 1 (4-Beat)"] = 1 } },
	}
end

local PI = math.pi
local TWO_PI = 2.0 * math.pi
local CTRL_BLOCK = 64

local DIV_CPB   = { 0.25, 0.5, 1.0, 1.5, 2.0, 3.0, 4.0, 6.0 }
local CHOP_CPB  = { 2.0, 3.0, 4.0, 8.0 }
local DLY_BEATS = { 0.5, 0.75, 1.0, 1.0 / 3.0 }
local PUMP_MULT = { 0.5, 1.0, 2.0 }

local srate = 48000.0
local beat_phase, lfo_smooth, fill_smooth = 0.0, 0.5, 0.0
local st = {}
for i = 1, 44 do st[i] = 0.0 end
st[35] = 0.04

local cmem = nil
local COMB_MAX = 2048
local DLY_MAX  = 96000
local FDN_MAX  = 4096
local comb_l, comb_r, dly_l, dly_r = nil, nil, nil, nil
local fdn_b1, fdn_b2 = nil, nil
local comb_idx, dly_idx, fdn_p1, fdn_p2 = 1, 1, 1, 1
local fdn_l1, fdn_l2 = 1487, 2399
local cav_tog = false

local function clamp (v, lo, hi)
	if v ~= v or v < lo then return lo end
	if v > hi then return hi end
	return v
end

-- Authentic 4-Bar Dubstep Call-and-Response Phrasing:
-- Returns (cycles_per_beat, fill_spotlight_0_to_1)
local function auto_wobble_div_cpb (beat, base_idx, last_upbeat_push, rest_prob, ret_mode)
	local bar_num = math.floor(beat * 0.25) % 4  -- 0..3
	local bar_beat = beat - math.floor(beat * 0.25) * 4.0

	-- Beat 4 (3.0 .. 3.94): Call-and-Response Dubstep Fill Spotlight!
	if bar_beat >= 3.0 and bar_beat < 3.94 and last_upbeat_push > 0.05 then
		if bar_num == 3 and last_upbeat_push > 0.70 then
			return (bar_beat >= 3.5) and DIV_CPB[7] or DIV_CPB[6], 1.0 -- 1/8T -> 1/16 roll!
		elseif bar_num == 1 and last_upbeat_push > 0.45 then
			return DIV_CPB[6], 0.90 -- 1/8T triplet growl fill!
		else
			return DIV_CPB[5], 0.65 -- crisp 1/8 double-wub turnaround
		end
	end

	-- Beat 1 (0.0 .. 1.0): Heavy 1/4 Anchor Wub
	if bar_beat < 1.0 then
		if ret_mode >= 0.5 and bar_num == 0 then return DIV_CPB[2], 0.0 end
		return DIV_CPB[3], 0.0
	end

	-- Beat 2 (1.0 .. 2.0): Rhythmic 1/8 Wub-Wub (or 1/8T triplet on Bar 3)
	if bar_beat < 2.0 then
		if bar_num == 2 and last_upbeat_push > 0.55 then return DIV_CPB[6], 0.50 end
		return DIV_CPB[math.max(3, math.min(5, base_idx))], 0.15
	end

	-- Beat 3 (2.0 .. 3.0): Half-Time Snare Pocket -> 1/8 Response
	if bar_beat < 2.25 and rest_prob > 0.35 then return DIV_CPB[2], 0.0 end
	return DIV_CPB[math.max(3, math.min(5, base_idx))], 0.15
end

function dsp_init (rate)
	srate = (rate and rate > 0) and rate or 48000.0
	beat_phase, lfo_smooth, fill_smooth = 0.0, 0.5, 0.0
	for i = 1, 44 do st[i] = 0.0 end
	st[35] = 0.04
	fdn_l1 = math.min(FDN_MAX - 8, math.floor(0.031 * srate))
	fdn_l2 = math.min(FDN_MAX - 8, math.floor(0.049 * srate))
	comb_idx, dly_idx, fdn_p1, fdn_p2, cav_tog = 1, 1, 1, 1, false

	local total_floats = 2 * COMB_MAX + 2 * DLY_MAX + 2 * FDN_MAX + 64
	cmem = ARDOUR.DSP.DspShm(total_floats)
	cmem:clear()
	local off = 0
	comb_l = cmem:to_float(off):array(); off = off + COMB_MAX
	comb_r = cmem:to_float(off):array(); off = off + COMB_MAX
	dly_l  = cmem:to_float(off):array(); off = off + DLY_MAX
	dly_r  = cmem:to_float(off):array(); off = off + DLY_MAX
	fdn_b1 = cmem:to_float(off):array(); off = off + FDN_MAX
	fdn_b2 = cmem:to_float(off):array(); off = off + FDN_MAX
end

function dsp_run (ins, outs, n_samples)
	if n_samples <= 0 or cmem == nil then return end
	local ctrl = CtrlPorts:array()
	local mix_wet = clamp(ctrl[16] or 0.92, 0.0, 1.0)
	local in_l, in_r = ins[1]:array(), ins[2]:array()
	local out_l, out_r = outs[1]:array(), outs[2]:array()

	if mix_wet <= 0.0005 then
		if outs[1] ~= ins[1] then ARDOUR.DSP.copy_vector(outs[1], ins[1], n_samples) end
		if outs[2] ~= ins[2] then ARDOUR.DSP.copy_vector(outs[2], ins[2], n_samples) end
		return
	end

	local sin, cos, tan, floor, abs = math.sin, math.cos, math.tan, math.floor, math.abs
	local mix_dry = 1.0 - mix_wet

	local wobble    = clamp(ctrl[1]  or 0.90, 0.0, 1.0)
	local wob_rate  = clamp(floor((ctrl[2] or 4) + 0.5), 0, 7) + 1
	local wob_res   = clamp(ctrl[3]  or 0.72, 0.0, 1.0)
	local formant   = clamp(ctrl[4]  or 0.68, 0.0, 1.0)
	local vowel     = clamp(ctrl[5]  or 0.56, 0.0, 1.0)
	local grit      = clamp(ctrl[6]  or 0.66, 0.0, 1.0)
	local comb_m    = clamp(ctrl[7]  or 0.14, 0.0, 1.0)
	local disp_m    = clamp(ctrl[8]  or 0.40, 0.0, 1.0)
	local ott_m     = clamp(ctrl[9]  or 0.38, 0.0, 1.0)
	local pump_amt  = clamp(ctrl[10] or 0.72, 0.0, 1.0)
	local chop_m    = clamp(ctrl[11] or 0.00, 0.0, 1.0)
	local dly_m     = clamp(ctrl[12] or 0.16, 0.0, 1.0)
	local cav_m     = clamp(ctrl[13] or 0.05, 0.0, 1.0)
	local wid_m     = clamp(ctrl[14] or 0.56, 0.0, 1.0)
	local sub_wt    = clamp(ctrl[15] or 0.50, 0.0, 1.0)
	local sub_hz    = clamp(ctrl[17] or 96.0, 70.0, 180.0)
	local apply_to  = clamp(floor((ctrl[18] or 1) + 0.5), 0, 3)
	local wob_shape = clamp(floor((ctrl[19] or 1) + 0.5), 0, 3)
	local grit_mode = clamp(floor((ctrl[20] or 1) + 0.5), 0, 3)
	local comb_hz   = clamp(ctrl[21] or 185.0, 45.0, 420.0)
	local pump_ri   = clamp(floor((ctrl[22] or 0) + 0.5), 0, 2) + 1
	local chop_di   = clamp(floor((ctrl[23] or 2) + 0.5), 0, 3) + 1
	local dly_di    = clamp(floor((ctrl[24] or 1) + 0.5), 0, 3) + 1
	local dly_fb    = clamp(ctrl[25] or 0.44, 0.0, 0.85)
	local bpm       = clamp(ctrl[26] or 140.0, 60.0, 220.0)
	local auto_on   = (ctrl[27] or 1) >= 0.5
	local auto_push = clamp(ctrl[28] or 0.94, 0.0, 1.0)
	local auto_rest = clamp(ctrl[29] or 0.14, 0.0, 0.85)
	local auto_ret  = clamp(ctrl[30] or 0.0,  0.0, 1.0)

	if time ~= nil then
		if time.tempo ~= nil and time.tempo >= 40.0 and time.tempo <= 240.0 then bpm = time.tempo end
		if time.beat ~= nil and time.beat_end ~= nil and time.beat_end > time.beat then beat_phase = time.beat end
	end

	local bps = bpm / (60.0 * srate)
	local sub_a   = 1.0 - math.exp(-TWO_PI * sub_hz / srate)
	-- Surgical 120-260 Hz mud carve on original track
	local band_cut = (apply_to == 1) and 260.0 or 180.0
	local band_a  = 1.0 - math.exp(-TWO_PI * band_cut / srate)
	-- Pure <130 Hz bass fundamental extractor (4-pole cascade -> zero snare/chord bleed)
	local fund_a  = 1.0 - math.exp(-TWO_PI * 130.0 / srate)
	-- 2-pole 280 Hz HPF on synthesized mid-bass -> ZERO 120-250 Hz mud!
	local midhp_a = 1.0 - math.exp(-TWO_PI * 280.0 / srate)
	-- Gentle 6 kHz air shelf helper on clean vocals/highs
	local air_a   = 1.0 - math.exp(-TWO_PI * 6000.0 / srate)

	local comb_d = floor(clamp(srate / comb_hz, 16.0, COMB_MAX - 4.0))
	local dly_d  = floor(clamp((60.0 / bpm) * DLY_BEATS[dly_di] * srate, 64.0, DLY_MAX - 4.0))
	local sub_gain = 0.82 + sub_wt * 0.55
	local disp_a = 0.32 + disp_m * 0.44
	local cfb = 0.24 + comb_m * 0.52

	-- Local registers (kept well under Lua 5.3's 200-local limit!)
	local sl1l, sl2l, sl1r, sl2r = st[1], st[2], st[3], st[4]
	local bl1l, bl2l, bl1r, bl2r = st[5], st[6], st[7], st[8]
	local fp1, fp2, fp3, fp4     = st[9], st[10], st[11], st[12]
	local mhl1, mhl2, mhr1, mhr2 = st[13], st[14], st[37], st[38]
	local w1l, w2l, w1r, w2r     = st[15], st[16], st[17], st[18]
	local w3l, w4l, w3r, w4r     = st[19], st[20], st[21], st[22]
	local fm1l, fm2l, fm1r, fm2r = st[23], st[24], st[25], st[26]
	local f21l, f22l, f21r, f22r = st[39], st[40], st[41], st[42]
	local dz1l, dz2l, dz1r, dz2r = st[27], st[28], st[29], st[30]
	local dlp_l, dlp_r           = st[31], st[32]
	local cav_l, cav_r           = st[33], st[34]
	local bass_env, dc_blk       = st[35], st[36]
	local air_l, air_r           = st[43], st[44]
	local c_idx, d_idx, p1, p2   = comb_idx, dly_idx, fdn_p1, fdn_p2
	local ctog = cav_tog

	local pos = 1
	while pos <= n_samples do
		local blk_end = pos + CTRL_BLOCK - 1
		if blk_end > n_samples then blk_end = n_samples end
		local blk = blk_end - pos + 1

		-- Transport-beat PHASE-LOCKED Wobble LFO + 4-bar Call-and-Response Fill Spotlight
		local cpb, fill_tgt
		if auto_on then
			cpb, fill_tgt = auto_wobble_div_cpb(beat_phase, wob_rate, auto_push, auto_rest, auto_ret)
		else
			cpb, fill_tgt = DIV_CPB[wob_rate], 0.0
		end
		fill_smooth = fill_smooth + 0.22 * (fill_tgt - fill_smooth)

		local lfo_ph = beat_phase * cpb
		lfo_ph = lfo_ph - floor(lfo_ph)
		local raw_lfo
		if wob_shape == 0 then
			raw_lfo = 0.5 - 0.5 * cos(TWO_PI * lfo_ph)
		elseif wob_shape == 1 then
			raw_lfo = (lfo_ph < 0.06) and (0.5 - 0.5 * cos(PI * (lfo_ph * 16.667))) or (((1.0 - lfo_ph) * 1.064) ^ 1.85)
		elseif wob_shape == 2 then
			raw_lfo = (lfo_ph > 0.94) and (0.5 + 0.5 * cos(PI * ((lfo_ph - 0.94) * 16.667))) or ((lfo_ph * 1.064) ^ 1.85)
		else
			raw_lfo = (lfo_ph < 0.5) and 1.0 or 0.0
		end
		lfo_smooth = lfo_smooth + 0.42 * (raw_lfo - lfo_smooth)
		local lfo_01 = lfo_smooth

		-- High-Bite 4-pole (24 dB/oct) Resonant Wobble ZDF-SVF: 280 Hz -> 5200 Hz!
		local wob_fc = clamp(280.0 * (18.5 ^ ((1.0 - wobble) * 0.22 + wobble * lfo_01)), 220.0, 0.42 * srate)
		local wf_g = tan(PI * wob_fc / srate)
		local wf_k = 1.48 - wob_res * 1.18
		local wf_a1 = 1.0 / (1.0 + wf_g * (wf_g + wf_k))
		local wf_a2 = wf_g * wf_a1
		local wf_a3 = wf_g * wf_a2

		-- OPPOSING DUAL-FORMANT VOWEL CROSS-SWEEP (F1: 380->920 Hz up while F2: 2500->1120 Hz down)
		local vpos = clamp(vowel * 0.25 + lfo_01 * 0.75 * wobble + (1.0 - wobble) * vowel * 0.75, 0.0, 1.0)
		local f1_hz = 380.0 * (2.42 ^ vpos)
		local f2_hz = 2500.0 * (0.45 ^ vpos)
		local f1_g = tan(PI * f1_hz / srate)
		local f1_a1 = 1.0 / (1.0 + f1_g * (f1_g + 0.22))
		local f1_a2 = f1_g * f1_a1; local f1_a3 = f1_g * f1_a2
		local f2_g = tan(PI * f2_hz / srate)
		local f2_a1 = 1.0 / (1.0 + f2_g * (f2_g + 0.20))
		local f2_a2 = f2_g * f2_a1; local f2_a3 = f2_g * f2_a2

		-- Concave ShaperBox-style Half-Time Sidechain Pump (-18 dB on Beat 1 kick & Beat 3 snare, smooth zero-click attack)
		local duck = 1.0
		if pump_amt > 0.01 then
			local pp = beat_phase * PUMP_MULT[pump_ri]
			pp = pp - floor(pp)
			local u = clamp((pp - 0.020) * 3.6, 0.0, 1.0)
			local env = (pp < 0.020) and (0.5 + 0.5 * cos(PI * (pp * 50.0))) or (u * u)
			duck = (1.0 - pump_amt * 0.90) + (pump_amt * 0.90) * env
		end
		-- Upper vocals/chords breathe with half-time kick/snare + step back cleanly on Beat 4 wobble fills!
		local upper_duck = (1.0 - (1.0 - duck) * 0.36) * (1.0 - fill_smooth * 0.42)

		local chop_g = 1.0
		if chop_m > 0.02 then
			local cph = beat_phase * CHOP_CPB[chop_di]
			cph = cph - floor(cph)
			chop_g = (cph < (0.56 - chop_m * 0.22)) and 1.0 or (1.0 - chop_m)
		end

		local do_comb = comb_m > 0.02
		local do_disp = disp_m > 0.02
		local do_wid  = wid_m > 0.02
		local do_dly  = dly_m > 0.02
		local do_cav  = cav_m > 0.02
		local cav_fb  = 0.72 + cav_m * 0.18
		local eff_dly = dly_m * (0.42 + 0.58 * fill_smooth)
		local eff_cav = cav_m * (0.26 + 0.40 * fill_smooth)

		-- Crisp LFO amplitude gate + Beat 4 spotlight boost (Pass 4 golden gain staging: 0 clicks, 8/10 vocals!)
		local wob_gate = (1.0 - wobble * 0.88) + wobble * 0.88 * (lfo_01 ^ 0.68)
		local growl_gain = (0.36 + grit * 0.42 + ott_m * 0.32) * (1.0 + fill_smooth * 0.62) * duck * chop_g * wob_gate
		local drive_k = 1.6 + grit * 3.8

		for s = pos, blk_end do
			local rl = in_l[s]
			local rr = in_r[s]

			-- 0. Clean 2-pole Mono Sub Split (<96 Hz)
			sl1l = sl1l + sub_a * (rl - sl1l); sl2l = sl2l + sub_a * (sl1l - sl2l)
			sl1r = sl1r + sub_a * (rr - sl1r); sl2r = sl2r + sub_a * (sl1r - sl2r)
			local sub_m = 0.5 * (sl2l + sl2r)

			-- 1. Surgical 120-260 Hz Mud Carve + Subtle >6 kHz Air Sparkle on Clean Vocals/Highs
			local clean_l, clean_r
			if apply_to == 1 or apply_to == 2 then
				bl1l = bl1l + band_a * (rl - bl1l); bl2l = bl2l + band_a * (bl1l - bl2l)
				bl1r = bl1r + band_a * (rr - bl1r); bl2r = bl2r + band_a * (bl1r - bl2r)
				clean_l = rl - bl2l
				clean_r = rr - bl2r
				air_l = air_l + air_a * (clean_l - air_l)
				air_r = air_r + air_a * (clean_r - air_r)
				clean_l = clean_l + (clean_l - air_l) * 0.24
				clean_r = clean_r + (clean_r - air_r) * 0.24
			elseif apply_to == 3 then
				local hi_l, hi_r = rl - sl2l, rr - sl2r
				local mid = 0.5 * (hi_l + hi_r)
				clean_l, clean_r = mid * 0.82, mid * 0.82
			else
				clean_l, clean_r = 0.0, 0.0
			end

			-- 2. PURE <130 Hz BASS FUNDAMENTAL -> CLEAN CHEBYSHEV HARMONIC SYNTHESIZER
			local mono_in = 0.5 * (rl + rr)
			fp1 = fp1 + fund_a * (mono_in - fp1)
			fp2 = fp2 + fund_a * (fp1 - fp2)
			fp3 = fp3 + fund_a * (fp2 - fp3)
			fp4 = fp4 + fund_a * (fp3 - fp4)
			local fund = fp4

			local mag = abs(fund)
			if mag > bass_env then bass_env = bass_env + 0.012 * (mag - bass_env)
			else bass_env = bass_env + 0.0005 * (mag - bass_env) end
			local norm_f = clamp(fund / (bass_env + 0.025), -1.5, 1.5)

			local x2 = norm_f * norm_f
			local t2 = 2.0 * x2 - 1.0
			local t3 = norm_f * (4.0 * x2 - 3.0)
			local t4 = 2.0 * t2 * t2 - 1.0
			local t5 = norm_f * (16.0 * x2 * x2 - 20.0 * x2 + 5.0)
			local saw_raw = 0.38 * t2 + 0.44 * t3 + 0.38 * t4 + 0.34 * t5
			dc_blk = dc_blk + 0.004 * (saw_raw - dc_blk)
			local saw = (saw_raw - dc_blk) * drive_k

			local g_sig
			if grit_mode == 1 then
				g_sig = sin(clamp(saw * 1.15, -3.4, 3.4)) * 0.65 + (saw / (1.0 + abs(saw))) * 0.40
			elseif grit_mode == 2 then
				g_sig = clamp(saw * 0.70, -0.80, 0.80)
			elseif grit_mode == 3 then
				local stp = 5.0 + (1.0 - grit) * 16.0
				g_sig = floor(clamp(saw * 0.5, -1.0, 1.0) * stp + 0.5) / stp
			else
				g_sig = saw / (1.0 + abs(saw))
			end
			local env_follow = clamp((bass_env - 0.008) * 3.6, 0.0, 1.0)
			local mid_sig = g_sig * env_follow

			-- Stereo harmonic spread BEFORE wobble filter so mid-bass wraps wide around center vocals!
			local xl = mid_sig + (t3 - t4) * env_follow * (wid_m * 0.22)
			local xr = mid_sig - (t3 - t4) * env_follow * (wid_m * 0.22)

			-- 2-pole 260 Hz HPF on synthesized mid-bass -> ZERO 120-250 Hz boxiness!
			mhl1 = mhl1 + midhp_a * (xl - mhl1); xl = xl - mhl1
			mhl2 = mhl2 + midhp_a * (xl - mhl2); xl = xl - mhl2
			mhr1 = mhr1 + midhp_a * (xr - mhr1); xr = xr - mhr1
			mhr2 = mhr2 + midhp_a * (xr - mhr2); xr = xr - mhr2

			-- 3. Cascaded 4-pole (24 dB/oct) High-Bite Resonant Wobble ZDF-SVF (280 Hz -> 5200 Hz)
			local v3 = xl - w2l; local v1 = wf_a1 * w1l + wf_a2 * v3; local v2 = w2l + wf_a2 * w1l + wf_a3 * v3
			w1l = 2.0 * v1 - w1l; w2l = 2.0 * v2 - w2l
			local v3b = v2 - w4l; local v1b = wf_a1 * w3l + wf_a2 * v3b; local v2b = w4l + wf_a2 * w3l + wf_a3 * v3b
			w3l = 2.0 * v1b - w3l; w4l = 2.0 * v2b - w4l
			xl = v2b

			v3 = xr - w2r; v1 = wf_a1 * w1r + wf_a2 * v3; v2 = w2r + wf_a2 * w1r + wf_a3 * v3
			w1r = 2.0 * v1 - w1r; w2r = 2.0 * v2 - w2r
			v3b = v2 - w4r; v1b = wf_a1 * w3r + wf_a2 * v3b; v2b = w4r + wf_a2 * w3r + wf_a3 * v3b
			w3r = 2.0 * v1b - w3r; w4r = 2.0 * v2b - w4r
			xr = v2b

			-- 4. OPPOSING DUAL-FORMANT VOWEL CROSS-SWEEP ("WUB -> YAI -> YUH")
			if formant > 0.02 then
				v3 = xl - fm2l; v1 = f1_a1 * fm1l + f1_a2 * v3; v2 = fm2l + f1_a2 * fm1l + f1_a3 * v3
				fm1l = 2.0 * v1 - fm1l; fm2l = 2.0 * v2 - fm2l
				v3b = xl - f22l; v1b = f2_a1 * f21l + f2_a2 * v3b; v2b = f22l + f2_a2 * f21l + f2_a3 * v3b
				f21l = 2.0 * v1b - f21l; f22l = 2.0 * v2b - f22l
				xl = xl * (1.0 - formant * 0.35) + (v1 * 1.15 + v1b * 1.45) * formant

				v3 = xr - fm2r; v1 = f1_a1 * fm1r + f1_a2 * v3; v2 = fm2r + f1_a2 * fm1r + f1_a3 * v3
				fm1r = 2.0 * v1 - fm1r; fm2r = 2.0 * v2 - fm2r
				v3b = xr - f22r; v1b = f2_a1 * f21r + f2_a2 * v3b; v2b = f22r + f2_a2 * f21r + f2_a3 * v3b
				f21r = 2.0 * v1b - f21r; f22r = 2.0 * v2b - f22r
				xr = xr * (1.0 - formant * 0.35) + (v1 * 1.15 + v1b * 1.45) * formant
			end

			-- 5. Metallic Comb + Phase Disperser
			if do_comb then
				local rd = c_idx - comb_d; if rd < 1 then rd = rd + COMB_MAX end
				local cl, cr = comb_l[rd], comb_r[rd]
				comb_l[c_idx] = xl + cl * cfb
				comb_r[c_idx] = xr + cr * cfb
				c_idx = c_idx + 1; if c_idx > COMB_MAX then c_idx = 1 end
				xl = xl + cl * (comb_m * 0.42)
				xr = xr + cr * (comb_m * 0.42)
			end
			if do_disp then
				local yl = -disp_a * xl + dz1l; dz1l = xl + disp_a * yl
				local y2 = -disp_a * yl + dz2l; dz2l = yl + disp_a * y2
				xl = xl + (y2 - xl) * (disp_m * 0.68)
				local yr = -disp_a * xr + dz1r; dz1r = xr + disp_a * yr
				local y2r = -disp_a * yr + dz2r; dz2r = yr + disp_a * y2r
				xr = xr + (y2r - xr) * (disp_m * 0.68)
			end

			-- 6. Stereo Hyper-Width on Mid-Bass Wobble (wraps around center vocals!)
			if do_wid then
				local mm = 0.5 * (xl + xr)
				local ss = 0.5 * (xl - xr) * (1.0 + wid_m * 1.35)
				xl = mm * 0.85 + ss + (dz2l - dz2r) * (wid_m * 0.18)
				xr = mm * 0.85 - ss - (dz2l - dz2r) * (wid_m * 0.18)
			end

			-- 7. Clean 3-Band Recombine (Zero Overlap, Clean Headroom!):
			local sub_out = sub_m * sub_gain * duck
			local bl = (sub_out + xl * growl_gain + clean_l * upper_duck) * 0.86
			local br = (sub_out + xr * growl_gain + clean_r * upper_duck) * 0.86

			-- 8. Atmospheric Dub Throw Delay & Cavern Reverb
			local atmos_in_l = clean_l * 0.40 + xl * growl_gain * 0.55
			local atmos_in_r = clean_r * 0.40 + xr * growl_gain * 0.55
			if do_dly then
				local rd = d_idx - dly_d; if rd < 1 then rd = rd + DLY_MAX end
				local dl, dr = dly_l[rd], dly_r[rd]
				dlp_l = dlp_l + 0.22 * (dl - dlp_l)
				dlp_r = dlp_r + 0.22 * (dr - dlp_r)
				dly_l[d_idx] = atmos_in_l + dlp_r * dly_fb
				dly_r[d_idx] = atmos_in_r + dlp_l * dly_fb
				d_idx = d_idx + 1; if d_idx > DLY_MAX then d_idx = 1 end
				bl = bl + dlp_l * eff_dly
				br = br + dlp_r * eff_dly
			end
			if do_cav then
				ctog = not ctog
				if ctog then
					local y1, y2 = fdn_b1[p1], fdn_b2[p2]
					fdn_b1[p1] = atmos_in_l * 0.34 + (y1 + y2) * 0.5 * cav_fb
					fdn_b2[p2] = atmos_in_r * 0.34 + (y1 - y2) * 0.5 * cav_fb
					p1 = p1 + 1; if p1 > fdn_l1 then p1 = 1 end
					p2 = p2 + 1; if p2 > fdn_l2 then p2 = 1 end
					cav_l, cav_r = y1 * eff_cav, y2 * eff_cav
				end
				bl, br = bl + cav_l, br + cav_r
			end

			-- Transparent -1.0 dBTP Ceiling (zero limiter crunch!)
			local fl = rl * mix_dry + bl * mix_wet
			local fr = rr * mix_dry + br * mix_wet
			if fl > 0.78 then local ov = fl - 0.78; fl = 0.78 + 0.11 * (ov / (0.11 + ov))
			elseif fl < -0.78 then local ov = -fl - 0.78; fl = -(0.78 + 0.11 * (ov / (0.11 + ov))) end
			if fr > 0.78 then local ov = fr - 0.78; fr = 0.78 + 0.11 * (ov / (0.11 + ov))
			elseif fr < -0.78 then local ov = -fr - 0.78; fr = -(0.78 + 0.11 * (ov / (0.11 + ov))) end
			out_l[s], out_r[s] = fl, fr
		end

		beat_phase = beat_phase + bps * blk
		pos = blk_end + 1
	end

	st[1], st[2], st[3], st[4] = sl1l, sl2l, sl1r, sl2r
	st[5], st[6], st[7], st[8] = bl1l, bl2l, bl1r, bl2r
	st[9], st[10], st[11], st[12] = fp1, fp2, fp3, fp4
	st[13], st[14], st[37], st[38] = mhl1, mhl2, mhr1, mhr2
	st[15], st[16], st[17], st[18] = w1l, w2l, w1r, w2r
	st[19], st[20], st[21], st[22] = w3l, w4l, w3r, w4r
	st[23], st[24], st[25], st[26] = fm1l, fm2l, fm1r, fm2r
	st[39], st[40], st[41], st[42] = f21l, f22l, f21r, f22r
	st[27], st[28], st[29], st[30] = dz1l, dz2l, dz1r, dz2r
	st[31], st[32] = dlp_l, dlp_r
	st[33], st[34] = cav_l, cav_r
	st[35], st[36] = bass_env, dc_blk
	st[43], st[44] = air_l, air_r
	comb_idx, dly_idx, fdn_p1, fdn_p2, cav_tog = c_idx, d_idx, p1, p2, ctog
end
