ardour {
	["type"] = "dsp",
	name = "HypnoMix Dubstep",
	category = "Effect",
	author = "HypnoMix Studio",
	license = "MIT",
	description = [[Pro-grade Musical Dubstep Wobble Engine (v4). Combines a chest-caving mono sub pulse (<105 Hz), thick 110–320 Hz analog low-mid wobble body, glossy fizz-free 24 dB/oct resonant wobble sweep (<=2.6 kHz), dynamic vocal-band notching, side-channel pad ducking to carve arrangement space, and kick/snare transient snap.]]
}

function dsp_ioconfig()
	return { { audio_in = 2, audio_out = 2 } }
end

function dsp_options()
	return { time_info = true }
end

function dsp_params()
	return {
		{ ["type"] = "input", name = "Wobble Depth",     min = 0.0,  max = 1.0,   default = 0.78 }, -- 1
		{ ["type"] = "input", name = "Wobble Rate",      min = 0,    max = 7,     default = 3, integer = true, scalepoints = {
			["1/1"] = 0, ["1/2"] = 1, ["1/4"] = 2, ["1/8"] = 3, ["1/8T"] = 4, ["1/16"] = 5, ["1/16T"] = 6, ["1/32"] = 7
		}}, -- 2
		{ ["type"] = "input", name = "Wobble Resonance", min = 0.0,  max = 1.0,   default = 0.48 }, -- 3
		{ ["type"] = "input", name = "Formant Growl",    min = 0.0,  max = 1.0,   default = 0.35 }, -- 4
		{ ["type"] = "input", name = "Vowel Morph",      min = 0.0,  max = 1.0,   default = 0.44 }, -- 5
		{ ["type"] = "input", name = "Pre-Grit / Crunch",min = 0.0,  max = 1.0,   default = 0.38 }, -- 6
		{ ["type"] = "input", name = "Metallic Comb",    min = 0.0,  max = 1.0,   default = 0.00 }, -- 7
		{ ["type"] = "input", name = "Phase Disperser",  min = 0.0,  max = 1.0,   default = 0.00 }, -- 8
		{ ["type"] = "input", name = "OTT Squash",       min = 0.0,  max = 1.0,   default = 0.48 }, -- 9
		{ ["type"] = "input", name = "Half-Time Pump",   min = 0.0,  max = 1.0,   default = 0.58 }, -- 10
		{ ["type"] = "input", name = "Dubstep Chop",     min = 0.0,  max = 1.0,   default = 0.00 }, -- 11
		{ ["type"] = "input", name = "Dub Throw Delay",  min = 0.0,  max = 1.0,   default = 0.14 }, -- 12
		{ ["type"] = "input", name = "Cavern Reverb",    min = 0.0,  max = 1.0,   default = 0.00 }, -- 13
		{ ["type"] = "input", name = "Hyper Width",      min = 0.0,  max = 1.0,   default = 0.35 }, -- 14
		{ ["type"] = "input", name = "Sub Weight",       min = 0.0,  max = 1.0,   default = 0.55 }, -- 15
		{ ["type"] = "input", name = "Dry/Wet Mix",      min = 0.0,  max = 1.0,   default = 1.00 }, -- 16
		{ ["type"] = "input", name = "Sub Split Hz",     min = 70.0, max = 180.0, default = 105.0, unit = "Hz" }, -- 17
		{ ["type"] = "input", name = "Apply To",         min = 0,    max = 3,     default = 2, integer = true, scalepoints = {
			["Full Track"] = 0, ["Bass + Mids"] = 1, ["Bass Only"] = 2, ["Sides Only"] = 3
		}}, -- 18
		{ ["type"] = "input", name = "Wobble Shape",     min = 0,    max = 3,     default = 1, integer = true, scalepoints = {
			["Sine"] = 0, ["Saw Down"] = 1, ["Ramp Up"] = 2, ["Square"] = 3
		}}, -- 19
		{ ["type"] = "input", name = "Grit Mode",        min = 0,    max = 3,     default = 0, integer = true, scalepoints = {
			["Tube Growl"] = 0, ["Wavefold"] = 1, ["Hard Clip"] = 2, ["Bitcrush"] = 3
		}}, -- 20
		{ ["type"] = "input", name = "Comb Pitch Hz",    min = 45.0, max = 420.0, default = 165.0, unit = "Hz" }, -- 21
		{ ["type"] = "input", name = "Pump Rate",        min = 0,    max = 2,     default = 0, integer = true, scalepoints = {
			["Half-Time 1/2"] = 0, ["4-on-Floor 1/4"] = 1, ["Double-Time 1/8"] = 2
		}}, -- 22
		{ ["type"] = "input", name = "Chop Division",    min = 0,    max = 3,     default = 2, integer = true, scalepoints = {
			["1/4"] = 0, ["1/8"] = 1, ["1/8T"] = 2, ["1/16"] = 3
		}}, -- 23
		{ ["type"] = "input", name = "Delay Division",   min = 0,    max = 3,     default = 1, integer = true, scalepoints = {
			["1/8"] = 0, ["3/16"] = 1, ["1/4"] = 2, ["1/8T"] = 3
		}}, -- 24
		{ ["type"] = "input", name = "Delay Feedback",   min = 0.0,  max = 0.85,  default = 0.42 }, -- 25
		{ ["type"] = "input", name = "Host BPM",         min = 60.0, max = 220.0, default = 140.0, unit = "BPM" }, -- 26
		{ ["type"] = "input", name = "Auto Pump",        min = 0,    max = 1,     default = 1, toggled = true }, -- 27
		{ ["type"] = "input", name = "Auto Upbeat Push", min = 0.0,  max = 1.0,   default = 0.90 }, -- 28
		{ ["type"] = "input", name = "Auto Rest Chance", min = 0.0,  max = 1.0,   default = 0.60 }, -- 29 (Phrase Morph: 0=Steady, 0.5=Call&Response, 1=Drawn Sweeps)
		{ ["type"] = "input", name = "Auto Return Bars", min = 0,    max = 1,     default = 0, integer = true, scalepoints = {
			["1/2 Bar"] = 0, ["1 Bar"] = 1
		}}, -- 30
	}
