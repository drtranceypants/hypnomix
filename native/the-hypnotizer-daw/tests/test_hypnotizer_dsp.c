#include <stdio.h>
#include <stdlib.h>
#include "hx_hypnotizer_core.h"

#define SR 48000
#define MAXN (SR * 5)
static hx_hypnotizer S;
static float inL[MAXN], inR[MAXN], oL[MAXN], oR[MAXN];
static int fails = 0, checks = 0;
#define CHECK(c, ...) do { checks++; if (!(c)) { fails++; printf("  FAIL: "); printf(__VA_ARGS__); printf("\n"); } } while (0)

static unsigned rng = 12345;
static float noise(void) { rng = rng * 1664525u + 1013904223u; return ((rng >> 8) & 0xFFFF) / 32768.f - 1.f; }
static void sine(float *b, int n, float f, float a) { int i; for (i = 0; i < n; i++) b[i] += a * sinf(2.f * HX_PI * f * (float)i / SR); }
static void clear_in(int n) { memset(inL, 0, sizeof(float) * n); memset(inR, 0, sizeof(float) * n); }
static void fresh(void) { hx_hypnotizer_init(&S, SR); clear_in(MAXN); }
static void P(int id, float v) { S.p[id] = v; }
/* run n frames in 256-frame blocks with an advancing host transport starting at beat 0 */
static void run(int n, float bpm) {
  int pos = 0; double beat = 0;
  while (pos < n) {
    int k = n - pos > 256 ? 256 : n - pos;
    hx_hypnotizer_process(&S, inL + pos, inR + pos, oL + pos, oR + pos, k, bpm, beat, 1);
    beat += (double)k * bpm / 60.0 / SR; pos += k;
  }
}
static float rms(const float *b, int a, int n) { double s = 0; int i; for (i = a; i < a + n; i++) s += (double)b[i] * b[i]; return (float)sqrt(s / n); }
static float gz(const float *b, int a, int n, float f) { /* goertzel amplitude */
  double w = 2 * 3.14159265358979 * f / SR, c = 2 * cos(w), s0, s1 = 0, s2 = 0; int i;
  for (i = a; i < a + n; i++) { s0 = b[i] + c * s1 - s2; s2 = s1; s1 = s0; }
  return (float)(sqrt(s1 * s1 + s2 * s2 - c * s1 * s2) * 2.0 / n);
}
static float snap[HX_NUM_PARAMS];
static float tone_gain(float f) {
  float g; clear_in(SR); sine(inL, SR, f, 0.3f); memcpy(inR, inL, sizeof(float) * SR);
  hx_hypnotizer_init(&S, SR); memcpy(S.p, snap, sizeof snap);
  run(SR, 120); g = rms(oL, SR / 2, SR / 2) / rms(inL, SR / 2, SR / 2); return g;
}
static void save(void) { memcpy(snap, S.p, sizeof snap); }
/* count falling envelope edges (10ms rms windows) */
static int edges(const float *b, int n) {
  int w = SR / 100, nw = n / w, i, cnt = 0, hi = 1; float mx = 0, e[1024];
  for (i = 0; i < nw && i < 1024; i++) { e[i] = rms(b, i * w, w); if (e[i] > mx) mx = e[i]; }
  for (i = 0; i < nw; i++) { if (hi && e[i] < 0.3f * mx) { hi = 0; cnt++; } else if (!hi && e[i] > 0.7f * mx) hi = 1; }
  return cnt;
}
static int finite_all(const float *b, int n) { int i; for (i = 0; i < n; i++) if (!isfinite(b[i]) || fabsf(b[i]) > 1.0001f) return 0; return 1; }
static float rms_beat(float beat, float len_beats, float bpm) { int a = (int)(beat * 60.f / bpm * SR), n = (int)(len_beats * 60.f / bpm * SR); return rms(oL, a, n); }

