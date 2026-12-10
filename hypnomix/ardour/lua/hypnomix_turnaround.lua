ardour {
	["type"]    = "dsp",
	["name"]    = "HypnoMix Turnaround",
	["category"] = "Effect",
	["license"] = "MIT",
	["author"]  = "HypnoMix",
	["description"] = [[Real-time phrase-end turnaround, drum-fill, and delay-throw engine for HypnoMix Studio
matching hypnomix_turnaround.jsfx and hypnomix/session/turnaround_fx.py. Captures the track's own audio
into a preallocated C ring buffer (DspShm) and plays deterministic predictable drum fills, seeded random
glitches, or short-lived delay/echo throw randomizations across all 18 turnaround effects: repeat, roll,
reverse, tape stop, half-time, drop, filter sweep, gate, crush, echo, rearrange, tape echo, ping-pong,
dub, spiral, backspin, scratch, and jet. Low frequencies under 150 Hz stay steady when Keep Lows is enabled.]]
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
		{ ["type"] = "input", name = "Preset",              min = 0,    max = 16,     default = 0,     enum = true,
		  scalepoints = {
			["Custom"] = 0,
			["Subtle Groove"] = 1,
			["Club Build"] = 2,
			["Dub Throw"] = 3,
			["Glitch Hop"] = 4,
			["Trance Lift"] = 5,
			["Vinyl DJ"] = 6,
			["Wild Break"] = 7,
			["Classic Snare Roll"] = 8,
			["Reverse Suck-Back"] = 9,
			["Tape Stop & Drop"] = 10,
			["Echo Throw Randomizer"] = 11,
			["Ping-Pong Scatter"] = 12,
			["Tape Echo Throws"] = 13,
			["Spiral Echo Riser"] = 14,
			["Gate & Jet Turn"] = 15,
			["Four-Bar Pocket Fill"] = 16,
		  } },
		{ ["type"] = "input", name = "Tempo (BPM)",         min = 20.0, max = 999.0,  default = 120.0, unit = "BPM" },
		{ ["type"] = "input", name = "Weight: Tape Echo",   min = 0,    max = 10,     default = 0,     integer = true },
		{ ["type"] = "input", name = "Weight: Ping-Pong",   min = 0,    max = 10,     default = 0,     integer = true },
		{ ["type"] = "input", name = "Weight: Dub",         min = 0,    max = 10,     default = 0,     integer = true },
		{ ["type"] = "input", name = "Weight: Spiral",      min = 0,    max = 10,     default = 0,     integer = true },
		{ ["type"] = "input", name = "Weight: Backspin",    min = 0,    max = 10,     default = 0,     integer = true },
		{ ["type"] = "input", name = "Weight: Scratch",     min = 0,    max = 10,     default = 0,     integer = true },
		{ ["type"] = "input", name = "Weight: Jet",         min = 0,    max = 10,     default = 0,     integer = true },
		{ ["type"] = "input", name = "Mode",                min = 0,    max = 2,      default = 0,     enum = true,
		  scalepoints = {
			["Predictable"] = 0,
			["Random"] = 1,
			["Echo Throws"] = 2,
		  } },
	}
end