end

local srate = 48000.0
local sin, cos, tan, abs, floor = math.sin, math.cos, math.tan, math.abs, math.floor
local PI, TWO_PI = math.pi, 2.0 * math.pi
local CTRL_BLOCK = 32

local DIV_CPB   = { 0.25, 0.5, 1.0, 2.0, 3.0, 4.0, 6.0, 8.0 }
local PUMP_MULT = { 0.5, 1.0, 2.0 }
local CHOP_CPB  = { 1.0, 2.0, 3.0, 4.0 }
local DLY_BEATS = { 0.5, 0.75, 1.0, 0.3333333 }

local COMB_MAX = 2048
local DLY_MAX  = 48000
local FDN_MAX  = 4096
local SHM_SIZE = COMB_MAX * 2 + DLY_MAX * 2 + FDN_MAX * 2
local cmem     = nil

local comb_l, comb_r, dly_l, dly_r, fdn_b1, fdn_b2 = nil, nil, nil, nil, nil, nil
local comb_idx, dly_idx, fdn_p1, fdn_p2 = 1, 1, 1, 1
local fdn_l1, fdn_l2 = 1327, 1789
local cav_tog = false

local beat_phase = 0.0
local lfo_smooth = 0.5
local fill_smooth = 0.0
local pocket_smooth = 1.0
local prev_wob_g, prev_side_g, prev_sub_g = 0.0, 1.0, 1.0

-- Flat scalar filter state (56 slots, zero allocations in dsp_run!)
local st = {}
for i = 1, 56 do st[i] = 0.0 end
local sr_cnt, sr_hold = 0, 0.0
local P = {}
local C = {}

function dsp_init(rate)
	srate = (rate and rate > 8000) and rate or 48000.0
	fdn_l1 = floor(srate * 0.0279)
	fdn_l2 = floor(srate * 0.0373)
	if fdn_l1 >= FDN_MAX then fdn_l1 = FDN_MAX - 8 end
	if fdn_l2 >= FDN_MAX then fdn_l2 = FDN_MAX - 8 end
	if not cmem then cmem = ARDOUR.DSP.DspShm(SHM_SIZE) end
	cmem:clear()
	local o = 0
	comb_l = cmem:to_float(o):array(); o = o + COMB_MAX
	comb_r = cmem:to_float(o):array(); o = o + COMB_MAX
	dly_l  = cmem:to_float(o):array(); o = o + DLY_MAX
	dly_r  = cmem:to_float(o):array(); o = o + DLY_MAX
	fdn_b1 = cmem:to_float(o):array(); o = o + FDN_MAX
	fdn_b2 = cmem:to_float(o):array()
	comb_idx, dly_idx, fdn_p1, fdn_p2 = 1, 1, 1, 1
	cav_tog = false
	beat_phase = 0.0
	lfo_smooth = 0.5
	fill_smooth = 0.0
	pocket_smooth = 1.0
	prev_wob_g, prev_side_g, prev_sub_g = 0.0, 1.0, 1.0
	for i = 1, 56 do st[i] = 0.0 end
	st[31] = 0.05
	sr_cnt, sr_hold = 0, 0.0
end

local function clamp(x, lo, hi)
	if x < lo then return lo elseif x > hi then return hi else return x end
end

local function soft_tanh(x)
	if x > 3.0 then return 1.0 elseif x < -3.0 then return -1.0 end
	local x2 = x * x
	return x * (27.0 + x2) / (27.0 + 9.0 * x2)
end

local function svf_coeff(fc, k)
	local g = tan(PI * clamp(fc, 30.0, srate * 0.42) / srate)
	local a1 = 1.0 / (1.0 + g * (g + k))
	return a1, g * a1, g * g * a1
end

