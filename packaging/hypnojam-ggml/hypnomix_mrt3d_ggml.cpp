/*
 * hypnomix_mrt3d_ggml.cpp — Cross-platform HypnoJam sidecar daemon backed by
 * mrt.cpp (GGML Magenta RealTime 3 C ABI v1: CUDA / Metal / Vulkan / CPU).
 *
 * Bridges:
 *   1. HypnoJam plugin SHM ring (/hypnomix_mrt3_v1, 48 kHz stereo, 1920-frame ticks)
 *   2. mrt.cpp dynamic runtime (libmrt-runtime.dylib / mrt-runtime.dll / libmrt-runtime.so)
 *   3. Loopback HTTP JSON API on 127.0.0.1:<port> (/status, /health, /config, /reset)
 *
 * MIT License — Copyright (c) 2026 Dr. Trance / HypnoMix.
 * Uses mrt_c_api_v1.h from betweentwomidnights/mrt.cpp (MIT License).
 */

#include <cstdio>
#include "mrt_c_api_v1.h"
#include "hx_mrt3_shm.h"

#include <atomic>
#include <chrono>
#include <csignal>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <mutex>
#include <sstream>
#include <string>
#include <thread>
#include <vector>

#if defined(_WIN32)
#  define WIN32_LEAN_AND_MEAN
#  include <windows.h>
#  include <winsock2.h>
#  include <ws2tcpip.h>
#  pragma comment(lib, "ws2_32.lib")
using lib_handle_t = HMODULE;
using sock_t = SOCKET;
static inline void sock_close(sock_t s) { closesocket(s); }
static inline int get_pid_int() { return static_cast<int>(GetCurrentProcessId()); }
#else
#  include <arpa/inet.h>
#  include <dlfcn.h>
#  include <fcntl.h>
#  include <netinet/in.h>
#  include <sys/mman.h>
#  include <sys/socket.h>
#  include <sys/stat.h>
#  include <unistd.h>
using lib_handle_t = void *;
using sock_t = int;
static inline void sock_close(sock_t s) { close(s); }
static inline int get_pid_int() { return static_cast<int>(getpid()); }
#endif

namespace fs = std::filesystem;

namespace {

constexpr uint32_t kBlockFrames = MRT_STREAM_BLOCK_FRAMES_V1; /* 1920 @ 48 kHz = 40 ms */
std::atomic<bool> g_stop{false};

void on_signal(int) { g_stop.store(true); }

lib_handle_t dyn_open(const std::string &path) {
#if defined(_WIN32)
  return LoadLibraryA(path.c_str());
#else
  return dlopen(path.c_str(), RTLD_NOW | RTLD_LOCAL);
#endif
}

void *dyn_sym(lib_handle_t h, const char *name) {
#if defined(_WIN32)
  return reinterpret_cast<void *>(GetProcAddress(h, name));
#else
  return dlsym(h, name);
#endif
}

void dyn_close(lib_handle_t h) {
  if (!h) return;
#if defined(_WIN32)
  FreeLibrary(h);
#else
  dlclose(h);
#endif
}

std::string dyn_err() {
#if defined(_WIN32)
  return "Win32 error " + std::to_string(GetLastError());
#else
  const char *e = dlerror();
  return e ? std::string(e) : std::string("unknown dlerror");
#endif
}

struct RuntimeFns {
  lib_handle_t lib = nullptr;
  const mrt_api_v1 *api = nullptr;
  const mrt_stream_api_v1 *stream = nullptr;
  bool has_controls_v02 = false;

