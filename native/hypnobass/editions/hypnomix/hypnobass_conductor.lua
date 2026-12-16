ardour {
  ["type"] = "EditorAction",
  name = "HypnoBass: Create 8-Bar Dubstep Arrangement Markers",
  author = "HypnoMix",
  description = "Creates 8-bar arrangement range markers aligned with HypnoBass Auto-Mode Conductor sections."
}

function factory()
  return function()
    local tm = Temporal.TempoMap.read()
    local sections = { "INTRO", "BUILD", "DROP A", "SWITCH-UP", "BREAKDOWN", "BUILD 2", "DROP B" }
    local locs = Session:locations()
    for i, name in ipairs(sections) do
      local b_start = Temporal.Beats((i - 1) * 32, 0)
      local b_end   = Temporal.Beats(i * 32, 0)
      local s_pos = tm:sample_at(b_start)
      local e_pos = tm:sample_at(b_end)
      local loc = ARDOUR.Location(Session, s_pos, e_pos, name, ARDOUR.Location.Flags.IsRangeMarker)
      locs:add(loc, true)
    end
  end
end