-- Continuous 4-Bar Dubstep Phrase Morph Engine (`morph` 0.0 = Steady Bounce -> 0.5 = Call & Response -> 1.0 = Long Drawn Sweeps!):
--   morph < 0.25: Steady preset bounce (e.g. Riddim Bounce 1/8) with subtle Beat-4 turnaround
--   0.25..0.65:   Call & Response (1/2-note slow rising swells -> Beat-3 snare pocket -> Beat-4 sparse 1/8 / 1/8T)
--   morph >= 0.65: Long Drawn Sweeps (multi-beat 1/1 & 2-bar growing filter/formant sweeps, fast 1/8T->1/16 ONLY on ending upbeats before big downbeat!)
local function auto_wobble_phrase(bpos, base_idx, push, morph, ret_bars)
	local bar_num  = floor(bpos * 0.25) % 4
	local bar_beat = bpos - floor(bpos * 0.25) * 4.0
	local m = clamp(morph or 0.55, 0.0, 1.0)

	-- 1. STEADY MODE (morph < 0.25): keeps the user's preset bounce (like Riddim Bounce) tight & steady!
	if m < 0.25 then
		if bar_num == 3 and bar_beat >= 3.0 and push > 0.35 then
			return (bar_beat >= 3.5) and DIV_CPB[6] or DIV_CPB[5], 0.85, -1, 1.0
		end
		return DIV_CPB[base_idx], 0.0, -1, 1.0
	end

	-- 2. LONG DRAWN SWEEPS MODE (morph >= 0.65): huge 2-bar / 1-bar slow growing sweeps + sparse fast ending upbeats ONLY!
	if m >= 0.65 then
		local p2 = (bpos % 8.0) -- 2-bar (8-beat) mega-phrase!
		if bar_num == 0 or bar_num == 1 then
			-- Bars 1-2: 6.5 beats of slow, drawn-out growing filter/formant sweep -> 1.2 beats sparse triplet turnaround -> micro-breath!
			if p2 < 6.5 then
				return 0.1538, (p2 / 6.5) * 0.35, 2, 1.0  -- 1 slow continuous 6.5-beat rising sweep!
			elseif p2 < 7.82 then
				return (push > 0.45) and DIV_CPB[5] or DIV_CPB[4], 0.85, 1, 1.0 -- occasional fast 1/8T upbeat wobble!
			else
				return DIV_CPB[5], 0.85, 1, 0.16          -- crisp micro-breath right before Bar 3 downbeat!
			end
		else
			-- Bars 3-4: 5.5 beats of deep drawn-out growing sweep -> Beat 3 build -> 1/8T->1/16 BIG ending upbeat -> pre-drop breath!
			if p2 < 5.5 then
				return 0.1818, (p2 / 5.5) * 0.40, 2, 1.0  -- 5.5-beat drawn-out rising sweep!
			elseif p2 < 6.5 then
				return DIV_CPB[3], 0.35, 1, 0.60          -- Beat 3 snare pocket
			elseif p2 < 7.25 then
				return DIV_CPB[5], 0.90, 1, 1.0           -- ending upbeat 1/8T triplet growl!
			elseif p2 < 7.84 then
				return (push > 0.55) and DIV_CPB[6] or DIV_CPB[5], 1.0, 1, 1.0 -- fast 1/16 roll + dub throw!
			else
				return DIV_CPB[6], 1.0, 1, 0.12           -- pre-drop micro-breath right before Bar 1 BIG downbeat!
			end
		end
	end

	-- 3. CALL & RESPONSE MODE (0.25 <= morph < 0.65): slow 1/2 & 1/1 growing downbeat sweeps + sparse Beat-4 fast wobbles!
	if bar_num == 0 then
		if bar_beat < 2.0 then return DIV_CPB[2], 0.0, 2, 1.0 end
		if bar_beat < 3.0 then return DIV_CPB[3], 0.0, 1, 0.55 end
		if bar_beat < 3.5 then return DIV_CPB[3], 0.15, 1, 0.80 end
		return DIV_CPB[4], 0.40, 1, 1.0
	elseif bar_num == 1 then
		if bar_beat < 2.0 then return DIV_CPB[2], 0.0, 0, 1.0 end
		if bar_beat < 3.0 then return DIV_CPB[3], 0.0, 1, 0.60 end
		if bar_beat >= 3.90 and push > 0.35 then return DIV_CPB[5], 0.80, 1, 0.20 end
		if push > 0.35 then return DIV_CPB[5], 0.72, 1, 1.0 end
		return DIV_CPB[4], 0.45, 1, 1.0
	elseif bar_num == 2 then
		if bar_beat < 2.5 then return DIV_CPB[1], 0.22, 2, 1.0 end
		if bar_beat < 3.5 then return DIV_CPB[3], 0.0, 1, 0.50 end
		return DIV_CPB[4], 0.45, 1, 1.0
	else
		if bar_beat < 2.0 then return DIV_CPB[2], 0.15, 2, 1.0 end
		if bar_beat < 3.0 then return DIV_CPB[4], 0.45, 1, 0.80 end
		if bar_beat < 3.5 then return (push > 0.35) and DIV_CPB[5] or DIV_CPB[4], 0.85, 1, 1.0 end
		if bar_beat < 3.86 then return (push > 0.60) and DIV_CPB[6] or DIV_CPB[5], 1.0, 1, 1.0 end
		return DIV_CPB[6], 1.0, 1, 0.14
	end
end