  bool load(const std::string &path, std::string &err_out) {
    lib = dyn_open(path);
    if (!lib) {
      err_out = "failed to load runtime '" + path + "': " + dyn_err();
      return false;
    }
    using get_api_fn = const mrt_api_v1 *(MRT_CALL *)(uint32_t);
    using get_stream_fn = const mrt_stream_api_v1 *(MRT_CALL *)(uint32_t);
    auto fn_api = reinterpret_cast<get_api_fn>(dyn_sym(lib, "mrt_get_api"));
    auto fn_stream = reinterpret_cast<get_stream_fn>(dyn_sym(lib, "mrt_get_stream_api"));
    if (!fn_api || !fn_stream) {
      err_out = "runtime missing mrt_get_api or mrt_get_stream_api";
      dyn_close(lib);
      lib = nullptr;
      return false;
    }
    api = fn_api(MRT_ABI_VERSION_1);
    stream = fn_stream(MRT_STREAM_ABI_VERSION_1);
    if (!api || !stream) {
      err_out = "runtime does not support MRT ABI v1 / Stream ABI v1";
      dyn_close(lib);
      lib = nullptr;
      return false;
    }
    has_controls_v02 =
        stream->size >= (offsetof(mrt_stream_api_v1, set_controls) + sizeof(stream->set_controls)) &&
        stream->controls_init != nullptr && stream->set_controls != nullptr;
    return true;
  }

  ~RuntimeFns() { dyn_close(lib); }
};

struct DaemonConfig {
  int port = 17393;
  int role = HX_MRT3_ROLE_DRUMS;
  std::string prompt = "tight organic acoustic drums following my groove";
  std::string weights_dir;
  std::string runtime_path;
  std::string model_path;
  std::string codec_path;
  std::string musiccoca_dir;
#if defined(__APPLE__) && defined(__aarch64__)
  std::string backend = "metal";
#else
  std::string backend = "cuda";
#endif
  uint32_t seed = 42;
  uint32_t top_k = 40;
  float role_strength = 3.6f;
  float audio_follow = 0.6f;
  float style_strength = 1.4f;
  float temperature = 1.0f;
  bool probe_only = false;
};

struct ShmHandle {
  hx_mrt3_shm_t *ptr = nullptr;
#if defined(_WIN32)
  HANDLE map_h = nullptr;
#else
  int fd = -1;
#endif

