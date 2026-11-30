ardour {
	["type"]    = "dsp",
	["name"]    = "HypnoMix Entrancer",
	["category"] = "Effect",
	["license"] = "MIT",
	["author"]  = "HypnoMix",
	["description"] = [[Master & group-bus song-evolution processor matching hypnomix/session/entrancer_fx.py:
bipolar TPT SVF DJ filter with slow multi-bar drift, 4-comb diffuse space reverb wash,
tempo-synced delay (Ping-Pong, Tape, Dub), slow allpass phaser, M/S stereo width breathing,
1/4-note trance pump, warmth saturation, one-knob washout, keep-lows crossover, and wet/dry mix.]]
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
		{ ["type"] = "input", name = "Trance Amount",        min = 0.0,  max = 1.0,   default = 0.50 },
		{ ["type"] = "input", name = "Filter Pos (-LP/+HP)", min = -1.0, max = 1.0,   default = 0.00 },
		{ ["type"] = "input", name = "Filter Resonance",     min = 0.0,  max = 0.85,  default = 0.25 },
		{ ["type"] = "input", name = "Filter Drift",         min = 0.0,  max = 1.0,   default = 0.20 },
		{ ["type"] = "input", name = "Drift Bars",           min = 2,    max = 64,    default = 16,   integer = true },
		{ ["type"] = "input", name = "Reverb Wash",          min = 0.0,  max = 1.0,   default = 0.20 },
		{ ["type"] = "input", name = "Reverb Size",          min = 0.1,  max = 1.0,   default = 0.70 },
		{ ["type"] = "input", name = "Delay Mix",            min = 0.0,  max = 1.0,   default = 0.15 },
		{ ["type"] = "input", name = "Delay Mode",           min = 0,    max = 2,     default = 0,    enum = true,
		  scalepoints = { ["Ping-Pong"] = 0, ["Tape"] = 1, ["Dub"] = 2 } },
		{ ["type"] = "input", name = "Delay Division",       min = 0,    max = 2,     default = 1,    enum = true,
		  scalepoints = { ["1/8"] = 0, ["3/16"] = 1, ["1/4"] = 2 } },
		{ ["type"] = "input", name = "Delay Feedback",       min = 0.0,  max = 0.85,  default = 0.45 },
		{ ["type"] = "input", name = "Slow Phaser",          min = 0.0,  max = 1.0,   default = 0.10 },
		{ ["type"] = "input", name = "Width Breathe",        min = 0.0,  max = 1.0,   default = 0.15 },
		{ ["type"] = "input", name = "Trance Pump",          min = 0.0,  max = 1.0,   default = 0.00 },
		{ ["type"] = "input", name = "Warmth",               min = 0.0,  max = 1.0,   default = 0.00 },
		{ ["type"] = "input", name = "Washout",              min = 0.0,  max = 1.0,   default = 0.00 },
		{ ["type"] = "input", name = "Keep Lows (120 Hz)",   min = 0,    max = 1,     default = 1,    toggled = true },
		{ ["type"] = "input", name = "Wet/Dry Mix",          min = 0.0,  max = 1.0,   default = 1.00 },
		{ ["type"] = "input", name = "Tempo (BPM)",          min = 40.0, max = 240.0, default = 120.0 },
	}
end

local PI = math.pi
local TWO_PI = 2.0 * math.pi
local DENORM = 1e-30
local COMB_MAX = math.ceil(48000.0 * 0.08) + 8
local DLY_MAX = math.ceil(48000.0 * 1.6)

local srate = 48000.0
local smooth_a = 0.001

-- Smoothed parameter state
local s_trance, s_fpos, s_fres, s_fdrift = 0.5, 0.0, 0.25, 0.2
local s_rmix, s_rsize, s_dmix, s_dfb = 0.2, 0.7, 0.15, 0.45
local s_phmix, s_wmod, s_pdep, s_warm = 0.1, 0.15, 0.0, 0.0
local s_wash, s_mix = 0.0, 1.0