local function read_params(ctrl)
	P.wobble    = clamp(ctrl[1]  or 0.78, 0.0, 1.0)
	P.wob_rate  = clamp(floor((ctrl[2] or 3) + 0.5), 0, 7) + 1
	P.wob_res   = clamp(ctrl[3]  or 0.48, 0.0, 1.0)
	P.formant   = clamp(ctrl[4]  or 0.35, 0.0, 1.0)
	P.vowel     = clamp(ctrl[5]  or 0.44, 0.0, 1.0)
	P.grit      = clamp(ctrl[6]  or 0.38, 0.0, 1.0)
	P.comb_m    = clamp(ctrl[7]  or 0.00, 0.0, 1.0)
	P.disp_m    = clamp(ctrl[8]  or 0.00, 0.0, 1.0)
	P.ott_m     = clamp(ctrl[9]  or 0.48, 0.0, 1.0)
	P.pump_amt  = clamp(ctrl[10] or 0.58, 0.0, 1.0)
	P.chop_m    = clamp(ctrl[11] or 0.00, 0.0, 1.0)
	P.dly_m     = clamp(ctrl[12] or 0.14, 0.0, 1.0)
	P.cav_m     = clamp(ctrl[13] or 0.00, 0.0, 1.0)
	P.wid_m     = clamp(ctrl[14] or 0.35, 0.0, 1.0)
	P.sub_wt    = clamp(ctrl[15] or 0.55, 0.0, 1.0)
	P.mix_wet   = clamp(ctrl[16] or 1.00, 0.0, 1.0)
	P.sub_hz    = clamp(ctrl[17] or 105.0, 70.0, 180.0)
	P.apply_to  = clamp(floor((ctrl[18] or 2) + 0.5), 0, 3)
	P.wob_shape = clamp(floor((ctrl[19] or 1) + 0.5), 0, 3)
	P.grit_mode = clamp(floor((ctrl[20] or 0) + 0.5), 0, 3)
	P.comb_hz   = clamp(ctrl[21] or 165.0, 45.0, 420.0)
	P.pump_ri   = clamp(floor((ctrl[22] or 0) + 0.5), 0, 2) + 1
	P.chop_di   = clamp(floor((ctrl[23] or 2) + 0.5), 0, 3) + 1
	P.dly_di    = clamp(floor((ctrl[24] or 1) + 0.5), 0, 3) + 1
	P.dly_fb    = clamp(ctrl[25] or 0.42, 0.0, 0.85)
	P.bpm       = clamp(ctrl[26] or 140.0, 60.0, 220.0)
	P.auto_on   = (ctrl[27] or 1) >= 0.5
	P.auto_push = clamp(ctrl[28] or 0.90, 0.0, 1.0)
	P.auto_rest = clamp(ctrl[29] or 0.60, 0.0, 1.0)
	P.auto_ret  = clamp(ctrl[30] or 0.0,  0.0, 1.0)
	if time ~= nil then
		if time.tempo ~= nil and time.tempo >= 40.0 and time.tempo <= 240.0 then P.bpm = time.tempo end
		if time.beat ~= nil and time.beat_end ~= nil and time.beat_end > time.beat then beat_phase = time.beat end
	end
	C.ba1, C.ba2, C.ba3 = svf_coeff(380.0, 2.0)   -- EXACT ZERO-RIPPLE LR2 crossover (380 Hz): Bass (<380 Hz) vs 100% Clean Vocals & Snare (>380 Hz)!
	C.sa1, C.sa2, C.sa3 = svf_coeff(P.sub_hz, 2.0) -- exact LR2 mono sub split
	C.ha1, C.ha2, C.ha3 = svf_coeff(155.0, 1.4142) -- 155 Hz HP on growl harmonics (separates mono sub cleanly!)
	C.va1, C.va2, C.va3 = svf_coeff(1750.0, 0.90)  -- center-vocal activity detector & dynamic vocal-pocket notch
	C.ca1, C.ca2, C.ca3 = svf_coeff(3200.0, 1.4142) -- 3.2 kHz glossy ceiling (lets crisp Riddim upbeat bite shine, zero harsh fizz!)
	C.pa1, C.pa2, C.pa3 = svf_coeff(245.0, 1.15)   -- 245 Hz mud-scoop BP on growl (carves out 200-350 Hz boxiness!)
	C.comb_d = floor(clamp(srate / P.comb_hz, 16.0, COMB_MAX - 4.0))
	C.dly_d  = floor(clamp((60.0 / P.bpm) * DLY_BEATS[P.dly_di] * srate, 64.0, DLY_MAX - 4.0))
	C.disp_a = 0.28 + P.disp_m * 0.44
	C.cfb    = 0.22 + P.comb_m * 0.45
	C.synth_drive = 2.0 + P.grit * 2.8
	C.cav_fb = 0.68 + P.cav_m * 0.18
end

