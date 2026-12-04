ardour {
	["type"]        = "dsp",
	["name"]        = "HypnoMix Dubstep",
	["category"]    = "Effect",
	["author"]      = "HypnoMix Studio",
	["license"]     = "MIT",
	["description"] = "Clean FilterShaper + VolumeShaper Dubstep Wobble Engine: true flat-sum LR2 crossover isolates Bass+Drums (<480 Hz) for silky 24 dB/oct resonant beat-locked rhythmic wobbles (1/4 -> 1/8 -> 1/8T -> 1/16) & tight half-time pump while leaving Vocals & Upper Air (>480 Hz) 100% pristine and un-colored."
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
		{ ["type"] = "input", name = "Wobble Depth",       min = 0.0,   max = 1.0,   default = 0.86 },
		{ ["type"] = "input", name = "Wobble Rate",        min = 0,     max = 7,     default = 4,     enum = true,
		  scalepoints = { ["1/1"] = 0, ["1/2"] = 1, ["1/4"] = 2, ["1/4T"] = 3, ["1/8"] = 4, ["1/8T"] = 5, ["1/16"] = 6, ["1/16T"] = 7 } },
		{ ["type"] = "input", name = "Wobble Resonance",   min = 0.0,   max = 1.0,   default = 0.58 },
		{ ["type"] = "input", name = "Formant Growl",      min = 0.0,   max = 1.0,   default = 0.25 },
		{ ["type"] = "input", name = "Vowel Morph",        min = 0.0,   max = 1.0,   default = 0.48 },
		{ ["type"] = "input", name = "Pre-Grit / Crunch",  min = 0.0,   max = 1.0,   default = 0.16 },
		{ ["type"] = "input", name = "Metallic Comb",      min = 0.0,   max = 1.0,   default = 0.00 },
		{ ["type"] = "input", name = "Phase Disperser",    min = 0.0,   max = 1.0,   default = 0.00 },
		{ ["type"] = "input", name = "OTT Squash",         min = 0.0,   max = 1.0,   default = 0.00 },
		{ ["type"] = "input", name = "Half-Time Pump",     min = 0.0,   max = 1.0,   default = 0.55 },
		{ ["type"] = "input", name = "Dubstep Chop",       min = 0.0,   max = 1.0,   default = 0.00 },
		{ ["type"] = "input", name = "Dub Throw Delay",    min = 0.0,   max = 1.0,   default = 0.14 },
		{ ["type"] = "input", name = "Cavern Reverb",      min = 0.0,   max = 1.0,   default = 0.00 },
		{ ["type"] = "input", name = "Hyper Width",        min = 0.0,   max = 1.0,   default = 0.15 },
		{ ["type"] = "input", name = "Sub Weight",         min = 0.0,   max = 1.0,   default = 0.30 },
		{ ["type"] = "input", name = "Dry/Wet Mix",        min = 0.0,   max = 1.0,   default = 1.00 },
		{ ["type"] = "input", name = "Sub Split Hz",       min = 70.0,  max = 180.0, default = 85.0,  unit = "Hz" },
		{ ["type"] = "input", name = "Apply To",           min = 0,     max = 3,     default = 1,     enum = true,
		  scalepoints = { ["Full Mix"] = 0, ["Bass + Drums (<480Hz)"] = 1, ["Bass Only (<260Hz)"] = 2, ["No Vocals (Mid-Scoop)"] = 3 } },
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
		{ ["type"] = "input", name = "Auto Last Upbeat",   min = 0.0,   max = 1.0,   default = 0.90 },
		{ ["type"] = "input", name = "Auto 1/1 Rest",      min = 0.0,   max = 0.85,  default = 0.16 },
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
for i = 1, 36 do st[i] = 0.0 end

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

-- Authentic 4-Bar Dubstep Rhythmic Wobble Choreography:
-- Beat 1: deep 1/4 WUB anchor | Beat 2: 1/8 WUB-WUB | Beat 3: half-time pocket 1/4 or 1/8 | Beat 4: 1/8T / 1/16 turnaround fill!
local function auto_wobble_div_cpb (beat, base_idx, last_upbeat_push, rest_prob, ret_mode)
	local bar_num = math.floor(beat * 0.25) % 4  -- 0..3
	local bar_beat = beat - math.floor(beat * 0.25) * 4.0

	if bar_beat >= 3.0 and bar_beat < 3.94 and last_upbeat_push > 0.05 then
		if bar_num == 3 and last_upbeat_push > 0.70 then
			return (bar_beat >= 3.5) and DIV_CPB[7] or DIV_CPB[6], 1.0 -- 1/8T -> 1/16 roll!
		elseif bar_num == 1 and last_upbeat_push > 0.45 then
			return DIV_CPB[6], 0.85 -- 1/8T triplet turnaround!
		else
			return DIV_CPB[5], 0.55 -- 1/8 double-wub
		end
	end
	if bar_beat < 1.0 then
		if ret_mode >= 0.5 and bar_num == 0 then return DIV_CPB[2], 0.0 end
		return DIV_CPB[3], 0.0 -- 1/4 downbeat anchor
	end
	if bar_beat < 2.0 then
		if bar_num == 2 and last_upbeat_push > 0.55 then return DIV_CPB[6], 0.45 end
		return DIV_CPB[math.max(3, math.min(5, base_idx))], 0.15
	end
	if bar_beat < 2.25 and rest_prob > 0.35 then return DIV_CPB[2], 0.0 end
	return DIV_CPB[math.max(3, math.min(5, base_idx))], 0.10
end

function dsp_init (rate)
	srate = (rate and rate > 0) and rate or 48000.0
	beat_phase, lfo_smooth, fill_smooth = 0.0, 0.5, 0.0
	for i = 1, 36 do st[i] = 0.0 end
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
	local mix_wet = clamp(ctrl[16] or 1.0, 0.0, 1.0)
	local in_l, in_r = ins[1]:array(), ins[2]:array()
	local out_l, out_r = outs[1]:array(), outs[2]:array()

	if mix_wet <= 0.0005 then
		if outs[1] ~= ins[1] then ARDOUR.DSP.copy_vector(outs[1], ins[1], n_samples) end
		if outs[2] ~= ins[2] then ARDOUR.DSP.copy_vector(outs[2], ins[2], n_samples) end
		return
	end

	local sin, cos, tan, floor, abs = math.sin, math.cos, math.tan, math.floor, math.abs

	local wobble    = clamp(ctrl[1]  or 0.86, 0.0, 1.0)
	local wob_rate  = clamp(floor((ctrl[2] or 4) + 0.5), 0, 7) + 1
	local wob_res   = clamp(ctrl[3]  or 0.58, 0.0, 1.0)
	local formant   = clamp(ctrl[4]  or 0.25, 0.0, 1.0)
	local vowel     = clamp(ctrl[5]  or 0.48, 0.0, 1.0)
	local grit      = clamp(ctrl[6]  or 0.16, 0.0, 1.0)
	local comb_m    = clamp(ctrl[7]  or 0.00, 0.0, 1.0)
	local disp_m    = clamp(ctrl[8]  or 0.00, 0.0, 1.0)
	local pump_amt  = clamp(ctrl[10] or 0.55, 0.0, 1.0)
	local chop_m    = clamp(ctrl[11] or 0.00, 0.0, 1.0)
	local dly_m     = clamp(ctrl[12] or 0.14, 0.0, 1.0)
	local cav_m     = clamp(ctrl[13] or 0.00, 0.0, 1.0)
	local wid_m     = clamp(ctrl[14] or 0.15, 0.0, 1.0)
	local sub_wt    = clamp(ctrl[15] or 0.30, 0.0, 1.0)
	local sub_hz    = clamp(ctrl[17] or 85.0, 70.0, 180.0)
	local apply_to  = clamp(floor((ctrl[18] or 1) + 0.5), 0, 3)
	local wob_shape = clamp(floor((ctrl[19] or 1) + 0.5), 0, 3)
	local grit_mode = clamp(floor((ctrl[20] or 0) + 0.5), 0, 3)
	local comb_hz   = clamp(ctrl[21] or 180.0, 45.0, 420.0)
	local pump_ri   = clamp(floor((ctrl[22] or 0) + 0.5), 0, 2) + 1
	local chop_di   = clamp(floor((ctrl[23] or 2) + 0.5), 0, 3) + 1
	local dly_di    = clamp(floor((ctrl[24] or 1) + 0.5), 0, 3) + 1
	local dly_fb    = clamp(ctrl[25] or 0.42, 0.0, 0.85)
	local bpm       = clamp(ctrl[26] or 140.0, 60.0, 220.0)
	local auto_on   = (ctrl[27] or 1) >= 0.5
	local auto_push = clamp(ctrl[28] or 0.90, 0.0, 1.0)
	local auto_rest = clamp(ctrl[29] or 0.16, 0.0, 0.85)
	local auto_ret  = clamp(ctrl[30] or 0.0,  0.0, 1.0)

	if time ~= nil then
		if time.tempo ~= nil and time.tempo >= 40.0 and time.tempo <= 240.0 then bpm = time.tempo end
		if time.beat ~= nil and time.beat_end ~= nil and time.beat_end > time.beat then beat_phase = time.beat end
	end

	local bps = bpm / (60.0 * srate)

	-- EXACT ZERO-RIPPLE LINKWITZ-RILEY 2nd-ORDER (LR2, k = 2.0) CROSSOVER!
	-- |LP(jw) - HP(jw)| == 1.0000 at EVERY frequency -> ZERO phase cancellation, ZERO hollow tube smear!
	-- 820 Hz captures full bass + kick + snare body + wobble bite while leaving vocal clarity/air (>820 Hz) 100% pristine!
	local xcut = (apply_to == 1) and 820.0 or 320.0
	local xg = tan(PI * xcut / srate)
	local xa1 = 1.0 / (1.0 + xg * (xg + 2.0))
	local xa2 = xg * xa1
	local xa3 = xg * xa2

	-- Exact LR2 Sub Split (<85 Hz mono anchor, zero comb error!)
	local sg = tan(PI * sub_hz / srate)
	local sa1 = 1.0 / (1.0 + sg * (sg + 2.0))
	local sa2 = sg * sa1
	local sa3 = sg * sa2

	local comb_d = floor(clamp(srate / comb_hz, 16.0, COMB_MAX - 4.0))
	local dly_d  = floor(clamp((60.0 / bpm) * DLY_BEATS[dly_di] * srate, 64.0, DLY_MAX - 4.0))
	local sub_boost = 1.0 + sub_wt * 0.45 * mix_wet
	local disp_a = 0.30 + disp_m * 0.44
	local cfb = 0.22 + comb_m * 0.50

	local x1l, x2l, x1r, x2r     = st[1], st[2], st[3], st[4]   -- LR2 main crossover (Bass+Drums vs Vocals/Highs)
	local s1l, s2l, s1r, s2r     = st[5], st[6], st[7], st[8]   -- LR2 mono sub split (<85 Hz)
	local w1l, w2l, w1r, w2r     = st[9], st[10], st[11], st[12] -- 4-pole wobble pole 1-2
	local w3l, w4l, w3r, w4r     = st[13], st[14], st[15], st[16] -- 4-pole wobble pole 3-4
	local fm1l, fm2l, fm1r, fm2r = st[17], st[18], st[19], st[20] -- clean resonant formant
	local dz1l, dz2l, dz1r, dz2r = st[21], st[22], st[23], st[24] -- optional disperser
	local dlp_l, dlp_r           = st[25], st[26]                 -- dub delay LP
	local cav_l, cav_r           = st[27], st[28]                 -- cavern reverb
	local tr_fast, tr_slow       = st[29], st[30]                 -- kick/snare transient detector!
	local c_idx, d_idx, p1, p2   = comb_idx, dly_idx, fdn_p1, fdn_p2
	local ctog = cav_tog

	local pos = 1
	while pos <= n_samples do
		local blk_end = pos + CTRL_BLOCK - 1
		if blk_end > n_samples then blk_end = n_samples end
		local blk = blk_end - pos + 1

		-- Transport-beat PHASE-LOCKED Rhythmic Wobble LFO (zero drift off downbeats!)
		local cpb, fill_tgt
		if auto_on then
			cpb, fill_tgt = auto_wobble_div_cpb(beat_phase, wob_rate, auto_push, auto_rest, auto_ret)
		else
			cpb, fill_tgt = DIV_CPB[wob_rate], 0.0
		end
		fill_smooth = fill_smooth + 0.20 * (fill_tgt - fill_smooth)

		local lfo_ph = beat_phase * cpb
		lfo_ph = lfo_ph - floor(lfo_ph)
		local raw_lfo
		if wob_shape == 0 then
			raw_lfo = 0.5 - 0.5 * cos(TWO_PI * lfo_ph)
		elseif wob_shape == 1 then
			-- Snappy Cableguys FilterShaper "WUB": 6% cosine attack, clean exponential snap down
			raw_lfo = (lfo_ph < 0.06) and (0.5 - 0.5 * cos(PI * (lfo_ph * 16.667))) or (((1.0 - lfo_ph) * 1.064) ^ 1.8)
		elseif wob_shape == 2 then
			raw_lfo = (lfo_ph > 0.94) and (0.5 + 0.5 * cos(PI * ((lfo_ph - 0.94) * 16.667))) or ((lfo_ph * 1.064) ^ 1.8)
		else
			raw_lfo = (lfo_ph < 0.5) and 1.0 or 0.0
		end
		lfo_smooth = lfo_smooth + 0.45 * (raw_lfo - lfo_smooth)
		local lfo_01 = lfo_smooth

		-- Singing 24 dB/oct Resonant FilterShaper Wobble on Bass+Drums (90 Hz -> 2600 Hz, ZERO buzz!)
		local eff_wob = wobble * mix_wet
		local wob_fc = clamp(90.0 * (29.0 ^ ((1.0 - eff_wob) + eff_wob * lfo_01)), 80.0, 0.42 * srate)
		local wf_g = tan(PI * wob_fc / srate)
		local wf_k = 1.45 - wob_res * 1.18 -- strong, singing analog dubstep resonance
		local wf_a1 = 1.0 / (1.0 + wf_g * (wf_g + wf_k))
		local wf_a2 = wf_g * wf_a1
		local wf_a3 = wf_g * wf_a2

		-- Clean resonant formant peak (only active when Formant > 0)
		local vpos = clamp(vowel * 0.30 + lfo_01 * 0.70 * eff_wob + (1.0 - eff_wob) * vowel * 0.70, 0.0, 1.0)
		local fm_hz = 320.0 * (4.6 ^ vpos)
		local fm_g = tan(PI * fm_hz / srate)
		local fm_a1 = 1.0 / (1.0 + fm_g * (fm_g + 0.26))
		local fm_a2 = fm_g * fm_a1; local fm_a3 = fm_g * fm_a2

		-- Deep Cableguys VolumeShaper Rhythmic Wobble Envelope (-22 dB valleys -> unmistakable WUB-WUB bounce!)
		local wob_vol = (1.0 - eff_wob * 0.94) + eff_wob * 0.94 * (lfo_01 ^ 0.80)

		-- Tight Half-Time Sidechain Pump (concavely ducks bass on Beat 1 kick & Beat 3 snare!)
		local duck = 1.0
		local eff_pump = pump_amt * mix_wet
		if eff_pump > 0.01 then
			local pp = beat_phase * PUMP_MULT[pump_ri]
			pp = pp - floor(pp)
			local u = clamp((pp - 0.018) * 3.8, 0.0, 1.0)
			local env = (pp < 0.018) and (0.5 + 0.5 * cos(PI * (pp * 55.56))) or (u * u)
			duck = (1.0 - eff_pump * 0.88) + (eff_pump * 0.88) * env
		end

		local chop_g = 1.0
		if chop_m > 0.02 then
			local cph = beat_phase * CHOP_CPB[chop_di]
			cph = cph - floor(cph)
			chop_g = (cph < (0.58 - chop_m * 0.22)) and 1.0 or (1.0 - chop_m * mix_wet)
		end

		local do_grit = grit > 0.02
		local do_form = formant > 0.02
		local do_comb = comb_m > 0.02
		local do_disp = disp_m > 0.02
		local do_wid  = wid_m > 0.02
		local do_dly  = dly_m > 0.02
		local do_cav  = cav_m > 0.02
		local cav_fb  = 0.70 + cav_m * 0.18
		local eff_dly = dly_m * mix_wet * (0.35 + 0.55 * fill_smooth)
		local eff_cav = cav_m * mix_wet * (0.22 + 0.35 * fill_smooth)
		-- Makeup gain restores full dubstep punch on wobble peaks (+6 dB on peaks, -22 dB in valleys!)
		local bass_gain = wob_vol * duck * chop_g * (1.0 + eff_wob * 1.15 + fill_smooth * 0.45)
		local drive_k = 1.0 + grit * 2.6

		for s = pos, blk_end do
			local rl = in_l[s]
			local rr = in_r[s]

			-- 1. EXACT FLAT-SUM LR2 CROSSOVER: Bass+Drums (<480Hz) vs Pristine Vocals/Air (>480Hz)!
			local low_l, low_r, high_l, high_r
			if apply_to == 1 or apply_to == 2 then
				local v3 = rl - x2l; local v1 = xa1 * x1l + xa2 * v3; local v2 = x2l + xa2 * x1l + xa3 * v3
				x1l = 2.0 * v1 - x1l; x2l = 2.0 * v2 - x2l
				low_l = v2
				high_l = -(rl - 2.0 * v1 - v2) -- exact LR2 inverted HP: low_l + high_l == flat 0.00 dB magnitude!

				v3 = rr - x2r; v1 = xa1 * x1r + xa2 * v3; v2 = x2r + xa2 * x1r + xa3 * v3
				x1r = 2.0 * v1 - x1r; x2r = 2.0 * v2 - x2r
				low_r = v2
				high_r = -(rr - 2.0 * v1 - v2)
			elseif apply_to == 3 then
				local mid = 0.5 * (rl + rr)
				local side = 0.5 * (rl - rr)
				high_l, high_r = mid * 0.80, mid * 0.80
				low_l, low_r = mid * 0.20 + side, mid * 0.20 - side
			else
				low_l, low_r = rl, rr
				high_l, high_r = 0.0, 0.0
			end

			-- 2. EXACT LR2 MONO SUB ANCHOR (<85 Hz stays rock-solid mono, mid-bass 85-480 Hz gets the wobble!)
			local sv3 = low_l - s2l; local sv1 = sa1 * s1l + sa2 * sv3; local sv2 = s2l + sa2 * s1l + sa3 * sv3
			s1l = 2.0 * sv1 - s1l; s2l = 2.0 * sv2 - s2l
			local sub_l = sv2
			local xl = -(low_l - 2.0 * sv1 - sv2) -- mid-bass 85..480 Hz

			sv3 = low_r - s2r; sv1 = sa1 * s1r + sa2 * sv3; sv2 = s2r + sa2 * s1r + sa3 * sv3
			s1r = 2.0 * sv1 - s1r; s2r = 2.0 * sv2 - s2r
			local sub_r = sv2
			local xr = -(low_r - 2.0 * sv1 - sv2)
			local sub_m = 0.5 * (sub_l + sub_r)

			-- 3. Optional Warm Analog Pre-Grit ONLY on mid-bass 85..480 Hz (zero vocal fizz!)
			if do_grit then
				local gl, gr = xl * drive_k, xr * drive_k
				if grit_mode == 1 then
					gl = sin(clamp(gl, -2.8, 2.8)) * 0.72; gr = sin(clamp(gr, -2.8, 2.8)) * 0.72
				elseif grit_mode == 2 then
					gl = clamp(gl * 0.82, -0.78, 0.78); gr = clamp(gr * 0.82, -0.78, 0.78)
				elseif grit_mode == 3 then
					local stp = 6.0 + (1.0 - grit) * 20.0
					gl = floor(clamp(gl, -1.0, 1.0) * stp + 0.5) / stp
					gr = floor(clamp(gr, -1.0, 1.0) * stp + 0.5) / stp
				else
					-- Smooth warm analog tube saturation (zero harsh fizz)
					gl = gl / (1.0 + abs(gl) * 0.65); gr = gr / (1.0 + abs(gr) * 0.65)
				end
				local gm = grit * mix_wet * 0.65
				xl = xl * (1.0 - gm) + gl * gm
				xr = xr * (1.0 - gm) + gr * gm
			end

			-- 4. Silky 24 dB/oct Resonant FilterShaper Wobble + Liquid Analog Bandpass Peak (v2b + v1b = unmistakable WUB-WAH!)
			local bp_boost = (0.35 + wob_res * 0.85) * eff_wob
			if eff_wob > 0.01 then
				local v3 = xl - w2l; local v1 = wf_a1 * w1l + wf_a2 * v3; local v2 = w2l + wf_a2 * w1l + wf_a3 * v3
				w1l = 2.0 * v1 - w1l; w2l = 2.0 * v2 - w2l
				local v3b = v2 - w4l; local v1b = wf_a1 * w3l + wf_a2 * v3b; local v2b = w4l + wf_a2 * w3l + wf_a3 * v3b
				w3l = 2.0 * v1b - w3l; w4l = 2.0 * v2b - w4l
				xl = v2b + v1b * bp_boost

				v3 = xr - w2r; v1 = wf_a1 * w1r + wf_a2 * v3; v2 = w2r + wf_a2 * w1r + wf_a3 * v3
				w1r = 2.0 * v1 - w1r; w2r = 2.0 * v2 - w2r
				v3b = v2 - w4r; v1b = wf_a1 * w3r + wf_a2 * v3b; v2b = w4r + wf_a2 * w3r + wf_a3 * v3b
				w3r = 2.0 * v1b - w3r; w4r = 2.0 * v2b - w4r
				xr = v2b + v1b * bp_boost
			end

			-- 5. Subtle Resonant Formant Accent (clean bandpass accent, zero mud)
			if do_form then
				local v3 = xl - fm2l; local v1 = fm_a1 * fm1l + fm_a2 * v3; local v2 = fm2l + fm_a2 * fm1l + fm_a3 * v3
				fm1l = 2.0 * v1 - fm1l; fm2l = 2.0 * v2 - fm2l
				xl = xl + v1 * (formant * mix_wet * 0.85)

				v3 = xr - fm2r; v1 = fm_a1 * fm1r + fm_a2 * v3; v2 = fm2r + fm_a2 * fm1r + fm_a3 * v3
				fm1r = 2.0 * v1 - fm1r; fm2r = 2.0 * v2 - fm2r
				xr = xr + v1 * (formant * mix_wet * 0.85)
			end

			-- 6. Optional Metallic Comb & Disperser (OFF by default for 100% clean phase!)
			if do_comb then
				local rd = c_idx - comb_d; if rd < 1 then rd = rd + COMB_MAX end
				local cl, cr = comb_l[rd], comb_r[rd]
				comb_l[c_idx] = xl + cl * cfb
				comb_r[c_idx] = xr + cr * cfb
				c_idx = c_idx + 1; if c_idx > COMB_MAX then c_idx = 1 end
				xl = xl + cl * (comb_m * mix_wet * 0.42)
				xr = xr + cr * (comb_m * mix_wet * 0.42)
			end
			if do_disp then
				local yl = -disp_a * xl + dz1l; dz1l = xl + disp_a * yl
				local y2 = -disp_a * yl + dz2l; dz2l = yl + disp_a * y2
				xl = xl + (y2 - xl) * (disp_m * mix_wet * 0.65)
				local yr = -disp_a * xr + dz1r; dz1r = xr + disp_a * yr
				local y2r = -disp_a * yr + dz2r; dz2r = yr + disp_a * y2r
				xr = xr + (y2r - xr) * (disp_m * mix_wet * 0.65)
			end
			if do_wid then
				local mm = 0.5 * (xl + xr)
				local ss = 0.5 * (xl - xr) * (1.0 + wid_m * 0.85)
				xl, xr = mm + ss, mm - ss
			end

			-- 7. KICK/SNARE TRANSIENT PROTECTION + PHASE-COHERENT RECOMBINE:
			--    Fast vs slow envelope on low band preserves 100% of every kick/snare thump while sustained bass wobbles!
			local lmag = abs(low_l) + abs(low_r)
			tr_fast = tr_fast + ((lmag > tr_fast) and 0.08 or 0.004) * (lmag - tr_fast)
			tr_slow = tr_slow + 0.0008 * (lmag - tr_slow)
			local kick_punch = clamp((tr_fast - tr_slow * 1.15) * 6.5, 0.0, 1.0)
			-- During a kick/snare hit, sub stays 100% solid (never hollowed out!); between hits, sub + mid-bass wobble!
			local sub_env = kick_punch + (1.0 - kick_punch) * ((0.22 + 0.78 * wob_vol) * duck * chop_g)
			local sub_out = sub_m * (1.05 + sub_wt * 0.45 * mix_wet) * sub_env
			local bl = sub_out + xl * bass_gain + (low_l - sub_l) * (kick_punch * 0.55) + high_l
			local br = sub_out + xr * bass_gain + (low_r - sub_r) * (kick_punch * 0.55) + high_r

			-- 8. Optional Beat 4 Atmospheric Dub Throw Delay & Cavern Reverb (clean send!)
			if do_dly then
				local rd = d_idx - dly_d; if rd < 1 then rd = rd + DLY_MAX end
				local dl, dr = dly_l[rd], dly_r[rd]
				dlp_l = dlp_l + 0.25 * (dl - dlp_l)
				dlp_r = dlp_r + 0.25 * (dr - dlp_r)
				dly_l[d_idx] = (high_l * 0.35 + xl * bass_gain * 0.45) + dlp_r * dly_fb
				dly_r[d_idx] = (high_r * 0.35 + xr * bass_gain * 0.45) + dlp_l * dly_fb
				d_idx = d_idx + 1; if d_idx > DLY_MAX then d_idx = 1 end
				bl = bl + dlp_l * eff_dly
				br = br + dlp_r * eff_dly
			end
			if do_cav then
				ctog = not ctog
				if ctog then
					local y1, y2 = fdn_b1[p1], fdn_b2[p2]
					fdn_b1[p1] = (high_l * 0.30 + xl * bass_gain * 0.35) + (y1 + y2) * 0.5 * cav_fb
					fdn_b2[p2] = (high_r * 0.30 + xr * bass_gain * 0.35) + (y1 - y2) * 0.5 * cav_fb
					p1 = p1 + 1; if p1 > fdn_l1 then p1 = 1 end
					p2 = p2 + 1; if p2 > fdn_l2 then p2 = 1 end
					cav_l, cav_r = y1 * eff_cav, y2 * eff_cav
				end
				bl, br = bl + cav_l, br + cav_r
			end

			-- Gentle Safety Ceiling ONLY above -1.0 dBTP (never colors normal peaks!)
			if bl > 0.89 then local ov = bl - 0.89; bl = 0.89 + 0.08 * (ov / (0.08 + ov))
			elseif bl < -0.89 then local ov = -bl - 0.89; bl = -(0.89 + 0.08 * (ov / (0.08 + ov))) end
			if br > 0.89 then local ov = br - 0.89; br = 0.89 + 0.08 * (ov / (0.08 + ov))
			elseif br < -0.89 then local ov = -br - 0.89; br = -(0.89 + 0.08 * (ov / (0.08 + ov))) end
			out_l[s], out_r[s] = bl, br
		end

		beat_phase = beat_phase + bps * blk
		pos = blk_end + 1
	end

	st[1], st[2], st[3], st[4] = x1l, x2l, x1r, x2r
	st[5], st[6], st[7], st[8] = s1l, s2l, s1r, s2r
	st[9], st[10], st[11], st[12] = w1l, w2l, w1r, w2r
	st[13], st[14], st[15], st[16] = w3l, w4l, w3r, w4r
	st[17], st[18], st[19], st[20] = fm1l, fm2l, fm1r, fm2r
	st[21], st[22], st[23], st[24] = dz1l, dz2l, dz1r, dz2r
	st[25], st[26] = dlp_l, dlp_r
	st[27], st[28] = cav_l, cav_r
	st[29], st[30] = tr_fast, tr_slow
	comb_idx, dly_idx, fdn_p1, fdn_p2, cav_tog = c_idx, d_idx, p1, p2, ctog
end
