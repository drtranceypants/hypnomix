-- HypnoBass REAPER Edition: Regions -> Auto Section Automation Envelope
-- Maps REAPER regions named INTRO / BUILD / DROP / SWITCH / BREAKDOWN to HypnoBass param "Auto Section".
local sec_map = { intro = 0, build = 1, drop = 2, switch = 3, breakdown = 4 }
local track = reaper.GetSelectedTrack(0, 0)
if not track then reaper.MB("Select a track with HypnoBass loaded.", "HypnoBass", 0) return end
local fx = reaper.TrackFX_GetByName(track, "HypnoBass", false)
if fx < 0 then reaper.MB("HypnoBass not found on selected track.", "HypnoBass", 0) return end

local param_idx = -1
for i = 0, reaper.TrackFX_GetNumParams(track, fx) - 1 do
  local _, name = reaper.TrackFX_GetParamName(track, fx, i, "")
  if name:lower():find("auto section") then param_idx = i break end
end
if param_idx < 0 then reaper.MB("Auto Section parameter not found.", "HypnoBass", 0) return end

local env = reaper.GetFXEnvelope(track, fx, param_idx, true)
local _, num_m, num_r = reaper.CountProjectMarkers(0)
reaper.Undo_BeginBlock()
for i = 0, num_m + num_r - 1 do
  local _, isrgn, pos, _, name = reaper.EnumProjectMarkers(i)
  if isrgn then
    local low = name:lower()
    for k, v in pairs(sec_map) do
      if low:find(k) then
        -- Normalize -1..5 -> 0..1
        local norm = (v - (-1)) / 6.0
        reaper.InsertEnvelopePoint(env, pos, norm, 5, 0, false, true)
        break
      end
    end
  end
end
reaper.Envelope_SortPoints(env)
reaper.Undo_EndBlock("HypnoBass: Regions to Auto Sections", -1)