function presets ()
	return {
		{
			name = "Subtle Groove",
			params = {
				["Mode"] = 0, ["Phrase"] = 8, ["Where"] = 4, ["Grow (2x / 4x)"] = 1, ["Chance"] = 1.0,
				["Level"] = 1, ["Evolve"] = 0, ["Wet Mix"] = 0.80, ["Preset"] = 0,
				["Weight: Repeat"] = 3, ["Weight: Roll"] = 0, ["Weight: Reverse"] = 0,
				["Weight: Tape Stop"] = 0, ["Weight: Half-Time"] = 0, ["Weight: Drop"] = 1,
				["Weight: Filter Sweep"] = 3, ["Weight: Gate"] = 0, ["Weight: Crush"] = 0,
				["Weight: Echo"] = 2, ["Weight: Rearrange"] = 2,
				["Weight: Tape Echo"] = 0, ["Weight: Ping-Pong"] = 0, ["Weight: Dub"] = 0,
				["Weight: Spiral"] = 0, ["Weight: Backspin"] = 0, ["Weight: Scratch"] = 0, ["Weight: Jet"] = 0,
			},
		},
		{
			name = "Club Build",
			params = {
				["Mode"] = 0, ["Phrase"] = 4, ["Where"] = 8, ["Grow (2x / 4x)"] = 1, ["Chance"] = 1.0,
				["Level"] = 3, ["Evolve"] = 0, ["Wet Mix"] = 1.0, ["Preset"] = 0,
				["Weight: Repeat"] = 2, ["Weight: Roll"] = 5, ["Weight: Reverse"] = 0,
				["Weight: Tape Stop"] = 0, ["Weight: Half-Time"] = 0, ["Weight: Drop"] = 3,
				["Weight: Filter Sweep"] = 4, ["Weight: Gate"] = 0, ["Weight: Crush"] = 0,
				["Weight: Echo"] = 3, ["Weight: Rearrange"] = 0,
				["Weight: Tape Echo"] = 0, ["Weight: Ping-Pong"] = 0, ["Weight: Dub"] = 0,
				["Weight: Spiral"] = 0, ["Weight: Backspin"] = 0, ["Weight: Scratch"] = 0, ["Weight: Jet"] = 0,
			},
		},
		{
			name = "Dub Throw",
			params = {
				["Mode"] = 2, ["Phrase"] = 8, ["Where"] = 8, ["Grow (2x / 4x)"] = 0, ["Chance"] = 1.0,
				["Level"] = 1, ["Evolve"] = 1, ["Wet Mix"] = 0.90, ["Preset"] = 0,
				["Weight: Repeat"] = 0, ["Weight: Roll"] = 0, ["Weight: Reverse"] = 0,
				["Weight: Tape Stop"] = 0, ["Weight: Half-Time"] = 0, ["Weight: Drop"] = 1,
				["Weight: Filter Sweep"] = 2, ["Weight: Gate"] = 0, ["Weight: Crush"] = 0,
				["Weight: Echo"] = 3, ["Weight: Rearrange"] = 0,
				["Weight: Tape Echo"] = 3, ["Weight: Ping-Pong"] = 2, ["Weight: Dub"] = 6,
				["Weight: Spiral"] = 0, ["Weight: Backspin"] = 0, ["Weight: Scratch"] = 0, ["Weight: Jet"] = 0,
			},
		},
		{
			name = "Glitch Hop",
			params = {
				["Mode"] = 1, ["Phrase"] = 4, ["Where"] = 8, ["Grow (2x / 4x)"] = 1, ["Chance"] = 0.90,
				["Level"] = 2, ["Evolve"] = 1, ["Wet Mix"] = 1.0, ["Preset"] = 0,
				["Weight: Repeat"] = 3, ["Weight: Roll"] = 0, ["Weight: Reverse"] = 3,
				["Weight: Tape Stop"] = 0, ["Weight: Half-Time"] = 0, ["Weight: Drop"] = 0,
				["Weight: Filter Sweep"] = 0, ["Weight: Gate"] = 3, ["Weight: Crush"] = 2,
				["Weight: Echo"] = 0, ["Weight: Rearrange"] = 4,
				["Weight: Tape Echo"] = 0, ["Weight: Ping-Pong"] = 0, ["Weight: Dub"] = 0,
				["Weight: Spiral"] = 0, ["Weight: Backspin"] = 0, ["Weight: Scratch"] = 2, ["Weight: Jet"] = 0,
			},
		},
		{
			name = "Trance Lift",
			params = {
				["Mode"] = 0, ["Phrase"] = 8, ["Where"] = 16, ["Grow (2x / 4x)"] = 1, ["Chance"] = 1.0,
				["Level"] = 3, ["Evolve"] = 0, ["Wet Mix"] = 0.95, ["Preset"] = 0,
				["Weight: Repeat"] = 0, ["Weight: Roll"] = 3, ["Weight: Reverse"] = 0,
				["Weight: Tape Stop"] = 0, ["Weight: Half-Time"] = 0, ["Weight: Drop"] = 0,
				["Weight: Filter Sweep"] = 5, ["Weight: Gate"] = 4, ["Weight: Crush"] = 0,
				["Weight: Echo"] = 2, ["Weight: Rearrange"] = 0,
				["Weight: Tape Echo"] = 0, ["Weight: Ping-Pong"] = 4, ["Weight: Dub"] = 0,
				["Weight: Spiral"] = 0, ["Weight: Backspin"] = 0, ["Weight: Scratch"] = 0, ["Weight: Jet"] = 0,
			},
		},
		{
			name = "Vinyl DJ",
			params = {
				["Mode"] = 0, ["Phrase"] = 4, ["Where"] = 8, ["Grow (2x / 4x)"] = 1, ["Chance"] = 1.0,
				["Level"] = 3, ["Evolve"] = 0, ["Wet Mix"] = 1.0, ["Preset"] = 0,
				["Weight: Repeat"] = 0, ["Weight: Roll"] = 0, ["Weight: Reverse"] = 0,
				["Weight: Tape Stop"] = 5, ["Weight: Half-Time"] = 3, ["Weight: Drop"] = 0,
				["Weight: Filter Sweep"] = 2, ["Weight: Gate"] = 0, ["Weight: Crush"] = 0,
				["Weight: Echo"] = 0, ["Weight: Rearrange"] = 0,
				["Weight: Tape Echo"] = 0, ["Weight: Ping-Pong"] = 0, ["Weight: Dub"] = 0,
				["Weight: Spiral"] = 0, ["Weight: Backspin"] = 4, ["Weight: Scratch"] = 4, ["Weight: Jet"] = 2,
			},
		},
		{
			name = "Wild Break",
			params = {
				["Mode"] = 1, ["Phrase"] = 4, ["Where"] = 16, ["Grow (2x / 4x)"] = 1, ["Chance"] = 1.0,
				["Level"] = 3, ["Evolve"] = 1, ["Wet Mix"] = 1.0, ["Preset"] = 0,
				["Weight: Repeat"] = 3, ["Weight: Roll"] = 4, ["Weight: Reverse"] = 2,
				["Weight: Tape Stop"] = 2, ["Weight: Half-Time"] = 2, ["Weight: Drop"] = 3,
				["Weight: Filter Sweep"] = 2, ["Weight: Gate"] = 2, ["Weight: Crush"] = 2,
				["Weight: Echo"] = 2, ["Weight: Rearrange"] = 4,
				["Weight: Tape Echo"] = 0, ["Weight: Ping-Pong"] = 0, ["Weight: Dub"] = 0,
				["Weight: Spiral"] = 2, ["Weight: Backspin"] = 2, ["Weight: Scratch"] = 0, ["Weight: Jet"] = 0,
			},
		},
		{
			name = "Classic Snare Roll",
			params = {
				["Mode"] = 0, ["Phrase"] = 4, ["Where"] = 8, ["Grow (2x / 4x)"] = 1, ["Chance"] = 1.0,
				["Level"] = 3, ["Evolve"] = 0, ["Wet Mix"] = 1.0, ["Preset"] = 0,
				["Weight: Repeat"] = 3, ["Weight: Roll"] = 6, ["Weight: Reverse"] = 0,
				["Weight: Tape Stop"] = 0, ["Weight: Half-Time"] = 0, ["Weight: Drop"] = 4,
				["Weight: Filter Sweep"] = 0, ["Weight: Gate"] = 0, ["Weight: Crush"] = 0,
				["Weight: Echo"] = 2, ["Weight: Rearrange"] = 0,
				["Weight: Tape Echo"] = 0, ["Weight: Ping-Pong"] = 0, ["Weight: Dub"] = 0,
				["Weight: Spiral"] = 0, ["Weight: Backspin"] = 0, ["Weight: Scratch"] = 0, ["Weight: Jet"] = 0,
			},
		},
		{
			name = "Reverse Suck-Back",
			params = {
				["Mode"] = 0, ["Phrase"] = 4, ["Where"] = 8, ["Grow (2x / 4x)"] = 0, ["Chance"] = 1.0,
				["Level"] = 2, ["Evolve"] = 0, ["Wet Mix"] = 1.0, ["Preset"] = 0,
				["Weight: Repeat"] = 0, ["Weight: Roll"] = 0, ["Weight: Reverse"] = 6,
				["Weight: Tape Stop"] = 0, ["Weight: Half-Time"] = 0, ["Weight: Drop"] = 0,
				["Weight: Filter Sweep"] = 3, ["Weight: Gate"] = 0, ["Weight: Crush"] = 0,
				["Weight: Echo"] = 0, ["Weight: Rearrange"] = 0,
				["Weight: Tape Echo"] = 2, ["Weight: Ping-Pong"] = 0, ["Weight: Dub"] = 0,
				["Weight: Spiral"] = 0, ["Weight: Backspin"] = 0, ["Weight: Scratch"] = 0, ["Weight: Jet"] = 0,
			},
		},
		{
			name = "Tape Stop & Drop",
			params = {
				["Mode"] = 0, ["Phrase"] = 4, ["Where"] = 8, ["Grow (2x / 4x)"] = 0, ["Chance"] = 1.0,
				["Level"] = 3, ["Evolve"] = 0, ["Wet Mix"] = 1.0, ["Preset"] = 0,
				["Weight: Repeat"] = 0, ["Weight: Roll"] = 0, ["Weight: Reverse"] = 0,
				["Weight: Tape Stop"] = 6, ["Weight: Half-Time"] = 3, ["Weight: Drop"] = 5,
				["Weight: Filter Sweep"] = 0, ["Weight: Gate"] = 0, ["Weight: Crush"] = 0,
				["Weight: Echo"] = 0, ["Weight: Rearrange"] = 0,
				["Weight: Tape Echo"] = 0, ["Weight: Ping-Pong"] = 0, ["Weight: Dub"] = 0,
				["Weight: Spiral"] = 0, ["Weight: Backspin"] = 0, ["Weight: Scratch"] = 0, ["Weight: Jet"] = 0,
			},
		},
		{
			name = "Echo Throw Randomizer",
			params = {
				["Mode"] = 2, ["Phrase"] = 4, ["Where"] = 4, ["Grow (2x / 4x)"] = 0, ["Chance"] = 1.0,
				["Level"] = 2, ["Evolve"] = 1, ["Wet Mix"] = 0.95, ["Preset"] = 0,
				["Weight: Repeat"] = 0, ["Weight: Roll"] = 0, ["Weight: Reverse"] = 0,
				["Weight: Tape Stop"] = 0, ["Weight: Half-Time"] = 0, ["Weight: Drop"] = 0,
				["Weight: Filter Sweep"] = 0, ["Weight: Gate"] = 0, ["Weight: Crush"] = 0,
				["Weight: Echo"] = 3, ["Weight: Rearrange"] = 0,
				["Weight: Tape Echo"] = 4, ["Weight: Ping-Pong"] = 4, ["Weight: Dub"] = 4,
				["Weight: Spiral"] = 3, ["Weight: Backspin"] = 0, ["Weight: Scratch"] = 0, ["Weight: Jet"] = 0,
			},
		},
		{
			name = "Ping-Pong Scatter",
			params = {
				["Mode"] = 2, ["Phrase"] = 4, ["Where"] = 4, ["Grow (2x / 4x)"] = 0, ["Chance"] = 1.0,
				["Level"] = 2, ["Evolve"] = 1, ["Wet Mix"] = 0.90, ["Preset"] = 0,
				["Weight: Repeat"] = 0, ["Weight: Roll"] = 0, ["Weight: Reverse"] = 0,
				["Weight: Tape Stop"] = 0, ["Weight: Half-Time"] = 0, ["Weight: Drop"] = 0,
				["Weight: Filter Sweep"] = 0, ["Weight: Gate"] = 0, ["Weight: Crush"] = 0,
				["Weight: Echo"] = 3, ["Weight: Rearrange"] = 0,
				["Weight: Tape Echo"] = 0, ["Weight: Ping-Pong"] = 7, ["Weight: Dub"] = 0,
				["Weight: Spiral"] = 0, ["Weight: Backspin"] = 0, ["Weight: Scratch"] = 0, ["Weight: Jet"] = 0,
			},
		},
		{
			name = "Tape Echo Throws",
			params = {
				["Mode"] = 2, ["Phrase"] = 4, ["Where"] = 8, ["Grow (2x / 4x)"] = 0, ["Chance"] = 1.0,
				["Level"] = 1, ["Evolve"] = 1, ["Wet Mix"] = 0.90, ["Preset"] = 0,
				["Weight: Repeat"] = 0, ["Weight: Roll"] = 0, ["Weight: Reverse"] = 0,
				["Weight: Tape Stop"] = 0, ["Weight: Half-Time"] = 0, ["Weight: Drop"] = 0,
				["Weight: Filter Sweep"] = 0, ["Weight: Gate"] = 0, ["Weight: Crush"] = 0,
				["Weight: Echo"] = 2, ["Weight: Rearrange"] = 0,
				["Weight: Tape Echo"] = 7, ["Weight: Ping-Pong"] = 0, ["Weight: Dub"] = 3,
				["Weight: Spiral"] = 0, ["Weight: Backspin"] = 0, ["Weight: Scratch"] = 0, ["Weight: Jet"] = 0,
			},
		},
		{
			name = "Spiral Echo Riser",
			params = {
				["Mode"] = 2, ["Phrase"] = 4, ["Where"] = 8, ["Grow (2x / 4x)"] = 1, ["Chance"] = 1.0,
				["Level"] = 2, ["Evolve"] = 1, ["Wet Mix"] = 0.95, ["Preset"] = 0,
				["Weight: Repeat"] = 0, ["Weight: Roll"] = 0, ["Weight: Reverse"] = 0,
				["Weight: Tape Stop"] = 0, ["Weight: Half-Time"] = 0, ["Weight: Drop"] = 0,
				["Weight: Filter Sweep"] = 0, ["Weight: Gate"] = 0, ["Weight: Crush"] = 0,
				["Weight: Echo"] = 0, ["Weight: Rearrange"] = 0,
				["Weight: Tape Echo"] = 0, ["Weight: Ping-Pong"] = 2, ["Weight: Dub"] = 3,
				["Weight: Spiral"] = 7, ["Weight: Backspin"] = 0, ["Weight: Scratch"] = 0, ["Weight: Jet"] = 0,
			},
		},
		{
			name = "Gate & Jet Turn",
			params = {
				["Mode"] = 0, ["Phrase"] = 4, ["Where"] = 8, ["Grow (2x / 4x)"] = 1, ["Chance"] = 1.0,
				["Level"] = 2, ["Evolve"] = 0, ["Wet Mix"] = 1.0, ["Preset"] = 0,
				["Weight: Repeat"] = 0, ["Weight: Roll"] = 0, ["Weight: Reverse"] = 0,
				["Weight: Tape Stop"] = 0, ["Weight: Half-Time"] = 0, ["Weight: Drop"] = 0,
				["Weight: Filter Sweep"] = 3, ["Weight: Gate"] = 5, ["Weight: Crush"] = 0,
				["Weight: Echo"] = 2, ["Weight: Rearrange"] = 0,
				["Weight: Tape Echo"] = 0, ["Weight: Ping-Pong"] = 0, ["Weight: Dub"] = 0,
				["Weight: Spiral"] = 0, ["Weight: Backspin"] = 0, ["Weight: Scratch"] = 0, ["Weight: Jet"] = 5,
			},
		},
		{
			name = "Four-Bar Pocket Fill",
			params = {
				["Mode"] = 0, ["Phrase"] = 4, ["Where"] = 8, ["Grow (2x / 4x)"] = 0, ["Chance"] = 1.0,
				["Level"] = 2, ["Evolve"] = 0, ["Wet Mix"] = 0.90, ["Preset"] = 0,
				["Weight: Repeat"] = 4, ["Weight: Roll"] = 3, ["Weight: Reverse"] = 0,
				["Weight: Tape Stop"] = 0, ["Weight: Half-Time"] = 0, ["Weight: Drop"] = 2,
				["Weight: Filter Sweep"] = 0, ["Weight: Gate"] = 0, ["Weight: Crush"] = 0,
				["Weight: Echo"] = 0, ["Weight: Rearrange"] = 5,
				["Weight: Tape Echo"] = 0, ["Weight: Ping-Pong"] = 0, ["Weight: Dub"] = 0,
				["Weight: Spiral"] = 0, ["Weight: Backspin"] = 0, ["Weight: Scratch"] = 0, ["Weight: Jet"] = 0,
			},
		},
	}
