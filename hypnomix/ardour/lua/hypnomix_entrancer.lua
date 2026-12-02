ardour {
	["type"]    = "dsp",
	["name"]    = "HypnoMix Entrancer",
	["category"] = "Effect",
	["license"] = "MIT",
	["author"]  = "HypnoMix",
	["description"] = [[Master & group-bus performance rack for HypnoMix Studio:
clickless 4-pole (24 dB/oct) cascaded ZDF-SVF one-knob DJ filter (LPF <-> Flat <-> HPF, plus Wah-Wah & Talking Vowel Formant modes) with allpass phase-aligned wet/dry blend,
3-band LR4 live isolator & kills, 8-line orthogonal Hadamard modulated FDN reverb (Hall, Plate, constant-power +12st Shimmer),
tempo-synced fractional delay up to 2 bars with Full Mix / Drums-Only transient gate (Ping-Pong, Tape, Dub, Stereo, Slapback, +12st Shimmer),
8-stage stereo quadrature resonant phaser, M/S stereo width imager, smooth C1 raised-cosine rhythmic sidechain bus pump (1/4, 1/8, 1/2),
4x-oversampled analog tape/tube/warm saturation, warm multiband cabinet-voiced distortion, unity-headroom washout, keep-lows crossover, and studio soft-ceiling.]]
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
		{ ["type"] = "input", name = "Trance Amount",        min = 0.0,  max = 1.0,   default = 0.00 },
		{ ["type"] = "input", name = "Filter Pos (-LP/+HP)", min = -1.0, max = 1.0,   default = 0.00 },
		{ ["type"] = "input", name = "Filter Resonance",     min = 0.0,  max = 1.0,   default = 0.00 },
		{ ["type"] = "input", name = "Filter Drift",         min = 0.0,  max = 1.0,   default = 0.00 },
		{ ["type"] = "input", name = "Drift Bars",           min = 0.0625, max = 264.0, default = 16.0, unit = "bars" },
		{ ["type"] = "input", name = "Reverb Wash",          min = 0.0,  max = 1.0,   default = 0.00 },
		{ ["type"] = "input", name = "Reverb Size",          min = 0.1,  max = 1.0,   default = 0.70 },
		{ ["type"] = "input", name = "Delay Mix",            min = 0.0,  max = 1.0,   default = 0.00 },
		{ ["type"] = "input", name = "Delay Mode",           min = 0,    max = 11,    default = 0,    enum = true,
		  scalepoints = {
			["Ping-Pong"]         = 0,
			["Tape"]              = 1,
			["Dub"]               = 2,
			["Stereo"]            = 3,
			["Slapback"]          = 4,
			["Shimmer"]           = 5,
			["Ping-Pong (Drums)"] = 6,
			["Tape (Drums)"]      = 7,
			["Dub (Drums)"]       = 8,
			["Stereo (Drums)"]    = 9,
			["Slapback (Drums)"]  = 10,
			["Shimmer (Drums)"]   = 11,
		  } },
		{ ["type"] = "input", name = "Delay Division",       min = 0,    max = 6,     default = 1,    enum = true,
		  scalepoints = { ["1/8"] = 0, ["3/16"] = 1, ["1/4"] = 2, ["1/8T"] = 3, ["1/2"] = 4, ["1 bar"] = 5, ["2 bar"] = 6 } },
		{ ["type"] = "input", name = "Delay Feedback",       min = 0.0,  max = 0.90,  default = 0.45 },
		{ ["type"] = "input", name = "Slow Phaser",          min = 0.0,  max = 1.0,   default = 0.00 },
		{ ["type"] = "input", name = "Width Breathe",        min = 0.0,  max = 1.0,   default = 0.15 },
		{ ["type"] = "input", name = "Trance Pump",          min = 0.0,  max = 1.0,   default = 0.00 },
		{ ["type"] = "input", name = "Warmth",               min = 0.0,  max = 1.0,   default = 0.00 },
		{ ["type"] = "input", name = "Washout",              min = 0.0,  max = 1.0,   default = 0.00 },
		{ ["type"] = "input", name = "Keep Lows (120 Hz)",   min = 0,    max = 1,     default = 1,    toggled = true },
		{ ["type"] = "input", name = "Wet/Dry Mix",          min = 0.0,  max = 1.0,   default = 1.00 },
		{ ["type"] = "input", name = "Tempo (BPM)",          min = 40.0, max = 240.0, default = 120.0, unit = "BPM" },
		{ ["type"] = "input", name = "Saturation",           min = 0.0,  max = 1.0,   default = 0.00 },
		{ ["type"] = "input", name = "Distortion",           min = 0.0,  max = 1.0,   default = 0.00 },
		{ ["type"] = "input", name = "Reverb Mode",          min = 0,    max = 2,     default = 0,    enum = true,
		  scalepoints = { ["Hall"] = 0, ["Plate"] = 1, ["Shimmer"] = 2 } },
		{ ["type"] = "input", name = "Iso Low (dB)",         min = -24.0, max = 12.0, default = 0.0 },
		{ ["type"] = "input", name = "Iso Mid (dB)",         min = -24.0, max = 12.0, default = 0.0 },
		{ ["type"] = "input", name = "Iso High (dB)",        min = -24.0, max = 12.0, default = 0.0 },
		{ ["type"] = "input", name = "Kill Low",             min = 0,    max = 1,     default = 0,    toggled = true },
		{ ["type"] = "input", name = "Kill Mid",             min = 0,    max = 1,     default = 0,    toggled = true },
		{ ["type"] = "input", name = "Kill High",            min = 0,    max = 1,     default = 0,    toggled = true },
		{ ["type"] = "input", name = "Filter Wet/Dry",       min = 0.0,  max = 1.0,   default = 1.00 },
		{ ["type"] = "input", name = "Phaser Stages",        min = 2,    max = 8,     default = 4,    integer = true },
		{ ["type"] = "input", name = "Pump Rate",            min = 0,    max = 2,     default = 0,    enum = true,
		  scalepoints = { ["1/4"] = 0, ["1/8"] = 1, ["1/2"] = 2 } },
		{ ["type"] = "input", name = "Saturation Mode",      min = 0,    max = 2,     default = 0,    enum = true,
		  scalepoints = { ["Tape"] = 0, ["Tube"] = 1, ["Warm"] = 2 } },
		{ ["type"] = "input", name = "Distortion Mode",      min = 0,    max = 4,     default = 0,    enum = true,
		  scalepoints = {
			["Tube Drive"]     = 0,
			["Warm Overdrive"] = 1,
			["Tape Crunch"]    = 2,
			["Velvet Fuzz"]    = 3,
			["Wavefold Grit"]  = 4,
		  } },
		{ ["type"] = "input", name = "Pump Shift +1 Beat",   min = 0,    max = 1,     default = 0,    toggled = true },
		{ ["type"] = "input", name = "Pump Drums Dry",       min = 0,    max = 1,     default = 0,    toggled = true },
	}
end

local PI = math.pi
local TWO_PI = 2.0 * math.pi
local DENORM = 1e-30
local CTRL_BLOCK = 8
local HADAMARD_NORM = 0.35355339059327376
local BW4_K1 = 1.8477590650225735
local BW4_K2 = 0.7653668647301796
local MAX_DELAY_SEC = 8.5

local PRE_MAX = math.ceil(48000.0 * 0.05) + 32
local AP_MAX = math.ceil(48000.0 * 0.032) + 16
local FDN_MAX = math.ceil(48000.0 * 0.20) + 32
local DLY_MAX = math.ceil(48000.0 * MAX_DELAY_SEC) + 32
local GRAIN_N = 8640          -- ~180 ms constant-power sine window (sin^2 + cos^2 == 1.0: zero tail flutter!)
local HALF_GRAIN = 4320
local QTR_GRAIN = 2160
local SHIM_MAX = 2 * GRAIN_N + 64

-- Mutually coprime non-geometric FDN tank lengths + prime input/output allpass diffusers
local FDN_MS     = { 0.0241, 0.0293, 0.0367, 0.0449, 0.0533, 0.0659, 0.0797, 0.0971 }
local FDN_LFO_HZ = { 0.23, 0.31, 0.37, 0.43, 0.51, 0.59, 0.67, 0.73 }
local AP_MS_L    = { 0.00241, 0.00463, 0.00829, 0.01307, 0.00439, 0.00787 }
local AP_MS_R    = { 0.00277, 0.00521, 0.00919, 0.01439, 0.00491, 0.00863 }

-- 5 warm, musical Distortion voicings: Tube Drive, Warm Overdrive, Tape Crunch, Velvet Fuzz, Wavefold Grit
local DIST_DRIVES = { 3.4, 5.2, 4.6, 6.8, 3.8 }
local DIST_TRIMS  = { 0.50, 0.44, 0.46, 0.42, 0.52 }
local SAT_DRIVES  = { 5.2, 3.8, 4.2 }
local SAT_TRIMS   = { 0.35, 0.46, 0.42 }

local srate = 48000.0
local smooth_a = 0.001
local smooth_blk = 0.008
local smooth_pump_blk = 0.005
local filt_slew = 0.004
local pump_slew = 0.0014
local len_slew  = 0.0008
local tr_fast_att = 0.014
local tr_fast_rel = 0.0006
local tr_slow_att = 0.00046
local tr_slow_rel = 0.00013
local tr_gate_att = 0.010
local tr_gate_rel = 0.00023

local warmup_len = 960
local warmup_pos = 0
local first_run = true
local iso_hold_samp = 0
local mode_xfade_rem = 0
local prev_modes = { -1, -1, -1, -1, -1 }
local was_sat_on = false
local was_dist_on = false
local was_ph_on = false

local sm_p = {
	0.00, 0.00, 0.00, 0.00, 0.00, 0.70, 0.00, 0.45,
	0.00, 0.15, 0.00, 0.00, 0.00, 1.00, 0.00, 0.00,
	1.00, 1.00, 1.00, 1.00,
}
-- [1..8]=djf g/k/dry/wet, [9]=pre_samp, [10]=dly_samp, [11]=pump_env, [12]=rev_g, [13]=dly_g, [14]=klows,
-- [15]=iso_eng, [16]=f_ap_mix, [17]=dly_drums_mix, [18]=ceil_eng, [19]=fmode_wah, [20]=fmode_vowel, [21]=pump_ddry
local cur_f = {
	4.30, BW4_K1, BW4_K2, 0.0003, BW4_K1, BW4_K2, 1.0, 0.0,
	750.0, 18000.0, 1.0, 0.0, 0.0, 1.0,
	0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0,
}
local cf = {}

local djf_s = { 0.0,0.0,0.0,0.0, 0.0,0.0,0.0,0.0, 0.0,0.0,0.0,0.0, 0.0,0.0,0.0,0.0 }
local djf_ap = { 0.0,0.0,0.0,0.0, 0.0,0.0,0.0,0.0 }
local djf_w = { 0.0,0.0,0.0,0.0, 0.0,0.0,0.0,0.0 }
local dly_env = { 0.0, 0.0, 0.0 } -- [1]=fast_env, [2]=slow_env, [3]=drum_gate
local xov_s = { 0.0,0.0,0.0,0.0, 0.0,0.0,0.0,0.0, 0.0,0.0,0.0,0.0 }
local drv_s = {
	0.0,0.0, 0.0,0.0, 0.0,0.0, 0.0,0.0,0.0,0.0,
	0.0,0.0, 0.0,0.0, 0.0,0.0, 0.0,0.0, 0.0,0.0,0.0,0.0, 0.0,0.0,
}
local ph_zl = { 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0 }
local ph_zr = { 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0 }
-- [1..4]=ph_fb/lp, [5..8]=LFO phases, [9..12]=ph_out_hp/lp L&R, [13]=bar_beat_pos
local mod_s = { 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0 }
local spc_s = {
	0.0,0.0, 0.0,0.0,0.0,0.0, 0.0,0.0,0.0,0.0, 0.0,0.0,0.0,0.0, 0.0,0.0,
	0.0,0.0,0.0,0.0, 0.0,0.0,0.0,0.0, 0.0,0.0,0.0,0.0, 0.0,0.0, 0.0,0.0,
}
local iso_s = {
	0.0,0.0, 0.0,0.0, 0.0,0.0, 0.0,0.0, 0.0,0.0, 0.0,0.0, 0.0,0.0, 0.0,0.0,
	0.0,0.0, 0.0,0.0, 0.0,0.0, 0.0,0.0, 0.0,0.0, 0.0,0.0, 0.0,0.0, 0.0,0.0,
}
local fdn_lfo = { 0.0, 0.8, 1.6, 2.4, 3.2, 4.0, 4.8, 5.6 }
local hann = {}

local cmem = nil
local pre_l, pre_r = nil, nil
local pre_idx = 1
local ap_l, ap_r = {}, {}
local ap_idx_l = { 1, 1, 1, 1, 1, 1 }
local ap_idx_r = { 1, 1, 1, 1, 1, 1 }
local ap_len_l = { 8, 8, 8, 8, 8, 8 }
local ap_len_r = { 8, 8, 8, 8, 8, 8 }
local fdn_buf = {}
local fdn_w    = { 1, 1, 1, 1, 1, 1, 1, 1 }
local fdn_ap   = { 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0 }
local fdn_lp   = { 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0 }
local fdn_hp   = { 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0 }
local fdn_out  = { 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0 }
local fdn_g    = { 0.85, 0.85, 0.85, 0.85, 0.85, 0.85, 0.85, 0.85 }
local fdn_cur  = { 1500.0, 1800.0, 2100.0, 2400.0, 2700.0, 3100.0, 3400.0, 3800.0 }
local fdn_tgt  = { 1500.0, 1800.0, 2100.0, 2400.0, 2700.0, 3100.0, 3400.0, 3800.0 }
local dly_l, dly_r = nil, nil
local dly_idx = 1
local sh_l, sh_r = nil, nil
local sh_w, sh_k = 1, 1
local dsh_l, dsh_r = nil, nil
local dsh_w, dsh_k = 1, 1

