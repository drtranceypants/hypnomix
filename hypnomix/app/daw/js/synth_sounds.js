/* A fitting sound for the built-in HypnoMix Synth when the app puts it on a new part: it has no presets of its own, and its
   start sound is one bright saw for everything, so a pad came out as a buzz and a sub bass had no weight.

     await HX.synthSound(E, trackId, pluginIndex, 'pad', 96);      // E: HX.mcp or a job (js/engine_job.js)

   The numbers are the plug-in's own units (libs/plugins/hx-synth.lv2/hx-synth.ttl.in in the engine), named by its controls. */
(function () {
  'use strict';
  const HX = window.HX = window.HX || {};
  /* the controls in the order the plug-in has them: a control's number is its place here */
  const CONTROLS = ['osc1_wave', 'osc1_pw', 'osc2_wave', 'osc2_pw', 'osc2_semi', 'osc2_detune', 'osc_mix', 'sub_level', 'noise_level',
    'fm_ratio', 'flt_type', 'flt_cutoff', 'flt_res', 'flt_drive', 'flt_env_amt', 'flt_keytrack', 'amp_a', 'amp_d', 'amp_s', 'amp_r',
    'mod_a', 'mod_d', 'mod_s', 'mod_r', 'lfo1_rate', 'lfo1_to_pitch', 'lfo1_to_cutoff', 'lfo2_rate', 'lfo2_to_shape', 'lfo2_to_pan',
    'glide', 'voices', 'chorus_mix', 'chorus_rate', 'delay_mix', 'delay_time', 'delay_fb', 'mpe_bend_range', 'mpe_slide_cutoff',
    'mpe_slide_shape', 'mpe_press_cutoff', 'mpe_press_vol', 'vel_sens', 'out_gain'];
  const SINE = 0, TRIANGLE = 1, SAW = 2;
  const SOUNDS = {
    /* soft chords that come in slowly and stay under the song */
    pad: { osc1_wave: SAW, osc2_wave: TRIANGLE, osc2_detune: 9, osc_mix: 60, sub_level: 10, flt_type: 1, flt_cutoff: 1100, flt_res: 0.08,
      flt_env_amt: 0.6, amp_a: 0.3, amp_d: 0.8, amp_s: 0.85, amp_r: 0.9, mod_a: 0.5, mod_d: 1.2, mod_s: 0.5, mod_r: 0.9, chorus_mix: 30, vel_sens: 60 },
    /* one note at a time, round and steady */
    sub: { osc1_wave: SINE, osc2_wave: TRIANGLE, osc2_detune: 0, osc_mix: 25, flt_type: 2, flt_cutoff: 500, flt_res: 0, flt_env_amt: 0,
      flt_keytrack: 60, amp_a: 0.008, amp_d: 0.2, amp_s: 1, amp_r: 0.08, voices: 1, glide: 0.02, vel_sens: 40 },
    /* a low saw whose filter opens and closes twice a beat */
    wobble: { osc1_wave: SAW, osc2_wave: SAW, osc2_detune: 8, sub_level: 45, flt_type: 2, flt_cutoff: 420, flt_res: 0.22, flt_env_amt: 0.5,
      amp_a: 0.006, amp_d: 0.3, amp_s: 0.9, amp_r: 0.1, voices: 1, glide: 0.03, lfo1_to_cutoff: 1.3, vel_sens: 60 },
    /* struck chords that die away, for parts played on keys or a guitar */
    comp: { osc1_wave: TRIANGLE, osc2_wave: SAW, osc2_detune: 4, osc_mix: 30, flt_type: 1, flt_cutoff: 1500, flt_res: 0.05, flt_env_amt: 1,
      amp_a: 0.004, amp_d: 1.4, amp_s: 0.45, amp_r: 0.3, mod_a: 0.002, mod_d: 0.7, mod_s: 0.3, mod_r: 0.3, chorus_mix: 12, vel_sens: 70 },
    /* a plain melody sound */
    lead: { osc1_wave: SAW, osc2_wave: TRIANGLE, osc2_detune: 5, flt_type: 1, flt_cutoff: 2200, flt_res: 0.1, flt_env_amt: 1,
      amp_a: 0.01, amp_d: 0.3, amp_s: 0.7, amp_r: 0.25, chorus_mix: 12 },
  };
  const wordFor = (role) => {
    const r = String(role || '').toLowerCase();
    if (/wobble|mid.?bass|growl|reese/.test(r)) return 'wobble';
    if (/sub|bass/.test(r)) return 'sub';
    if (/comping/.test(r)) return 'comp';
    if (/pad|chord|string|key|atmos|riser|fx/.test(r)) return 'pad';
    return 'lead';
  };

  HX.synthSound = async function (E, trackId, pluginIndex, role, bpm) {
    const word = wordFor(role);
    const sound = Object.assign({}, SOUNDS[word]);
    if (word === 'wobble') sound.lfo1_rate = Math.round((Math.max(40, Number(bpm) || 120) / 60) * 2 * 1000) / 1000;
    for (const [name, value] of Object.entries(sound)) {
      await E.call('plugin_set_parameter_by_index_value',
        { id: String(trackId), pluginIndex: Number(pluginIndex) || 0, parameterIndex: CONTROLS.indexOf(name), value }, { quiet: true });
    }
    return word;
  };
  HX.synthSound.SOUNDS = SOUNDS;
  HX.synthSound.CONTROLS = CONTROLS;
  HX.synthSound.wordFor = wordFor;
  HX.synthSound.is = (plugin) => /hypnomix\s*synth|urn:hypnomix:synth/i.test(typeof plugin === 'string' ? plugin : String((plugin && (plugin.pluginId || plugin.id || plugin.name)) || ''));
})();