end

local PI = math.pi
local TWO_PI = 2.0 * math.pi
local DENORM = 1e-30
local NUM_FX = 18
local SVF_CTRL_STRIDE = 16

-- Capture ring sizing: at 40 BPM, 1 bar = 6.0 s; worst-case fill delay (reverse/rearrange) is 1.5 bars = 9.0 s.
-- Allocate 12.0 s stereo main ring (2 full bars at 40 BPM) and 3.0 s stereo echo ring (3/8 dub = 2.25 s at 40 BPM).
local BUF_SECONDS = 12.0
local EBUF_SECONDS = 3.0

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
local DEF_WTS = { 3, 2, 2, 1, 1, 2, 2, 1, 0, 1, 2, 0, 0, 0, 0, 0, 0, 0 }
local wts = { 3, 2, 2, 1, 1, 2, 2, 1, 0, 1, 2, 0, 0, 0, 0, 0, 0, 0 }
local d_wts = { 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0 }
local seg_sa  = { 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0 }
local seg_sl  = { 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0 }
local seg_fx  = { 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0 }
local seg_sp  = { 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0 }
local seg_par = { 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0 }
local chosen_fx = { 0, 0, 0 }
local chosen_ln = { 0, 0, 0 }
local nseg = 0

-- Canonical predictable insert timeline order (Stage A -> Stage B -> Stage C) and tie-break priorities
local INS_ORDER = { 11, 7, 5, 1, 8, 17, 9, 2, 18, 3, 16, 4, 6 }
local INS_COUNT = 13
local STAGE_PRI = {
	[2] = 0, [8] = 1, [17] = 2, [18] = 3, [9] = 4,
	[6] = 10, [3] = 11, [4] = 12, [16] = 13,
	[11] = 20, [7] = 21, [5] = 22, [1] = 23,
}
local DELAY_ORDER = { 14, 13, 12, 15, 10 }
local DELAY_COUNT = 5

-- Current block effective parameters (mutated by load_effective_params, zero table allocation)
local cur_phrase = 4
local cur_where = 8
local cur_grow = true
local cur_chance = 0.75
local cur_level = 2
local cur_seed = 1
local cur_evolve = 1
local cur_offset = 0
local cur_keeplows = true
local cur_wet = 1.0
local cur_fillnow = 0
local cur_mode = 0
local cur_bpm = 120.0

-- Transport and trigger state
local prev_sample_end = -1
local run_beat = 0.0
local fill_inited = false
local lastfill = 0
local mstart = -1.0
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

-- Multi-mode stereo delay/echo state
local ek_state = 10
local ekp_state = 0.0
local ekx_state = 1.0
local ewc_state = 0.0
local elp_l, elp_r = 0.0, 0.0
local ehl_l, ehl_r = 0.0, 0.0
local echo_lpa_cur = 0.4
local echo_hpa_cur = 0.0
local echo_fc_cnt = 0

local function flush_denorm (v)
	if v ~= v or v == math.huge or v == -math.huge or (v < DENORM and v > -DENORM) then return 0.0 end
	return v
end

local function clamp (v, lo, hi)
	if v ~= v or v < lo then return lo end
	if v > hi then return hi end
	return v
end

local function fmod (a, b)
	return a - math.floor(a / b) * b
end

local function fast_tanh (x)
	if x ~= x then return 0.0 end
	if x > 3.0 then return 1.0 end
	if x < -3.0 then return -1.0 end
	local x2 = x * x
	return x * (27.0 + x2) / (27.0 + 9.0 * x2)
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

local function set_weights_zero ()
	for i = 1, NUM_FX do wts[i] = 0 end
end

