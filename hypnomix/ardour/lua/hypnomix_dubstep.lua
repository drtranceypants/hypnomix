ardour {
	["type"]        = "dsp",
	["name"]        = "HypnoMix Dubstep",
	["category"]    = "Effect",
	["license"]     = "MIT",
	["author"]      = "HypnoMix",
	["description"] = [[Low-CPU live Dubstep FX & sound-design rack for HypnoMix Studio:
Mono Sub Split + Sub Weight, Pre-Grit (Tube/Wavefold/Clip/Bitcrush),
Rhythmic Auto-Pump Wobble Filter (1/1 downbeats -> upbeat surge -> max division on last upbeat),
Dual Talking Formant Growl, Metallic Comb + Allpass Disperser, 3-Band OTT Squash,
Half-Time Sidechain Pump, Stutter Chop, Dub Throw Delay, 2x-downsampled Cavern Reverb & Soft Ceiling.]]
}

function dsp_ioconfig ()
	return { { audio_in = 2, audio_out = 2 } }
end

function dsp_options ()
	return { time_info = true }
end

function dsp_params ()
	return {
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
		{ ["type"] = "input", name = "Cavern Reverb",      min = 0.0,   max = 1.0,   default = 0.08 },
		{ ["type"] = "input", name = "Hyper Width",        min = 0.0,   max = 1.0,   default = 0.42 },
		{ ["type"] = "input", name = "Sub Weight",         min = 0.0,   max = 1.0,   default = 0.72 },
		{ ["type"] = "input", name = "Dry/Wet Mix",        min = 0.0,   max = 1.0,   default = 0.90 },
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
		{ ["type"] = "input", name = "Auto Last Upbeat",   min = 0.0,   max = 1.0,   default = 0.94 },
		{ ["type"] = "input", name = "Auto 1/1 Rest",      min = 0.0,   max = 0.85,  default = 0.18 },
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
local beat_phase, lfo_phase, lfo_smooth, chop_phase = 0.0, 0.0, 0.5, 0.0
local st = {
	0.0, 0.0,       -- 1,2: sub_lp_l, sub_lp_r
	0.0, 0.0,       -- 3,4: tgt_lp_l, tgt_lp_r
	0.0, 0.0, 0.0, 0.0, -- 5..8: wf_ic1_l, wf_ic2_l, wf_ic1_r, wf_ic2_r
	0.0, 0.0, 0.0, 0.0, -- 9..12: fm1_ic1_l, fm1_ic2_l, fm1_ic1_r, fm1_ic2_r
	0.0, 0.0, 0.0, 0.0, -- 13..16: disp_z1_l, disp_z2_l, disp_z1_r, disp_z2_r
	0.0, 0.0, 0.0, 0.0, -- 17..20: ott_lo_l, ott_lo_r, ott_hi_l, ott_hi_r
	0.05, 0.05, 0.05,   -- 21..23: ott_env_lo, ott_env_mid, ott_env_hi
	0.0, 0.0,       -- 24,25: dly_lp_l, dly_lp_r
	0.0, 0.0,       -- 26,27: cav_out_l, cav_out_r
}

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

local function auto_wobble_div_cpb (beat, base_idx, last_upbeat_push, rest_prob, ret_mode)
	local bar_beat = beat - math.floor(beat * 0.25) * 4.0
	local cycle_beats = (ret_mode >= 0.5) and 4.0 or 2.0
	local cyc_idx = math.floor(beat / cycle_beats)
	local ph = (beat - cyc_idx * cycle_beats) / cycle_beats
	if ph < 0.22 then return DIV_CPB[1] end
	if bar_beat >= 3.0 and bar_beat < 3.92 and last_upbeat_push > 0.05 then
		local surge = (bar_beat - 3.0) * 1.087
		local target_idx = math.floor(5.0 + surge * last_upbeat_push * 3.0 + 0.5)
		if target_idx < base_idx then target_idx = base_idx end
		if target_idx > 8 then target_idx = 8 end
		return DIV_CPB[target_idx]
	end
	local h1 = math.abs(math.sin(cyc_idx * 127.1 + 311.7) * 43758.5453)
	h1 = h1 - math.floor(h1)
	if h1 < rest_prob or ph > 0.92 then return DIV_CPB[1] end
	local u = (ph - 0.22) * 1.42857
	local curve = math.sin(u * PI)
	local max_idx = math.min(8, math.max(base_idx, math.floor(4.0 + last_upbeat_push * 3.2)))
	local idx = math.floor(1.0 + curve * (max_idx - 1.0) + 0.5)
	if idx < 1 then idx = 1 elseif idx > 8 then idx = 8 end
	return DIV_CPB[idx]
end

function dsp_init (rate)
	srate = (rate and rate > 0) and rate or 48000.0
	beat_phase, lfo_phase, lfo_smooth, chop_phase = 0.0, 0.0, 0.5, 0.0
	for i = 1, 27 do st[i] = (i >= 21 and i <= 23) and 0.05 or 0.0 end
	COMB_MAX = math.max(2048, math.ceil(srate / 30.0) + 32)
	DLY_MAX  = math.max(96000, math.ceil(srate * 2.0) + 32)
	fdn_l1 = math.floor(1487 * (srate / 48000.0) + 0.5)
	fdn_l2 = math.floor(2399 * (srate / 48000.0) + 0.5)
	FDN_MAX = fdn_l2 + 32
	local total = 2 * COMB_MAX + 2 * DLY_MAX + 2 * FDN_MAX
	cmem = ARDOUR.DSP.DspShm(total)
	cmem:clear()
	local off = 0
	comb_l = cmem:to_float(off):array(); off = off + COMB_MAX
	comb_r = cmem:to_float(off):array(); off = off + COMB_MAX
	dly_l  = cmem:to_float(off):array(); off = off + DLY_MAX
	dly_r  = cmem:to_float(off):array(); off = off + DLY_MAX
	fdn_b1 = cmem:to_float(off):array(); off = off + FDN_MAX
	fdn_b2 = cmem:to_float(off):array(); off = off + FDN_MAX
	comb_idx, dly_idx, fdn_p1, fdn_p2 = 1, 1, 1, 1
	cav_tog = false
end

function dsp_run (ins, outs, n_samples)
	if n_samples <= 0 then return end
	local ctrl = CtrlPorts:array()
	local in_l = ins[1]:array()
	local in_r = (ins[2] and ins[2]:array()) or in_l
	local out_l = outs[1]:array()
	local out_r = (outs[2] and outs[2]:array()) or out_l

	local mix_wet = clamp(ctrl[16] or 0.90, 0.0, 1.0)
	if mix_wet < 0.002 then
		for i = 1, n_samples do out_l[i] = in_l[i]; out_r[i] = in_r[i] end
		return
	end
	local mix_dry = 1.0 - mix_wet

	local sin, cos, tan, abs, floor = math.sin, math.cos, math.tan, math.abs, math.floor
	local wobble    = clamp(ctrl[1]  or 0.78, 0.0, 1.0)
	local wob_rate  = floor(clamp(ctrl[2]  or 4, 0, 7) + 0.5) + 1
	local wob_res   = clamp(ctrl[3]  or 0.72, 0.0, 1.0)
	local formant   = clamp(ctrl[4]  or 0.68, 0.0, 1.0)
	local vowel     = clamp(ctrl[5]  or 0.52, 0.0, 1.0)
	local grit      = clamp(ctrl[6]  or 0.62, 0.0, 1.0)
	local comb_m    = clamp(ctrl[7]  or 0.08, 0.0, 1.0)
	local disp_m    = clamp(ctrl[8]  or 0.42, 0.0, 1.0)
	local ott_m     = clamp(ctrl[9]  or 0.66, 0.0, 1.0)
	local pump_amt  = clamp(ctrl[10] or 0.64, 0.0, 1.0)
	local chop_m    = clamp(ctrl[11] or 0.00, 0.0, 1.0)
	local dly_m     = clamp(ctrl[12] or 0.16, 0.0, 1.0)
	local cav_m     = clamp(ctrl[13] or 0.08, 0.0, 1.0)
	local wid_m     = clamp(ctrl[14] or 0.42, 0.0, 1.0)
	local sub_wt    = clamp(ctrl[15] or 0.72, 0.0, 1.0)

	local sub_hz    = clamp(ctrl[17] or 105.0, 70.0, 200.0)
	local apply_to  = floor(clamp(ctrl[18] or 0, 0, 3) + 0.5)
	local wob_shape = floor(clamp(ctrl[19] or 1, 0, 3) + 0.5)
	local grit_mode = floor(clamp(ctrl[20] or 1, 0, 3) + 0.5)
	local comb_hz   = clamp(ctrl[21] or 215.0, 45.0, 420.0)
	local pump_ri   = floor(clamp(ctrl[22] or 0, 0, 2) + 0.5) + 1
	local chop_di   = floor(clamp(ctrl[23] or 2, 0, 3) + 0.5) + 1
	local dly_di    = floor(clamp(ctrl[24] or 1, 0, 3) + 0.5) + 1
	local dly_fb    = clamp(ctrl[25] or 0.44, 0.0, 0.88)
	local bpm       = clamp(ctrl[26] or 140.0, 60.0, 220.0)
	local auto_on   = (ctrl[27] or 1) >= 0.5
	local auto_push = clamp(ctrl[28] or 0.94, 0.0, 1.0)
	local auto_rest = clamp(ctrl[29] or 0.18, 0.0, 0.85)
	local auto_ret  = ctrl[30] or 0

	if time ~= nil then
		if time.tempo ~= nil and time.tempo >= 40.0 and time.tempo <= 240.0 then bpm = time.tempo end
		if time.beat ~= nil and time.beat_end ~= nil and time.beat_end > time.beat then beat_phase = time.beat end
	end

	local bps = bpm / (60.0 * srate)
	local sub_a = 1.0 - math.exp(-TWO_PI * sub_hz / srate)
	local tgt_a = 1.0 - math.exp(-TWO_PI * ((apply_to == 1) and 2500.0 or 1200.0) / srate)
	local ott_lo_a = 1.0 - math.exp(-TWO_PI * 200.0 / srate)
	local ott_hi_a = 1.0 - math.exp(-TWO_PI * 2600.0 / srate)
	local comb_d = floor(clamp(srate / comb_hz, 16.0, COMB_MAX - 4.0))
	local dly_d  = floor(clamp((60.0 / bpm) * DLY_BEATS[dly_di] * srate, 64.0, DLY_MAX - 4.0))
	local drive_g = 1.0 + grit * 7.0
	local drive_trim = 1.0 / (1.0 + grit * 0.70)
	local sub_gain = 1.0 + sub_wt * 1.40
	local disp_a = 0.35 + disp_m * 0.50
	local wid_mul = 1.0 + wid_m * 1.15
	local cfb = 0.22 + comb_m * 0.55

	-- Hoist ALL state into fast Lua local registers
	local sl_l, sl_r = st[1], st[2]
	local tl_l, tl_r = st[3], st[4]
	local wf1l, wf2l, wf1r, wf2r = st[5], st[6], st[7], st[8]
	local fm1l, fm2l, fm1r, fm2r = st[9], st[10], st[11], st[12]
	local dz1l, dz2l, dz1r, dz2r = st[13], st[14], st[15], st[16]
	local olo_l, olo_r, ohi_l, ohi_r = st[17], st[18], st[19], st[20]
	local oel, oem, oeh = st[21], st[22], st[23]
	local dlp_l, dlp_r = st[24], st[25]
	local cav_l, cav_r = st[26], st[27]
	local c_idx, d_idx, p1, p2 = comb_idx, dly_idx, fdn_p1, fdn_p2
	local ctog = cav_tog

	local pos = 1
	while pos <= n_samples do
		local blk_end = pos + CTRL_BLOCK - 1
		if blk_end > n_samples then blk_end = n_samples end
		local blk = blk_end - pos + 1

		-- Rhythmic Wobble LFO
		local cpb = auto_on and auto_wobble_div_cpb(beat_phase, wob_rate, auto_push, auto_rest, auto_ret) or DIV_CPB[wob_rate]
		lfo_phase = lfo_phase + bps * blk * cpb
		lfo_phase = lfo_phase - floor(lfo_phase)
		local raw_lfo
		if wob_shape == 0 then raw_lfo = 0.5 - 0.5 * cos(TWO_PI * lfo_phase)
		elseif wob_shape == 1 then raw_lfo = (lfo_phase < 0.06) and (0.5 - 0.5 * cos(PI * (lfo_phase * 16.666))) or (((1.0 - lfo_phase) * 1.0638) ^ 2)
		elseif wob_shape == 2 then raw_lfo = (lfo_phase > 0.94) and (0.5 + 0.5 * cos(PI * ((lfo_phase - 0.94) * 16.666))) or ((lfo_phase * 1.0638) ^ 2)
		else raw_lfo = (lfo_phase < 0.5) and 1.0 or 0.0 end
		lfo_smooth = lfo_smooth + 0.38 * (raw_lfo - lfo_smooth)
		local lfo_01 = lfo_smooth

		-- Single-stage high-Q ZDF-SVF wobble filter (2x faster than 2-stage)
		local wob_fc = clamp(95.0 * (68.0 ^ ((1.0 - wobble) + wobble * lfo_01)), 80.0, 0.42 * srate)
		local wf_g = tan(PI * wob_fc / srate)
		local wf_k = 1.65 - wob_res * 1.38
		local wf_a1 = 1.0 / (1.0 + wf_g * (wf_g + wf_k))
		local wf_a2 = wf_g * wf_a1
		local wf_a3 = wf_g * wf_a2

		-- Talking formant bandpass (sweeps F1/F2 hybrid center)
		local vpos = clamp(vowel * 0.45 + lfo_01 * 0.55 * wobble + (1.0 - wobble) * vowel * 0.55, 0.0, 1.0)
		local fm_hz = 320.0 * (5.2 ^ vpos)
		local fm_g = tan(PI * clamp(fm_hz, 160.0, 0.40 * srate) / srate)
		local fm_a1 = 1.0 / (1.0 + fm_g * (fm_g + 0.24))
		local fm_a2 = fm_g * fm_a1
		local fm_a3 = fm_g * fm_a2

		-- Half-time pump + chop gain
		local duck = 1.0
		if pump_amt > 0.01 then
			local pp = beat_phase * PUMP_MULT[pump_ri]
			pp = pp - floor(pp)
			local env = (pp < 0.015) and (0.5 + 0.5 * cos(PI * (pp * 66.66))) or (0.5 - 0.5 * cos(PI * clamp((pp - 0.015) * 3.57, 0.0, 1.0)))
			duck = (1.0 - pump_amt * 0.86) + (pump_amt * 0.86) * env
		end
		local chop_g = 1.0
		if chop_m > 0.02 then
			chop_phase = chop_phase + bps * blk * CHOP_CPB[chop_di]
			chop_phase = chop_phase - floor(chop_phase)
			chop_g = (chop_phase < (0.62 - chop_m * 0.22)) and 1.0 or (1.0 - chop_m)
		end
		local bus_duck = duck * chop_g
		local sub_duck = 0.38 + 0.62 * duck

		-- OTT block gains
		local ogl, ogm, ogh = 1.0, 1.0, 1.0
		if ott_m > 0.02 then
			local rl = 0.22 / (oel < 0.001 and 0.001 or oel)
			local rm = 0.18 / (oem < 0.001 and 0.001 or oem)
			local rh = 0.14 / (oeh < 0.001 and 0.001 or oeh)
			ogl = 1.0 + ott_m * (clamp(rl > 1.0 and (rl ^ 0.34) or (rl ^ 0.55), 0.32, 2.8) - 1.0)
			ogm = 1.0 + ott_m * (clamp(rm > 1.0 and (rm ^ 0.38) or (rm ^ 0.60), 0.32, 2.8) - 1.0) * 0.94
			ogh = 1.0 + ott_m * (clamp(rh > 1.0 and (rh ^ 0.36) or (rh ^ 0.52), 0.32, 2.8) - 1.0) * 1.08
		end

		local do_grit = grit > 0.02
		local do_wob  = wobble > 0.02
		local do_form = formant > 0.02
		local do_comb = comb_m > 0.02
		local do_disp = disp_m > 0.02
		local do_ott  = ott_m > 0.02
		local do_wid  = wid_m > 0.02
		local do_dly  = dly_m > 0.02
		local do_cav  = cav_m > 0.02
		local cav_fb  = 0.72 + cav_m * 0.20

		for s = pos, blk_end do
			local rl = in_l[s]
			local rr = in_r[s]

			-- 0. Mono Sub Split
			sl_l = sl_l + sub_a * (rl - sl_l)
			sl_r = sl_r + sub_a * (rr - sl_r)
			local sub_m = 0.5 * (sl_l + sl_r)
			local pl = rl - sl_l
			local pr = rr - sl_r
			local kl, kr = 0.0, 0.0
			if apply_to == 1 or apply_to == 2 then
				tl_l = tl_l + tgt_a * (pl - tl_l)
				tl_r = tl_r + tgt_a * (pr - tl_r)
				kl, kr = pl - tl_l, pr - tl_r
				pl, pr = tl_l, tl_r
			end

			-- 1. Pre-Grit
			if do_grit then
				local gl, gr = pl * drive_g, pr * drive_g
				if grit_mode == 1 then
					gl = sin(gl > 3.14 and 3.14 or (gl < -3.14 and -3.14 or gl)) * drive_trim * 1.15
					gr = sin(gr > 3.14 and 3.14 or (gr < -3.14 and -3.14 or gr)) * drive_trim * 1.15
				elseif grit_mode == 2 then
					gl = (gl > 0.78 and 0.78 or (gl < -0.78 and -0.78 or gl)) * drive_trim * 1.2
					gr = (gr > 0.78 and 0.78 or (gr < -0.78 and -0.78 or gr)) * drive_trim * 1.2
				else
					local x2l = gl * gl; gl = (gl > 3.0 and 1.0 or (gl < -3.0 and -1.0 or (gl * (27.0 + x2l) / (27.0 + 9.0 * x2l)))) * drive_trim
					local x2r = gr * gr; gr = (gr > 3.0 and 1.0 or (gr < -3.0 and -1.0 or (gr * (27.0 + x2r) / (27.0 + 9.0 * x2r)))) * drive_trim
				end
				pl = pl + grit * 0.85 * (gl - pl)
				pr = pr + grit * 0.85 * (gr - pr)
			end

			-- 2. Wobble ZDF-SVF
			if do_wob then
				local v3l = pl - wf2l; local v1l = wf_a1 * wf1l + wf_a2 * v3l; local v2l = wf2l + wf_a2 * wf1l + wf_a3 * v3l
				wf1l = 2.0 * v1l - wf1l; wf2l = 2.0 * v2l - wf2l
				local v3r = pr - wf2r; local v1r = wf_a1 * wf1r + wf_a2 * v3r; local v2r = wf2r + wf_a2 * wf1r + wf_a3 * v3r
				wf1r = 2.0 * v1r - wf1r; wf2r = 2.0 * v2r - wf2r
				pl = pl + wobble * (v2l - pl)
				pr = pr + wobble * (v2r - pr)
			end

			-- 3. Talking Formant Growl
			if do_form then
				local u3l = pl - fm2l; local u1l = fm_a1 * fm1l + fm_a2 * u3l; local u2l = fm2l + fm_a2 * fm1l + fm_a3 * u3l
				fm1l = 2.0 * u1l - fm1l; fm2l = 2.0 * u2l - fm2l
				local u3r = pr - fm2r; local u1r = fm_a1 * fm1r + fm_a2 * u3r; local u2r = fm2r + fm_a2 * fm1r + fm_a3 * u3r
				fm1r = 2.0 * u1r - fm1r; fm2r = 2.0 * u2r - fm2r
				pl = pl * (1.0 - formant * 0.55) + u1l * (formant * 1.45)
				pr = pr * (1.0 - formant * 0.55) + u1r * (formant * 1.45)
			end

			-- 4. Metallic Comb + 2-Stage Disperser
			if do_comb then
				local ri = c_idx - comb_d; if ri < 1 then ri = ri + COMB_MAX end
				local cl, cr = comb_l[ri], comb_r[ri]
				local wl, wr = pl + cl * cfb, pr + cr * cfb
				if wl > 1.0 then wl = 1.0 elseif wl < -1.0 then wl = -1.0 end
				if wr > 1.0 then wr = 1.0 elseif wr < -1.0 then wr = -1.0 end
				comb_l[c_idx], comb_r[c_idx] = wl, wr
				c_idx = c_idx + 1; if c_idx > COMB_MAX then c_idx = 1 end
				pl = pl + comb_m * 0.65 * (cl - pl)
				pr = pr + comb_m * 0.65 * (cr - pr)
			end
			if do_disp then
				local y1l = -disp_a * pl + dz1l; dz1l = pl + disp_a * y1l
				local y2l = -disp_a * y1l + dz2l; dz2l = y1l + disp_a * y2l
				local y1r = -disp_a * pr + dz1r; dz1r = pr + disp_a * y1r
				local y2r = -disp_a * y1r + dz2r; dz2r = y1r + disp_a * y2r
				pl = pl + disp_m * 0.62 * (y2l - pl)
				pr = pr + disp_m * 0.62 * (y2r - pr)
			end

			-- 5. OTT 3-Band Squash
			if do_ott then
				olo_l = olo_l + ott_lo_a * (pl - olo_l); olo_r = olo_r + ott_lo_a * (pr - olo_r)
				ohi_l = ohi_l + ott_hi_a * (pl - ohi_l); ohi_r = ohi_r + ott_hi_a * (pr - ohi_r)
				local ml, mr = ohi_l - olo_l, ohi_r - olo_r
				local hl, hr = pl - ohi_l, pr - ohi_r
				oel = oel + 0.002 * (0.5 * (abs(olo_l) + abs(olo_r)) - oel)
				oem = oem + 0.002 * (0.5 * (abs(ml) + abs(mr)) - oem)
				oeh = oeh + 0.002 * (0.5 * (abs(hl) + abs(hr)) - oeh)
				pl = olo_l * ogl + ml * ogm + hl * ogh
				pr = olo_r * ogl + mr * ogm + hr * ogh
			end

			pl, pr = pl + kl, pr + kr
			if do_wid then
				local m = 0.5 * (pl + pr); local sd = 0.5 * (pl - pr) * wid_mul
				pl, pr = m + sd, m - sd
			end

			local sub_out = sub_m * sub_gain
			if sub_out > 0.92 then sub_out = 0.92 elseif sub_out < -0.92 then sub_out = -0.92 end
			local bl = pl * bus_duck + sub_out * sub_duck
			local br = pr * bus_duck + sub_out * sub_duck

			-- 6. Dub Throw Delay
			if do_dly then
				local di = d_idx - dly_d; if di < 1 then di = di + DLY_MAX end
				local dl, dr = dly_l[di], dly_r[di]
				dlp_l = dlp_l + 0.35 * (dl - dlp_l)
				dlp_r = dlp_r + 0.35 * (dr - dlp_r)
				local wl, wr = pl * 0.6 + dlp_r * dly_fb, pr * 0.6 + dlp_l * dly_fb
				if wl > 1.0 then wl = 1.0 elseif wl < -1.0 then wl = -1.0 end
				if wr > 1.0 then wr = 1.0 elseif wr < -1.0 then wr = -1.0 end
				dly_l[d_idx], dly_r[d_idx] = wl, wr
				d_idx = d_idx + 1; if d_idx > DLY_MAX then d_idx = 1 end
				bl = bl + dlp_l * dly_m * 0.70
				br = br + dlp_r * dly_m * 0.70
			end

			-- 7. 2x-Downsampled Cavern Reverb
			if do_cav then
				ctog = not ctog
				if ctog then
					local y1, y2 = fdn_b1[p1], fdn_b2[p2]
					fdn_b1[p1] = pl * 0.45 + (y1 + y2) * 0.5 * cav_fb
					fdn_b2[p2] = pr * 0.45 + (y1 - y2) * 0.5 * cav_fb
					p1 = p1 + 1; if p1 > fdn_l1 then p1 = 1 end
					p2 = p2 + 1; if p2 > fdn_l2 then p2 = 1 end
					cav_l, cav_r = y1 * 0.42 * cav_m, y2 * 0.42 * cav_m
				end
				bl, br = bl + cav_l, br + cav_r
			end

			-- Soft Ceiling
			local fl = rl * mix_dry + bl * mix_wet
			local fr = rr * mix_dry + br * mix_wet
			if fl > 0.78 then local ov = fl - 0.78; fl = 0.78 + 0.18 * (ov / (0.18 + ov))
			elseif fl < -0.78 then local ov = -fl - 0.78; fl = -(0.78 + 0.18 * (ov / (0.18 + ov))) end
			if fr > 0.78 then local ov = fr - 0.78; fr = 0.78 + 0.18 * (ov / (0.18 + ov))
			elseif fr < -0.78 then local ov = -fr - 0.78; fr = -(0.78 + 0.18 * (ov / (0.18 + ov))) end
			out_l[s], out_r[s] = fl, fr
		end

		beat_phase = beat_phase + bps * blk
		pos = blk_end + 1
	end

	-- Write back registers once per buffer
	st[1], st[2], st[3], st[4] = sl_l, sl_r, tl_l, tl_r
	st[5], st[6], st[7], st[8] = wf1l, wf2l, wf1r, wf2r
	st[9], st[10], st[11], st[12] = fm1l, fm2l, fm1r, fm2r
	st[13], st[14], st[15], st[16] = dz1l, dz2l, dz1r, dz2r
	st[17], st[18], st[19], st[20] = olo_l, olo_r, ohi_l, ohi_r
	st[21], st[22], st[23] = oel, oem, oeh
	st[24], st[25], st[26], st[27] = dlp_l, dlp_r, cav_l, cav_r
	comb_idx, dly_idx, fdn_p1, fdn_p2, cav_tog = c_idx, d_idx, p1, p2, ctog
end
