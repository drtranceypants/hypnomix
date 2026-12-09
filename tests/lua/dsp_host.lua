-- A stand-in for the parts of HypnoMix Studio's Lua DSP host the bundled effects use, so they can be rendered with any
-- block size without the engine (tests/test_studio_lua_quality.py).
--
--   lua dsp_host.lua <effect.lua> <in.f32> <out.f32> <rate> <bpm> <rolling 0|1> <blocks "512" or "1,7,64"> [Name=value ...]
--
-- in.f32 / out.f32: interleaved stereo 32-bit floats.

local script, in_path, out_path, rate, bpm, rolling, blocks = arg[1], arg[2], arg[3], tonumber(arg[4]),
  tonumber(arg[5]), arg[6] == "1", arg[7]

local function view(mem, off)
  return setmetatable({}, {
    __index = function(_, i) return mem[off + i] or 0.0 end,
    __newindex = function(_, i, v) mem[off + i] = string.unpack("f", string.pack("f", v)) end,
  })
end

ARDOUR = {
  ChanMapping = { Invalid = -1 },
  DataType = function(name) return name end,
  DSP = {
    DspShm = function()
      local mem = {}
      return { to_float = function(_, off) return { array = function() return view(mem, off) end } end,
               clear = function() mem = {} end }
    end,
  },
}

ardour = function() end                       -- the script header: ardour { ["type"] = "dsp", ... }
dofile(script)

local ports, names = {}, {}
for i, p in ipairs(dsp_params()) do
  if p.type ~= "output" then
    names[p.name] = i
    ports[i] = p.default
  else
    ports[i] = 0
  end
end
for i = 8, #arg do
  local name, value = arg[i]:match("^(.-)=(.*)$")
  assert(names[name], "no such control: " .. tostring(name))
  ports[names[name]] = tonumber(value)
end
if names["Tempo (BPM)"] then ports[names["Tempo (BPM)"]] = bpm end
CtrlPorts = { array = function() return ports end }

dsp_init(rate)
if dsp_configure then dsp_configure({ n_audio = function() return 2 end }, { n_audio = function() return 2 end }) end

local data = assert(io.open(in_path, "rb")):read("a")
local frames = #data // 8
local sizes = {}
for s in blocks:gmatch("%d+") do sizes[#sizes + 1] = tonumber(s) end
local out = assert(io.open(out_path, "wb"))

local done, k = 0, 0
while done < frames do
  local n = math.min(sizes[k % #sizes + 1], frames - done)
  k = k + 1
  local il, ir, ol, orr = {}, {}, {}, {}
  for s = 1, n do
    il[s], ir[s] = string.unpack("ff", data, (done + s - 1) * 8 + 1)
    ol[s], orr[s] = 0.0, 0.0
  end
  if rolling then
    time = { sample = done, sample_end = done + n, beat = done * bpm / (60.0 * rate),
             beat_end = (done + n) * bpm / (60.0 * rate), tempo = bpm }
  else
    time = { sample = 0, sample_end = 0, beat = 0.0, beat_end = 0.0, tempo = bpm }
  end
  if dsp_run then
    local function chan(t) return { array = function() return t end } end
    dsp_run({ chan(il), chan(ir) }, { chan(ol), chan(orr) }, n)
  else
    local lanes = { [10] = il, [11] = ir, [20] = ol, [21] = orr }
    local bufs = { get_audio = function(_, c) return { data = function() return { array = function() return lanes[c] end } end } end }
    local map_in = { get = function(_, _, i) return 10 + i end }
    local map_out = { get = function(_, _, i) return 20 + i end }
    dsp_runmap(bufs, map_in, map_out, n, 0)
  end
  for s = 1, n do out:write(string.pack("ff", ol[s], orr[s])) end
  done = done + n
end
out:close()