static void t_bypass(void) {
  int i, ok = 1; printf("bypass\n"); fresh();
  for (i = 0; i < SR; i++) { inL[i] = 0.5f * noise(); inR[i] = 0.5f * noise(); }
  run(SR, 120);
  for (i = 0; i < SR; i++) if (oL[i] != inL[i] || oR[i] != inR[i]) ok = 0;
  CHECK(ok, "default settings must be bit-exact passthrough");
}
static void t_drive(void) {
  float h0, h1; printf("drive\n"); fresh(); sine(inL, SR, 80, 0.3f); memcpy(inR, inL, sizeof(float) * SR);
  P(HX_P_DRIVE, 0.0f); P(HX_P_DRIVE_MIX, 1); P(HX_P_DRIVE_TONE, 1); run(SR, 120);
  h0 = gz(oL, SR / 2, SR / 4, 240) / gz(oL, SR / 2, SR / 4, 80);
  fresh(); sine(inL, SR, 80, 0.3f); memcpy(inR, inL, sizeof(float) * SR);
  P(HX_P_DRIVE, 1.0f); P(HX_P_DRIVE_MIX, 1); P(HX_P_DRIVE_TONE, 1); run(SR, 120);
  h1 = gz(oL, SR / 2, SR / 4, 240) / gz(oL, SR / 2, SR / 4, 80);
  printf("  3rd/1st: drive0=%.4f drive1=%.4f\n", h0, h1);
  CHECK(h1 > 0.05f && h1 > 10.f * h0, "drive must add low-end harmonics");
}
static void t_filter(void) {
  float g; printf("filter\n"); fresh();
  P(HX_P_FILTER, -0.8f); save(); g = tone_gain(8000); CHECK(g < 0.1f, "LP should kill 8k (%.3f)", g);
  g = tone_gain(100); CHECK(g > 0.5f, "LP should pass 100 (%.3f)", g);
  fresh(); P(HX_P_FILTER, 0.8f); save(); g = tone_gain(100); CHECK(g < 0.1f, "HP should kill 100 (%.3f)", g);
  g = tone_gain(10000); CHECK(g > 0.7f, "HP should pass 10k (%.3f)", g);
  fresh(); P(HX_P_FILTER_MODE, 1); save(); g = tone_gain(800); CHECK(g > 0.7f, "BP passes centre (%.3f)", g);
  g = tone_gain(8000); CHECK(g < 0.3f, "BP rejects 8k (%.3f)", g); g = tone_gain(100); CHECK(g < 0.4f, "BP rejects 100 (%.3f)", g);
  fresh(); P(HX_P_FILTER_MODE, 2); save(); g = tone_gain(800); CHECK(g < 0.15f, "Notch kills centre (%.3f)", g);
  g = tone_gain(100); CHECK(g > 0.7f, "Notch passes 100 (%.3f)", g);
}
static void t_stutter(void) {
  int e, e2; float open, closed; printf("stutter\n");
  fresh(); sine(inL, SR * 2, 440, 0.5f); memcpy(inR, inL, sizeof(float) * SR * 2);
  P(HX_P_STUT_MIX, 1); P(HX_P_K4_AMOUNT, 1); run(SR * 2, 120); e = edges(oL, SR * 2);
  printf("  default sweep edges in 2s: %d (16 Hz expected ~32)\n", e); CHECK(e >= 25 && e <= 36, "free sweep rate");
  fresh(); sine(inL, SR * 2, 440, 0.5f); memcpy(inR, inL, sizeof(float) * SR * 2);
  P(HX_P_STUT_MIX, 1); P(HX_P_K4_AMOUNT, 1); P(HX_P_STUT_SYNC, 1); P(HX_P_STUT_DIV, 1); run(SR * 2, 120);
  e = edges(oL, SR * 2); open = rms_beat(0.1f, 0.3f, 120); closed = rms_beat(0.6f, 0.3f, 120);
  printf("  sync 1/4 edges in 2s: %d, open=%.3f closed=%.3f\n", e, open, closed);
  CHECK(e >= 3 && e <= 5, "1/4 at 120bpm => ~4 cycles in 2s"); CHECK(closed < 0.1f * open, "gate closes in second half");
  fresh(); sine(inL, SR * 2, 440, 0.5f); memcpy(inR, inL, sizeof(float) * SR * 2);
  P(HX_P_STUT_MIX, 1); P(HX_P_K4_AMOUNT, 1); P(HX_P_STUT_SYNC, 1); P(HX_P_STUT_DIV, 1); P(HX_P_STUT_TRIP, 1); run(SR * 2, 120);
  e2 = edges(oL, SR * 2); printf("  1/4T edges in 2s: %d\n", e2); CHECK(e2 >= 5 && e2 <= 7, "1/4T => ~6 cycles in 2s");
}
static void t_dubstep(void) {
  int e; float a, b, c2, d; printf("dubstep\n");
  fresh(); sine(inL, SR * 2, 1000, 0.5f); memcpy(inR, inL, sizeof(float) * SR * 2);
  P(HX_P_K4_MODE, 1); P(HX_P_DUB_MIX, 1); P(HX_P_K4_AMOUNT, 1); P(HX_P_DUB_DIV, 2); P(HX_P_DUB_GRIT, 0); P(HX_P_DUB_RES, 0.3f);
  run(SR * 2, 120); e = edges(oL, SR * 2); printf("  wobble 1/4 edges in 2s: %d\n", e); CHECK(e >= 3 && e <= 5, "1/4 wobble => ~4 cycles");
  fresh(); sine(inL, SR * 4, 300, 0.4f); memcpy(inR, inL, sizeof(float) * SR * 4);
  P(HX_P_K4_MODE, 1); P(HX_P_DUB_MIX, 1); P(HX_P_K4_AMOUNT, 0); P(HX_P_DUB_GRIT, 0); P(HX_P_DUB_AUTO_PUMP, 1); P(HX_P_DUB_AUTO_RETURN, 0);
  run(SR * 4, 120); a = rms_beat(0.0f, 0.1f, 120); b = rms_beat(1.0f, 0.1f, 120); c2 = rms_beat(2.0f, 0.1f, 120); d = rms_beat(3.0f, 0.1f, 120);
  printf("  beats 1,2,3,4 rms: %.3f %.3f %.3f %.3f\n", a, b, c2, d);
  CHECK(a < 0.4f * b && c2 < 0.4f * d, "Auto pump ducks on beats 1 & 3");
  fresh(); sine(inL, SR * 4, 300, 0.4f); memcpy(inR, inL, sizeof(float) * SR * 4);
  P(HX_P_K4_MODE, 1); P(HX_P_DUB_MIX, 1); P(HX_P_K4_AMOUNT, 0); P(HX_P_DUB_GRIT, 0); P(HX_P_DUB_AUTO_PUMP, 1); P(HX_P_DUB_AUTO_RETURN, 1);
  run(SR * 4, 120); a = rms_beat(0.0f, 0.1f, 120); c2 = rms_beat(2.0f, 0.1f, 120); b = rms_beat(1.0f, 0.1f, 120);
  printf("  return=Beat1: beat1 %.3f beat2 %.3f beat3 %.3f\n", a, b, c2);
  CHECK(a < 0.4f * c2, "beat-1-only: beat 1 ducked, beat 3 not");
}
static float dub_target_gain(int tg, float f) { /* gain of 'wet=1, full duck' dub path leaving only the bypass: use auto rest to mute the dub chain */
  fresh(); sine(inL, SR * 2, f, 0.3f); memcpy(inR, inL, sizeof(float) * SR * 2);
  P(HX_P_K4_MODE, 1); P(HX_P_DUB_MIX, 1); P(HX_P_DUB_TARGET, (float)tg); P(HX_P_DUB_AUTO_PUMP, 1); P(HX_P_DUB_AUTO_RETURN, 1);
  P(HX_P_DUB_AUTO_REST, 1); /* last half-beat of bar: dub chain muted, only the bypassed 'rest' remains */
  P(HX_P_DUB_GRIT, 0); P(HX_P_DUB_SUB, 0);
  run(SR * 2, 120); /* bar = 2 s at 120 bpm; rest window = last 0.25 s */
  return rms(oL, (int)(1.8f * SR), (int)(0.15f * SR)) / rms(inL, 0, 4800);
}
static void t_dub_target(void) {
  float g; printf("dub target\n");
  g = dub_target_gain(0, 100); CHECK(g < 0.05f, "Full Mix: nothing bypasses (%.3f)", g);
  g = dub_target_gain(1, 100); CHECK(g < 0.15f, "Bass+Drums: 100Hz is inside target (%.3f)", g);
  g = dub_target_gain(1, 5000); CHECK(g > 0.85f && g < 1.15f, "Bass+Drums: 5k passes around (%.3f)", g);
  g = dub_target_gain(2, 100); CHECK(g < 0.15f, "Bass Only: 100Hz targeted (%.3f)", g);
  g = dub_target_gain(2, 800); CHECK(g > 0.85f && g < 1.15f, "Bass Only: 800Hz passes around (%.3f)", g);
  g = dub_target_gain(3, 2500); CHECK(g > 0.8f && g < 1.2f, "No Vocals: 2.5k vocal band preserved (%.3f)", g);
  g = dub_target_gain(3, 100); CHECK(g < 0.15f, "No Vocals: 100Hz still wobbled (%.3f)", g);
  g = dub_target_gain(3, 10000); CHECK(g < 0.3f, "No Vocals: 10k wobbled (%.3f)", g);
}
static void t_pump(void) {
  float a, b; printf("pump\n"); fresh(); sine(inL, SR * 2, 200, 0.5f); memcpy(inR, inL, sizeof(float) * SR * 2);
  P(HX_P_K4_MODE, 2); P(HX_P_PUMP_MIX, 1); P(HX_P_K4_AMOUNT, 1); P(HX_P_PUMP_DIV, 1); run(SR * 2, 120);
  a = rms_beat(1.0f, 0.1f, 120); b = rms_beat(1.85f, 0.1f, 120); printf("  duck %.3f recover %.3f\n", a, b);
  CHECK(a < 0.2f * b, "saw sidechain ducks on the beat and recovers");
}
static void t_echo(void) {
  float l1, r1, l2, r2; printf("echo\n"); fresh(); inL[0] = inR[0] = 0.8f;
  P(HX_P_ECHO_MIX, 1); P(HX_P_ECHO_FREE_MS, 100); P(HX_P_ECHO_FB, 0.6f); run(SR, 120);
  l1 = rms(oL, 4800 - 50, 100); r1 = rms(oR, 4800 - 50, 100); l2 = rms(oL, 9600 - 50, 100); r2 = rms(oR, 9600 - 50, 100);
  printf("  t=D L=%.4f R=%.4f ; t=2D L=%.4f R=%.4f\n", l1, r1, l2, r2);
  CHECK(l1 > 0.01f && r1 < 0.2f * l1, "first repeat left"); CHECK(r2 > 0.01f && l2 < 0.6f * r2 + 1e-4f, "second repeat pings to right");
  fresh(); inL[0] = inR[0] = 0.8f; P(HX_P_ECHO_MIX, 1); P(HX_P_ECHO_DIV, 2); run(SR, 120); /* 1/8 @120 = 250ms */
  CHECK(rms(oL, 12000 - 50, 100) > 0.01f, "BPM-synced 1/8 lands at 250ms");
}
static void t_wash(void) {
  float tail; printf("wash\n"); fresh(); inL[0] = inR[0] = 0.8f; P(HX_P_WASH_MIX, 1); P(HX_P_WASH_DECAY, 0.5f);
  run(SR * 2, 120); tail = rms(oL, SR / 2, SR / 2); printf("  tail rms %.5f\n", tail);
  CHECK(tail > 1e-4f, "reverb tail present"); CHECK(rms(oR, SR / 2, SR / 2) > 1e-4f, "right tail present");
  CHECK(rms(oL, SR * 3 / 2, SR / 4) < tail, "tail decays");
}
static void t_pitch(void) {
  float a, b; printf("pitch\n");
  fresh(); sine(inL, SR * 2, 480, 0.5f); memcpy(inR, inL, sizeof(float) * SR * 2); P(HX_P_PITCH, 7); run(SR * 2, 120);
  a = gz(oL, SR, SR / 2, 480.f * powf(2, 7 / 12.f)); b = gz(oL, SR, SR / 2, 480);
  printf("  +5th: @719=%.3f @480=%.3f\n", a, b); CHECK(a > 0.25f && a > 4.f * b, "+7st (circle of 5ths)");
  fresh(); sine(inL, SR * 2, 480, 0.5f); memcpy(inR, inL, sizeof(float) * SR * 2); P(HX_P_PITCH, 5); run(SR * 2, 120);
  a = gz(oL, SR, SR / 2, 480.f * powf(2, 5 / 12.f)); b = gz(oL, SR, SR / 2, 480);
  printf("  +4th: @640=%.3f @480=%.3f\n", a, b); CHECK(a > 0.25f && a > 4.f * b, "+5st (circle of 4ths)");
  fresh(); sine(inL, SR * 2, 480, 0.5f); memcpy(inR, inL, sizeof(float) * SR * 2); P(HX_P_PITCH, 0); run(SR * 2, 120);
  { int i, ok = 1; for (i = 0; i < SR * 2; i++) if (oL[i] != inL[i]) ok = 0; CHECK(ok, "pitch 0 exact zero-latency passthrough"); }
}
static void t_auto(void) {
  int i, diff = 0; float pitches[2] = {0.f, 7.f}; int k; printf("auto\n");
  for (k = 0; k < 2; k++) {
    fresh(); for (i = 0; i < SR * 4; i++) inL[i] = inR[i] = 0.3f * sinf(2.f * HX_PI * 440.f * i / SR);
    P(HX_P_PITCH, pitches[k]); P(HX_P_AUTO_ON, 1); run(SR * 4, 120);
    CHECK(S.applied_pitch == pitches[k] && S.p[HX_P_PITCH] == pitches[k], "Auto never touches pitch (%.2f)", pitches[k]);
    if (k == 0) { for (i = 0; i < SR * 4; i++) if (fabsf(oL[i] - inL[i]) > 1e-3f) { diff = 1; break; } CHECK(diff, "Auto actually moves other effects"); }
  }
}
static void t_nan(void) {
  int i, k, ok = 1; printf("nan/inf 100k\n"); fresh();
  for (i = 0; i < 100000; i++) { inL[i] = 2.f * noise(); inR[i] = 2.f * noise(); }
  for (i = 0; i < HX_NUM_PARAMS; i++) S.p[i] = hx_param_table[i].max;
  S.p[HX_P_PITCH] = -12; run(100000, 200); ok = finite_all(oL, 100000) && finite_all(oR, 100000); CHECK(ok, "max params finite & bounded");
  for (k = 0; k < 6; k++) { /* random param sweeps incl. Auto, 100k samples each block-run */
    for (i = 0; i < HX_NUM_PARAMS; i++) { const hx_param_info *pi = &hx_param_table[i]; float v = pi->min + (pi->max - pi->min) * (noise() * 0.5f + 0.5f); S.p[i] = pi->stepped ? floorf(v + 0.5f) : v; }
    S.p[HX_P_AUTO_ON] = 1; run(100000, 60.f + 40.f * k);
    ok = ok && finite_all(oL, 100000) && finite_all(oR, 100000);
  }
  CHECK(ok, "random params finite & bounded");
}

