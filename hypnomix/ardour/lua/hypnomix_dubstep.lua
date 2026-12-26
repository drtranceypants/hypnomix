ardour {
	["type"] = "dsp",
	name = "HypnoMix Dubstep",
	category = "Effect",
	author = "HypnoDAW",
	license = "MIT",
	description = [[Dubstep effects rig (v6). Takes the song's own bass, adds harmonics, and shapes it with drive, a tempo-synced wobble filter, a two-band vowel formant, an allpass disperser, tuned comb resonators and an OTT-style squash. It never changes the song's notes. A built-in 4-bar pattern sequencer changes the wobble rate, gate, vowel and voice (call and response) per note, and Answer Every can force a contrasting answer voice every half bar, bar or two bars. Vocal Room keeps the growl under the singer.]]
}

function dsp_ioconfig()
	return { { audio_in = 2, audio_out = 2 } }
end

function dsp_options()
	return { time_info = true }
end

-- ---------------------------------------------------------------------------
-- Pattern sequencer data (automation presets)
-- ---------------------------------------------------------------------------
-- Positions and lengths are in 1/16 notes inside one bar (0..16, fractions allowed
-- for triplets). Each note: { pos, len, rate, shape, voice, vowel, pitch, fill, level, gate }
--   rate : -1 = Wobble Rate knob, 0 = one sweep across the note,
--          1..8 = 1/1, 1/2, 1/4, 1/8, 1/8T, 1/16, 1/16T, 1/32
--   shape: -1 = Wobble Shape knob, 0 sine, 1 saw-down (wub), 2 ramp-up (yuh), 3 square, 4 held open
--   voice: 0 = voice A (call), 1 = voice B (response)
--   vowel: 0 follows the wobble, 1 rises through the note (yoi), 2 falls (wow),
--          3 new vowel on every note (talking), 4 alternates two vowels
--   pitch: semitones above the tracked bass note
--   fill : 0..1, how much this note counts as a fill (delay throw, comb bend, extra bite)
--   level: 0..1, gate: fraction of the note that sounds
local K, ONE = -1, 0
local SIN, SAW, RMP, SQR, OPN = 0, 1, 2, 3, 4
local PATS = {}