local function flush_denorm (v)
	if v ~= v or v == math.huge or v == -math.huge or (v < DENORM and v > -DENORM) then return 0.0 end
	return v
end

local function clamp (v, lo, hi)
	if v ~= v or v < lo then return lo end
	if v > hi then return hi end
	return v
end

local function soft_ceiling (x)
	if x ~= x or x == math.huge or x == -math.huge then return 0.0 end
	local ax = x < 0.0 and -x or x
	if ax <= 0.72 then return x end
	local over = ax - 0.72
	local y = 0.72 + 0.24 * (over / (0.24 + over))
	return x < 0.0 and -y or y
end

local function soft_sat (x)
	if x ~= x then return 0.0 end
	if x > 3.0 then return 1.0 end
	if x < -3.0 then return -1.0 end
	local x2 = x * x
	return x * (27.0 + x2) / (27.0 + 9.0 * x2)
end

-- 5 warm, musical analog-modeled distortion transfer curves (softer/warmer/gentler even at 100%)
local function shape_dist (u, mode, amt)
	if mode == 0 then
		-- Tube Drive: warm open asymmetric triode valve glow (silky even 2nd-harmonic richness)
		local b = 0.28 * amt
		local ub = u + b + 0.16 * u * (u < 0.0 and -u or u)
		return soft_sat(ub) - soft_sat(b)
	elseif mode == 1 then
		-- Warm Overdrive: creamy soft diode-bridge overdrive with musical midrange body
		local s1 = soft_sat(u * 1.15)
		return 0.42 * (u / math.sqrt(1.0 + u * u)) + 0.58 * soft_sat(s1 * 1.25)
	elseif mode == 2 then
		-- Tape Crunch: thick compressed magnetic saturation into smooth analog head knee
		local s1 = soft_sat(u * 0.85)
		return soft_sat(s1 * 1.45 + 0.12 * s1 * s1) - 0.03 * amt
	elseif mode == 3 then
		-- Velvet Fuzz: warm rounded sustain fuzz without harsh brittle clipping
		local s1 = soft_sat(u * 0.65 + 0.12 * amt)
		local as1 = s1 < 0.0 and -s1 or s1
		return soft_sat(s1 * 1.65 + 0.26 * amt * (as1 - 0.30 * s1 * s1))
	else
		-- Wavefold Grit: gentle harmonic sine wavefolder blended with warm analog saturation
		local uc = u < -1.95 and -1.95 or (u > 1.95 and 1.95 or u)
		return 0.45 * math.sin(uc * 1.32) + 0.55 * soft_sat(u * 1.05)
	end
end

local function iso_target (db, kill)
	if kill or db <= -23.5 then return 0.0 end
	return 10.0 ^ (clamp(db, -24.0, 12.0) / 20.0)
end

local function run_iso_chan (x, base, c)
	local k_lr = 1.414213562
	local s = iso_s
	local a1_lo, a2_lo, a3_lo = c.a1_lo, c.a2_lo, c.a3_lo
	local a1_hi, a2_hi, a3_hi = c.a1_hi, c.a2_hi, c.a3_hi

	local v3 = x - s[base + 2]; local v1 = a1_lo * s[base + 1] + a2_lo * v3; local v2 = s[base + 2] + a2_lo * s[base + 1] + a3_lo * v3
	s[base + 1] = 2.0 * v1 - s[base + 1]; s[base + 2] = 2.0 * v2 - s[base + 2]
	local lp1 = v2; local hp1 = x - k_lr * v1 - v2

	v3 = lp1 - s[base + 4]; v1 = a1_lo * s[base + 3] + a2_lo * v3; v2 = s[base + 4] + a2_lo * s[base + 3] + a3_lo * v3
	s[base + 3] = 2.0 * v1 - s[base + 3]; s[base + 4] = 2.0 * v2 - s[base + 4]
	local lo_raw = v2

	v3 = hp1 - s[base + 6]; v1 = a1_lo * s[base + 5] + a2_lo * v3; v2 = s[base + 6] + a2_lo * s[base + 5] + a3_lo * v3
	s[base + 5] = 2.0 * v1 - s[base + 5]; s[base + 6] = 2.0 * v2 - s[base + 6]
	local rest = hp1 - k_lr * v1 - v2

	v3 = lo_raw - s[base + 14]; v1 = a1_hi * s[base + 13] + a2_hi * v3; v2 = s[base + 14] + a2_hi * s[base + 13] + a3_hi * v3
	s[base + 13] = 2.0 * v1 - s[base + 13]; s[base + 14] = 2.0 * v2 - s[base + 14]
	local lo_b = lo_raw - 2.0 * k_lr * v1

	v3 = rest - s[base + 8]; v1 = a1_hi * s[base + 7] + a2_hi * v3; v2 = s[base + 8] + a2_hi * s[base + 7] + a3_hi * v3
	s[base + 7] = 2.0 * v1 - s[base + 7]; s[base + 8] = 2.0 * v2 - s[base + 8]
	local lp3 = v2; local hp3 = rest - k_lr * v1 - v2

	v3 = lp3 - s[base + 10]; v1 = a1_hi * s[base + 9] + a2_hi * v3; v2 = s[base + 10] + a2_hi * s[base + 9] + a3_hi * v3
	s[base + 9] = 2.0 * v1 - s[base + 9]; s[base + 10] = 2.0 * v2 - s[base + 10]
	local mid_b = v2

	v3 = hp3 - s[base + 12]; v1 = a1_hi * s[base + 11] + a2_hi * v3; v2 = s[base + 12] + a2_hi * s[base + 11] + a3_hi * v3
	s[base + 11] = 2.0 * v1 - s[base + 11]; s[base + 12] = 2.0 * v2 - s[base + 12]
	local hi_b = hp3 - k_lr * v1 - v2

	return lo_b * sm_p[17] + mid_b * sm_p[18] + hi_b * sm_p[19]
end

local function step_ap_side (buf_tbl, idx_tbl, len_tbl, slot, x, g)
	local idx = idx_tbl[slot]
	local buf = buf_tbl[slot]
	local d = buf[idx]
	local v = x - g * d
	buf[idx] = v
	idx = idx + 1
	if idx > len_tbl[slot] then idx = 1 end
	idx_tbl[slot] = idx
	return d + g * v
end

local function run_reverb (in_l, in_r, c)
	local sp = spc_s
	local rhp_a, damp_a, loop_hp_a = c.rhp_a, c.damp_a, c.loop_hp_a
	local ap_g, is_shim = c.ap_g, c.is_shim_rev

	-- Pre-tank input conditioning: gentle sub cut + HF transient softening eliminates percussive slap/glare
	sp[25] = sp[25] + rhp_a * (in_l - sp[25])
	sp[26] = sp[26] + rhp_a * (in_r - sp[26])
	local hp1_l = in_l - sp[25]
	local hp1_r = in_r - sp[26]
	if is_shim then
		sp[29] = sp[29] + rhp_a * (hp1_l - sp[29])
		sp[30] = sp[30] + rhp_a * (hp1_r - sp[30])
		hp1_l = hp1_l - sp[29]
		hp1_r = hp1_r - sp[30]
	end
	sp[31] = sp[31] + c.rin_lp_a * (hp1_l - sp[31])
	sp[32] = sp[32] + c.rin_lp_a * (hp1_r - sp[32])
	local clean_l = sp[31]
	local clean_r = sp[32]

	pre_l[pre_idx] = clean_l
	pre_r[pre_idx] = clean_r
	local ps = cur_f[9] + len_slew * (c.tgt_pre_samp - cur_f[9])
	cur_f[9] = ps
	local pdi = math.floor(ps)
	local pfrac = ps - pdi
	local pi0 = pre_idx - pdi; if pi0 < 1 then pi0 = pi0 + PRE_MAX end
	local pi1 = pi0 - 1; if pi1 < 1 then pi1 = pi1 + PRE_MAX end
	local pd_l = pre_l[pi0] + pfrac * (pre_l[pi1] - pre_l[pi0])
	local pd_r = pre_r[pi0] + pfrac * (pre_r[pi1] - pre_r[pi0])
	pre_idx = pre_idx + 1; if pre_idx > PRE_MAX then pre_idx = 1 end

	if not c.rev_active then
		return 0.0, 0.0
	end

	local seed_l = pd_l + (is_shim and (0.50 * sp[15]) or 0.0)
	local seed_r = pd_r + (is_shim and (0.50 * sp[16]) or 0.0)

	local df_l = step_ap_side(ap_l, ap_idx_l, ap_len_l, 4,
		step_ap_side(ap_l, ap_idx_l, ap_len_l, 3,
			step_ap_side(ap_l, ap_idx_l, ap_len_l, 2,
				step_ap_side(ap_l, ap_idx_l, ap_len_l, 1, seed_l, ap_g), ap_g), ap_g * 0.94), ap_g * 0.94)
	local df_r = step_ap_side(ap_r, ap_idx_r, ap_len_r, 4,
		step_ap_side(ap_r, ap_idx_r, ap_len_r, 3,
			step_ap_side(ap_r, ap_idx_r, ap_len_r, 2,
				step_ap_side(ap_r, ap_idx_r, ap_len_r, 1, seed_r, ap_g), ap_g), ap_g * 0.94), ap_g * 0.94)

	local v = fdn_out
	local mod_span, hf_abs = c.mod_span, c.hf_abs
	for k = 1, 8 do
		local w = fdn_w[k]
		local flen = fdn_cur[k] + len_slew * (fdn_tgt[k] - fdn_cur[k])
		fdn_cur[k] = flen
		-- Thiran 1st-order all-pass interpolation + Jot concert-hall HF air absorption
		local d_samp = flen - 1.0 + mod_span * math.sin(fdn_lfo[k])
		local di = math.floor(d_samp)
		local delta = 1.0 + (d_samp - di)
		local eta = (1.0 - delta) / (1.0 + delta)
		local i0 = w - di; if i0 < 1 then i0 = i0 + FDN_MAX end
		local i1 = i0 - 1; if i1 < 1 then i1 = i1 + FDN_MAX end
		local buf = fdn_buf[k]
		local raw = eta * (buf[i0] - fdn_ap[k]) + buf[i1]
		fdn_ap[k] = raw
		local lp_st = fdn_lp[k] + damp_a * (raw - fdn_lp[k])
		fdn_lp[k] = lp_st
		local dmp = raw + hf_abs * (lp_st - raw)
		local lhp = fdn_hp[k] + loop_hp_a * (dmp - fdn_hp[k])
		fdn_hp[k] = lhp
		v[k] = dmp - lhp
	end

	local s1 = v[1] + v[2]; local s2 = v[1] - v[2]
	local s3 = v[3] + v[4]; local s4 = v[3] - v[4]
	local s5 = v[5] + v[6]; local s6 = v[5] - v[6]
	local s7 = v[7] + v[8]; local s8 = v[7] - v[8]

	local t1 = s1 + s3; local t2 = s2 + s4; local t3 = s1 - s3; local t4 = s2 - s4
	local t5 = s5 + s7; local t6 = s6 + s8; local t7 = s5 - s7; local t8 = s6 - s8

	local fg = fdn_g
	fdn_buf[1][fdn_w[1]] =  df_l * 0.52 + fg[1] * ((t1 + t5) * HADAMARD_NORM)
	fdn_buf[2][fdn_w[2]] =  df_r * 0.52 + fg[2] * ((t2 + t6) * HADAMARD_NORM)
	fdn_buf[3][fdn_w[3]] = -df_l * 0.52 + fg[3] * ((t3 + t7) * HADAMARD_NORM)
	fdn_buf[4][fdn_w[4]] =  df_r * 0.52 + fg[4] * ((t4 + t8) * HADAMARD_NORM)
	fdn_buf[5][fdn_w[5]] =  df_l * 0.52 + fg[5] * ((t1 - t5) * HADAMARD_NORM)
	fdn_buf[6][fdn_w[6]] = -df_r * 0.52 + fg[6] * ((t2 - t6) * HADAMARD_NORM)
	fdn_buf[7][fdn_w[7]] = -df_l * 0.52 + fg[7] * ((t3 - t7) * HADAMARD_NORM)
	fdn_buf[8][fdn_w[8]] = -df_r * 0.52 + fg[8] * ((t4 - t8) * HADAMARD_NORM)

	for k = 1, 8 do
		local nw = fdn_w[k] + 1
		if nw > FDN_MAX then nw = 1 end
		fdn_w[k] = nw
	end

	local late_l = 0.45 * ((v[1] - v[3] + v[5] - v[7]) + (is_shim and (0.20 * sp[27]) or 0.0))
	local late_r = 0.45 * ((v[2] - v[4] + v[6] - v[8]) + (is_shim and (0.20 * sp[28]) or 0.0))
	local tk_l = step_ap_side(ap_l, ap_idx_l, ap_len_l, 6, step_ap_side(ap_l, ap_idx_l, ap_len_l, 5, late_l, 0.62), 0.60)
	local tk_r = step_ap_side(ap_r, ap_idx_r, ap_len_r, 6, step_ap_side(ap_r, ap_idx_r, ap_len_r, 5, late_r, 0.62), 0.60)

	sp[1] = sp[1] + c.out_hp_a * (tk_l - sp[1])
	sp[2] = sp[2] + c.out_hp_a * (tk_r - sp[2])
	local rev_l = tk_l - sp[1]
	local rev_r = tk_r - sp[2]

	if is_shim then
		local sh_a1, sh_a2, sh_a3 = c.sh_a1, c.sh_a2, c.sh_a3
		local sh_hp_a, sh_lp_a = c.sh_hp_a, c.sh_lp_a
		local v3l = rev_l - sp[8]; local v1l = sh_a1 * sp[7] + sh_a2 * v3l; local v2l = sp[8] + sh_a2 * sp[7] + sh_a3 * v3l
		sp[7] = 2.0 * v1l - sp[7]; sp[8] = 2.0 * v2l - sp[8]
		local v3r = rev_r - sp[10]; local v1r = sh_a1 * sp[9] + sh_a2 * v3r; local v2r = sp[10] + sh_a2 * sp[9] + sh_a3 * v3r
		sp[9] = 2.0 * v1r - sp[9]; sp[10] = 2.0 * v2r - sp[10]

		sh_l[sh_w] = v2l
		sh_r[sh_w] = v2r

		local k0 = sh_k
		local k1 = k0 + QTR_GRAIN;  if k1 > GRAIN_N then k1 = k1 - GRAIN_N end
		local k2 = k0 + HALF_GRAIN; if k2 > GRAIN_N then k2 = k2 - GRAIN_N end
		local k3 = k1 + HALF_GRAIN; if k3 > GRAIN_N then k3 = k3 - GRAIN_N end

		local r0 = sh_w - ((2 * GRAIN_N) - (k0 - 1)); if r0 < 1 then r0 = r0 + SHIM_MAX end
		local r1 = sh_w - ((2 * GRAIN_N) - (k1 - 1)); if r1 < 1 then r1 = r1 + SHIM_MAX end
		local r2 = sh_w - ((2 * GRAIN_N) - (k2 - 1)); if r2 < 1 then r2 = r2 + SHIM_MAX end
		local r3 = sh_w - ((2 * GRAIN_N) - (k3 - 1)); if r3 < 1 then r3 = r3 + SHIM_MAX end

		local w0, w1, w2, w3 = hann[k0], hann[k1], hann[k2], hann[k3]
		local raw_sh_l = 0.7071 * (w0 * sh_l[r0] + w2 * sh_l[r2] + w1 * (0.72 * sh_l[r1] + 0.28 * sh_r[r1]) + w3 * (0.72 * sh_l[r3] + 0.28 * sh_r[r3]))
		local raw_sh_r = 0.7071 * (w1 * sh_r[r1] + w3 * sh_r[r3] + w0 * (0.72 * sh_r[r0] + 0.28 * sh_l[r0]) + w2 * (0.72 * sh_r[r2] + 0.28 * sh_l[r2]))

		sh_w = sh_w + 1; if sh_w > SHIM_MAX then sh_w = 1 end
		sh_k = sh_k + 1; if sh_k > GRAIN_N then sh_k = 1 end

		sp[11] = sp[11] + sh_hp_a * (raw_sh_l - sp[11])
		sp[12] = sp[12] + sh_hp_a * (raw_sh_r - sp[12])
		sp[13] = sp[13] + sh_lp_a * ((raw_sh_l - sp[11]) - sp[13])
		sp[14] = sp[14] + sh_lp_a * ((raw_sh_r - sp[12]) - sp[14])
		sp[27] = sp[27] + sh_lp_a * (sp[13] - sp[27])
		sp[28] = sp[28] + sh_lp_a * (sp[14] - sp[28])

		-- All shimmer signal flows through allpass diffusers + modulated Hadamard FDN (zero raw grain path to output!)
		sp[15] = soft_sat(sp[27] * 1.18)
		sp[16] = soft_sat(sp[28] * 1.18)
	end

	return rev_l, rev_r
