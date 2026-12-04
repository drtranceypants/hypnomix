ardour {
	["type"]        = "dsp",
	["name"]        = "HypnoMix Dubstep",
	["category"]    = "Effect",
	["license"]     = "MIT",
	["author"]      = "HypnoMix",
	["description"] = [[Musical, vocal-safe live Dubstep FX rack for HypnoMix Studio:
3-way crossover (Clean Mono Sub <95 Hz, Bass+Drums Wobble Band 95-420 Hz, Clean Vocals/Instruments >420 Hz),
transport-beat phase-locked rhythmic wobble LFO with 4/8-bar call-and-response evolution (1/1 downbeats -> upbeat surge -> 1/8T/1/16 turnarounds),
warm tube bass grit, subtle formant growl, half-time groove pump, and atmospheric dub throw delay + cavern reverb.]]
}

function dsp_ioconfig ()
	return { { audio_in = 2, audio_out = 2 } }
end

function dsp_options ()
	return { time_info = true }
end

function dsp_params ()
	return {
		{ ["type"] = "input", name = "Wobble Depth",       min = 0.0,   max = 1.0,   default = 0.72 },
		{ ["type"] = "input", name = "Wobble Rate",        min = 0,     max = 7,     default = 4,     enum = true,
		  scalepoints = { ["1/1"] = 0, ["1/2"] = 1, ["1/4"] = 2, ["1/4T"] = 3, ["1/8"] = 4, ["1/8T"] = 5, ["1/16"] = 6, ["1/16T"] = 7 } },
		{ ["type"] = "input", name = "Wobble Resonance",   min = 0.0,   max = 1.0,   default = 0.48 },
		{ ["type"] = "input", name = "Formant Growl",      min = 0.0,   max = 1.0,   default = 0.24 },
		{ ["type"] = "input", name = "Vowel Morph",        min = 0.0,   max = 1.0,   default = 0.45 },
		{ ["type"] = "input", name = "Pre-Grit / Crunch",  min = 0.0,   max = 1.0,   default = 0.22 },
		{ ["type"] = "input", name = "Metallic Comb",      min = 0.0,   max = 1.0,   default = 0.00 },
		{ ["type"] = "input", name = "Phase Disperser",    min = 0.0,   max = 1.0,   default = 0.20 },
		{ ["type"] = "input", name = "OTT Squash",         min = 0.0,   max = 1.0,   default = 0.16 },
		{ ["type"] = "input", name = "Half-Time Pump",     min = 0.0,   max = 1.0,   default = 0.44 },
		{ ["type"] = "input", name = "Dubstep Chop",       min = 0.0,   max = 1.0,   default = 0.00 },
		{ ["type"] = "input", name = "Dub Throw Delay",    min = 0.0,   max = 1.0,   default = 0.14 },
		{ ["type"] = "input", name = "Cavern Reverb",      min = 0.0,   max = 1.0,   default = 0.06 },
		{ ["type"] = "input", name = "Hyper Width",        min = 0.0,   max = 1.0,   default = 0.24 },
		{ ["type"] = "input", name = "Sub Weight",         min = 0.0,   max = 1.0,   default = 0.38 },
		{ ["type"] = "input", name = "Dry/Wet Mix",        min = 0.0,   max = 1.0,   default = 0.85 },
		{ ["type"] = "input", name = "Sub Split Hz",       min = 70.0,  max = 180.0, default = 95.0,  unit = "Hz" },
		{ ["type"] = "input", name = "Apply To",           min = 0,     max = 3,     default = 1,     enum = true,
		  scalepoints = { ["Full Mix"] = 0, ["Bass + Drums (<400Hz)"] = 1, ["Bass Only (<250Hz)"] = 2, ["No Vocals (Mid-Scoop)"] = 3 } },
		{ ["type"] = "input", name = "Wobble Shape",       min = 0,     max = 3,     default = 1,     enum = true,
		  scalepoints = { ["Sine (Deep Wub)"] = 0, ["Saw-Down (Snap)"] = 1, ["Ramp-Up (Yuh)"] = 2, ["Square"] = 3 } },
		{ ["type"] = "input", name = "Grit Mode",          min = 0,     max = 3,     default = 0,     enum = true,
		  scalepoints = { ["Warm Tube"] = 0, ["Wavefold"] = 1, ["Hard Clip"] = 2, ["Bitcrush"] = 3 } },
		{ ["type"] = "input", name = "Comb Tune (Hz)",     min = 45.0,  max = 420.0, default = 180.0, unit = "Hz" },
		{ ["type"] = "input", name = "Pump Rate",          min = 0,     max = 2,     default = 0,     enum = true,
		  scalepoints = { ["Half-Time 1/2"] = 0, ["Quarter 1/4"] = 1, ["Eighth 1/8"] = 2 } },
		{ ["type"] = "input", name = "Chop Division",      min = 0,     max = 3,     default = 2,     enum = true,
		  scalepoints = { ["1/8"] = 0, ["1/8T"] = 1, ["1/16"] = 2, ["1/32"] = 3 } },
		{ ["type"] = "input", name = "Delay Division",     min = 0,     max = 3,     default = 1,     enum = true,
		  scalepoints = { ["1/8"] = 0, ["3/16"] = 1, ["1/4"] = 2, ["1/8T"] = 3 } },
		{ ["type"] = "input", name = "Delay Feedback",     min = 0.0,   max = 0.85,  default = 0.42 },
		{ ["type"] = "input", name = "Tempo (BPM)",        min = 60.0,  max = 220.0, default = 140.0, unit = "BPM" },
		{ ["type"] = "input", name = "Auto Wobble Pump",   min = 0,     max = 1,     default = 1,     toggled = true },
		{ ["type"] = "input", name = "Auto Last Upbeat",   min = 0.0,   max = 1.0,   default = 0.88 },
		{ ["type"] = "input", name = "Auto 1/1 Rest",      min = 0.0,   max = 0.85,  default = 0.20 },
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
local beat_phase, lfo_smooth = 0.0, 0.5
local st = {
	0.0, 0.0, 0.0, 0.0, -- 1..4: sub_lp1_l, sub_lp2_l, sub_lp1_r, sub_lp2_r
	0.0, 0.0, 0.0, 0.0, -- 5..8: band_lp1_l, band_lp2_l, band_lp1_r, band_lp2_r
	0.0, 0.0, 0.0, 0.0, -- 9..12: wf_ic1_l, wf_ic2_l, wf_ic1_r, wf_ic2_r
	0.0, 0.0, 0.0, 0.0, -- 13..16: fm_ic1_l, fm_ic2_l, fm_ic1_r, fm_ic2_r
	0.0, 0.0, 0.0, 0.0, -- 17..20: disp_z1_l, disp_z2_l, disp_z1_r, disp_z2_r
	0.0, 0.0, 0.0, 0.0, -- 21..24: ott_lo_l, ott_lo_r, ott_hi_l, ott_hi_r
	0.06, 0.06, 0.06,   -- 25..27: ott_env_lo, ott_env_mid, ott_env_hi
	0.0, 0.0,           -- 28,29: dly_lp_l, dly_lp_r
	0.0, 0.0,           -- 30,31: cav_out_l, cav_out_r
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

-- Musical 4-bar / 8-bar Call-and-Response Rhythmic Wobble Phrasing:
-- Downbeats (beat 1 & 3) lock to 1/1; upbeats surge rhythmically;
-- Beat 4 (last upbeat) pushes to 1/8 -> 1/8T (bar 4) -> 1/16 (bar 8 turnaround)!
local function auto_wobble_div_cpb (beat, base_idx, last_upbeat_push, rest_prob, ret_mode)
	local bar_num = math.floor(beat * 0.25) % 8  -- 0..7 (8-bar phrase evolution)
	local bar_beat = beat - math.floor(beat * 0.25) * 4.0
	local cycle_beats = (ret_mode >= 0.5) and 4.0 or 2.0
	local cyc_idx = math.floor(beat / cycle_beats)
	local ph = (beat - cyc_idx * cycle_beats) / cycle_beats

	-- Downbeat lock: always clean 1/1 on beat 1 (and beat 3 in 1&3 mode)
	if ph < 0.24 then return DIV_CPB[1] end

	-- Last upbeat of the bar (beat 3.0..3.94): push toward highest divisions, escalating on bar 4 & bar 8!
	if bar_beat >= 3.0 and bar_beat < 3.94 and last_upbeat_push > 0.05 then
		local surge = (bar_beat - 3.0) * 1.064
		local phrase_boost = (bar_num == 7) and 1.2 or ((bar_num == 3) and 0.6 or 0.0)
		local target_idx = math.floor(4.5 + surge * last_upbeat_push * 2.5 + phrase_boost + 0.5)
		if target_idx < base_idx then target_idx = base_idx end
		if target_idx > 8 then target_idx = 8 end
		return DIV_CPB[target_idx]
	end

	local h1 = math.abs(math.sin(cyc_idx * 127.1 + 311.7) * 43758.5453)
	h1 = h1 - math.floor(h1)
	if h1 < rest_prob or ph > 0.92 then return DIV_CPB[1] end

	-- Call-and-response upbeat: Bars 1-2 steady 1/4->1/8, Bars 5-8 slightly livelier
	local u = (ph - 0.24) * 1.47
	local curve = math.sin(u * PI)
	local max_idx = math.min(7, math.max(base_idx, math.floor(3.5 + last_upbeat_push * 2.2 + (bar_num >= 4 and 0.8 or 0.0))))
	local idx = math.floor(1.0 + curve * (max_idx - 1.0) + 0.5)
	if idx < 1 then idx = 1 elseif idx > 8 then idx = 8 end
	return DIV_CPB[idx]
end

function dsp_init (rate)
	srate = (rate and rate > 0) and rate or 48000.0
	beat_phase, lfo_smooth = 0.0, 0.5
	for i = 1, 31 do st[i] = (i >= 25 and i <= 27) and 0.06 or 0.0 end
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

	local mix_wet = clamp(ctrl[16] or 0.85, 0.0, 1.0)
	if mix_wet < 0.002 then
		for i = 1, n_samples do out_l[i] = in_l[i]; out_r[i] = in_r[i] end
		return
	end
	local mix_dry = 1.0 - mix_wet

	local sin, cos, tan, abs, floor = math.sin, math.cos, math.tan, math.abs, math.floor
	local wobble    = clamp(ctrl[1]  or 0.68, 0.0, 1.0)
	local wob_rate  = floor(clamp(ctrl[2]  or 4, 0, 7) + 0.5) + 1
	local wob_res   = clamp(ctrl[3]  or 0.48, 0.0, 1.0)
	local formant   = clamp(ctrl[4]  or 0.22, 0.0, 1.0)
	local vowel     = clamp(ctrl[5]  or 0.42, 0.0, 1.0)
	local grit      = clamp(ctrl[6]  or 0.24, 0.0, 1.0)
	local comb_m    = clamp(ctrl[7]  or 0.00, 0.0, 1.0)
	local disp_m    = clamp(ctrl[8]  or 0.22, 0.0, 1.0)
	local ott_m     = clamp(ctrl[9]  or 0.24, 0.0, 1.0)
	local pump_amt  = clamp(ctrl[10] or 0.36, 0.0, 1.0)
	local chop_m    = clamp(ctrl[11] or 0.00, 0.0, 1.0)
	local dly_m     = clamp(ctrl[12] or 0.16, 0.0, 1.0)
	local cav_m     = clamp(ctrl[13] or 0.10, 0.0, 1.0)
	local wid_m     = clamp(ctrl[14] or 0.26, 0.0, 1.0)
	local sub_wt    = clamp(ctrl[15] or 0.48, 0.0, 1.0)

	local sub_hz    = clamp(ctrl[17] or 95.0, 70.0, 180.0)
	local apply_to  = floor(clamp(ctrl[18] or 1, 0, 3) + 0.5)
	local wob_shape = floor(clamp(ctrl[19] or 0, 0, 3) + 0.5)
	local grit_mode = floor(clamp(ctrl[20] or 0, 0, 3) + 0.5)
	local comb_hz   = clamp(ctrl[21] or 180.0, 45.0, 420.0)
	local pump_ri   = floor(clamp(ctrl[22] or 0, 0, 2) + 0.5) + 1
	local chop_di   = floor(clamp(ctrl[23] or 2, 0, 3) + 0.5) + 1
	local dly_di    = floor(clamp(ctrl[24] or 1, 0, 3) + 0.5) + 1
	local dly_fb    = clamp(ctrl[25] or 0.42, 0.0, 0.85)
	local bpm       = clamp(ctrl[26] or 140.0, 60.0, 220.0)
	local auto_on   = (ctrl[27] or 1) >= 0.5
	local auto_push = clamp(ctrl[28] or 0.88, 0.0, 1.0)
	local auto_rest = clamp(ctrl[29] or 0.20, 0.0, 0.85)
	local auto_ret  = ctrl[30] or 0

	if time ~= nil then
		if time.tempo ~= nil and time.tempo >= 40.0 and time.tempo <= 240.0 then bpm = time.tempo end
		if time.beat ~= nil and time.beat_end ~= nil and time.beat_end > time.beat then beat_phase = time.beat end
	end

	local bps = bpm / (60.0 * srate)
	local sub_a = 1.0 - math.exp(-TWO_PI * sub_hz / srate)
	-- Apply-To crossover: 1 = Bass+Drums (<400Hz), 2 = Bass Only (<250Hz) -> vocals & guitars stay 100% clean!
	local band_cut = (apply_to == 1) and 400.0 or 250.0
	local band_a = 1.0 - math.exp(-TWO_PI * band_cut / srate)
	local ott_lo_a = 1.0 - math.exp(-TWO_PI * 200.0 / srate)
	local ott_hi_a = 1.0 - math.exp(-TWO_PI * 2600.0 / srate)
	local comb_d = floor(clamp(srate / comb_hz, 16.0, COMB_MAX - 4.0))
	local dly_d  = floor(clamp((60.0 / bpm) * DLY_BEATS[dly_di] * srate, 64.0, DLY_MAX - 4.0))
	local drive_g = 1.0 + grit * 3.8
	local drive_trim = 1.0 / (1.0 + grit * 0.55)
	local sub_gain = 1.0 + sub_wt * 0.95
	local disp_a = 0.28 + disp_m * 0.45
	local wid_mul = 1.0 + wid_m * 0.85
	local cfb = 0.20 + comb_m * 0.52

	local sl1l, sl2l, sl1r, sl2r = st[1], st[2], st[3], st[4]
	local bl1l, bl2l, bl1r, bl2r = st[5], st[6], st[7], st[8]
	local wf1l, wf2l, wf1r, wf2r = st[9], st[10], st[11], st[12]
	local fm1l, fm2l, fm1r, fm2r = st[13], st[14], st[15], st[16]
	local dz1l, dz2l, dz1r, dz2r = st[17], st[18], st[19], st[20]
	local olo_l, olo_r, ohi_l, ohi_r = st[21], st[22], st[23], st[24]
	local oel, oem, oeh = st[25], st[26], st[27]
	local dlp_l, dlp_r = st[28], st[29]
	local cav_l, cav_r = st[30], st[31]
	local c_idx, d_idx, p1, p2 = comb_idx, dly_idx, fdn_p1, fdn_p2
	local ctog = cav_tog

	local pos = 1
	while pos <= n_samples do
		local blk_end = pos + CTRL_BLOCK - 1
		if blk_end > n_samples then blk_end = n_samples end
		local blk = blk_end - pos + 1

		-- Transport-beat PHASE-LOCKED Wobble LFO (never drifts off the song's downbeats!)
		local cpb = auto_on and auto_wobble_div_cpb(beat_phase, wob_rate, auto_push, auto_rest, auto_ret) or DIV_CPB[wob_rate]
		local lfo_ph = beat_phase * cpb
		lfo_ph = lfo_ph - floor(lfo_ph)
		local raw_lfo
		if wob_shape == 0 then
			-- Deep musical 'WUUUB' cosine centered on downbeat
			raw_lfo = 0.5 - 0.5 * cos(TWO_PI * lfo_ph)
		elseif wob_shape == 1 then
			raw_lfo = (lfo_ph < 0.08) and (0.5 - 0.5 * cos(PI * (lfo_ph * 12.5))) or (((1.0 - lfo_ph) * 1.087) ^ 1.8)
		elseif wob_shape == 2 then
			raw_lfo = (lfo_ph > 0.92) and (0.5 + 0.5 * cos(PI * ((lfo_ph - 0.92) * 12.5))) or ((lfo_ph * 1.087) ^ 1.8)
		else
			raw_lfo = (lfo_ph < 0.5) and 1.0 or 0.0
		end
		lfo_smooth = lfo_smooth + 0.42 * (raw_lfo - lfo_smooth)
		local lfo_01 = lfo_smooth

		-- Musical Wobble ZDF-SVF (tailored sweep range for Bass+Drums saturated harmonics vs Full Mix)
		local max_ratio = (apply_to == 1 or apply_to == 2) and 22.0 or 44.0
		local wob_fc = clamp(90.0 * (max_ratio ^ ((1.0 - wobble) + wobble * lfo_01)), 75.0, 0.42 * srate)
		local wf_g = tan(PI * wob_fc / srate)
		local wf_k = 1.75 - wob_res * 1.25
		local wf_a1 = 1.0 / (1.0 + wf_g * (wf_g + wf_k))
		local wf_a2 = wf_g * wf_a1
		local wf_a3 = wf_g * wf_a2

		-- Subtle talking formant bandpass
		local vpos = clamp(vowel * 0.45 + lfo_01 * 0.55 * wobble + (1.0 - wobble) * vowel * 0.55, 0.0, 1.0)
		local fm_hz = 280.0 * (4.2 ^ vpos)
		local fm_g = tan(PI * clamp(fm_hz, 160.0, 0.40 * srate) / srate)
		local fm_a1 = 1.0 / (1.0 + fm_g * (fm_g + 0.30))
		local fm_a2 = fm_g * fm_a1
		local fm_a3 = fm_g * fm_a2

		-- Half-time groove pump (gentle breathing on upper band, deeper on bass)
		local duck = 1.0
		if pump_amt > 0.01 then
			local pp = beat_phase * PUMP_MULT[pump_ri]
			pp = pp - floor(pp)
			local env = (pp < 0.02) and (0.5 + 0.5 * cos(PI * (pp * 50.0))) or (0.5 - 0.5 * cos(PI * clamp((pp - 0.02) * 3.1, 0.0, 1.0)))
			duck = (1.0 - pump_amt * 0.72) + (pump_amt * 0.72) * env
		end
		local chop_g = 1.0
		if chop_m > 0.02 then
			local cph = beat_phase * CHOP_CPB[chop_di]
			cph = cph - floor(cph)
			chop_g = (cph < (0.62 - chop_m * 0.22)) and 1.0 or (1.0 - chop_m)
		end

		-- Turnaround atmospheric swell on Beat 4 (subtle, musical delay/reverb lift!)
		local bar_beat = beat_phase - floor(beat_phase * 0.25) * 4.0
		local atmos_boost = (auto_on and bar_beat >= 3.0) and (1.0 + 0.35 * ((bar_beat - 3.0))) or 1.0

		local ogl, ogm, ogh = 1.0, 1.0, 1.0
		if ott_m > 0.02 then
			local rl = 0.20 / (oel < 0.001 and 0.001 or oel)
			local rm = 0.16 / (oem < 0.001 and 0.001 or oem)
			local rh = 0.12 / (oeh < 0.001 and 0.001 or oeh)
			ogl = 1.0 + ott_m * (clamp(rl > 1.0 and (rl ^ 0.28) or (rl ^ 0.45), 0.45, 2.0) - 1.0)
			ogm = 1.0 + ott_m * (clamp(rm > 1.0 and (rm ^ 0.30) or (rm ^ 0.48), 0.45, 2.0) - 1.0)
			ogh = 1.0 + ott_m * (clamp(rh > 1.0 and (rh ^ 0.28) or (rh ^ 0.42), 0.45, 2.0) - 1.0)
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
		local cav_fb  = 0.72 + cav_m * 0.18
		local eff_dly = dly_m * 0.55 * atmos_boost
		local eff_cav = cav_m * 0.36 * atmos_boost
		local bass_duck = duck * chop_g * (do_wob and ((1.0 - wobble * 0.55) + wobble * 0.55 * lfo_01) or 1.0)
		local upper_duck = (apply_to == 0) and duck or 1.0  -- vocals/instruments stay 100% untouched in Bass+Drums mode!

		for s = pos, blk_end do
			local rl = in_l[s]
			local rr = in_r[s]

			-- 0. Clean 2-pole Mono Sub Split (< sub_hz)
			sl1l = sl1l + sub_a * (rl - sl1l); sl2l = sl2l + sub_a * (sl1l - sl2l)
			sl1r = sl1r + sub_a * (rr - sl1r); sl2r = sl2r + sub_a * (sl1r - sl2r)
			local sub_m = 0.5 * (sl2l + sl2r)
			local hi_l = rl - sl2l
			local hi_r = rr - sl2r

			-- 1. Apply-To Band Split: default (1 = Bass+Drums <420Hz) keeps vocals, harmonies & guitars 100% CLEAN!
			local pl, pr = hi_l, hi_r
			local clean_l, clean_r = 0.0, 0.0
			if apply_to == 1 or apply_to == 2 then
				bl1l = bl1l + band_a * (hi_l - bl1l); bl2l = bl2l + band_a * (bl1l - bl2l)
				bl1r = bl1r + band_a * (hi_r - bl1r); bl2r = bl2r + band_a * (bl1r - bl2r)
				pl, pr = bl2l, bl2r
				clean_l, clean_r = hi_l - bl2l, hi_r - bl2r
			elseif apply_to == 3 then
				-- Keep center vocal presence clean
				local mc = 0.5 * (hi_l + hi_r)
				local sc = 0.5 * (hi_l - hi_r)
				clean_l, clean_r = mc * 0.65, mc * 0.65
				pl, pr = mc * 0.35 + sc, mc * 0.35 - sc
			end

			-- 2. Warm Pre-Grit (strictly on the targeted bass/drums band)
			if do_grit then
				local gl, gr = pl * drive_g, pr * drive_g
				if grit_mode == 1 then
					gl = sin(gl > 3.14 and 3.14 or (gl < -3.14 and -3.14 or gl)) * drive_trim
					gr = sin(gr > 3.14 and 3.14 or (gr < -3.14 and -3.14 or gr)) * drive_trim
				elseif grit_mode == 2 then
					gl = (gl > 0.78 and 0.78 or (gl < -0.78 and -0.78 or gl)) * drive_trim * 1.15
					gr = (gr > 0.78 and 0.78 or (gr < -0.78 and -0.78 or gr)) * drive_trim * 1.15
				else
					local x2l = gl * gl; gl = (gl > 3.0 and 1.0 or (gl < -3.0 and -1.0 or (gl * (27.0 + x2l) / (27.0 + 9.0 * x2l)))) * drive_trim
					local x2r = gr * gr; gr = (gr > 3.0 and 1.0 or (gr < -3.0 and -1.0 or (gr * (27.0 + x2r) / (27.0 + 9.0 * x2r)))) * drive_trim
				end
				pl = pl + grit * 0.75 * (gl - pl)
				pr = pr + grit * 0.75 * (gr - pr)
			end

			-- 3. Phase-Locked Rhythmic Wobble ZDF-SVF (on Bass+Drums band!)
			if do_wob then
				local v3l = pl - wf2l; local v1l = wf_a1 * wf1l + wf_a2 * v3l; local v2l = wf2l + wf_a2 * wf1l + wf_a3 * v3l
				wf1l = 2.0 * v1l - wf1l; wf2l = 2.0 * v2l - wf2l
				local v3r = pr - wf2r; local v1r = wf_a1 * wf1r + wf_a2 * v3r; local v2r = wf2r + wf_a2 * wf1r + wf_a3 * v3r
				wf1r = 2.0 * v1r - wf1r; wf2r = 2.0 * v2r - wf2r
				pl = pl + wobble * (v2l - pl)
				pr = pr + wobble * (v2r - pr)
			end

			-- 4. Subtle Talking Formant Growl
			if do_form then
				local u3l = pl - fm2l; local u1l = fm_a1 * fm1l + fm_a2 * u3l; local u2l = fm2l + fm_a2 * fm1l + fm_a3 * u3l
				fm1l = 2.0 * u1l - fm1l; fm2l = 2.0 * u2l - fm2l
				local u3r = pr - fm2r; local u1r = fm_a1 * fm1r + fm_a2 * u3r; local u2r = fm2r + fm_a2 * fm1r + fm_a3 * u3r
				fm1r = 2.0 * u1r - fm1r; fm2r = 2.0 * u2r - fm2r
				pl = pl * (1.0 - formant * 0.35) + u1l * (formant * 0.95)
				pr = pr * (1.0 - formant * 0.35) + u1r * (formant * 0.95)
			end

			-- 5. Optional Metallic Comb & Disperser
			if do_comb then
				local ri = c_idx - comb_d; if ri < 1 then ri = ri + COMB_MAX end
				local cl, cr = comb_l[ri], comb_r[ri]
				local wl, wr = pl + cl * cfb, pr + cr * cfb
				if wl > 1.0 then wl = 1.0 elseif wl < -1.0 then wl = -1.0 end
				if wr > 1.0 then wr = 1.0 elseif wr < -1.0 then wr = -1.0 end
				comb_l[c_idx], comb_r[c_idx] = wl, wr
				c_idx = c_idx + 1; if c_idx > COMB_MAX then c_idx = 1 end
				pl = pl + comb_m * 0.55 * (cl - pl)
				pr = pr + comb_m * 0.55 * (cr - pr)
			end
			if do_disp then
				local y1l = -disp_a * pl + dz1l; dz1l = pl + disp_a * y1l
				local y2l = -disp_a * y1l + dz2l; dz2l = y1l + disp_a * y2l
				local y1r = -disp_a * pr + dz1r; dz1r = pr + disp_a * y1r
				local y2r = -disp_a * y1r + dz2r; dz2r = y1r + disp_a * y2r
				pl = pl + disp_m * 0.50 * (y2l - pl)
				pr = pr + disp_m * 0.50 * (y2r - pr)
			end

			-- 6. Gentle OTT Glue on bass/drums band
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

			-- Recombine: wobble bass/drums + CLEAN untouched vocals/instruments + clean mono sub!
			local sub_out = sub_m * sub_gain
			if sub_out > 0.90 then sub_out = 0.90 elseif sub_out < -0.90 then sub_out = -0.90 end

			local out_hi_l = clean_l * upper_duck
			local out_hi_r = clean_r * upper_duck
			if do_wid then
				local m = 0.5 * (out_hi_l + out_hi_r); local sd = 0.5 * (out_hi_l - out_hi_r) * wid_mul
				out_hi_l, out_hi_r = m + sd, m - sd
			end

			local bl = pl * bass_duck + out_hi_l + sub_out * (0.45 + 0.55 * duck)
			local br = pr * bass_duck + out_hi_r + sub_out * (0.45 + 0.55 * duck)

			-- 7. Atmospheric Dub Throw Delay & Cavern Reverb (feeds clean upper instruments + bass cleanly!)
			local atmos_in_l = clean_l + pl * 0.45
			local atmos_in_r = clean_r + pr * 0.45
			if do_dly then
				local di = d_idx - dly_d; if di < 1 then di = di + DLY_MAX end
				local dl, dr = dly_l[di], dly_r[di]
				dlp_l = dlp_l + 0.30 * (dl - dlp_l)
				dlp_r = dlp_r + 0.30 * (dr - dlp_r)
				local wl, wr = atmos_in_l * 0.5 + dlp_r * dly_fb, atmos_in_r * 0.5 + dlp_l * dly_fb
				if wl > 1.0 then wl = 1.0 elseif wl < -1.0 then wl = -1.0 end
				if wr > 1.0 then wr = 1.0 elseif wr < -1.0 then wr = -1.0 end
				dly_l[d_idx], dly_r[d_idx] = wl, wr
				d_idx = d_idx + 1; if d_idx > DLY_MAX then d_idx = 1 end
				bl = bl + dlp_l * eff_dly
				br = br + dlp_r * eff_dly
			end

			if do_cav then
				ctog = not ctog
				if ctog then
					local y1, y2 = fdn_b1[p1], fdn_b2[p2]
					fdn_b1[p1] = atmos_in_l * 0.40 + (y1 + y2) * 0.5 * cav_fb
					fdn_b2[p2] = atmos_in_r * 0.40 + (y1 - y2) * 0.5 * cav_fb
					p1 = p1 + 1; if p1 > fdn_l1 then p1 = 1 end
					p2 = p2 + 1; if p2 > fdn_l2 then p2 = 1 end
					cav_l, cav_r = y1 * eff_cav, y2 * eff_cav
				end
				bl, br = bl + cav_l, br + cav_r
			end

			-- Soft Ceiling
			local fl = rl * mix_dry + bl * mix_wet
			local fr = rr * mix_dry + br * mix_wet
			if fl > 0.80 then local ov = fl - 0.80; fl = 0.80 + 0.16 * (ov / (0.16 + ov))
			elseif fl < -0.80 then local ov = -fl - 0.80; fl = -(0.80 + 0.16 * (ov / (0.16 + ov))) end
			if fr > 0.80 then local ov = fr - 0.80; fr = 0.80 + 0.16 * (ov / (0.16 + ov))
			elseif fr < -0.80 then local ov = -fr - 0.80; fr = -(0.80 + 0.16 * (ov / (0.16 + ov))) end
			out_l[s], out_r[s] = fl, fr
		end

		beat_phase = beat_phase + bps * blk
		pos = blk_end + 1
	end

	st[1], st[2], st[3], st[4] = sl1l, sl2l, sl1r, sl2r
	st[5], st[6], st[7], st[8] = bl1l, bl2l, bl1r, bl2r
	st[9], st[10], st[11], st[12] = wf1l, wf2l, wf1r, wf2r
	st[13], st[14], st[15], st[16] = fm1l, fm2l, fm1r, fm2r
	st[17], st[18], st[19], st[20] = dz1l, dz2l, dz1r, dz2r
	st[21], st[22], st[23], st[24] = olo_l, olo_r, ohi_l, ohi_r
	st[25], st[26], st[27] = oel, oem, oeh
	st[28], st[29], st[30], st[31] = dlp_l, dlp_r, cav_l, cav_r
	comb_idx, dly_idx, fdn_p1, fdn_p2, cav_tog = c_idx, d_idx, p1, p2, ctog
end