local function eval_block(blk)
	local cpb, fill_tgt, shape_ov, pocket_tgt
	if P.auto_on then
		cpb, fill_tgt, shape_ov, pocket_tgt = auto_wobble_phrase(beat_phase, P.wob_rate, P.auto_push, P.auto_rest, P.auto_ret)
	else
		cpb, fill_tgt, shape_ov, pocket_tgt = DIV_CPB[P.wob_rate], 0.0, -1, 1.0
	end
	fill_smooth = fill_smooth + 0.18 * (fill_tgt - fill_smooth)
	pocket_smooth = pocket_smooth + 0.16 * (pocket_tgt - pocket_smooth)

	local lfo_ph = (beat_phase * cpb) % 1.0
	local eff_shape = (shape_ov >= 0) and shape_ov or P.wob_shape
	local raw_lfo
	if eff_shape == 0 then
		raw_lfo = 0.5 - 0.5 * cos(TWO_PI * lfo_ph)
	elseif eff_shape == 1 then
		-- Smooth-attack snappy dubstep WUB (10% cosine attack -> zero clicks, crisp exponential snap down)
		raw_lfo = (lfo_ph < 0.10) and (0.5 - 0.5 * cos(PI * (lfo_ph * 10.0))) or (((1.0 - lfo_ph) * 1.111) ^ 1.85)
	elseif eff_shape == 2 then
		-- Slow growing dubstep filter swell (smooth exponential rise 0 -> 1 across the downbeat, soft 10% release!)
		raw_lfo = (lfo_ph > 0.90) and (0.5 + 0.5 * cos(PI * ((lfo_ph - 0.90) * 10.0))) or ((lfo_ph * 1.111) ^ 1.55)
	else
		if lfo_ph < 0.06 then raw_lfo = lfo_ph * 16.667
		elseif lfo_ph < 0.44 then raw_lfo = 1.0
		elseif lfo_ph < 0.50 then raw_lfo = 1.0 - (lfo_ph - 0.44) * 16.667
		else raw_lfo = 0.0 end
	end
	lfo_smooth = lfo_smooth + 0.36 * (raw_lfo - lfo_smooth)
	local lfo_01 = lfo_smooth

	-- Glossy 24 dB/oct Resonant Wobble (dramatic drawn sweeps + razor-sharp Riddim bite on fast ending-upbeat fills!)
	local eff_wob = P.wobble * P.mix_wet
	local fill_lift = 1.0 + fill_smooth * 0.55
	local wob_fc = clamp(150.0 * (19.0 ^ ((1.0 - eff_wob) * 0.25 + eff_wob * lfo_01)) * fill_lift, 135.0, 3300.0)
	C.wa1, C.wa2, C.wa3 = svf_coeff(wob_fc, 1.12 - P.wob_res * 0.72)
	C.bp_mix = 0.50 + P.wob_res * 0.58 + fill_smooth * 0.38

	-- Expressive LFO-Synced Vowel/Throat Formant Sweep (520 -> 2550 Hz, extra sharp on ending-upbeat fills!)
	local vpos = clamp(P.vowel * 0.20 + lfo_01 * 0.80 * eff_wob, 0.0, 1.0)
	C.fa1, C.fa2, C.fa3 = svf_coeff(520.0 * (4.9 ^ vpos), 0.30)
	C.lfo_01 = lfo_01
	C.fill_sm = fill_smooth

	-- Tight Half-Time Sidechain Pump (cleans space on Beat 1 kick & Beat 3 snare!)
	local duck = 1.0
	local eff_pump = P.pump_amt * P.mix_wet
	if eff_pump > 0.01 then
		local pp = (beat_phase * PUMP_MULT[P.pump_ri]) % 1.0
		local u = clamp((pp - 0.035) * 3.4, 0.0, 1.0)
		local env = (pp < 0.035) and (0.5 + 0.5 * cos(PI * (pp * 28.57))) or (u * u)
		duck = (1.0 - eff_pump * 0.90) + (eff_pump * 0.90) * env
	end

	local chop_g = 1.0
	if P.chop_m > 0.02 then
		local cph = (beat_phase * CHOP_CPB[P.chop_di]) % 1.0
		chop_g = (cph < (0.55 - P.chop_m * 0.20)) and 1.0 or (1.0 - P.chop_m * P.mix_wet * 0.85)
	end

	-- Singing 12 dB/oct Resonant Wobble on <380 Hz Bass band (85 Hz -> 720 Hz = clean sub/bass movement, zero vocal mud!)
	local m_fc = clamp(85.0 * (8.5 ^ ((1.0 - eff_wob) * 0.30 + eff_wob * lfo_01)), 80.0, 820.0)
	C.mwa1, C.mwa2, C.mwa3 = svf_coeff(m_fc, 1.15 - P.wob_res * 0.52)
	C.mbp = 0.32 + P.wob_res * 0.42

	-- Clean, unmistakable rhythmic groove envelope (keeps 245 Hz scoop & 90% drum sidechain!)
	local wob_env = (0.06 + 0.94 * (lfo_01 ^ 0.92)) * duck * chop_g * pocket_smooth
	-- Bold, dramatic sweep presence + +4 dB sharp Riddim bite on sparse fast ending-upbeat fills!
	local tgt_wob = eff_wob * (1.35 + P.ott_m * 0.45 + fill_smooth * 0.75) * wob_env
	-- Dip stereo Side pads cleanly whenever the bass sweep opens up so vocals + sweeps NEVER fight!
	local tgt_side = (P.apply_to == 0) and 1.0 or ((1.0 - eff_wob * 0.48 * lfo_01 * pocket_smooth) * (0.42 + 0.58 * duck) * chop_g)
	-- <380 Hz Bass band pulses cleanly in sync with the sweeps & upbeat fills!
	local tgt_sub = (1.0 - eff_wob * 0.78 * (1.0 - wob_env)) * (0.38 + 0.62 * duck) * chop_g
	-- >380 Hz Center Vocal & Snare stays 100% pristine & open!
	C.mid_g = (1.0 - eff_pump * 0.08 * (1.0 - duck)) * (1.0 - P.chop_m * P.mix_wet * 0.55 * (1.0 - chop_g))
	-- Side-channel resonant wobble cutoff (240 Hz -> 4200 Hz)
	local s_fc = clamp(240.0 * (17.0 ^ ((1.0 - eff_wob) * 0.40 + eff_wob * lfo_01)), 180.0, 4600.0)
	C.swa1, C.swa2, C.swa3 = svf_coeff(s_fc, 1.15 - P.wob_res * 0.65)

	local inv = 1.0 / blk
	C.dw = (tgt_wob - prev_wob_g) * inv
	C.dsd = (tgt_side - prev_side_g) * inv
	C.ds = (tgt_sub - prev_sub_g) * inv
	C.eff_dly = P.dly_m * P.mix_wet * (0.26 + 0.38 * fill_smooth)
	C.eff_cav = P.cav_m * P.mix_wet * (0.20 + 0.28 * fill_smooth)
end