end

local function step_dly_shimmer (rd_l, rd_r, c)
	local sp = spc_s
	local sh_a1, sh_a2, sh_a3 = c.sh_a1, c.sh_a2, c.sh_a3
	local sh_hp_a, sh_lp_a = c.sh_hp_a, c.sh_lp_a
	local v3l = rd_l - sp[18]; local v1l = sh_a1 * sp[17] + sh_a2 * v3l; local v2l = sp[18] + sh_a2 * sp[17] + sh_a3 * v3l
	sp[17] = 2.0 * v1l - sp[17]; sp[18] = 2.0 * v2l - sp[18]
	local v3r = rd_r - sp[20]; local v1r = sh_a1 * sp[19] + sh_a2 * v3r; local v2r = sp[20] + sh_a2 * sp[19] + sh_a3 * v3r
	sp[19] = 2.0 * v1r - sp[19]; sp[20] = 2.0 * v2r - sp[20]

	dsh_l[dsh_w] = v2l
	dsh_r[dsh_w] = v2r

	local rA = dsh_w - ((2 * GRAIN_N) - (dsh_k - 1)); if rA < 1 then rA = rA + SHIM_MAX end
	local kB = dsh_k + HALF_GRAIN; if kB > GRAIN_N then kB = kB - GRAIN_N end
	local rB = dsh_w - ((2 * GRAIN_N) - (kB - 1)); if rB < 1 then rB = rB + SHIM_MAX end

	local wA, wB = hann[dsh_k], hann[kB]
	local ds_l = (wA * dsh_l[rA] + wB * dsh_l[rB]) * 0.78
	local ds_r = (wA * dsh_r[rA] + wB * dsh_r[rB]) * 0.78
	dsh_w = dsh_w + 1; if dsh_w > SHIM_MAX then dsh_w = 1 end
	dsh_k = dsh_k + 1; if dsh_k > GRAIN_N then dsh_k = 1 end

	sp[21] = sp[21] + sh_hp_a * (ds_l - sp[21])
	sp[22] = sp[22] + sh_hp_a * (ds_r - sp[22])
	sp[23] = sp[23] + sh_lp_a * ((ds_l - sp[21]) - sp[23])
	sp[24] = sp[24] + sh_lp_a * ((ds_r - sp[22]) - sp[24])
	return sp[23], sp[24], soft_sat(sp[23]), soft_sat(sp[24])
end

function dsp_init (rate)
	srate = rate > 0 and rate or 48000.0
	PRE_MAX = math.ceil(srate * 0.05) + 32
	AP_MAX = math.ceil(srate * 0.032) + 16
	FDN_MAX = math.ceil(srate * 0.20) + 32
	DLY_MAX = math.ceil(srate * MAX_DELAY_SEC) + 32
	GRAIN_N = 4 * math.max(512, math.floor(srate * 0.045 + 0.5)) -- ~180 ms grain window
	HALF_GRAIN = math.floor(GRAIN_N / 2)
	QTR_GRAIN = math.floor(GRAIN_N / 4)
	SHIM_MAX = 2 * GRAIN_N + 64

	smooth_a        = 1.0 - math.exp(-1.0 / math.max(0.020 * srate, 1.0))
	smooth_blk      = 1.0 - math.exp(-CTRL_BLOCK / math.max(0.022 * srate, 1.0))
	smooth_pump_blk = 1.0 - math.exp(-CTRL_BLOCK / math.max(0.034 * srate, 1.0))
	filt_slew       = 1.0 - math.exp(-1.0 / math.max(0.0050 * srate, 1.0))
	pump_slew       = 1.0 - math.exp(-1.0 / math.max(0.0150 * srate, 1.0))
	len_slew        = 1.0 - math.exp(-1.0 / math.max(0.0200 * srate, 1.0))

	tr_fast_att = 1.0 - math.exp(-1.0 / math.max(0.0015 * srate, 1.0))
	tr_fast_rel = 1.0 - math.exp(-1.0 / math.max(0.0300 * srate, 1.0))
	tr_slow_att = 1.0 - math.exp(-1.0 / math.max(0.0260 * srate, 1.0))
	tr_slow_rel = 1.0 - math.exp(-1.0 / math.max(0.5200 * srate, 1.0))
	tr_gate_att = 1.0 - math.exp(-1.0 / math.max(0.0020 * srate, 1.0))
	tr_gate_rel = 1.0 - math.exp(-1.0 / math.max(0.0900 * srate, 1.0))

	warmup_len = math.max(1, math.ceil(0.020 * srate))
	warmup_pos = 0
	first_run = true
	iso_hold_samp = 0
	mode_xfade_rem = 0
	for i = 1, 5 do prev_modes[i] = -1 end
	was_sat_on, was_dist_on, was_ph_on = false, false, false

	-- Half-sine constant-power crossfade LUT: hann[k]^2 + hann[k + HALF_GRAIN]^2 == sin^2 + cos^2 == 1.0000!
	hann = {}
	for k = 1, GRAIN_N do
		hann[k] = math.sin(PI * (k - 1) / GRAIN_N)
	end

	local init_sm = {
		0.00, 0.00, 0.00, 0.00, 0.00, 0.70, 0.00, 0.45,
		0.00, 0.15, 0.00, 0.00, 0.00, 1.00, 0.00, 0.00,
		1.00, 1.00, 1.00, 1.00,
	}
	for i = 1, 20 do sm_p[i] = init_sm[i] end

	cur_f[1] = math.tan(PI * math.min(20500.0, 0.44 * srate) / srate)
	cur_f[2], cur_f[3] = BW4_K1, BW4_K2
	cur_f[4] = math.tan(PI * 4.0 / srate)
	cur_f[5], cur_f[6] = BW4_K1, BW4_K2
	cur_f[7] = 1.0
	cur_f[8] = 0.0
	cur_f[9]  = 0.015 * srate
	cur_f[10] = 0.375 * srate
	cur_f[11] = 1.0
	cur_f[12] = 0.0
	cur_f[13] = 0.0
	cur_f[14] = 1.0
	for i = 15, 21 do cur_f[i] = 0.0 end

	for i = 1, 13 do mod_s[i] = 0.0 end
	for i = 1, 16 do djf_s[i] = 0.0 end
	for i = 1, 8 do djf_ap[i] = 0.0; djf_w[i] = 0.0 end
	for i = 1, 3 do dly_env[i] = 0.0 end
	for i = 1, 12 do xov_s[i] = 0.0 end
	for i = 1, 24 do drv_s[i] = 0.0 end
	for i = 1, 32 do iso_s[i] = 0.0 end
	for i = 1, 32 do spc_s[i] = 0.0 end
	for i = 1, 8 do
		ph_zl[i], ph_zr[i] = 0.0, 0.0
		fdn_ap[i], fdn_lp[i], fdn_hp[i], fdn_out[i] = 0.0, 0.0, 0.0, 0.0
		fdn_cur[i] = FDN_MS[i] * srate * 1.16
		fdn_tgt[i] = fdn_cur[i]
		fdn_w[i] = 1
		fdn_lfo[i] = (i - 1) * 0.785398
	end
	for i = 1, 6 do
		ap_idx_l[i], ap_idx_r[i] = 1, 1
		ap_len_l[i] = clamp(math.floor(AP_MS_L[i] * srate + 0.5), 8, AP_MAX)
		ap_len_r[i] = clamp(math.floor(AP_MS_R[i] * srate + 0.5), 8, AP_MAX)
	end

	local total = 2 * PRE_MAX + 12 * AP_MAX + 8 * FDN_MAX + 2 * DLY_MAX + 4 * SHIM_MAX
	cmem = ARDOUR.DSP.DspShm(total)
	cmem:clear()

	local off = 0
	pre_l = cmem:to_float(off):array(); off = off + PRE_MAX
	pre_r = cmem:to_float(off):array(); off = off + PRE_MAX
	for i = 1, 6 do
		ap_l[i] = cmem:to_float(off):array(); off = off + AP_MAX
		ap_r[i] = cmem:to_float(off):array(); off = off + AP_MAX
	end
	for i = 1, 8 do
		fdn_buf[i] = cmem:to_float(off):array(); off = off + FDN_MAX
	end
	dly_l = cmem:to_float(off):array(); off = off + DLY_MAX
	dly_r = cmem:to_float(off):array(); off = off + DLY_MAX
	sh_l  = cmem:to_float(off):array(); off = off + SHIM_MAX
	sh_r  = cmem:to_float(off):array(); off = off + SHIM_MAX
	dsh_l = cmem:to_float(off):array(); off = off + SHIM_MAX
	dsh_r = cmem:to_float(off):array(); off = off + SHIM_MAX

	pre_idx = 1
	dly_idx = 1
	sh_w, sh_k = 1, 1
	dsh_w, dsh_k = 1, 1
end