-- Filter, phaser, crossover, and damping state
local lo_l, lo_r = 0.0, 0.0
local svf_ic1_l, svf_ic2_l, svf_ic1_r, svf_ic2_r = 0.0, 0.0, 0.0, 0.0
local ph_z1_l, ph_z2_l, ph_z1_r, ph_z2_r = 0.0, 0.0, 0.0, 0.0
local rev_lp_l, rev_lp_r = 0.0, 0.0
local dly_lp_l, dly_lp_r = 0.0, 0.0

-- LFO and beat phases
local drift_phase, phaser_phase, width_phase, pump_phase = 0.0, 0.0, 0.0, 0.0

-- C-allocated ring buffers via ARDOUR.DSP.DspShm (keeps Lua's RT heap tiny)
local cmem = nil
local c0_l, c0_r, c1_l, c1_r, c2_l, c2_r, c3_l, c3_r = nil, nil, nil, nil, nil, nil, nil, nil
local c_idx = { 1, 1, 1, 1 }
local dly_l, dly_r = nil, nil
local dly_idx = 1

local function flush_denorm (v)
	if v > -DENORM and v < DENORM then
		return 0.0
	end
	return v
end

local function clamp (v, lo, hi)
	if v < lo then return lo end
	if v > hi then return hi end
	return v
end

local function soft_tanh (v)
	v = clamp(v, -6.0, 6.0)
	local e = math.exp(2.0 * v)
	return (e - 1.0) / (e + 1.0)
end

function dsp_init (rate)
	srate = rate > 0 and rate or 48000.0
	COMB_MAX = math.ceil(srate * 0.08) + 8
	DLY_MAX = math.ceil(srate * 1.6)
	smooth_a = 1.0 - math.exp(-1.0 / math.max(0.020 * srate, 1.0))

	lo_l, lo_r = 0.0, 0.0
	svf_ic1_l, svf_ic2_l, svf_ic1_r, svf_ic2_r = 0.0, 0.0, 0.0, 0.0
	ph_z1_l, ph_z2_l, ph_z1_r, ph_z2_r = 0.0, 0.0, 0.0, 0.0
	rev_lp_l, rev_lp_r = 0.0, 0.0
	dly_lp_l, dly_lp_r = 0.0, 0.0
	drift_phase, phaser_phase, width_phase, pump_phase = 0.0, 0.0, 0.0, 0.0

	cmem = ARDOUR.DSP.DspShm(8 * COMB_MAX + 2 * DLY_MAX)
	cmem:clear()
	c0_l = cmem:to_float(0 * COMB_MAX):array()
	c0_r = cmem:to_float(1 * COMB_MAX):array()
	c1_l = cmem:to_float(2 * COMB_MAX):array()
	c1_r = cmem:to_float(3 * COMB_MAX):array()
	c2_l = cmem:to_float(4 * COMB_MAX):array()
	c2_r = cmem:to_float(5 * COMB_MAX):array()
	c3_l = cmem:to_float(6 * COMB_MAX):array()
	c3_r = cmem:to_float(7 * COMB_MAX):array()
	dly_l = cmem:to_float(8 * COMB_MAX):array()
	dly_r = cmem:to_float(8 * COMB_MAX + DLY_MAX):array()
	c_idx[1], c_idx[2], c_idx[3], c_idx[4] = 1, 1, 1, 1
	dly_idx = 1
end

function dsp_run (ins, outs, n_samples)
	local ctrl = CtrlPorts:array()
	local p_trance = ctrl[1]  or 0.5
	local p_fpos   = ctrl[2]  or 0.0
	local p_fres   = ctrl[3]  or 0.25
	local p_fdrift = ctrl[4]  or 0.2
	local p_dbars  = math.max(2, ctrl[5] or 16)
	local p_rmix   = ctrl[6]  or 0.2
	local p_rsize  = ctrl[7]  or 0.7
	local p_dmix   = ctrl[8]  or 0.15
	local p_dmode  = math.floor((ctrl[9] or 0) + 0.5)
	local p_ddiv   = math.floor((ctrl[10] or 1) + 0.5)
	local p_dfb    = ctrl[11] or 0.45
	local p_phmix  = ctrl[12] or 0.1
	local p_wmod   = ctrl[13] or 0.15
	local p_pdep   = ctrl[14] or 0.0
	local p_warm   = ctrl[15] or 0.0
	local p_wash   = ctrl[16] or 0.0
	local p_klows  = (ctrl[17] or 1) >= 0.5
	local p_mix    = ctrl[18] or 1.0
	local bpm      = clamp(ctrl[19] or 120.0, 40.0, 240.0)

	-- Sync tempo and 1/4-note pump phase to Ardour's transport when rolling
	if type(time) == "table" and time.beat ~= nil and time.beat_end ~= nil and n_samples > 0 then
		local dbeat = time.beat_end - time.beat
		if dbeat > 0.0 then
			local host_bpm = (dbeat / n_samples) * srate * 60.0
			if host_bpm >= 40.0 and host_bpm <= 240.0 then
				bpm = host_bpm
			end
			pump_phase = time.beat - math.floor(time.beat)
		end
	end

	local bar_s = (60.0 / bpm) * 4.0
	local beat_s = 60.0 / bpm
	local drift_inc  = TWO_PI / math.max(p_dbars * bar_s * srate, srate)
	local phaser_inc = TWO_PI / math.max(p_dbars * bar_s * 0.5 * srate, 0.5 * srate)
	local width_inc  = drift_inc
	local pump_inc   = 1.0 / math.max(beat_s * srate, 1.0)

	local lo_a     = 1.0 - math.exp(-TWO_PI * 120.0 / srate)
	local rev_lp_a = 1.0 - math.exp(-TWO_PI * 4500.0 / srate)
	local dly_hz   = (p_dmode == 2) and 2600.0 or ((p_dmode == 1) and 3400.0 or 5500.0)
	local dly_lp_a = 1.0 - math.exp(-TWO_PI * dly_hz / srate)

	local step_samps = srate * (60.0 / bpm) / 4.0
	local div_steps  = (p_ddiv == 0) and 2.0 or ((p_ddiv == 1) and 3.0 or 4.0)
	local dly_len    = clamp(math.floor(div_steps * step_samps + 0.5), 32, DLY_MAX - 1)

	local in_l  = ins[1]:array()
	local in_r  = ins[2]:array()
	local out_l = outs[1]:array()
	local out_r = outs[2]:array()

	local sin, tan, abs, floor = math.sin, math.tan, math.abs, math.floor
	local i0, i1, i2, i3 = c_idx[1], c_idx[2], c_idx[3], c_idx[4]

	for s = 1, n_samples do
		-- Parameter smoothing
		s_trance = s_trance + smooth_a * (p_trance - s_trance)
		s_fpos   = s_fpos   + smooth_a * (p_fpos   - s_fpos)
		s_fres   = s_fres   + smooth_a * (p_fres   - s_fres)
		s_fdrift = s_fdrift + smooth_a * (p_fdrift - s_fdrift)
		s_rmix   = s_rmix   + smooth_a * (p_rmix   - s_rmix)
		s_rsize  = s_rsize  + smooth_a * (p_rsize  - s_rsize)
		s_dmix   = s_dmix   + smooth_a * (p_dmix   - s_dmix)
		s_dfb    = s_dfb    + smooth_a * (p_dfb    - s_dfb)
		s_phmix  = s_phmix  + smooth_a * (p_phmix  - s_phmix)
		s_wmod   = s_wmod   + smooth_a * (p_wmod   - s_wmod)
		s_pdep   = s_pdep   + smooth_a * (p_pdep   - s_pdep)
		s_warm   = s_warm   + smooth_a * (p_warm   - s_warm)
		s_wash   = s_wash   + smooth_a * (p_wash   - s_wash)
		s_mix    = s_mix    + smooth_a * (p_mix    - s_mix)

		local dry_l = in_l[s]
		local dry_r = in_r[s]
		local hi_l, hi_r

		if p_klows then
			lo_l = lo_l + lo_a * (dry_l - lo_l)
			lo_r = lo_r + lo_a * (dry_r - lo_r)
			hi_l = dry_l - lo_l
			hi_r = dry_r - lo_r
		else
			lo_l, lo_r = 0.0, 0.0
			hi_l, hi_r = dry_l, dry_r
		end

		-- Bipolar TPT SVF DJ filter with slow drift + washout HP lift
		local drift_lfo = sin(drift_phase)
		drift_phase = drift_phase + drift_inc
		if drift_phase >= TWO_PI then drift_phase = drift_phase - TWO_PI end

		local eff_fpos = clamp((s_fpos + 0.25 * s_fdrift * s_trance * drift_lfo) * s_trance + 0.65 * s_wash, -1.0, 1.0)
		local abs_fpos = abs(eff_fpos)
		local proc_l, proc_r

		if abs_fpos > 0.0001 then
			local svf_Q = 0.707 + 2.2 * clamp(s_fres, 0.0, 0.85)
			local svf_k = 1.0 / svf_Q
			local svf_fc
			if eff_fpos < 0.0 then
				svf_fc = 18000.0 * ((180.0 / 18000.0) ^ (-eff_fpos))
			else
				svf_fc = 25.0 * ((3500.0 / 25.0) ^ eff_fpos)
			end
			if svf_fc > 0.45 * srate then svf_fc = 0.45 * srate end
			local svf_g = tan(PI * svf_fc / srate)
			local svf_a1 = 1.0 / (1.0 + svf_g * (svf_g + svf_k))

			local v3_l = hi_l - svf_ic2_l
			local v1_l = svf_a1 * svf_ic1_l + svf_g * svf_a1 * v3_l
			local v2_l = svf_ic2_l + svf_g * svf_a1 * svf_ic1_l + svf_g * svf_g * svf_a1 * v3_l
			svf_ic1_l = flush_denorm(2.0 * v1_l - svf_ic1_l)
			svf_ic2_l = flush_denorm(2.0 * v2_l - svf_ic2_l)
			local filt_l = (eff_fpos > 0.0) and (hi_l - svf_k * v1_l - v2_l) or v2_l

			local v3_r = hi_r - svf_ic2_r
			local v1_r = svf_a1 * svf_ic1_r + svf_g * svf_a1 * v3_r
			local v2_r = svf_ic2_r + svf_g * svf_a1 * svf_ic1_r + svf_g * svf_g * svf_a1 * v3_r
			svf_ic1_r = flush_denorm(2.0 * v1_r - svf_ic1_r)
			svf_ic2_r = flush_denorm(2.0 * v2_r - svf_ic2_r)
			local filt_r = (eff_fpos > 0.0) and (hi_r - svf_k * v1_r - v2_r) or v2_r

			local f_wet = abs_fpos / 0.05
			if f_wet > 1.0 then f_wet = 1.0 end
			proc_l = hi_l * (1.0 - f_wet) + filt_l * f_wet
			proc_r = hi_r * (1.0 - f_wet) + filt_r * f_wet
		else
			proc_l, proc_r = hi_l, hi_r
		end

		-- Slow 2-stage allpass phaser
		local eff_phmix = clamp(s_phmix * s_trance, 0.0, 1.0)
		local ph_lfo = 0.5 + 0.5 * sin(phaser_phase)
		phaser_phase = phaser_phase + phaser_inc
		if phaser_phase >= TWO_PI then phaser_phase = phaser_phase - TWO_PI end

		if eff_phmix > 0.0001 then
			local ph_fc = 300.0 * (8.0 ^ ph_lfo)
			if ph_fc > 0.45 * srate then ph_fc = 0.45 * srate end
			local ph_t = tan(PI * ph_fc / srate)
			local ph_a = (ph_t - 1.0) / (ph_t + 1.0)

			local y1_l = ph_a * proc_l + ph_z1_l
			ph_z1_l = flush_denorm(proc_l - ph_a * y1_l)
			local y2_l = ph_a * y1_l + ph_z2_l
			ph_z2_l = flush_denorm(y1_l - ph_a * y2_l)

			local y1_r = ph_a * proc_r + ph_z1_r
			ph_z1_r = flush_denorm(proc_r - ph_a * y1_r)
			local y2_r = ph_a * y1_r + ph_z2_r
			ph_z2_r = flush_denorm(y1_r - ph_a * y2_r)

			proc_l = proc_l * (1.0 - eff_phmix) + 0.5 * (proc_l + y2_l) * eff_phmix
			proc_r = proc_r * (1.0 - eff_phmix) + 0.5 * (proc_r + y2_r) * eff_phmix
		end

		-- Stereo M/S width breathing
		local eff_wmod = s_wmod * s_trance
		local w_lfo = 0.5 + 0.5 * sin(width_phase)
		width_phase = width_phase + width_inc
		if width_phase >= TWO_PI then width_phase = width_phase - TWO_PI end

		if eff_wmod > 0.0001 then
			local side_gain = 1.0 + 0.65 * eff_wmod * w_lfo
			local mid = 0.5 * (proc_l + proc_r)
			local side = 0.5 * (proc_l - proc_r) * side_gain
			proc_l = mid + side
			proc_r = mid - side
		end

		-- Parallel 4-comb diffuse Space Reverb Wash
		local eff_rmix = clamp(s_rmix * s_trance + 0.75 * s_wash, 0.0, 1.0)
		local eff_rsize = clamp(s_rsize + 0.25 * s_wash, 0.1, 1.0)
		local r_scale = 0.7 + 0.6 * eff_rsize
		local r_fb = 0.62 + 0.24 * eff_rsize

		local d0 = clamp(floor(0.0313 * srate * r_scale + 0.5), 32, COMB_MAX)
		local d1 = clamp(floor(0.0397 * srate * r_scale + 0.5), 32, COMB_MAX)
		local d2 = clamp(floor(0.0479 * srate * r_scale + 0.5), 32, COMB_MAX)
		local d3 = clamp(floor(0.0581 * srate * r_scale + 0.5), 32, COMB_MAX)

		if i0 > d0 then i0 = 1 end
		if i1 > d1 then i1 = 1 end
		if i2 > d2 then i2 = 1 end
		if i3 > d3 then i3 = 1 end

		local o0_l, o0_r = c0_l[i0], c0_r[i0]
		c0_l[i0] = flush_denorm(proc_l + r_fb * o0_l)
		c0_r[i0] = flush_denorm(proc_r + r_fb * o0_r)
		i0 = i0 + 1; if i0 > d0 then i0 = 1 end

		local o1_l, o1_r = c1_l[i1], c1_r[i1]
		c1_l[i1] = flush_denorm(proc_l + r_fb * o1_l)
		c1_r[i1] = flush_denorm(proc_r + r_fb * o1_r)
		i1 = i1 + 1; if i1 > d1 then i1 = 1 end

		local o2_l, o2_r = c2_l[i2], c2_r[i2]
		c2_l[i2] = flush_denorm(proc_l + r_fb * o2_l)
		c2_r[i2] = flush_denorm(proc_r + r_fb * o2_r)
		i2 = i2 + 1; if i2 > d2 then i2 = 1 end

		local o3_l, o3_r = c3_l[i3], c3_r[i3]
		c3_l[i3] = flush_denorm(proc_l + r_fb * o3_l)
		c3_r[i3] = flush_denorm(proc_r + r_fb * o3_r)
		i3 = i3 + 1; if i3 > d3 then i3 = 1 end

		local rev_raw_l = 0.25 * (o0_l + o1_r + o2_l + o3_r)
		local rev_raw_r = 0.25 * (o0_r + o1_l + o2_r + o3_l)
		rev_lp_l = flush_denorm(rev_lp_l + rev_lp_a * (rev_raw_l - rev_lp_l))
		rev_lp_r = flush_denorm(rev_lp_r + rev_lp_a * (rev_raw_r - rev_lp_r))

		-- Parallel Tempo-Synced Delay (Ping-Pong, Tape, Dub)
		local eff_dmix = clamp(s_dmix * s_trance + 0.55 * s_wash, 0.0, 1.0)
		local eff_dfb  = clamp(s_dfb + 0.25 * s_wash, 0.0, 0.85)
		if dly_idx > dly_len then dly_idx = 1 end

		local rd_l = dly_l[dly_idx]
		local rd_r = dly_r[dly_idx]
		local dly_out_l, dly_out_r

		if p_dmode == 0 then
			local mono_in = 0.5 * (proc_l + proc_r)
			dly_l[dly_idx] = flush_denorm(mono_in + eff_dfb * rd_r)
			dly_r[dly_idx] = flush_denorm(eff_dfb * rd_l)
			dly_out_l, dly_out_r = rd_l, rd_r
		else
			dly_l[dly_idx] = flush_denorm(proc_l + eff_dfb * rd_l)
			dly_r[dly_idx] = flush_denorm(proc_r + eff_dfb * rd_r)
			dly_out_l = soft_tanh(rd_l * 1.15) / 1.15
			dly_out_r = soft_tanh(rd_r * 1.15) / 1.15
		end
		dly_idx = dly_idx + 1
		if dly_idx > dly_len then dly_idx = 1 end

		dly_lp_l = flush_denorm(dly_lp_l + dly_lp_a * (dly_out_l - dly_lp_l))
		dly_lp_r = flush_denorm(dly_lp_r + dly_lp_a * (dly_out_r - dly_lp_r))

		-- 1/4-Note Trance Pump envelope
		local eff_pdep = clamp(s_pdep * s_trance, 0.0, 1.0)
		local pump_env = (eff_pdep > 0.0001) and ((1.0 - eff_pdep) + eff_pdep * (pump_phase ^ 0.65)) or 1.0
		pump_phase = pump_phase + pump_inc
		if pump_phase >= 1.0 then pump_phase = pump_phase - 1.0 end

		local send_l = (rev_lp_l * eff_rmix + dly_lp_l * eff_dmix) * pump_env
		local send_r = (rev_lp_r * eff_rmix + dly_lp_r * eff_dmix) * pump_env

		-- Washout dry fade-out past 0.5
		local dry_gain = (s_wash <= 0.5) and 1.0 or math.max(0.0, 1.0 - (s_wash - 0.5) * 2.0)
		proc_l = proc_l * dry_gain + send_l
		proc_r = proc_r * dry_gain + send_r
		local lo_l_out = lo_l * dry_gain
		local lo_r_out = lo_r * dry_gain

		-- Warmth (unity-gain normalized tanh saturation)
		local eff_warm = s_warm * s_trance
		if eff_warm > 0.0001 then
			local drive = 1.0 + 1.5 * eff_warm
			proc_l = soft_tanh(proc_l * drive) / drive
			proc_r = soft_tanh(proc_r * drive) / drive
		end

		local wet_l = lo_l_out + proc_l
		local wet_r = lo_r_out + proc_r

		out_l[s] = flush_denorm(dry_l * (1.0 - s_mix) + wet_l * s_mix)
		out_r[s] = flush_denorm(dry_r * (1.0 - s_mix) + wet_r * s_mix)
	end

	c_idx[1], c_idx[2], c_idx[3], c_idx[4] = i0, i1, i2, i3
end