local function load_effective_params (ctrl)
	local floor, max = math.floor, math.max
	cur_phrase   = max(1, floor((ctrl[1] or 4) + 0.5))
	cur_where    = max(1, floor((ctrl[2] or 8) + 0.5))
	cur_grow     = (ctrl[3] or 1) >= 0.5
	cur_chance   = clamp(ctrl[4] or 0.75, 0.0, 1.0)
	cur_level    = clamp(floor((ctrl[5] or 2) + 0.5), 1, 3)
	cur_seed     = max(0, floor((ctrl[6] or 1) + 0.5))
	cur_evolve   = max(0, floor((ctrl[7] or 1) + 0.5))
	cur_offset   = max(0, floor((ctrl[8] or 0) + 0.5))
	cur_keeplows = (ctrl[9] or 1) >= 0.5
	cur_wet      = clamp(ctrl[10] or 1.0, 0.0, 1.0)
	cur_fillnow  = max(0, floor((ctrl[11] or 0) + 0.5))

	for i = 1, 11 do
		wts[i] = max(0, floor((ctrl[11 + i] or DEF_WTS[i]) + 0.5))
	end
	for i = 1, 7 do
		wts[11 + i] = max(0, floor((ctrl[24 + i] or DEF_WTS[11 + i]) + 0.5))
	end

	cur_bpm  = clamp(ctrl[24] or 120.0, 20.0, 999.0)
	cur_mode = clamp(floor((ctrl[32] or 0) + 0.5), 0, 2)

	local p_preset = floor((ctrl[23] or 0) + 0.5)
	if p_preset == 1 then
		-- Subtle Groove
		cur_mode = 0; cur_phrase = 8; cur_where = 4; cur_grow = true; cur_chance = 1.0; cur_level = 1; cur_evolve = 0; cur_wet = 0.80
		set_weights_zero(); wts[1] = 3; wts[6] = 1; wts[7] = 3; wts[10] = 2; wts[11] = 2
	elseif p_preset == 2 then
		-- Club Build
		cur_mode = 0; cur_phrase = 4; cur_where = 8; cur_grow = true; cur_chance = 1.0; cur_level = 3; cur_evolve = 0; cur_wet = 1.0
		set_weights_zero(); wts[1] = 2; wts[2] = 5; wts[6] = 3; wts[7] = 4; wts[10] = 3
	elseif p_preset == 3 then
		-- Dub Throw
		cur_mode = 2; cur_phrase = 8; cur_where = 8; cur_grow = false; cur_chance = 1.0; cur_level = 1; cur_evolve = 1; cur_wet = 0.90
		set_weights_zero(); wts[6] = 1; wts[7] = 2; wts[10] = 3; wts[12] = 3; wts[13] = 2; wts[14] = 6
	elseif p_preset == 4 then
		-- Glitch Hop
		cur_mode = 1; cur_phrase = 4; cur_where = 8; cur_grow = true; cur_chance = 0.90; cur_level = 2; cur_evolve = 1; cur_wet = 1.0
		set_weights_zero(); wts[1] = 3; wts[3] = 3; wts[8] = 3; wts[9] = 2; wts[11] = 4; wts[17] = 2
	elseif p_preset == 5 then
		-- Trance Lift
		cur_mode = 0; cur_phrase = 8; cur_where = 16; cur_grow = true; cur_chance = 1.0; cur_level = 3; cur_evolve = 0; cur_wet = 0.95
		set_weights_zero(); wts[2] = 3; wts[7] = 5; wts[8] = 4; wts[10] = 2; wts[13] = 4
	elseif p_preset == 6 then
		-- Vinyl DJ
		cur_mode = 0; cur_phrase = 4; cur_where = 8; cur_grow = true; cur_chance = 1.0; cur_level = 3; cur_evolve = 0; cur_wet = 1.0
		set_weights_zero(); wts[4] = 5; wts[5] = 3; wts[7] = 2; wts[16] = 4; wts[17] = 4; wts[18] = 2
	elseif p_preset == 7 then
		-- Wild Break
		cur_mode = 1; cur_phrase = 4; cur_where = 16; cur_grow = true; cur_chance = 1.0; cur_level = 3; cur_evolve = 1; cur_wet = 1.0
		set_weights_zero()
		wts[1] = 3; wts[2] = 4; wts[3] = 2; wts[4] = 2; wts[5] = 2; wts[6] = 3
		wts[7] = 2; wts[8] = 2; wts[9] = 2; wts[10] = 2; wts[11] = 4; wts[15] = 2; wts[16] = 2
	elseif p_preset == 8 then
		-- Classic Snare Roll
		cur_mode = 0; cur_phrase = 4; cur_where = 8; cur_grow = true; cur_chance = 1.0; cur_level = 3; cur_evolve = 0; cur_wet = 1.0
		set_weights_zero(); wts[1] = 3; wts[2] = 6; wts[6] = 4; wts[10] = 2
	elseif p_preset == 9 then
		-- Reverse Suck-Back
		cur_mode = 0; cur_phrase = 4; cur_where = 8; cur_grow = false; cur_chance = 1.0; cur_level = 2; cur_evolve = 0; cur_wet = 1.0
		set_weights_zero(); wts[3] = 6; wts[7] = 3; wts[12] = 2
	elseif p_preset == 10 then
		-- Tape Stop & Drop
		cur_mode = 0; cur_phrase = 4; cur_where = 8; cur_grow = false; cur_chance = 1.0; cur_level = 3; cur_evolve = 0; cur_wet = 1.0
		set_weights_zero(); wts[4] = 6; wts[5] = 3; wts[6] = 5
	elseif p_preset == 11 then
		-- Echo Throw Randomizer
		cur_mode = 2; cur_phrase = 4; cur_where = 4; cur_grow = false; cur_chance = 1.0; cur_level = 2; cur_evolve = 1; cur_wet = 0.95
		set_weights_zero(); wts[10] = 3; wts[12] = 4; wts[13] = 4; wts[14] = 4; wts[15] = 3
	elseif p_preset == 12 then
		-- Ping-Pong Scatter
		cur_mode = 2; cur_phrase = 4; cur_where = 4; cur_grow = false; cur_chance = 1.0; cur_level = 2; cur_evolve = 1; cur_wet = 0.90
		set_weights_zero(); wts[10] = 3; wts[13] = 7
	elseif p_preset == 13 then
		-- Tape Echo Throws
		cur_mode = 2; cur_phrase = 4; cur_where = 8; cur_grow = false; cur_chance = 1.0; cur_level = 1; cur_evolve = 1; cur_wet = 0.90
		set_weights_zero(); wts[10] = 2; wts[12] = 7; wts[14] = 3
	elseif p_preset == 14 then
		-- Spiral Echo Riser
		cur_mode = 2; cur_phrase = 4; cur_where = 8; cur_grow = true; cur_chance = 1.0; cur_level = 2; cur_evolve = 1; cur_wet = 0.95
		set_weights_zero(); wts[13] = 2; wts[14] = 3; wts[15] = 7
	elseif p_preset == 15 then
		-- Gate & Jet Turn
		cur_mode = 0; cur_phrase = 4; cur_where = 8; cur_grow = true; cur_chance = 1.0; cur_level = 2; cur_evolve = 0; cur_wet = 1.0
		set_weights_zero(); wts[7] = 3; wts[8] = 5; wts[10] = 2; wts[18] = 5
	elseif p_preset == 16 then
		-- Four-Bar Pocket Fill
		cur_mode = 0; cur_phrase = 4; cur_where = 8; cur_grow = false; cur_chance = 1.0; cur_level = 2; cur_evolve = 0; cur_wet = 0.90
		set_weights_zero(); wts[1] = 4; wts[2] = 3; wts[6] = 2; wts[11] = 5
	end
end

local function predictable_param (eff, ln, seed, rot)
	local parity = fmod(seed + rot, 2)
	if eff == 1 then return (ln >= 4) and 0.15 or 0.50 end
	if eff == 2 then return 0.50 end
	if eff == 6 then return (ln <= 2) and 0.75 or 0.25 end
	if eff == 7 then return (parity == 1) and 0.75 or 0.25 end
	if eff == 8 then return (parity == 1) and 0.25 or 0.75 end
	if eff == 9 then return 0.25 end
	if eff == 11 then return (fmod(rot, 2) == 0) and 0.15 or 0.50 end
	if eff == 12 or eff == 13 or eff == 14 then return (parity == 1) and 0.25 or 0.75 end
	if eff == 15 then return (parity == 1) and 0.75 or 0.25 end
	if eff == 16 then return 0.75 end
	if eff == 17 then return (ln <= 2) and 0.75 or 0.25 end
	if eff == 18 then return (parity == 1) and 0.25 or 0.75 end
	return 0.50
