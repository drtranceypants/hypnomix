ardour {
	["type"] = "dsp",
	name = "HypnoMix Genre FX",
	category = "Effect",
	author = "HypnoDAW",
	license = "MIT",
	description = [[Genre effects chain with a built-in automation engine. Pick a genre and the plug-in sets a filter, drive, crush, modulation, tremolo, gate, delay, reverb, pump, glue, width and tape chain tuned for it. A program then moves those settings over a phrase (sweeps, call and response, delay throws, tape stops) so the song keeps evolving. Effects only: it never adds notes and never shifts pitch. Keep Lows leaves everything under the split frequency untouched and mono.]]
}

function dsp_ioconfig()
	return { { audio_in = 2, audio_out = 2 } }
end

function dsp_options()
	return { time_info = true }
end

-- ---------------------------------------------------------------------------
-- Genre data (generated: replace everything between the markers, nothing else)
-- ---------------------------------------------------------------------------
-- BEGIN GENRE DATA
local GENRES = {
  { id = "house", name = "House", split = 110, phrase = 16, wet_cap = 0.00,
    base = {
      filter = { mode = 3, cut = 0, q = 0.9, lfo_bars = 0, lfo_oct = 0 },
      drive = { type = 0, amount = 0.18, tone = 9000, mix = 0.3 },
      crush = { bits = 16, div = 1, mix = 0 },
      mod = { type = 2, rate_bars = 2, depth = 0.3, fb = 0.25, stages = 4, mix = 0.1 },
      trem = { type = 0, div = 1, depth = 0, shape = 0 },
      gate = { pattern = {1,0,1,0,1,0,1,0,1,0,1,0,1,0,1,0}, div = 0.25, depth = 0, swing = 0.55, release_ms = 40 },
      delay = { type = 0, div = 0.75, fb = 0.35, hp = 250, lp = 3500, mix = 0.14, duck_db = 6 },
      reverb = { type = 0, size = 0.5, decay = 1.6, predelay_ms = 30, hp = 350, lp = 6000, mix = 0.1, duck_db = 4, gate_beats = 1 },
      pump = { rate = 1, depth_db = 3, release = 0.6, curve = 0.6 },
      glue = { ratio = 2, thresh_db = -18, attack_ms = 30, release_ms = 200, mix = 1 },
      width = { amount = 1.2 },
      tape = { wow = 0, flutter = 0, noise = 0, crackle = 0 },
    },
    programs = {
      { name = "Call and Response", bars = 8,
        lanes = { { mod = "filter", key = "cut", seg = { {0, 8, 0, 0, 0} } } },
        ab = { every = 1, A = { {"delay", "mix", 0.42}, {"reverb", "mix", 0} }, B = { {"delay", "mix", 0}, {"reverb", "mix", 0.42} } },
        events = { { type = 1, bar = 7, beat = 4, div = 1, fb = 0.7, length = 2, chance = 0.8 } },
      },
      { name = "Disco Sweep", bars = 8,
        lanes = { { mod = "filter", key = "cut", seg = { {0, 1, 0, -0.35, 3}, {1, 1.875, -0.35, -0.35, 0}, {1.875, 8, -0.35, 0, 3} } },
                  { mod = "filter", key = "q", seg = { {0, 8, 1.3, 1, 1} } },
                  { mod = "drive", key = "amount", seg = { {0, 8, 0.1212, 0.3172, 3} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.2566}, {"reverb", "mix", 0.0563} }, B = { {"delay", "mix", 0}, {"reverb", "mix", 0.3916} } },
      },
      { name = "Pump Ride", bars = 8,
        lanes = { { mod = "pump", key = "depth_db", seg = { {0, 4, 3, 8, 3}, {4, 8, 8, 3, 3} } },
                  { mod = "width", key = "amount", seg = { {0, 4, 1.2, 1.44, 3}, {4, 8, 1.44, 1.2, 3} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.2264}, {"reverb", "mix", 0.0676} }, B = { {"delay", "mix", 0.032}, {"reverb", "mix", 0.316} } },
        events = { { type = 1, bar = 3, beat = 4, div = 0.5, fb = 0.6, length = 1, chance = 0.8 } },
      },
      { name = "Phaser Wash", bars = 16,
        lanes = { { mod = "mod", key = "mix", seg = { {0, 16, 0.0312, 0.3051, 5} } },
                  { mod = "mod", key = "rate_bars", seg = { {0, 16, 1, 0.5, 6} } },
                  { mod = "mod", key = "depth", seg = { {0, 16, 0.3, 0.5, 5} } } },
      },
      { name = "Filter Tease", bars = 8,
        lanes = { { mod = "filter", key = "cut", seg = { {0, 7, 0, 0.5687, 2}, {7, 8, 0.5687, 0, 3} } },
                  { mod = "reverb", key = "mix", seg = { {6, 7, 0.1, 0.2519, 1}, {7, 8, 0.2519, 0.1, 3} } },
                  { mod = "filter", key = "q", seg = { {6, 8, 0.9, 1.2, 1} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.1616} }, B = { {"reverb", "mix", 0.154} } },
        events = { { type = 1, bar = 5, beat = 4, div = 1, fb = 0.6, length = 1, chance = 0.8 } },
      },
    },
  },
  { id = "techno", name = "Techno", split = 100, phrase = 32, wet_cap = 0.00,
    base = {
      filter = { mode = 3, cut = -0.25, q = 1.4, lfo_bars = 8, lfo_oct = 0.8 },
      drive = { type = 2, amount = 0.3, tone = 8000, mix = 0.4 },
      crush = { bits = 16, div = 1, mix = 0 },
      mod = { type = 1, rate_bars = 8, depth = 0.4, fb = 0.4, stages = 4, mix = 0.12 },
      trem = { type = 0, div = 1, depth = 0, shape = 0 },
      gate = { pattern = {1,0,1,1,1,0,1,1,1,0,1,1,0,1,1,1}, div = 0.25, depth = 0, swing = 0.5, release_ms = 30 },
      delay = { type = 2, div = 0.75, fb = 0.5, hp = 300, lp = 2500, mix = 0.15, duck_db = 8 },
      reverb = { type = 1, size = 0.8, decay = 4, predelay_ms = 45, hp = 350, lp = 3000, mix = 0.1, duck_db = 8, gate_beats = 1 },
      pump = { rate = 1, depth_db = 3, release = 0.5, curve = 0.5 },
      glue = { ratio = 2, thresh_db = -16, attack_ms = 20, release_ms = 150, mix = 1 },
      width = { amount = 1 },
      tape = { wow = 0, flutter = 0, noise = 0, crackle = 0 },
    },
    programs = {
      { name = "Build", bars = 8,
        lanes = { { mod = "filter", key = "cut", seg = { {0, 7, -0.25, 0.9, 1}, {7, 8, 0.9, -0.25, 3} } },
                  { mod = "reverb", key = "mix", seg = { {0, 7, 0.0752, 0.2854, 2}, {7, 8, 0.2854, 0.1, 3} } },
                  { mod = "delay", key = "fb", seg = { {0, 7, 0.4, 0.6188, 1}, {7, 8, 0.6188, 0.5, 3} } },
                  { mod = "gate", key = "depth", seg = { {6, 7, 0, 0.36, 4}, {7, 8, 0.36, 0, 3} } },
                  { mod = "drive", key = "amount", seg = { {0, 7, 0.16, 0.5275, 1}, {7, 8, 0.5275, 0.3, 3} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.217}, {"reverb", "mix", 0.074} }, B = { {"delay", "mix", 0.056}, {"reverb", "mix", 0.267} } },
        events = { { type = 1, bar = 7, beat = 3, div = 1, fb = 0.65, length = 1, chance = 0.8 } },
      },
      { name = "Call and Response", bars = 16,
        lanes = { { mod = "filter", key = "q", seg = { {0, 16, 1.6, 1.8, 5} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.0285}, {"drive", "amount", 0.37}, {"filter", "cut", -0.35} }, B = { {"delay", "mix", 0.3255}, {"filter", "cut", 0.465} } },
        events = { { type = 2, bar = 15, beat = 4, beats = 1, chance = 0.25 } },
      },
      { name = "Long Drift", bars = 8,
        lanes = { { mod = "filter", key = "cut", seg = { {0, 4, -0.25, -0.35, 3}, {4, 8, -0.35, -0.25, 3} } },
                  { mod = "drive", key = "amount", seg = { {0, 4, 0.3, 0.5744, 3}, {4, 8, 0.5744, 0.3, 3} } },
                  { mod = "mod", key = "mix", seg = { {0, 4, 0.12, 0.2314, 3}, {4, 8, 0.2314, 0.12, 3} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.223}, {"reverb", "mix", 0.072} }, B = { {"delay", "mix", 0.046}, {"reverb", "mix", 0.282} } },
        events = { { type = 1, bar = 3, beat = 4, div = 1.5, fb = 0.6, length = 2, chance = 0.8 },
                   { type = 1, bar = 7, beat = 4, div = 1.5, fb = 0.6, length = 2, chance = 0.8 } },
      },
      { name = "Breakdown Darken", bars = 8,
        lanes = { { mod = "filter", key = "cut", seg = { {0, 2, -0.25, -0.35, 3}, {2, 6, -0.35, -0.35, 0}, {6, 8, -0.35, -0.25, 3} } },
                  { mod = "reverb", key = "mix", seg = { {0, 2, 0.1, 0.2787, 1}, {2, 6, 0.2787, 0.2787, 0}, {6, 8, 0.2787, 0.1, 1} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.22}, {"reverb", "mix", 0.073} }, B = { {"delay", "mix", 0.051}, {"reverb", "mix", 0.274} } },
      },
      { name = "Dub Echo Throw", bars = 16,
        lanes = { { mod = "delay", key = "hp", seg = { {0, 3.556, 300, 900, 1}, {3.556, 16, 300, 300, 0} } },
                  { mod = "delay", key = "mix", seg = { {0, 6.667, 0.15, 0.3403, 3}, {6.667, 10, 0.3403, 0.15, 1} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.359}, {"reverb", "mix", 0.023} }, B = { {"delay", "mix", 0.034}, {"reverb", "mix", 0.348} } },
        events = { { type = 1, bar = 7, beat = 4, div = 1.5, fb = 0.7, length = 2, chance = 0.8 },
                   { type = 1, bar = 15, beat = 4, div = 1.5, fb = 0.7, length = 2, chance = 0.8 } },
      },
    },
  },
  { id = "trance", name = "Trance", split = 120, phrase = 32, wet_cap = 0.00,
    base = {
      filter = { mode = 3, cut = 0, q = 1, lfo_bars = 0, lfo_oct = 0 },
      drive = { type = 0, amount = 0.12, tone = 10000, mix = 0.2 },
      crush = { bits = 16, div = 1, mix = 0 },
      mod = { type = 0, rate_bars = 4, depth = 0.25, fb = 0.2, stages = 4, mix = 0.15 },
      trem = { type = 0, div = 1, depth = 0, shape = 0 },
      gate = { pattern = {1,1,1,0,1,1,1,0,1,1,1,0,1,1,0,1}, div = 0.25, depth = 0.3, swing = 0.5, release_ms = 90 },
      delay = { type = 0, div = 0.75, fb = 0.4, hp = 250, lp = 6000, mix = 0.16, duck_db = 6 },
      reverb = { type = 1, size = 0.75, decay = 3.8, predelay_ms = 30, hp = 400, lp = 9000, mix = 0.12, duck_db = 6, gate_beats = 1 },
      pump = { rate = 1, depth_db = 6, release = 0.5, curve = 0.6 },
      glue = { ratio = 2, thresh_db = -18, attack_ms = 30, release_ms = 200, mix = 1 },
      width = { amount = 1.35 },
      tape = { wow = 0, flutter = 0, noise = 0, crackle = 0 },
    },
    programs = {
      { name = "Classic Build", bars = 8,
        lanes = { { mod = "filter", key = "cut", seg = { {0, 4, 0, 0.39, 3}, {4, 7, 0.39, 0.9, 2}, {7, 8, 0.9, 0.9, 1} } },
                  { mod = "reverb", key = "mix", seg = { {0, 4, 0.1021, 0.1919, 1}, {4, 7, 0.1919, 0.2546, 1}, {7, 8, 0.2546, 0.1919, 1} } },
                  { mod = "gate", key = "depth", seg = { {0, 4, 0.3, 0.55, 1}, {4, 7, 0.55, 0.55, 4}, {7, 8, 0.55, 0.3, 3} } },
                  { mod = "delay", key = "fb", seg = { {0, 7, 0.3, 0.55, 1} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.227}, {"reverb", "mix", 0.091} }, B = { {"delay", "mix", 0.055}, {"reverb", "mix", 0.287} } },
        events = { { type = 1, bar = 7, beat = 3, div = 0.5, fb = 0.6, length = 1, chance = 0.8 } },
      },
      { name = "Breakdown Float", bars = 8,
        lanes = { { mod = "filter", key = "cut", seg = { {0, 1, 0, -0.35, 3}, {1, 7.125, -0.35, 0.5038, 2}, {7.125, 8, 0.5038, 0, 3} } },
                  { mod = "reverb", key = "mix", seg = { {0, 1, 0.12, 0.2546, 3}, {1, 7.125, 0.2546, 0.1997, 1}, {7.125, 8, 0.1997, 0.12, 3} } },
                  { mod = "reverb", key = "decay", seg = { {0, 6, 5, 6, 1} } },
                  { mod = "pump", key = "depth_db", seg = { {0, 1, 6, 0, 3}, {1, 8, 0, 6, 1} } },
                  { mod = "width", key = "amount", seg = { {0, 6, 1.59, 1.59, 0} } },
                  { mod = "gate", key = "depth", seg = { {6, 7, 0.3, 0.54, 1}, {7, 8, 0.54, 0.3, 3} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.227}, {"reverb", "mix", 0.091} }, B = { {"delay", "mix", 0.055}, {"reverb", "mix", 0.287} } },
      },
      { name = "Impact Tail", bars = 8,
        lanes = { { mod = "reverb", key = "mix", seg = { {6, 7, 0.12, 0.2546, 2}, {7, 8, 0.2546, 0.12, 1} } },
                  { mod = "filter", key = "cut", seg = { {5, 7, 0, 0.52, 2}, {7, 8, 0.52, 0, 3} } },
                  { mod = "pump", key = "depth_db", seg = { {0, 8, 6, 8, 5} } } },
        events = { { type = 1, bar = 7, beat = 4, div = 1, fb = 0.65, length = 1, chance = 0.9 } },
      },
      { name = "Rolling Pump", bars = 16,
        lanes = { { mod = "pump", key = "depth_db", seg = { {0, 16, 3.3, 8, 6} } },
                  { mod = "pump", key = "release", seg = { {0, 15, 0.7, 0.3719, 1}, {15, 16, 0.3719, 0.5, 3} } },
                  { mod = "width", key = "amount", seg = { {0, 16, 0.9404, 1.9, 5} } } },
        events = { { type = 1, bar = 15, beat = 4, div = 0.75, fb = 0.6, length = 1, chance = 0.8 } },
      },
      { name = "Gate Pulse", bars = 8,
        lanes = { { mod = "gate", key = "depth", seg = { {0, 1, 0.3, 0, 3}, {1, 7.125, 0, 0.55, 3}, {7.125, 8, 0.55, 0.3, 3} } },
                  { mod = "gate", key = "swing", seg = { {0, 7, 0.5, 0.535, 1}, {7, 8, 0.535, 0.5, 3} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.3174}, {"reverb", "mix", 0.0512} }, B = { {"delay", "mix", 0}, {"reverb", "mix", 0.42} } },
      },
      { name = "Call and Response", bars = 8,
        lanes = { { mod = "pump", key = "depth_db", seg = { {0, 8, 6, 6, 0} } } },
        ab = { every = 1, A = { {"delay", "mix", 0.42}, {"reverb", "mix", 0} }, B = { {"delay", "mix", 0}, {"reverb", "mix", 0.42} } },
      },
    },
  },
  { id = "psytrance", name = "Psytrance", split = 100, phrase = 32, wet_cap = 0.00,
    base = {
      filter = { mode = 3, cut = -0.25, q = 1.6, lfo_bars = 4, lfo_oct = 0.7 },
      drive = { type = 3, amount = 0.3, tone = 7000, mix = 0.35 },
      crush = { bits = 16, div = 1, mix = 0 },
      mod = { type = 2, rate_bars = 2, depth = 0.4, fb = 0.35, stages = 6, mix = 0.15 },
      trem = { type = 0, div = 1, depth = 0, shape = 0 },
      gate = { pattern = {1,0,1,1,0,1,1,0,1,1,0,1,1,0,1,1}, div = 0.25, depth = 0.15, swing = 0.5, release_ms = 25 },
      delay = { type = 0, div = 0.75, fb = 0.45, hp = 300, lp = 5000, mix = 0.16, duck_db = 8 },
      reverb = { type = 1, size = 0.7, decay = 3.5, predelay_ms = 25, hp = 350, lp = 6000, mix = 0.09, duck_db = 8, gate_beats = 1 },
      pump = { rate = 1, depth_db = 5, release = 0.4, curve = 0.5 },
      glue = { ratio = 2, thresh_db = -18, attack_ms = 30, release_ms = 200, mix = 1 },
      width = { amount = 1.3 },
      tape = { wow = 0, flutter = 0, noise = 0, crackle = 0 },
    },
    programs = {
      { name = "Call and Response", bars = 8,
        lanes = { { mod = "filter", key = "q", seg = { {0, 8, 1.8, 2.2, 5} } } },
        ab = { every = 1, A = { {"delay", "mix", 0.079}, {"filter", "cut", -0.35} }, B = { {"delay", "mix", 0.295}, {"filter", "cut", 0.465} } },
      },
      { name = "Build", bars = 8,
        lanes = { { mod = "filter", key = "cut", seg = { {0, 7, -0.25, 0.9, 1}, {7, 8, 0.9, -0.25, 3} } },
                  { mod = "gate", key = "depth", seg = { {6, 7, 0.15, 0.48, 4}, {7, 8, 0.48, 0.15, 3} } },
                  { mod = "delay", key = "fb", seg = { {0, 7, 0.3, 0.5625, 1}, {7, 8, 0.5625, 0.45, 3} } },
                  { mod = "reverb", key = "mix", seg = { {0, 7, 0.0775, 0.2625, 2}, {7, 8, 0.2625, 0.09, 3} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.236}, {"reverb", "mix", 0.066} }, B = { {"delay", "mix", 0.041}, {"reverb", "mix", 0.28} } },
        events = { { type = 1, bar = 7, beat = 4, div = 0.75, fb = 0.65, length = 1, chance = 0.8 } },
      },
      { name = "Breakdown Space", bars = 16,
        lanes = { { mod = "filter", key = "cut", seg = { {0, 15, -0.35, 0.526, 1}, {15, 16, 0.526, -0.25, 3} } },
                  { mod = "reverb", key = "mix", seg = { {0, 12, 0.2246, 0.2517, 1}, {12, 16, 0.2517, 0.0989, 1} } },
                  { mod = "pump", key = "depth_db", seg = { {0, 16, 0.5, 6.5, 1} } } },
      },
      { name = "Acid Drift", bars = 8,
        lanes = { { mod = "filter", key = "cut", seg = { {0, 4, -0.25, -0.35, 3}, {4, 8, -0.35, -0.25, 3} } },
                  { mod = "filter", key = "q", seg = { {0, 4, 1.6, 2.2, 3}, {4, 8, 2.2, 1.6, 3} } },
                  { mod = "drive", key = "amount", seg = { {0, 4, 0.3, 0.5744, 3}, {4, 8, 0.5744, 0.3, 3} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.3174}, {"reverb", "mix", 0.0409} }, B = { {"delay", "mix", 0}, {"reverb", "mix", 0.42} } },
        events = { { type = 1, bar = 3, beat = 4, div = 0.75, fb = 0.6, length = 1, chance = 0.8 } },
      },
      { name = "Phaser Trip", bars = 8,
        lanes = { { mod = "mod", key = "rate_bars", seg = { {0, 8, 1, 0.25, 2} } },
                  { mod = "mod", key = "mix", seg = { {0, 1, 0.15, 0.1136, 3}, {1, 6.25, 0.1136, 0.2517, 1}, {6.25, 7.125, 0.2517, 0.1826, 1}, {7.125, 8, 0.1826, 0.15, 3} } },
                  { mod = "mod", key = "depth", seg = { {0, 7, 0.4, 0.6625, 3}, {7, 8, 0.6625, 0.4, 3} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.216}, {"reverb", "mix", 0.072} }, B = { {"delay", "mix", 0.072}, {"reverb", "mix", 0.231} } },
      },
    },
  },
  { id = "dnb", name = "Drum & Bass", split = 90, phrase = 16, wet_cap = 0.00,
    base = {
      filter = { mode = 3, cut = 0, q = 1.1, lfo_bars = 0, lfo_oct = 0 },
      drive = { type = 2, amount = 0.2, tone = 10000, mix = 0.25 },
      crush = { bits = 12, div = 2, mix = 0.08 },
      mod = { type = 0, rate_bars = 8, depth = 0.2, fb = 0.1, stages = 4, mix = 0 },
      trem = { type = 0, div = 1, depth = 0, shape = 0 },
      gate = { pattern = {1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1}, div = 0.25, depth = 0, swing = 0.5, release_ms = 40 },
      delay = { type = 0, div = 0.75, fb = 0.35, hp = 400, lp = 4000, mix = 0.12, duck_db = 8 },
      reverb = { type = 2, size = 0.35, decay = 1.1, predelay_ms = 15, hp = 400, lp = 7000, mix = 0.1, duck_db = 6, gate_beats = 1 },
      pump = { rate = 2, depth_db = 1.5, release = 0.4, curve = 0.5 },
      glue = { ratio = 3, thresh_db = -16, attack_ms = 10, release_ms = 100, mix = 1 },
      width = { amount = 1.1 },
      tape = { wow = 0, flutter = 0, noise = 0, crackle = 0 },
    },
    programs = {
      { name = "Filter Chop", bars = 8,
        lanes = { { mod = "filter", key = "lfo_bars", seg = { {0, 8, 0.125, 0.125, 0} } },
                  { mod = "filter", key = "lfo_oct", seg = { {0, 7, 0, 1.05, 1}, {7, 8, 1.05, 0, 3} } },
                  { mod = "filter", key = "cut", seg = { {0, 7, -0.13, 0.2113, 3}, {7, 8, 0.2113, 0, 3} } } },
      },
      { name = "Half-Time Switch", bars = 8,
        lanes = { { mod = "filter", key = "cut", seg = { {0, 1, 0, -0.35, 3}, {1, 8, -0.35, -0.35, 0} } },
                  { mod = "delay", key = "mix", seg = { {0, 1, 0.12, 0.3833, 1}, {1, 8, 0.3833, 0.3833, 0} } },
                  { mod = "pump", key = "depth_db", seg = { {0, 8, 1.5, 3.75, 1} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.2064}, {"reverb", "mix", 0.0676} }, B = { {"delay", "mix", 0.0255}, {"reverb", "mix", 0.316} } },
      },
      { name = "Snare Echo", bars = 4,
        lanes = { { mod = "delay", key = "mix", seg = { {3, 3.5, 0.12, 0.2294, 1}, {3.5, 4, 0.2294, 0.12, 3} } },
                  { mod = "filter", key = "cut", seg = { {0, 2, 0, -0.35, 3}, {2, 4, -0.35, 0, 3} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.2366}, {"reverb", "mix", 0.0563} }, B = { {"delay", "mix", 0}, {"reverb", "mix", 0.3916} } },
        events = { { type = 1, bar = 3, beat = 3, div = 0.75, fb = 0.6, length = 1, chance = 0.8 } },
      },
      { name = "Call and Response", bars = 8,
        lanes = { { mod = "crush", key = "bits", seg = { {0, 8, 12, 12, 0} } } },
        ab = { every = 1, A = { {"crush", "mix", 0.5}, {"reverb", "mix", 0} }, B = { {"crush", "mix", 0}, {"reverb", "mix", 0.42} } },
      },
      { name = "Roll Out", bars = 8,
        lanes = { { mod = "filter", key = "cut", seg = { {0, 7, 0, 0.6257, 2}, {7, 8, 0.6257, 0, 3} } },
                  { mod = "delay", key = "fb", seg = { {0, 7, 0.25, 0.5125, 1}, {7, 8, 0.5125, 0.35, 3} } },
                  { mod = "reverb", key = "mix", seg = { {0, 7, 0.0595, 0.402, 1}, {7, 8, 0.402, 0.1, 3} } },
                  { mod = "crush", key = "mix", seg = { {6, 7, 0.08, 0.23, 1}, {7, 8, 0.23, 0.08, 3} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.2064}, {"reverb", "mix", 0.0676} }, B = { {"delay", "mix", 0.0255}, {"reverb", "mix", 0.316} } },
        events = { { type = 2, bar = 7, beat = 4, beats = 0.5, chance = 0.4 } },
      },
      { name = "Rewind", bars = 16,
        lanes = { { mod = "filter", key = "cut", seg = { {0, 15, 0, 0.7313, 2}, {15, 16, 0.7313, 0, 3} } },
                  { mod = "reverb", key = "mix", seg = { {0, 15, 0.1, 0.3847, 1}, {15, 16, 0.3847, 0.1, 3} } } },
        events = { { type = 2, bar = 15, beat = 4, beats = 0.5, chance = 0.9 } },
      },
    },
  },
  { id = "ukg", name = "UK Garage", split = 100, phrase = 16, wet_cap = 0.00,
    base = {
      filter = { mode = 3, cut = 0, q = 1.1, lfo_bars = 0, lfo_oct = 0 },
      drive = { type = 0, amount = 0.2, tone = 8500, mix = 0.3 },
      crush = { bits = 12, div = 1, mix = 0.06 },
      mod = { type = 0, rate_bars = 4, depth = 0.3, fb = 0.2, stages = 4, mix = 0 },
      trem = { type = 0, div = 1, depth = 0, shape = 0 },
      gate = { pattern = {1,0,1,1,0,1,0,1,1,0,1,0,1,1,0,0}, div = 0.25, depth = 0, swing = 0.6, release_ms = 20 },
      delay = { type = 0, div = 0.166667, fb = 0.35, hp = 250, lp = 3500, mix = 0.16, duck_db = 6 },
      reverb = { type = 0, size = 0.45, decay = 1.5, predelay_ms = 20, hp = 350, lp = 6500, mix = 0.12, duck_db = 5, gate_beats = 1 },
      pump = { rate = 1, depth_db = 2, release = 0.5, curve = 0.5 },
      glue = { ratio = 2, thresh_db = -18, attack_ms = 30, release_ms = 200, mix = 1 },
      width = { amount = 1.15 },
      tape = { wow = 0, flutter = 0, noise = 0, crackle = 0 },
    },
    programs = {
      { name = "Reverb Drop", bars = 8,
        lanes = { { mod = "reverb", key = "mix", seg = { {6, 7, 0.12, 0.345, 1}, {7, 8, 0.345, 0.345, 0} } },
                  { mod = "drive", key = "amount", seg = { {0, 8, 0.2, 0.69, 5} } },
                  { mod = "drive", key = "mix", seg = { {0, 8, 0.3, 0.72, 5} } } },
      },
      { name = "Call and Response", bars = 8,
        lanes = { { mod = "filter", key = "cut", seg = { {0, 8, 0, 0, 0} } } },
        ab = { every = 1, A = { {"delay", "mix", 0.345}, {"reverb", "mix", 0} }, B = { {"delay", "mix", 0}, {"reverb", "mix", 0.345} } },
      },
      { name = "Skip Fill", bars = 4,
        lanes = { { mod = "gate", key = "depth", seg = { {3, 3.5, 0, 0.5184, 4}, {3.5, 4, 0.5184, 0, 3} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.2978}, {"reverb", "mix", 0.0512} }, B = { {"delay", "mix", 0}, {"reverb", "mix", 0.345} } },
        events = { { type = 1, bar = 3, beat = 4, div = 0.166667, fb = 0.6, length = 1, chance = 0.8 } },
      },
      { name = "Vocal Echo Tail", bars = 8,
        lanes = { { mod = "delay", key = "fb", seg = { {0, 7, 0.25, 0.5, 1} } },
                  { mod = "delay", key = "mix", seg = { {0, 1, 0.16, 0.0123, 3}, {1, 7.125, 0.0123, 0.345, 3}, {7.125, 8, 0.345, 0.0123, 1} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.2978}, {"reverb", "mix", 0.0512} }, B = { {"delay", "mix", 0}, {"reverb", "mix", 0.345} } },
      },
      { name = "Filter Roll", bars = 8,
        lanes = { { mod = "filter", key = "cut", seg = { {0, 1, 0, -0.35, 3}, {1, 8, -0.35, 0, 3} } },
                  { mod = "filter", key = "q", seg = { {0, 8, 1.2, 1, 1} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.2621}, {"reverb", "mix", 0.069} }, B = { {"delay", "mix", 0}, {"reverb", "mix", 0.345} } },
      },
    },
  },
  { id = "edm", name = "EDM Big Room / Future Bass", split = 120, phrase = 16, wet_cap = 0.00,
    base = {
      filter = { mode = 3, cut = 0, q = 1, lfo_bars = 0, lfo_oct = 0 },
      drive = { type = 2, amount = 0.2, tone = 10000, mix = 0.25 },
      crush = { bits = 14, div = 1, mix = 0 },
      mod = { type = 0, rate_bars = 4, depth = 0.35, fb = 0.2, stages = 4, mix = 0.15 },
      trem = { type = 0, div = 1, depth = 0, shape = 0 },
      gate = { pattern = {1,1,1,0,1,1,1,0,1,1,1,0,1,1,1,0}, div = 0.25, depth = 0, swing = 0.5, release_ms = 20 },
      delay = { type = 0, div = 0.75, fb = 0.35, hp = 250, lp = 6000, mix = 0.15, duck_db = 6 },
      reverb = { type = 4, size = 0.8, decay = 3.5, predelay_ms = 25, hp = 400, lp = 9000, mix = 0.09, duck_db = 6, gate_beats = 1 },
      pump = { rate = 1, depth_db = 7, release = 0.5, curve = 0.7 },
      glue = { ratio = 2, thresh_db = -18, attack_ms = 30, release_ms = 200, mix = 1 },
      width = { amount = 1.4 },
      tape = { wow = 0, flutter = 0, noise = 0, crackle = 0 },
    },
    programs = {
      { name = "Snare Roll", bars = 4,
        lanes = { { mod = "filter", key = "cut", seg = { {0, 3.5, 0, 0.6825, 2}, {3.5, 4, 0.6825, 0, 3} } },
                  { mod = "gate", key = "depth", seg = { {0, 1, 0, 0.24, 3}, {1, 3.625, 0.24, 0.55, 4}, {3.625, 4, 0.55, 0, 3} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.2364}, {"reverb", "mix", 0.063} }, B = { {"delay", "mix", 0.0285}, {"reverb", "mix", 0.306} } },
      },
      { name = "Mega Build", bars = 8,
        lanes = { { mod = "filter", key = "cut", seg = { {0, 7, 0, 0.9, 2}, {7, 8, 0.9, 0, 3} } },
                  { mod = "reverb", key = "mix", seg = { {0, 7, 0.09, 0.2566, 1}, {7, 8, 0.2566, 0.09, 3} } },
                  { mod = "gate", key = "depth", seg = { {0, 4, 0, 0.55, 4}, {4, 7, 0.55, 0.55, 4}, {7, 8, 0.55, 0, 3} } },
                  { mod = "delay", key = "fb", seg = { {0, 7, 0.3, 0.5625, 1}, {7, 8, 0.5625, 0.35, 3} } },
                  { mod = "crush", key = "mix", seg = { {0, 7, 0, 0.3938, 1}, {7, 8, 0.3938, 0, 3} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.217}, {"reverb", "mix", 0.069} }, B = { {"delay", "mix", 0.056}, {"reverb", "mix", 0.257} } },
        events = { { type = 1, bar = 7, beat = 4, div = 0.5, fb = 0.6, length = 1, chance = 0.8 } },
      },
      { name = "Breakdown Float", bars = 8,
        lanes = { { mod = "filter", key = "cut", seg = { {0, 1, 0, -0.35, 3}, {1, 7.125, -0.35, 0.3819, 2}, {7.125, 8, 0.3819, 0, 3} } },
                  { mod = "reverb", key = "mix", seg = { {0, 1, 0.09, 0.2246, 3}, {1, 6.25, 0.2246, 0.2517, 1}, {6.25, 8, 0.2517, 0.0989, 1} } },
                  { mod = "pump", key = "depth_db", seg = { {0, 1, 7, 0, 3}, {1, 8, 0, 7, 1} } },
                  { mod = "reverb", key = "decay", seg = { {0, 6, 4.5, 5.5, 1} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.217}, {"reverb", "mix", 0.069} }, B = { {"delay", "mix", 0.056}, {"reverb", "mix", 0.257} } },
      },
      { name = "Call and Response", bars = 8,
        lanes = { { mod = "pump", key = "depth_db", seg = { {0, 8, 7, 7, 0} } } },
        ab = { every = 1, A = { {"delay", "mix", 0.0285}, {"gate", "depth", 0.55} }, B = { {"delay", "mix", 0.2985}, {"gate", "depth", 0} } },
        events = { { type = 1, bar = 7, beat = 4, div = 0.75, fb = 0.6, length = 1, chance = 0.8 } },
      },
      { name = "Silence and Impact", bars = 8,
        lanes = { { mod = "filter", key = "cut", seg = { {6, 7, 0, 0.585, 2}, {7, 8, 0.585, 0, 3} } },
                  { mod = "reverb", key = "mix", seg = { {7, 8, 0.09, 0.2517, 1} } },
                  { mod = "pump", key = "depth_db", seg = { {0, 8, 7, 8, 5} } } },
        events = { { type = 1, bar = 7, beat = 4, div = 1, fb = 0.65, length = 1, chance = 0.8 } },
      },
      { name = "Future Wash", bars = 8,
        lanes = { { mod = "mod", key = "mix", seg = { {0, 7, 0.15, 0.3292, 3}, {7, 8, 0.3292, 0.15, 3} } },
                  { mod = "filter", key = "cut", seg = { {0, 8, -0.35, 0.13, 3} } },
                  { mod = "pump", key = "depth_db", seg = { {0, 8, 4, 5.5, 5} } } },
      },
    },
  },
  { id = "trap", name = "Trap", split = 100, phrase = 16, wet_cap = 0.00,
    base = {
      filter = { mode = 3, cut = -0.15, q = 1, lfo_bars = 0, lfo_oct = 0 },
      drive = { type = 1, amount = 0.22, tone = 8000, mix = 0.3 },
      crush = { bits = 12, div = 1, mix = 0.05 },
      mod = { type = 0, rate_bars = 4, depth = 0.3, fb = 0.2, stages = 4, mix = 0 },
      trem = { type = 0, div = 1, depth = 0, shape = 0 },
      gate = { pattern = {1,0,1,1,0,1,1,0,1,0,1,1,0,1,1,0}, div = 0.166667, depth = 0, swing = 0.5, release_ms = 20 },
      delay = { type = 0, div = 0.333333, fb = 0.35, hp = 250, lp = 3000, mix = 0.14, duck_db = 6 },
      reverb = { type = 0, size = 0.65, decay = 3, predelay_ms = 60, hp = 350, lp = 4000, mix = 0.14, duck_db = 8, gate_beats = 1 },
      pump = { rate = 1, depth_db = 0, release = 0.5, curve = 0.6 },
      glue = { ratio = 2, thresh_db = -16, attack_ms = 25, release_ms = 150, mix = 1 },
      width = { amount = 1.1 },
      tape = { wow = 0, flutter = 0, noise = 0, crackle = 0 },
    },
    programs = {
      { name = "Hat Roll Drive", bars = 4,
        lanes = { { mod = "gate", key = "depth", seg = { {0, 3.5, 0, 0.55, 4}, {3.5, 4, 0.55, 0, 3} } },
                  { mod = "delay", key = "fb", seg = { {0, 3.5, 0.3, 0.5188, 1}, {3.5, 4, 0.5188, 0.35, 3} } },
                  { mod = "filter", key = "cut", seg = { {0, 3.5, -0.15, 0.2481, 1}, {3.5, 4, 0.2481, -0.15, 3} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.2264}, {"reverb", "mix", 0.0968} }, B = { {"delay", "mix", 0.032}, {"reverb", "mix", 0.356} } },
      },
      { name = "Tape Stop Tag", bars = 8,
        lanes = { { mod = "delay", key = "mix", seg = { {6, 7, 0.14, 0.221, 1}, {7, 8, 0.221, 0.14, 3} } },
                  { mod = "drive", key = "amount", seg = { {0, 8, 0.22, 0.7, 5} } },
                  { mod = "drive", key = "mix", seg = { {0, 8, 0.3, 0.72, 5} } } },
        events = { { type = 2, bar = 7, beat = 4, beats = 1, chance = 0.7 } },
      },
      { name = "Dark Pocket", bars = 8,
        lanes = { { mod = "filter", key = "cut", seg = { {0, 2, -0.15, -0.35, 3}, {2, 7, -0.35, -0.35, 0}, {7, 8, -0.35, -0.15, 1} } },
                  { mod = "reverb", key = "mix", seg = { {0, 2, 0.14, 0.3628, 1}, {2, 7, 0.3628, 0.3628, 0}, {7, 8, 0.3628, 0.14, 1} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.2264}, {"reverb", "mix", 0.0968} }, B = { {"delay", "mix", 0.032}, {"reverb", "mix", 0.356} } },
      },
      { name = "Beat Switch", bars = 8,
        lanes = { { mod = "filter", key = "cut", seg = { {0, 1, -0.15, -0.35, 3}, {1, 8, -0.35, -0.35, 0} } },
                  { mod = "reverb", key = "size", seg = { {0, 1, 0.65, 0.95, 1}, {1, 8, 0.95, 0.95, 0} } },
                  { mod = "reverb", key = "mix", seg = { {0, 7, 0.14, 0.3526, 1}, {7, 8, 0.3526, 0.14, 3} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.1616} }, B = { {"delay", "mix", 0.086} } },
      },
      { name = "Stutter Fill", bars = 8,
        lanes = { { mod = "gate", key = "depth", seg = { {7, 8, 0, 0.55, 4} } },
                  { mod = "crush", key = "mix", seg = { {0, 8, 0.05, 0.5, 5} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.42}, {"reverb", "mix", 0} }, B = { {"delay", "mix", 0}, {"reverb", "mix", 0.42} } },
        events = { { type = 1, bar = 7, beat = 4, div = 0.333333, fb = 0.6, length = 1, chance = 0.8 } },
      },
    },
  },
  { id = "hiphop", name = "Hip-Hop / Boom-bap", split = 90, phrase = 16, wet_cap = 0.00,
    base = {
      filter = { mode = 0, cut = 0.9, q = 0.8, lfo_bars = 0, lfo_oct = 0 },
      drive = { type = 0, amount = 0.28, tone = 7500, mix = 0.4 },
      crush = { bits = 12, div = 1, mix = 0.1 },
      mod = { type = 0, rate_bars = 4, depth = 0.3, fb = 0.2, stages = 4, mix = 0 },
      trem = { type = 0, div = 1, depth = 0, shape = 0 },
      gate = { pattern = {1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1}, div = 0.25, depth = 0, swing = 0.58, release_ms = 40 },
      delay = { type = 4, div = 0.5, fb = 0.25, hp = 250, lp = 3000, mix = 0.1, duck_db = 6 },
      reverb = { type = 3, size = 0.35, decay = 1.1, predelay_ms = 10, hp = 350, lp = 5000, mix = 0.1, duck_db = 4, gate_beats = 1 },
      pump = { rate = 1, depth_db = 0, release = 0.5, curve = 0.6 },
      glue = { ratio = 2, thresh_db = -18, attack_ms = 30, release_ms = 150, mix = 1 },
      width = { amount = 1 },
      tape = { wow = 0.12, flutter = 0.05, noise = 0.12, crackle = 0.25 },
    },
    programs = {
      { name = "Verse and Hook", bars = 8,
        lanes = { { mod = "filter", key = "cut", seg = { {0, 1, 0.9, 0.64, 3}, {1, 1.875, 0.64, 0.965, 3}, {1.875, 8, 0.965, 0.965, 0} } },
                  { mod = "reverb", key = "mix", seg = { {0, 1, 0.1, 0.181, 3}, {1, 8, 0.181, 0.181, 0} } },
                  { mod = "tape", key = "wow", seg = { {0, 4, 0.12, 0.484, 3}, {4, 8, 0.484, 0.12, 3} } },
                  { mod = "tape", key = "crackle", seg = { {0, 4, 0.25, 0.37, 3}, {4, 8, 0.37, 0.25, 3} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.1756}, {"reverb", "mix", 0.0676} }, B = { {"delay", "mix", 0.019}, {"reverb", "mix", 0.276} } },
      },
      { name = "Dusty Drift", bars = 8,
        lanes = { { mod = "tape", key = "crackle", seg = { {0, 4, 0.25, 0.4, 3}, {4, 8, 0.4, 0.25, 3} } },
                  { mod = "tape", key = "noise", seg = { {0, 4, 0.12, 0.216, 3}, {4, 8, 0.216, 0.12, 3} } },
                  { mod = "tape", key = "wow", seg = { {0, 4, 0.12, 0.289, 3}, {4, 8, 0.289, 0.12, 3} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.1756}, {"reverb", "mix", 0.0676} }, B = { {"delay", "mix", 0.019}, {"reverb", "mix", 0.276} } },
      },
      { name = "Echo Out", bars = 4,
        lanes = { { mod = "delay", key = "mix", seg = { {3, 3.5, 0.1, 0.1945, 1}, {3.5, 4, 0.1945, 0.1, 3} } },
                  { mod = "drive", key = "amount", seg = { {0, 4, 0.28, 0.7, 5} } },
                  { mod = "drive", key = "mix", seg = { {0, 4, 0.4, 0.8, 5} } } },
        events = { { type = 1, bar = 3, beat = 1, div = 0.5, fb = 0.6, length = 1, chance = 0.8 } },
      },
      { name = "Tape Stop Turnaround", bars = 8,
        lanes = { { mod = "drive", key = "amount", seg = { {6, 7, 0.28, 0.3976, 1}, {7, 8, 0.3976, 0.28, 3} } },
                  { mod = "filter", key = "cut", seg = { {0, 4, 0.9, 0.5, 3}, {4, 8, 0.5, 0.9, 3} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.2021}, {"reverb", "mix", 0.0563} }, B = { {"delay", "mix", 0}, {"reverb", "mix", 0.276} } },
        events = { { type = 2, bar = 7, beat = 4, beats = 0.5, chance = 0.8 } },
      },
      { name = "Call and Response", bars = 8,
        lanes = { { mod = "crush", key = "mix", seg = { {0, 8, 0.1675, 0.1675, 0} } } },
        ab = { every = 2, A = { {"filter", "cut", 0.5} }, B = { {"filter", "cut", 1} } },
      },
    },
  },
  { id = "lofi", name = "Lo-fi", split = 100, phrase = 32, wet_cap = 0.00,
    base = {
      filter = { mode = 0, cut = 0.85, q = 0.8, lfo_bars = 0, lfo_oct = 0 },
      drive = { type = 0, amount = 0.35, tone = 6500, mix = 0.5 },
      crush = { bits = 12, div = 2, mix = 0.2 },
      mod = { type = 0, rate_bars = 8, depth = 0.15, fb = 0.1, stages = 4, mix = 0.15 },
      trem = { type = 0, div = 1, depth = 0, shape = 0 },
      gate = { pattern = {1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1}, div = 0.25, depth = 0, swing = 0.57, release_ms = 40 },
      delay = { type = 1, div = 0.5, fb = 0.25, hp = 250, lp = 2500, mix = 0.1, duck_db = 4 },
      reverb = { type = 3, size = 0.4, decay = 1.5, predelay_ms = 10, hp = 350, lp = 4500, mix = 0.12, duck_db = 4, gate_beats = 1 },
      pump = { rate = 1, depth_db = 0, release = 0.5, curve = 0.6 },
      glue = { ratio = 2, thresh_db = -20, attack_ms = 50, release_ms = 250, mix = 1 },
      width = { amount = 1 },
      tape = { wow = 0.3, flutter = 0.1, noise = 0.18, crackle = 0.3 },
    },
    programs = {
      { name = "Dust Fade", bars = 16,
        lanes = { { mod = "crush", key = "bits", seg = { {0, 16, 12, 10, 5} } },
                  { mod = "crush", key = "mix", seg = { {0, 16, 0.275, 0.5, 5} } },
                  { mod = "tape", key = "noise", seg = { {0, 16, 0.132, 0.25, 5} } },
                  { mod = "tape", key = "wow", seg = { {0, 16, 0.014, 0.43, 5} } },
                  { mod = "tape", key = "crackle", seg = { {0, 16, 0.3, 0.4, 5} } } },
      },
      { name = "Slow Wobble", bars = 8,
        lanes = { { mod = "tape", key = "wow", seg = { {0, 4, 0.3, 0.5, 3}, {4, 8, 0.5, 0.3, 3} } },
                  { mod = "tape", key = "flutter", seg = { {0, 4, 0.1, 0.05, 3}, {4, 8, 0.05, 0.1, 3} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.1864}, {"reverb", "mix", 0.0822} }, B = { {"delay", "mix", 0.019}, {"reverb", "mix", 0.336} } },
      },
      { name = "Rain Window", bars = 8,
        lanes = { { mod = "filter", key = "cut", seg = { {0, 4, 0.7408, 0.6, 3}, {4, 8, 0.6, 0.7408, 3} } },
                  { mod = "tape", key = "crackle", seg = { {0, 4, 0.3, 0.4, 3}, {4, 8, 0.4, 0.3, 3} } },
                  { mod = "reverb", key = "mix", seg = { {0, 4, 0.12, 0.3056, 3}, {4, 8, 0.3056, 0.12, 3} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.17}, {"reverb", "mix", 0.09} }, B = { {"delay", "mix", 0.035}, {"reverb", "mix", 0.294} } },
      },
      { name = "Call and Response", bars = 8,
        lanes = { { mod = "tape", key = "wow", seg = { {0, 8, 0.3, 0.3, 0} } } },
        ab = { every = 2, A = { {"filter", "cut", 0.6} }, B = { {"filter", "cut", 0.7486} } },
      },
      { name = "Tape Stop Tail", bars = 8,
        lanes = { { mod = "drive", key = "amount", seg = { {7, 8, 0.35, 0.6244, 1} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.2574}, {"reverb", "mix", 0.0512} }, B = { {"delay", "mix", 0}, {"reverb", "mix", 0.42} } },
        events = { { type = 2, bar = 7, beat = 4, beats = 1, chance = 0.8 } },
      },
    },
  },
  { id = "rnb", name = "R&B / Neo-soul", split = 90, phrase = 16, wet_cap = 0.00,
    base = {
      filter = { mode = 3, cut = 0, q = 0.9, lfo_bars = 0, lfo_oct = 0 },
      drive = { type = 0, amount = 0.2, tone = 8000, mix = 0.35 },
      crush = { bits = 16, div = 1, mix = 0 },
      mod = { type = 2, rate_bars = 6, depth = 0.25, fb = 0.2, stages = 4, mix = 0.12 },
      trem = { type = 0, div = 1, depth = 0.08, shape = 0 },
      gate = { pattern = {1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1}, div = 0.25, depth = 0, swing = 0.6, release_ms = 40 },
      delay = { type = 1, div = 1, fb = 0.3, hp = 250, lp = 2800, mix = 0.12, duck_db = 5 },
      reverb = { type = 0, size = 0.65, decay = 2.7, predelay_ms = 40, hp = 350, lp = 6000, mix = 0.15, duck_db = 5, gate_beats = 1 },
      pump = { rate = 1, depth_db = 0, release = 0.5, curve = 0.6 },
      glue = { ratio = 2, thresh_db = -20, attack_ms = 50, release_ms = 250, mix = 1 },
      width = { amount = 1.15 },
      tape = { wow = 0, flutter = 0, noise = 0, crackle = 0 },
    },
    programs = {
      { name = "Breath", bars = 8,
        lanes = { { mod = "trem", key = "depth", seg = { {0, 4, 0, 0.45, 3}, {4, 8, 0.45, 0, 3} } },
                  { mod = "mod", key = "mix", seg = { {0, 4, 0.12, 0.2225, 3}, {4, 8, 0.2225, 0.12, 3} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.17}, {"reverb", "mix", 0.122} }, B = { {"delay", "mix", 0.065}, {"reverb", "mix", 0.266} } },
      },
      { name = "Call and Response", bars = 8,
        lanes = { { mod = "trem", key = "depth", seg = { {0, 8, 0.08, 0.08, 0} } } },
        ab = { every = 2, A = { {"reverb", "mix", 0.018} }, B = { {"reverb", "mix", 0.322} } },
      },
      { name = "Echo Tag", bars = 8,
        lanes = { { mod = "delay", key = "mix", seg = { {7, 8, 0.12, 0.3013, 1} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.228}, {"reverb", "mix", 0.089} }, B = { {"delay", "mix", 0.014}, {"reverb", "mix", 0.322} } },
        events = { { type = 1, bar = 7, beat = 4, div = 1, fb = 0.6, length = 1, chance = 0.8 } },
      },
      { name = "Phaser Sway", bars = 16,
        lanes = { { mod = "mod", key = "rate_bars", seg = { {0, 16, 4, 8, 7} } },
                  { mod = "mod", key = "mix", seg = { {0, 16, 0.0546, 0.3019, 5} } } },
      },
      { name = "Late Night Bloom", bars = 8,
        lanes = { { mod = "filter", key = "cut", seg = { {0, 1, 0, -0.35, 3}, {1, 8, -0.35, 0, 3} } },
                  { mod = "reverb", key = "mix", seg = { {0, 1, 0.15, 0.0487, 3}, {1, 7.125, 0.0487, 0.3146, 3}, {7.125, 8, 0.3146, 0.15, 3} } },
                  { mod = "trem", key = "depth", seg = { {0, 8, 0, 0.185, 3} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.2064}, {"reverb", "mix", 0.1014} }, B = { {"delay", "mix", 0.0255}, {"reverb", "mix", 0.345} } },
      },
    },
  },
  { id = "pop", name = "Pop", split = 110, phrase = 16, wet_cap = 0.00,
    base = {
      filter = { mode = 3, cut = 0, q = 0.8, lfo_bars = 0, lfo_oct = 0 },
      drive = { type = 0, amount = 0.12, tone = 10000, mix = 0.25 },
      crush = { bits = 16, div = 1, mix = 0 },
      mod = { type = 0, rate_bars = 4, depth = 0.3, fb = 0.2, stages = 4, mix = 0 },
      trem = { type = 0, div = 1, depth = 0, shape = 0 },
      gate = { pattern = {1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1}, div = 0.25, depth = 0, swing = 0.5, release_ms = 40 },
      delay = { type = 4, div = 0.5, fb = 0.2, hp = 250, lp = 4500, mix = 0.09, duck_db = 6 },
      reverb = { type = 0, size = 0.5, decay = 1.6, predelay_ms = 20, hp = 350, lp = 7000, mix = 0.09, duck_db = 5, gate_beats = 1 },
      pump = { rate = 1, depth_db = 2.5, release = 0.5, curve = 0.5 },
      glue = { ratio = 1.8, thresh_db = -18, attack_ms = 30, release_ms = 200, mix = 1 },
      width = { amount = 1.15 },
      tape = { wow = 0, flutter = 0, noise = 0, crackle = 0 },
    },
    programs = {
      { name = "Drop-out Swell", bars = 4,
        lanes = { { mod = "filter", key = "cut", seg = { {1, 3, 0, -0.35, 3}, {3, 4, -0.35, -0.35, 0} } },
                  { mod = "width", key = "amount", seg = { {0, 2, 1.15, 1.9, 3}, {2, 4, 1.9, 1.15, 3} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.1994}, {"reverb", "mix", 0.0536} }, B = { {"delay", "mix", 0}, {"reverb", "mix", 0.276} } },
      },
      { name = "Call and Response", bars = 8,
        lanes = { { mod = "pump", key = "depth_db", seg = { {0, 8, 2.5, 2.5, 0} } },
                  { mod = "width", key = "amount", seg = { {0, 8, 0.126, 1.9, 5} } } },
        ab = { every = 2, A = { {"delay", "mix", 0} }, B = { {"delay", "mix", 0.276} } },
      },
      { name = "Hook Bloom", bars = 8,
        lanes = { { mod = "delay", key = "mix", seg = { {7, 8, 0.09, 0.276, 1} } },
                  { mod = "filter", key = "cut", seg = { {0, 4, 0, -0.35, 3}, {4, 8, -0.35, 0, 3} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.2377}, {"reverb", "mix", 0.0409} }, B = { {"delay", "mix", 0}, {"reverb", "mix", 0.276} } },
        events = { { type = 1, bar = 7, beat = 4, div = 1, fb = 0.6, length = 1, chance = 0.8 } },
      },
      { name = "Verse Narrow", bars = 16,
        lanes = { { mod = "width", key = "amount", seg = { {0, 2, 0.126, 1.3548, 3}, {2, 16, 1.3548, 1.3548, 0} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.276}, {"reverb", "mix", 0} }, B = { {"delay", "mix", 0}, {"reverb", "mix", 0.276} } },
      },
      { name = "Pre-Chorus Lift", bars = 8,
        lanes = { { mod = "filter", key = "cut", seg = { {0, 7, 0, 0.5687, 2}, {7, 8, 0.5687, 0, 3} } },
                  { mod = "reverb", key = "mix", seg = { {0, 7, 0.0697, 0.2647, 1}, {7, 8, 0.2647, 0.09, 3} } },
                  { mod = "width", key = "amount", seg = { {0, 7, 1.07, 1.49, 1}, {7, 8, 1.49, 1.15, 3} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.171}, {"reverb", "mix", 0.063} }, B = { {"delay", "mix", 0.0225}, {"reverb", "mix", 0.276} } },
      },
    },
  },
  { id = "funk", name = "Funk / Disco", split = 100, phrase = 16, wet_cap = 0.00,
    base = {
      filter = { mode = 3, cut = 0.05, q = 1.2, lfo_bars = 0, lfo_oct = 0 },
      drive = { type = 0, amount = 0.15, tone = 9500, mix = 0.3 },
      crush = { bits = 16, div = 1, mix = 0 },
      mod = { type = 2, rate_bars = 1, depth = 0.35, fb = 0.3, stages = 6, mix = 0.2 },
      trem = { type = 0, div = 1, depth = 0, shape = 0 },
      gate = { pattern = {1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1}, div = 0.25, depth = 0, swing = 0.56, release_ms = 40 },
      delay = { type = 4, div = 0.75, fb = 0.25, hp = 250, lp = 4000, mix = 0.1, duck_db = 5 },
      reverb = { type = 0, size = 0.45, decay = 1.5, predelay_ms = 20, hp = 350, lp = 7000, mix = 0.1, duck_db = 4, gate_beats = 1 },
      pump = { rate = 1, depth_db = 3, release = 0.5, curve = 0.5 },
      glue = { ratio = 2, thresh_db = -18, attack_ms = 30, release_ms = 200, mix = 1 },
      width = { amount = 1.15 },
      tape = { wow = 0, flutter = 0, noise = 0, crackle = 0 },
    },
    programs = {
      { name = "Call and Response", bars = 8,
        lanes = { { mod = "mod", key = "mix", seg = { {0, 8, 0.2, 0.2, 0} } } },
        ab = { every = 1, A = { {"filter", "cut", -0.35} }, B = { {"filter", "cut", 0.375} } },
      },
      { name = "Wah Chop", bars = 4,
        lanes = { { mod = "filter", key = "lfo_bars", seg = { {0, 4, 0.125, 0.125, 0} } },
                  { mod = "filter", key = "lfo_oct", seg = { {0, 3.5, 0, 0.875, 1}, {3.5, 4, 0.875, 0, 3} } },
                  { mod = "filter", key = "cut", seg = { {0, 3.5, 0.115, 0.3425, 1}, {3.5, 4, 0.3425, 0.05, 3} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.1864}, {"reverb", "mix", 0.0676} }, B = { {"delay", "mix", 0.019}, {"reverb", "mix", 0.316} } },
      },
      { name = "Phaser Funk", bars = 8,
        lanes = { { mod = "mod", key = "rate_bars", seg = { {0, 4, 1, 2, 3}, {4, 8, 2, 1, 3} } },
                  { mod = "mod", key = "mix", seg = { {0, 4, 0.2, 0, 3}, {4, 8, 0, 0.2, 3} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.2574}, {"reverb", "mix", 0.041} }, B = { {"delay", "mix", 0}, {"reverb", "mix", 0.322} } },
      },
      { name = "Break Echo", bars = 4,
        lanes = { { mod = "delay", key = "mix", seg = { {3, 3.5, 0.1, 0.26, 1}, {3.5, 4, 0.26, 0.1, 3} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.272}, {"reverb", "mix", 0.023} }, B = { {"delay", "mix", 0.023}, {"reverb", "mix", 0.272} } },
        events = { { type = 1, bar = 3, beat = 3, div = 0.75, fb = 0.6, length = 1, chance = 0.8 } },
      },
      { name = "Disco Filter", bars = 8,
        lanes = { { mod = "filter", key = "cut", seg = { {0, 1, 0.05, -0.35, 3}, {1, 8, -0.35, 0.05, 3} } },
                  { mod = "filter", key = "q", seg = { {0, 8, 1.4, 1.1, 1} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.1864}, {"reverb", "mix", 0.0676} }, B = { {"delay", "mix", 0.019}, {"reverb", "mix", 0.316} } },
      },
    },
  },
  { id = "afro", name = "Afrobeats / Amapiano / Latin", split = 90, phrase = 16, wet_cap = 0.00,
    base = {
      filter = { mode = 3, cut = 0, q = 0.8, lfo_bars = 0, lfo_oct = 0 },
      drive = { type = 0, amount = 0.15, tone = 9000, mix = 0.3 },
      crush = { bits = 16, div = 1, mix = 0 },
      mod = { type = 0, rate_bars = 8, depth = 0.2, fb = 0.1, stages = 4, mix = 0.08 },
      trem = { type = 0, div = 1, depth = 0, shape = 0 },
      gate = { pattern = {1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1}, div = 0.25, depth = 0, swing = 0.55, release_ms = 40 },
      delay = { type = 0, div = 0.75, fb = 0.25, hp = 250, lp = 4000, mix = 0.11, duck_db = 6 },
      reverb = { type = 0, size = 0.55, decay = 2, predelay_ms = 25, hp = 350, lp = 6500, mix = 0.12, duck_db = 5, gate_beats = 1 },
      pump = { rate = 1, depth_db = 1, release = 0.5, curve = 0.5 },
      glue = { ratio = 2, thresh_db = -18, attack_ms = 30, release_ms = 200, mix = 1 },
      width = { amount = 1.15 },
      tape = { wow = 0, flutter = 0, noise = 0, crackle = 0 },
    },
    programs = {
      { name = "Call and Response", bars = 8,
        lanes = { { mod = "mod", key = "mix", seg = { {0, 8, 0.08, 0.08, 0} } },
                  { mod = "width", key = "amount", seg = { {0, 8, 0.126, 1.9, 5} } } },
        ab = { every = 1, A = { {"delay", "mix", 0} }, B = { {"delay", "mix", 0.322} } },
      },
      { name = "Drop Out", bars = 8,
        lanes = { { mod = "filter", key = "cut", seg = { {6, 7, 0, -0.35, 3}, {7, 8, -0.35, -0.35, 0} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.322}, {"reverb", "mix", 0} }, B = { {"delay", "mix", 0}, {"reverb", "mix", 0.322} } },
      },
      { name = "Percussion Echo", bars = 4,
        lanes = { { mod = "delay", key = "mix", seg = { {0, 3.5, 0.073, 0.322, 3}, {3.5, 4, 0.322, 0.11, 3} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.2674}, {"reverb", "mix", 0.0512} }, B = { {"delay", "mix", 0}, {"reverb", "mix", 0.322} } },
        events = { { type = 1, bar = 3, beat = 4, div = 0.75, fb = 0.6, length = 1, chance = 0.8 } },
      },
      { name = "Pad Drift", bars = 8,
        lanes = { { mod = "mod", key = "mix", seg = { {0, 4, 0.08, 0.2378, 3}, {4, 8, 0.2378, 0.08, 3} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.175}, {"reverb", "mix", 0.092} }, B = { {"delay", "mix", 0.039}, {"reverb", "mix", 0.277} } },
      },
      { name = "Piano Swell", bars = 8,
        lanes = { { mod = "filter", key = "cut", seg = { {0, 7, 0, 0.455, 2}, {7, 8, 0.455, 0, 3} } },
                  { mod = "reverb", key = "mix", seg = { {0, 7, 0.0795, 0.2921, 1}, {7, 8, 0.2921, 0.12, 3} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.1964}, {"reverb", "mix", 0.0822} }, B = { {"delay", "mix", 0.0155}, {"reverb", "mix", 0.322} } },
      },
    },
  },
  { id = "reggae", name = "Reggae / Dub", split = 90, phrase = 16, wet_cap = 0.00,
    base = {
      filter = { mode = 3, cut = 0, q = 1.2, lfo_bars = 0, lfo_oct = 0 },
      drive = { type = 0, amount = 0.2, tone = 7500, mix = 0.3 },
      crush = { bits = 16, div = 1, mix = 0 },
      mod = { type = 2, rate_bars = 8, depth = 0.3, fb = 0.2, stages = 4, mix = 0.08 },
      trem = { type = 0, div = 1, depth = 0, shape = 0 },
      gate = { pattern = {1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1}, div = 0.25, depth = 0, swing = 0.57, release_ms = 40 },
      delay = { type = 2, div = 1.5, fb = 0.55, hp = 250, lp = 2200, mix = 0.12, duck_db = 8 },
      reverb = { type = 3, size = 0.5, decay = 2, predelay_ms = 5, hp = 350, lp = 5000, mix = 0.16, duck_db = 4, gate_beats = 1 },
      pump = { rate = 1, depth_db = 0, release = 0.5, curve = 0.6 },
      glue = { ratio = 2, thresh_db = -18, attack_ms = 30, release_ms = 200, mix = 1 },
      width = { amount = 1 },
      tape = { wow = 0, flutter = 0, noise = 0, crackle = 0 },
    },
    programs = {
      { name = "Spring Splash", bars = 8,
        lanes = { { mod = "reverb", key = "mix", seg = { {7, 8, 0.16, 0.3478, 1} } },
                  { mod = "filter", key = "cut", seg = { {0, 8, -0.325, 0.26, 5} } } },
        events = { { type = 1, bar = 7, beat = 2, div = 1, fb = 0.6, length = 1, chance = 0.8 } },
      },
      { name = "Call and Response", bars = 8,
        lanes = { { mod = "reverb", key = "mix", seg = { {0, 8, 0.1269, 0.1269, 0} } },
                  { mod = "drive", key = "amount", seg = { {0, 8, 0.2, 0.69, 5} } },
                  { mod = "drive", key = "mix", seg = { {0, 8, 0.3, 0.72, 5} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.035} }, B = { {"delay", "mix", 0.319} } },
      },
      { name = "Drop Out", bars = 8,
        lanes = { { mod = "filter", key = "cut", seg = { {0, 2.2, 0, -0.35, 3}, {2.2, 4.4, -0.35, -0.35, 0}, {4.4, 5.5, -0.35, 0, 1} } },
                  { mod = "reverb", key = "mix", seg = { {0, 4, 0.16, 0.3432, 1}, {4, 8, 0.3432, 0.16, 1} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.19}, {"reverb", "mix", 0.116} }, B = { {"delay", "mix", 0.043}, {"reverb", "mix", 0.334} } },
      },
      { name = "Echo Dive", bars = 8,
        lanes = { { mod = "delay", key = "fb", seg = { {0, 7, 0.4, 0.7063, 1}, {7, 8, 0.7063, 0.55, 3} } },
                  { mod = "delay", key = "mix", seg = { {0, 7, 0.0922, 0.3115, 3}, {7, 8, 0.3115, 0.12, 3} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.193}, {"reverb", "mix", 0.114} }, B = { {"delay", "mix", 0.039}, {"reverb", "mix", 0.342} } },
      },
      { name = "Dub Throw", bars = 8,
        lanes = { { mod = "delay", key = "hp", seg = { {6, 7, 250, 250, 0}, {7, 8, 250, 900, 1} } },
                  { mod = "delay", key = "mix", seg = { {6, 7, 0.12, 0.3093, 3}, {7, 8, 0.3093, 0.12, 1} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.185}, {"reverb", "mix", 0.12} }, B = { {"delay", "mix", 0.049}, {"reverb", "mix", 0.321} } },
        events = { { type = 1, bar = 6, beat = 4, div = 1, fb = 0.75, length = 2, chance = 0.9 } },
      },
    },
  },
  { id = "synthwave", name = "Synthwave", split = 100, phrase = 16, wet_cap = 0.00,
    base = {
      filter = { mode = 3, cut = 0, q = 0.9, lfo_bars = 0, lfo_oct = 0 },
      drive = { type = 0, amount = 0.2, tone = 9000, mix = 0.3 },
      crush = { bits = 14, div = 1, mix = 0.04 },
      mod = { type = 0, rate_bars = 4, depth = 0.35, fb = 0.2, stages = 4, mix = 0.2 },
      trem = { type = 0, div = 0.5, depth = 0, shape = 0 },
      gate = { pattern = {1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1}, div = 0.25, depth = 0, swing = 0.5, release_ms = 40 },
      delay = { type = 0, div = 0.75, fb = 0.4, hp = 250, lp = 5000, mix = 0.16, duck_db = 6 },
      reverb = { type = 5, size = 0.6, decay = 1.2, predelay_ms = 0, hp = 350, lp = 8000, mix = 0.12, duck_db = 3, gate_beats = 1 },
      pump = { rate = 1, depth_db = 3, release = 0.5, curve = 0.5 },
      glue = { ratio = 2, thresh_db = -18, attack_ms = 30, release_ms = 200, mix = 1 },
      width = { amount = 1.3 },
      tape = { wow = 0.05, flutter = 0.03, noise = 0.04, crackle = 0 },
    },
    programs = {
      { name = "Neon Pulse", bars = 8,
        lanes = { { mod = "trem", key = "depth", seg = { {0, 7, 0, 0.45, 3}, {7, 8, 0.45, 0, 3} } },
                  { mod = "pump", key = "depth_db", seg = { {0, 7, 3, 7.725, 1}, {7, 8, 7.725, 3, 3} } },
                  { mod = "mod", key = "mix", seg = { {0, 4, 0.2, 0.2329, 3}, {4, 8, 0.2329, 0.2, 3} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.217}, {"reverb", "mix", 0.094} }, B = { {"delay", "mix", 0.069}, {"reverb", "mix", 0.264} } },
      },
      { name = "Tape Slip", bars = 16,
        lanes = { { mod = "tape", key = "wow", seg = { {14, 15, 0.05, 0.2148, 1}, {15, 16, 0.2148, 0.05, 3} } },
                  { mod = "width", key = "amount", seg = { {0, 16, 0.276, 1.9, 5} } } },
        events = { { type = 2, bar = 15, beat = 4, beats = 1, chance = 0.8 } },
      },
      { name = "Gated Fill", bars = 8,
        lanes = { { mod = "reverb", key = "mix", seg = { {7, 8, 0.12, 0.1399, 1} } },
                  { mod = "reverb", key = "gate_beats", seg = { {7, 8, 1, 1.5, 1} } },
                  { mod = "trem", key = "depth", seg = { {0, 4, 0, 0.45, 3}, {4, 8, 0.45, 0, 3} } },
                  { mod = "mod", key = "mix", seg = { {0, 4, 0.2, 0.2388, 3}, {4, 8, 0.2388, 0.2, 3} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.216}, {"reverb", "mix", 0.094} }, B = { {"delay", "mix", 0.072}, {"reverb", "mix", 0.261} } },
      },
      { name = "Sunset Sweep", bars = 8,
        lanes = { { mod = "filter", key = "cut", seg = { {0, 1, 0, -0.35, 3}, {1, 8, -0.35, 0, 3} } },
                  { mod = "mod", key = "mix", seg = { {0, 1, 0.2, 0.141, 3}, {1, 8, 0.141, 0.2236, 1} } },
                  { mod = "reverb", key = "mix", seg = { {0, 7, 0.0964, 0.179, 1}, {7, 8, 0.179, 0.12, 3} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.233}, {"reverb", "mix", 0.088} }, B = { {"delay", "mix", 0.045}, {"reverb", "mix", 0.302} } },
      },
      { name = "Call and Response", bars = 8,
        lanes = { { mod = "filter", key = "q", seg = { {0, 8, 0.9, 0.9, 0} } } },
        ab = { every = 1, A = { {"delay", "mix", 0}, {"mod", "mix", 0.42} }, B = { {"delay", "mix", 0.42}, {"mod", "mix", 0} } },
      },
    },
  },
  { id = "ambient", name = "Ambient / Chill", split = 120, phrase = 32, wet_cap = 0.00,
    base = {
      filter = { mode = 0, cut = 0.92, q = 0.9, lfo_bars = 24, lfo_oct = 0.8 },
      drive = { type = 0, amount = 0, tone = 9000, mix = 0 },
      crush = { bits = 16, div = 1, mix = 0 },
      mod = { type = 0, rate_bars = 16, depth = 0.2, fb = 0.1, stages = 4, mix = 0.08 },
      trem = { type = 1, div = 4, depth = 0.12, shape = 0 },
      gate = { pattern = {1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1}, div = 0.25, depth = 0, swing = 0.5, release_ms = 40 },
      delay = { type = 1, div = 1.5, fb = 0.5, hp = 250, lp = 3000, mix = 0.1, duck_db = 4 },
      reverb = { type = 4, size = 0.95, decay = 10, predelay_ms = 60, hp = 350, lp = 8000, mix = 0.14, duck_db = 3, gate_beats = 1 },
      pump = { rate = 1, depth_db = 0, release = 0.5, curve = 0.6 },
      glue = { ratio = 1.5, thresh_db = -20, attack_ms = 60, release_ms = 300, mix = 1 },
      width = { amount = 1.45 },
      tape = { wow = 0.05, flutter = 0.02, noise = 0.02, crackle = 0 },
    },
    programs = {
      { name = "Tide", bars = 8,
        lanes = { { mod = "reverb", key = "mix", seg = { {0, 4, 0.14, 0.1647, 3}, {4, 8, 0.1647, 0.14, 3} } },
                  { mod = "filter", key = "cut", seg = { {0, 4, 0.92, 0.55, 3}, {4, 8, 0.55, 0.92, 3} } },
                  { mod = "trem", key = "depth", seg = { {0, 4, 0.12, 0.45, 3}, {4, 8, 0.45, 0.12, 3} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.152}, {"reverb", "mix", 0.1} }, B = { {"delay", "mix", 0.023}, {"reverb", "mix", 0.217} } },
      },
      { name = "Pan Drift", bars = 8,
        lanes = { { mod = "trem", key = "depth", seg = { {0, 1, 0.12, 0, 3}, {1, 7.125, 0, 0.45, 3}, {7.125, 8, 0.45, 0.12, 3} } },
                  { mod = "width", key = "amount", seg = { {0, 4, 1.45, 0.8356, 3}, {4, 8, 0.8356, 1.45, 3} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.1984}, {"reverb", "mix", 0.0613} }, B = { {"delay", "mix", 0}, {"reverb", "mix", 0.23} } },
      },
      { name = "Delay Cloud", bars = 16,
        lanes = { { mod = "delay", key = "fb", seg = { {0, 15, 0.4, 0.6812, 1}, {15, 16, 0.6812, 0.5, 3} } },
                  { mod = "delay", key = "mix", seg = { {0, 15, 0.1, 0.1237, 3}, {15, 16, 0.1237, 0.1, 3} } },
                  { mod = "delay", key = "hp", seg = { {0, 15, 250, 578.125, 1}, {15, 16, 578.125, 250, 3} } },
                  { mod = "trem", key = "depth", seg = { {0, 16, 0, 0.45, 5} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.2}, {"reverb", "mix", 0.035} }, B = { {"delay", "mix", 0.023}, {"reverb", "mix", 0.21} } },
      },
      { name = "Bloom", bars = 8,
        lanes = { { mod = "reverb", key = "mix", seg = { {2, 4, 0.1647, 0.1647, 3}, {4, 7, 0.1647, 0.1647, 1}, {7, 8, 0.1647, 0.14, 3} } },
                  { mod = "reverb", key = "decay", seg = { {2, 4, 10, 14, 1} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.14}, {"reverb", "mix", 0.108} }, B = { {"delay", "mix", 0.038}, {"reverb", "mix", 0.202} } },
        events = { { type = 1, bar = 2, beat = 1, div = 2, fb = 0.8, length = 2, chance = 0.8 } },
      },
      { name = "Call and Response", bars = 16,
        lanes = { { mod = "filter", key = "lfo_oct", seg = { {0, 16, 0.8, 0.8, 0} } },
                  { mod = "trem", key = "depth", seg = { {0, 16, 0, 0.45, 5} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.127}, {"reverb", "mix", 0.136} }, B = { {"delay", "mix", 0.09}, {"reverb", "mix", 0.167} } },
      },
    },
  },
  { id = "shoegaze", name = "Shoegaze / Dream Pop", split = 110, phrase = 32, wet_cap = 0.00,
    base = {
      filter = { mode = 0, cut = 0.9, q = 0.9, lfo_bars = 0, lfo_oct = 0 },
      drive = { type = 3, amount = 0.28, tone = 6500, mix = 0.4 },
      crush = { bits = 16, div = 1, mix = 0 },
      mod = { type = 0, rate_bars = 6, depth = 0.45, fb = 0.3, stages = 4, mix = 0.12 },
      trem = { type = 0, div = 1, depth = 0.18, shape = 0 },
      gate = { pattern = {1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1}, div = 0.25, depth = 0, swing = 0.5, release_ms = 40 },
      delay = { type = 1, div = 1.5, fb = 0.5, hp = 250, lp = 3000, mix = 0.08, duck_db = 4 },
      reverb = { type = 4, size = 0.95, decay = 7, predelay_ms = 20, hp = 350, lp = 7000, mix = 0.14, duck_db = 3, gate_beats = 1 },
      pump = { rate = 1, depth_db = 0, release = 0.5, curve = 0.6 },
      glue = { ratio = 2, thresh_db = -20, attack_ms = 40, release_ms = 250, mix = 1 },
      width = { amount = 1.5 },
      tape = { wow = 0.04, flutter = 0.02, noise = 0, crackle = 0 },
    },
    programs = {
      { name = "Swell Throw", bars = 4,
        lanes = { { mod = "reverb", key = "mix", seg = { {2, 3.5, 0.1448, 0.1448, 1}, {3.5, 4, 0.1448, 0.14, 3} } },
                  { mod = "width", key = "amount", seg = { {0, 4, 0.476, 1.9, 5} } } },
        events = { { type = 1, bar = 3, beat = 4, div = 2, fb = 0.8, length = 2, chance = 0.9 } },
      },
      { name = "Haze Dissolve", bars = 8,
        lanes = { { mod = "filter", key = "cut", seg = { {0, 7, 1, 0.55, 3}, {7, 8, 0.55, 0.9, 3} } },
                  { mod = "reverb", key = "mix", seg = { {0, 7, 0.1408, 0.1408, 1}, {7, 8, 0.1408, 0.14, 3} } },
                  { mod = "delay", key = "fb", seg = { {0, 7, 0.5, 0.6313, 1}, {7, 8, 0.6313, 0.5, 3} } },
                  { mod = "trem", key = "depth", seg = { {0, 4, 0.18, 0, 3}, {4, 8, 0, 0.18, 3} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.095}, {"reverb", "mix", 0.13} }, B = { {"delay", "mix", 0.065}, {"reverb", "mix", 0.156} } },
      },
      { name = "Wall Rise", bars = 8,
        lanes = { { mod = "reverb", key = "mix", seg = { {0, 7, 0.1403, 0.1405, 3}, {7, 8, 0.1405, 0.14, 3} } },
                  { mod = "mod", key = "mix", seg = { {0, 7, 0.1197, 0.1205, 3}, {7, 8, 0.1205, 0.12, 3} } },
                  { mod = "filter", key = "cut", seg = { {0, 1, 0.9, 0.55, 3}, {1, 8, 0.55, 1, 3} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.088}, {"reverb", "mix", 0.136} }, B = { {"delay", "mix", 0.072}, {"reverb", "mix", 0.149} } },
      },
      { name = "Tremolo Drift", bars = 8,
        lanes = { { mod = "trem", key = "depth", seg = { {0, 4, 0.18, 0.45, 3}, {4, 8, 0.45, 0.18, 3} } },
                  { mod = "mod", key = "mix", seg = { {0, 4, 0.12, 0.1207, 3}, {4, 8, 0.1207, 0.12, 3} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.088}, {"reverb", "mix", 0.136} }, B = { {"delay", "mix", 0.072}, {"reverb", "mix", 0.149} } },
      },
      { name = "Call and Response", bars = 16,
        lanes = { { mod = "trem", key = "depth", seg = { {0, 16, 0.18, 0.18, 0} } },
                  { mod = "mod", key = "mix", seg = { {0, 16, 0.12, 0.1246, 5} } } },
        ab = { every = 2, A = { {"mod", "mix", 0.124}, {"reverb", "mix", 0.136} }, B = { {"mod", "mix", 0.116}, {"reverb", "mix", 0.144} } },
      },
    },
  },
  { id = "liveband", name = "Rock / Indie / Country (Live Band)", split = 100, phrase = 16, wet_cap = 0.20,
    base = {
      filter = { mode = 3, cut = 0, q = 0.8, lfo_bars = 0, lfo_oct = 0 },
      drive = { type = 0, amount = 0.15, tone = 9500, mix = 0.25 },
      crush = { bits = 16, div = 1, mix = 0 },
      mod = { type = 0, rate_bars = 4, depth = 0.3, fb = 0.2, stages = 4, mix = 0 },
      trem = { type = 0, div = 1, depth = 0, shape = 0 },
      gate = { pattern = {1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1}, div = 0.25, depth = 0, swing = 0.5, release_ms = 40 },
      delay = { type = 4, div = 0.5, fb = 0.15, hp = 250, lp = 4000, mix = 0.07, duck_db = 6 },
      reverb = { type = 2, size = 0.4, decay = 1.2, predelay_ms = 15, hp = 350, lp = 7000, mix = 0.09, duck_db = 4, gate_beats = 1 },
      pump = { rate = 1, depth_db = 0, release = 0.5, curve = 0.6 },
      glue = { ratio = 2, thresh_db = -16, attack_ms = 25, release_ms = 180, mix = 1 },
      width = { amount = 1.05 },
      tape = { wow = 0, flutter = 0, noise = 0, crackle = 0 },
    },
    programs = {
      { name = "Steel Echo", bars = 4,
        lanes = { { mod = "delay", key = "mix", seg = { {3, 4, 0.07, 0.1044, 1} } },
                  { mod = "filter", key = "cut", seg = { {0, 4, -0.325, 0.26, 5} } } },
        events = { { type = 1, bar = 3, beat = 4, div = 1, fb = 0.6, length = 1, chance = 0.8 } },
      },
      { name = "Chorus Lift", bars = 8,
        lanes = { { mod = "reverb", key = "mix", seg = { {0, 8, 0.0556, 0.1244, 3} } },
                  { mod = "width", key = "amount", seg = { {0, 8, 0.97, 1.29, 3} } },
                  { mod = "glue", key = "thresh_db", seg = { {0, 4, -16, -32.8, 3}, {4, 8, -32.8, -16, 3} } },
                  { mod = "glue", key = "ratio", seg = { {0, 4, 2, 4.4, 3}, {4, 8, 4.4, 2, 3} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.094}, {"reverb", "mix", 0.066} }, B = { {"delay", "mix", 0.022}, {"reverb", "mix", 0.126} } },
      },
      { name = "Verse Dry", bars = 8,
        lanes = { { mod = "reverb", key = "mix", seg = { {0, 1, 0.09, 0, 3}, {1, 8, 0, 0, 0} } },
                  { mod = "delay", key = "mix", seg = { {0, 8, 0.0497, 0.0497, 0} } },
                  { mod = "glue", key = "thresh_db", seg = { {0, 4, -16, -32.8, 3}, {4, 8, -32.8, -16, 3} } },
                  { mod = "glue", key = "ratio", seg = { {0, 4, 2, 4.4, 3}, {4, 8, 4.4, 2, 3} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.097}, {"reverb", "mix", 0.063} }, B = { {"delay", "mix", 0.016}, {"reverb", "mix", 0.1305} } },
      },
      { name = "Echo Out", bars = 4,
        lanes = { { mod = "delay", key = "mix", seg = { {3, 3.5, 0.07, 0.1048, 1}, {3.5, 4, 0.1048, 0.07, 3} } },
                  { mod = "trem", key = "depth", seg = { {0, 2, 0, 0.45, 3}, {2, 4, 0.45, 0, 3} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.102}, {"reverb", "mix", 0.058} }, B = { {"delay", "mix", 0.008}, {"reverb", "mix", 0.132} } },
        events = { { type = 1, bar = 3, beat = 4, div = 1, fb = 0.6, length = 1, chance = 0.8 } },
      },
      { name = "Tremolo Swell", bars = 8,
        lanes = { { mod = "trem", key = "depth", seg = { {0, 4, 0, 0.45, 3}, {4, 8, 0.45, 0, 3} } },
                  { mod = "width", key = "amount", seg = { {0, 8, 0.026, 1.9, 5} } } },
      },
      { name = "Call and Response", bars = 8,
        lanes = { { mod = "filter", key = "q", seg = { {0, 8, 0.8, 0.8, 0} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.138}, {"reverb", "mix", 0} }, B = { {"delay", "mix", 0}, {"reverb", "mix", 0.138} } },
      },
    },
  },
  { id = "metal", name = "Metal", split = 100, phrase = 16, wet_cap = 0.00,
    base = {
      filter = { mode = 3, cut = 0, q = 0.9, lfo_bars = 0, lfo_oct = 0 },
      drive = { type = 3, amount = 0.12, tone = 8000, mix = 0.2 },
      crush = { bits = 16, div = 1, mix = 0 },
      mod = { type = 0, rate_bars = 4, depth = 0.3, fb = 0.2, stages = 4, mix = 0 },
      trem = { type = 0, div = 1, depth = 0, shape = 0 },
      gate = { pattern = {1,1,1,1,0,1,1,1,1,0,1,1,1,1,0,1}, div = 0.25, depth = 0, swing = 0.5, release_ms = 80 },
      delay = { type = 4, div = 0.5, fb = 0.2, hp = 300, lp = 4000, mix = 0.06, duck_db = 8 },
      reverb = { type = 2, size = 0.3, decay = 0.8, predelay_ms = 10, hp = 350, lp = 6500, mix = 0.06, duck_db = 6, gate_beats = 1 },
      pump = { rate = 1, depth_db = 0, release = 0.5, curve = 0.6 },
      glue = { ratio = 3, thresh_db = -16, attack_ms = 15, release_ms = 120, mix = 1 },
      width = { amount = 1 },
      tape = { wow = 0, flutter = 0, noise = 0, crackle = 0 },
    },
    programs = {
      { name = "Reverb Ring-out", bars = 4,
        lanes = { { mod = "reverb", key = "mix", seg = { {3, 3.5, 0.06, 0.114, 1}, {3.5, 4, 0.114, 0.06, 3} } },
                  { mod = "reverb", key = "decay", seg = { {3, 4, 0.8, 1.6, 1} } },
                  { mod = "drive", key = "amount", seg = { {0, 2, 0.12, 0.61, 3}, {2, 4, 0.61, 0.12, 3} } },
                  { mod = "drive", key = "mix", seg = { {0, 2, 0.2, 0.62, 3}, {2, 4, 0.62, 0.2, 3} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.1032}, {"reverb", "mix", 0.0384} }, B = { {"delay", "mix", 0.006}, {"reverb", "mix", 0.161} } },
      },
      { name = "Breakdown Drop", bars = 8,
        lanes = { { mod = "filter", key = "cut", seg = { {0, 4, 0, -0.35, 3}, {4, 8, -0.35, -0.35, 0} } },
                  { mod = "gate", key = "depth", seg = { {0, 7, 0, 0.55, 4}, {7, 8, 0.55, 0, 3} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.1032}, {"reverb", "mix", 0.0384} }, B = { {"delay", "mix", 0.006}, {"reverb", "mix", 0.161} } },
      },
      { name = "Gate Chug", bars = 8,
        lanes = { { mod = "gate", key = "depth", seg = { {0, 7, 0, 0.55, 3}, {7, 8, 0.55, 0, 3} } },
                  { mod = "gate", key = "release_ms", seg = { {0, 8, 80, 40, 1} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.1387}, {"reverb", "mix", 0.001} }, B = { {"delay", "mix", 0}, {"reverb", "mix", 0.161} } },
      },
      { name = "Call and Response", bars = 8,
        lanes = { { mod = "drive", key = "amount", seg = { {0, 8, 0.12, 0.12, 0} } } },
        ab = { every = 1, A = { {"gate", "depth", 0.55} }, B = { {"gate", "depth", 0} } },
      },
      { name = "Intro Wash", bars = 8,
        lanes = { { mod = "filter", key = "cut", seg = { {0, 7, 0, 0.6825, 2}, {7, 8, 0.6825, 0, 3} } },
                  { mod = "reverb", key = "mix", seg = { {0, 7, 0.06, 0.1545, 1}, {7, 8, 0.1545, 0.06, 3} } } },
      },
    },
  },
  { id = "jazz", name = "Jazz", split = 90, phrase = 32, wet_cap = 0.20,
    base = {
      filter = { mode = 3, cut = 0, q = 0.7, lfo_bars = 0, lfo_oct = 0 },
      drive = { type = 0, amount = 0.07, tone = 10000, mix = 0.2 },
      crush = { bits = 16, div = 1, mix = 0 },
      mod = { type = 0, rate_bars = 4, depth = 0.3, fb = 0.2, stages = 4, mix = 0 },
      trem = { type = 0, div = 1, depth = 0, shape = 0 },
      gate = { pattern = {1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1}, div = 0.25, depth = 0, swing = 0.5, release_ms = 40 },
      delay = { type = 1, div = 0.666667, fb = 0.15, hp = 250, lp = 3500, mix = 0.05, duck_db = 6 },
      reverb = { type = 1, size = 0.55, decay = 1.8, predelay_ms = 25, hp = 350, lp = 8000, mix = 0.08, duck_db = 4, gate_beats = 1 },
      pump = { rate = 1, depth_db = 0, release = 0.5, curve = 0.6 },
      glue = { ratio = 1.3, thresh_db = -14, attack_ms = 40, release_ms = 250, mix = 1 },
      width = { amount = 1 },
      tape = { wow = 0, flutter = 0, noise = 0, crackle = 0 },
    },
    programs = {
      { name = "Tag Echo", bars = 4,
        lanes = { { mod = "delay", key = "mix", seg = { {3, 3.5, 0.05, 0.091, 1}, {3.5, 4, 0.091, 0.05, 3} } },
                  { mod = "drive", key = "amount", seg = { {0, 4, 0.07, 0.7, 5} } },
                  { mod = "drive", key = "mix", seg = { {0, 4, 0.2, 0.788, 5} } } },
        events = { { type = 1, bar = 3, beat = 4, div = 0.666667, fb = 0.6, length = 1, chance = 0.8 } },
      },
      { name = "Call and Response", bars = 8,
        lanes = { { mod = "filter", key = "q", seg = { {0, 8, 0.7, 0.7, 0} } },
                  { mod = "trem", key = "depth", seg = { {0, 8, 0.1125, 0.45, 5} } } },
        ab = { every = 2, A = { {"delay", "mix", 0}, {"reverb", "mix", 0} }, B = { {"delay", "mix", 0.05}, {"reverb", "mix", 0.138} } },
      },
      { name = "Room Breath", bars = 8,
        lanes = { { mod = "reverb", key = "mix", seg = { {0, 4, 0.08, 0, 3}, {4, 8, 0, 0.08, 3} } },
                  { mod = "trem", key = "depth", seg = { {0, 4, 0, 0.45, 3}, {4, 8, 0.45, 0, 3} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.1189}, {"reverb", "mix", 0.0307} }, B = { {"delay", "mix", 0}, {"reverb", "mix", 0.138} } },
      },
      { name = "Late Set Warm", bars = 8,
        lanes = { { mod = "filter", key = "cut", seg = { {0, 4, 0, -0.35, 3}, {4, 8, -0.35, 0, 3} } },
                  { mod = "drive", key = "amount", seg = { {0, 4, 0.07, 0.2072, 3}, {4, 8, 0.2072, 0.07, 3} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.1189}, {"reverb", "mix", 0.0307} }, B = { {"delay", "mix", 0}, {"reverb", "mix", 0.138} } },
      },
      { name = "Solo Space", bars = 8,
        lanes = { { mod = "delay", key = "mix", seg = { {0, 7, 0.0309, 0.1149, 3}, {7, 8, 0.1149, 0.05, 3} } },
                  { mod = "trem", key = "depth", seg = { {0, 4, 0, 0.45, 3}, {4, 8, 0.45, 0, 3} } } },
        ab = { every = 2, A = { {"delay", "mix", 0.09}, {"reverb", "mix", 0.049} }, B = { {"delay", "mix", 0.006}, {"reverb", "mix", 0.131} } },
      },
    },
  },
}
-- END GENRE DATA