  bool open_or_create() {
#if defined(_WIN32)
    map_h = CreateFileMappingA(INVALID_HANDLE_VALUE, nullptr, PAGE_READWRITE, 0,
                               static_cast<DWORD>(sizeof(hx_mrt3_shm_t)), "Local\\hypnomix_mrt3_v1");
    if (!map_h) return false;
    bool created = (GetLastError() != ERROR_ALREADY_EXISTS);
    ptr = static_cast<hx_mrt3_shm_t *>(MapViewOfFile(map_h, FILE_MAP_ALL_ACCESS, 0, 0, sizeof(hx_mrt3_shm_t)));
    if (!ptr) return false;
    if (created || ptr->magic != HX_MRT3_MAGIC) hx_mrt3_shm_init_defaults(ptr);
    return true;
#else
    fd = shm_open(HX_MRT3_SHM_NAME, O_CREAT | O_RDWR, 0666);
    if (fd < 0) return false;
    if (ftruncate(fd, static_cast<off_t>(sizeof(hx_mrt3_shm_t))) != 0) return false;
    void *m = mmap(nullptr, sizeof(hx_mrt3_shm_t), PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    if (m == MAP_FAILED) return false;
    ptr = static_cast<hx_mrt3_shm_t *>(m);
    if (ptr->magic != HX_MRT3_MAGIC || ptr->version != HX_MRT3_VERSION) {
      hx_mrt3_shm_init_defaults(ptr);
    }
    return true;
#endif
  }

  ~ShmHandle() {
    if (ptr) {
      HX_STORE_REL(ptr->daemon_state, HX_MRT3_STATE_STOPPED);
#if defined(_WIN32)
      UnmapViewOfFile(ptr);
      if (map_h) CloseHandle(map_h);
#else
      munmap(ptr, sizeof(hx_mrt3_shm_t));
      if (fd >= 0) close(fd);
#endif
    }
  }
};

std::string find_file_with_prefix(const fs::path &dir, const std::vector<std::string> &preferred) {
  if (!fs::is_directory(dir)) return {};
  for (const auto &name : preferred) {
    fs::path p = dir / name;
    if (fs::is_regular_file(p)) return p.string();
  }
  return {};
}

void resolve_paths(DaemonConfig &cfg) {
  if (cfg.weights_dir.empty()) return;
  fs::path w(cfg.weights_dir);
  if (cfg.model_path.empty()) {
    cfg.model_path = find_file_with_prefix(w, {
        "magenta-realtime-3-base-Q4_K_M.gguf",
        "magenta-realtime-3-base-Q8_0.gguf",
        "magenta-realtime-3-base-F16.gguf",
        "magenta-realtime-3-base-F32.gguf",
    });
  }
  if (cfg.codec_path.empty()) {
    cfg.codec_path = find_file_with_prefix(w, {
        "spectrostream-mrt3-F32.gguf",
        "spectrostream-mrt3-F16.gguf",
    });
  }
  if (cfg.musiccoca_dir.empty() && fs::is_directory(w / "musiccoca")) {
    cfg.musiccoca_dir = (w / "musiccoca").string();
  }
}

std::string default_runtime_name() {
#if defined(_WIN32)
  return "mrt-runtime.dll";
#elif defined(__APPLE__)
  return "libmrt-runtime.dylib";
#else
  return "libmrt-runtime.so";
#endif
}

std::string json_escape(const std::string &s) {
  std::string out;
  out.reserve(s.size() + 8);
  for (char c : s) {
    if (c == '"' || c == '\\') { out.push_back('\\'); out.push_back(c); }
    else if (c == '\n') out += "\\n";
    else if (c == '\r') out += "\\r";
    else out.push_back(c);
  }
  return out;
}

bool extract_json_string(const std::string &body, const std::string &key, std::string &out) {
  std::string pat = "\"" + key + "\"";
  auto pos = body.find(pat);
  if (pos == std::string::npos) return false;
  pos = body.find(':', pos + pat.size());
  if (pos == std::string::npos) return false;
  pos = body.find('"', pos + 1);
  if (pos == std::string::npos) return false;
  std::string val;
  for (size_t i = pos + 1; i < body.size(); ++i) {
    if (body[i] == '\\' && i + 1 < body.size()) { val.push_back(body[++i]); continue; }
    if (body[i] == '"') { out = val; return true; }
    val.push_back(body[i]);
  }
  return false;
}

bool extract_json_number(const std::string &body, const std::string &key, double &out) {
  std::string pat = "\"" + key + "\"";
  auto pos = body.find(pat);
  if (pos == std::string::npos) return false;
  pos = body.find(':', pos + pat.size());
  if (pos == std::string::npos) return false;
  ++pos;
  while (pos < body.size() && (body[pos] == ' ' || body[pos] == '\t')) ++pos;
  char *endp = nullptr;
  double v = std::strtod(body.c_str() + pos, &endp);
  if (endp == body.c_str() + pos) return false;
  out = v;
  return true;
}

void run_http_server(int port, hx_mrt3_shm_t *shm, std::mutex &cfg_mu, DaemonConfig &cfg,
                     const std::string &rt_ver) {
#if defined(_WIN32)
  WSADATA wsa{};
  WSAStartup(MAKEWORD(2, 2), &wsa);
#endif
  sock_t srv = socket(AF_INET, SOCK_STREAM, 0);
  if (srv < 0) return;
  int opt = 1;
  setsockopt(srv, SOL_SOCKET, SO_REUSEADDR, reinterpret_cast<const char *>(&opt), sizeof(opt));

  sockaddr_in addr{};
  addr.sin_family = AF_INET;
  addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
  addr.sin_port = htons(static_cast<uint16_t>(port));
  if (bind(srv, reinterpret_cast<sockaddr *>(&addr), sizeof(addr)) != 0 || listen(srv, 8) != 0) {
    sock_close(srv);
    return;
  }

  while (!g_stop.load()) {
    fd_set rfds;
    FD_ZERO(&rfds);
    FD_SET(srv, &rfds);
    timeval tv{0, 200000};
    if (select(static_cast<int>(srv + 1), &rfds, nullptr, nullptr, &tv) <= 0) continue;

    sock_t cli = accept(srv, nullptr, nullptr);
    if (cli < 0) continue;

    char buf[4096];
    int n = static_cast<int>(recv(cli, buf, sizeof(buf) - 1, 0));
    if (n <= 0) { sock_close(cli); continue; }
    buf[n] = '\0';
    std::string req(buf, static_cast<size_t>(n));
    auto first_nl = req.find("\r\n");
    std::string req_line = first_nl == std::string::npos ? req : req.substr(0, first_nl);
    auto body_pos = req.find("\r\n\r\n");
    std::string body = body_pos == std::string::npos ? "" : req.substr(body_pos + 4);

    int status_code = 200;
    std::string resp_json;

    if (req_line.rfind("GET /status", 0) == 0 || req_line.rfind("GET /health", 0) == 0) {
      int st = HX_LOAD_ACQ(shm->daemon_state);
      const char *st_name = (st == HX_MRT3_STATE_RUNNING) ? "running"
                          : (st == HX_MRT3_STATE_LOADING) ? "loading"
                          : (st == HX_MRT3_STATE_PRIMING) ? "priming"
                          : (st == HX_MRT3_STATE_ERROR) ? "error" : "stopped";
      float busy = hx_u32_to_f32(HX_LOAD_RLX(shm->busy_ms_bits));
      float fms = hx_u32_to_f32(HX_LOAD_RLX(shm->frame_ms_bits));
      uint64_t fgen = HX_LOAD_RLX(shm->frames_generated);
      std::lock_guard<std::mutex> lk(cfg_mu);
      std::ostringstream os;
      os << "{\"ok\":true,\"backend\":\"ggml\",\"compute_backend\":\"" << json_escape(cfg.backend)
         << "\",\"runtime_version\":\"" << json_escape(rt_ver)
         << "\",\"state\":\"" << st_name << "\",\"pid\":" << get_pid_int()
         << ",\"prompt\":\"" << json_escape(cfg.prompt) << "\",\"role\":" << cfg.role
         << ",\"role_strength\":" << cfg.role_strength
         << ",\"audio_follow\":" << cfg.audio_follow
         << ",\"style_strength\":" << cfg.style_strength
         << ",\"temperature\":" << cfg.temperature
         << ",\"creativity\":" << cfg.temperature
         << ",\"busy_ms\":" << busy << ",\"frame_ms\":" << fms
         << ",\"frames_generated\":" << fgen << "}";
      resp_json = os.str();
    } else if (req_line.rfind("POST /config", 0) == 0) {
      std::lock_guard<std::mutex> lk(cfg_mu);
      std::string p;
      if (extract_json_string(body, "prompt", p)) {
        cfg.prompt = p.substr(0, HX_MRT3_PROMPT_MAX - 1);
        uint32_t seq = HX_LOAD_RLX(shm->prompt_seq);
        HX_STORE_REL(shm->prompt_seq, seq + 1u);
        std::snprintf(shm->prompt_text, HX_MRT3_PROMPT_MAX, "%s", cfg.prompt.c_str());
        HX_STORE_REL(shm->prompt_seq, seq + 2u);
      }
      double v = 0.0;
      if (extract_json_number(body, "role_strength", v)) {
        cfg.role_strength = static_cast<float>(v);
        HX_STORE_REL(shm->cfg_role_bits, hx_f32_to_u32(cfg.role_strength));
      }
      if (extract_json_number(body, "audio_follow", v)) {
        cfg.audio_follow = static_cast<float>(v);
        HX_STORE_REL(shm->cfg_audio_bits, hx_f32_to_u32(cfg.audio_follow));
      }
      if (extract_json_number(body, "style_strength", v)) {
        cfg.style_strength = static_cast<float>(v);
        HX_STORE_REL(shm->cfg_style_bits, hx_f32_to_u32(cfg.style_strength));
      }
      if (extract_json_number(body, "temperature", v) || extract_json_number(body, "creativity", v)) {
        cfg.temperature = static_cast<float>(v);
        HX_STORE_REL(shm->temperature_bits, hx_f32_to_u32(cfg.temperature));
      }
      resp_json = "{\"ok\":true}";
    } else if (req_line.rfind("POST /reset", 0) == 0) {
      HX_FETCH_ADD(shm->reset_seq, 1u);
      resp_json = "{\"ok\":true}";
    } else {
      status_code = 404;
      resp_json = "{\"ok\":false,\"error\":\"not found\"}";
    }

    std::ostringstream hdr;
    hdr << "HTTP/1.1 " << status_code << (status_code == 200 ? " OK" : " Not Found")
        << "\r\nContent-Type: application/json\r\nContent-Length: " << resp_json.size()
        << "\r\nConnection: close\r\n\r\n" << resp_json;
    std::string out = hdr.str();
    send(cli, out.data(), static_cast<int>(out.size()), 0);
    sock_close(cli);
  }
  sock_close(srv);
}

}  // namespace

int main(int argc, char **argv) {
  std::signal(SIGINT, on_signal);
  std::signal(SIGTERM, on_signal);

  DaemonConfig cfg;
  for (int i = 1; i < argc; ++i) {
    std::string a = argv[i];
    auto next = [&]() -> std::string { return (i + 1 < argc) ? std::string(argv[++i]) : std::string(); };
    if (a == "--port") cfg.port = std::atoi(next().c_str());
    else if (a == "--prompt") cfg.prompt = next();
    else if (a == "--role") cfg.role = std::atoi(next().c_str());
    else if (a == "--weights" || a == "--model-dir") cfg.weights_dir = next();
    else if (a == "--runtime") cfg.runtime_path = next();
    else if (a == "--model") cfg.model_path = next();
    else if (a == "--codec") cfg.codec_path = next();
    else if (a == "--musiccoca") cfg.musiccoca_dir = next();
    else if (a == "--backend") cfg.backend = next();
    else if (a == "--probe") cfg.probe_only = true;
  }

  if (cfg.runtime_path.empty()) {
    fs::path exe_dir = fs::path(argv[0]).parent_path();
    fs::path beside = exe_dir / default_runtime_name();
    if (fs::is_regular_file(beside)) {
      cfg.runtime_path = beside.string();
    } else {
      const char *hx_home = std::getenv("HYPNOMIX_HOME");
      const char *home = std::getenv("HOME");
      fs::path fallback = hx_home && *hx_home
          ? (fs::path(hx_home) / "bin" / default_runtime_name())
          : (home && *home ? (fs::path(home) / ".hypnomix" / "bin" / default_runtime_name()) : fs::path());
      cfg.runtime_path = (!fallback.empty() && fs::is_regular_file(fallback))
          ? fallback.string()
          : default_runtime_name();
    }
  }

  RuntimeFns rt;
  std::string err;
  if (!rt.load(cfg.runtime_path, err)) {
    std::fprintf(stderr, "[hypnomix-mrt3d-ggml] %s\n", err.c_str());
    return 2;
  }

  std::string rt_ver = (rt.api->runtime_version && rt.api->runtime_version()) ? rt.api->runtime_version() : "unknown";
  if (cfg.probe_only) {
    std::printf("{\"ok\":true,\"backend\":\"ggml\",\"runtime_version\":\"%s\",\"abi\":%u,\"controls_v02\":%s}\n",
                json_escape(rt_ver).c_str(), rt.api->abi_version, rt.has_controls_v02 ? "true" : "false");
    return 0;
  }

  resolve_paths(cfg);
  if (cfg.model_path.empty() || cfg.codec_path.empty()) {
    std::fprintf(stderr, "[hypnomix-mrt3d-ggml] missing GGUF model or codec in '%s'\n", cfg.weights_dir.c_str());
    return 3;
  }

  ShmHandle shm;
  if (!shm.open_or_create()) {
    std::fprintf(stderr, "[hypnomix-mrt3d-ggml] failed to open shared memory %s\n", HX_MRT3_SHM_NAME);
    return 4;
  }
  HX_STORE_REL(shm.ptr->daemon_pid, get_pid_int());
  HX_STORE_REL(shm.ptr->daemon_state, HX_MRT3_STATE_LOADING);

  std::mutex cfg_mu;
  std::thread http_thr(run_http_server, cfg.port, shm.ptr, std::ref(cfg_mu), std::ref(cfg), std::cref(rt_ver));

  mrt_error_v1 merr{};
  merr.size = sizeof(merr);
  rt.api->error_init(&merr);

  mrt_context_config_v1 ccfg{};
  ccfg.size = sizeof(ccfg);
  rt.api->context_config_init(&ccfg);
  ccfg.model_path = cfg.model_path.c_str();
  ccfg.codec_path = cfg.codec_path.c_str();
  ccfg.musiccoca_directory = cfg.musiccoca_dir.empty() ? nullptr : cfg.musiccoca_dir.c_str();
  ccfg.backend = cfg.backend.c_str();

  mrt_context *ctx = nullptr;
  if (rt.api->context_create(&ccfg, &ctx, &merr) != MRT_OK) {
    std::fprintf(stderr, "[hypnomix-mrt3d-ggml] context_create failed: %s\n", merr.message);
    HX_STORE_REL(shm.ptr->daemon_state, HX_MRT3_STATE_ERROR);
    g_stop.store(true);
    http_thr.join();
    return 5;
  }

  mrt_stream_config_v1 scfg{};
  scfg.size = sizeof(scfg);
  rt.stream->config_init(&scfg);
  scfg.role = cfg.role;
  scfg.seed = cfg.seed;
  scfg.temperature = cfg.temperature;
  scfg.top_k = cfg.top_k;
  scfg.style_guidance = cfg.style_strength;
  scfg.audio_guidance = cfg.audio_follow;
  scfg.role_guidance = cfg.role_strength;

  mrt_stream *stream = nullptr;
  if (rt.stream->create(ctx, &scfg, &stream, &merr) != MRT_OK) {
    std::fprintf(stderr, "[hypnomix-mrt3d-ggml] stream create failed: %s\n", merr.message);
    HX_STORE_REL(shm.ptr->daemon_state, HX_MRT3_STATE_ERROR);
    rt.api->context_destroy(ctx);
    g_stop.store(true);
    http_thr.join();
    return 6;
  }

  HX_STORE_REL(shm.ptr->daemon_state, HX_MRT3_STATE_RUNNING);

  std::vector<float> in_L(kBlockFrames, 0.0f), in_R(kBlockFrames, 0.0f);
  std::vector<float> out_L(kBlockFrames, 0.0f), out_R(kBlockFrames, 0.0f);
  std::vector<float> interleaved_in(kBlockFrames * 2u, 0.0f);
  std::vector<float> interleaved_out(kBlockFrames * 2u, 0.0f);

  uint32_t last_prompt_seq = HX_LOAD_ACQ(shm.ptr->prompt_seq);
  float last_temp = cfg.temperature, last_role_g = cfg.role_strength;
  float last_audio_g = cfg.audio_follow, last_style_g = cfg.style_strength;

  while (!g_stop.load()) {
    HX_FETCH_ADD(shm.ptr->daemon_heartbeat, 1u);
    if (HX_LOAD_RLX(shm.ptr->paused)) {
      std::this_thread::sleep_for(std::chrono::milliseconds(10));
      continue;
    }

    // Apply live control updates (MRT runtime >= 0.2.0)
    if (rt.has_controls_v02) {
      float cur_temp = hx_u32_to_f32(HX_LOAD_RLX(shm.ptr->temperature_bits));
      float cur_role_g = hx_u32_to_f32(HX_LOAD_RLX(shm.ptr->cfg_role_bits));
      float cur_audio_g = hx_u32_to_f32(HX_LOAD_RLX(shm.ptr->cfg_audio_bits));
      float cur_style_g = hx_u32_to_f32(HX_LOAD_RLX(shm.ptr->cfg_style_bits));
      if (cur_temp != last_temp || cur_role_g != last_role_g || cur_audio_g != last_audio_g || cur_style_g != last_style_g) {
        mrt_stream_controls_v1 ctrl{};
        ctrl.size = sizeof(ctrl);
        rt.stream->controls_init(&ctrl);
        ctrl.temperature = cur_temp;
        ctrl.top_k = cfg.top_k;
        ctrl.role_guidance = cur_role_g;
        ctrl.audio_guidance = cur_audio_g;
        ctrl.style_guidance = cur_style_g;
        rt.stream->set_controls(stream, &ctrl, &merr);
        last_temp = cur_temp; last_role_g = cur_role_g;
        last_audio_g = cur_audio_g; last_style_g = cur_style_g;
      }
    }

    // Re-encode style prompt when updated
    uint32_t pseq = HX_LOAD_ACQ(shm.ptr->prompt_seq);
    if (pseq != last_prompt_seq && (pseq & 1u) == 0u && !cfg.musiccoca_dir.empty()) {
      mrt_prompt_v1 pr{};
      pr.size = sizeof(pr);
      rt.api->prompt_init(&pr);
      pr.text = shm.ptr->prompt_text;
      pr.weight = 1.0f;
      int32_t tokens[MRT_STYLE_LEVELS_V1]{};
      if (rt.stream->encode_style(ctx, &pr, 1u, sizeof(pr), cfg.seed, tokens, MRT_STYLE_LEVELS_V1, &merr) == MRT_OK) {
        rt.stream->set_style(stream, tokens, MRT_STYLE_LEVELS_V1, &merr);
      }
      last_prompt_seq = pseq;
    }

    // Wait until a full 40 ms block is available from the plugin (or feed silence if idle)
    uint32_t got = hx_mrt3_ring_read(shm.ptr->in_L, shm.ptr->in_R,
                                     &shm.ptr->in_write, &shm.ptr->in_read,
                                     in_L.data(), in_R.data(), kBlockFrames);
    if (got < kBlockFrames) {
      std::this_thread::sleep_for(std::chrono::milliseconds(4));
      continue;
    }

    auto t0 = std::chrono::steady_clock::now();
    if (rt.stream->reply(stream, interleaved_out.data(), kBlockFrames, &merr) != MRT_OK) {
      HX_STORE_REL(shm.ptr->daemon_state, HX_MRT3_STATE_ERROR);
      break;
    }
    for (uint32_t i = 0; i < kBlockFrames; ++i) {
      out_L[i] = interleaved_out[2u * i];
      out_R[i] = interleaved_out[2u * i + 1u];
      interleaved_in[2u * i] = in_L[i];
      interleaved_in[2u * i + 1u] = in_R[i];
    }
    hx_mrt3_ring_write(shm.ptr->out_L, shm.ptr->out_R,
                       &shm.ptr->out_write, &shm.ptr->out_read,
                       out_L.data(), out_R.data(), kBlockFrames);

    mrt_stream_timing_v1 timing{};
    timing.size = sizeof(timing);
    if (rt.stream->advance(stream, interleaved_in.data(), kBlockFrames, &timing, &merr) != MRT_OK) {
      HX_STORE_REL(shm.ptr->daemon_state, HX_MRT3_STATE_ERROR);
      break;
    }
    auto t1 = std::chrono::steady_clock::now();
    float wall_ms = std::chrono::duration<float, std::milli>(t1 - t0).count();
    float busy_ms = static_cast<float>(timing.encode_us + timing.generate_us + timing.decode_us) / 1000.0f;
    HX_STORE_RLX(shm.ptr->frame_ms_bits, hx_f32_to_u32(wall_ms));
    HX_STORE_RLX(shm.ptr->busy_ms_bits, hx_f32_to_u32(busy_ms));
    HX_FETCH_ADD(shm.ptr->frames_generated, 1u);
  }

  rt.stream->destroy(stream);
  rt.api->context_destroy(ctx);
  g_stop.store(true);
  http_thr.join();
  return 0;
}