end

local function generate_predictable (seed, fidx, wwin, lvl, chance, evolve, force)
	local floor, max, min = math.floor, math.max, math.min
	if wwin <= 0 then return 0 end
	if not force then
		if chance <= 0.0 then return 0 end
		if chance < 0.999 then
			local u = fmod(fidx * 0.61803398875, 1.0)
			if u < 0.0 then u = u + 1.0 end
			if u >= chance then return 0 end
		end
	end
	local rot = (evolve >= 1) and floor(fidx / evolve) or 0
	if rot < 0 then rot = 0 end
	local seed_off = max(0, seed - 1)

	local max_ins = lvl
	if wwin < 2 and max_ins > 1 then max_ins = 1
	elseif wwin < 4 and max_ins > 2 then max_ins = 2 end

	-- Pick up to max_ins highest-weighted insert effects, breaking ties via (STAGE_PRI + rot + seed_off) % 32
	local m = 0
	chosen_fx[1], chosen_fx[2], chosen_fx[3] = 0, 0, 0
	for slot = 1, max_ins do
		local best_e = 0
		local best_w = -1
		local best_pri = 999
		local best_pos = 999
		for idx = 1, INS_COUNT do
			local eid = INS_ORDER[idx]
			local w = wts[eid]
			local already = (eid == chosen_fx[1]) or (eid == chosen_fx[2]) or (eid == chosen_fx[3])
			if (w > 0) and (not already) then
				local pri = fmod((STAGE_PRI[eid] or 30) + rot + seed_off, 32)
				if (w > best_w) or (w == best_w and pri < best_pri) or (w == best_w and pri == best_pri and idx < best_pos) then
					best_e = eid
					best_w = w
					best_pri = pri
					best_pos = idx
				end
			end
		end
		if best_e > 0 then
			m = m + 1
			chosen_fx[m] = best_e
		end
	end

	-- Sort chosen_fx[1..m] into canonical musical timeline order INS_ORDER
	if m >= 2 then
		local k = 0
		local s1, s2, s3 = chosen_fx[1], chosen_fx[2], chosen_fx[3]
		for idx = 1, INS_COUNT do
			local eid = INS_ORDER[idx]
			if eid == s1 or eid == s2 or eid == s3 then
				k = k + 1
				chosen_fx[k] = eid
			end
		end
	end

	local n = 0
	if m > 0 then
		if m == 1 then
			chosen_ln[1] = wwin
		elseif m == 2 then
			if chosen_fx[2] == 6 and wwin >= 4 then
				local l2 = (wwin <= 4) and 1 or 2
				chosen_ln[1] = wwin - l2
				chosen_ln[2] = l2
			else
				local l1 = floor(wwin / 2)
				chosen_ln[1] = l1
				chosen_ln[2] = wwin - l1
			end
		else
			if chosen_fx[3] == 6 then
				local l3 = (wwin <= 8) and 1 or 2
				local rem = wwin - l3
				local l1 = max(1, floor(rem / 3))
				chosen_ln[1] = l1
				chosen_ln[2] = rem - l1
				chosen_ln[3] = l3
			else
				local l1 = max(1, floor(wwin / 4))
				local l2 = max(1, floor(wwin / 2))
				local l3 = max(1, wwin - l1 - l2)
				if l1 + l2 + l3 > wwin then
					l2 = max(1, wwin - l1 - l3)
				end
				chosen_ln[1] = l1
				chosen_ln[2] = l2
				chosen_ln[3] = l3
			end
		end
		local pos = 0
		for i = 1, m do
			local ln = chosen_ln[i]
			local eff = chosen_fx[i]
			if ln > 0 then
				n = n + 1
				seg_sa[n] = pos
				seg_sl[n] = ln
				seg_fx[n] = eff
				seg_sp[n] = predictable_param(eff, ln, seed, rot)
				seg_par[n] = 0
				pos = pos + ln
			end
		end
	end

	-- Highest-weighted Delay knob (Dub, Ping-Pong, Tape Echo, Spiral, Echo)
	local d_max = 0
	local d_cnt = 0
	for i = 1, DELAY_COUNT do
		local w = wts[DELAY_ORDER[i]]
		if w > d_max then d_max = w end
	end
	if d_max > 0 then
		for i = 1, DELAY_COUNT do
			if wts[DELAY_ORDER[i]] == d_max then d_cnt = d_cnt + 1 end
		end
		local target_idx = fmod(rot + seed_off, d_cnt) + 1
		local d_eff = 10
		local seen = 0
		for i = 1, DELAY_COUNT do
			local de = DELAY_ORDER[i]
			if wts[de] == d_max then
				seen = seen + 1
				if seen == target_idx then d_eff = de end
			end
		end
		if n == 0 then
			local t_len = min(wwin, (wwin <= 8) and 4 or 8)
			n = n + 1
			seg_sa[n] = wwin - t_len
			seg_sl[n] = t_len
			seg_fx[n] = d_eff
			seg_sp[n] = predictable_param(d_eff, t_len, seed, rot)
			seg_par[n] = 0
		else
			local last_fx = seg_fx[n]
			local audible_end = wwin
			if last_fx == 6 then
				if seg_sp[n] >= 0.5 then
					audible_end = seg_sa[n]
				else
					audible_end = seg_sa[n] + max(1, floor(seg_sl[n] / 2))
				end
			end
			if audible_end > 0 then
				local t_len = min(4, audible_end)
				n = n + 1
				seg_sa[n] = max(0, audible_end - t_len)
				seg_sl[n] = t_len
				seg_fx[n] = d_eff
				seg_sp[n] = predictable_param(d_eff, t_len, seed, rot)
				seg_par[n] = 1
			else
				local t_len = min(4, wwin)
				n = n + 1
				seg_sa[n] = wwin - t_len
				seg_sl[n] = t_len
				seg_fx[n] = d_eff
				seg_sp[n] = predictable_param(d_eff, t_len, seed, rot)
				seg_par[n] = 0
			end
		end
	end
	return n
end

local function generate_echo_throws (seed, fidx, wwin, lvl, chance, evolve, force)
	local floor, min, max = math.floor, math.min, math.max
	if wwin <= 0 then return 0 end
	for i = 1, NUM_FX do d_wts[i] = 0 end
	local d_sum = wts[10] + wts[12] + wts[13] + wts[14] + wts[15]
	if d_sum > 0 then
		d_wts[10] = wts[10]; d_wts[12] = wts[12]; d_wts[13] = wts[13]; d_wts[14] = wts[14]; d_wts[15] = wts[15]
	else
		d_wts[10] = 2; d_wts[12] = 3; d_wts[13] = 3; d_wts[14] = 3; d_wts[15] = 2
	end

	local ep = (evolve >= 1) and floor(fidx / evolve) or 0
	local st = 1.0 + fmod(seed * 7919.0 + ep * 104729.0, 2147483646.0)
	if st < 1.0 then st = st + 2147483646.0 end
	st = pm_next(st); st = pm_next(st); st = pm_next(st); st = pm_next(st)
	local r = st / 2147483647.0
	if not ((r < chance) or force) then return 0 end

	local max_throws = 1
	if lvl > 1 and wwin >= 6 then
		st = pm_next(st); r = st / 2147483647.0
		if r < 0.65 then max_throws = 2 end
	end

	local n = 0
	local pos = wwin
	local prev_fx = 0
	for j = 0, max_throws - 1 do
		if pos > 0 then
			st = pm_next(st); r = st / 2147483647.0
			local ln = 4
			if wwin <= 4 then
				ln = min(pos, (r < 0.45) and 2 or 4)
			elseif wwin <= 8 then
				ln = min(pos, (r < 0.40) and 2 or 4)
			else
				ln = min(pos, (r < 0.25) and 2 or ((r < 0.80) and 4 or 8))
			end
			if j == 0 and pos >= 4 then
				st = pm_next(st); r = st / 2147483647.0
				if r < 0.25 then
					pos = pos - min(2, pos - ln)
				end
			end
			local tot = 0
			for ei = 10, 15 do
				if ei ~= 11 and ei ~= prev_fx then tot = tot + d_wts[ei] end
			end
			local ex = prev_fx
			if tot <= 0 then
				tot = 0
				for ei = 10, 15 do
					if ei ~= 11 then tot = tot + d_wts[ei] end
				end
				ex = -1
			end
			st = pm_next(st); r = st / 2147483647.0
			local pick = 0
			local acc = 0.0
			local tgt = r * tot
			for ei = 10, 15 do
				if ei ~= 11 then
					local we = (ei == ex) and 0 or d_wts[ei]
					if pick == 0 and we > 0 then
						acc = acc + we
						if tgt < acc then pick = ei end
					end
				end
			end
			if pick == 0 then pick = 13 end
			st = pm_next(st)
			local p = st / 2147483647.0
			if n < 16 then
				n = n + 1
				seg_sa[n] = pos - ln
				seg_sl[n] = ln
				seg_fx[n] = pick
				seg_sp[n] = p
				seg_par[n] = 0
			end
			prev_fx = pick
			pos = pos - ln
			if pos > 0 then
				st = pm_next(st); r = st / 2147483647.0
				pos = max(0, pos - ((r < 0.6) and 2 or 4))
			end
		end
	end
	return n
