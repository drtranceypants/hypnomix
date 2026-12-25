// Genre-matched DJ Mode FX Chain presets for HYPNOBASS v2
// Maps Clean Bypass (-1), all 17 Auto Conductor vibes (vibeIdx 0..16), plus performance chains that belong to no vibe (vibeIdx -1).

export const DJ_FX_CHAINS = [
  {
    id: "clean-bypass",
    name: "Clean Bypass",
    vibeIdx: -1,
    params: {
      "dj.pitch": 0,
      "dj.drive": 0.0,
      "dj.filter": 0.0,
      "dj.k4_mode": 1,
      "dj.k4_amt": 0.0,
      "dj.echo": 0.0,
      "dj.wash": 0.0,
      "dj.auto": 0
    }
  },
  {
    id: "deep-140-dub-chamber",
    name: "Deep 140 Dub Chamber",
    vibeIdx: 0,
    params: {
      "dj.pitch": 0,
      "dj.drive": 0.18,
      "dj.filter": -0.18,
      "dj.k4_mode": 1,
      "dj.k4_amt": 0.15,
      "dj.echo": 0.48,
      "dj.wash": 0.32,
      "dj.auto": 0
    }
  },
  {
    id: "2011-brostep-festival",
    name: "2011 Brostep Festival",
    vibeIdx: 1,
    params: {
      "dj.pitch": 0,
      "dj.drive": 0.42,
      "dj.filter": 0.06,
      "dj.k4_mode": 1,
      "dj.k4_amt": 0.35,
      "dj.echo": 0.22,
      "dj.wash": 0.18,
      "dj.auto": 0
    }
  },
  {
    id: "trench-riddim-comb",
    name: "Trench Riddim Comb",
    vibeIdx: 2,
    params: {
      "dj.pitch": 0,
      "dj.drive": 0.38,
      "dj.filter": -0.08,
      "dj.k4_mode": 1,
      "dj.k4_amt": 0.55,
      "dj.echo": 0.16,
      "dj.wash": 0.10,
      "dj.auto": 0
    }
  },
  {
    id: "tearout-nuclear-clip",
    name: "Tearout Nuclear Clip",
    vibeIdx: 3,
    params: {
      "dj.pitch": 0,
      "dj.drive": 0.78,
      "dj.filter": 0.12,
      "dj.k4_mode": 1,
      "dj.k4_amt": 0.45,
      "dj.echo": 0.10,
      "dj.wash": 0.14,
      "dj.auto": 0
    }
  },
  {
    id: "colour-bass-shimmer",
    name: "Colour Bass Shimmer",
    vibeIdx: 4,
    params: {
      "dj.pitch": 0,
      "dj.drive": 0.16,
      "dj.filter": 0.15,
      "dj.k4_mode": 2,
      "dj.k4_amt": 0.28,
      "dj.echo": 0.36,
      "dj.wash": 0.46,
      "dj.auto": 0
    }
  },
  {
    id: "future-riddim-glitch",
    name: "Future Riddim Glitch",
    vibeIdx: 5,
    params: {
      "dj.pitch": 0,
      "dj.drive": 0.24,
      "dj.filter": 0.08,
      "dj.k4_mode": 0,
      "dj.k4_amt": 0.48,
      "dj.echo": 0.34,
      "dj.wash": 0.26,
      "dj.auto": 0
    }
  },
  {
    id: "melodic-anthem-wash",
    name: "Melodic Anthem Wash",
    vibeIdx: 6,
    params: {
      "dj.pitch": 0,
      "dj.drive": 0.14,
      "dj.filter": 0.05,
      "dj.k4_mode": 2,
      "dj.k4_amt": 0.38,
      "dj.echo": 0.38,
      "dj.wash": 0.58,
      "dj.auto": 0
    }
  },
  {
    id: "space-bass-alien-echo",
    name: "Space Bass Alien Echo",
    vibeIdx: 7,
    params: {
      "dj.pitch": 0,
      "dj.drive": 0.28,
      "dj.filter": -0.14,
      "dj.k4_mode": 1,
      "dj.k4_amt": 0.32,
      "dj.echo": 0.56,
      "dj.wash": 0.42,
      "dj.auto": 0
    }
  },
  {
    id: "neuro-halftime-crunch",
    name: "Neuro Halftime Crunch",
    vibeIdx: 8,
    params: {
      "dj.pitch": 0,
      "dj.drive": 0.56,
      "dj.filter": -0.06,
      "dj.k4_mode": 2,
      "dj.k4_amt": 0.34,
      "dj.echo": 0.18,
      "dj.wash": 0.12,
      "dj.auto": 0
    }
  },
  {
    id: "jump-up-dnb-pump",
    name: "Jump-Up DnB Pump",
    vibeIdx: 9,
    params: {
      "dj.pitch": 0,
      "dj.drive": 0.44,
      "dj.filter": 0.10,
      "dj.k4_mode": 2,
      "dj.k4_amt": 0.58,
      "dj.echo": 0.14,
      "dj.wash": 0.08,
      "dj.auto": 0
    }
  },
  {
    id: "festival-trap-stutter",
    name: "Festival Trap Stutter",
    vibeIdx: 10,
    params: {
      "dj.pitch": 0,
      "dj.drive": 0.36,
      "dj.filter": 0.14,
      "dj.k4_mode": 0,
      "dj.k4_amt": 0.54,
      "dj.echo": 0.28,
      "dj.wash": 0.24,
      "dj.auto": 0
    }
  },
  {
    id: "cyberpunk-industrial",
    name: "Cyberpunk Industrial",
    vibeIdx: 11,
    params: {
      "dj.pitch": 0,
      "dj.drive": 0.68,
      "dj.filter": -0.12,
      "dj.k4_mode": 0,
      "dj.k4_amt": 0.36,
      "dj.echo": 0.24,
      "dj.wash": 0.30,
      "dj.auto": 0
    }
  },
  {
    id: "bass-house-filter-sweep",
    name: "Bass House Filter Sweep",
    vibeIdx: 12,
    params: {
      "dj.pitch": 0,
      "dj.drive": 0.30,
      "dj.filter": -0.22,
      "dj.k4_mode": 2,
      "dj.k4_amt": 0.52,
      "dj.echo": 0.20,
      "dj.wash": 0.14,
      "dj.auto": 1
    }
  },
  {
    id: "ukg-2-step-dub",
    name: "UKG 2-Step Dub",
    vibeIdx: 13,
    params: {
      "dj.pitch": 0,
      "dj.drive": 0.20,
      "dj.filter": -0.10,
      "dj.k4_mode": 2,
      "dj.k4_amt": 0.32,
      "dj.echo": 0.44,
      "dj.wash": 0.26,
      "dj.auto": 0
    }
  },
  {
    id: "deathstep-terror-wash",
    name: "Deathstep Terror Wash",
    vibeIdx: 14,
    params: {
      "dj.pitch": 0,
      "dj.drive": 0.72,
      "dj.filter": -0.16,
      "dj.k4_mode": 1,
      "dj.k4_amt": 0.42,
      "dj.echo": 0.30,
      "dj.wash": 0.54,
      "dj.auto": 0
    }
  },
  {
    id: "psy-hybrid-gate",
    name: "Psy-Hybrid Gate",
    vibeIdx: 15,
    params: {
      "dj.pitch": 0,
      "dj.drive": 0.34,
      "dj.filter": 0.12,
      "dj.k4_mode": 0,
      "dj.k4_amt": 0.62,
      "dj.echo": 0.46,
      "dj.wash": 0.22,
      "dj.auto": 0
    }
  },
  {
    id: "hypnocomb-145-phase",
    name: "HypnoComb 145",
    vibeIdx: 16,
    params: {
      "dj.pitch": 0,
      "dj.drive": 0.32,
      "dj.filter": 0.08,
      "dj.k4_mode": 1,
      "dj.k4_amt": 0.44,
      "dj.echo": 0.26,
      "dj.wash": 0.24,
      "dj.auto": 0
    }
  },
  {
    id: "equator-shimmer-wash",
    name: "Equator Shimmer Wash",
    vibeIdx: -1,
    params: {
      "dj.pitch": 0,
      "dj.drive": 0.08,
      "dj.filter": 0.06,
      "dj.k4_mode": 2,
      "dj.k4_amt": 0.18,
      "dj.echo": 0.42,
      "dj.wash": 0.68,
      "dj.auto": 0
    }
  },
  {
    id: "warehouse-tape-crunch",
    name: "Warehouse Tape Crunch",
    vibeIdx: -1,
    params: {
      "dj.pitch": 0,
      "dj.drive": 0.62,
      "dj.filter": -0.16,
      "dj.k4_mode": 0,
      "dj.k4_amt": 0.28,
      "dj.echo": 0.34,
      "dj.wash": 0.26,
      "dj.auto": 0
    }
  },
  {
    id: "festival-drop-pump",
    name: "Festival Drop Pump",
    vibeIdx: -1,
    params: {
      "dj.pitch": 0,
      "dj.drive": 0.38,
      "dj.filter": 0.04,
      "dj.k4_mode": 2,
      "dj.k4_amt": 0.72,
      "dj.echo": 0.20,
      "dj.wash": 0.18,
      "dj.auto": 0
    }
  },
  {
    id: "dj-dub-vowel-yoi",
    name: "DJ Dubstep: Vowel Yoi Talkbox",
    vibeIdx: -1,
    params: {
      "dj.pitch": 0, "dj.drive": 0.32, "dj.filter": 0.0, "dj.k4_mode": 1, "dj.k4_amt": 0.88,
      "dj.dub_style": 1, "dj.dub_shape": 2, "dj.dub_feel": 0, "dj.dub_rate": 3,
      "dj.dub_disp": 0.52, "dj.dub_ott": 0.72, "dj.dub_metal": 0.15, "dj.dub_target": 0,
      "dj.echo": 0.16, "dj.wash": 0.12, "dj.auto": 0
    }
  },
  {
    id: "dj-dub-riddim-comb",
    name: "DJ Dubstep: Trench Riddim Comb",
    vibeIdx: -1,
    params: {
      "dj.pitch": 0, "dj.drive": 0.42, "dj.filter": 0.0, "dj.k4_mode": 1, "dj.k4_amt": 0.90,
      "dj.dub_style": 2, "dj.dub_shape": 3, "dj.dub_feel": 0, "dj.dub_rate": 2,
      "dj.dub_disp": 0.40, "dj.dub_ott": 0.75, "dj.dub_metal": 0.38, "dj.dub_target": 1,
      "dj.echo": 0.12, "dj.wash": 0.10, "dj.auto": 0
    }
  },
  {
    id: "dj-dub-tearout-shred",
    name: "DJ Dubstep: Tearout Freq Shred",
    vibeIdx: -1,
    params: {
      "dj.pitch": 0, "dj.drive": 0.65, "dj.filter": 0.04, "dj.k4_mode": 1, "dj.k4_amt": 0.92,
      "dj.dub_style": 3, "dj.dub_shape": 4, "dj.dub_feel": 0, "dj.dub_rate": 3,
      "dj.dub_disp": 0.65, "dj.dub_ott": 0.85, "dj.dub_metal": 0.72, "dj.dub_target": 0,
      "dj.echo": 0.08, "dj.wash": 0.10, "dj.auto": 0
    }
  },
  {
    id: "dj-dub-colour-flip",
    name: "DJ Dubstep: Colour Bass Flip",
    vibeIdx: -1,
    params: {
      "dj.pitch": 0, "dj.drive": 0.18, "dj.filter": 0.05, "dj.k4_mode": 1, "dj.k4_amt": 0.84,
      "dj.dub_style": 5, "dj.dub_shape": 1, "dj.dub_feel": 0, "dj.dub_rate": 2,
      "dj.dub_disp": 0.48, "dj.dub_ott": 0.76, "dj.dub_metal": 0.10, "dj.dub_target": 3,
      "dj.echo": 0.28, "dj.wash": 0.32, "dj.auto": 0
    }
  },
  {
    id: "dj-dub-coupled-yoi",
    name: "DJ Dubstep: Coupled Yoi Growl",
    vibeIdx: -1,
    params: {
      "dj.pitch": 0, "dj.drive": 0.54, "dj.filter": -0.04, "dj.k4_mode": 1, "dj.k4_amt": 0.88,
      "dj.dub_style": 1, "dj.dub_shape": 1, "dj.dub_feel": 0, "dj.dub_rate": 3,
      "dj.dub_disp": 0.52, "dj.dub_ott": 0.78, "dj.dub_metal": 0.26, "dj.dub_target": 1,
      "dj.echo": 0.16, "dj.wash": 0.14, "dj.auto": 1
    }
  },
  {
    id: "dj-dub-fm-call-resp",
    name: "DJ Dubstep: FM Call & Response",
    vibeIdx: -1,
    params: {
      "dj.pitch": 0, "dj.drive": 0.62, "dj.filter": 0.02, "dj.k4_mode": 1, "dj.k4_amt": 0.90,
      "dj.dub_style": 1, "dj.dub_shape": 2, "dj.dub_feel": 1, "dj.dub_rate": 4,
      "dj.dub_disp": 0.58, "dj.dub_ott": 0.82, "dj.dub_metal": 0.42, "dj.dub_target": 1,
      "dj.echo": 0.18, "dj.wash": 0.12, "dj.auto": 1
    }
  },
  {
    id: "dj-dub-neuro-notch",
    name: "DJ Dubstep: Neuro Reese Swell",
    vibeIdx: -1,
    params: {
      "dj.pitch": 0, "dj.drive": 0.46, "dj.filter": -0.10, "dj.k4_mode": 2, "dj.k4_amt": 0.76,
      "dj.dub_style": 4, "dj.dub_shape": 0, "dj.dub_feel": 0, "dj.dub_rate": 1,
      "dj.dub_disp": 0.46, "dj.dub_ott": 0.66, "dj.dub_metal": 0.22, "dj.dub_target": 1,
      "dj.echo": 0.22, "dj.wash": 0.20, "dj.auto": 1
    }
  },
  {
    id: "dj-dub-predrop-riser",
    name: "DJ Dubstep: Pre-Drop Vacuum Build",
    vibeIdx: -1,
    params: {
      "dj.pitch": 0, "dj.drive": 0.36, "dj.filter": 0.58, "dj.k4_mode": 0, "dj.k4_amt": 0.72,
      "dj.dub_style": 3, "dj.dub_shape": 2, "dj.dub_feel": 0, "dj.dub_rate": 5,
      "dj.dub_disp": 0.60, "dj.dub_ott": 0.74, "dj.dub_metal": 0.45, "dj.dub_target": 0,
      "dj.echo": 0.46, "dj.wash": 0.58, "dj.auto": 1
    }
  }
];
