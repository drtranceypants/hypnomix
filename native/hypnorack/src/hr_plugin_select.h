/*
 * Compile-time selector for the 4 HypnoMix HypnoRack Suite plugins.
 * Define one of: HR_PLUGIN_MASTER, HR_PLUGIN_CHANNEL, HR_PLUGIN_VOCAL, HR_PLUGIN_BALANCE.
 */
#ifndef HR_PLUGIN_SELECT_H
#define HR_PLUGIN_SELECT_H

#if defined(HR_PLUGIN_MASTER)
  #include "hr_master_core.h"
  typedef hm_dsp hr_dsp_t;
  #define HR_NUM_PARAMS   HM_NUM_PARAMS
  #define HR_PARAM_TABLE  hm_param_table
  #define HR_INIT         hm_init
  #define HR_RESET_STATE  hm_reset_state
  #define HR_PROCESS      hm_process
  #define HR_AI_APPLY     hm_ai_apply
  #define HR_COMP_GR(d)   ((d)->dyn_gr_db)
  #define HR_MAX_GR(d)    ((d)->max_gr_db)
  #define HR_MAX_S1_GR(d) ((d)->max_s1_gr_db)
  #define HR_MAX_S2_GR(d) ((d)->max_s2_gr_db)
  #define HR_LATENCY(d)   ((uint32_t)((d)->max.delay_samps + HR_MAX_OS_LAT))
  #define HR_PLUG_ID      "org.bradfieldenterprises.hypnomaster"
  #define HR_PLUG_NAME    "HypnoMaster"
  #define HR_PLUG_DESC    "AI Mastering Console — EQ, Dynamics, Imager, Exciter, Maximizer + Master Listen"
  #define HR_UI_PAGE      "ui/hypnomaster/index.html"
  #define HR_URL_SCHEME   "hypnomaster"
  #define HR_GUI_WIDTH    1180
  #define HR_GUI_HEIGHT   700
#elif defined(HR_PLUGIN_CHANNEL)
  #include "hr_channel_core.h"
  typedef hc_dsp hr_dsp_t;
  #define HR_NUM_PARAMS   HC_NUM_PARAMS
  #define HR_PARAM_TABLE  hc_param_table
  #define HR_INIT         hc_init
  #define HR_RESET_STATE  hc_reset_state
  #define HR_PROCESS      hc_process
  #define HR_AI_APPLY     hc_ai_apply
  #define HR_COMP_GR(d)   ((d)->comp_gr_db)
  #define HR_MAX_GR(d)    ((d)->max_gr_db)
  #define HR_MAX_S1_GR(d) (0.0f)
  #define HR_MAX_S2_GR(d) ((d)->max_gr_db)
  #define HR_LATENCY(d)   (0u)
  #define HR_RING_BASE    HC_P_RINGS
  #define HR_PLUG_ID      "org.bradfieldenterprises.hypnochannel"
  #define HR_PLUG_NAME    "HypnoChannel"
  #define HR_PLUG_DESC    "AI Channel Strip & Mix Console — Sculpt, EQ, Transient, Comp, Exciter + Mix Listen"
  #define HR_UI_PAGE      "ui/hypnochannel/index.html"
  #define HR_URL_SCHEME   "hypnochannel"
  #define HR_GUI_WIDTH    1180
  #define HR_GUI_HEIGHT   700
#elif defined(HR_PLUGIN_VOCAL)
  #include "hr_vocal_core.h"
  typedef hv_dsp hr_dsp_t;
  #define HR_NUM_PARAMS   HV_NUM_PARAMS
  #define HR_PARAM_TABLE  hv_param_table
  #define HR_INIT         hv_init
  #define HR_RESET_STATE  hv_reset_state
  #define HR_PROCESS      hv_process
  #define HR_AI_APPLY     hv_ai_apply
  #define HR_COMP_GR(d)   ((d)->comp_gr_db)
  #define HR_MAX_GR(d)    ((d)->max_gr_db)
  #define HR_MAX_S1_GR(d) (0.0f)
  #define HR_MAX_S2_GR(d) ((d)->max_gr_db)
  #define HR_LATENCY(d)   (0u)
  #define HR_RING_BASE    HV_P_RINGS
  #define HR_PLUG_ID      "org.bradfieldenterprises.hypnovocal"
  #define HR_PLUG_NAME    "HypnoVocal"
  #define HR_PLUG_DESC    "AI Vocal Suite — Breath Gate, Auto-Level, De-Esser, Vocal EQ, Serial Comp, Tube/Space + Vocal Listen"
  #define HR_UI_PAGE      "ui/hypnovocal/index.html"
  #define HR_URL_SCHEME   "hypnovocal"
  #define HR_GUI_WIDTH    1180
  #define HR_GUI_HEIGHT   700
#elif defined(HR_PLUGIN_BALANCE)
  #include "hr_balance_core.h"
  typedef hb_dsp hr_dsp_t;
  #define HR_NUM_PARAMS   HB_NUM_PARAMS
  #define HR_PARAM_TABLE  hb_param_table
  #define HR_INIT         hb_init
  #define HR_RESET_STATE  hb_reset_state
  #define HR_PROCESS      hb_process
  #define HR_AI_APPLY     hb_ai_apply
  #define HR_COMP_GR(d)   (0.0f)
  #define HR_MAX_GR(d)    (0.0f)
  #define HR_MAX_S1_GR(d) (0.0f)
  #define HR_MAX_S2_GR(d) (0.0f)
  #define HR_LATENCY(d)   (0u)
  #define HR_PLUG_ID      "org.bradfieldenterprises.hypnobalance"
  #define HR_PLUG_NAME    "HypnoBalance"
  #define HR_PLUG_DESC    "Tonal Balance & Reference Analyzer — Target Curves, Crest/LUFS/Correlation + Tonal Listen"
  #define HR_UI_PAGE      "ui/hypnobalance/index.html"
  #define HR_URL_SCHEME   "hypnobalance"
  #define HR_GUI_WIDTH    1180
  #define HR_GUI_HEIGHT   640
#else
  #error "Define HR_PLUGIN_MASTER, HR_PLUGIN_CHANNEL, HR_PLUGIN_VOCAL, or HR_PLUGIN_BALANCE"
#endif

#endif /* HR_PLUGIN_SELECT_H */