end

local function generate_random (seed, fidx, wwin, lvl, chance, evolve, force)
	local floor = math.floor
	local ep = (evolve >= 1) and floor(fidx / evolve) or 0
	local st = 1.0 + fmod(seed * 7919.0 + ep * 104729.0, 2147483646.0)
	if st < 1.0 then st = st + 2147483646.0 end
	st = pm_next(st); st = pm_next(st); st = pm_next(st); st = pm_next(st)
	local r = st / 2147483647.0
	if not ((r < chance) or force) then return 0 end

	st = pm_next(st); r = st / 2147483647.0
	local k = 1 + floor(r * lvl)
	local pos = wwin
	local prev_fx = 0
	local n = 0
	for j = 0, k - 1 do
		if pos > 0 then
			st = pm_next(st); r = st / 2147483647.0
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

			st = pm_next(st); r = st / 2147483647.0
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
				seg_par[n] = 0
			end
			prev_fx = pick
			pos = pos - sgl

			st = pm_next(st); r = st / 2147483647.0
			if r < (0.5 - 0.15 * lvl) then
				st = pm_next(st); r = st / 2147483647.0
				local gp = (r < 0.5) and 2 or 4
				pos = pos - gp
				if pos < 0 then pos = 0 end
			end
		end
	end
	return n
end