function dsp_run (ins, outs, n_samples)
	if n_samples <= 0 then return end
	local ctrl = CtrlPorts:array()
	local c = cf
	local p = sm_p
	local sin, cos, tan, abs, floor, sqrt = math.sin, math.cos, math.tan, math.abs, math.floor, math.sqrt

	local raw_dbars = ctrl[5] or 16.0
	local p_fmode = 0
	local p_dbars = raw_dbars
	if raw_dbars >= 199.5 then
		p_fmode = 2 -- Talking Vowel Formant
		p_dbars = clamp(raw_dbars - 200.0, 0.0625, 64.0)
	elseif raw_dbars >= 99.5 then
		p_fmode = 1 -- Wah-Wah Bandpass
		p_dbars = clamp(raw_dbars - 100.0, 0.0625, 64.0)
	else
		p_dbars = clamp(raw_dbars, 0.0625, 64.0)
	end

	local raw_dmode = clamp(floor((ctrl[9] or 0) + 0.5), 0, 11)
	local p_ddrums  = raw_dmode >= 6
	local p_dmode   = p_ddrums and (raw_dmode - 6) or raw_dmode
	local p_ddiv    = clamp(floor((ctrl[10] or 1) + 0.5), 0, 6)
	local p_klows   = (ctrl[17] or 1) >= 0.5
	local bpm       = clamp(ctrl[19] or 120.0, 40.0, 240.0)
	local p_rmode   = clamp(floor((ctrl[22] or 0) + 0.5), 0, 2)
	local t_iso_l   = iso_target(ctrl[23] or 0.0, (ctrl[26] or 0) >= 0.5)
	local t_iso_m   = iso_target(ctrl[24] or 0.0, (ctrl[27] or 0) >= 0.5)
	local t_iso_h   = iso_target(ctrl[25] or 0.0, (ctrl[28] or 0) >= 0.5)
	local t_fmix    = clamp(ctrl[29] or 1.00, 0.0, 1.0)
	local p_phstg   = clamp(floor((ctrl[30] or 4) + 0.5), 2, 8)
	local p_prate   = clamp(floor((ctrl[31] or 0) + 0.5), 0, 2)
	local p_smode   = clamp(floor((ctrl[32] or 0) + 0.5), 0, 2)
	local p_distm   = clamp(floor((ctrl[33] or 0) + 0.5), 0, 4)
	local p_pshift  = (ctrl[34] or 0) >= 0.5
	local p_pddry   = (ctrl[35] or 0) >= 0.5

	-- Smooth preset / character crossfade window (~90 ms) whenever discrete mode enums change
	if prev_modes[1] >= 0 then
		if prev_modes[1] ~= p_fmode or prev_modes[2] ~= p_dmode or prev_modes[3] ~= p_rmode
			or prev_modes[4] ~= p_smode or prev_modes[5] ~= p_distm then
			mode_xfade_rem = math.ceil(0.090 * srate)
		end
	end
	prev_modes[1], prev_modes[2], prev_modes[3], prev_modes[4], prev_modes[5] = p_fmode, p_dmode, p_rmode, p_smode, p_distm

	local pump_mult = (p_prate == 1) and 2.0 or ((p_prate == 2) and 0.5 or 1.0)
	local bar_beats = 4.0
	if type(time) == "table" and n_samples > 0 then
		if time.beats_per_bar ~= nil and time.beats_per_bar >= 1.0 and time.beats_per_bar <= 16.0 then
			bar_beats = time.beats_per_bar
		end
		if time.tempo ~= nil and time.tempo >= 40.0 and time.tempo <= 240.0 then
			bpm = time.tempo
		elseif time.beat ~= nil and time.beat_end ~= nil then
			local dbeat = time.beat_end - time.beat
			if dbeat > 0.0 then
				local host_bpm = (dbeat / n_samples) * srate * 60.0
				if host_bpm >= 40.0 and host_bpm <= 240.0 then bpm = host_bpm end
			end
		end
		local rolling = (time.sample_end ~= nil and time.sample ~= nil and time.sample_end > time.sample)
			or (time.beat_end ~= nil and time.beat ~= nil and time.beat_end > time.beat)
		if rolling and time.beat ~= nil then
			local cyc = time.beat * pump_mult
			local host_ph = cyc - floor(cyc)
			local hb = time.beat - floor(time.beat / bar_beats) * bar_beats
			if first_run then
				mod_s[8] = host_ph
				mod_s[13] = hb
			else
				local err = host_ph - mod_s[8]
				if err > 0.5 then err = err - 1.0 elseif err < -0.5 then err = err + 1.0 end
				if abs(err) > 0.02 then
					local nph = mod_s[8] + 0.04 * err
					if nph >= 1.0 then nph = nph - 1.0 elseif nph < 0.0 then nph = nph + 1.0 end
					mod_s[8] = nph
				end
				local b_err = hb - mod_s[13]
				if b_err > 0.5 * bar_beats then b_err = b_err - bar_beats elseif b_err < -0.5 * bar_beats then b_err = b_err + bar_beats end
				if abs(b_err) > 0.02 then
					local nb = mod_s[13] + 0.08 * b_err
					if nb >= bar_beats then nb = nb - bar_beats elseif nb < 0.0 then nb = nb + bar_beats end
					mod_s[13] = nb
				end
			end
			-- Tempo-lock fast synced Dubstep/Wah LFO wobble (<= 1/2 bar) cleanly to the beat grid
			if p_dbars <= 0.5001 then
				local wcyc = time.beat / math.max(p_dbars * 4.0, 0.25)
				local w_ph = (wcyc - floor(wcyc)) * TWO_PI
				local w_err = w_ph - mod_s[5]
				if w_err > PI then w_err = w_err - TWO_PI elseif w_err < -PI then w_err = w_err + TWO_PI end
				if abs(w_err) > 0.08 then
					local nw = mod_s[5] + 0.06 * w_err
					if nw >= TWO_PI then nw = nw - TWO_PI elseif nw < 0.0 then nw = nw + TWO_PI end
					mod_s[5] = nw
				end
			end
		end
	end

	do
		local bar_s = (60.0 / bpm) * 4.0
		c.drift_inc  = TWO_PI / math.max(p_dbars * bar_s * srate, 0.04 * srate)
		c.phaser_inc = TWO_PI / math.max(bar_s * 0.85 * srate, 0.35 * srate)
		c.pump_inc   = pump_mult / math.max((60.0 / bpm) * srate, 1.0)
		c.beat_inc   = 1.0 / math.max((60.0 / bpm) * srate, 1.0)
		c.bar_beats  = bar_beats

		local g_kl = tan(PI * math.min(120.0, 0.45 * srate) / srate)
		c.a1_kl = 1.0 / (1.0 + g_kl * (g_kl + 1.414213562))
		c.a2_kl = g_kl * c.a1_kl; c.a3_kl = g_kl * c.a2_kl

		local g_ds = tan(PI * math.min(135.0, 0.45 * srate) / srate)
		c.a1_ds = 1.0 / (1.0 + g_ds * (g_ds + 1.414213562))
		c.a2_ds = g_ds * c.a1_ds; c.a3_ds = g_ds * c.a2_ds

		c.sat_lo_a  = 1.0 - math.exp(-TWO_PI * ((p_smode == 0) and 130.0 or 230.0) / srate)
		c.sat_pre_a = 1.0 - math.exp(-TWO_PI * 4800.0 / srate)
		c.sat_hi_a  = 1.0 - math.exp(-TWO_PI * ((p_smode == 0) and 10500.0 or ((p_smode == 1) and 8200.0 or 9200.0)) / srate)
		c.dst_php_a = 1.0 - math.exp(-TWO_PI * ((p_distm == 1) and 480.0 or ((p_distm == 3) and 340.0 or 280.0)) / srate)
		c.dst_plp_a = 1.0 - math.exp(-TWO_PI * ((p_distm == 1) and 1550.0 or 2000.0) / srate)
		c.dst_ilp_a = 1.0 - math.exp(-TWO_PI * ((p_distm == 4) and 2900.0 or ((p_distm == 3 or p_distm == 1) and 4200.0 or 4800.0)) / srate)
		c.ph_lp_a     = 1.0 - math.exp(-TWO_PI * 1650.0 / srate)
		c.ph_out_hp_a = 1.0 - math.exp(-TWO_PI * 185.0 / srate)
		c.ph_out_lp_a = 1.0 - math.exp(-TWO_PI * 2650.0 / srate)

		local g_sh = tan(PI * math.min(2650.0, 0.42 * srate) / srate)
		c.sh_a1 = 1.0 / (1.0 + g_sh * (g_sh + 1.414213562))
		c.sh_a2 = g_sh * c.sh_a1; c.sh_a3 = g_sh * c.sh_a2
		c.sh_hp_a   = 1.0 - math.exp(-TWO_PI * 460.0 / srate)
		c.sh_lp_a   = 1.0 - math.exp(-TWO_PI * 2850.0 / srate)
		c.rhp_a     = 1.0 - math.exp(-TWO_PI * ((p_rmode == 2) and 340.0 or 150.0) / srate)
		c.rin_lp_a  = 1.0 - math.exp(-TWO_PI * ((p_rmode == 1) and 9200.0 or ((p_rmode == 2) and 7200.0 or 6000.0)) / srate)
		c.mod_span  = ((p_rmode == 2) and 0.00155 or 0.00148) * srate

		local div_steps = 3.0
		if p_ddiv == 0 then div_steps = 2.0
		elseif p_ddiv == 1 then div_steps = 3.0
		elseif p_ddiv == 2 then div_steps = 4.0
		elseif p_ddiv == 3 then div_steps = 4.0 / 3.0
		elseif p_ddiv == 4 then div_steps = 8.0
		elseif p_ddiv == 5 then div_steps = 16.0
		elseif p_ddiv == 6 then div_steps = 32.0
		end
		local dsamp = div_steps * (srate * (60.0 / bpm) / 4.0)
		if p_dmode == 4 then dsamp = dsamp * 0.35 end
		c.tgt_dly_samp = clamp(dsamp, 32.0, DLY_MAX - 8.0)

		local g_lo = tan(PI * math.min(250.0, 0.45 * srate) / srate)
		c.a1_lo = 1.0 / (1.0 + g_lo * (g_lo + 1.414213562))
		c.a2_lo = g_lo * c.a1_lo; c.a3_lo = g_lo * c.a2_lo
		local g_hi = tan(PI * math.min(2500.0, 0.45 * srate) / srate)
		c.a1_hi = 1.0 / (1.0 + g_hi * (g_hi + 1.414213562))
		c.a2_hi = g_hi * c.a1_hi; c.a3_hi = g_hi * c.a2_hi
	end

	local iso_off_unity = (abs(t_iso_l - 1.0) > 0.0008) or (abs(t_iso_m - 1.0) > 0.0008) or (abs(t_iso_h - 1.0) > 0.0008)
	if iso_off_unity then
		iso_hold_samp = math.ceil(0.220 * srate)
	elseif iso_hold_samp > 0 then
		iso_hold_samp = math.max(0, iso_hold_samp - n_samples)
	end
	c.tgt_iso_eng = (iso_hold_samp > 0) and 1.0 or 0.0

	if first_run then
		p[1]  = ctrl[1]  or 0.00
		p[2]  = ctrl[2]  or 0.00
		p[3]  = ctrl[3]  or 0.00
		p[4]  = ctrl[4]  or 0.00
		p[5]  = ctrl[6]  or 0.00
		p[6]  = ctrl[7]  or 0.70
		p[7]  = ctrl[8]  or 0.00
		p[8]  = ctrl[11] or 0.45
		p[9]  = ctrl[12] or 0.00
		p[10] = ctrl[13] or 0.15
		p[11] = ctrl[14] or 0.00
		p[12] = ctrl[15] or 0.00
		p[13] = ctrl[16] or 0.00
		p[14] = ctrl[18] or 1.00
		p[15] = ctrl[20] or 0.00
		p[16] = ctrl[21] or 0.00
		p[17] = t_iso_l
		p[18] = t_iso_m
		p[19] = t_iso_h
		p[20] = t_fmix
	end

	local in_l, in_r = ins[1]:array(), ins[2]:array()
	local out_l, out_r = outs[1]:array(), outs[2]:array()
	local _djf, _djf_ap, _djf_w, _xov, _drv, _spc, _cf, _ms, _denv = djf_s, djf_ap, djf_w, xov_s, drv_s, spc_s, cur_f, mod_s, dly_env
	local dl_idx = dly_idx
	local _dly_l, _dly_r = dly_l, dly_r

	local pos = 1
	while pos <= n_samples do
		local blk = n_samples - pos + 1
		if blk > CTRL_BLOCK then blk = CTRL_BLOCK end
		local blk_end = pos + blk - 1

		do
			local tau_s = (mode_xfade_rem > 0) and 0.048 or 0.022
			if mode_xfade_rem > 0 then mode_xfade_rem = math.max(0, mode_xfade_rem - blk) end
			local sm = (blk == CTRL_BLOCK and tau_s == 0.022) and smooth_blk or (1.0 - math.exp(-blk / math.max(tau_s * srate, 1.0)))
			local sm_p11 = (blk == CTRL_BLOCK and tau_s == 0.022) and smooth_pump_blk or (1.0 - math.exp(-blk / math.max(0.036 * srate, 1.0)))
			p[1]  = p[1]  + sm * ((ctrl[1]  or 0.00) - p[1])
			p[2]  = p[2]  + sm * ((ctrl[2]  or 0.00) - p[2])
			p[3]  = p[3]  + sm * ((ctrl[3]  or 0.00) - p[3])
			p[4]  = p[4]  + sm * ((ctrl[4]  or 0.00) - p[4])
			p[5]  = p[5]  + sm * ((ctrl[6]  or 0.00) - p[5])
			p[6]  = p[6]  + sm * ((ctrl[7]  or 0.70) - p[6])
			p[7]  = p[7]  + sm * ((ctrl[8]  or 0.00) - p[7])
			p[8]  = p[8]  + sm * ((ctrl[11] or 0.45) - p[8])
			p[9]  = p[9]  + sm * ((ctrl[12] or 0.00) - p[9])
			p[10] = p[10] + sm * ((ctrl[13] or 0.15) - p[10])
			p[11] = p[11] + sm_p11 * ((ctrl[14] or 0.00) - p[11])
			p[12] = p[12] + sm * ((ctrl[15] or 0.00) - p[12])
			p[13] = p[13] + sm * ((ctrl[16] or 0.00) - p[13])
			p[14] = p[14] + sm * ((ctrl[18] or 1.00) - p[14])
			p[15] = p[15] + sm * ((ctrl[20] or 0.00) - p[15])
			p[16] = p[16] + sm * ((ctrl[21] or 0.00) - p[16])
			p[17] = p[17] + sm * (t_iso_l - p[17])
			p[18] = p[18] + sm * (t_iso_m - p[18])
			p[19] = p[19] + sm * (t_iso_h - p[19])
			p[20] = p[20] + sm * (t_fmix  - p[20])

			local trance_mod = 0.65 + 0.70 * p[1]

			local drift_lfo = sin(_ms[5])
			_ms[5] = _ms[5] + c.drift_inc * blk
			if _ms[5] >= TWO_PI then _ms[5] = _ms[5] - TWO_PI end

			for k = 1, 8 do
				local ph = fdn_lfo[k] + (TWO_PI * FDN_LFO_HZ[k] / srate) * blk
				if ph >= TWO_PI then ph = ph - TWO_PI end
				fdn_lfo[k] = ph
			end

			local s_fpos, s_fres, s_fdrift, s_wash, s_fmix = p[2], p[3], p[4], p[13], p[20]
			local end_taper = 1.0 - clamp((abs(s_fpos) - 0.82) / 0.18, 0.0, 1.0)
			local is_fast_wob = p_dbars <= 0.5001
			local center_scale = (is_fast_wob or p_fmode > 0 or abs(s_fpos) > 0.03) and 1.0 or (0.45 * s_fdrift)
			local wob_span = is_fast_wob and 0.46 or 0.30
			local drift_amt = wob_span * s_fdrift * trance_mod * drift_lfo * center_scale * end_taper
			local eff_fpos  = clamp(s_fpos + drift_amt + 0.56 * s_wash, -1.0, 1.0)
			local eff_res   = clamp(s_fres * 0.86 * (1.0 - 0.55 * s_wash), 0.0, 0.86)
			local af        = abs(eff_fpos)

			-- Gently roll extreme hi-hat fizz (>7.2 kHz) down during high Washout using the 4-pole LPF!
			local tgt_fc_lp = 20500.0 - 13300.0 * (s_wash ^ 1.25)
			local tgt_k1_lp, tgt_k2_lp = BW4_K1, BW4_K2
			local tgt_fc_hp = 4.0
			local tgt_k1_hp, tgt_k2_hp = BW4_K1, BW4_K2
			if eff_fpos < -0.001 then
				local u = clamp((-eff_fpos - 0.001) / 0.999, 0.0, 1.0)
				tgt_fc_lp = math.min(tgt_fc_lp, 20500.0 * ((24.0 / 20500.0) ^ (u ^ 0.85)))
				local engage = clamp(u / 0.08, 0.0, 1.0)
				local res_fl = 1.0 - 0.55 * clamp((u - 0.82) / 0.18, 0.0, 1.0)
				tgt_k1_lp = 1.0 / (0.54119610 + 0.35 * eff_res * engage * res_fl)
				tgt_k2_lp = 1.0 / (1.30656296 + 2.40 * eff_res * engage * res_fl)
			elseif eff_fpos > 0.001 then
				local u = clamp((eff_fpos - 0.001) / 0.999, 0.0, 1.0)
				if u < 0.02 then
					tgt_fc_hp = 4.0 + (16.0 - 4.0) * (u / 0.02)
				else
					tgt_fc_hp = 16.0 * ((6800.0 / 16.0) ^ (((u - 0.02) / 0.98) ^ 0.85))
				end
				local engage = clamp(u / 0.08, 0.0, 1.0)
				tgt_k1_hp = 1.0 / (0.54119610 + 0.35 * eff_res * engage)
				tgt_k2_hp = 1.0 / (1.30656296 + 2.40 * eff_res * engage)
			end
			c.tgt_g_lp  = tan(PI * clamp(tgt_fc_lp, 18.0, 0.44 * srate) / srate)
			c.tgt_g_hp  = tan(PI * clamp(tgt_fc_hp, 2.0,  0.44 * srate) / srate)
			c.tgt_k1_lp, c.tgt_k2_lp = tgt_k1_lp, tgt_k2_lp
			c.tgt_k1_hp, c.tgt_k2_hp = tgt_k1_hp, tgt_k2_hp

			-- Wah-Wah & Talking Vowel Formant ZDF coefficients
			local wah_fc1 = 620.0 * (4.1 ^ eff_fpos)
			local wah_fc2 = 1480.0 * (2.2 ^ eff_fpos)
			if p_fmode == 2 then
				-- Formant F1 (270..840 Hz) & F2 (720..2420 Hz) across OO -> OH -> AH -> EH -> EE
				local vn = 0.5 + 0.5 * eff_fpos
				wah_fc1 = 270.0 * ((840.0 / 270.0) ^ vn)
				wah_fc2 = 720.0 * ((2420.0 / 720.0) ^ (vn ^ 0.9))
			end
			local g_w1 = tan(PI * clamp(wah_fc1, 90.0, 0.42 * srate) / srate)
			local g_w2 = tan(PI * clamp(wah_fc2, 220.0, 0.43 * srate) / srate)
			local k_w  = 1.0 / (1.35 + 2.85 * math.max(eff_res, 0.30))
			c.w1_a1 = 1.0 / (1.0 + g_w1 * (g_w1 + k_w)); c.w1_a2 = g_w1 * c.w1_a1; c.w1_a3 = g_w1 * c.w1_a2
			c.w2_a1 = 1.0 / (1.0 + g_w2 * (g_w2 + k_w)); c.w2_a2 = g_w2 * c.w2_a1; c.w2_a3 = g_w2 * c.w2_a2
			c.w_k   = k_w

			-- Allpass phase-aligned wet/dry blend + smooth 100% dry center bypass at Flat (abs(eff_fpos) < 0.025)
			local res_pad = 1.0 / sqrt(1.0 + 0.85 * eff_res * clamp(af * 6.0, 0.0, 1.0))
			local eff_fmix = clamp(s_fmix + (1.0 - s_fmix) * s_wash, 0.0, 1.0)
			local f_engage_u = clamp(math.max((af - 0.002) / 0.023, s_wash / 0.002), 0.0, 1.0)
			if p_fmode > 0 and s_fdrift > 0.002 then
				f_engage_u = math.max(f_engage_u, clamp((s_fdrift - 0.002) / 0.03, 0.0, 1.0))
			end
			local f_act = f_engage_u * f_engage_u * (3.0 - 2.0 * f_engage_u)
			c.tgt_f_ap  = f_act
			c.tgt_wah   = (p_fmode == 1) and f_act or 0.0
			c.tgt_vowel = (p_fmode == 2) and f_act or 0.0
			if eff_fmix <= 0.0005 or f_act <= 0.0001 then
				c.tgt_fdry, c.tgt_fwet = 1.0, 0.0
			else
				local wet_amt = f_act * eff_fmix
				c.tgt_fdry = 1.0 - wet_amt
				c.tgt_fwet = wet_amt * res_pad
			end

			local sat_amt = clamp(clamp(p[15], 0.0, 1.0) + 0.65 * clamp(p[12], 0.0, 1.0), 0.0, 1.25)
			c.sat_amt  = sat_amt
			c.sat_on   = sat_amt > 0.0005
			c.sat_drv  = 1.0 + SAT_DRIVES[p_smode + 1] * (sat_amt ^ 1.05)
			c.sat_trm  = 1.0 / (1.0 + ((1.0 / SAT_TRIMS[p_smode + 1]) - 1.0) * (sat_amt ^ 0.78))
			-- Parallel console blend preserves crisp transient snap!
			c.sat_wet  = clamp(sat_amt * ((p_smode == 2) and 0.66 or 0.82), 0.0, 1.0)
			c.sat_lo_g = ((p_smode == 0) and 0.18 or ((p_smode == 2) and -0.12 or 0.06)) * sat_amt

			local eff_dist = clamp(p[16], 0.0, 1.0)
			c.eff_dist   = eff_dist
			c.dist_on    = eff_dist > 0.0005
			c.dist_gate  = clamp(eff_dist / 0.02, 0.0, 1.0)
			c.d_drv      = 1.0 + DIST_DRIVES[p_distm + 1] * (eff_dist ^ 1.08)
			c.d_trm      = 1.0 / (1.0 + ((1.0 / DIST_TRIMS[p_distm + 1]) - 1.0) * (eff_dist ^ 0.75))
			c.d_wet      = ((p_distm >= 3) and 0.72 or 0.78) * (eff_dist ^ 0.85)
			c.d_dry      = 1.0 - 0.68 * c.d_wet
			c.mid_push   = ((p_distm == 1) and 0.65 or ((p_distm == 0) and 0.14 or ((p_distm >= 3) and 0.20 or 0.30))) * eff_dist
			local cab_hz = ((p_distm == 2) and 3500.0 or ((p_distm == 3 or p_distm == 4) and 3600.0 or ((p_distm == 1) and 3800.0 or 4400.0))) - 600.0 * eff_dist
			local g_cab  = tan(PI * clamp(cab_hz, 1200.0, 0.44 * srate) / srate)
			local k_cab  = (p_distm >= 3) and 1.414213562 or 1.36
			c.cab_a1 = 1.0 / (1.0 + g_cab * (g_cab + k_cab))
			c.cab_a2 = g_cab * c.cab_a1; c.cab_a3 = g_cab * c.cab_a2

			local eff_phmix = clamp(p[9], 0.0, 1.0)
			c.ph_on = eff_phmix > 0.0005
			if c.ph_on then
				local lfo_l = 0.5 + 0.5 * sin(_ms[6])
				local lfo_r = 0.5 + 0.5 * cos(_ms[6])
				_ms[6] = _ms[6] + c.phaser_inc * blk
				if _ms[6] >= TWO_PI then _ms[6] = _ms[6] - TWO_PI end
				local tl = tan(PI * clamp(155.0 * (7.2 ^ lfo_l), 80.0, 0.43 * srate) / srate)
				local tr = tan(PI * clamp(155.0 * (7.2 ^ lfo_r), 80.0, 0.43 * srate) / srate)
				c.ph_al  = (tl - 1.0) / (tl + 1.0)
				c.ph_ar  = (tr - 1.0) / (tr + 1.0)
				local stg_scale = 4.0 / math.max(p_phstg, 4.0)
				c.ph_fb  = (0.08 + 0.10 * eff_phmix) * stg_scale
				c.ph_wet = 0.48 * eff_phmix
				c.ph_dry = 1.0 - 0.14 * eff_phmix
			end

			local w_lfo = 0.5 + 0.5 * sin(_ms[7])
			_ms[7] = _ms[7] + c.drift_inc * blk
			if _ms[7] >= TWO_PI then _ms[7] = _ms[7] - TWO_PI end
			c.side_gain = (p[10] <= 0.15) and (p[10] / 0.15)
				or (1.0 + ((p[10] - 0.15) / 0.85) * (1.05 + 0.30 * trance_mod * w_lfo))
			c.width_on = abs(c.side_gain - 1.0) > 0.001

			local eff_rmix  = clamp(p[5] + 0.68 * s_wash * (1.0 - 0.45 * p[5]), 0.0, 1.0)
			local eff_rsize = clamp(p[6] + 0.22 * s_wash, 0.1, 1.0)
			local r_scale   = (p_rmode == 1) and (0.52 + 0.58 * eff_rsize) or ((p_rmode == 2) and (0.72 + 0.88 * eff_rsize) or (0.66 + 0.72 * eff_rsize))
			c.r_fb     = (p_rmode == 1) and (0.64 + 0.220 * eff_rsize) or ((p_rmode == 2) and (0.73 + 0.180 * eff_rsize) or (0.68 + 0.215 * eff_rsize))
			c.ap_g     = (p_rmode == 1) and 0.68 or ((p_rmode == 2) and 0.65 or 0.67)
			-- Jot concert-hall HF air absorption + warm 200-500 Hz hall body: silky upper mids, zero metallic ring or mud!
			local damp_fc = (p_rmode == 1) and 4800.0 or ((p_rmode == 2) and 3300.0 or 3100.0)
			c.damp_a    = 1.0 - math.exp(-TWO_PI * damp_fc / srate)
			c.hf_abs    = clamp(((p_rmode == 1) and 0.40 or ((p_rmode == 2) and 0.40 or 0.56)) + 0.16 * s_wash, 0.10, 0.80)
			c.loop_hp_a = 1.0 - math.exp(-TWO_PI * (((p_rmode == 2) and 225.0 or 55.0) + 120.0 * s_wash) / srate)
			c.out_hp_a  = 1.0 - math.exp(-TWO_PI * (((p_rmode == 2) and 250.0 or 125.0) + 100.0 * s_wash) / srate)
			c.tgt_pre_samp = clamp(((p_rmode == 1) and 0.004 or ((p_rmode == 2) and 0.018 or 0.013)) * srate * (0.45 + 0.55 * eff_rsize), 2.0, PRE_MAX - 8.0)
			for k = 1, 8 do
				fdn_tgt[k] = clamp(FDN_MS[k] * srate * r_scale, 32.0, FDN_MAX - 12.0)
				fdn_g[k]   = c.r_fb ^ (FDN_MS[k] / 0.052)
			end
			local wash_pad = 1.0 / (1.0 + 0.42 * s_wash)
			local mode_trim = 1.52
			c.tgt_rev_gain = (eff_rmix > 0.0002) and ((eff_rmix ^ 0.76) * mode_trim * wash_pad) or 0.0
			c.rev_active   = (c.tgt_rev_gain > 0.0001) or (_cf[12] > 0.0001)
			c.is_shim_rev  = c.rev_active and (p_rmode == 2)
			if not c.is_shim_rev then _spc[15], _spc[16] = 0.0, 0.0 end

			local bdly = 5600.0
			if p_dmode == 1 then bdly = 3100.0
			elseif p_dmode == 2 then bdly = 2300.0
			elseif p_dmode == 3 then bdly = 7800.0
			elseif p_dmode == 4 then bdly = 4400.0
			elseif p_dmode == 5 then bdly = 6400.0
			end
			c.dly_lp_a = 1.0 - math.exp(-TWO_PI * math.max(2400.0, bdly - 2600.0 * s_wash) / srate)
			c.dly_hp_a = 1.0 - math.exp(-TWO_PI * ((p_dmode == 2) and 240.0 or (195.0 + 120.0 * s_wash)) / srate)

			local d_ramp   = clamp(p[7] / 0.16, 0.0, 1.0)
			local d_boost  = (p[8] > 0.50) and (0.26 * d_ramp * ((p[8] - 0.50) / 0.40)) or 0.0
			local eff_dmix = clamp(p[7] + d_boost + 0.24 * s_wash * (1.0 - 0.5 * p[7]), 0.0, 1.0)
			local eff_dfb  = clamp(p[8] * (1.0 - 0.22 * s_wash) + 0.14 * s_wash, 0.0, 0.88)
			if p_dmode == 4 then eff_dfb = eff_dfb * 0.42 end
			c.eff_dfb      = eff_dfb
			c.tgt_dly_gain = (eff_dmix > 0.0002) and ((eff_dmix ^ 0.92) * 1.05 * wash_pad) or 0.0
			c.dly_active   = (c.tgt_dly_gain > 0.0001) or (_cf[13] > 0.0001)
			c.tgt_dly_drums = p_ddrums and 1.0 or 0.0

			c.eff_pdep = clamp(p[11], 0.0, 1.0)
			c.pump_on  = c.eff_pdep > 0.0005
			c.p_shift  = p_pshift
			c.tgt_pump_ddry = p_pddry and 1.0 or 0.0

			local rev_duck = (eff_rmix > 0.30) and (1.0 - 0.38 * ((eff_rmix - 0.30) / 0.70)) or 1.0
			local wash_dry = (s_wash <= 0.40) and 1.0 or math.max(0.06, 1.0 - (s_wash - 0.40) * 1.55)
			c.proc_dry = wash_dry * rev_duck
			c.mix_wet  = p[14]
			c.mix_dry  = 1.0 - p[14]

			local any_active = (f_act > 0.001) or c.sat_on or c.dist_on or c.ph_on or c.width_on
				or c.rev_active or c.dly_active or c.pump_on or (c.tgt_iso_eng > 0.001)
			c.tgt_ceil_eng = any_active and 1.0 or 0.0

			if first_run then
				first_run = false
				_cf[1], _cf[2], _cf[3] = c.tgt_g_lp, c.tgt_k1_lp, c.tgt_k2_lp
				_cf[4], _cf[5], _cf[6] = c.tgt_g_hp, c.tgt_k1_hp, c.tgt_k2_hp
				_cf[7], _cf[8] = c.tgt_fdry, c.tgt_fwet
				_cf[9], _cf[10] = c.tgt_pre_samp, c.tgt_dly_samp
				_cf[11] = 1.0
				_cf[12], _cf[13] = c.tgt_rev_gain, c.tgt_dly_gain
				_cf[14] = p_klows and 1.0 or 0.0
				_cf[15] = c.tgt_iso_eng
				_cf[16] = c.tgt_f_ap
				_cf[17] = c.tgt_dly_drums
				_cf[18] = c.tgt_ceil_eng
				_cf[19] = c.tgt_wah
				_cf[20] = c.tgt_vowel
				_cf[21] = c.tgt_pump_ddry
				for k = 1, 8 do fdn_cur[k] = fdn_tgt[k] end
			end
		end

		for s = pos, blk_end do
			local raw_l = in_l[s]
			local raw_r = in_r[s]
			if raw_l ~= raw_l or raw_l > 64.0 or raw_l < -64.0 then
				raw_l = (raw_l ~= raw_l or raw_l == math.huge or raw_l == -math.huge) and 0.0 or clamp(raw_l, -64.0, 64.0)
			end
			if raw_r ~= raw_r or raw_r > 64.0 or raw_r < -64.0 then
				raw_r = (raw_r ~= raw_r or raw_r == math.huge or raw_r == -math.huge) and 0.0 or clamp(raw_r, -64.0, 64.0)
			end

			-- Keep 3-band LR4 isolator warm at all times; blend bit-transparent raw dry when resting at 0 dB
			local iso_l = run_iso_chan(raw_l, 0, c)
			local iso_r = run_iso_chan(raw_r, 16, c)
			local iso_slew = (c.tgt_iso_eng > _cf[15]) and filt_slew or (0.20 * filt_slew)
			_cf[15] = _cf[15] + iso_slew * (c.tgt_iso_eng - _cf[15])
			local dry_l = raw_l + _cf[15] * (iso_l - raw_l)
			local dry_r = raw_r + _cf[15] * (iso_r - raw_r)

			local proc_l, proc_r
			do
				_cf[1] = _cf[1] + filt_slew * (c.tgt_g_lp  - _cf[1])
				_cf[2] = _cf[2] + filt_slew * (c.tgt_k1_lp - _cf[2])
				_cf[3] = _cf[3] + filt_slew * (c.tgt_k2_lp - _cf[3])
				_cf[4] = _cf[4] + filt_slew * (c.tgt_g_hp  - _cf[4])
				_cf[5] = _cf[5] + filt_slew * (c.tgt_k1_hp - _cf[5])
				_cf[6] = _cf[6] + filt_slew * (c.tgt_k2_hp - _cf[6])
				_cf[7] = _cf[7] + filt_slew * (c.tgt_fdry  - _cf[7])
				_cf[8] = _cf[8] + filt_slew * (c.tgt_fwet  - _cf[8])
				_cf[16] = _cf[16] + filt_slew * (c.tgt_f_ap  - _cf[16])
				_cf[19] = _cf[19] + filt_slew * (c.tgt_wah   - _cf[19])
				_cf[20] = _cf[20] + filt_slew * (c.tgt_vowel - _cf[20])

				local gl, gh = _cf[1], _cf[4]
				local lp1_a1 = 1.0 / (1.0 + gl * (gl + _cf[2])); local lp1_a2 = gl * lp1_a1; local lp1_a3 = gl * lp1_a2
				local lp2_a1 = 1.0 / (1.0 + gl * (gl + _cf[3])); local lp2_a2 = gl * lp2_a1; local lp2_a3 = gl * lp2_a2
				local hp1_a1 = 1.0 / (1.0 + gh * (gh + _cf[5])); local hp1_a2 = gh * hp1_a1; local hp1_a3 = gh * hp1_a2
				local hp2_a1 = 1.0 / (1.0 + gh * (gh + _cf[6])); local hp2_a2 = gh * hp2_a1; local hp2_a3 = gh * hp2_a2

				local kap_l = 0.5 * (_cf[2] + _cf[3])
				local kap_h = 0.5 * (_cf[5] + _cf[6])
				local apl_a1 = 1.0 / (1.0 + gl * (gl + kap_l)); local apl_a2 = gl * apl_a1; local apl_a3 = gl * apl_a2
				local aph_a1 = 1.0 / (1.0 + gh * (gh + kap_h)); local aph_a2 = gh * aph_a1; local aph_a3 = gh * aph_a2

				local v3, v1, v2
				-- 4-pole ZDF LPF + HPF wet path (always clocked so _djf stays warm and phase-seamless!)
				v3 = dry_l - _djf[2]; v1 = lp1_a1 * _djf[1] + lp1_a2 * v3; v2 = _djf[2] + lp1_a2 * _djf[1] + lp1_a3 * v3
				_djf[1] = 2.0 * v1 - _djf[1]; _djf[2] = 2.0 * v2 - _djf[2]
				v3 = v2 - _djf[4]; v1 = lp2_a1 * _djf[3] + lp2_a2 * v3; v2 = _djf[4] + lp2_a2 * _djf[3] + lp2_a3 * v3
				_djf[3] = 2.0 * v1 - _djf[3]; _djf[4] = 2.0 * v2 - _djf[4]
				local lpf_l = v2

				v3 = dry_r - _djf[6]; v1 = lp1_a1 * _djf[5] + lp1_a2 * v3; v2 = _djf[6] + lp1_a2 * _djf[5] + lp1_a3 * v3
				_djf[5] = 2.0 * v1 - _djf[5]; _djf[6] = 2.0 * v2 - _djf[6]
				v3 = v2 - _djf[8]; v1 = lp2_a1 * _djf[7] + lp2_a2 * v3; v2 = _djf[8] + lp2_a2 * _djf[7] + lp2_a3 * v3
				_djf[7] = 2.0 * v1 - _djf[7]; _djf[8] = 2.0 * v2 - _djf[8]
				local lpf_r = v2

				v3 = lpf_l - _djf[10]; v1 = hp1_a1 * _djf[9] + hp1_a2 * v3; v2 = _djf[10] + hp1_a2 * _djf[9] + hp1_a3 * v3
				_djf[9] = 2.0 * v1 - _djf[9]; _djf[10] = 2.0 * v2 - _djf[10]
				local hp1_l = lpf_l - _cf[5] * v1 - v2
				v3 = hp1_l - _djf[12]; v1 = hp2_a1 * _djf[11] + hp2_a2 * v3; v2 = _djf[12] + hp2_a2 * _djf[11] + hp2_a3 * v3
				_djf[11] = 2.0 * v1 - _djf[11]; _djf[12] = 2.0 * v2 - _djf[12]
				local filt_l = hp1_l - _cf[6] * v1 - v2

				v3 = lpf_r - _djf[14]; v1 = hp1_a1 * _djf[13] + hp1_a2 * v3; v2 = _djf[14] + hp1_a2 * _djf[13] + hp1_a3 * v3
				_djf[13] = 2.0 * v1 - _djf[13]; _djf[14] = 2.0 * v2 - _djf[14]
				local hp1_r = lpf_r - _cf[5] * v1 - v2
				v3 = hp1_r - _djf[16]; v1 = hp2_a1 * _djf[15] + hp2_a2 * v3; v2 = _djf[16] + hp2_a2 * _djf[15] + hp2_a3 * v3
				_djf[15] = 2.0 * v1 - _djf[15]; _djf[16] = 2.0 * v2 - _djf[16]
				local filt_r = hp1_r - _cf[6] * v1 - v2

				-- Cascaded 2-pole ZDF Allpass dry path matching 4-pole SVF phase (zero cancellation at 43% / 50%!)
				v3 = dry_l - _djf_ap[2]; v1 = apl_a1 * _djf_ap[1] + apl_a2 * v3; v2 = _djf_ap[2] + apl_a2 * _djf_ap[1] + apl_a3 * v3
				_djf_ap[1] = 2.0 * v1 - _djf_ap[1]; _djf_ap[2] = 2.0 * v2 - _djf_ap[2]
				local apl_l = dry_l - 2.0 * kap_l * v1
				v3 = apl_l - _djf_ap[4]; v1 = aph_a1 * _djf_ap[3] + aph_a2 * v3; v2 = _djf_ap[4] + aph_a2 * _djf_ap[3] + aph_a3 * v3
				_djf_ap[3] = 2.0 * v1 - _djf_ap[3]; _djf_ap[4] = 2.0 * v2 - _djf_ap[4]
				local ap_dry_l = apl_l - 2.0 * kap_h * v1

				v3 = dry_r - _djf_ap[6]; v1 = apl_a1 * _djf_ap[5] + apl_a2 * v3; v2 = _djf_ap[6] + apl_a2 * _djf_ap[5] + apl_a3 * v3
				_djf_ap[5] = 2.0 * v1 - _djf_ap[5]; _djf_ap[6] = 2.0 * v2 - _djf_ap[6]
				local apl_r = dry_r - 2.0 * kap_l * v1
				v3 = apl_r - _djf_ap[8]; v1 = aph_a1 * _djf_ap[7] + aph_a2 * v3; v2 = _djf_ap[8] + aph_a2 * _djf_ap[7] + aph_a3 * v3
				_djf_ap[7] = 2.0 * v1 - _djf_ap[7]; _djf_ap[8] = 2.0 * v2 - _djf_ap[8]
				local ap_dry_r = apl_r - 2.0 * kap_h * v1

				-- Optional Wah-Wah Bandpass & Talking Vowel Formant path (smoothly blended when active)
				local wmix = _cf[19] + _cf[20]
				if wmix > 0.0002 then
					local w1a1, w1a2, w1a3 = c.w1_a1, c.w1_a2, c.w1_a3
					local w2a1, w2a2, w2a3 = c.w2_a1, c.w2_a2, c.w2_a3
					local wk = c.w_k
					v3 = dry_l - _djf_w[2]; v1 = w1a1 * _djf_w[1] + w1a2 * v3; v2 = _djf_w[2] + w1a2 * _djf_w[1] + w1a3 * v3
					_djf_w[1] = 2.0 * v1 - _djf_w[1]; _djf_w[2] = 2.0 * v2 - _djf_w[2]
					local bp1_l, lp_w_l = wk * v1, v2
					v3 = dry_l - _djf_w[4]; v1 = w2a1 * _djf_w[3] + w2a2 * v3; v2 = _djf_w[4] + w2a2 * _djf_w[3] + w2a3 * v3
					_djf_w[3] = 2.0 * v1 - _djf_w[3]; _djf_w[4] = 2.0 * v2 - _djf_w[4]
					local bp2_l = wk * v1

					v3 = dry_r - _djf_w[6]; v1 = w1a1 * _djf_w[5] + w1a2 * v3; v2 = _djf_w[6] + w1a2 * _djf_w[5] + w1a3 * v3
					_djf_w[5] = 2.0 * v1 - _djf_w[5]; _djf_w[6] = 2.0 * v2 - _djf_w[6]
					local bp1_r, lp_w_r = wk * v1, v2
					v3 = dry_r - _djf_w[8]; v1 = w2a1 * _djf_w[7] + w2a2 * v3; v2 = _djf_w[8] + w2a2 * _djf_w[7] + w2a3 * v3
					_djf_w[7] = 2.0 * v1 - _djf_w[7]; _djf_w[8] = 2.0 * v2 - _djf_w[8]
					local bp2_r = wk * v1

					local wah_l = soft_sat((1.55 * bp1_l + 0.24 * lp_w_l) * 1.12)
					local wah_r = soft_sat((1.55 * bp1_r + 0.24 * lp_w_r) * 1.12)
					local vow_l = soft_sat((1.15 * bp1_l + 0.95 * bp2_l + 0.18 * lp_w_l) * 1.08)
					local vow_r = soft_sat((1.15 * bp1_r + 0.95 * bp2_r + 0.18 * lp_w_r) * 1.08)
					local char_l = (_cf[19] * wah_l + _cf[20] * vow_l) / math.max(wmix, 1e-6)
					local char_r = (_cf[19] * wah_r + _cf[20] * vow_r) / math.max(wmix, 1e-6)
					local wm = clamp(wmix, 0.0, 1.0)
					filt_l = filt_l + wm * (char_l - filt_l)
					filt_r = filt_r + wm * (char_r - filt_r)
					ap_dry_l = ap_dry_l + wm * (dry_l - ap_dry_l)
					ap_dry_r = ap_dry_r + wm * (dry_r - ap_dry_r)
				end

				local ref_dry_l = dry_l + _cf[16] * (ap_dry_l - dry_l)
				local ref_dry_r = dry_r + _cf[16] * (ap_dry_r - dry_r)
				proc_l = ref_dry_l * _cf[7] + filt_l * _cf[8]
				proc_r = ref_dry_r * _cf[7] + filt_r * _cf[8]
			end

			-- 4x-Oversampled Analog Saturation (Tape / Tube / Warm) with click-free wake seeding
			if c.sat_on then
				if not was_sat_on then
					was_sat_on = true
					_drv[1], _drv[2] = proc_l, proc_r
					_drv[23], _drv[24] = proc_l, proc_r
					_drv[3], _drv[4] = proc_l, proc_r
					_drv[5], _drv[6] = proc_l * c.sat_drv, proc_r * c.sat_drv
					_drv[7], _drv[8], _drv[9], _drv[10] = 0.0, 0.0, 0.0, 0.0
					c._seed_sat_dc = true
				end
				local sat_amt, sat_trm, sat_hi_a = c.sat_amt, c.sat_trm, c.sat_hi_a
				_drv[1]  = _drv[1]  + c.sat_lo_a  * (proc_l - _drv[1])
				_drv[2]  = _drv[2]  + c.sat_lo_a  * (proc_r - _drv[2])
				_drv[23] = _drv[23] + c.sat_pre_a * (proc_l - _drv[23])
				_drv[24] = _drv[24] + c.sat_pre_a * (proc_r - _drv[24])
				local base_l = (p_smode == 1) and (0.64 * proc_l + 0.36 * _drv[23]) or proc_l
				local base_r = (p_smode == 1) and (0.64 * proc_r + 0.36 * _drv[24]) or proc_r
				local xl = (base_l + c.sat_lo_g * _drv[1]) * c.sat_drv
				local xr = (base_r + c.sat_lo_g * _drv[2]) * c.sat_drv
				local pl, pr = _drv[5], _drv[6]
				_drv[5], _drv[6] = xl, xr
				local x1l, x2l, x3l = 0.75 * pl + 0.25 * xl, 0.50 * pl + 0.50 * xl, 0.25 * pl + 0.75 * xl
				local x1r, x2r, x3r = 0.75 * pr + 0.25 * xr, 0.50 * pr + 0.50 * xr, 0.25 * pr + 0.75 * xr
				local sh_l_out, sh_r_out
				if p_smode == 1 then
					local b = 0.22 * sat_amt
					local sb = soft_sat(b)
					local raw_sl = 0.25 * (
						(soft_sat(x1l + b + 0.12 * x1l * abs(x1l)) - sb) +
						(soft_sat(x2l + b + 0.12 * x2l * abs(x2l)) - sb) +
						(soft_sat(x3l + b + 0.12 * x3l * abs(x3l)) - sb) +
						(soft_sat(xl  + b + 0.12 * xl  * abs(xl))  - sb)
					)
					local raw_sr = 0.25 * (
						(soft_sat(x1r + b + 0.12 * x1r * abs(x1r)) - sb) +
						(soft_sat(x2r + b + 0.12 * x2r * abs(x2r)) - sb) +
						(soft_sat(x3r + b + 0.12 * x3r * abs(x3r)) - sb) +
						(soft_sat(xr  + b + 0.12 * xr  * abs(xr))  - sb)
					)
					if c._seed_sat_dc then
						c._seed_sat_dc = false
						_drv[7], _drv[8] = raw_sl, raw_sl
						_drv[9], _drv[10] = raw_sr, raw_sr
					else
						_drv[8]  = raw_sl - _drv[7] + 0.996 * _drv[8];  _drv[7] = raw_sl
						_drv[10] = raw_sr - _drv[9] + 0.996 * _drv[10]; _drv[9] = raw_sr
					end
					local dcl, dcr = _drv[8] * sat_trm, _drv[10] * sat_trm
					_drv[3] = _drv[3] + sat_hi_a * (dcl - _drv[3])
					_drv[4] = _drv[4] + sat_hi_a * (dcr - _drv[4])
					local hf_m = 0.36 * sat_amt
					sh_l_out = dcl * (1.0 - hf_m) + _drv[3] * hf_m
					sh_r_out = dcr * (1.0 - hf_m) + _drv[4] * hf_m
				elseif p_smode == 2 then
					c._seed_sat_dc = false
					local raw_sl = 0.25 * (x1l / sqrt(1.0 + x1l*x1l) + x2l / sqrt(1.0 + x2l*x2l) + x3l / sqrt(1.0 + x3l*x3l) + xl / sqrt(1.0 + xl*xl)) * 1.16 * sat_trm
					local raw_sr = 0.25 * (x1r / sqrt(1.0 + x1r*x1r) + x2r / sqrt(1.0 + x2r*x2r) + x3r / sqrt(1.0 + x3r*x3r) + xr / sqrt(1.0 + xr*xr)) * 1.16 * sat_trm
					_drv[3] = _drv[3] + sat_hi_a * (raw_sl - _drv[3])
					_drv[4] = _drv[4] + sat_hi_a * (raw_sr - _drv[4])
					local hf_m = 0.30 * sat_amt
					sh_l_out = raw_sl * (1.0 - hf_m) + _drv[3] * hf_m
					sh_r_out = raw_sr * (1.0 - hf_m) + _drv[4] * hf_m
				else
					c._seed_sat_dc = false
					local raw_sl = 0.25 * (soft_sat(x1l) + soft_sat(x2l) + soft_sat(x3l) + soft_sat(xl)) * 1.06 * sat_trm
					local raw_sr = 0.25 * (soft_sat(x1r) + soft_sat(x2r) + soft_sat(x3r) + soft_sat(xr)) * 1.06 * sat_trm
					_drv[3] = _drv[3] + sat_hi_a * (raw_sl - _drv[3])
					_drv[4] = _drv[4] + sat_hi_a * (raw_sr - _drv[4])
					local hf_m = 0.38 * sat_amt
					sh_l_out = raw_sl * (1.0 - hf_m) + _drv[3] * hf_m
					sh_r_out = raw_sr * (1.0 - hf_m) + _drv[4] * hf_m
				end
				proc_l = proc_l * (1.0 - c.sat_wet) + sh_l_out * c.sat_wet
				proc_r = proc_r * (1.0 - c.sat_wet) + sh_r_out * c.sat_wet
			else
				was_sat_on = false
				_drv[5], _drv[6] = proc_l, proc_r
			end

			-- Keep-Lows 120 Hz LR2 Split
			local sub_l, sub_r = 0.0, 0.0
			local band_l, band_r = proc_l, proc_r
			do
				local a1, a2, a3 = c.a1_kl, c.a2_kl, c.a3_kl
				local v3 = proc_l - _xov[2]; local v1 = a1 * _xov[1] + a2 * v3; local v2 = _xov[2] + a2 * _xov[1] + a3 * v3
				_xov[1] = 2.0 * v1 - _xov[1]; _xov[2] = 2.0 * v2 - _xov[2]
				local ksub_l = v2

				v3 = proc_r - _xov[4]; v1 = a1 * _xov[3] + a2 * v3; v2 = _xov[4] + a2 * _xov[3] + a3 * v3
				_xov[3] = 2.0 * v1 - _xov[3]; _xov[4] = 2.0 * v2 - _xov[4]
				local ksub_r = v2

				_cf[14] = _cf[14] + filt_slew * ((p_klows and 1.0 or 0.0) - _cf[14])
				sub_l, sub_r = ksub_l * _cf[14], ksub_r * _cf[14]
				band_l = proc_l - sub_l
				band_r = proc_r - sub_r
			end

			-- Keep 135 Hz distortion band-split warm even when idle so waking Distortion from 0% never pops
			local dsub_raw_l, dsub_raw_r
			do
				local a1, a2, a3 = c.a1_ds, c.a2_ds, c.a3_ds
				local v3 = band_l - _xov[6]; local v1 = a1 * _xov[5] + a2 * v3; local v2 = _xov[6] + a2 * _xov[5] + a3 * v3
				_xov[5] = 2.0 * v1 - _xov[5]; _xov[6] = 2.0 * v2 - _xov[6]
				dsub_raw_l = v2

				v3 = band_r - _xov[8]; local v1r = a1 * _xov[7] + a2 * v3; local v2r = _xov[8] + a2 * _xov[7] + a3 * v3
				_xov[7] = 2.0 * v1r - _xov[7]; _xov[8] = 2.0 * v2r - _xov[8]
				dsub_raw_r = v2r
			end

			-- 5-Mode Warm Multiband 4x/2x-Oversampled Cabinet-Voiced Distortion
			if c.dist_on then
				local eff_dist, gate = c.eff_dist, c.dist_gate
				local dsub_l, dmid_l = dsub_raw_l, band_l - dsub_raw_l
				local dsub_r, dmid_r = dsub_raw_r, band_r - dsub_raw_r
				if not was_dist_on then
					was_dist_on = true
					_drv[11], _drv[12] = dmid_l, dmid_r
					_drv[13], _drv[14] = 0.0, 0.0
					_drv[15], _drv[16] = dmid_l, dmid_r
					_drv[17], _drv[18] = dmid_l * c.d_drv, dmid_r * c.d_drv
					_xov[9], _xov[10], _xov[11], _xov[12] = 0.0, dmid_l, 0.0, dmid_r
					c._seed_dist_dc = true
				end

				local sub_d = 1.0 + 0.55 * eff_dist
				local sub_pad = 1.0 / (1.0 + 0.18 * eff_dist)
				dsub_l = soft_sat(dsub_l * sub_d) * sub_pad
				dsub_r = soft_sat(dsub_r * sub_d) * sub_pad
				if p_klows then
					sub_l = sub_l + gate * (soft_sat(sub_l * sub_d) * sub_pad - sub_l)
					sub_r = sub_r + gate * (soft_sat(sub_r * sub_d) * sub_pad - sub_r)
				end

				_drv[11] = _drv[11] + c.dst_php_a * (dmid_l - _drv[11])
				_drv[12] = _drv[12] + c.dst_php_a * (dmid_r - _drv[12])
				local hpm_l = dmid_l - _drv[11]
				local hpm_r = dmid_r - _drv[12]
				_drv[13] = _drv[13] + c.dst_plp_a * (hpm_l - _drv[13])
				_drv[14] = _drv[14] + c.dst_plp_a * (hpm_r - _drv[14])
				local bm_l = (p_distm == 2) and (dmid_l + 0.22 * eff_dist * _drv[11]) or ((p_distm == 3) and (0.58 * dmid_l + 0.42 * hpm_l) or dmid_l)
				local bm_r = (p_distm == 2) and (dmid_r + 0.22 * eff_dist * _drv[12]) or ((p_distm == 3) and (0.58 * dmid_r + 0.42 * hpm_r) or dmid_r)
				_drv[15] = _drv[15] + c.dst_ilp_a * ((bm_l + c.mid_push * _drv[13]) - _drv[15])
				_drv[16] = _drv[16] + c.dst_ilp_a * ((bm_r + c.mid_push * _drv[14]) - _drv[16])

				local xl = _drv[15] * c.d_drv
				local xr = _drv[16] * c.d_drv
				local pl, pr = _drv[17], _drv[18]
				_drv[17], _drv[18] = xl, xr

				local raw_dl, raw_dr
				if p_distm >= 3 then
					raw_dl = 0.25 * (
						shape_dist(0.75 * pl + 0.25 * xl, p_distm, eff_dist) +
						shape_dist(0.50 * pl + 0.50 * xl, p_distm, eff_dist) +
						shape_dist(0.25 * pl + 0.75 * xl, p_distm, eff_dist) +
						shape_dist(xl, p_distm, eff_dist)
					)
					raw_dr = 0.25 * (
						shape_dist(0.75 * pr + 0.25 * xr, p_distm, eff_dist) +
						shape_dist(0.50 * pr + 0.50 * xr, p_distm, eff_dist) +
						shape_dist(0.25 * pr + 0.75 * xr, p_distm, eff_dist) +
						shape_dist(xr, p_distm, eff_dist)
					)
				else
					raw_dl = 0.5 * (shape_dist(0.5 * (pl + xl), p_distm, eff_dist) + shape_dist(xl, p_distm, eff_dist))
					raw_dr = 0.5 * (shape_dist(0.5 * (pr + xr), p_distm, eff_dist) + shape_dist(xr, p_distm, eff_dist))
				end
				if c._seed_dist_dc then
					c._seed_dist_dc = false
					_drv[19], _drv[20] = raw_dl, raw_dl
					_drv[21], _drv[22] = raw_dr, raw_dr
				else
					_drv[20] = raw_dl - _drv[19] + 0.996 * _drv[20]; _drv[19] = raw_dl
					_drv[22] = raw_dr - _drv[21] + 0.996 * _drv[22]; _drv[21] = raw_dr
				end

				local ca1, ca2, ca3 = c.cab_a1, c.cab_a2, c.cab_a3
				local v3 = _drv[20] - _xov[10]; local v1 = ca1 * _xov[9] + ca2 * v3; local v2 = _xov[10] + ca2 * _xov[9] + ca3 * v3
				_xov[9] = 2.0 * v1 - _xov[9]; _xov[10] = 2.0 * v2 - _xov[10]
				local cab_l = v2 * c.d_trm

				v3 = _drv[22] - _xov[12]; v1 = ca1 * _xov[11] + ca2 * v3; v2 = _xov[12] + ca2 * _xov[11] + ca3 * v3
				_xov[11] = 2.0 * v1 - _xov[11]; _xov[12] = 2.0 * v2 - _xov[12]
				local cab_r = v2 * c.d_trm

				local dout_l = dsub_l + dmid_l * c.d_dry + cab_l * c.d_wet
				local dout_r = dsub_r + dmid_r * c.d_dry + cab_r * c.d_wet
				band_l = band_l + gate * (dout_l - band_l)
				band_r = band_r + gate * (dout_r - band_r)
			else
				was_dist_on = false
				_drv[17], _drv[18] = band_l, band_r
			end

			if c.ph_on then
				if not was_ph_on then
					was_ph_on = true
					for st = 1, 8 do ph_zl[st], ph_zr[st] = 0.0, 0.0 end
					_ms[1], _ms[2], _ms[3], _ms[4] = 0.0, 0.0, 0.0, 0.0
					_ms[9], _ms[10] = band_l, band_r
					_ms[11], _ms[12] = 0.0, 0.0
				end
				_ms[3] = _ms[3] + c.ph_lp_a * (_ms[1] - _ms[3])
				_ms[4] = _ms[4] + c.ph_lp_a * (_ms[2] - _ms[4])
				local xl = soft_sat(band_l + c.ph_fb * _ms[3])
				local xr = soft_sat(band_r + c.ph_fb * _ms[4])
				local ph_al, ph_ar = c.ph_al, c.ph_ar
				local tap_l, tap_r = xl, xr
				for st = 1, 8 do
					local yl = ph_al * xl + ph_zl[st]; ph_zl[st] = xl - ph_al * yl; xl = yl
					local yr = ph_ar * xr + ph_zr[st]; ph_zr[st] = xr - ph_ar * yr; xr = yr
					if st == p_phstg then tap_l, tap_r = xl, xr end
				end
				xl, xr = tap_l, tap_r
				_ms[1] = soft_sat(xl * 1.10) * 0.85
				_ms[2] = soft_sat(xr * 1.10) * 0.85
				-- Band-focus phaser wet signal to 185 Hz..2.65 kHz so crisp hi-hats & vocal air never get metallic comb notches!
				_ms[9]  = _ms[9]  + c.ph_out_hp_a * (xl - _ms[9])
				_ms[10] = _ms[10] + c.ph_out_hp_a * (xr - _ms[10])
				_ms[11] = _ms[11] + c.ph_out_lp_a * ((xl - _ms[9])  - _ms[11])
				_ms[12] = _ms[12] + c.ph_out_lp_a * ((xr - _ms[10]) - _ms[12])
				band_l = band_l * c.ph_dry + _ms[11] * c.ph_wet
				band_r = band_r * c.ph_dry + _ms[12] * c.ph_wet
			else
				was_ph_on = false
			end

			if c.width_on then
				local mid = 0.5 * (band_l + band_r)
				local side = 0.5 * (band_l - band_r) * c.side_gain
				band_l = mid + side
				band_r = mid - side
			end

			proc_l = sub_l + band_l
			proc_r = sub_r + band_r
			local fx_in_l = band_l + sub_l * (1.0 - _cf[14])
			local fx_in_r = band_r + sub_r * (1.0 - _cf[14])

			-- Percussive / transient detector for Delay "Drums Only" mode (2ms attack / 90ms decay)
			local env_x = 0.5 * (abs(proc_l) + abs(proc_r))
			local f_env = _denv[1]
			f_env = f_env + ((env_x > f_env) and tr_fast_att or tr_fast_rel) * (env_x - f_env)
			local s_env = _denv[2]
			s_env = s_env + ((env_x > s_env) and tr_slow_att or tr_slow_rel) * (env_x - s_env)
			local tr_crest = math.max(0.0, f_env - 1.08 * s_env) / (s_env + 0.015)
			local tgt_dgate = clamp((tr_crest - 0.12) * 3.2, 0.0, 1.0)
			local d_gate = _denv[3]
			d_gate = d_gate + ((tgt_dgate > d_gate) and tr_gate_att or tr_gate_rel) * (tgt_dgate - d_gate)
			_denv[1], _denv[2], _denv[3] = f_env, s_env, d_gate

			_cf[17] = _cf[17] + filt_slew * (c.tgt_dly_drums - _cf[17])
			local dly_in_gain = 1.0 + _cf[17] * (d_gate - 1.0)
			local dly_in_l = fx_in_l * dly_in_gain
			local dly_in_r = fx_in_r * dly_in_gain

			_cf[12] = _cf[12] + filt_slew * (c.tgt_rev_gain - _cf[12])
			_cf[13] = _cf[13] + filt_slew * (c.tgt_dly_gain - _cf[13])
			local rl, rr = run_reverb(fx_in_l, fx_in_r, c)
			local send_l = rl * _cf[12]
			local send_r = rr * _cf[12]

			do
				local dstep = len_slew * (c.tgt_dly_samp - _cf[10])
				if dstep > 0.45 then dstep = 0.45 elseif dstep < -0.45 then dstep = -0.45 end
				local ds = _cf[10] + dstep
				_cf[10] = ds
				local ddi = floor(ds)
				local dfrac = ds - ddi
				local di0 = dl_idx - ddi; if di0 < 1 then di0 = di0 + DLY_MAX end
				local di1 = di0 - 1; if di1 < 1 then di1 = di1 + DLY_MAX end
				local rd_l = _dly_l[di0] + dfrac * (_dly_l[di1] - _dly_l[di0])
				local rd_r = _dly_r[di0] + dfrac * (_dly_r[di1] - _dly_r[di0])

				_spc[5] = _spc[5] + c.dly_hp_a * (rd_l - _spc[5])
				_spc[6] = _spc[6] + c.dly_hp_a * (rd_r - _spc[6])
				_spc[3] = _spc[3] + c.dly_lp_a * ((rd_l - _spc[5]) - _spc[3])
				_spc[4] = _spc[4] + c.dly_lp_a * ((rd_r - _spc[6]) - _spc[4])

				if c.dly_active then
					local fb_sig_l = soft_sat(_spc[3] * 1.08)
					local fb_sig_r = soft_sat(_spc[4] * 1.08)
					local dly_duck = 1.0 / (1.0 + 0.55 * (abs(dly_in_l) + abs(dly_in_r)))
					local eff_dfb = c.eff_dfb

					local dly_out_l, dly_out_r
					if p_dmode == 0 then
						local mono_in = 0.55 * (dly_in_l + dly_in_r)
						_dly_l[dl_idx] = mono_in + eff_dfb * fb_sig_r
						_dly_r[dl_idx] = eff_dfb * fb_sig_l
						dly_out_l, dly_out_r = _spc[3] * dly_duck, _spc[4] * dly_duck
					elseif p_dmode == 3 or p_dmode == 4 then
						_dly_l[dl_idx] = dly_in_l + eff_dfb * fb_sig_l
						_dly_r[dl_idx] = dly_in_r + eff_dfb * fb_sig_r
						dly_out_l, dly_out_r = _spc[3] * dly_duck, _spc[4] * dly_duck
					elseif p_dmode == 5 then
						local sl, sr, fbl, fbr = step_dly_shimmer(_spc[3], _spc[4], c)
						_dly_l[dl_idx] = dly_in_l + eff_dfb * (0.52 * fb_sig_l + 0.48 * fbl)
						_dly_r[dl_idx] = dly_in_r + eff_dfb * (0.52 * fb_sig_r + 0.48 * fbr)
						dly_out_l = (0.48 * _spc[3] + 0.62 * sl) * dly_duck
						dly_out_r = (0.48 * _spc[4] + 0.62 * sr) * dly_duck
					else
						_dly_l[dl_idx] = dly_in_l + eff_dfb * (0.86 * fb_sig_l + 0.14 * fb_sig_r)
						_dly_r[dl_idx] = dly_in_r + eff_dfb * (0.86 * fb_sig_r + 0.14 * fb_sig_l)
						dly_out_l, dly_out_r = fb_sig_l * dly_duck, fb_sig_r * dly_duck
					end
					send_l = send_l + dly_out_l * _cf[13]
					send_r = send_r + dly_out_r * _cf[13]
				else
					_dly_l[dl_idx] = (p_dmode == 0) and (0.55 * (dly_in_l + dly_in_r)) or dly_in_l
					_dly_r[dl_idx] = (p_dmode == 0) and 0.0 or dly_in_r
				end
				dl_idx = dl_idx + 1
				if dl_idx > DLY_MAX then dl_idx = 1 end
			end

			-- Smooth C1 raised-cosine Pump ducking curve + +1 Beat downbeat guard + Drums Dry transient bypass
			local tgt_penv = 1.0
			if c.pump_on then
				local bpos = _ms[13]
				if c.p_shift and bpos < 1.0 then
					tgt_penv = 1.0
				else
					local ph = _ms[8]
					if c.p_shift then
						local scyc = (bpos - 1.0) * pump_mult
						ph = scyc - floor(scyc)
					end
					local eff_pdep = c.eff_pdep
					if ph < 0.12 then
						local d = 0.5 - 0.5 * cos(PI * (ph / 0.12))
						tgt_penv = 1.0 - eff_pdep * d
					else
						local u = (ph - 0.12) / 0.88
						local swell = 0.5 - 0.5 * cos(PI * (u ^ 0.85))
						tgt_penv = 1.0 - eff_pdep * (1.0 - swell)
					end
				end
			end
			_cf[11] = _cf[11] + pump_slew * (tgt_penv - _cf[11])
			_cf[21] = _cf[21] + filt_slew * (c.tgt_pump_ddry - _cf[21])
			local p_gain = _cf[11]
			local drum_keep = _cf[21] * clamp(d_gate * 1.28, 0.0, 1.0)
			local sub_keep  = _cf[21] * clamp(0.45 + d_gate * 0.85, 0.0, 1.0)
			local band_pgain = p_gain + drum_keep * (1.0 - p_gain)
			local sub_pgain  = p_gain + sub_keep * (1.0 - p_gain)
			local bus_l = (band_l * band_pgain + sub_l * sub_pgain) * c.proc_dry + send_l * p_gain
			local bus_r = (band_r * band_pgain + sub_r * sub_pgain) * c.proc_dry + send_r * p_gain

			_ms[8] = _ms[8] + c.pump_inc
			if _ms[8] >= 1.0 then _ms[8] = _ms[8] - 1.0 end
			_ms[13] = _ms[13] + c.beat_inc
			if _ms[13] >= c.bar_beats then _ms[13] = _ms[13] - c.bar_beats end

			local mix_l = raw_l * c.mix_dry + bus_l * c.mix_wet
			local mix_r = raw_r * c.mix_dry + bus_r * c.mix_wet
			_cf[18] = _cf[18] + filt_slew * (c.tgt_ceil_eng - _cf[18])
			local ceil_e = _cf[18]
			local final_l = clamp(mix_l, -0.978, 0.978) + ceil_e * (soft_ceiling(mix_l) - clamp(mix_l, -0.978, 0.978))
			local final_r = clamp(mix_r, -0.978, 0.978) + ceil_e * (soft_ceiling(mix_r) - clamp(mix_r, -0.978, 0.978))

			-- 20ms clickless insertion warmup crossfade after dsp_init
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

		for i = 1, 16 do _djf[i] = flush_denorm(_djf[i]) end
		for i = 1, 8 do _djf_ap[i] = flush_denorm(_djf_ap[i]); _djf_w[i] = flush_denorm(_djf_w[i]) end
		for i = 1, 3 do _denv[i] = flush_denorm(_denv[i]) end
		for i = 1, 12 do _xov[i] = flush_denorm(_xov[i]) end
		for i = 1, 24 do _drv[i] = flush_denorm(_drv[i]) end
		for i = 1, 32 do _spc[i] = flush_denorm(_spc[i]) end
		for i = 1, 32 do iso_s[i] = flush_denorm(iso_s[i]) end
		for i = 1, 4 do _ms[i] = flush_denorm(_ms[i]) end
		for i = 9, 12 do _ms[i] = flush_denorm(_ms[i]) end
		for k = 1, 8 do
			ph_zl[k] = flush_denorm(ph_zl[k]); ph_zr[k] = flush_denorm(ph_zr[k])
			fdn_ap[k] = flush_denorm(fdn_ap[k])
			fdn_lp[k] = flush_denorm(fdn_lp[k]); fdn_hp[k] = flush_denorm(fdn_hp[k])
		end

		pos = blk_end + 1
	end

	dly_idx = dl_idx
end