local function add_pattern(name, bars)
	local p = { name = name, len = #bars * 16, n = 0,
		pos = {}, dur = {}, rate = {}, shape = {}, voice = {}, vow = {}, pit = {}, fill = {}, lvl = {}, gl = {} }
	for b = 1, #bars do
		local off = (b - 1) * 16
		for _, e in ipairs(bars[b]) do
			local i = p.n + 1
			p.n = i
			p.pos[i]   = off + e[1]
			p.dur[i]   = e[2]
			p.rate[i]  = e[3] or K
			p.shape[i] = e[4] or -1
			p.voice[i] = e[5] or 0
			p.vow[i]   = e[6] or 0
			p.pit[i]   = e[7] or 0
			p.fill[i]  = e[8] or 0.0
			p.lvl[i]   = e[9] or 1.0
			p.gl[i]    = e[10] or 0.92
		end
	end
	PATS[#PATS + 1] = p
end

do
	local T = 16.0 / 6.0 -- one 1/8-note triplet step, in 1/16 notes

	-- 1. Steady: the knob rate all the way, with a small turnaround at the end of bar 4
	local hold = { { 0, 16, K, -1, 0, 0, 0, 0, 1, 1.0 } }
	add_pattern("Steady", { hold, hold, hold,
		{ { 0, 12, K, -1, 0, 0, 0, 0, 1, 1.0 }, { 12, 2, 5, SAW, 0, 0, 0, 0.7 }, { 14, 2, 6, SAW, 1, 0, 0, 1.0, 1, 0.8 } } })

	-- 2. Call & Response: slow swells answered by faster bites; snare pocket on beat 3
	add_pattern("Call & Response", {
		{ { 0, 8, 2, RMP, 0 }, { 10, 2, 3, SAW, 0, 0, 0, 0, 0.8 }, { 12, 4, 4, SAW, 1, 0, 0, 0.3 } },
		{ { 0, 8, 2, SIN, 0 }, { 10, 2, 3, SAW, 0, 0, 0, 0, 0.8 }, { 12, 4, 5, SAW, 1, 0, 0, 0.7, 1, 0.85 } },
		{ { 0, 10, 1, RMP, 0 }, { 12, 4, 4, SAW, 1, 0, 0, 0.3 } },
		{ { 0, 8, 2, RMP, 0 }, { 8, 4, 4, SAW, 1, 0, 0, 0.4, 0.85 }, { 12, 2, 5, SAW, 1, 0, 0, 0.8 }, { 14, 2, 6, SAW, 1, 0, 7, 1.0, 1, 0.8 } } })

	-- 3. Drawn Sweeps: long rising sweeps, fast wobbles only on the last upbeats
	add_pattern("Drawn Sweeps", {
		{ { 0, 16, ONE, RMP, 0, 0, 0, 0, 1, 1.0 } },
		{ { 0, 10, ONE, RMP, 0, 0, 0, 0.2, 1, 1.0 }, { 10, 5, 5, SAW, 1, 0, 0, 0.8, 1, 0.9 } },
		{ { 0, 16, ONE, RMP, 0, 0, 0, 0, 1, 1.0 } },
		{ { 0, 6, ONE, RMP, 0, 0, 0, 0.3, 1, 1.0 }, { 8, 4, 3, SAW, 0, 0, 0, 0.3, 0.7 }, { 12, 2, 5, SAW, 1, 0, 0, 0.9 }, { 14, 1.6, 6, SAW, 1, 0, 0, 1.0 } } })

	-- 4. Half-Time Wob: one long wobbling note per bar, short answer before the next bar
	add_pattern("Half-Time Wob", {
		{ { 0, 10, 3, SAW, 0 } },
		{ { 0, 8, 3, SAW, 0 }, { 8, 3, 4, SAW, 0 }, { 11, 2, 4, SAW, 1 }, { 13, 2, 5, SAW, 1, 0, 0, 0.5 } },
		{ { 0, 10, 4, SAW, 0 } },
		{ { 0, 8, 3, SAW, 0 }, { 8, 4, 5, SAW, 1, 0, 0, 0.5 }, { 12, 3.5, 6, SAW, 1, 0, 0, 1.0 } } })

	-- 5. Rate Climber: the classic rate-switching phrase, faster every bar
	add_pattern("Rate Climber", {
		{ { 0, 8, 3, SIN, 0 }, { 10, 6, 3, SIN, 0 } },
		{ { 0, 8, 4, SIN, 0 }, { 10, 6, 4, SIN, 0 } },
		{ { 0, 8, 5, SAW, 0 }, { 10, 6, 5, SAW, 1 } },
		{ { 0, 8, 6, SAW, 0 }, { 10, 2, 6, SAW, 1, 0, 0, 0.6 }, { 12, 3.5, 8, SAW, 1, 0, 0, 1.0 } } })

	-- 6. Riddim Quarters: one plucked hit per beat, voice B on the off hits, triplet fill
	local rq = { { 0, 3, ONE, SAW, 0 }, { 4, 3, ONE, SAW, 1 }, { 8, 3, ONE, SAW, 0 }, { 12, 3, ONE, SAW, 1 } }
	add_pattern("Riddim Quarters", { rq, rq, rq,
		{ { 0, 3, ONE, SAW, 0 }, { 4, 3, ONE, SAW, 1 }, { 8, T * 0.85, ONE, SAW, 0, 0, 0, 0.5 }, { 8 + T, T * 0.85, ONE, SAW, 1, 0, 0, 0.7 }, { 8 + 2 * T, T * 0.85, ONE, SAW, 0, 0, 0, 0.9 } } })

	-- 7. Riddim 3-3-2: dotted-eighth chops, bass drops out under the snare on bars 2 and 4
	local r332 = { { 0, 2, ONE, SAW, 0 }, { 3, 2, ONE, SAW, 0 }, { 6, 2, ONE, SAW, 1 }, { 8, 2, ONE, SAW, 0 }, { 11, 2, ONE, SAW, 0 }, { 14, 2, ONE, SAW, 1 } }
	local r332b = { { 0, 2, ONE, SAW, 0 }, { 2, 2, ONE, SAW, 0 }, { 5, 2, ONE, SAW, 1 }, { 11, 2, ONE, SAW, 0 }, { 13, 1, ONE, SAW, 1, 0, 0, 0.6 }, { 14, 1, ONE, SAW, 1, 0, 0, 0.8 }, { 15, 1, ONE, SAW, 1, 0, 7, 1.0 } }
	add_pattern("Riddim 3-3-2", { r332, r332b, r332, r332b })

	-- 8. Riddim Triplet Swing: wonky triplet pairs with space between them
	local rts = { { 0, T * 0.8, ONE, SAW, 0 }, { 2 * T, T * 0.8, ONE, SAW, 0 }, { 3 * T, T * 0.8, ONE, SAW, 1 }, { 5 * T, T * 0.8, ONE, SAW, 0 } }
	local rts2 = { { 0, T * 0.8, ONE, SAW, 0 }, { T, T * 0.8, ONE, SAW, 0 }, { 2 * T, T * 0.8, ONE, SAW, 1 }, { 12, T * 0.75, ONE, SAW, 1, 0, 0, 0.7 }, { 12 + T, T * 0.75, ONE, SAW, 1, 0, 12, 1.0 } }
	add_pattern("Riddim Triplet Swing", { rts, rts2, rts, rts2 })

	-- 9. Tearout Stutter: short 1/16 notes with a 1/32 wobble, brief gaps only
	local ts1 = { { 0, 1.5, 8, SAW, 0 }, { 2, 1.5, 8, SAW, 0 }, { 4, 1.5, 8, SAW, 1 }, { 6, 1.5, 8, SAW, 0 }, { 8, 1, 6, SAW, 1 }, { 9, 1, 6, SAW, 1 }, { 10, 1, 6, SAW, 1 }, { 11, 1, 6, SAW, 1 }, { 12, 4, 6, SAW, 0 } }
	local ts2 = { { 0, 1, 6, SAW, 0 }, { 1, 1, 6, SAW, 0 }, { 2, 1, 6, SAW, 0 }, { 3, 1, 6, SAW, 1, 0, 12 }, { 4, 1.5, 8, SAW, 0 }, { 6, 1.5, 8, SAW, 1 }, { 10, 2, 6, SAW, 0, 0, 0, 0.5 }, { 12, 1, 8, SAW, 1, 0, 0, 0.8 }, { 13, 1, 8, SAW, 1, 0, 0, 0.8 }, { 14, 1, 8, SAW, 1, 0, 7, 1.0 }, { 15, 0.8, 8, SAW, 1, 0, 12, 1.0 } }
	add_pattern("Tearout Stutter", { ts1, ts2, ts1, ts2 })

	-- 10. Machine Gun: long growl, then 1/16 gated bursts where every other hit jumps a fifth
	local mg = {}
	for i = 0, 7 do mg[#mg + 1] = { 8 + i, 0.6, ONE, SAW, i % 2, 0, (i % 2 == 1) and 7 or 0, i / 7 } end
	local mgb = { { 0, 7, 4, SAW, 0 } }
	for i = 1, #mg do mgb[#mgb + 1] = mg[i] end
	add_pattern("Machine Gun", { { { 0, 7, 4, SAW, 0 }, { 8, 7, 5, SAW, 0 } }, mgb, { { 0, 7, 4, SAW, 0 }, { 8, 7, 5, SAW, 1 } }, mgb })

	-- 11. Yoi Bounce: every hit restarts a rising vowel
	local yb = { { 0, 3, ONE, RMP, 0, 1 }, { 4, 3, ONE, RMP, 0, 1 }, { 8, 3, ONE, RMP, 1, 1 }, { 12, 1.7, ONE, RMP, 0, 1 }, { 14, 1.7, ONE, RMP, 1, 1, 0, 0.5 } }
	local yb2 = { { 0, 3, ONE, RMP, 0, 1 }, { 4, 3, ONE, RMP, 0, 1 }, { 10, 2, ONE, RMP, 1, 1, 0, 0.4 }, { 12, 1.5, ONE, RMP, 1, 1, 0, 0.7 }, { 14, 1.5, ONE, RMP, 1, 1, 12, 1.0 } }
	add_pattern("Yoi Bounce", { yb, yb2, yb, yb2 })

	-- 12. Talking: uneven word-like notes, a new vowel on each one
	local tk1 = { { 0, 3, ONE, SIN, 0, 3 }, { 3, 3, ONE, SIN, 0, 3 }, { 6, 2, ONE, SAW, 0, 3 }, { 10, 2, ONE, RMP, 1, 3 }, { 12, 4, 4, SIN, 1, 3 } }
	local tk2 = { { 0, 2, ONE, SIN, 0, 3 }, { 2, 4, ONE, RMP, 0, 3 }, { 6, 2, ONE, SAW, 0, 3 }, { 10, 1.6, ONE, SAW, 1, 3, 0, 0.4 }, { 12, 1.6, ONE, SAW, 1, 3, 0, 0.6 }, { 14, 1.8, ONE, RMP, 1, 1, 0, 1.0 } }
	add_pattern("Talking", { tk1, tk2, tk1, tk2 })

	-- 13. Dungeon 140: one long slow sub note, silence under the snare
	add_pattern("Dungeon 140", {
		{ { 0, 7.5, 2, SIN, 0, 0, 0, 0, 1, 1.0 }, { 10, 6, 3, SIN, 0 } },
		{ { 0, 7.5, 2, SIN, 0, 0, 0, 0, 1, 1.0 }, { 12, 3.5, 5, SIN, 0, 0, 0, 0.5 } },
		{ { 0, 7.5, 2, SIN, 0, 0, 0, 0, 1, 1.0 }, { 10, 6, 3, SIN, 0 } },
		{ { 0, 7.5, 1, SIN, 0, 0, 0, 0, 1, 1.0 }, { 10, 2, 3, SIN, 0 }, { 12, 3.5, 5, SIN, 1, 0, 0, 0.8 } } })

	-- 14. Growl / Screech: two beats of low growl answered by a high voice-B screech
	local gs = { { 0, 7, 4, SAW, 0 }, { 8, 3, ONE, RMP, 1, 1, 12 }, { 12, 3, ONE, SAW, 1, 2, 12, 0.3 } }
	local gs2 = { { 0, 3, 4, SAW, 0 }, { 4, 3, 5, SAW, 0 }, { 8, 2, ONE, RMP, 1, 1, 12, 0.3 }, { 10, 2, ONE, RMP, 1, 1, 12, 0.5 }, { 12, 3.6, 6, SAW, 1, 0, 19, 1.0 } }
	add_pattern("Growl / Screech", { gs, gs2, gs, gs2 })

	-- 15. Melodic Swell: one rising swell per bar, never chopped
	local ms = { { 0, 16, ONE, RMP, 0, 0, 0, 0, 1, 1.0 } }
	add_pattern("Melodic Swell", { ms, ms, ms, { { 0, 12, ONE, RMP, 0, 0, 0, 0, 1, 1.0 }, { 12, 4, 4, SIN, 0, 0, 0, 0.5, 1, 1.0 } } })

	-- 16. Bass Cannon: long held blasts, quarter-note shots, then a rise into a gap
	add_pattern("Bass Cannon", {
		{ { 0, 14, 2, SAW, 0, 0, 0, 0, 1, 1.0 } },
		{ { 0, 8, 2, SAW, 0 }, { 8, 3, ONE, SAW, 1 }, { 12, 3, ONE, SAW, 1, 0, 0, 0.4 } },
		{ { 0, 14, 3, SAW, 0, 0, 0, 0, 1, 1.0 } },
		{ { 0, 3, ONE, SAW, 0 }, { 4, 3, ONE, SAW, 0 }, { 8, 6, ONE, RMP, 1, 1, 0, 1.0, 1, 1.0 } } })

	-- 17. Neuro Stabs: syncopated 1/16 stabs around a slow sweep
	local ns = { { 0, 1.5, ONE, SAW, 0 }, { 2, 1, ONE, SAW, 0 }, { 3, 1.5, ONE, SAW, 1 }, { 5, 1, ONE, SAW, 0 }, { 7, 1, ONE, SAW, 1 }, { 10, 5.5, 2, RMP, 0, 0, 0, 0.3 } }
	local ns2 = { { 0, 7, 2, RMP, 0 }, { 10, 1, ONE, SAW, 1 }, { 11, 1, ONE, SAW, 1 }, { 13, 1, ONE, SAW, 0, 0, 0, 0.6 }, { 14, 1, ONE, SAW, 1, 0, 0, 0.8 }, { 15, 0.8, ONE, SAW, 1, 0, 12, 1.0 } }
	add_pattern("Neuro Stabs", { ns, ns2, ns, ns2 })

	-- 18. Roller: running 1/8 notes that swap voices
	local ro = {}
	for i = 0, 7 do ro[#ro + 1] = { i * 2, 1.7, ONE, (i % 2 == 0) and SAW or RMP, i % 2, 0, 0, 0 } end
	local ro2 = {}
	for i = 0, 5 do ro2[#ro2 + 1] = { i * 2, 1.7, ONE, (i % 2 == 0) and SAW or RMP, i % 2 } end
	ro2[#ro2 + 1] = { 12, 1, 8, SAW, 1, 0, 0, 0.7 }
	ro2[#ro2 + 1] = { 13, 1, 8, SAW, 1, 0, 0, 0.8 }
	ro2[#ro2 + 1] = { 14, 1.7, 8, SAW, 1, 0, 12, 1.0 }
	add_pattern("Roller", { ro, ro, ro, ro2 })

	-- 19. Drop Fill: sustained for three bars, silence, then a stuttered run into the next phrase
	local df = { { 0, 16, K, -1, 0, 0, 0, 0, 1, 1.0 } }
	local dfe = {}
	for i = 0, 3 do dfe[#dfe + 1] = { 8 + i, 0.6, ONE, SAW, 1, 0, 0, 0.5 + i * 0.1 } end
	for i = 0, 7 do dfe[#dfe + 1] = { 12 + i * 0.5, 0.35, ONE, SAW, 1, 0, i, 1.0 } end
	add_pattern("Drop Fill", { df, df, { { 0, 14, K, -1, 0, 0, 0, 0, 1, 1.0 } }, dfe })

	-- 20. Wow Chords: falling vowels on the beat, with a triplet answer
	local ww = { { 0, 4, ONE, SIN, 0, 2 }, { 4, 3.5, ONE, SIN, 0, 2 }, { 10, 2.5, ONE, SIN, 1, 2 }, { 13, 2.5, ONE, SIN, 1, 1 } }
	local ww2 = { { 0, 4, ONE, SIN, 0, 2 }, { 4, 3.5, ONE, SIN, 0, 2 }, { 8, T * 0.85, ONE, SAW, 1, 4 }, { 8 + T, T * 0.85, ONE, SAW, 1, 4 }, { 8 + 2 * T, T * 0.85, ONE, SAW, 1, 4, 0, 0.5 }, { 8 + 3 * T, T * 0.85, ONE, SAW, 1, 4, 0, 0.7 }, { 8 + 4 * T, T * 0.85, ONE, SAW, 1, 4, 7, 0.9 }, { 8 + 5 * T, T * 0.8, ONE, SAW, 1, 4, 12, 1.0 } }
	add_pattern("Wow Chords", { ww, ww, ww, ww2 })
end

local function pattern_scalepoints()
	local t = {}
	for i = 1, #PATS do t[PATS[i].name] = i - 1 end
	return t
end

function dsp_params()
	return {
		{ ["type"] = "input", name = "Wobble Depth",     min = 0.0,  max = 1.0,   default = 0.80 }, -- 1
		{ ["type"] = "input", name = "Wobble Rate",      min = 0,    max = 7,     default = 3, integer = true, scalepoints = {
			["1/1"] = 0, ["1/2"] = 1, ["1/4"] = 2, ["1/8"] = 3, ["1/8T"] = 4, ["1/16"] = 5, ["1/16T"] = 6, ["1/32"] = 7
		}}, -- 2
		{ ["type"] = "input", name = "Wobble Resonance", min = 0.0,  max = 1.0,   default = 0.50 }, -- 3
		{ ["type"] = "input", name = "Formant Growl",    min = 0.0,  max = 1.0,   default = 0.45 }, -- 4
		{ ["type"] = "input", name = "Vowel Morph",      min = 0.0,  max = 1.0,   default = 0.40 }, -- 5
		{ ["type"] = "input", name = "Pre-Grit / Crunch",min = 0.0,  max = 1.0,   default = 0.40 }, -- 6
		{ ["type"] = "input", name = "Metallic Comb",    min = 0.0,  max = 1.0,   default = 0.00 }, -- 7
		{ ["type"] = "input", name = "Phase Disperser",  min = 0.0,  max = 1.0,   default = 0.00 }, -- 8
		{ ["type"] = "input", name = "OTT Squash",       min = 0.0,  max = 1.0,   default = 0.50 }, -- 9
		{ ["type"] = "input", name = "Half-Time Pump",   min = 0.0,  max = 1.0,   default = 0.45 }, -- 10
		{ ["type"] = "input", name = "Dubstep Chop",     min = 0.0,  max = 1.0,   default = 0.00 }, -- 11
		{ ["type"] = "input", name = "Dub Throw Delay",  min = 0.0,  max = 1.0,   default = 0.14 }, -- 12
		{ ["type"] = "input", name = "Cavern Reverb",    min = 0.0,  max = 1.0,   default = 0.00 }, -- 13
		{ ["type"] = "input", name = "Hyper Width",      min = 0.0,  max = 1.0,   default = 0.35 }, -- 14
		{ ["type"] = "input", name = "Sub Weight",       min = 0.0,  max = 1.0,   default = 0.50 }, -- 15
		{ ["type"] = "input", name = "Dry/Wet Mix",      min = 0.0,  max = 1.0,   default = 1.00 }, -- 16
		{ ["type"] = "input", name = "Sub Split Hz",     min = 70.0, max = 200.0, default = 105.0, unit = "Hz" }, -- 17
		{ ["type"] = "input", name = "Apply To",         min = 0,    max = 2,     default = 2, integer = true, scalepoints = {
			["Full Track"] = 0, ["Bass + Sides"] = 1, ["Bass Only"] = 2
		}}, -- 18
		{ ["type"] = "input", name = "Wobble Shape",     min = 0,    max = 3,     default = 1, integer = true, scalepoints = {
			["Sine"] = 0, ["Saw Down"] = 1, ["Ramp Up"] = 2, ["Square"] = 3
		}}, -- 19
		{ ["type"] = "input", name = "Grit Mode",        min = 0,    max = 3,     default = 0, integer = true, scalepoints = {
			["Tube Growl"] = 0, ["Wavefold"] = 1, ["Hard Clip"] = 2, ["Bitcrush"] = 3
		}}, -- 20
		{ ["type"] = "input", name = "Comb Pitch Hz",    min = 40.0, max = 420.0, default = 40.0, unit = "Hz" }, -- 21 (below 50 = follow the bass note)
		{ ["type"] = "input", name = "Pump Rate",        min = 0,    max = 2,     default = 0, integer = true, scalepoints = {
			["Half-Time 1/2"] = 0, ["4-on-Floor 1/4"] = 1, ["Double-Time 1/8"] = 2
		}}, -- 22
		{ ["type"] = "input", name = "Chop Division",    min = 0,    max = 3,     default = 2, integer = true, scalepoints = {
			["1/8"] = 0, ["1/8T"] = 1, ["1/16"] = 2, ["1/32"] = 3
		}}, -- 23
		{ ["type"] = "input", name = "Delay Division",   min = 0,    max = 3,     default = 1, integer = true, scalepoints = {
			["1/8"] = 0, ["3/16"] = 1, ["1/4"] = 2, ["1/8T"] = 3
		}}, -- 24
		{ ["type"] = "input", name = "Delay Feedback",   min = 0.0,  max = 0.85,  default = 0.42 }, -- 25
		{ ["type"] = "input", name = "Host BPM",         min = 20.0, max = 999.0, default = 140.0, unit = "BPM" }, -- 26
		{ ["type"] = "input", name = "Pattern On",       min = 0,    max = 1,     default = 1, toggled = true }, -- 27
		{ ["type"] = "input", name = "Fill Push",        min = 0.0,  max = 1.0,   default = 0.80 }, -- 28
		{ ["type"] = "input", name = "Gate Depth",       min = 0.0,  max = 1.0,   default = 0.70 }, -- 29
		{ ["type"] = "input", name = "Tempo Feel",       min = 0,    max = 3,     default = 0, integer = true, scalepoints = {
			["Auto"] = 0, ["Half"] = 1, ["Normal"] = 2, ["Double"] = 3
		}}, -- 30
		{ ["type"] = "input", name = "Pattern",          min = 0,    max = #PATS - 1, default = 1, integer = true, scalepoints = pattern_scalepoints() }, -- 31
		{ ["type"] = "input", name = "Harmonics",        min = 0.0,  max = 1.0,   default = 0.60 }, -- 32
		{ ["type"] = "input", name = "Voice B Vowel",    min = 0.0,  max = 1.0,   default = 0.80 }, -- 33
		{ ["type"] = "input", name = "Voice B Tone",     min = 0.0,  max = 1.0,   default = 0.50 }, -- 34
		{ ["type"] = "input", name = "Voice B Filter",   min = 0,    max = 3,     default = 2, integer = true, scalepoints = {
			["Same"] = 0, ["Low-Pass 24"] = 1, ["Band-Pass"] = 2, ["Notch Phaser"] = 3
		}}, -- 35
		{ ["type"] = "input", name = "Filter Mode",      min = 0,    max = 2,     default = 0, integer = true, scalepoints = {
			["Low-Pass 24"] = 0, ["Band-Pass"] = 1, ["Notch Phaser"] = 2
		}}, -- 36
		{ ["type"] = "input", name = "Replace Bass",     min = 0.0,  max = 1.0,   default = 0.60 }, -- 37
		{ ["type"] = "input", name = "Growl Level",      min = 0.0,  max = 1.0,   default = 0.50 }, -- 38
		{ ["type"] = "input", name = "Bite",             min = 0.0,  max = 1.0,   default = 0.45 }, -- 39
		{ ["type"] = "input", name = "Vocal Room",       min = 0.0,  max = 1.0,   default = 0.60 }, -- 40
		{ ["type"] = "input", name = "Answer Every",     min = 0,    max = 4,     default = 0, integer = true, scalepoints = {
			["Pattern"] = 0, ["Off"] = 1, ["Half Bar"] = 2, ["Bar"] = 3, ["Two Bars"] = 4
		}}, -- 41
	}
end

local srate = 48000.0
local sin, cos, tan, abs, floor, exp = math.sin, math.cos, math.tan, math.abs, math.floor, math.exp
local PI, TWO_PI = math.pi, 2.0 * math.pi
local CTRL_BLOCK = 32
local blk_left = 0              -- samples still to play in this control block: it runs on across host blocks
local SOLO = (DUB_SOLO == true)

local DIV_CPB   = { 0.25, 0.5, 1.0, 2.0, 3.0, 4.0, 6.0, 8.0 }
local PUMP_MULT = { 0.5, 1.0, 2.0 }
local CHOP_CPB  = { 2.0, 3.0, 4.0, 8.0 }
local DLY_BEATS = { 0.5, 0.75, 1.0, 0.3333333 }
-- vowel path oo -> ah -> eh -> ee (male formants, Peterson & Barney)
local VOW_F1 = { 300.0, 730.0, 530.0, 270.0 }
local VOW_F2 = { 870.0, 1090.0, 1840.0, 2290.0 }

-- Ring sizes are for 48 kHz; dsp_init scales them with the session rate so the throw delay keeps a full
-- second, the comb reaches 40 Hz and the cavern keeps its length at 88.2, 96 and 192 kHz too.
local COMB_MAX = 2048
local DLY_MAX  = 48000
local FDN_MAX  = 4096
local SHM_SIZE = COMB_MAX + DLY_MAX * 2 + FDN_MAX * 2
local cmem     = nil

local comb_b, dly_l, dly_r, fdn_b1, fdn_b2 = nil, nil, nil, nil, nil
local comb_idx, dly_idx, fdn_p1, fdn_p2 = 1, 1, 1, 1
local fdn_l1, fdn_l2 = 1327, 1789
local cav_tog = false

local beat_phase = 0.0
local prev_g, prev_side_g, prev_low_g = 0.0, 1.0, 1.0

-- Flat scalar state (no allocation in the audio loop)
--  1-4   LR2 crossover L/R         5-8   sub split L/R          9-12  wobble filter (2 stages)
--  13-16 formant F1, F2            17-18 growl high-pass        19-20 mud scoop
--  21-24 vocal detector / notch    25-28 ceiling low-pass       29-30 transient fast / slow
--  31 bass envelope   32 rectifier DC   36 delay damping   37 widener
--  38-39 side wobble  40-41 low wobble L   45-46 low wobble R   43 vocal env   44 drum hit
--  47-48, 53-54 pitch-tracker low-pass   57 previous tracker sample   58 samples since crossing
--  59 last period   60 smoothed Hz   61 target Hz   62-64 osc phases   65 pitch confidence
--  66 bass presence   67 sub level   68 sub sine phase   69-70 OTT split   71-72 OTT envelopes
--  73 tracker armed   74 tracker peak   75 FM feedback   76 fill smooth   77 lfo smooth
--  78 gate smooth   79 note decay env   80 current note   81 note counter   82 last lfo phase
--  83-84 OTT gains   85 sample-hold counter   86 sample-hold value   87 low-gate smooth
--  88-91 high-band phase match   92 limiter gain
--  103-110 vocal room: growl / song voice band, envelopes, depth   111-116 air band
--  117-118 high-band wobble R   119-120 post-filter DC blocker   121-124 post-clip DC blockers L/R
--  125-130 cavern reverb half-rate prev/curr/in state   131-134 output safety DC blockers L/R
--  137-155 loudness match: detector filters, sums, input / output loudness, gain   156-159 the input's own peak
local NST = 159
local st = {}
for i = 1, NST do st[i] = 0.0 end
local dz = {}
for i = 1, 16 do dz[i] = 0.0 end
local P = {}
local C = {}
local KSR = {}

-- Bass-note tracker: YIN on the low-passed, decimated bass band (robust on full mixes)
local YN, YW = 160, 96
local Y = { buf = {}, d = {}, h = {}, hf = {}, w = 1, cnt = 0, dec = 32, hop = 24, lmin = 13, lmax = 50, cand = 55.0, run = 0 }
for i = 1, YN * 2 do Y.buf[i] = 0.0 end
for i = 1, 64 do Y.d[i] = 1.0 end
Y.hc = {}
for i = 1, 12 do Y.h[i] = 0.0; Y.hf[i] = 0.0; Y.hc[i] = 0.0 end

local function track_pitch()
	local buf, d = Y.buf, Y.d
	local lmin, lmax = Y.lmin, Y.lmax
	local base = Y.w + YN - (YW + lmax)
	local e = 0.0
	for j = 1, YW do local x = buf[base + j]; e = e + x * x end
	Y.lastd = -1.0
	if e < YW * 4.0e-6 then Y.run = 0; return end
	local run = 0.0
	for tau = 1, lmax do
		local sum = 0.0
		for j = base + 1, base + YW do
			local df = buf[j] - buf[j + tau]
			sum = sum + df * df
		end
		run = run + sum
		d[tau] = (run > 1.0e-12) and (sum * tau / run) or 1.0
	end
	d[lmax + 1] = 1.0
	local best = 0
	for tau = lmin, lmax - 1 do
		if d[tau] < 0.12 and d[tau] <= d[tau + 1] then best = tau; break end
	end
	if best == 0 then
		local bv = 0.25
		for tau = lmin, lmax - 1 do
			if d[tau] < bv then bv = d[tau]; best = tau end
		end
	end
	if best == 0 then
		local bv = 9.0
		for tau = lmin, lmax - 1 do if d[tau] < bv then bv = d[tau] end end
		Y.lastd = bv; Y.run = 0; return
	end
	local a, b, c = d[best - 1], d[best], d[best + 1]
	local den = a - 2.0 * b + c
	local tq = best
	if den > 1.0e-9 then tq = best + 0.5 * (a - c) / den end
	Y.lastd = b
	local hz = (srate / Y.dec) / tq
	while hz > 98.0 do hz = hz * 0.5 end
	while hz < 30.0 do hz = hz * 2.0 end
	local r = hz / Y.cand
	if r > 0.972 and r < 1.029 then
		Y.run = Y.run + 1
		Y.cand = Y.cand + 0.4 * (hz - Y.cand)
	else
		Y.cand = hz
		Y.run = 1
	end
	if Y.run >= 2 then
		-- key-note histogram: the bass note the song sits on most (about 20 s of memory)
		local lg = math.log(Y.cand / 55.0) * 17.3123405
		local k = floor(lg + 0.5) % 12 + 1
		local h, hf = Y.h, Y.hf
		-- fold by note name (C#1..C2), so a note that sits near an octave edge never flips octave
		local cen = 55.0 * 2.0 ^ (floor(lg + 0.5) / 12.0)
		local fz = Y.cand
		while cen >= 67.32 do cen = cen * 0.5; fz = fz * 0.5 end
		while cen < 33.66 do cen = cen * 2.0; fz = fz * 2.0 end
		local bi, bv = 1, -1.0
		for i = 1, 12 do
			h[i] = h[i] * 0.9988
			if i == k then
				h[i] = h[i] + 1.0
				if hf[i] <= 0.0 or abs(hf[i] - fz) > 0.2 * fz then hf[i] = fz else hf[i] = hf[i] + 0.08 * (fz - hf[i]) end
			end
			if h[i] > bv then bv = h[i]; bi = i end
		end
		-- stay on the current key note unless another is clearly ahead
		local cur = st[98]
		if cur < 1.0 or h[bi] > h[cur] * 1.25 + 2.0 then st[98] = bi; cur = bi end
		st[97] = hf[cur]
	end
	local rc = Y.cand / st[61]
	if Y.run >= ((rc > 0.966 and rc < 1.035) and 2 or 5) then
		st[61] = Y.cand
		st[65] = 1.0
	end
end

local function reset_state()
	for i = 1, NST do st[i] = 0.0 end
	for i = 1, 16 do dz[i] = 0.0 end
	st[31] = 0.05
	st[60], st[61] = 55.0, 55.0
	st[77] = 0.5
	st[83], st[84] = 1.0, 1.0
	st[87] = 1.0
	st[92] = 1.0
	st[99] = 1.0
	st[154], st[155] = 1.0, 1.0
	st[95] = 0.18
	for i = 1, YN * 2 do Y.buf[i] = 0.0 end
	Y.w, Y.cnt, Y.cand, Y.run = 1, 0, 55.0, 0
	for i = 1, 12 do Y.h[i] = 0.0; Y.hf[i] = 0.0; Y.hc[i] = 0.0 end
	beat_phase = 0.0
	prev_g, prev_side_g, prev_low_g = 0.0, 1.0, 1.0
	blk_left = 0
end

function dsp_init(rate)
	srate = (rate and rate > 8000) and rate or 48000.0
	local r48 = 48000.0 / srate
	local function sra(c) return 1.0 - (1.0 - c) ^ r48 end
	KSR.dc_r       = exp(-TWO_PI * 15.0 / srate)
	KSR.dc_out_r   = exp(-TWO_PI * 10.0 / srate)
	KSR.dly_lp     = sra(0.22)
	local gw       = tan(PI * 3970.48 / srate)
	KSR.wid_a      = (1.0 - gw) / (1.0 + gw)
	KSR.env_slow   = sra(0.0010)
	KSR.tr_fast    = sra(0.012)
	KSR.tr_slow    = sra(0.00018)
	KSR.hit_att    = sra(0.09)
	KSR.hit_rel    = sra(0.0032)
	KSR.vox_att    = sra(0.008)
	KSR.vox_rel    = sra(0.0006)
	KSR.bass_att   = sra(0.018)
	KSR.bass_rel   = sra(0.0006)
	KSR.pres_att   = sra(0.01)
	KSR.pres_rel   = sra(0.00012)
	KSR.conf_dec   = 0.99986 ^ r48
	KSR.rect_dc    = sra(0.002)
	KSR.crush_sr   = srate / 48000.0
	KSR.agc_sm     = sra(0.000025)
	KSR.ott_att    = sra(0.02)
	KSR.ott_rel    = sra(0.0006)
	KSR.room_slow  = sra(0.00002)
	KSR.room_datt  = sra(0.01)
	KSR.room_drel  = sra(0.0008)
	KSR.sub_att    = sra(0.01)
	KSR.sub_rel    = sra(0.0003)
	KSR.rpl_sm     = sra(0.004)
	KSR.lim1_att   = sra(0.5)
	KSR.lim1_rel   = sra(0.0012)
	KSR.lim2_att   = sra(0.45)
	KSR.lim2_rel   = sra(0.0005)
	KSR.lim2_hold  = floor(srate * 0.080 + 0.5)
	-- loudness match: detectors run on every fourth sample (38 Hz high-pass twice, +4 dB above about 1.5 kHz, as in LUFS)
	KSR.lm_hp      = 1.0 - exp(-TWO_PI * 38.135 * 4.0 / srate)
	KSR.lm_sh      = 1.0 - exp(-TWO_PI * 1500.0 * 4.0 / srate)
	KSR.lm_fall    = sra(0.005)
	KSR.lm_rise    = sra(0.0004)
	Y.dec = floor(srate / 1500.0 + 0.5)
	local rs = math.ceil(srate / 48000.0 - 1e-9); if rs < 1 then rs = 1 end
	COMB_MAX = 2048 * rs
	DLY_MAX  = 48000 * rs
	FDN_MAX  = 4096 * rs
	fdn_l1 = floor(srate * 0.0279)
	fdn_l2 = floor(srate * 0.0373)
	if fdn_l1 >= FDN_MAX then fdn_l1 = FDN_MAX - 8 end
	if fdn_l2 >= FDN_MAX then fdn_l2 = FDN_MAX - 8 end
	local need = COMB_MAX + DLY_MAX * 2 + FDN_MAX * 2
	if not cmem or need ~= SHM_SIZE then SHM_SIZE = need; cmem = ARDOUR.DSP.DspShm(SHM_SIZE) end
	cmem:clear()
	local o = 0
	comb_b = cmem:to_float(o):array(); o = o + COMB_MAX
	dly_l  = cmem:to_float(o):array(); o = o + DLY_MAX
	dly_r  = cmem:to_float(o):array(); o = o + DLY_MAX
	fdn_b1 = cmem:to_float(o):array(); o = o + FDN_MAX
	fdn_b2 = cmem:to_float(o):array()
	comb_idx, dly_idx, fdn_p1, fdn_p2 = 1, 1, 1, 1
	cav_tog = false
	reset_state()
end

local function clamp(x, lo, hi)
	if x ~= x or x < lo then return lo elseif x > hi then return hi else return x end
end

local function soft_tanh(x)
	if x > 3.0 then return 1.0 elseif x < -3.0 then return -1.0 end
	local x2 = x * x
	return x * (27.0 + x2) / (27.0 + 9.0 * x2)
end
local BIAS0 = soft_tanh(0.20)

local function svf_coeff(fc, k)
	local g = tan(PI * clamp(fc, 25.0, srate * 0.42) / srate)
	local a1 = 1.0 / (1.0 + g * (g + k))
	return a1, g * a1, g * g * a1
end

-- band-limited step correction for saw / square edges
local function read_params(ctrl)
	P.wobble    = clamp(ctrl[1]  or 0.80, 0.0, 1.0)
	P.wob_rate  = clamp(floor((ctrl[2] or 3) + 0.5), 0, 7) + 1
	P.wob_res   = clamp(ctrl[3]  or 0.50, 0.0, 1.0)
	P.formant   = clamp(ctrl[4]  or 0.45, 0.0, 1.0)
	P.vowel     = clamp(ctrl[5]  or 0.40, 0.0, 1.0)
	P.grit      = clamp(ctrl[6]  or 0.40, 0.0, 1.0)
	P.comb_m    = clamp(ctrl[7]  or 0.00, 0.0, 1.0)
	P.disp_m    = clamp(ctrl[8]  or 0.00, 0.0, 1.0)
	P.ott_m     = clamp(ctrl[9]  or 0.50, 0.0, 1.0)
	P.pump_amt  = clamp(ctrl[10] or 0.45, 0.0, 1.0)
	P.chop_m    = clamp(ctrl[11] or 0.00, 0.0, 1.0)
	P.dly_m     = clamp(ctrl[12] or 0.14, 0.0, 1.0)
	P.cav_m     = clamp(ctrl[13] or 0.00, 0.0, 1.0)
	P.wid_m     = clamp(ctrl[14] or 0.35, 0.0, 1.0)
	P.sub_wt    = clamp(ctrl[15] or 0.50, 0.0, 1.0)
	P.mix_wet   = clamp(ctrl[16] or 1.00, 0.0, 1.0)
	P.sub_hz    = clamp(ctrl[17] or 105.0, 70.0, 200.0)
	P.apply_to  = clamp(floor((ctrl[18] or 2) + 0.5), 0, 2)
	P.wob_shape = clamp(floor((ctrl[19] or 1) + 0.5), 0, 3)
	P.grit_mode = clamp(floor((ctrl[20] or 0) + 0.5), 0, 3)
	P.comb_hz   = clamp(ctrl[21] or 40.0, 40.0, 420.0)
	P.pump_ri   = clamp(floor((ctrl[22] or 0) + 0.5), 0, 2) + 1
	P.chop_di   = clamp(floor((ctrl[23] or 2) + 0.5), 0, 3) + 1
	P.dly_di    = clamp(floor((ctrl[24] or 1) + 0.5), 0, 3) + 1
	P.dly_fb    = clamp(ctrl[25] or 0.42, 0.0, 0.85)
	P.bpm       = clamp(ctrl[26] or 140.0, 20.0, 999.0)
	P.auto_on   = (ctrl[27] or 1) >= 0.5
	P.push      = clamp(ctrl[28] or 0.80, 0.0, 1.0)
	P.gate_d    = clamp(ctrl[29] or 0.70, 0.0, 1.0)
	P.feel      = clamp(floor((ctrl[30] or 0) + 0.5), 0, 3)
	P.pattern   = clamp(floor((ctrl[31] or 1) + 0.5), 0, #PATS - 1) + 1
	P.harm      = clamp(ctrl[32] or 0.60, 0.0, 1.0)
	P.b_vowel   = clamp(ctrl[33] or 0.80, 0.0, 1.0)
	P.b_tone    = clamp(ctrl[34] or 0.50, 0.0, 1.0)
	P.b_filt    = clamp(floor((ctrl[35] or 2) + 0.5), 0, 3)
	P.filt      = clamp(floor((ctrl[36] or 0) + 0.5), 0, 2)
	P.replace   = clamp(ctrl[37] or 0.60, 0.0, 1.0)
	P.level     = clamp(ctrl[38] or 0.50, 0.0, 1.0)
	P.bite      = clamp(ctrl[39] or 0.45, 0.0, 1.0)
	P.room      = clamp(ctrl[40] or 0.60, 0.0, 1.0)
	P.answer    = clamp(floor((ctrl[41] or 0) + 0.5), 0, 4)
	C.room_r    = 10.0 ^ (-P.room * 14.0 / 20.0)
	C.room_rh   = 10.0 ^ (-P.room * 24.0 / 20.0)
	C.air_a     = 1.0 - exp(-TWO_PI * 4500.0 / srate)
	C.ra1, C.ra2, C.ra3 = svf_coeff(2000.0, 1.4)    -- vocal room: wide voice band
	if time ~= nil then
		if time.tempo ~= nil and time.tempo >= 20.0 and time.tempo <= 999.0 then P.bpm = time.tempo end
		if time.beat ~= nil and time.beat_end ~= nil and time.beat_end > time.beat then beat_phase = time.beat end
	end
	-- Tempo feel: keep the pattern in the 98-196 BPM range a dubstep drop lives in
	if P.feel == 1 then C.feel = 0.5 elseif P.feel == 2 then C.feel = 1.0 elseif P.feel == 3 then C.feel = 2.0
	elseif P.bpm < 98.0 then C.feel = 2.0 elseif P.bpm >= 196.0 then C.feel = 0.5 else C.feel = 1.0 end

	C.ba1, C.ba2, C.ba3 = svf_coeff(380.0, 2.0)     -- LR2 crossover: bass below, vocals and snare above
	C.sa1, C.sa2, C.sa3 = svf_coeff(P.sub_hz, 2.0)  -- LR2 mono sub split
	do
		local g = tan(PI * P.sub_hz / srate)
		C.apa = (g - 1.0) / (g + 1.0)
	end
	C.ha1, C.ha2, C.ha3 = svf_coeff(95.0, 1.4142)   -- growl high-pass (the sub has its own path)
	C.va1, C.va2, C.va3 = svf_coeff(1750.0, 0.90)   -- vocal detector / notch
	C.pa1, C.pa2, C.pa3 = svf_coeff(245.0, 1.15)    -- mud scoop
	C.ta1, C.ta2, C.ta3 = svf_coeff(130.0, 1.4142)  -- pitch-tracker low-pass
	C.oa1, C.oa2, C.oa3 = svf_coeff(1100.0, 1.4142) -- OTT band split
	C.dly_d  = floor(clamp((60.0 / P.bpm) * DLY_BEATS[P.dly_di] * srate, 64.0, DLY_MAX - 4.0))
	C.cav_fb = 0.68 + P.cav_m * 0.18
	-- Disperser: a chain of identical 2nd-order allpasses around 420 Hz
	C.dn = (P.disp_m > 0.02) and (2 + floor(P.disp_m * 6.0 + 0.5)) or 0
	if C.dn > 0 then
		local w0 = TWO_PI * 420.0 / srate
		local al = sin(w0) / (2.0 * (0.6 + P.disp_m * 1.8))
		local a0 = 1.0 + al
		C.db0 = (1.0 - al) / a0
		C.db1 = -2.0 * cos(w0) / a0
	end
	C.trim = 1.0 - 0.10 * P.mix_wet
	C.level = (P.level <= 0.001) and 0.0 or (0.35 * (5.6 ^ P.level) * clamp(P.level / 0.05, 0.0, 1.0)) -- 0 at 0; 0.35 .. 1.96 above 0.05, 0.83 at the centre
end

local function eval_block(blk)
	local bs = (blk / 32.0) * (48000.0 / srate)
	-- the nudge keeps a step that starts exactly on this sample from flipping with the host's rounding
	local bp = (beat_phase + 1e-9) * C.feel
	local w = P.wobble * P.mix_wet
	local rate_i, shape, voice, vow_mode, pit = P.wob_rate, P.wob_shape, 0, 0, 0
	local fill_tgt, gate_tgt, u, lfo_ph = 0.0, 1.0, 0.0, 0.0
	local note_on = false

	if P.auto_on then
		local PT = PATS[P.pattern]
		local pos16 = (bp * 4.0) % PT.len
		local i = st[80]
		local ppos, pdur = PT.pos, PT.dur
		if not (i >= 1 and i <= PT.n and pos16 >= ppos[i] and pos16 < ppos[i] + pdur[i]) then
			i = 0
			for j = 1, PT.n do
				if pos16 >= ppos[j] and pos16 < ppos[j] + pdur[j] then i = j; break end
			end
		end
		if i == 0 then
			gate_tgt = 0.0
			lfo_ph = st[82]
			rate_i = -2
		else
			if i ~= st[80] then note_on = true end
			u = (pos16 - ppos[i]) / pdur[i]
			fill_tgt = PT.fill[i] * (0.35 + 0.65 * P.push)
			local r = PT.rate[i]
			if r < 0 then
				r = P.wob_rate
			elseif r > 0 and PT.fill[i] > 0.45 then
				if P.push > 0.75 and r < 8 then r = r + 1 elseif P.push < 0.25 and r > 1 then r = r - 1 end
			end
			if r == 0 then lfo_ph = u else lfo_ph = ((pos16 - ppos[i]) * 0.25 * DIV_CPB[r]) % 1.0 end
			rate_i = r
			if PT.shape[i] >= 0 then shape = PT.shape[i] end
			voice, vow_mode, pit = PT.voice[i], PT.vow[i], PT.pit[i]
			gate_tgt = (u < PT.gl[i]) and PT.lvl[i] or 0.0
		end
		st[80] = i
	else
		lfo_ph = (bp * DIV_CPB[rate_i]) % 1.0
		st[80] = 0
	end
	st[82] = lfo_ph
	if note_on then
		st[79] = 1.0
		st[81] = st[81] + 1.0
	end
	st[79] = st[79] * C.decay
	local fill_sm = st[76] + (1.0 - 0.82 ^ bs) * (fill_tgt - st[76])
	st[76] = fill_sm

	local raw_lfo
	if shape == 0 then
		raw_lfo = 0.5 - 0.5 * cos(TWO_PI * lfo_ph)
	elseif shape == 1 then
		raw_lfo = (lfo_ph < 0.08) and (0.5 - 0.5 * cos(PI * (lfo_ph * 12.5))) or (((1.0 - lfo_ph) * 1.087) ^ 1.85)
	elseif shape == 2 then
		raw_lfo = (lfo_ph > 0.92) and (0.5 + 0.5 * cos(PI * ((lfo_ph - 0.92) * 12.5))) or ((lfo_ph * 1.087) ^ 1.55)
	elseif shape == 3 then
		if lfo_ph < 0.06 then raw_lfo = lfo_ph * 16.667
		elseif lfo_ph < 0.44 then raw_lfo = 1.0
		elseif lfo_ph < 0.50 then raw_lfo = 1.0 - (lfo_ph - 0.44) * 16.667
		else raw_lfo = 0.0 end
	else
		raw_lfo = 1.0
	end
	local lfo = st[77] + (1.0 - 0.76 ^ bs) * (raw_lfo - st[77])
	st[77] = lfo

	-- Voice A / B
	-- Call and response: the pattern's own answers, or a forced answer every half bar / bar / two bars
	if P.answer == 1 then
		voice = 0
	elseif P.answer >= 2 then
		local span = (P.answer == 2) and 2.0 or ((P.answer == 3) and 4.0 or 8.0)
		voice = ((floor(bp / span) % 2) == 1) and 1 or 0
	end
	local tone, vbase, fmode = 0.0, P.vowel, P.filt
	if voice == 1 then
		tone = P.b_tone
		vbase = P.b_vowel
		if P.b_filt > 0 then fmode = P.b_filt - 1 end
	end
	if pit ~= 0 then tone = clamp(tone + 0.40, 0.0, 1.0) end -- accented notes get brighter; the pitch is never changed
	C.tone = tone
	C.filt = fmode
	C.wsp = (voice == 1) and 1.7 or 0.6
	local f = (st[97] > 20.0) and st[97] or 55.0 -- the song's key note: only tunes the comb resonators

	-- Wobble filter: fully open with no wobble, sweeping 160 Hz .. top at full depth
	local top = 3200.0 * (4.0 ^ clamp(P.bite + tone * 0.35, 0.0, 1.0)) * (1.0 + fill_sm * 0.35)
	local pos = 1.0 - w + w * lfo
	local wob_fc = 300.0 * ((top / 300.0) ^ pos)
	local kq = 1.10 - P.wob_res * 0.78
	C.wa1, C.wa2, C.wa3 = svf_coeff(wob_fc, kq)
	C.wk = kq
	C.bp_mix = 0.35 + P.wob_res * 0.75 + fill_sm * 0.30
	if fmode == 2 then
		C.xa1, C.xa2, C.xa3 = svf_coeff(wob_fc * 2.9, kq)
	end

	-- Vowel formants
	local vpos
	if vow_mode == 1 then vpos = 0.04 + 0.94 * u
	elseif vow_mode == 2 then vpos = 0.98 - 0.94 * u
	elseif vow_mode == 3 then
		local hsh = sin(st[81] * 127.1 + 311.7) * 43758.5453
		vpos = hsh - floor(hsh)
	elseif vow_mode == 4 then vpos = ((st[81] % 2.0) < 1.0) and vbase or (1.0 - vbase)
	else vpos = vbase + (lfo - 0.5) * 0.75 * w end
	vpos = clamp(vpos, 0.0, 1.0) * 2.9999
	local vi = floor(vpos)
	local vf = vpos - vi
	local f1 = VOW_F1[vi + 1] + (VOW_F1[vi + 2] - VOW_F1[vi + 1]) * vf
	local f2 = VOW_F2[vi + 1] + (VOW_F2[vi + 2] - VOW_F2[vi + 1]) * vf
	C.fa1, C.fa2, C.fa3 = svf_coeff(f1, 0.42)
	C.ga1, C.ga2, C.ga3 = svf_coeff(f2, 0.30)

	-- Ceiling
	C.ca1, C.ca2, C.ca3 = svf_coeff(5000.0 * (3.5 ^ clamp(P.bite + tone * 0.4, 0.0, 1.0)), 1.4142)

	-- Comb: follow the bass note (4th harmonic region) or a fixed pitch
	local chz = P.comb_hz
	if chz < 50.0 then
		chz = f * 2.0
		if chz < 130.0 then chz = chz * 2.0 end
		if chz > 300.0 then chz = chz * 0.5 end
	end
	C.comb_d = clamp(srate / (chz * (1.0 + fill_sm * 0.12)), 12.0, COMB_MAX - 4.0)
	C.cfb = 0.30 + P.comb_m * 0.52
	C.cmix = P.comb_m * P.mix_wet * (0.55 + 0.45 * fill_sm + tone * 0.3)

	-- Drive
	C.drive = (1.6 + P.grit * 3.6) * (1.0 + tone * 0.6)
	C.post = 1.0 + P.grit * 5.0 * (1.0 + tone * 0.5)
	C.post_g = 0.42 / soft_tanh(0.6 * C.post)

	-- Half-time pump
	local duck = 1.0
	local eff_pump = P.pump_amt * P.mix_wet
	if eff_pump > 0.01 then
		local pp = (bp * PUMP_MULT[P.pump_ri]) % 1.0
		local uu = clamp((pp - 0.035) * 3.4, 0.0, 1.0)
		local env = (pp < 0.035) and (0.5 + 0.5 * cos(PI * (pp * 28.57))) or (uu * uu)
		duck = (1.0 - eff_pump * 0.90) + (eff_pump * 0.90) * env
	end

	local chop_g = 1.0
	if P.chop_m > 0.02 then
		local cph = (bp * CHOP_CPB[P.chop_di]) % 1.0
		chop_g = (cph < (0.55 - P.chop_m * 0.20)) and 1.0 or (1.0 - P.chop_m * P.mix_wet * 0.90)
	end

	-- Low band (the song's own bass) wobble
	local m_fc = 85.0 * (8.5 ^ pos)
	C.mwa1, C.mwa2, C.mwa3 = svf_coeff(m_fc, 1.15 - P.wob_res * 0.52)
	C.mbp = 0.30 + P.wob_res * 0.40
	local s_fc = 240.0 * (19.0 ^ pos)
	C.swa1, C.swa2, C.swa3 = svf_coeff(s_fc, 1.15 - P.wob_res * 0.60)

	-- Gains
	local gs = st[78]
	gs = gs + ((gate_tgt > gs) and (1.0 - 0.70 ^ bs) or (1.0 - 0.90 ^ bs)) * (gate_tgt - gs)
	st[78] = gs
	local am = 0.50 * w
	local tgt_g = gs * duck * chop_g * ((1.0 - am) + am * lfo) * (1.0 + fill_sm * 0.25) * (1.0 + tone * 0.5) * C.level * P.mix_wet
	local low_gate = 1.0 - P.gate_d * 0.55 * P.mix_wet * (1.0 - gs)
	local lg = st[87] + (1.0 - 0.70 ^ bs) * (low_gate - st[87])
	st[87] = lg
	local tgt_low = lg * (0.40 + 0.60 * duck) * chop_g
	local tgt_side = (P.apply_to == 2) and 1.0 or ((1.0 - w * 0.40 * (1.0 - lfo)) * (0.45 + 0.55 * duck) * chop_g)
	C.mid_g = (1.0 - eff_pump * 0.08 * (1.0 - duck)) * (1.0 - P.chop_m * P.mix_wet * 0.55 * (1.0 - chop_g))

	C.agc = clamp(0.22 / (st[95] + 0.02), 0.4, 4.0)

	-- Loudness match (2 s): the effect plays 1.5 dB under what came in, never over it. In silence the gain stays where it is.
	local lm_a = 1.0 - exp(-blk / (srate * 2.0))
	st[152] = st[152] + lm_a * (st[150] - st[152])
	st[153] = st[153] + lm_a * (st[151] - st[153])
	st[150], st[151] = 0.0, 0.0
	if st[152] > 1.0e-7 and st[153] > 1.0e-9 then st[155] = clamp((0.708 * st[152] / st[153]) ^ 0.5, 0.05, 1.41) end
	-- the input's own peak over the last 2 to 4 s is the ceiling; a silent stretch does not lower it (echoes ring on)
	st[158] = st[158] + blk
	if st[158] >= srate * 2.0 and st[156] > 0.001 then st[157] = st[156]; st[156] = 0.0; st[158] = 0.0 end

	-- OTT gains (upward and downward toward a target level)
	if P.ott_m > 0.02 then
		local e = 0.70 * P.ott_m
		local glo = clamp((0.30 / (st[71] + 0.004)) ^ e, 0.4, 4.0)
		local ghi = clamp((0.26 / (st[72] + 0.003)) ^ e, 0.4, 8.0) * (1.0 + P.bite * 1.2)
		local ott_sm = 1.0 - 0.75 ^ bs
		st[83] = st[83] + ott_sm * (glo - st[83])
		st[84] = st[84] + ott_sm * (ghi - st[84])
	else
		st[83], st[84] = 1.0, 1.0
	end

	local inv = 1.0 / blk
	C.dg = (tgt_g - prev_g) * inv
	C.dsd = (tgt_side - prev_side_g) * inv
	C.dl = (tgt_low - prev_low_g) * inv
	C.fill_sm = fill_sm
	C.eff_dly = P.dly_m * P.mix_wet * (0.26 + 0.42 * fill_sm)
	C.eff_cav = P.cav_m * P.mix_wet * (0.20 + 0.28 * fill_sm)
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
		for s = 1, n_samples do
			local rl, rr = in_l[s], in_r[s]
			if rl ~= rl or abs(rl) > 1.0e6 then rl = 0.0 end
			if rr ~= rr or abs(rr) > 1.0e6 then rr = 0.0 end
			out_l[s] = rl; out_r[s] = rr
		end
		return
	end

	local bps = P.bpm / (60.0 * srate)
	local do_form = P.formant > 0.02
	local do_comb = P.comb_m > 0.02
	local do_wid  = P.wid_m > 0.02
	local do_dly  = P.dly_m > 0.02
	local do_cav  = P.cav_m > 0.02
	local do_ott  = P.ott_m > 0.02
	local master  = (P.apply_to ~= 0)
	local harm    = P.harm
	local grit, grit_mode, filt = P.grit, P.grit_mode, P.filt
	local form_g  = P.formant * P.mix_wet
	local ott_mix = P.ott_m
	local wob_wet = P.wobble * P.mix_wet * 0.80
	local replace = P.replace * P.mix_wet
	local sub_wt  = P.sub_wt * P.mix_wet
	local dn, db0, db1 = C.dn, C.db0, C.db1
	local min_per, max_per = srate / 230.0, srate / 28.0
	local dc_r, dc_out_r, dly_lp, wid_a = KSR.dc_r, KSR.dc_out_r, KSR.dly_lp, KSR.wid_a
	local lm_hp, lm_sh, lm_fall, lm_rise = KSR.lm_hp, KSR.lm_sh, KSR.lm_fall, KSR.lm_rise
	local pos = 1

	while pos <= n_samples do
		-- the control clock counts samples, not host blocks, so the sound does not depend on the audio block size
		if blk_left == 0 then
			C.decay = exp(-CTRL_BLOCK / (srate * 0.045))
			eval_block(CTRL_BLOCK)
			blk_left = CTRL_BLOCK
		end
		local blk = blk_left
		if blk > n_samples - pos + 1 then blk = n_samples - pos + 1 end
		local blk_end = pos + blk - 1

		local cg, csd, cl = prev_g, prev_side_g, prev_low_g
		local dg, dsd, dl = C.dg, C.dsd, C.dl
		filt = C.filt
		local drive = C.drive
		local v1, v2, v3

		for s = pos, blk_end do
			cg = cg + dg; csd = csd + dsd; cl = cl + dl
			local rl, rr = in_l[s], in_r[s]
			if rl ~= rl or abs(rl) > 1.0e6 then rl = 0.0 end
			if rr ~= rr or abs(rr) > 1.0e6 then rr = 0.0 end

			-- 0. How loud the song itself is here
			local in_pk = abs(rl); if abs(rr) > in_pk then in_pk = abs(rr) end
			if in_pk > st[156] then st[156] = in_pk end
			local lm_on = st[137] < 0.5
			st[137] = lm_on and 3.0 or st[137] - 1.0
			if lm_on then
				st[138] = st[138] + lm_hp * (rl - st[138]); v1 = rl - st[138]
				st[139] = st[139] + lm_hp * (v1 - st[139]); v1 = v1 - st[139]
				st[140] = st[140] + lm_sh * (v1 - st[140]); v1 = v1 + 0.585 * (v1 - st[140])
				st[141] = st[141] + lm_hp * (rr - st[141]); v2 = rr - st[141]
				st[142] = st[142] + lm_hp * (v2 - st[142]); v2 = v2 - st[142]
				st[143] = st[143] + lm_sh * (v2 - st[143]); v2 = v2 + 0.585 * (v2 - st[143])
				st[150] = st[150] + v1 * v1 + v2 * v2
			end

			-- 1. Crossover: bass band below 380 Hz, everything else above
			v3 = rl - st[2]; v1 = C.ba1 * st[1] + C.ba2 * v3; v2 = st[2] + C.ba2 * st[1] + C.ba3 * v3
			st[1] = 2.0 * v1 - st[1]; st[2] = 2.0 * v2 - st[2]
			local bl0 = v2
			local hl0 = -(rl - 2.0 * v1 - v2)
			v3 = rr - st[4]; v1 = C.ba1 * st[3] + C.ba2 * v3; v2 = st[4] + C.ba2 * st[3] + C.ba3 * v3
			st[3] = 2.0 * v1 - st[3]; st[4] = 2.0 * v2 - st[4]
			local br0 = v2
			local hr0 = -(rr - 2.0 * v1 - v2)

			-- Mono sub below the split, low-mids above it
			v3 = bl0 - st[6]; v1 = C.sa1 * st[5] + C.sa2 * v3; v2 = st[6] + C.sa2 * st[5] + C.sa3 * v3
			st[5] = 2.0 * v1 - st[5]; st[6] = 2.0 * v2 - st[6]
			local sub_l = v2
			local lm_l = -(bl0 - 2.0 * v1 - v2)
			v3 = br0 - st[8]; v1 = C.sa1 * st[7] + C.sa2 * v3; v2 = st[8] + C.sa2 * st[7] + C.sa3 * v3
			st[7] = 2.0 * v1 - st[7]; st[8] = 2.0 * v2 - st[8]
			local sub_m = 0.5 * (sub_l + v2)
			local lm_r = -(br0 - 2.0 * v1 - v2)
			-- the sub split turns the low band by a first-order allpass; turn the highs the same way so they still sum flat
			v1 = C.apa * hl0 + st[88] - C.apa * st[89]; st[88] = hl0; st[89] = v1; hl0 = v1
			v1 = C.apa * hr0 + st[90] - C.apa * st[91]; st[90] = hr0; st[91] = v1; hr0 = v1

			-- 2. Kick / snare detector (full-mix modes only)
			local mag = abs(rl) + abs(rr)
			st[30] = st[30] + KSR.env_slow * (mag - st[30])
			local drum_hit = 0.0
			if master then
				st[29] = st[29] + KSR.tr_fast * (mag - st[29])
				st[94] = st[94] + KSR.tr_slow * (mag - st[94])
				local raw_hit = clamp((st[29] - st[94] * 1.45) / (st[94] + 1.0e-4) * 2.4, 0.0, 1.0)
				st[44] = st[44] + ((raw_hit > st[44]) and KSR.hit_att or KSR.hit_rel) * (raw_hit - st[44])
				drum_hit = st[44]
				if drum_hit > 0.30 then st[96] = srate * 0.13 elseif st[96] > 0.0 then st[96] = st[96] - 1.0 end
			end

			-- Vocal activity detector (drives the vocal-band notch on the growl)
			local mid_s = 0.5 * (rl + rr)
			local vox_notch = 0.0
			if master then
				v3 = mid_s - st[22]; v1 = C.va1 * st[21] + C.va2 * v3; v2 = st[22] + C.va2 * st[21] + C.va3 * v3
				st[21] = 2.0 * v1 - st[21]; st[22] = 2.0 * v2 - st[22]
				local vmag = abs(v1)
				st[43] = st[43] + ((vmag > st[43]) and KSR.vox_att or KSR.vox_rel) * (vmag - st[43])
				vox_notch = clamp((st[43] - 0.03) * 6.5, 0.0, 0.88)
			end

			-- 3. Bass follower: envelope, presence and pitch
			local bm = 0.5 * (bl0 + br0)
			local bmag = abs(bm)
			st[31] = st[31] + ((bmag > st[31]) and KSR.bass_att or KSR.bass_rel) * (bmag - st[31])
			local praw = clamp(st[31] * 26.0 - 0.15, 0.0, 1.0)
			st[66] = st[66] + ((praw > st[66]) and KSR.pres_att or KSR.pres_rel) * (praw - st[66])
			local pres = st[66]
			local in_lvl = clamp(st[30] * 0.55, 0.05, 0.48)
			local act = clamp((st[30] - 0.003) * 120.0, 0.0, 1.0)

			v3 = bm - st[48]; v1 = C.ta1 * st[47] + C.ta2 * v3; v2 = st[48] + C.ta2 * st[47] + C.ta3 * v3
			st[47] = 2.0 * v1 - st[47]; st[48] = 2.0 * v2 - st[48]
			v3 = v2 - st[54]; v1 = C.ta1 * st[53] + C.ta2 * v3; v2 = st[54] + C.ta2 * st[53] + C.ta3 * v3
			st[53] = 2.0 * v1 - st[53]; st[54] = 2.0 * v2 - st[54]
			st[58] = st[58] + 1.0
			st[65] = st[65] * KSR.conf_dec
			if st[58] >= Y.dec then
				st[58] = 0.0
				local w = Y.w + 1; if w > YN then w = 1 end
				Y.w = w
				Y.buf[w] = v2; Y.buf[w + YN] = v2
				Y.cnt = Y.cnt + 1
				if Y.cnt >= Y.hop then
					Y.cnt = 0
					if st[96] <= 0.0 then track_pitch() else Y.run = 0; Y.lastd = -2.0 end
					if DUB_DBG then DUB_DBG(Y.cand, Y.run, Y.lastd, drum_hit, st[60], st[43], st[30]) end
				end
			end

			-- 4. Source: the song's own bass, level-matched, with added harmonics (its notes are never changed)
			local agc = clamp(0.38 / (st[31] + 0.018), 0.5, 9.0)
			local nm = bm * agc
			nm = nm + (soft_tanh(nm * (2.0 + harm * 10.0)) * 0.9 - nm) * harm
			local am = abs(nm)
			st[32] = st[32] + KSR.rect_dc * (am - st[32])
			local xm = (nm * 0.85 + (am - st[32]) * (0.68 + grit * 0.45) * (1.0 + C.tone * 0.9)) * clamp(st[31] * 26.0, 0.0, 1.0)

			-- 5. Disperser (allpass chain) before the drive: the liquid "laser whip" on note attacks
			if dn > 0 then
				local j = 1
				for _ = 1, dn do
					local y = db0 * xm + dz[j]
					dz[j] = db1 * (xm - y) + dz[j + 1]
					dz[j + 1] = xm - db0 * y
					xm = y
					j = j + 2
				end
			end

			-- 6. Drive
			if grit_mode == 1 then
				local dr = clamp(xm * drive * 0.80, -3.0, 3.0)
				xm = sin(dr + sin(dr * 2.0) * (0.50 + grit * 0.70)) * 0.86
			elseif grit_mode == 2 then
				xm = clamp(xm * drive * 1.6, -0.82, 0.82) * 1.05
			elseif grit_mode == 3 then
				local div = floor((4.0 + grit * 10.0) * KSR.crush_sr + 0.5)
				if div < 1 then div = 1 end
				st[85] = st[85] + 1.0
				if st[85] >= div then
					st[85] = 0.0
					st[86] = soft_tanh(xm * drive * 1.1)
				end
				xm = soft_tanh(xm * drive) * 0.30 + st[86] * 0.70
			else
				xm = soft_tanh(xm * drive + 0.20) - BIAS0
			end

			-- 7. Growl high-pass and mud scoop
			v3 = xm - st[18]; v1 = C.ha1 * st[17] + C.ha2 * v3; v2 = st[18] + C.ha2 * st[17] + C.ha3 * v3
			st[17] = 2.0 * v1 - st[17]; st[18] = 2.0 * v2 - st[18]
			xm = xm - 1.4142 * v1 - v2
			v3 = xm - st[20]; v1 = C.pa1 * st[19] + C.pa2 * v3; v2 = st[20] + C.pa2 * st[19] + C.pa3 * v3
			st[19] = 2.0 * v1 - st[19]; st[20] = 2.0 * v2 - st[20]
			xm = xm - v1 * 0.20

			-- 8. Wobble filter
			v3 = xm - st[10]; v1 = C.wa1 * st[9] + C.wa2 * v3; v2 = st[10] + C.wa2 * st[9] + C.wa3 * v3
			st[9] = 2.0 * v1 - st[9]; st[10] = 2.0 * v2 - st[10]
			if filt == 0 then
				local b1 = v1
				v3 = v2 - st[12]; v1 = C.wa1 * st[11] + C.wa2 * v3; v2 = st[12] + C.wa2 * st[11] + C.wa3 * v3
				st[11] = 2.0 * v1 - st[11]; st[12] = 2.0 * v2 - st[12]
				xm = v2 + b1 * C.bp_mix
			elseif filt == 1 then
				xm = v1 * (1.1 + C.bp_mix) + v2 * 0.30
			else
				xm = xm - C.wk * v1 * 0.92
				v3 = xm - st[12]; v1 = C.xa1 * st[11] + C.xa2 * v3; v2 = st[12] + C.xa2 * st[11] + C.xa3 * v3
				st[11] = 2.0 * v1 - st[11]; st[12] = 2.0 * v2 - st[12]
				xm = xm - C.wk * v1 * 0.92
			end

			-- 9. Vowel formants (F1 + F2)
			if do_form then
				v3 = xm - st[14]; v1 = C.fa1 * st[13] + C.fa2 * v3; v2 = st[14] + C.fa2 * st[13] + C.fa3 * v3
				st[13] = 2.0 * v1 - st[13]; st[14] = 2.0 * v2 - st[14]
				local f1 = v1
				v3 = xm - st[16]; v1 = C.ga1 * st[15] + C.ga2 * v3; v2 = st[16] + C.ga2 * st[15] + C.ga3 * v3
				st[15] = 2.0 * v1 - st[15]; st[16] = 2.0 * v2 - st[16]
				xm = xm * (1.0 - form_g * 0.72) + (f1 * 0.80 + v1 * 0.75) * form_g
			end

			-- 9b. Post-filter drive: the filter and vowel peaks hit the clipper, which is what makes a growl talk
			local xa = abs(xm)
			st[95] = st[95] + KSR.agc_sm * (xa - st[95])
			xm = soft_tanh(xm * C.agc * C.post) * C.post_g
			do
				local dcy = xm - st[119] + dc_r * st[120]
				st[119] = xm; st[120] = dcy; xm = dcy
			end

			-- 10. Vocal-band notch while the singer is active, then the ceiling
			if master then
				v3 = xm - st[24]; v1 = C.va1 * st[23] + C.va2 * v3; v2 = st[24] + C.va2 * st[23] + C.va3 * v3
				st[23] = 2.0 * v1 - st[23]; st[24] = 2.0 * v2 - st[24]
				xm = xm - v1 * (vox_notch * 0.70)
			end
			v3 = xm - st[26]; v1 = C.ca1 * st[25] + C.ca2 * v3; v2 = st[26] + C.ca2 * st[25] + C.ca3 * v3
			st[25] = 2.0 * v1 - st[25]; st[26] = 2.0 * v2 - st[26]
			v3 = v2 - st[28]; v1 = C.ca1 * st[27] + C.ca2 * v3; v2 = st[28] + C.ca2 * st[27] + C.ca3 * v3
			st[27] = 2.0 * v1 - st[27]; st[28] = 2.0 * v2 - st[28]
			xm = v2

			-- 11. Tuned comb resonators: root, fifth and octave (color bass / riddim metal)
			if do_comb then
				local d = C.comb_d
				local rp = comb_idx - d; if rp < 1.0 then rp = rp + COMB_MAX end
				local i0 = floor(rp); local fr = rp - i0
				local i1 = i0 + 1; if i1 > COMB_MAX then i1 = 1 end
				local c1 = comb_b[i0] + (comb_b[i1] - comb_b[i0]) * fr
				rp = comb_idx - d * 0.66667; if rp < 1.0 then rp = rp + COMB_MAX end
				i0 = floor(rp); fr = rp - i0
				i1 = i0 + 1; if i1 > COMB_MAX then i1 = 1 end
				local c2 = comb_b[i0] + (comb_b[i1] - comb_b[i0]) * fr
				rp = comb_idx - d * 0.5; if rp < 1.0 then rp = rp + COMB_MAX end
				i0 = floor(rp); fr = rp - i0
				i1 = i0 + 1; if i1 > COMB_MAX then i1 = 1 end
				local c3 = comb_b[i0] + (comb_b[i1] - comb_b[i0]) * fr
				local cs = c1 * 0.60 + c2 * 0.36 + c3 * 0.28
				comb_b[comb_idx] = xm + soft_tanh(cs * C.cfb)
				comb_idx = comb_idx + 1; if comb_idx > COMB_MAX then comb_idx = 1 end
				xm = xm + cs * C.cmix
			end

			-- 12. OTT-style two-band squash: quiet detail comes up, peaks come down
			if do_ott then
				v3 = xm - st[70]; v1 = C.oa1 * st[69] + C.oa2 * v3; v2 = st[70] + C.oa2 * st[69] + C.oa3 * v3
				st[69] = 2.0 * v1 - st[69]; st[70] = 2.0 * v2 - st[70]
				local hi = xm - 1.4142 * v1 - v2
				local a = abs(v2)
				st[71] = st[71] + ((a > st[71]) and KSR.ott_att or KSR.ott_rel) * (a - st[71])
				a = abs(hi)
				st[72] = st[72] + ((a > st[72]) and KSR.ott_att or KSR.ott_rel) * (a - st[72])
				xm = xm + (v2 * st[83] + hi * st[84] - xm) * ott_mix
			end

			-- 13. Level: gate, pump and wobble envelope, ducked by the drums; then soft clip + DC block
			local g = xm * cg * (1.0 - drum_hit * 0.50) * (0.30 + in_lvl * 4.2)
			local gl, gr = g, g
			if do_wid then
				v1 = -wid_a * g + st[37]; st[37] = g + wid_a * v1
				local sp = (g - v1) * (P.wid_m * 0.38 * C.wsp)
				gl = g + sp
				gr = g - sp
			end
			gl = soft_tanh(gl * 1.15) * 0.88
			gr = soft_tanh(gr * 1.15) * 0.88

			-- 13b. Vocal room: hold the growl under the song in the voice band (about 1-4 kHz) and in the air above
			if master and P.room > 0.01 then
				v3 = mid_s - st[109]; v1 = C.ra1 * st[108] + C.ra2 * v3; v2 = st[109] + C.ra2 * st[108] + C.ra3 * v3
				st[108] = 2.0 * v1 - st[108]; st[109] = 2.0 * v2 - st[109]
				local ea = abs(v1) * 1.4
				st[110] = st[110] + ((ea > st[110]) and KSR.vox_att or KSR.vox_rel) * (ea - st[110])
				st[106] = st[106] + KSR.room_slow * (st[110] - st[106])
				local gm = 0.5 * (gl + gr)
				v3 = gm - st[104]; v1 = C.ra1 * st[103] + C.ra2 * v3; v2 = st[104] + C.ra2 * st[103] + C.ra3 * v3
				st[103] = 2.0 * v1 - st[103]; st[104] = 2.0 * v2 - st[104]
				local bp = v1 * 1.4
				ea = abs(bp)
				st[105] = st[105] + ((ea > st[105]) and KSR.vox_att or KSR.vox_rel) * (ea - st[105])
				local allow = (st[110] + 0.3 * st[106]) * C.room_r
				local dt = 0.0
				if st[105] > allow then dt = 1.0 - allow / (st[105] + 1.0e-9) end
				if dt > 0.9 then dt = 0.9 end
				st[107] = st[107] + ((dt > st[107]) and KSR.room_datt or KSR.room_drel) * (dt - st[107])
				gm = bp * st[107]
				gl = gl - gm; gr = gr - gm
				-- air band
				st[111] = st[111] + C.air_a * (mid_s - st[111])
				ea = abs(mid_s - st[111])
				st[112] = st[112] + ((ea > st[112]) and KSR.vox_att or KSR.vox_rel) * (ea - st[112])
				st[116] = st[116] + KSR.room_slow * (st[112] - st[116])
				gm = 0.5 * (gl + gr)
				st[113] = st[113] + C.air_a * (gm - st[113])
				local gh = gm - st[113]
				ea = abs(gh)
				st[114] = st[114] + ((ea > st[114]) and KSR.vox_att or KSR.vox_rel) * (ea - st[114])
				allow = (st[112] + 0.15 * st[116]) * C.room_rh
				dt = 0.0
				if st[114] > allow then dt = 1.0 - allow / (st[114] + 1.0e-9) end
				if dt > 0.9 then dt = 0.9 end
				st[115] = st[115] + ((dt > st[115]) and KSR.room_datt or KSR.room_drel) * (dt - st[115])
				gh = gh * st[115]
				gl = gl - gh; gr = gr - gh
			end

			-- 14. Recombine with the song
			--   sub: the song's own sub, gated by the pattern, plus a clean sine on the tracked note
			local keep = drum_hit * 0.88
			local low_env = keep + (1.0 - keep) * cl
			local sa = abs(sub_m)
			st[67] = st[67] + ((sa > st[67]) and KSR.sub_att or KSR.sub_rel) * (sa - st[67])
			st[93] = st[93] + KSR.rpl_sm * (st[78] - st[93])
			-- when the pattern rests the growl, most of the song's own bass comes back (no hole in the mix)
			local rpl = replace * (0.30 + 0.70 * st[93])
			low_env = 0.5 + 0.5 * low_env
			-- the song's own sub stays; Sub Weight thickens it with gentle saturation
			local sub_out = (sub_m + (soft_tanh(sub_m * (1.0 + sub_wt * 1.6) * 2.2) * 0.4545 - sub_m) * sub_wt) * low_env

			--   low-mids: wobble-filtered and thinned so the growl owns the mid-bass
			v3 = lm_l - st[41]; v1 = C.mwa1 * st[40] + C.mwa2 * v3; v2 = st[41] + C.mwa2 * st[40] + C.mwa3 * v3
			st[40] = 2.0 * v1 - st[40]; st[41] = 2.0 * v2 - st[41]
			local wl = v2 + v1 * C.mbp
			v3 = lm_r - st[46]; v1 = C.mwa1 * st[45] + C.mwa2 * v3; v2 = st[46] + C.mwa2 * st[45] + C.mwa3 * v3
			st[45] = 2.0 * v1 - st[45]; st[46] = 2.0 * v2 - st[46]
			local wr = v2 + v1 * C.mbp
			local ww = wob_wet * (1.0 - drum_hit * 0.85)
			local thin = low_env * (1.0 - rpl * 0.85 * pres * (1.0 - keep))
			local low_l = sub_out + (lm_l * (1.0 - ww) + wl * ww) * thin
			local low_r = sub_out + (lm_r * (1.0 - ww) + wr * ww) * thin

			--   highs: centre stays clean; sides (or the whole stem in Full Track) follow the wobble
			local hm = 0.5 * (hl0 + hr0)
			local hs = 0.5 * (hl0 - hr0)
			local bl, br
			if P.apply_to == 2 then
				hm = hm * C.mid_g
				bl = low_l + hm + hs + gl
				br = low_r + hm - hs + gr
			else
				local sw = P.wobble * P.mix_wet * 0.65
				if P.apply_to == 0 then
					-- isolated stem: independent L and R wobble SVFs so left never leaks into right
					v3 = hl0 - st[39]; v1 = C.swa1 * st[38] + C.swa2 * v3; v2 = st[39] + C.swa2 * st[38] + C.swa3 * v3
					st[38] = 2.0 * v1 - st[38]; st[39] = 2.0 * v2 - st[39]
					local k = csd * (1.0 - replace * 0.55 * pres) * cl
					local hl = (hl0 * (1.0 - sw) + (v2 + v1 * 0.25) * sw) * k
					v3 = hr0 - st[118]; v1 = C.swa1 * st[117] + C.swa2 * v3; v2 = st[118] + C.swa2 * st[117] + C.swa3 * v3
					st[117] = 2.0 * v1 - st[117]; st[118] = 2.0 * v2 - st[118]
					local hr = (hr0 * (1.0 - sw) + (v2 + v1 * 0.25) * sw) * k
					bl = low_l + hl + gl
					br = low_r + hr + gr
				else
					v3 = hs - st[39]; v1 = C.swa1 * st[38] + C.swa2 * v3; v2 = st[39] + C.swa2 * st[38] + C.swa3 * v3
					st[38] = 2.0 * v1 - st[38]; st[39] = 2.0 * v2 - st[39]
					hm = hm * C.mid_g * (1.0 + drum_hit * 0.18 * P.mix_wet)
					local side = hs * (1.0 - sw) + (v2 + v1 * 0.25) * csd * sw
					bl = low_l + hm + side + gl
					br = low_r + hm - side + gr
				end
			end

			-- the growl makes room for the song, never the other way round
			do
				local sl, sr = (bl - gl) * C.trim, (br - gr) * C.trim
				local pk = abs(sl); local p2 = abs(sr); if p2 > pk then pk = p2 end
				local room = 0.93 - pk; if room < 0.07 then room = 0.07 end
				local gp = abs(gl); p2 = abs(gr); if p2 > gp then gp = p2 end
				local lt = (gp > room) and (room / gp) or 1.0
				st[92] = st[92] + ((lt < st[92]) and KSR.lim1_att or KSR.lim1_rel) * (lt - st[92])
				gl = gl * st[92]; gr = gr * st[92]
				local dcl = gl - st[121] + dc_r * st[122]; st[121] = gl; st[122] = dcl; gl = dcl
				local dcr = gr - st[123] + dc_r * st[124]; st[123] = gr; st[124] = dcr; gr = dcr
				bl = sl + gl; br = sr + gr
			end

			-- 15. Dub throw delay and cavern reverb on the growl
			if do_dly then
				local rd = dly_idx - C.dly_d; if rd < 1 then rd = rd + DLY_MAX end
				local dl2, dr2 = dly_l[rd], dly_r[rd]
				st[36] = st[36] + dly_lp * (dl2 - st[36])
				dly_l[dly_idx] = gl * 0.55 + dr2 * 0.85 * P.dly_fb
				dly_r[dly_idx] = gr * 0.55 + st[36] * P.dly_fb
				dly_idx = dly_idx + 1; if dly_idx > DLY_MAX then dly_idx = 1 end
				bl = bl + st[36] * C.eff_dly
				br = br + dr2 * 0.85 * C.eff_dly
			end
			if do_cav then
				cav_tog = not cav_tog
				if cav_tog then
					local y1, y2 = fdn_b1[fdn_p1], fdn_b2[fdn_p2]
					local cl_in = 0.5 * (st[129] + gl)
					local cr_in = 0.5 * (st[130] + gr)
					fdn_b1[fdn_p1] = cl_in * 0.45 + (y1 + y2) * 0.5 * C.cav_fb
					fdn_b2[fdn_p2] = cr_in * 0.45 + (y1 - y2) * 0.5 * C.cav_fb
					fdn_p1 = fdn_p1 + 1; if fdn_p1 > fdn_l1 then fdn_p1 = 1 end
					fdn_p2 = fdn_p2 + 1; if fdn_p2 > fdn_l2 then fdn_p2 = 1 end
					st[125], st[126] = st[127], st[128]
					st[127], st[128] = y1, y2
					bl = bl + 0.5 * (st[125] + y1) * C.eff_cav
					br = br + 0.5 * (st[126] + y2) * C.eff_cav
				else
					st[129], st[130] = gl, gr
					bl = bl + st[127] * C.eff_cav
					br = br + st[128] * C.eff_cav
				end
			end

			if SOLO then bl = gl; br = gr end
			-- 15b. As loud as the song was here, or a little under (what the ceiling below takes away is counted)
			if lm_on then
				st[144] = st[144] + lm_hp * (bl * st[99] - st[144]); v1 = bl * st[99] - st[144]
				st[145] = st[145] + lm_hp * (v1 - st[145]); v1 = v1 - st[145]
				st[146] = st[146] + lm_sh * (v1 - st[146]); v1 = v1 + 0.585 * (v1 - st[146])
				st[147] = st[147] + lm_hp * (br * st[99] - st[147]); v2 = br * st[99] - st[147]
				st[148] = st[148] + lm_hp * (v2 - st[148]); v2 = v2 - st[148]
				st[149] = st[149] + lm_sh * (v2 - st[149]); v2 = v2 + 0.585 * (v2 - st[149])
				st[151] = st[151] + v1 * v1 + v2 * v2
			end
			st[154] = st[154] + ((st[155] < st[154]) and lm_fall or lm_rise) * (st[155] - st[154])
			bl = bl * st[154]; br = br * st[154]

			-- 16. Soft ceiling at the song's own peak, and always just under full scale
			local pk = abs(bl); local pk2 = abs(br); if pk2 > pk then pk = pk2 end
			local top = st[156]; if st[157] > top then top = st[157] end
			top = top * 0.92 -- the DC blocker behind this can lift a peak a little
			if top > 0.97 then top = 0.97 elseif top < 0.003 then top = 0.003 end
			local knee, bend = top * 0.94, top * 0.06
			local lt = (pk > knee) and (knee / pk) or 1.0
			if lt < st[99] then
				st[99] = st[99] + KSR.lim2_att * (lt - st[99])
				st[159] = KSR.lim2_hold
			else
				if lt < 1.0 and lt <= st[99] * 1.005 then st[159] = KSR.lim2_hold end
				if st[159] > 0.0 then
					st[159] = st[159] - 1.0
				else
					st[99] = st[99] + KSR.lim2_rel * (lt - st[99])
				end
			end
			bl = bl * st[99]; br = br * st[99]
			if bl > knee then local ov = bl - knee; bl = knee + bend * (ov / (bend + ov))
			elseif bl < -knee then local ov = -bl - knee; bl = -(knee + bend * (ov / (bend + ov))) end
			if br > knee then local ov = br - knee; br = knee + bend * (ov / (bend + ov))
			elseif br < -knee then local ov = -br - knee; br = -(knee + bend * (ov / (bend + ov))) end
			-- checked BEFORE the output DC blocker: a NaN stored in its state would stick for good, and clamp() turns a NaN
			-- into its low bound, so a check after it would let a constant -0.98 (full-scale DC) through instead of silence
			if bl ~= bl or abs(bl) > 1.0e6 then bl = 0.0 end
			if br ~= br or abs(br) > 1.0e6 then br = 0.0 end
			do
				local odl = bl - st[131] + dc_out_r * st[132]; st[131] = bl; st[132] = odl; bl = clamp(odl, -0.98, 0.98)
				local odr = br - st[133] + dc_out_r * st[134]; st[133] = br; st[134] = odr; br = clamp(odr, -0.98, 0.98)
			end
			out_l[s], out_r[s] = bl, br
		end

		prev_g, prev_side_g, prev_low_g = cg, csd, cl
		beat_phase = beat_phase + bps * blk
		blk_left = blk_left - blk
		pos = blk_end + 1
	end
end