local function build_window_pattern (mode, seed, fidx, wwin, lvl, chance, evolve, force)
	local n
	if mode == 0 then
		n = generate_predictable(seed, fidx, wwin, lvl, chance, evolve, force)
	elseif mode == 2 then
		n = generate_echo_throws(seed, fidx, wwin, lvl, chance, evolve, force)
	else
		n = generate_random(seed, fidx, wwin, lvl, chance, evolve, force)
	end
	if force and n > 0 then
		local min_sa = seg_sa[1]
		for i = 2, n do
			if seg_sa[i] < min_sa then min_sa = seg_sa[i] end
		end
		if min_sa > 0 then
			for i = 1, n do seg_sa[i] = seg_sa[i] - min_sa end
		end
	end
	return n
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

	echo_lpa_cur = 1.0 - math.exp(-TWO_PI * 4000.0 / srate)
	echo_hpa_cur = 0.0
	echo_fc_cnt = 0

	lx1, lx2, ly1, ly2 = 0.0, 0.0, 0.0, 0.0
	rx1, rx2, ry1, ry2 = 0.0, 0.0, 0.0, 0.0
	fl1, fl2, fr1, fr2 = 0.0, 0.0, 0.0, 0.0
	svf_a1, svf_a2, svf_a3 = 0.0, 0.0, 0.0
	svf_cnt = 0
	hl, hr, hcount = 0.0, 0.0, 0
	ek_state = 10
	ekp_state = 0.0
	ekx_state = 1.0
	ewc_state = 0.0
	elp_l, elp_r = 0.0, 0.0
	ehl_l, ehl_r = 0.0, 0.0

	prev_sample_end = -1
	run_beat = 0.0
	fill_inited = false
	lastfill = 0
	mstart = -1.0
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

	local floor, tan, sin, cos, exp, max = math.floor, math.tan, math.sin, math.cos, math.exp, math.max
	local ctrl = CtrlPorts:array()
	load_effective_params(ctrl)

	local bpm = cur_bpm
	local bar_beats = 4.0
	local cur_beat = run_beat

	if type(time) == "table" then
		if time.beats_per_bar ~= nil and time.beats_per_bar >= 1.0 and time.beats_per_bar <= 16.0 then
			bar_beats = time.beats_per_bar
		end
		if time.tempo ~= nil and time.tempo >= 20.0 and time.tempo <= 999.0 then
			bpm = time.tempo
		elseif time.beat ~= nil and time.beat_end ~= nil then
			local dbeat = time.beat_end - time.beat
			if dbeat > 0.0 then
				local host_bpm = (dbeat / n_samples) * srate * 60.0
				if host_bpm >= 20.0 and host_bpm <= 999.0 then
					bpm = host_bpm
				end
			end
		end
		local has_samples = (time.sample ~= nil and time.sample_end ~= nil)
		local rolling = (has_samples and time.sample_end > time.sample)
			or (time.beat ~= nil and time.beat_end > time.beat)
		if rolling and time.beat ~= nil then
			if has_samples and prev_sample_end >= 0 and time.sample == prev_sample_end and math.abs(run_beat - time.beat) < 0.002 then
				cur_beat = run_beat
			else
				cur_beat = time.beat
			end
			prev_sample_end = has_samples and time.sample_end or -1
		else
			prev_sample_end = -1
		end
	else
		prev_sample_end = -1
	end

	-- Internal sample-rate beat clock always advances from bpm so Fill Now and turnarounds work
	-- both during transport playback AND on live audio input when transport is stopped.
	local beat_inc = bpm / (srate * 60.0)
	local spb = srate * 60.0 / bpm
	local stp = spb * 0.25
	local bar_steps = bar_beats * 4.0
	local bar = stp * bar_steps
	local fade_s = 0.003 * srate
	local rfade = 0.002 * srate
	local cyc = cur_phrase * bar_steps
	local off_steps = cur_offset * bar_steps

	local _mstart = mstart
	local _mlen = mlen
	local _inwin_prev = inwin_prev
	local _nseg = nseg

	-- Immediate Fill Now trigger (no waiting for next beat wrap or transport state!)
	if not fill_inited then
		lastfill = cur_fillnow
		fill_inited = true
	elseif cur_fillnow ~= lastfill then
		lastfill = cur_fillnow
		_mstart = cur_beat * 4.0
		_mlen = cur_where
		_inwin_prev = false
	end

	local in_l  = ins[1]:array()
	local in_r  = ins[2]:array()
	local out_l = outs[1]:array()
	local out_r = outs[2]:array()

	local _buf_l, _buf_r = buf_l, buf_r
	local _ebuf_l, _ebuf_r = ebuf_l, ebuf_r
	local _buf_n, _ebuf_n = buf_n, ebuf_n
	local _widx, _eidx = widx, eidx

	local _lx1, _lx2, _ly1, _ly2 = lx1, lx2, ly1, ly2
	local _rx1, _rx2, _ry1, _ry2 = rx1, rx2, ry1, ry2
	local _fl1, _fl2, _fr1, _fr2 = fl1, fl2, fr1, fr2
	local _svf_a1, _svf_a2, _svf_a3 = svf_a1, svf_a2, svf_a3
	local _svf_cnt = svf_cnt
	local _hl, _hr, _hcount = hl, hr, hcount
	local _elp_l, _elp_r = elp_l, elp_r
	local _ehl_l, _ehl_r = ehl_l, ehl_r
	local _ek = ek_state
	local _ekp = ekp_state
	local _ekx = ekx_state
	local _ewc = ewc_state
	local _echo_lpa = echo_lpa_cur
	local _echo_hpa = echo_hpa_cur
	local _echo_cnt = echo_fc_cnt

	for s = 1, n_samples do
		local posst = cur_beat * 4.0

		-- Keep Lows: 150 Hz 2-pole Butterworth LP; effects act on hi = x - lo
		local dry_l = in_l[s]
		local dry_r = in_r[s]
		if dry_l ~= dry_l or dry_l > 64.0 or dry_l < -64.0 then
			dry_l = (dry_l ~= dry_l or dry_l == math.huge or dry_l == -math.huge) and 0.0 or clamp(dry_l, -64.0, 64.0)
		end
		if dry_r ~= dry_r or dry_r > 64.0 or dry_r < -64.0 then
			dry_r = (dry_r ~= dry_r or dry_r == math.huge or dry_r == -math.huge) and 0.0 or clamp(dry_r, -64.0, 64.0)
		end
		local lol = lp_b0 * dry_l + lp_b1 * _lx1 + lp_b0 * _lx2 - lp_a1 * _ly1 - lp_a2 * _ly2
		_lx2 = _lx1; _lx1 = dry_l; _ly2 = _ly1; _ly1 = lol
		local lor = lp_b0 * dry_r + lp_b1 * _rx1 + lp_b0 * _rx2 - lp_a1 * _ry1 - lp_a2 * _ry2
		_rx2 = _rx1; _rx1 = dry_r; _ry2 = _ry1; _ry1 = lor
		if not cur_keeplows then
			lol = 0.0
			lor = 0.0
		end
		local hil = dry_l - lol
		local hir = dry_r - lor

		_buf_l[_widx] = hil
		_buf_r[_widx] = hir

		-- Phrase window or immediate manual "Fill Now" window
		local rel = posst - off_steps
		local cidx = floor(rel / cyc)
		local pin = rel - cidx * cyc
		local k1 = cidx + 1
		local wwin = cur_where
		local lvl = cur_level
		if cur_grow and fmod(k1, 4) == 0 then
			wwin = wwin * 4
			lvl = lvl + 2
		elseif cur_grow and fmod(k1, 2) == 0 then
			wwin = wwin * 2
			lvl = lvl + 1
		end
		if wwin > 32 then wwin = 32 end
		if wwin > cyc then wwin = cyc end
		if lvl > 3 then lvl = 3 end

		local tst = pin - (cyc - wwin)
		local inwin = (rel >= 0.0) and (tst >= 0.0)
		local fidx = cidx
		local force = false

		if (_mstart >= 0.0) and (posst >= _mstart) and (posst < _mstart + _mlen) then
			inwin = true
			tst = posst - _mstart
			wwin = _mlen
			lvl = cur_level
			fidx = 100000 + cur_fillnow
			force = true
		elseif (_mstart >= 0.0) and (posst >= _mstart + _mlen) then
			_mstart = -1.0
			_inwin_prev = false
		end

		if inwin and not _inwin_prev then
			_nseg = build_window_pattern(cur_mode, cur_seed, fidx, wwin, lvl, cur_chance, cur_evolve, force)
		end
		_inwin_prev = inwin

		-- Lookup active main segment (fx) and optional parallel climax delay throw (pfx)
		local fx, sst, sln, sp = 0, 0.0, 0.0, 0.0
		local pfx, psst, psln, psp = 0, 0.0, 0.0, 0.0
		if inwin then
			for si = 1, _nseg do
				local sa = seg_sa[si]
				local sl_step = seg_sl[si]
				if (tst >= sa) and (tst < sa + sl_step) then
					if seg_par[si] == 1 then
						pfx = seg_fx[si]; psst = sa; psln = sl_step; psp = seg_sp[si]
					else
						fx = seg_fx[si]; sst = sa; sln = sl_step; sp = seg_sp[si]
					end
				end
			end
		end

		local wl = hil
		local wr = hir
		local env = 0.0
		local ein_l = 0.0
		local ein_r = 0.0
		local isd = false

		if fx > 0 then
			local seg_len = sln * stp
			local seg_t = (tst - sst) * stp
			local e1 = seg_t / fade_s
			local e2 = (seg_len - seg_t) / fade_s
			env = e1 < e2 and e1 or e2
			if env < 0.0 then env = 0.0 elseif env > 1.0 then env = 1.0 end

			if fx == 1 or fx == 2 then
				do
					local sl = 2.0 * stp
					if fx == 1 then
						if sp < 0.3333333 then sl = 2.0 * stp
						elseif sp < 0.6666667 then sl = stp
						else sl = stp * 0.5 end
					else
						if seg_t >= 0.75 * seg_len then sl = stp * 0.5
						elseif seg_t >= 0.5 * seg_len then sl = stp end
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
				end
			elseif fx == 3 then
				local dl = bar - seg_len + 2.0 * seg_t
				local ri = (_widx - 1) - (dl > 0.0 and dl or 0.0)
				wl = read_buf(_buf_l, _buf_n, ri)
				wr = read_buf(_buf_r, _buf_n, ri)
			elseif fx == 4 then
				local nx = seg_t / max(1.0, seg_len)
				local rem = 1.0 - nx
				if rem < 0.0 then rem = 0.0 end
				local dl = seg_t - seg_len * (1.0 - (rem ^ 2.5)) / 2.5
				local ri = (_widx - 1) - (dl > 0.0 and dl or 0.0)
				wl = read_buf(_buf_l, _buf_n, ri)
				wr = read_buf(_buf_r, _buf_n, ri)
			elseif fx == 5 then
				local dl = 0.5 * seg_t
				local ri = (_widx - 1) - (dl > 0.0 and dl or 0.0)
				wl = read_buf(_buf_l, _buf_n, ri)
				wr = read_buf(_buf_r, _buf_n, ri)
			elseif fx == 6 then
				local dg = 0.0
				if sp < 0.5 then
					dg = clamp(1.0 - (seg_t - 0.5 * seg_len) / fade_s, 0.0, 1.0)
				end
				wl = hil * dg
				wr = hir * dg
			elseif fx == 7 then
				do
					if _svf_cnt <= 0 then
						local nx = seg_t / max(1.0, seg_len)
						local fc = (sp < 0.5) and (18000.0 * ((400.0 / 18000.0) ^ nx)) or (30.0 * ((1500.0 / 30.0) ^ nx))
						if fc > srate * 0.45 then fc = srate * 0.45 end
						local svf_g = tan(PI * fc / srate)
						_svf_a1 = 1.0 / (1.0 + svf_g * (svf_g + svf_k))
						_svf_a2 = svf_g * _svf_a1
						_svf_a3 = svf_g * _svf_a2
						_svf_cnt = SVF_CTRL_STRIDE
					end
					_svf_cnt = _svf_cnt - 1
					local v3l = hil - _fl2
					local v1l = _svf_a1 * _fl1 + _svf_a2 * v3l
					local v2l = _fl2 + _svf_a2 * _fl1 + _svf_a3 * v3l
					_fl1 = 2.0 * v1l - _fl1; _fl2 = 2.0 * v2l - _fl2
					local v3r = hir - _fr2
					local v1r = _svf_a1 * _fr1 + _svf_a2 * v3r
					local v2r = _fr2 + _svf_a2 * _fr1 + _svf_a3 * v3r
					_fr1 = 2.0 * v1r - _fr1; _fr2 = 2.0 * v2r - _fr2
					if sp < 0.5 then
						wl = v2l; wr = v2r
					else
						wl = hil - svf_k * v1l - v2l
						wr = hir - svf_k * v1r - v2r
					end
				end
			elseif fx == 8 then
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
				local hn = (sp < 0.5) and 8 or 16
				if _hcount <= 0 then
					_hl = floor(hil * 128.0) / 128.0
					_hr = floor(hir * 128.0) / 128.0
					_hcount = hn
				end
				_hcount = _hcount - 1
				wl = 0.5 * hil + 0.5 * _hl
				wr = 0.5 * hir + 0.5 * _hr
			elseif fx == 10 or fx == 12 or fx == 13 or fx == 14 or fx == 15 then
				ein_l = hil * env
				ein_r = hir * env
				if _ek ~= fx then _echo_cnt = 0 end
				_ek = fx
				_ekp = sp
				_ekx = seg_t / max(1.0, seg_len)
				_ewc = seg_t
				isd = true
				env = 0.0
			elseif fx == 11 then
				local roff = (sp < 0.3333333) and -4.0 or ((sp < 0.6666667) and -8.0 or 4.0)
				local dl = bar - roff * stp
				local ri = (_widx - 1) - (dl > 0.0 and dl or 0.0)
				wl = read_buf(_buf_l, _buf_n, ri)
				wr = read_buf(_buf_r, _buf_n, ri)
			elseif fx == 16 then
				-- 16: backspin (accelerating platter whip-back fading before Beat 1)
				local nx = seg_t / max(1.0, seg_len)
				local rem = clamp(1.0 - nx, 0.0, 1.0)
				local amt_s = (sp >= 0.5) and (2.0 * seg_len) or seg_len
				local dl = seg_t + amt_s * (1.0 - (rem * rem * rem))
				local gain = max(0.0, 1.0 - nx * nx)
				local ri = (_widx - 1) - (dl > 0.0 and dl or 0.0)
				wl = read_buf(_buf_l, _buf_n, ri) * gain
				wr = read_buf(_buf_r, _buf_n, ri) * gain
			elseif fx == 17 then
				-- 17: scratch (turntable baby scratch on beat subdivision)
				local pr = (sp >= 0.5) and stp or (2.0 * stp)
				local dl = seg_t + 0.35 * pr * (1.0 - cos(TWO_PI * seg_t / max(1.0, pr)))
				local ri = (_widx - 1) - (dl > 0.0 and dl or 0.0)
				wl = read_buf(_buf_l, _buf_n, ri)
				wr = read_buf(_buf_r, _buf_n, ri)
			elseif fx == 18 then
				-- 18: jet (0.5 ms <-> 8 ms sweeping comb flanger)
				local nx = seg_t / max(1.0, seg_len)
				local xx = (sp >= 0.5) and (1.0 - nx) or nx
				local jd = 0.0005 * srate * (16.0 ^ xx)
				local ri = (_widx - 1) - jd
				wl = 0.5 * (hil + read_buf(_buf_l, _buf_n, ri))
				wr = 0.5 * (hir + read_buf(_buf_r, _buf_n, ri))
			end
		end

		-- Parallel climax delay throw (feeds from sculpted post-insert wl/wr when active)
		if pfx > 0 then
			local p_len = psln * stp
			local p_t = (tst - psst) * stp
			local pe1 = p_t / fade_s
			local pe2 = (p_len - p_t) / fade_s
			local penv = clamp(pe1 < pe2 and pe1 or pe2, 0.0, 1.0)
			local src_l = (env > 0.0) and (hil * (1.0 - env) + wl * env) or hil
			local src_r = (env > 0.0) and (hir * (1.0 - env) + wr * env) or hir
			ein_l = src_l * penv * 0.65
			ein_r = src_r * penv * 0.65
			if _ek ~= pfx then _echo_cnt = 0 end
			_ek = pfx
			_ekp = psp
			_ekx = p_t / max(1.0, p_len)
			_ewc = p_t
			isd = true
		end

		if not isd then
			_ewc = _ewc + 1.0
		end

		if fx ~= 7 then
			_fl1, _fl2, _fr1, _fr2 = 0.0, 0.0, 0.0, 0.0
			_svf_cnt = 0
		end

		-- Multi-mode stereo delay/echo line (10: Echo, 12: Tape, 13: Ping-Pong, 14: Dub, 15: Spiral)
		do
			local edt = 3.0 * stp
			local efb = 0.45
			local elc = 4000.0
			local ehc = 0.0
			local esat = false
			local epp = false

			if _ek == 12 then
				edt = ((_ekp >= 0.5) and 4.0 or 3.0) * stp * (1.0 + 0.004 * sin(TWO_PI * 0.7 * _ewc / srate))
				efb = 0.60; elc = 3000.0; esat = true
			elseif _ek == 13 then
				edt = ((_ekp >= 0.5) and 3.0 or 2.0) * stp
				efb = 0.55; elc = 5000.0; epp = true
			elseif _ek == 14 then
				edt = ((_ekp >= 0.5) and 6.0 or 3.0) * stp
				efb = isd and (0.50 + 0.40 * _ekx) or 0.70
				elc = 2500.0; ehc = 300.0; esat = true
			elseif _ek == 15 then
				local d0 = (_ekp >= 0.5) and (3.0 * stp) or (0.5 * stp)
				local d1 = (_ekp >= 0.5) and (0.5 * stp) or (3.0 * stp)
				edt = d0 * ((d1 / d0) ^ _ekx)
				efb = 0.70; elc = 6000.0; esat = true
			end

			if _echo_cnt <= 0 then
				_echo_lpa = 1.0 - exp(-TWO_PI * elc / srate)
				_echo_hpa = (ehc > 0.0) and (1.0 - exp(-TWO_PI * ehc / srate)) or 0.0
				_echo_cnt = SVF_CTRL_STRIDE
			end
			_echo_cnt = _echo_cnt - 1

			local edl = clamp(edt, 1.0, _ebuf_n - 2)
			local er_pos = (_eidx - 1) - edl
			local el = read_buf(_ebuf_l, _ebuf_n, er_pos)
			local er = read_buf(_ebuf_r, _ebuf_n, er_pos)
			_elp_l = _elp_l + (el - _elp_l) * _echo_lpa
			_elp_r = _elp_r + (er - _elp_r) * _echo_lpa
			local eo_l = _elp_l
			local eo_r = _elp_r
			if ehc > 0.0 then
				_ehl_l = _ehl_l + (_elp_l - _ehl_l) * _echo_hpa
				_ehl_r = _ehl_r + (_elp_r - _ehl_r) * _echo_hpa
				eo_l = _elp_l - _ehl_l
				eo_r = _elp_r - _ehl_r
			end

			local fb_l = efb * eo_l
			local fb_r = efb * eo_r
			if esat then
				fb_l = fast_tanh(fb_l)
				fb_r = fast_tanh(fb_r)
			end
			if epp then
				_ebuf_l[_eidx] = 0.5 * (ein_l + ein_r) + fb_r
				_ebuf_r[_eidx] = fb_l
			else
				_ebuf_l[_eidx] = ein_l + fb_l
				_ebuf_r[_eidx] = ein_r + fb_r
			end

			local amt = env * cur_wet
			local ol = lol + hil * (1.0 - amt) + wl * amt + eo_l * cur_wet
			local or_ = lor + hir * (1.0 - amt) + wr * amt + eo_r * cur_wet
			out_l[s] = (ol ~= ol or ol == math.huge or ol == -math.huge) and 0.0 or ol
			out_r[s] = (or_ ~= or_ or or_ == math.huge or or_ == -math.huge) and 0.0 or or_
		end

		_eidx = _eidx + 1
		if _eidx > _ebuf_n then _eidx = 1 end
		_widx = _widx + 1
		if _widx > _buf_n then _widx = 1 end

		cur_beat = cur_beat + beat_inc
	end

	-- Denormal flush once per audio block on recursive filter states
	lx1 = flush_denorm(_lx1); lx2 = flush_denorm(_lx2)
	ly1 = flush_denorm(_ly1); ly2 = flush_denorm(_ly2)
	rx1 = flush_denorm(_rx1); rx2 = flush_denorm(_rx2)
	ry1 = flush_denorm(_ry1); ry2 = flush_denorm(_ry2)
	fl1 = flush_denorm(_fl1); fl2 = flush_denorm(_fl2)
	fr1 = flush_denorm(_fr1); fr2 = flush_denorm(_fr2)
	elp_l = flush_denorm(_elp_l); elp_r = flush_denorm(_elp_r)
	ehl_l = flush_denorm(_ehl_l); ehl_r = flush_denorm(_ehl_r)

	svf_a1, svf_a2, svf_a3 = _svf_a1, _svf_a2, _svf_a3
	svf_cnt = _svf_cnt
	hl, hr, hcount = _hl, _hr, _hcount
	widx, eidx = _widx, _eidx
	ek_state, ekp_state, ekx_state, ewc_state = _ek, _ekp, _ekx, _ewc
	echo_lpa_cur, echo_hpa_cur, echo_fc_cnt = _echo_lpa, _echo_hpa, _echo_cnt

	run_beat = cur_beat
	mstart = _mstart
	mlen = _mlen
	inwin_prev = _inwin_prev
	nseg = _nseg
end