function dsp_runmap(bufs, in_map, out_map, n_samples, offset)
	local ctrl = CtrlPorts:array()
	local in_c1  = in_map:get(ARDOUR.DataType("audio"), 0)
	local in_c2  = in_map:get(ARDOUR.DataType("audio"), 1)
	local out_c1 = out_map:get(ARDOUR.DataType("audio"), 0)
	local out_c2 = out_map:get(ARDOUR.DataType("audio"), 1)
	if in_c1 == ARDOUR.ChanMapping.Invalid or out_c1 == ARDOUR.ChanMapping.Invalid then return end

	local in_l  = bufs:get_audio(in_c1):data(offset):array()
	local in_r  = bufs:get_audio(in_c2 ~= ARDOUR.ChanMapping.Invalid and in_c2 or in_c1):data(offset):array()
	local out_l = bufs:get_audio(out_c1):data(offset):array()
	local out_r = bufs:get_audio(out_c2 ~= ARDOUR.ChanMapping.Invalid and out_c2 or out_c1):data(offset):array()

	read_params(ctrl)
	if P.mix_wet <= 0.001 then
		for s = 1, n_samples do out_l[s] = in_l[s]; out_r[s] = in_r[s] end
		return
	end

	local bps = P.bpm / (60.0 * srate)
	local do_form = P.formant > 0.02
	local do_comb = P.comb_m > 0.02
	local do_disp = P.disp_m > 0.02
	local do_wid  = P.wid_m > 0.02
	local do_dly  = P.dly_m > 0.02
	local do_cav  = P.cav_m > 0.02
	local is_master_mode = (P.apply_to ~= 0)
	local pos = 1

	while pos <= n_samples do
		local blk_end = pos + CTRL_BLOCK - 1
		if blk_end > n_samples then blk_end = n_samples end
		local blk = blk_end - pos + 1
		eval_block(blk)

		local cw, csd, cs = prev_wob_g, prev_side_g, prev_sub_g
		local dw, dsd, ds = C.dw, C.dsd, C.ds
		local v1, v2, v3

		for s = pos, blk_end do
			cw = cw + dw; csd = csd + dsd; cs = cs + ds
			local rl, rr = in_l[s], in_r[s]

			-- 1. EXACT ZERO-RIPPLE LR2 CROSSOVER (880 Hz): Bass+Chords (<880 Hz) vs Pristine Vocal Air+Snare Crack (>880 Hz)!
			v3 = rl - st[2]; v1 = C.ba1 * st[1] + C.ba2 * v3; v2 = st[2] + C.ba2 * st[1] + C.ba3 * v3
			st[1] = 2.0 * v1 - st[1]; st[2] = 2.0 * v2 - st[2]
			local bl0 = v2
			local hl0 = -(rl - 2.0 * v1 - v2) -- exact LR2 inverted HP: bl0 + hl0 == flat 0.00 dB!
			v3 = rr - st[4]; v1 = C.ba1 * st[3] + C.ba2 * v3; v2 = st[4] + C.ba2 * st[3] + C.ba3 * v3
			st[3] = 2.0 * v1 - st[3]; st[4] = 2.0 * v2 - st[4]
			local br0 = v2
			local hr0 = -(rr - 2.0 * v1 - v2)

			-- Clean Mono Sub (<sub_hz)
			v3 = bl0 - st[6]; v1 = C.sa1 * st[5] + C.sa2 * v3; v2 = st[6] + C.sa2 * st[5] + C.sa3 * v3
			st[5] = 2.0 * v1 - st[5]; st[6] = 2.0 * v2 - st[6]
			local sub_l = v2
			v3 = br0 - st[8]; v1 = C.sa1 * st[7] + C.sa2 * v3; v2 = st[8] + C.sa2 * st[7] + C.sa3 * v3
			st[7] = 2.0 * v1 - st[7]; st[8] = 2.0 * v2 - st[8]
			local sub_m = 0.5 * (sub_l + v2)

			-- 2. Aggressive Kick / Snare Transient Sidechain -> carves space so every kick & snare SNAPS above the sweeps!
			local mag = abs(rl) + abs(rr)
			st[29] = st[29] + ((mag > st[29]) and 0.16 or 0.0045) * (mag - st[29])
			st[30] = st[30] + 0.0010 * (mag - st[30])
			local raw_hit = clamp((st[29] - st[30] * 1.28) * 5.2, 0.0, 1.0)
			st[44] = st[44] + ((raw_hit > st[44]) and 0.09 or 0.0032) * (raw_hit - st[44])
			local drum_hit = st[44]
			local drum_duck = 1.0 - drum_hit * 0.90

			-- 2b. Center-Vocal Activity Detector (1.75 kHz Mid BP) -> drives dynamic vocal-band NOTCH (keeps low-mid body 100%!)
			local mid_s = 0.5 * (rl + rr)
			local side_s = 0.5 * (rl - rr)
			local vox_notch = 0.0
			if is_master_mode then
				v3 = mid_s - st[22]; v1 = C.va1 * st[21] + C.va2 * v3; v2 = st[22] + C.va2 * st[21] + C.va3 * v3
				st[21] = 2.0 * v1 - st[21]; st[22] = 2.0 * v2 - st[22]
				local vmag = abs(v1)
				st[43] = st[43] + ((vmag > st[43]) and 0.008 or 0.0006) * (vmag - st[43])
				vox_notch = clamp((st[43] - 0.03) * 6.5, 0.0, 0.88)
			end

			-- 3. INPUT-LEVEL-MATCHED ANALOG DUBSTEP GROWL ENGINE (works equally well on -18 LUFS tracks AND -6 LUFS mastered mixes!)
			local bm = 0.5 * (bl0 + br0)
			local bmag = abs(bm)
			st[31] = st[31] + ((bmag > st[31]) and 0.018 or 0.0006) * (bmag - st[31])
			local in_lvl = clamp(st[30] * 0.55, 0.05, 0.48) -- tracks actual master/track RMS so growl is NEVER buried!
			local agc = clamp(0.38 / (st[31] + 0.018), 0.5, 9.0)
			local nm = bm * agc
			local am = abs(nm)
			st[32] = st[32] + 0.002 * (am - st[32])
			local oct1 = am - st[32] -- clean in-key 2nd/4th harmonic octave

			-- Warm, thick fundamental + octave blend -> 4 iconic Dubstep synthesis modes!
			local xm = nm * 0.85 + oct1 * (0.68 + P.grit * 0.45)
			-- 4-stage cascaded Phase Disperser BEFORE saturation (like Kilohearts Disperser -> oily liquid "laser-whip" Riddim/Color Bass transient!)
			if do_disp then
				local da = C.disp_a
				local d1 = -da * xm + st[49]; st[49] = xm + da * d1
				local d2 = -da * d1 + st[50]; st[50] = d1 + da * d2
				local d3 = -da * d2 + st[51]; st[51] = d2 + da * d3
				local d4 = -da * d3 + st[52]; st[52] = d3 + da * d4
				xm = xm + (d4 - xm) * (P.disp_m * P.mix_wet * 0.88)
			end
			if P.grit_mode == 1 then
				-- Self-FM Metallic Tearout Wavefold (Excision / Svdden Death metallic growl!)
				local dr = clamp(xm * C.synth_drive * 0.72, -2.8, 2.8)
				xm = sin(dr + sin(dr * 2.0) * (0.55 + P.grit * 0.65)) * 0.86
			elseif P.grit_mode == 2 then
				-- Tight Punchy Hard Clip
				xm = soft_tanh(xm * C.synth_drive * 1.25 + 0.18) - 0.16
			elseif P.grit_mode == 3 then
				-- True Sample-and-Hold Downsampling / Redux (Skrillex "YoI" digital vocal spit!)
				local sr_div = floor(4.0 + P.grit * 10.0) -- 4..14 samples (~3.4..12 kHz effective rate)
				sr_cnt = sr_cnt + 1
				if sr_cnt >= sr_div then
					sr_cnt = 0
					sr_hold = soft_tanh(xm * C.synth_drive * 1.1)
				end
				xm = soft_tanh(xm * C.synth_drive) * 0.35 + sr_hold * 0.65
			else
				-- Smooth Analog Tube Growl (warm even + odd harmonics)
				xm = soft_tanh(xm * C.synth_drive + 0.20) - 0.18
			end
			local gate = clamp(st[31] * 26.0, 0.0, 1.0) * (0.45 + in_lvl * 1.85)
			xm = xm * gate

			-- 4. 110 Hz HP on growl + Chest-Caving 175 Hz Low-Mid Body Boost!
			v3 = xm - st[18]; v1 = C.ha1 * st[17] + C.ha2 * v3; v2 = st[18] + C.ha2 * st[17] + C.ha3 * v3
			st[17] = 2.0 * v1 - st[17]; st[18] = 2.0 * v2 - st[18]
			xm = xm - 1.4142 * v1 - v2

			-- 245 Hz low-mid mud scoop on the growl layer -> eliminates 200-350 Hz boxiness & keeps vocals crystal clear!
			v3 = xm - st[20]; v1 = C.pa1 * st[19] + C.pa2 * v3; v2 = st[20] + C.pa2 * st[19] + C.pa3 * v3
			st[19] = 2.0 * v1 - st[19]; st[20] = 2.0 * v2 - st[20]
			xm = xm - v1 * 0.42

			-- 5. Glossy 24 dB/oct (2-stage cascaded) Resonant ZDF-SVF Wobble Sweep (150 Hz -> 2500 Hz)
			v3 = xm - st[10]; v1 = C.wa1 * st[9] + C.wa2 * v3; v2 = st[10] + C.wa2 * st[9] + C.wa3 * v3
			st[9] = 2.0 * v1 - st[9]; st[10] = 2.0 * v2 - st[10]
			v3 = v2 - st[12]; v1 = C.wa1 * st[11] + C.wa2 * v3; v2 = st[12] + C.wa2 * st[11] + C.wa3 * v3
			st[11] = 2.0 * v1 - st[11]; st[12] = 2.0 * v2 - st[12]
			xm = v2 + v1 * C.bp_mix

			-- 6. Sweeping Resonant Vowel/Throat Formant (580 -> 2150 Hz = crisp dubstep growl teeth!)
			if do_form then
				v3 = xm - st[14]; v1 = C.fa1 * st[13] + C.fa2 * v3; v2 = st[14] + C.fa2 * st[13] + C.fa3 * v3
				st[13] = 2.0 * v1 - st[13]; st[14] = 2.0 * v2 - st[14]
				xm = xm + v1 * (P.formant * P.mix_wet * 1.05)
			end

			-- 7. Dynamic Vocal-Band Notch (1.75 kHz) ONLY when vocal sings + 2.5 kHz Glossy Analog Anti-Fizz LP!
			if is_master_mode then
				v3 = xm - st[24]; v1 = C.va1 * st[23] + C.va2 * v3; v2 = st[24] + C.va2 * st[23] + C.va3 * v3
				st[23] = 2.0 * v1 - st[23]; st[24] = 2.0 * v2 - st[24]
				xm = xm - v1 * (vox_notch * 0.85)
			end
			-- 24 dB/oct warm 2.5 kHz ceiling -> ZERO harsh static/wavefolder fizz!
			v3 = xm - st[26]; v1 = C.ca1 * st[25] + C.ca2 * v3; v2 = st[26] + C.ca2 * st[25] + C.ca3 * v3
			st[25] = 2.0 * v1 - st[25]; st[26] = 2.0 * v2 - st[26]
			v3 = v2 - st[28]; v1 = C.ca1 * st[27] + C.ca2 * v3; v2 = st[28] + C.ca2 * st[27] + C.ca3 * v3
			st[27] = 2.0 * v1 - st[27]; st[28] = 2.0 * v2 - st[28]
			xm = v2

			-- Dual Harmonic Comb Resonator (Root + Perfect Fifth + upward pitch bend on fills -> Riddim metallic squeak & Virtual Riot Color Bass!)
			local xl, xr = xm, xm
			if do_comb then
				local d_root = floor(clamp(C.comb_d * (1.0 - C.fill_sm * 0.14), 16.0, COMB_MAX - 4.0))
				local d_fifth = floor(clamp(d_root * 0.6667, 12.0, COMB_MAX - 4.0))
				local rd1 = comb_idx - d_root; if rd1 < 1 then rd1 = rd1 + COMB_MAX end
				local rd2 = comb_idx - d_fifth; if rd2 < 1 then rd2 = rd2 + COMB_MAX end
				local cl = comb_l[rd1] * 0.72 + comb_l[rd2] * 0.38
				local cr = comb_r[rd1] * 0.72 + comb_r[rd2] * 0.38
				comb_l[comb_idx] = xl + cl * C.cfb
				comb_r[comb_idx] = xr + cr * C.cfb
				comb_idx = comb_idx + 1; if comb_idx > COMB_MAX then comb_idx = 1 end
				local cmix = P.comb_m * P.mix_wet * (0.28 + 0.52 * C.fill_sm)
				xl = xl + cl * cmix
				xr = xr + cr * cmix
			end

			-- Zero-comb-artifact allpass stereo spreader ONLY on upper growl harmonics (100% mono-compatible!)
			if do_wid then
				v1 = -0.58 * xm + st[37]; st[37] = xm + 0.58 * v1
				local hi_sp = (xm - v1) * (P.wid_m * 0.32)
				xl = xl + hi_sp
				xr = xr - hi_sp
			end

			-- 8. Tight OTT-style Soft Glue Compression on the growl layer so it feels thick, physical, and glossy!
			local gscale = cw * drum_duck
			local gl = soft_tanh(xl * gscale * 1.15) * 0.88
			local gr = soft_tanh(xr * gscale * 1.15) * 0.88

			-- 9. Clean Recombine:
			--    - Dry Mid (vocals + kick + snare) stays 100% clean + subtle transient snap (+1.5 dB on drum hits!)
			--    - Dry Side (pads/reverb) ducks gently when wobble opens up -> instant arrangement space!
			--    - Mono Sub pulses tightly in your chest!
			-- 9. UNMISTAKABLE DUBSTEP RECOMBINE (sings WUB-WAH right on beat 1 even on a -6 LUFS Master!):
			--    - <880 Hz Bass+Chords runs through a singing 12 dB/oct resonant ZDF-SVF wobble + deep rhythmic pulse!
			--    - >880 Hz Center Vocal & Snare Crack stays 100% CLEAN & UNFILTERED!
			--    - >880 Hz Stereo Sides sweep with resonant wobble!
			--    - Parallel Analog Growl Layer (300 Hz - 2.5 kHz) roars forward in the pocket!
			v3 = bl0 - st[41]; v1 = C.mwa1 * st[40] + C.mwa2 * v3; v2 = st[41] + C.mwa2 * st[40] + C.mwa3 * v3
			st[40] = 2.0 * v1 - st[40]; st[41] = 2.0 * v2 - st[41]
			local wob_bl = v2 + v1 * C.mbp

			v3 = br0 - st[46]; v1 = C.mwa1 * st[45] + C.mwa2 * v3; v2 = st[46] + C.mwa2 * st[45] + C.mwa3 * v3
			st[45] = 2.0 * v1 - st[45]; st[46] = 2.0 * v2 - st[46]
			local wob_br = v2 + v1 * C.mbp

			local low_env = drum_hit * 0.88 + (1.0 - drum_hit * 0.88) * cs
			local wob_wet = P.wobble * P.mix_wet * 0.82 * (1.0 - drum_hit * 0.85)
			local low_l = (bl0 * (1.0 - wob_wet) + wob_bl * wob_wet) * low_env
			local low_r = (br0 * (1.0 - wob_wet) + wob_br * wob_wet) * low_env

			local hm = 0.5 * (hl0 + hr0) * C.mid_g * (1.0 + drum_hit * 0.18 * P.mix_wet)
			local hs = 0.5 * (hl0 - hr0)
			v3 = hs - st[39]; v1 = C.swa1 * st[38] + C.swa2 * v3; v2 = st[39] + C.swa2 * st[38] + C.swa3 * v3
			st[38] = 2.0 * v1 - st[38]; st[39] = 2.0 * v2 - st[39]
			local wob_hs = (v2 + v1 * 0.25) * csd
			local dry_side = hs * (1.0 - P.wobble * P.mix_wet * 0.65) + wob_hs * (P.wobble * P.mix_wet * 0.65)
			local bl = low_l + (hm + dry_side) + gl * 1.15
			local br = low_r + (hm - dry_side) + gr * 1.15

			-- 10. Growl + Side-Synth Dub Throw Delay & Cavern Reverb (works even in bass-less breakdowns!)
			if do_dly then
				local rd = dly_idx - C.dly_d; if rd < 1 then rd = rd + DLY_MAX end
				local dl, dr = dly_l[rd], dly_r[rd]
				st[36] = st[36] + 0.22 * (dl - st[36])
				dly_l[dly_idx] = (gl * 0.55 + dry_side * 0.35) + dr * 0.85 * P.dly_fb
				dly_r[dly_idx] = (gr * 0.55 - dry_side * 0.35) + st[36] * P.dly_fb
				dly_idx = dly_idx + 1; if dly_idx > DLY_MAX then dly_idx = 1 end
				bl = bl + st[36] * C.eff_dly
				br = br + dr * 0.85 * C.eff_dly
			end
			if do_cav then
				cav_tog = not cav_tog
				if cav_tog then
					local y1, y2 = fdn_b1[fdn_p1], fdn_b2[fdn_p2]
					fdn_b1[fdn_p1] = (gl * 0.45 + dry_side * 0.35) + (y1 + y2) * 0.5 * C.cav_fb
					fdn_b2[fdn_p2] = (gr * 0.45 - dry_side * 0.35) + (y1 - y2) * 0.5 * C.cav_fb
					fdn_p1 = fdn_p1 + 1; if fdn_p1 > fdn_l1 then fdn_p1 = 1 end
					fdn_p2 = fdn_p2 + 1; if fdn_p2 > fdn_l2 then fdn_p2 = 1 end
					bl = bl + y1 * C.eff_cav
					br = br + y2 * C.eff_cav
				end
			end

			-- Transparent Safety Limiter ONLY above -0.8 dBTP
			if bl > 0.91 then local ov = bl - 0.91; bl = 0.91 + 0.06 * (ov / (0.06 + ov))
			elseif bl < -0.91 then local ov = -bl - 0.91; bl = -(0.91 + 0.06 * (ov / (0.06 + ov))) end
			if br > 0.91 then local ov = br - 0.91; br = 0.91 + 0.06 * (ov / (0.06 + ov))
			elseif br < -0.91 then local ov = -br - 0.91; br = -(0.91 + 0.06 * (ov / (0.06 + ov))) end
			out_l[s], out_r[s] = bl, br
		end

		prev_wob_g, prev_side_g, prev_sub_g = cw, csd, cs
		beat_phase = beat_phase + bps * blk
		pos = blk_end + 1
	end
end