static void t_dub_fx_styles(void) {
  int st, i;
  printf("dubstep audio-track fx styles (Vowel/Comb/Tearout/Notch/Colour + Disperser/OTT/Metal/Crush)\n");
  for (st = 0; st < 6; st++) {
    fresh();
    for (i = 0; i < SR; i++) {
      /* Rich saw-like audio track signal (55 Hz bass + mid harmonics) */
      float ph = (float)i * 55.f / (float)SR;
      float saw = 2.f * (ph - floorf(ph)) - 1.f;
      inL[i] = inR[i] = 0.35f * saw + 0.15f * sinf(2.f * HX_PI * 440.f * i / SR);
    }
    P(HX_P_K4_MODE, 1); P(HX_P_K4_AMOUNT, 0.85f); P(HX_P_DUB_MIX, 0.9f);
    P(HX_P_DUB_STYLE, (float)st); P(HX_P_DUB_SHAPE, (float)st);
    P(HX_P_DUB_FEEL, (float)(st & 3));
    P(HX_P_DUB_GRIT, 0.55f); P(HX_P_DUB_RES, 0.65f);
    P(HX_P_DUB_DISP, 0.55f); P(HX_P_DUB_OTT, 0.65f);
    P(HX_P_DUB_METAL, 0.45f); P(HX_P_DUB_CRUSH, 0.35f);
    run(SR, 140);
    CHECK(finite_all(oL, SR) && finite_all(oR, SR), "dub style %d finite", st);
    CHECK(rms(oL, SR / 4, SR / 2) > 0.05f, "dub style %d produces strong audio (rms=%.3f)", st, rms(oL, SR / 4, SR / 2));
  }
  /* Block-size invariance (512 vs 1 sample) with full DJ Dubstep FX chain active */
  {
    static float aL[4096], aR[4096], bL[4096], bR[4096], src[4096];
    static hx_hypnotizer sa, sb;
    for (i = 0; i < 4096; i++) src[i] = 0.4f * sinf(2.f * HX_PI * 110.f * i / SR) + 0.25f * sinf(2.f * HX_PI * 660.f * i / SR);
    hx_hypnotizer_init(&sa, SR); hx_hypnotizer_init(&sb, SR);
    for (int k = 0; k < 2; k++) {
      hx_hypnotizer *t = k ? &sb : &sa;
      t->p[HX_P_K4_MODE] = 1; t->p[HX_P_K4_AMOUNT] = 0.85f; t->p[HX_P_DUB_MIX] = 0.95f;
      t->p[HX_P_DUB_STYLE] = 1; t->p[HX_P_DUB_SHAPE] = 2; t->p[HX_P_DUB_DISP] = 0.65f;
      t->p[HX_P_DUB_OTT] = 0.7f; t->p[HX_P_DUB_METAL] = 0.55f; t->p[HX_P_DUB_CRUSH] = 0.4f;
    }
    for (i = 0; i < 4096; i += 512) hx_hypnotizer_process(&sa, src + i, src + i, aL + i, aR + i, 512, 140.f, (double)i * 140.0 / 60.0 / SR, 1);
    for (i = 0; i < 4096; i++) hx_hypnotizer_process(&sb, src + i, src + i, bL + i, bR + i, 1, 140.f, (double)i * 140.0 / 60.0 / SR, 1);
    double pk = 0.0;
    for (i = 0; i < 4096; i++) {
      double e = fabs((double)aL[i] - (double)bL[i]);
      double er = fabs((double)aR[i] - (double)bR[i]);
      if (e > pk) pk = e;
      if (er > pk) pk = er;
    }
    CHECK(pk < 1e-6, "dj dubstep audio fx block-size invariance (pk=%.2e)", pk);
  }
}

int main(void) {
  t_bypass(); t_drive(); t_filter(); t_stutter(); t_dubstep(); t_dub_target(); t_dub_fx_styles(); t_pump(); t_echo(); t_wash(); t_pitch(); t_auto(); t_nan();
  printf("%d checks, %d failed\n", checks, fails); return fails ? 1 : 0;
}