local GENRE_SCALE = {}
for gi = 1, #GENRES do GENRE_SCALE[GENRES[gi].name] = gi - 1 end

function dsp_params()
	return {
		{ ["type"] = "input", name = "Genre",           min = 0,    max = #GENRES - 1, default = 0, integer = true, scalepoints = GENRE_SCALE }, -- 0
		{ ["type"] = "input", name = "Program",         min = 0,    max = 7,     default = 1, integer = true }, -- 1
		{ ["type"] = "input", name = "Intensity",       min = 0.0,  max = 1.0,   default = 0.60 }, -- 2
		{ ["type"] = "input", name = "Phrase Bars",     min = 0,    max = 5,     default = 0, integer = true, scalepoints = {
			["Genre default"] = 0, ["4"] = 1, ["8"] = 2, ["16"] = 3, ["32"] = 4, ["64"] = 5
		}}, -- 3
		{ ["type"] = "input", name = "Call & Response", min = 0.0,  max = 1.0,   default = 0.50 }, -- 4
		{ ["type"] = "input", name = "Throw Chance",    min = 0.0,  max = 1.0,   default = 0.50 }, -- 5
		{ ["type"] = "input", name = "Dry/Wet",         min = 0.0,  max = 1.0,   default = 1.00 }, -- 6
		{ ["type"] = "input", name = "Keep Lows",       min = 0,    max = 1,     default = 1, integer = true, toggled = true }, -- 7
		{ ["type"] = "input", name = "Split Hz",        min = 0.0,  max = 200.0, default = 110.0, unit = "Hz" }, -- 8 (0 = genre value)
		{ ["type"] = "input", name = "Host BPM",        min = 20.0, max = 999.0, default = 120.0 }, -- 9
		{ ["type"] = "input", name = "Filter",          min = -1.0, max = 1.0,   default = 0.0 }, -- 10
		{ ["type"] = "input", name = "Drive",           min = -1.0, max = 1.0,   default = 0.0 }, -- 11
		{ ["type"] = "input", name = "Crush",           min = -1.0, max = 1.0,   default = 0.0 }, -- 12
		{ ["type"] = "input", name = "Mod",             min = -1.0, max = 1.0,   default = 0.0 }, -- 13
		{ ["type"] = "input", name = "Tremolo",         min = -1.0, max = 1.0,   default = 0.0 }, -- 14
		{ ["type"] = "input", name = "Gate",            min = -1.0, max = 1.0,   default = 0.0 }, -- 15
		{ ["type"] = "input", name = "Delay",           min = -1.0, max = 1.0,   default = 0.0 }, -- 16
		{ ["type"] = "input", name = "Reverb",          min = -1.0, max = 1.0,   default = 0.0 }, -- 17
		{ ["type"] = "input", name = "Pump",            min = -1.0, max = 1.0,   default = 0.0 }, -- 18
		{ ["type"] = "input", name = "Width",           min = -1.0, max = 1.0,   default = 0.0 }, -- 19
		{ ["type"] = "input", name = "Tape",            min = -1.0, max = 1.0,   default = 0.0 }, -- 20
		{ ["type"] = "input", name = "Glue",            min = -1.0, max = 1.0,   default = 0.0 }, -- 21
		{ ["type"] = "input", name = "Ceiling dB",      min = -6.0, max = 0.0,   default = -1.0, unit = "dB" }, -- 22
		{ ["type"] = "input", name = "Throw Now",       min = 0,    max = 1000,  default = 0, integer = true }, -- 23
		{ ["type"] = "input", name = "Tape Stop Now",   min = 0,    max = 1000,  default = 0, integer = true }, -- 24
		{ ["type"] = "input", name = "Snap Home",       min = 0,    max = 1000,  default = 0, integer = true }, -- 25
	}
end

-- ---------------------------------------------------------------------------
-- Basics
-- ---------------------------------------------------------------------------
local floor, exp, sin, cos, tan, abs, sqrt, log = math.floor, math.exp, math.sin, math.cos, math.tan, math.abs, math.sqrt, math.log
local min, max = math.min, math.max
local PI = math.pi
local TWO_PI = 2.0 * math.pi
local DNRM = 1e-18          -- anti-denormal offset (far below any audible level)
local SUB = 32              -- control sub-block, in samples

local srate = 48000.0
local cmem = nil
local cmem_size = 0

-- a NaN (a broken automation point, a bad upstream sample) lands on the low bound instead of passing through
local function clamp(x, lo, hi)
	if x ~= x or x < lo then return lo elseif x > hi then return hi else return x end
end

local function tanh_a(x)
	if x > 3.0 then return 1.0 elseif x < -3.0 then return -1.0 end
	local x2 = x * x
	return x * (27.0 + x2) / (27.0 + 9.0 * x2)
end
local TUBE_OFS = tanh_a(0.22)

local function hash01(a, b, c, d)
	local x = sin(a * 12.9898 + b * 78.233 + c * 37.719 + d * 4.581) * 43758.5453
	return x - floor(x)
end

local function zero(buf, n)
	for i = 1, n do buf[i] = 0.0 end
end

-- TPT state-variable filter step: returns low-pass and band-pass
local function svf_tick(st, o, a1, a2, a3, x)
	local ic1, ic2 = st[o], st[o + 1]
	local v3 = x + DNRM - ic2
	local v1 = a1 * ic1 + a2 * v3
	local v2 = ic2 + a2 * ic1 + a3 * v3
	st[o] = 2.0 * v1 - ic1
	st[o + 1] = 2.0 * v2 - ic2
	return v2, v1
end

local function svf_coeff(fc, k)
	local g = tan(PI * clamp(fc, 15.0, srate * 0.45) / srate)
	local a1 = 1.0 / (1.0 + g * (g + k))
	return a1, g * a1, g * g * a1
end

-- linear-interpolated fractional read from a circular buffer (w = next write slot, d = delay in samples >= 1)
local function rdf(buf, n, w, d)
	local p = w - d
	local i = floor(p)
	local f = p - i
	if i < 1 then i = i + n end
	local j = i + 1
	if j > n then j = 1 end
	return buf[i] * (1.0 - f) + buf[j] * f
end

-- ---------------------------------------------------------------------------
-- Parameter keys (every numeric key of the genre data's base table)
-- { module, key, short name, lo, hi, neutral default, counts as a wet amount }
-- ---------------------------------------------------------------------------
local KEYDEFS = {
	{ "filter", "cut",         "f_cut",  -1.0, 1.0,   0.0,  0 },
	{ "filter", "q",           "f_q",     0.5, 14.0,  0.9,  0 },
	{ "filter", "lfo_bars",    "f_lb",    0.0, 32.0,  0.0,  0 },
	{ "filter", "lfo_oct",     "f_lo",    0.0, 3.0,   0.0,  0 },
	{ "drive",  "amount",      "d_amt",   0.0, 1.0,   0.0,  0 },
	{ "drive",  "tone",        "d_tone",  500.0, 20000.0, 9000.0, 0 },
	{ "drive",  "mix",         "d_mix",   0.0, 1.0,   0.0,  1 },
	{ "crush",  "bits",        "c_bits",  4.0, 16.0,  16.0, 0 },
	{ "crush",  "div",         "c_div",   1.0, 16.0,  1.0,  0 },
	{ "crush",  "mix",         "c_mix",   0.0, 1.0,   0.0,  1 },
	{ "mod",    "rate_bars",   "m_rate",  0.0, 32.0,  2.0,  0 },
	{ "mod",    "depth",       "m_depth", 0.0, 1.0,   0.3,  0 },
	{ "mod",    "fb",          "m_fb",    0.0, 0.85,  0.2,  0 },
	{ "mod",    "stages",      "m_st",    2.0, 8.0,   4.0,  0 },
	{ "mod",    "mix",         "m_mix",   0.0, 1.0,   0.0,  1 },
	{ "trem",   "div",         "t_div",   0.0625, 8.0, 0.5, 0 },
	{ "trem",   "depth",       "t_depth", 0.0, 1.0,   0.0,  1 },
	{ "gate",   "div",         "g_div",   0.0625, 2.0, 0.25, 0 },
	{ "gate",   "depth",       "g_depth", 0.0, 1.0,   0.0,  1 },
	{ "gate",   "swing",       "g_swing", 0.5, 0.75,  0.5,  0 },
	{ "gate",   "release_ms",  "g_rel",   1.0, 500.0, 12.0, 0 },
	{ "delay",  "div",         "y_div",   0.0625, 8.0, 0.75, 0 },
	{ "delay",  "fb",          "y_fb",    0.0, 0.85,  0.3,  0 },
	{ "delay",  "hp",          "y_hp",    20.0, 2000.0, 200.0, 0 },
	{ "delay",  "lp",          "y_lp",    500.0, 20000.0, 4000.0, 0 },
	{ "delay",  "mix",         "y_mix",   0.0, 1.0,   0.0,  1 },
	{ "delay",  "duck_db",     "y_duck",  0.0, 24.0,  0.0,  0 },
	{ "reverb", "size",        "r_size",  0.1, 2.0,   0.5,  0 },
	{ "reverb", "decay",       "r_dec",   0.1, 20.0,  1.6,  0 },
	{ "reverb", "predelay_ms", "r_pre",   0.0, 200.0, 20.0, 0 },
	{ "reverb", "hp",          "r_hp",    20.0, 2000.0, 250.0, 0 },
	{ "reverb", "lp",          "r_lp",    500.0, 20000.0, 6000.0, 0 },
	{ "reverb", "mix",         "r_mix",   0.0, 1.0,   0.0,  1 },
	{ "reverb", "duck_db",     "r_duck",  0.0, 24.0,  0.0,  0 },
	{ "reverb", "gate_beats",  "r_gate",  0.125, 8.0, 1.0,  0 },
	{ "pump",   "rate",        "p_rate",  0.25, 8.0,  1.0,  0 },
	{ "pump",   "depth_db",    "p_depth", 0.0, 24.0,  0.0,  1 },
	{ "pump",   "release",     "p_rel",   0.05, 1.0,  0.6,  0 },
	{ "pump",   "curve",       "p_curve", 0.0, 1.0,   0.5,  0 },
	{ "glue",   "ratio",       "l_ratio", 1.0, 20.0,  1.0,  0 },
	{ "glue",   "thresh_db",   "l_thr",   -48.0, 0.0, -18.0, 0 },
	{ "glue",   "attack_ms",   "l_att",   0.1, 200.0, 30.0, 0 },
	{ "glue",   "release_ms",  "l_rel",   5.0, 2000.0, 200.0, 0 },
	{ "glue",   "mix",         "l_mix",   0.0, 1.0,   1.0,  0 },
	{ "width",  "amount",      "w_amt",   0.0, 2.0,   1.0,  0 },
	{ "tape",   "wow",         "k_wow",   0.0, 1.0,   0.0,  1 },
	{ "tape",   "flutter",     "k_flut",  0.0, 1.0,   0.0,  1 },
	{ "tape",   "noise",       "k_noise", 0.0, 1.0,   0.0,  1 },
	{ "tape",   "crackle",     "k_crack", 0.0, 1.0,   0.0,  1 },
}
local NK = #KEYDEFS
local K, KIDX, KLO, KHI, KDEF, KWET = {}, {}, {}, {}, {}, {}
for i = 1, NK do
	local d = KEYDEFS[i]
	K[d[3]] = i
	KIDX[d[1] .. "." .. d[2]] = i
	KLO[i], KHI[i], KDEF[i], KWET[i] = d[4], d[5], d[6], (d[7] == 1)
end

-- ---------------------------------------------------------------------------
-- Genre resolution (done once at init, so genre changes allocate nothing)
-- ---------------------------------------------------------------------------
local NG = #GENRES
local RG = {}

local function en_of(t, k, d)
	local v = t and t[k]
	if type(v) == "number" then return floor(v + 0.5) end
	return d
end

local function resolve_all()
	NG = #GENRES
	for gi = 1, NG do
		local g = GENRES[gi]
		local b = g.base or {}
		local r = { base = {}, pat = {}, progs = {}, split = g.split or 110.0, phrase = g.phrase or 8,
			cap = g.wet_cap or 0.0 }
		for i = 1, NK do
			local d = KEYDEFS[i]
			local m = b[d[1]]
			local v = (type(m) == "table") and m[d[2]] or nil
			r.base[i] = (type(v) == "number") and clamp(v, KLO[i], KHI[i]) or KDEF[i]
		end
		r.fmode = clamp(en_of(b.filter, "mode", 3), 0, 3)
		r.dtype = clamp(en_of(b.drive, "type", 0), 0, 3)
		r.mtype = clamp(en_of(b.mod, "type", 0), 0, 2)
		r.ttype = clamp(en_of(b.trem, "type", 0), 0, 1)
		r.tshape = clamp(en_of(b.trem, "shape", 0), 0, 1)
		r.ytype = clamp(en_of(b.delay, "type", 0), 0, 4)
		r.rtype = clamp(en_of(b.reverb, "type", 0), 0, 5)
		local pat = b.gate and b.gate.pattern
		for s = 1, 16 do
			local v = (type(pat) == "table") and pat[s] or 1
			r.pat[s] = (v ~= 0 and v ~= false and v ~= nil) and 1 or 0
		end
		for pi = 1, #(g.programs or {}) do
			local pr = g.programs[pi]
			local rp = { bars = max(1, pr.bars or r.phrase), lanes = {}, ev = {}, ab_every = 0,
				ai = {}, av = {}, bi = {}, bv = {} }
			for li = 1, #(pr.lanes or {}) do
				local ln = pr.lanes[li]
				local idx = KIDX[tostring(ln.mod) .. "." .. tostring(ln.key)]
				if idx and type(ln.seg) == "table" and #ln.seg > 0 then
					rp.lanes[#rp.lanes + 1] = { idx = idx, seg = ln.seg, n = #ln.seg, seed = gi * 7 + pi * 13 + li }
				end
			end
			if pr.ab then
				rp.ab_every = max(1, pr.ab.every or 1)
				for _, e in ipairs(pr.ab.A or {}) do
					local idx = KIDX[tostring(e[1]) .. "." .. tostring(e[2])]
					if idx then rp.ai[#rp.ai + 1] = idx; rp.av[#rp.av + 1] = clamp(e[3], KLO[idx], KHI[idx]) end
				end
				for _, e in ipairs(pr.ab.B or {}) do
					local idx = KIDX[tostring(e[1]) .. "." .. tostring(e[2])]
					if idx then rp.bi[#rp.bi + 1] = idx; rp.bv[#rp.bv + 1] = clamp(e[3], KLO[idx], KHI[idx]) end
				end
			end
			for ei = 1, #(pr.events or {}) do
				local e = pr.events[ei]
				local t = e.type or 0
				if t >= 1 and t <= 3 then
					rp.ev[#rp.ev + 1] = { type = t, trig = (e.bar or 0) * 4.0 + ((e.beat or 1) - 1.0),
						div = e.div or 1.0, fb = e.fb or 0.6, length = e.length or 1, beats = e.beats or 1.0,
						chance = e.chance or 1.0, id = ei }
				end
			end
			r.progs[pi] = rp
		end
		RG[gi] = r
	end
end

-- ---------------------------------------------------------------------------
-- Engine state
-- ---------------------------------------------------------------------------
local P = { genre = 1, prog = 0, inten = 0.6, phr = 0, cr = 0.5, tch = 0.5, wet = 1.0, keep = true, split = 110.0,
	bpm = 120.0, ceil = 0.891, trim = {}, c_thr = 0, c_ts = 0, c_snap = 0 }
for i = 1, 12 do P.trim[i] = 0.0 end

local S = { genre = -1, prog = -1, fbeat = 0.0, first = true, lw = 1.0, snap_end = -1.0, abw = 0.0,
	split = -1.0, nanflag = false, samp = 0.0, bpm = 120.0, ts_pend = false, thr_pend = false,
	rng = 12345.0 }
local BASE, TGT, CUR, PRV = {}, {}, {}, {}
for i = 1, NK do BASE[i] = KDEF[i]; TGT[i] = KDEF[i]; CUR[i] = KDEF[i]; PRV[i] = KDEF[i] end
local RGc = nil     -- resolved current genre
local RPc = nil     -- resolved current program (nil = Static)

local CFG = {}      -- block-constant coefficients
local E = { env = 0.0, att = 0.02, rel = 0.0003 }  -- dry envelope for ducking

-- module state tables
local SPL = { st = { 0, 0, 0, 0, 0, 0, 0, 0 }, a1 = 0, a2 = 0, a3 = 0 }
local F   = { on = false, st = { 0, 0, 0, 0, 0, 0, 0, 0 }, t = 0, two = false, a1 = 0, a2 = 0, a3 = 0, b1 = 0, b2 = 0, b3 = 0,
	kA = 1.4142, kB = 1.0, gc = 1.0 }
local D   = { on = false, g = 1.0, comp = 1.0, t = 0, ta = 0.5, m0 = 0.0, dm = 0.0, dcr = 0.995,
	lp1 = 0.0, lp2 = 0.0, xm1 = 0.0, ym1 = 0.0, xm2 = 0.0, ym2 = 0.0,
	os1 = { 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0 }, os2 = { 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0 } }
local C   = { on = false, q = 1.0, div = 1, cnt = 0, hl = 0.0, hr = 0.0, m0 = 0.0, dm = 0.0 }
local M   = { on = false, t = 0, ph = 0.0, inc = 0.0, depth = 0.3, fb = 0.2, m0 = 0.0, dm = 0.0, w = 1, n = 1024,
	bl = nil, br = nil, fbl = 0.0, fbr = 0.0, nst = 4, ap = 0.0, apl = {}, apr = {}, fl = 0.0, fr = 0.0 }
local T   = { on = false, ty = 0, sh = 0, ph = 0.0, inc = 0.0, d0 = 0.0, dd = 0.0 }
local CK  = { b0 = 0.0, bps = 0.0 }   -- beat position at the sub-block start, beats per sample
local GT  = { on = false, pat = {}, div = 0.25, swing = 0.5, depth = 0.0, ra = 0.01, aa = 0.1, g = 1.0 }
local DL  = { on = false, ty = 0, bl = nil, br = nil, n = 1, w = 1, d = 1000.0, dt = 1000.0, ds = 0.002, fb = 0.3,
	m0 = 0.0, dm = 0.0, ahp = 0.01, alp = 0.5, s1l = 0.0, s1r = 0.0, s2l = 0.0, s2r = 0.0, wph = 0.0,
	duck = 0.0, dirty = false, apl = { 0, 0, 0, 0 }, apr = { 0, 0, 0, 0 } }
local TH  = { on = false, bl = nil, br = nil, n = 1, w = 1, d = 1000.0, fb = 0.6, snd = 0.0, snd_t = 0.0, sa = 0.01,
	og = 0.0, tdec = 1.0, left = 0, lvl = 2.0, s1l = 0.0, s1r = 0.0, s2l = 0.0, s2r = 0.0, dirty = false,
	ahp = 0.02, alp = 0.4 }
local R   = { on = false, ty = 0, m0 = 0.0, dm = 0.0, dirty = false, nap = 2,
	cb = nil, cn = 1, ci = {}, cl = {}, cd = {}, cf = {}, dmp = 0.3, an = 1, ai = {}, al = {}, apb = {},
	pb = nil, pn = 1, pw = 1, pd = 100.0, hpa = 0.01, lpa = 0.5, hs = 0.0, ls = 0.0, duck = 0.0,
	shim = false, sph = 0.0, ginc = 0.0, gate = false, gl = 0.0, gh = 0, gg = 0.0, gbeats = 1.0, lvl = 0.5,
	oal = {}, oar = {}, oi = {}, oln = {}, ienv = 0.0, gdec = 0.9995, gatt = 0.05, grel = 0.012 }
local PM  = { on = false, rate = 1.0, rel = 0.6, curve = 1.0, depth = 0.0, d0 = 0.0, dd = 0.0, g = 1.0, ga = 0.1 }
local GL  = { on = false, ratio = 2.0, thr = -18.0, aa = 0.01, ar = 0.001, mix = 1.0, m0 = 0.0, dm = 0.0,
	pw = 0.0, gr = 0.0, g = 1.0, ap = 0.0, dcnt = 0, tg = 1.0, pa = 0.01, gs = 0.02, tgt = 1.0 }
local W   = { on = false, a0 = 1.0, da = 0.0, keep = true, ls = 0.0, lc = 0.1 }
local TP  = { on = false, wow = 0.0, flut = 0.0, noise = 0.0, crack = 0.0, w = 1, n = 1, bl = nil, br = nil,
	pw = 0.0, pf = 0.0, inc_w = 0.0, inc_f = 0.0, aw = 0.0, af = 0.0, nl = 0.0, nr = 0.0, ck = 0.0, ckr = 0.0,
	nlp = 0.0, nrp = 0.0, base = 100.0, mod = false, dirty = false, ck_p = 6e-5, ck_d = 0.55 }
local TS  = { st = 0, n = 1, w = 1, bl = nil, br = nil, r = 1.0, rd = 0.99, dly = 2.0, fade = 1.0, fa = 0.01, wait = false }
local LM  = { d = 0.0, w = 0.0, g = 1.0, ad = 0.0, aw = 0.0, ag = 0.0 }
local O   = { ceil = 0.891, c0 = 1.0, dc = 0.0, pk = 0.0, rel = 0.9998, lg = 1.0, gd0 = 1.0, gd1 = 0.0, gw0 = 0.0, gw1 = 0.0,
	dwd = 0.0, dww = 0.0, wet_on = true, w = 1.0, init = false }

-- ---------------------------------------------------------------------------
-- Audio memory
-- ---------------------------------------------------------------------------
local ALLOC = {}

local function alloc_memory()
	local sr = srate
	local sz = {}
	sz.dn = floor(2.5 * sr) + 8
	sz.tsn = floor(3.0 * sr) + 8
	sz.cn = floor(0.16 * sr) + 8
	sz.apn = floor(0.03 * sr) + 8
	sz.pn = floor(0.26 * sr) + 8
	sz.mn = floor(0.06 * sr) + 8
	sz.twn = floor(0.02 * sr) + 8
	local total = sz.dn * 4 + sz.tsn * 2 + sz.cn * 8 + sz.apn * 10 + sz.pn + sz.mn * 2 + sz.twn * 2
	if (not cmem) or cmem_size ~= total then
		cmem = ARDOUR.DSP.DspShm(total)
		cmem_size = total
	end
	cmem:clear()
	local o = 0
	local function take(n)
		local a = cmem:to_float(o):array()
		o = o + n
		return a
	end
	ALLOC.dn, ALLOC.tsn, ALLOC.cn, ALLOC.apn, ALLOC.pn, ALLOC.mn, ALLOC.twn = sz.dn, sz.tsn, sz.cn, sz.apn, sz.pn, sz.mn, sz.twn
	DL.bl = take(sz.dn); DL.br = take(sz.dn); DL.n = sz.dn
	TH.bl = take(sz.dn); TH.br = take(sz.dn); TH.n = sz.dn
	TS.bl = take(sz.tsn); TS.br = take(sz.tsn); TS.n = sz.tsn
	R.cb = {}
	for j = 1, 8 do R.cb[j] = take(sz.cn) end
	R.cn = sz.cn
	R.apb = {}
	for j = 1, 10 do R.apb[j] = take(sz.apn) end
	R.an = sz.apn
	R.pb = take(sz.pn); R.pn = sz.pn
	M.bl = take(sz.mn); M.br = take(sz.mn); M.n = sz.mn
	TP.bl = take(sz.twn); TP.br = take(sz.twn); TP.n = sz.twn
end

local function reset_audio()
	if cmem then cmem:clear() end
	-- harness-safe: also zero explicitly through the slices we hold
	zero(DL.bl, DL.n); zero(DL.br, DL.n); zero(TH.bl, TH.n); zero(TH.br, TH.n)
	zero(TS.bl, TS.n); zero(TS.br, TS.n)
	for j = 1, 8 do zero(R.cb[j], R.cn) end
	for j = 1, 10 do zero(R.apb[j], R.an) end
	zero(R.pb, R.pn); zero(M.bl, M.n); zero(M.br, M.n); zero(TP.bl, TP.n); zero(TP.br, TP.n)
	for i = 1, 8 do SPL.st[i] = 0.0; F.st[i] = 0.0 end
	D.lp1, D.lp2, D.xm1, D.ym1, D.xm2, D.ym2 = 0.0, 0.0, 0.0, 0.0, 0.0, 0.0
	for i = 1, 12 do D.os1[i] = 0.0; D.os2[i] = 0.0 end
	C.cnt, C.hl, C.hr = 0, 0.0, 0.0
	M.fl, M.fr, M.ph = 0.0, 0.0, 0.0
	for i = 1, 8 do M.apl[i] = 0.0; M.apr[i] = 0.0 end
	T.ph = 0.0
	GT.g = 1.0
	DL.s1l, DL.s1r, DL.s2l, DL.s2r = 0.0, 0.0, 0.0, 0.0
	for i = 1, 4 do DL.apl[i] = 0.0; DL.apr[i] = 0.0 end
	DL.w = 1; DL.dirty = false
	TH.s1l, TH.s1r, TH.s2l, TH.s2r = 0.0, 0.0, 0.0, 0.0
	TH.w = 1; TH.on = false; TH.snd = 0.0; TH.snd_t = 0.0; TH.og = 0.0; TH.dirty = false
	R.hs, R.ls, R.pw, R.ienv, R.gg, R.gh, R.sph = 0.0, 0.0, 1, 0.0, 0.0, 0, 0.0
	for j = 1, 8 do R.ci[j] = 1; R.cd[j] = 0.0 end
	for j = 1, 10 do R.ai[j] = 1 end
	R.dirty = false
	PM.g = 1.0
	GL.pw, GL.gr, GL.g, GL.dcnt = 0.0, 0.0, 1.0, 0
	W.ls = 0.0
	TP.w, TP.pw, TP.pf, TP.ck, TP.ckr, TP.nlp, TP.nrp, TP.dirty = 1, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, false
	TS.st, TS.w, TS.r, TS.fade, TS.wait = 0, 1, 1.0, 1.0, false
	LM.d, LM.w, LM.g = 0.0, 0.0, 1.0
	-- whole output against whole input: sums, loudness, target gain, gain, one-in-four counter, filter states
	LM.si, LM.so, LM.ei, LM.eo, LM.tp, LM.pg, LM.n = 0.0, 0.0, 0.0, 0.0, 1.0, 1.0, 0
	for j = 1, 12 do LM[j] = 0.0 end
	O.pk, O.lg, O.init = 0.0, 1.0, false
	E.env = 0.0
	DL.m0, DL.dm, R.m0, R.dm, M.m0, M.dm, D.m0, D.dm, C.m0, C.dm = 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0
	-- the loudness-match sums restart too: a reset part way through a control block must not carry a bad sum over
	S.sum_d, S.sum_w = 0.0, 0.0
	S.nanflag = false
end

-- ---------------------------------------------------------------------------
-- Program engine
-- ---------------------------------------------------------------------------
local function curve_val(c, t, a, b, seglen, seed)
	if c == 0 then return a
	elseif c == 1 then return a + (b - a) * t
	elseif c == 2 then
		if a * b > 0.0 then return a * (b / a) ^ t end
		return a + (b - a) * t
	elseif c == 3 then
		local s = t * t * (3.0 - 2.0 * t)
		return a + (b - a) * s
	elseif c == 4 then
		return a + (b - a) * (floor(t * 4.0) / 3.0 > 1.0 and 1.0 or floor(t * 4.0) / 3.0)
	elseif c == 5 then
		local cyc = max(1.0, floor(seglen + 0.5))
		return (a + b) * 0.5 + (b - a) * 0.5 * sin(TWO_PI * cyc * t)
	elseif c == 6 then
		local cyc = max(1.0, floor(seglen + 0.5))
		local ph = (t * cyc) % 1.0
		local tr = 1.0 - 4.0 * abs(((ph + 0.25) % 1.0) - 0.5)
		return (a + b) * 0.5 + (b - a) * 0.5 * tr
	else
		local x = t * seglen * 2.0
		local i = floor(x)
		local f = x - i
		f = f * f * (3.0 - 2.0 * f)
		local r0, r1 = hash01(seed, i, 1.0, 0.0), hash01(seed, i + 1, 1.0, 0.0)
		return a + (b - a) * (r0 + (r1 - r0) * f)
	end
end

local function lane_val(L, p)
	local segs = L.seg
	local held = nil
	for j = 1, L.n do
		local s = segs[j]
		if p >= s[2] then
			held = s[4]
		elseif p >= s[1] then
			local len = s[2] - s[1]
			local t = (len > 0.0) and ((p - s[1]) / len) or 0.0
			return curve_val(s[5], t, s[3], s[4], len, L.seed)
		end
	end
	return held
end

local function fire_throw(div, fb, lenbars, bpm)
	local spb = 60.0 / bpm * srate
	if not TH.on or TH.dirty then
		if TH.dirty then zero(TH.bl, TH.n); zero(TH.br, TH.n); TH.dirty = false end
		TH.d = clamp(div * spb, 64.0, TH.n - 8)
	end
	TH.dt = clamp(div * spb, 64.0, TH.n - 8)
	TH.d = TH.dt
	TH.fb = clamp(fb, 0.0, 0.85)
	TH.on = true
	TH.snd_t = 1.0
	TH.left = floor(div * spb + 0.5)
	TH.og = 1.0
	TH.tdec = exp(log(0.01) / max(1.0, lenbars * 4.0 * spb))
end

local function start_tapestop(beats, bpm)
	if TS.st ~= 0 then return end
	local spb = 60.0 / bpm * srate
	local nsamp = clamp(beats * spb, 0.04 * srate, TS.n * 0.8)
	TS.st = 1
	TS.r = 1.0
	TS.dly = 2.0
	TS.rd = exp(log(0.01) / nsamp)
	TS.fade = 1.0
	TS.wait = false
end

local function set_program(pi)
	RPc = nil
	if RGc and pi > 0 and #RGc.progs > 0 then RPc = RGc.progs[min(pi, #RGc.progs)] end
	S.lw = 1.0
	S.snap_end = -1.0
	S.abw = 0.0
end

local function load_genre(gi)
	RGc = RG[gi]
	local r = RGc
	for i = 1, NK do BASE[i] = r.base[i]; TGT[i] = r.base[i]; CUR[i] = r.base[i]; PRV[i] = r.base[i] end
	F.t = r.fmode
	D.t = r.dtype; M.t = r.mtype; T.ty = r.ttype; T.sh = r.tshape; DL.ty = r.ytype; R.ty = r.rtype
	for s = 1, 16 do GT.pat[s] = r.pat[s] end
	S.split = -1.0
end

-- reverb tuning per type: comb length scale, damping, nominal ms of the 8 combs
local COMB_MS = { 25.3, 26.9, 29.0, 30.7, 27.1, 28.3, 30.1, 32.3 }
local AP_MS = { 5.0, 1.7, 3.1, 2.3, 4.1, 2.9, 3.7, 3.3, 1.9, 2.6 }
local RV_SCALE = { 1.00, 2.30, 0.55, 0.70, 1.70, 1.30 }
local RV_DAMP = { 0.30, 0.42, 0.20, 0.36, 0.22, 0.30 }

local function setup_reverb()
	local size = clamp(BASE[K.r_size], 0.1, 2.0)
	local sc = RV_SCALE[R.ty + 1] * clamp(0.55 + size * 0.9, 0.4, 1.8)
	for j = 1, 8 do
		local len = floor(COMB_MS[j] * 0.001 * srate * sc + 0.5)
		R.cl[j] = clamp(len, 16, R.cn - 4)
	end
	R.nap = (R.ty == 3) and 6 or 2
	for j = 1, 10 do
		R.al[j] = clamp(floor(AP_MS[j] * 0.001 * srate + 0.5), 8, R.an - 4)
	end
	R.shim = (R.ty == 4)
	R.gate = (R.ty == 5)
	R.dmp = RV_DAMP[R.ty + 1]
	R.lvl = (R.ty == 2) and 1.4 or ((R.ty == 1 or R.ty == 4) and 0.9 or 1.1)
end

-- ---------------------------------------------------------------------------
-- Control (once per sub-block)
-- ---------------------------------------------------------------------------
local TRIM_FLOOR = 0.25
local function wettrim(base, tr, flo)
	if tr >= 0.0 then return base * (1.0 + tr) + tr * flo end
	return base * (1.0 + tr)
end

local BARS_OVR = { 0, 4, 8, 16, 32, 64 }
local WETK = {}
for i = 1, NK do if KWET[i] then WETK[#WETK + 1] = i end end

local function control(m, b0, bps, bpm)
	local rg, rp = RGc, RPc
	local b1 = b0 + m * bps
	local bar = b0 * 0.25
	local k = clamp(P.inten / 0.6, 0.0, 1.8)
	local cr = P.cr / 0.5

	-- phrase clock
	local pbars = rp and rp.bars or rg.phrase
	local pov = pbars
	if P.phr > 0 then pov = BARS_OVR[P.phr + 1] end
	local pscale = pbars / pov            -- program bars per real bar
	local pb = (bar % pov) * pscale       -- program position in program bars
	local pk = floor(bar / pov)
	local pbeats = pov * 4.0

	-- events and counters
	local f0, f1 = floor(b0), floor(b1)
	if S.thr_pend and f1 > f0 then S.thr_pend = false; fire_throw(1.0, 0.72, 2, bpm) end
	if S.ts_pend and f1 > f0 then S.ts_pend = false; start_tapestop(1.5, bpm) end
	if rp then
		local ev = rp.ev
		for ei = 1, #ev do
			local e = ev[ei]
			local tr = e.trig / pscale
			for kk = pk - 1, pk + 1 do
				local t = kk * pbeats + tr
				if t >= b0 and t < b1 then
					if e.type == 3 then
						S.snap_end = (floor(t / 4.0) + 1.0) * 4.0
					else
						local r = hash01(S.genre, S.prog, e.id, kk)
						if r < clamp(e.chance * P.tch * 2.0, 0.0, 1.0) then
							if e.type == 1 then fire_throw(e.div, e.fb, e.length, bpm)
							else start_tapestop(e.beats, bpm) end
						end
					end
				end
			end
		end
	end

	-- snap / lane weight
	local lw_t = (b0 < S.snap_end) and 0.0 or 1.0
	if lw_t < S.lw then S.lw = max(lw_t, S.lw - m / (0.40 * srate))
	elseif lw_t > S.lw then S.lw = min(lw_t, S.lw + m / (0.25 * srate)) end
	local lw = S.lw

	-- targets: base + lanes
	for i = 1, NK do TGT[i] = BASE[i] end
	if rp then
		local lanes = rp.lanes
		for li = 1, #lanes do
			local L = lanes[li]
			local v = lane_val(L, pb)
			if v then
				local bv = BASE[L.idx]
				TGT[L.idx] = bv + (v - bv) * k * lw
			end
		end
		if rp.ab_every > 0 then
			local st = (floor(bar / rp.ab_every) % 2 == 1) and 1.0 or 0.0
			local step = m / (0.02 * srate)
			S.abw = S.abw + clamp(st - S.abw, -step, step)
			local wa, wb = (1.0 - S.abw) * cr * lw, S.abw * cr * lw
			local ai, av, bi, bv = rp.ai, rp.av, rp.bi, rp.bv
			for j = 1, #ai do local ix = ai[j]; TGT[ix] = TGT[ix] + wa * (av[j] - BASE[ix]) end
			for j = 1, #bi do local ix = bi[j]; TGT[ix] = TGT[ix] + wb * (bv[j] - BASE[ix]) end
		end
	end

	-- Intensity scales every wet amount; Width is scaled around unity
	for j = 1, #WETK do local ix = WETK[j]; TGT[ix] = max(0.0, TGT[ix]) * k end
	TGT[K.w_amt] = 1.0 + (TGT[K.w_amt] - 1.0) * k

	-- user trims (final = base + trim * span)
	local tr = P.trim
	local t = tr[1]
	if t ~= 0.0 then TGT[K.f_cut] = TGT[K.f_cut] + 0.6 * t end
	t = tr[2]
	if t ~= 0.0 then
		TGT[K.d_amt] = TGT[K.d_amt] + 0.5 * t
		TGT[K.d_mix] = wettrim(TGT[K.d_mix], t, 0.3)
	end
	t = tr[3]
	if t ~= 0.0 then
		TGT[K.c_mix] = wettrim(TGT[K.c_mix], t, 0.3)
		if t > 0.0 then
			TGT[K.c_bits] = TGT[K.c_bits] - 5.0 * t
			TGT[K.c_div] = TGT[K.c_div] + 3.0 * t
		end
	end
	t = tr[4]
	if t ~= 0.0 then
		TGT[K.m_mix] = wettrim(TGT[K.m_mix], t, 0.25)
		if t > 0.0 then TGT[K.m_depth] = max(TGT[K.m_depth], 0.3 * t) end
	end
	t = tr[5]
	if t ~= 0.0 then TGT[K.t_depth] = wettrim(TGT[K.t_depth], t, 0.3) end
	t = tr[6]
	if t ~= 0.0 then TGT[K.g_depth] = wettrim(TGT[K.g_depth], t, 0.4) end
	t = tr[7]
	if t ~= 0.0 then TGT[K.y_mix] = wettrim(TGT[K.y_mix], t, 0.25) end
	t = tr[8]
	if t ~= 0.0 then TGT[K.r_mix] = wettrim(TGT[K.r_mix], t, 0.25) end
	t = tr[9]
	if t ~= 0.0 then TGT[K.p_depth] = wettrim(TGT[K.p_depth], t, 3.0) end
	t = tr[10]
	if t ~= 0.0 then TGT[K.w_amt] = TGT[K.w_amt] + 0.6 * t end
	t = tr[11]
	if t ~= 0.0 then
		TGT[K.k_wow] = wettrim(TGT[K.k_wow], t, 0.25)
		TGT[K.k_flut] = wettrim(TGT[K.k_flut], t, 0.25)
		TGT[K.k_noise] = wettrim(TGT[K.k_noise], t, 0.25)
		TGT[K.k_crack] = wettrim(TGT[K.k_crack], t, 0.25)
	end
	t = tr[12]
	if t ~= 0.0 then
		TGT[K.l_thr] = TGT[K.l_thr] - 8.0 * t
		if t > 0.0 then TGT[K.l_ratio] = max(TGT[K.l_ratio], 1.0 + 2.0 * t) end
	end

	-- wet budget
	local cap = rg.cap
	if cap > 0.0 then
		local sum = TGT[K.m_mix] + TGT[K.y_mix] + TGT[K.r_mix]
		if sum > cap then
			local s = cap / sum
			TGT[K.m_mix] = TGT[K.m_mix] * s; TGT[K.y_mix] = TGT[K.y_mix] * s; TGT[K.r_mix] = TGT[K.r_mix] * s
		end
	end

	-- clamp, then smooth (one-pole per sub-block, ~12 ms; modules ramp per sample from PRV to CUR)
	local as = exp(-m / (0.012 * srate))
	for i = 1, NK do
		local v = TGT[i]
		if v < KLO[i] then v = KLO[i] elseif v > KHI[i] then v = KHI[i] end
		PRV[i] = CUR[i]
		CUR[i] = v + (CUR[i] - v) * as
	end

	CK.b0, CK.bps = b0, bps
	local inv = 1.0 / m
	local sr = srate
	local spb = 60.0 / bpm

	-- Keep Lows split
	local split = (P.split < 60.0) and rg.split or P.split
	split = clamp(split, 40.0, 400.0)
	if split ~= S.split then
		S.split = split
		SPL.a1, SPL.a2, SPL.a3 = svf_coeff(split, 1.41421356)
		W.lc = 1.0 - exp(-TWO_PI * split / sr)
	end

	-- Filter
	do
		local mode, cut = F.t, CUR[K.f_cut]
		local fc, on, kind = 1000.0, true, 0
		if mode == 3 then
			if abs(cut) < 0.003 then on = false
			elseif cut < 0.0 then kind = 0; fc = 16000.0 * (400.0 / 16000.0) ^ (-cut)
			else kind = 1; fc = 80.0 * (2000.0 / 80.0) ^ cut end
			F.two = false
		else
			fc = 60.0 * (16000.0 / 60.0) ^ ((cut + 1.0) * 0.5)
			if mode == 0 then kind = 0; if fc > 15500.0 then on = false end
			elseif mode == 1 then kind = 1; if fc < 70.0 then on = false end
			else kind = 2 end
			F.two = (mode ~= 2)
		end
		if on then
			local lb, lo = CUR[K.f_lb], CUR[K.f_lo]
			if lb > 0.0 and lo > 0.01 then
				fc = fc * 2.0 ^ (lo * sin(TWO_PI * (b0 / (4.0 * lb))))
			end
			fc = clamp(fc, 20.0, sr * 0.42)
			local q = clamp(CUR[K.f_q], 0.5, 14.0)
			local g = tan(PI * fc / sr)
			if F.two then
				F.kA = 1.41421356; F.kB = 1.0 / q
				F.a1 = 1.0 / (1.0 + g * (g + F.kA)); F.a2 = g * F.a1; F.a3 = g * F.a2
				F.b1 = 1.0 / (1.0 + g * (g + F.kB)); F.b2 = g * F.b1; F.b3 = g * F.b2
			else
				F.kA = 1.0 / q; F.kB = F.kA
				F.a1 = 1.0 / (1.0 + g * (g + F.kA)); F.a2 = g * F.a1; F.a3 = g * F.a2
			end
			F.gc = (q > 0.7071) and 1.0 / (1.0 + 0.12 * (q - 0.7071)) or 1.0
			F.kind = kind
		elseif F.on then
			for i = 1, 8 do F.st[i] = 0.0 end
		end
		F.on = on
	end

	-- Drive
	do
		local a, mx = CUR[K.d_amt], CUR[K.d_mix]
		local on = a > 0.01 and (mx > 0.01 or PRV[K.d_mix] > 0.01)
		if on then
			if not D.on then
				D.lp1, D.lp2, D.xm1, D.ym1, D.xm2, D.ym2 = 0.0, 0.0, 0.0, 0.0, 0.0, 0.0
				for i = 1, 12 do D.os1[i] = 0.0; D.os2[i] = 0.0 end
			end
			D.g = 1.0 + a * a * 10.0
			D.comp = 1.0 / sqrt(D.g)
			D.ta = 1.0 - exp(-TWO_PI * clamp(CUR[K.d_tone], 500.0, sr * 0.4) / sr)
			D.m0 = PRV[K.d_mix]; D.dm = (mx - D.m0) * inv
		end
		D.on = on
	end

	-- Crush
	do
		local mx = CUR[K.c_mix]
		local bits, dv = CUR[K.c_bits], floor(CUR[K.c_div] + 0.5)
		local on = (mx > 0.01 or PRV[K.c_mix] > 0.01) and (bits < 15.9 or dv > 1)
		if on then
			C.q = 2.0 ^ (floor(bits + 0.5) - 1.0)
			C.div = dv
			C.m0 = PRV[K.c_mix]; C.dm = (mx - C.m0) * inv
		end
		C.on = on
	end

	-- Mod
	do
		local mx = CUR[K.m_mix]
		local on = mx > 0.01 or PRV[K.m_mix] > 0.01
		if on then
			local rb = CUR[K.m_rate]
			if rb > 0.01 then
				M.ph = (b0 / (4.0 * rb)) % 1.0
				M.inc = bps / (4.0 * rb)
			else
				M.inc = 0.3 / sr
			end
			M.depth = CUR[K.m_depth]
			M.fb = clamp(CUR[K.m_fb], 0.0, 0.85)
			M.nst = clamp(floor(CUR[K.m_st] / 2.0 + 0.5) * 2, 2, 8)
			M.m0 = PRV[K.m_mix]; M.dm = (mx - M.m0) * inv
			if M.t == 2 then
				-- phaser: per-sub-block allpass coefficients from the sweep
				local sw = 0.5 + 0.5 * sin(TWO_PI * M.ph)
				local f1 = 280.0 * 2.0 ^ (M.depth * 3.4 * sw)
				local sw2 = 0.5 + 0.5 * sin(TWO_PI * (M.ph + 0.25))
				local f2 = 280.0 * 2.0 ^ (M.depth * 3.4 * sw2)
				local t1, t2 = tan(PI * min(f1, sr * 0.4) / sr), tan(PI * min(f2, sr * 0.4) / sr)
				M.ca = (t1 - 1.0) / (t1 + 1.0)
				M.cb = (t2 - 1.0) / (t2 + 1.0)
			end
		end
		M.on = on
	end

	-- Tremolo / auto-pan
	do
		local dp = CUR[K.t_depth]
		local on = dp > 0.01
		if on then
			local dv = CUR[K.t_div]
			T.ph = (b0 / dv) % 1.0
			T.inc = bps / dv
			T.d0, T.dd = PRV[K.t_depth], (dp - PRV[K.t_depth]) * inv
		end
		T.on = on
	end

	-- Gate
	do
		local dp = CUR[K.g_depth]
		local on = dp > 0.01
		if on then
			GT.div = CUR[K.g_div]
			GT.swing = CUR[K.g_swing]
			GT.depth = dp
			GT.ra = 1.0 - exp(-1.0 / (CUR[K.g_rel] * 0.001 * sr))
			GT.aa = 1.0 - exp(-1.0 / (0.0015 * sr))
		end
		GT.on = on
	end

	-- Delay
	do
		local mx = CUR[K.y_mix]
		local on = mx > 0.01 or PRV[K.y_mix] > 0.01
		if on then
			if not DL.on and DL.dirty then zero(DL.bl, DL.n); zero(DL.br, DL.n); DL.dirty = false end
			local ty = DL.ty
			local dt = CUR[K.y_div] * spb * sr
			if ty == 3 then dt = clamp(0.075 * (CUR[K.y_div] / 0.5) ^ 0.5, 0.045, 0.11) * sr
			elseif ty == 4 then dt = 0.1 * sr end
			DL.dt = clamp(dt, 48.0, DL.n - 8.0)
			DL.ds = 1.0 - exp(-1.0 / (0.06 * sr))
			local fb = CUR[K.y_fb]
			if ty == 2 then fb = fb * 1.15 elseif ty == 4 then fb = fb * 0.2 end
			DL.fb = clamp(fb, 0.0, 0.85)
			DL.ahp = 1.0 - exp(-TWO_PI * clamp(CUR[K.y_hp], 20.0, 2000.0) / sr)
			DL.alp = 1.0 - exp(-TWO_PI * clamp(CUR[K.y_lp], 500.0, sr * 0.4) / sr)
			DL.duck = CUR[K.y_duck]
			DL.m0 = PRV[K.y_mix]; DL.dm = (mx - DL.m0) * inv
			if not DL.on then DL.d = DL.dt end
		elseif DL.on then
			DL.dirty = true
		end
		DL.on = on
	end

	-- Throw line
	do
		if TH.on then
			if TH.left > 0 then
				TH.left = TH.left - m
				if TH.left <= 0 then TH.snd_t = 0.0 end
			end
			TH.sa = 1.0 - exp(-1.0 / (0.003 * sr))
			TH.lvl = 2.0 * min(k, 1.5)
			if TH.left <= 0 and TH.og < 0.001 then TH.on = false; TH.dirty = true end
		end
	end

	-- Reverb
	do
		local mx = CUR[K.r_mix]
		local on = mx > 0.01 or PRV[K.r_mix] > 0.01
		if on then
			if not R.on then
				if R.dirty then
					zero(R.pb, R.pn)
					for j = 1, 8 do zero(R.cb[j], R.cn) end
					for j = 1, 10 do zero(R.apb[j], R.an) end
					R.dirty = false
				end
			end
			local dec = CUR[K.r_dec]
			for j = 1, 8 do R.cf[j] = 10.0 ^ (-3.0 * (R.cl[j] / sr) / dec) end
			R.pd = clamp(CUR[K.r_pre] * 0.001 * sr, 1.0, R.pn - 8)
			R.hpa = 1.0 - exp(-TWO_PI * clamp(CUR[K.r_hp], 20.0, 2000.0) / sr)
			R.lpa = 1.0 - exp(-TWO_PI * clamp(CUR[K.r_lp], 500.0, sr * 0.4) / sr)
			local lpd = clamp(CUR[K.r_lp] / 20000.0, 0.05, 1.0)
			R.dmp = clamp(RV_DAMP[R.ty + 1] + (1.0 - lpd) * 0.3, 0.05, 0.85)
			R.duck = CUR[K.r_duck]
			R.gbeats = CUR[K.r_gate]
			R.ginc = 0.37 / sr
			R.m0 = PRV[K.r_mix]; R.dm = (mx - R.m0) * inv
		elseif R.on then
			R.dirty = true
		end
		R.on = on
	end

	-- Pump
	do
		local dp = CUR[K.p_depth]
		local on = dp > 0.15 or PRV[K.p_depth] > 0.15
		if on then
			PM.rate = CUR[K.p_rate]
			PM.rel = clamp(CUR[K.p_rel], 0.05, 1.0)
			PM.curve = 0.6 + CUR[K.p_curve] * 2.4
			PM.d0 = PRV[K.p_depth]; PM.dd = (dp - PM.d0) * inv
			PM.ga = 1.0 - exp(-1.0 / (0.0015 * sr))
		end
		PM.on = on
	end

	-- Glue
	do
		local ratio, mx = CUR[K.l_ratio], CUR[K.l_mix]
		local on = ratio > 1.05 and (mx > 0.01 or PRV[K.l_mix] > 0.01)
		if on then
			GL.ratio, GL.thr = ratio, CUR[K.l_thr]
			GL.aa = 1.0 - exp(-8.0 / (CUR[K.l_att] * 0.001 * sr))
			GL.ar = 1.0 - exp(-8.0 / (CUR[K.l_rel] * 0.001 * sr))
			GL.pa = 1.0 - exp(-1.0 / (0.01 * sr))
			GL.m0 = PRV[K.l_mix]; GL.dm = (mx - GL.m0) * inv
		end
		GL.on = on
	end

	-- Width
	do
		local a = CUR[K.w_amt]
		local on = abs(a - 1.0) > 0.01 or abs(PRV[K.w_amt] - 1.0) > 0.01
		W.on = on
		W.keep = P.keep
		if on then W.a0 = PRV[K.w_amt]; W.da = (a - W.a0) * inv end
	end

	-- Tape
	do
		local wow, fl, nz, ck = CUR[K.k_wow], CUR[K.k_flut], CUR[K.k_noise], CUR[K.k_crack]
		local on = (wow + fl + nz + ck) > 0.012
		if on then
			TP.mod = (wow + fl) > 0.012
			TP.aw = wow * 0.0020 * sr
			TP.af = fl * 0.00012 * sr
			TP.inc_w = TWO_PI * 0.5 / sr
			TP.inc_f = TWO_PI * 6.3 / sr
			TP.base = 0.0025 * sr + 2.0
			TP.noise = nz * 0.02
			TP.crack = ck
		end
		TP.on = on
	end

	-- Output
	do
		O.ceil = 10.0 ^ (P.ceil / 20.0)
		local w = clamp(P.wet, 0.0, 1.0)
		if not O.init then
			O.w = w
			local gd1, gw1 = cos(w * PI * 0.5), sin(w * PI * 0.5)
			O.gd0, O.gw0 = gd1, gw1
			O.gd1, O.gw1 = gd1, gw1
			O.dwd, O.dww = 0.0, 0.0
			O.init = true
		else
			local wn = w + (O.w - w) * as
			O.w = wn
			local gd1, gw1 = cos(wn * PI * 0.5), sin(wn * PI * 0.5)
			O.gd0, O.gw0 = O.gd1, O.gw1
			O.gd1, O.gw1 = gd1, gw1
			O.dwd, O.dww = (gd1 - O.gd0) * inv, (gw1 - O.gw0) * inv
		end
		O.wet_on = (w > 0.004) or (O.gw0 > 0.004) or (O.gw1 > 0.004)
		LM.ad = 1.0 - exp(-m / (2.0 * sr))
		LM.ag = 1.0 - exp(-m / (0.5 * sr))
		-- weighted like LUFS (38 Hz high-pass twice, +4 dB above about 1.5 kHz), on every fourth sample
		LM.hp = 1.0 - exp(-6.2831853 * 38.135 * 4.0 / sr)
		LM.sh = 1.0 - exp(-6.2831853 * 1500.0 * 4.0 / sr)
		LM.fall, LM.rise = 1.0 - 0.995 ^ (48000.0 / sr), 1.0 - 0.9996 ^ (48000.0 / sr)
	end

	-- Tape stop restart on the next bar
	if TS.st == 2 and TS.wait and floor(b1 * 0.25) > floor(b0 * 0.25) then
		TS.st = 3; TS.fade = 0.0; TS.fa = 1.0 / (0.005 * srate)
	end
end

-- ---------------------------------------------------------------------------
-- Per-sample modules
-- ---------------------------------------------------------------------------
local function split_bands(l, r)
	local st, a1, a2, a3 = SPL.st, SPL.a1, SPL.a2, SPL.a3
	local pl = svf_tick(st, 1, a1, a2, a3, l)
	pl = svf_tick(st, 3, a1, a2, a3, pl)
	local pr = svf_tick(st, 5, a1, a2, a3, r)
	pr = svf_tick(st, 7, a1, a2, a3, pr)
	return (pl + pr) * 0.5, l - pl, r - pr
end

local function filt1(o, x)
	local lp, bp = svf_tick(F.st, o, F.a1, F.a2, F.a3, x)
	local kind = F.kind
	local y
	if kind == 0 then y = lp
	elseif kind == 1 then y = x - F.kA * bp - lp
	else y = bp * F.kA end
	if F.two then
		local lp2, bp2 = svf_tick(F.st, o + 4, F.b1, F.b2, F.b3, y)
		if kind == 0 then y = lp2 else y = y - F.kB * bp2 - lp2 end
	end
	return y * F.gc
end

local function f_filter(l, r)
	return filt1(1, l), filt1(3, r)
end

-- 4x polyphase elliptic half-band IIR coefficients (Stage 1: 63.8 dB @ fp=0.21; Stage 2: 62.2 dB @ fp=0.125)
local HB1A1, HB1A2 = 0.0919947238, 0.5844608270
local HB1B1, HB1B2 = 0.3171081174, 0.8541800687
local HB2A,  HB2B  = 0.1380249941, 0.5846832575

local function shape_drv(u, ty)
	if ty == 0 then return tanh_a(u)
	elseif ty == 1 then return tanh_a(u * 0.85 + 0.22) - TUBE_OFS
	elseif ty == 2 then
		if u > 1.0 then return 1.0 elseif u < -1.0 then return -1.0 else return 1.5 * (u - u * u * u * 0.33333333) end
	else return tanh_a(u * 2.5 + 0.3 * u * u) end
end

local function drive1(x, which)
	local os = (which == 1) and D.os1 or D.os2
	local g, ty = D.g, D.t
	local xi = x + DNRM

	-- 1x -> 2x polyphase half-band upsample
	local t0 = os[1] + HB1A1 * xi; os[1] = xi - HB1A1 * t0
	local s0 = os[2] + HB1A2 * t0; os[2] = t0 - HB1A2 * s0
	local t1 = os[3] + HB1B1 * xi; os[3] = xi - HB1B1 * t1
	local s1 = os[4] + HB1B2 * t1; os[4] = t1 - HB1B2 * s1

	-- 2x -> 4x, waveshape, 4x -> 2x (sample s0)
	local q0 = os[5] + HB2A * s0; os[5] = s0 - HB2A * q0
	local q1 = os[6] + HB2B * s0; os[6] = s0 - HB2B * q1
	local w0 = shape_drv(q0 * g, ty)
	local w1 = shape_drv(q1 * g, ty)
	local da = os[7] + HB2A * w1; os[7] = w1 - HB2A * da
	local db = os[8] + HB2B * w0; os[8] = w0 - HB2B * db
	local r0 = 0.5 * (da + db)

	-- 2x -> 4x, waveshape, 4x -> 2x (sample s1)
	local q2 = os[5] + HB2A * s1; os[5] = s1 - HB2A * q2
	local q3 = os[6] + HB2B * s1; os[6] = s1 - HB2B * q3
	local w2 = shape_drv(q2 * g, ty)
	local w3 = shape_drv(q3 * g, ty)
	da = os[7] + HB2A * w3; os[7] = w3 - HB2A * da
	db = os[8] + HB2B * w2; os[8] = w2 - HB2B * db
	local r1 = 0.5 * (da + db)

	-- 2x -> 1x polyphase half-band downsample
	t0 = os[9]  + HB1A1 * r1; os[9]  = r1 - HB1A1 * t0
	local ya = os[10] + HB1A2 * t0; os[10] = t0 - HB1A2 * ya
	t1 = os[11] + HB1B1 * r0; os[11] = r0 - HB1B1 * t1
	local yb = os[12] + HB1B2 * t1; os[12] = t1 - HB1B2 * yb
	local y = 0.5 * (ya + yb) * D.comp

	local lp
	if which == 1 then
		lp = D.lp1 + D.ta * (y - D.lp1) + DNRM
		D.lp1 = lp
	else
		lp = D.lp2 + D.ta * (y - D.lp2) + DNRM
		D.lp2 = lp
	end
	if ty == 1 or ty == 3 then
		local o
		local dcr = D.dcr
		if which == 1 then
			o = lp - D.xm1 + dcr * D.ym1; D.xm1 = lp; D.ym1 = o
		else
			o = lp - D.xm2 + dcr * D.ym2; D.xm2 = lp; D.ym2 = o
		end
		lp = o
	end
	return lp
end

local function f_drive(l, r)
	local mx = D.m0; D.m0 = mx + D.dm
	local yl, yr = drive1(l, 1), drive1(r, 2)
	return l + (yl - l) * mx, r + (yr - r) * mx
end

local function f_crush(l, r)
	local mx = C.m0; C.m0 = mx + C.dm
	local cnt = C.cnt + 1
	if cnt >= C.div then
		cnt = 0
		local q = C.q
		C.hl = floor(l * q + 0.5) / q
		C.hr = floor(r * q + 0.5) / q
	end
	C.cnt = cnt
	return l + (C.hl - l) * mx, r + (C.hr - r) * mx
end

local MCH_BASE = { 0.0140, 0.0190, 0.0245 }
local function f_mod(l, r)
	local mx = M.m0; M.m0 = mx + M.dm
	local n, w = M.n, M.w
	local ph = M.ph
	M.ph = ph + M.inc
	if M.ph >= 1.0 then M.ph = M.ph - 1.0 end
	local ty = M.t
	local wl, wr
	local bl, br = M.bl, M.br
	if ty == 0 then
		bl[w] = l + DNRM; br[w] = r + DNRM
		local amp = (0.5 + M.depth * 5.0) * 0.001 * srate
		local sl, sr_ = 0.0, 0.0
		for v = 1, 3 do
			local base = MCH_BASE[v] * srate
			local o = (v - 1) / 3.0
			sl = sl + rdf(bl, n, w, base + amp * sin(TWO_PI * (ph + o)))
			sr_ = sr_ + rdf(br, n, w, base + amp * sin(TWO_PI * (ph + o + 0.17)))
		end
		wl, wr = sl * 0.3333, sr_ * 0.3333
	elseif ty == 1 then
		local amp = (0.2 + M.depth * 1.8) * 0.001 * srate
		local base = 0.0022 * srate
		local dl = base + amp * sin(TWO_PI * ph)
		local dr = base + amp * sin(TWO_PI * (ph + 0.12))
		local ol, orr = rdf(bl, n, w, dl), rdf(br, n, w, dr)
		bl[w] = l + M.fb * ol + DNRM
		br[w] = r + M.fb * orr + DNRM
		wl, wr = ol, orr
	else
		local a1, a2 = M.ca, M.cb
		local xl, xr = l + M.fb * M.fl + DNRM, r + M.fb * M.fr + DNRM
		local apl, apr = M.apl, M.apr
		for s = 1, M.nst do
			local yl = a1 * xl + apl[s]
			apl[s] = xl - a1 * yl
			xl = yl
			local yr = a2 * xr + apr[s]
			apr[s] = xr - a2 * yr
			xr = yr
		end
		M.fl, M.fr = xl, xr
		wl, wr = xl, xr
	end
	w = w + 1
	if w > n then w = 1 end
	M.w = w
	local dry = 1.0 - 0.5 * mx
	return l * dry + wl * 0.5 * mx, r * dry + wr * 0.5 * mx
end

local function f_trem(l, r)
	local d = T.d0; T.d0 = d + T.dd
	local ph = T.ph
	local s
	if T.sh == 0 then s = 0.5 - 0.5 * cos(TWO_PI * ph)
	else s = 0.5 + 0.5 * tanh_a(3.0 * sin(TWO_PI * ph)) end
	if T.ty == 0 then
		local g = 1.0 - d * s
		return l * g, r * g
	else
		local th = (0.5 + 0.5 * d * (2.0 * s - 1.0)) * PI * 0.5
		return l * cos(th) * 1.41421356, r * sin(th) * 1.41421356
	end
end

local function f_gate(l, r, s)
	-- position of this sample in beats
	local beat = CK.b0 + s * CK.bps
	local div = GT.div
	local pair = 2.0 * div
	local q = beat / pair
	local fr = q - floor(q)
	local idx
	if fr < GT.swing then idx = floor(q) * 2 else idx = floor(q) * 2 + 1 end
	local on = GT.pat[(idx % 16) + 1]
	local tg = (on == 1) and 1.0 or (1.0 - GT.depth)
	local g = GT.g
	if tg > g then g = g + (tg - g) * GT.aa else g = g + (tg - g) * GT.ra end
	GT.g = g
	return l * g, r * g
end

local function sat_loop(x)
	return x / (1.0 + 0.25 * abs(x))
end

local function f_delay(l, r)
	local mx = DL.m0; DL.m0 = mx + DL.dm
	local d = DL.d + (DL.dt - DL.d) * DL.ds
	DL.d = d
	local ty = DL.ty
	local de = d
	if ty == 1 or ty == 2 then
		DL.wph = DL.wph + TWO_PI * 0.55 / srate
		if DL.wph > TWO_PI then DL.wph = DL.wph - TWO_PI end
		de = d * (1.0 + (ty == 1 and 0.0025 or 0.0008) * sin(DL.wph))
	end
	local n, w = DL.n, DL.w
	-- the wobble rides on top of a time that may already sit at the end of the line (long divisions at slow tempos)
	if de > n - 4.0 then de = n - 4.0 end
	local ol, orr = rdf(DL.bl, n, w, de), rdf(DL.br, n, w, de)
	-- loop filters: one-pole high-pass and low-pass
	local s1l = DL.s1l + DL.alp * (ol - DL.s1l) + DNRM
	local s1r = DL.s1r + DL.alp * (orr - DL.s1r) + DNRM
	DL.s1l, DL.s1r = s1l, s1r
	local s2l = DL.s2l + DL.ahp * (s1l - DL.s2l)
	local s2r = DL.s2r + DL.ahp * (s1r - DL.s2r)
	DL.s2l, DL.s2r = s2l, s2r
	local fl, fr = s1l - s2l, s1r - s2r
	if ty == 3 then
		local apl, apr = DL.apl, DL.apr
		for s = 1, 4 do
			local yl = 0.62 * fl + apl[s]
			apl[s] = fl - 0.62 * yl
			fl = yl
			local yr = 0.62 * fr + apr[s]
			apr[s] = fr - 0.62 * yr
			fr = yr
		end
	end
	if ty ~= 0 and ty ~= 4 then fl, fr = sat_loop(fl), sat_loop(fr) else
		fl = clamp(fl, -4.0, 4.0); fr = clamp(fr, -4.0, 4.0)
	end
	local fb = DL.fb
	if ty == 0 then
		local mn = (l + r) * 0.5
		DL.bl[w] = mn + fb * fr + DNRM
		DL.br[w] = fb * fl + DNRM
	else
		DL.bl[w] = l + fb * fl + DNRM
		DL.br[w] = r + fb * fr + DNRM
	end
	w = w + 1
	if w > n then w = 1 end
	DL.w = w
	local g = mx
	if DL.duck > 0.2 then g = g * 10.0 ^ (-DL.duck * min(1.0, E.env * 4.0) / 20.0) end
	return l + fl * g, r + fr * g
end

local function f_throw(l, r)
	local snd = TH.snd + (TH.snd_t - TH.snd) * TH.sa
	TH.snd = snd
	local n, w = TH.n, TH.w
	local d = TH.d
	local ol, orr = rdf(TH.bl, n, w, d), rdf(TH.br, n, w, d)
	local s1l = TH.s1l + TH.alp * (ol - TH.s1l) + DNRM
	local s1r = TH.s1r + TH.alp * (orr - TH.s1r) + DNRM
	TH.s1l, TH.s1r = s1l, s1r
	local s2l = TH.s2l + TH.ahp * (s1l - TH.s2l)
	local s2r = TH.s2r + TH.ahp * (s1r - TH.s2r)
	TH.s2l, TH.s2r = s2l, s2r
	local fl, fr = sat_loop(s1l - s2l), sat_loop(s1r - s2r)
	local mn = (l + r) * 0.5 * snd
	TH.bl[w] = mn + TH.fb * fr + DNRM
	TH.br[w] = TH.fb * fl + DNRM
	w = w + 1
	if w > n then w = 1 end
	TH.w = w
	if TH.left <= 0 then TH.og = TH.og * TH.tdec end
	local g = TH.og * TH.lvl
	return l + fl * g, r + fr * g
end

local function apass(j, x, a)
	local buf, len = R.apb[j], R.al[j]
	local i = R.ai[j]
	local bo = buf[i]
	local wv = x + a * bo + DNRM
	buf[i] = wv
	i = i + 1
	if i > len then i = 1 end
	R.ai[j] = i
	return bo - a * wv
end

local function f_reverb(l, r)
	local mx = R.m0; R.m0 = mx + R.dm
	local mn = (l + r) * 0.5
	-- pre-delay
	local pw = R.pw
	R.pb[pw] = mn
	local x = rdf(R.pb, R.pn, pw, R.pd)
	pw = pw + 1
	if pw > R.pn then pw = 1 end
	R.pw = pw
	-- input band-limit
	R.ls = R.ls + R.lpa * (x - R.ls) + DNRM
	R.hs = R.hs + R.hpa * (R.ls - R.hs)
	x = R.ls - R.hs
	-- diffusion
	local ap = R.nap
	local a = (R.ty == 3) and 0.7 or 0.6
	for j = 1, ap do x = apass(j, x, a) end
	-- combs
	local sl, sr_ = 0.0, 0.0
	local dmp = R.dmp
	local shim = R.shim
	if shim then
		R.sph = R.sph + R.ginc
		if R.sph >= 100.0 then R.sph = R.sph - 100.0 end
	end
	for j = 1, 8 do
		local buf, len = R.cb[j], R.cl[j]
		local i = R.ci[j]
		local y
		if shim then
			local mod_max = 0.0006 * srate
			local dly = len - 1.0 - mod_max + mod_max * sin(TWO_PI * (R.sph * (1.0 + j * 0.13) + j * 0.21))
			y = rdf(buf, len, i, clamp(dly, 4.0, max(4.0, len - 1.0)))
		else
			y = buf[i]
		end
		local st = R.cd[j] * dmp + y * (1.0 - dmp)
		R.cd[j] = st
		buf[i] = x + st * R.cf[j] + DNRM
		i = i + 1
		if i > len then i = 1 end
		R.ci[j] = i
		if j <= 4 then sl = sl + y else sr_ = sr_ + y end
	end
	-- output diffusion
	local ol = apass(7, sl * 0.5, 0.5)
	ol = apass(8, ol, 0.5)
	local orr = apass(9, sr_ * 0.5, 0.5)
	orr = apass(10, orr, 0.5)
	local g = mx * R.lvl
	if R.gate then
		local lvl = abs(mn) * 4.0
		R.ienv = max(lvl, R.ienv * R.gdec)
		if R.ienv > 0.03 then R.gh = floor(R.gbeats * 60.0 / S.bpm * srate) end
		local tg = 0.0
		if R.gh > 0 then R.gh = R.gh - 1; tg = 1.0 end
		R.gg = R.gg + (tg - R.gg) * ((tg > R.gg) and R.gatt or R.grel)
		g = g * R.gg
	end
	if R.duck > 0.2 then g = g * 10.0 ^ (-R.duck * min(1.0, E.env * 4.0) / 20.0) end
	return l + ol * g, r + orr * g
end

local function f_pump(l, r, s)
	local beat = CK.b0 + s * CK.bps
	local rate = PM.rate
	local pos = (beat / rate) % 1.0
	local d = PM.d0; PM.d0 = d + PM.dd
	local tg = 1.0
	if pos < PM.rel then
		local t = pos / PM.rel
		tg = 10.0 ^ (-d * (1.0 - t ^ PM.curve) / 20.0)   -- full duck at the beat, recovered at t = 1
	end
	PM.g = PM.g + (tg - PM.g) * PM.ga
	return l * PM.g, r * PM.g
end

local function f_glue(l, r)
	local mx = GL.m0; GL.m0 = mx + GL.dm
	-- RMS detector, gain computer every 8 samples
	GL.pw = GL.pw + GL.pa * ((l * l + r * r) * 0.5 - GL.pw)
	GL.dcnt = GL.dcnt + 1
	if GL.dcnt >= 8 then
		GL.dcnt = 0
		local db = 10.0 * log(GL.pw + 1e-12) / 2.302585093
		local over = db - GL.thr
		local tgt = 0.0
		if over > 0.0 then tgt = over * (1.0 - 1.0 / GL.ratio) end
		if tgt > GL.gr then GL.gr = GL.gr + (tgt - GL.gr) * GL.aa
		else GL.gr = GL.gr + (tgt - GL.gr) * GL.ar end
		GL.tgt = 10.0 ^ (-GL.gr / 20.0)
	end
	GL.g = GL.g + (GL.tgt - GL.g) * GL.gs
	local g = GL.g
	return l + (l * g - l) * mx, r + (r * g - r) * mx
end

local function f_width(l, r)
	local a = W.a0; W.a0 = a + W.da
	local m, sd = (l + r) * 0.5, (l - r) * 0.5
	if W.keep then
		sd = sd * a
	else
		W.ls = W.ls + W.lc * (sd - W.ls) + DNRM
		sd = W.ls + (sd - W.ls) * a
	end
	return m + sd, m - sd
end

local function lcg()
	local s = (S.rng * 1664525.0 + 1013904223.0) % 4294967296.0
	S.rng = s
	return s / 4294967296.0
end

local function f_tape(l, r)
	local n, w = TP.n, TP.w
	local yl, yr = l, r
	if TP.mod then
		TP.bl[w] = l + DNRM; TP.br[w] = r + DNRM
		local pw, pf = TP.pw + TP.inc_w, TP.pf + TP.inc_f
		local wrap100 = 100.0 * TWO_PI
		if pw >= wrap100 then pw = pw - wrap100 end
		if pf >= wrap100 then pf = pf - wrap100 end
		TP.pw, TP.pf = pw, pf
		local base = TP.base
		local dl = base + TP.aw * sin(pw) + TP.af * sin(pf)
		local dr = base + TP.aw * sin(pw * 1.07 + 0.7) + TP.af * sin(pf * 0.93 + 1.3)
		yl, yr = rdf(TP.bl, n, w, clamp(dl, 1.0, n - 2.0)), rdf(TP.br, n, w, clamp(dr, 1.0, n - 2.0))
		w = w + 1
		if w > n then w = 1 end
		TP.w = w
	end
	if TP.noise > 0.0 then
		local a, b = lcg() * 2.0 - 1.0, lcg() * 2.0 - 1.0
		yl = yl + (a - TP.nlp) * TP.noise * 0.5
		yr = yr + (b - TP.nrp) * TP.noise * 0.5
		TP.nlp, TP.nrp = a, b
	end
	if TP.crack > 0.01 then
		if lcg() < TP.crack * TP.ck_p then
			TP.ck = (lcg() * 2.0 - 1.0) * (0.04 + 0.12 * TP.crack)
			TP.ckr = (lcg() * 2.0 - 1.0) * (0.04 + 0.12 * TP.crack)
		end
		yl = yl + TP.ck; yr = yr + TP.ckr
		TP.ck = TP.ck * TP.ck_d; TP.ckr = TP.ckr * TP.ck_d
	end
	return yl, yr
end

local function f_tapestop(l, r)
	local n, w = TS.n, TS.w
	TS.bl[w] = l + DNRM; TS.br[w] = r + DNRM
	w = w + 1
	if w > n then w = 1 end
	TS.w = w
	local st = TS.st
	if st == 1 then
		local rr = TS.r
		TS.dly = TS.dly + (1.0 - rr)
		if TS.dly > n - 4 then TS.dly = n - 4 end
		local g = (rr * 1.5 > 1.0) and 1.0 or rr * 1.5
		local ol, orr = rdf(TS.bl, n, w, TS.dly), rdf(TS.br, n, w, TS.dly)
		rr = rr * TS.rd
		TS.r = rr
		if rr < 0.012 then TS.st = 2; TS.wait = true end
		return ol * g, orr * g
	elseif st == 2 then
		return 0.0, 0.0
	elseif st == 3 then
		local f = TS.fade + TS.fa
		if f >= 1.0 then f = 1.0; TS.st = 0 end
		TS.fade = f
		return l * f, r * f
	end
	return l, r
end

local function soft_clip(x)
	local a = abs(x)
	if a <= 0.85 then return x end
	local v = 0.85 + 0.15 * tanh_a((a - 0.85) / 0.15)
	return (x < 0.0) and -v or v
end

-- ---------------------------------------------------------------------------
-- Sub-block render
-- ---------------------------------------------------------------------------
-- m samples from `first`, which is sample i0 of the control block (a host block can end part way through one)
local function weigh(j, x)
	local hp, a, b = LM.hp, LM[j], LM[j + 1]
	a = a + hp * (x - a); x = x - a
	b = b + hp * (x - b); x = x - b
	local c = LM[j + 2] + LM.sh * (x - LM[j + 2])
	LM[j], LM[j + 1], LM[j + 2] = a, b, c
	x = x + 0.585 * (x - c)
	return x * x
end

local function run_sub(m, first, i0, il, ir, ol, or_)
	local keep = P.keep
	local f_on, d_on, c_on, m_on, t_on = F.on, D.on, C.on, M.on, T.on
	local g_on, y_on, h_on, r_on = GT.on, DL.on, TH.on, R.on
	local p_on, l_on, w_on, k_on = PM.on, GL.on, W.on, TP.on
	local wet_on = O.wet_on
	local ceil = O.ceil
	local duck_need = (y_on and DL.duck > 0.2) or (r_on and R.duck > 0.2)
	local dwd, dww = O.dwd, O.dww
	local gd, gw = O.gd0 + dwd * i0, O.gw0 + dww * i0
	local sum_d, sum_w = 0.0, 0.0
	local lg = LM.g
	local pg, tp, ln, fall, rise = LM.pg, wet_on and LM.tp or 1.0, LM.n, LM.fall, LM.rise
	local tinc = T.inc
	local pk = O.pk
	local rel = O.rel
	for s = first, first + m - 1 do
		local xl, xr = il[s], ir[s]
		-- a NaN, Inf or runaway sample from upstream counts as silence, so it never reaches the filters and delay lines
		if not (xl > -1.0e6 and xl < 1.0e6) then xl = 0.0 end
		if not (xr > -1.0e6 and xr < 1.0e6) then xr = 0.0 end
		local lo, hl, hr = 0.0, xl, xr
		if keep then lo, hl, hr = split_bands(xl, xr) end
		local wl, wr = hl, hr
		if wet_on then
			if duck_need then
				local a = max(abs(hl), abs(hr))
				if a > E.env then E.env = E.env + (a - E.env) * E.att else E.env = E.env + (a - E.env) * E.rel end
			end
			if f_on then wl, wr = f_filter(wl, wr) end
			if d_on then wl, wr = f_drive(wl, wr) end
			if c_on then wl, wr = f_crush(wl, wr) end
			if m_on then wl, wr = f_mod(wl, wr) end
			if t_on then
				wl, wr = f_trem(wl, wr)
				T.ph = T.ph + tinc
			end
			if g_on then wl, wr = f_gate(wl, wr, s - first + i0) end
			if y_on then wl, wr = f_delay(wl, wr) end
			if h_on then wl, wr = f_throw(wl, wr) end
			if r_on then wl, wr = f_reverb(wl, wr) end
			if p_on then wl, wr = f_pump(wl, wr, s - first + i0) end
			if l_on then wl, wr = f_glue(wl, wr) end
			if w_on then wl, wr = f_width(wl, wr) end
			if k_on then wl, wr = f_tape(wl, wr) end
			wl, wr = f_tapestop(wl, wr)
			sum_d = sum_d + hl * hl + hr * hr
			sum_w = sum_w + wl * wl + wr * wr
		end
		local yl, yr
		if wet_on then
			yl = lo + hl * gd + wl * lg * gw
			yr = lo + hr * gd + wr * lg * gw
		else
			yl, yr = lo + hl, lo + hr
		end
		gd = gd + dwd; gw = gw + dww
		-- never louder than what came in: the whole output is turned down by what the effects added
		if wet_on then
			ln = ln + 1
			if ln >= 4 then
				ln = 0
				LM.si = LM.si + weigh(1, xl) + weigh(4, xr)
				LM.so = LM.so + weigh(7, yl) + weigh(10, yr)
			end
		end
		if pg ~= tp then
			pg = pg + (tp - pg) * ((tp < pg) and fall or rise)
			if pg > 0.9999 and tp == 1.0 then pg = 1.0 end
		end
		yl, yr = yl * pg, yr * pg
		-- peak limiter (instant attack, slow release) then soft clip, both at the ceiling
		local a = max(abs(yl), abs(yr))
		pk = max(a, pk * rel)
		if pk > ceil then
			local g = ceil / pk
			yl, yr = yl * g, yr * g
		end
		yl, yr = soft_clip(yl / ceil) * ceil, soft_clip(yr / ceil) * ceil
		if not (yl == yl) or not (yr == yr) or yl > 8.0 or yl < -8.0 or yr > 8.0 or yr < -8.0 then
			S.nanflag = true
			yl, yr = 0.0, 0.0
		end
		ol[s], or_[s] = yl, yr
	end
	O.pk = pk
	LM.pg, LM.n = pg, ln
	if wet_on and i0 + m >= SUB then
		LM.ei, LM.eo = LM.ei + LM.ad * (LM.si - LM.ei), LM.eo + LM.ad * (LM.so - LM.eo)
		LM.si, LM.so = 0.0, 0.0
		if LM.ei > 1e-8 and LM.eo > 1e-10 then LM.tp = clamp(sqrt(0.89 * LM.ei / LM.eo), 0.1, 1.0) end
	end
	-- slow loudness match (2 s detectors, +/- 6 dB)
	if i0 == 0 then S.sum_d, S.sum_w = 0.0, 0.0 end
	S.sum_d, S.sum_w = S.sum_d + sum_d, S.sum_w + sum_w
	if wet_on and i0 + m >= SUB then
		local d, w = LM.d + LM.ad * (S.sum_d / SUB - LM.d), LM.w + LM.ad * (S.sum_w / SUB - LM.w)
		LM.d, LM.w = d, w
		if d > 1e-7 and w > 1e-9 then
			local tg = clamp(sqrt(d / w), 0.5, 2.0)
			LM.g = LM.g + (tg - LM.g) * LM.ag
		end
	end
end

-- ---------------------------------------------------------------------------
-- Host entry points
-- ---------------------------------------------------------------------------
function dsp_init(rate)
	srate = (rate and rate > 8000) and rate or 48000.0
	local r48 = 48000.0 / srate
	O.rel = exp(log(0.9998) * r48)
	D.dcr = 0.995 ^ r48
	GL.gs = 1.0 - 0.98 ^ r48
	E.att = 1.0 - 0.98 ^ r48
	E.rel = 1.0 - 0.9997 ^ r48
	R.gdec = 0.9995 ^ r48
	R.gatt = 1.0 - 0.95 ^ r48
	R.grel = 1.0 - 0.988 ^ r48
	TP.ck_p = 6e-5 * r48
	TP.ck_d = 0.55 ^ r48
	alloc_memory()
	resolve_all()
	reset_audio()
	for j = 1, 8 do R.ci[j] = 1 end
	for j = 1, 10 do R.ai[j] = 1 end
	R.pw = 1
	S.genre, S.prog = -1, -1
	S.first = true
	S.fbeat = 0.0
	S.left, S.sum_d, S.sum_w = 0, 0.0, 0.0
	S.rng = 12345.0
	TS.rd = 0.99
	M.w = 1
	TS.fa = 1.0 / (0.005 * srate)
end

local function num(v, d)
	if v == nil or v ~= v then return d end
	return v
end

local function read_params(ctrl)
	P.genre = clamp(floor((ctrl[1] or 0) + 0.5), 0, max(NG - 1, 0)) + 1
	P.prog = clamp(floor((ctrl[2] or 1) + 0.5), 0, 7)
	P.inten = clamp(ctrl[3] or 0.6, 0.0, 1.0)
	P.phr = clamp(floor((ctrl[4] or 0) + 0.5), 0, 5)
	P.cr = clamp(ctrl[5] or 0.5, 0.0, 1.0)
	P.tch = clamp(ctrl[6] or 0.5, 0.0, 1.0)
	P.wet = clamp(ctrl[7] or 1.0, 0.0, 1.0)
	P.keep = (ctrl[8] or 1) >= 0.5
	P.split = num(ctrl[9], 110.0)
	P.bpm = clamp(ctrl[10] or 120.0, 20.0, 999.0)
	for i = 1, 12 do P.trim[i] = clamp(ctrl[10 + i] or 0.0, -1.0, 1.0) end
	P.ceil = clamp(ctrl[23] or -1.0, -6.0, 0.0)
	P.c_thr, P.c_ts, P.c_snap = num(ctrl[24], 0), num(ctrl[25], 0), num(ctrl[26], 0)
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

	if NG < 1 then
		for s = 1, n_samples do out_l[s] = in_l[s]; out_r[s] = in_r[s] end
		return
	end
	read_params(ctrl)

	-- clock: host beat when rolling, free-running (continuing from the last beat) otherwise
	local bpm = P.bpm
	local rolling = false
	if time ~= nil then
		if time.tempo ~= nil and time.tempo >= 20.0 and time.tempo <= 999.0 then bpm = time.tempo end
		if time.beat ~= nil and time.beat_end ~= nil and time.beat_end > time.beat then
			rolling = true
			S.fbeat = time.beat
		end
	end
	S.bpm = bpm
	local bps = bpm / (60.0 * srate)

	-- genre / program changes reset cleanly
	if P.genre ~= S.genre then
		S.genre = P.genre
		load_genre(P.genre)
		setup_reverb()
		reset_audio()
		S.prog = -1
	end
	if P.prog ~= S.prog then
		S.prog = P.prog
		set_program(P.prog)
	end
	-- counters fire on change
	if S.first then
		S.last_thr, S.last_ts, S.last_snap = P.c_thr, P.c_ts, P.c_snap
		S.first = false
	else
		if P.c_thr ~= S.last_thr then S.last_thr = P.c_thr; S.thr_pend = true end
		if P.c_ts ~= S.last_ts then S.last_ts = P.c_ts; S.ts_pend = true end
		if P.c_snap ~= S.last_snap then
			S.last_snap = P.c_snap
			local pov = (RPc and RPc.bars or RGc.phrase)
			if P.phr > 0 then pov = BARS_OVR[P.phr + 1] end
			S.snap_end = (floor(S.fbeat / 4.0 / pov) + 1.0) * pov * 4.0
		end
	end

	-- the control clock counts samples, not host blocks, so the sound does not depend on the audio block size
	local pos = 0
	while pos < n_samples do
		if S.left == 0 then
			-- the nudge keeps a step that starts exactly on this sample from flipping with rounding
			control(SUB, S.fbeat + pos * bps + 1e-9, bps, bpm)
			S.left = SUB
		end
		local m = n_samples - pos
		if m > S.left then m = S.left end
		run_sub(m, pos + 1, SUB - S.left, in_l, in_r, out_l, out_r)
		S.left = S.left - m
		pos = pos + m
	end
	S.fbeat = S.fbeat + n_samples * bps
	if S.nanflag then
		S.nanflag = false
		reset_audio()
	end
end
