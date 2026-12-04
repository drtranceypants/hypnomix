-- Offline host for hypnomix_genre.lua (stereo, interleaved float32 in and out).
--   luajit tools/genre_run.lua plugin.lua in.f32 out.f32 srate bpm "port=val[@sec],port=val[@sec]" [blocksize]
-- Ports are the 0-based port numbers of the plug-in (0 Genre ... 25 Snap Home). "port=val@sec" sets the value
-- from that second on, so counters (Throw Now, Tape Stop Now, Snap Home) can be changed mid-run.
-- Host BPM (port 9) defaults to the bpm argument. Set GENRE_NOTIME=1 to run without host time (free-running clock).
-- Prints rt_factor (processing time / audio time) to stderr.
local ffi = require("ffi")
local plugin, inp, outp = arg[1], arg[2], arg[3]
local sr, bpm = tonumber(arg[4]), tonumber(arg[5])
local pstr, blocksz = arg[6] or "", tonumber(arg[7] or 512)

ardour = function() end
local function zeros(n) local t = {} for i = 1, n do t[i] = 0.0 end return t end
local slices = {}
ARDOUR = {
	DSP = { DspShm = function(n)
		local o = {}
		function o:clear() for _, t in ipairs(slices) do for i = 1, #t do t[i] = 0.0 end end end
		function o:to_float(off)
			local t = zeros(n - off)
			slices[#slices + 1] = t
			return { array = function() return t end }
		end
		return o
	end },
	DataType = function() return "audio" end,
	ChanMapping = { Invalid = -1 },
}
dofile(plugin)

local params = dsp_params()
local ctrl = {}
for i, p in ipairs(params) do ctrl[i] = p.default end
ctrl[10] = bpm
local changes = {}
for k, v, at in string.gmatch(pstr, "(%d+)=([%-%d%.e]+)@?([%d%.]*)") do
	local port, val = tonumber(k) + 1, tonumber(v)
	if at ~= "" then changes[#changes + 1] = { t = tonumber(at), port = port, val = val }
	else ctrl[port] = val end
end
table.sort(changes, function(a, b) return a.t < b.t end)
CtrlPorts = { array = function() return ctrl end }

local f = assert(io.open(inp, "rb")); local data = f:read("*a"); f:close()
local n = math.floor(#data / 8)
local src = ffi.cast("const float*", data)
local dst = ffi.new("float[?]", n * 2)
dsp_init(sr)
local il, ir, ol, or_ = zeros(blocksz), zeros(blocksz), zeros(blocksz), zeros(blocksz)
local chans = { il, ir, ol, or_ }
local bufs = { get_audio = function(_, c) return { data = function() return { array = function() return chans[c + 1] end } end } end }
local in_map = { get = function(_, _, i) return i end }
local out_map = { get = function(_, _, i) return i + 2 end }
local bps = bpm / (60.0 * sr)
local notime = os.getenv("GENRE_NOTIME")
local t0 = os.clock()
local pos, ci = 0, 1
while pos < n do
	local m = math.min(blocksz, n - pos)
	while changes[ci] and changes[ci].t * sr <= pos do ctrl[changes[ci].port] = changes[ci].val; ci = ci + 1 end
	for i = 1, m do il[i] = src[(pos + i - 1) * 2]; ir[i] = src[(pos + i - 1) * 2 + 1] end
	if not notime then time = { tempo = bpm, beat = pos * bps, beat_end = (pos + m) * bps } end
	dsp_runmap(bufs, in_map, out_map, m, 0)
	for i = 1, m do dst[(pos + i - 1) * 2] = ol[i]; dst[(pos + i - 1) * 2 + 1] = or_[i] end
	pos = pos + m
end
io.stderr:write(string.format("rt_factor=%.3f\n", (os.clock() - t0) / (n / sr)))
local o = assert(io.open(outp, "wb")); o:write(ffi.string(dst, n * 8)); o:close()
