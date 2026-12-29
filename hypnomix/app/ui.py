"""The HypnoMix app's page: one file, no network access beyond this computer."""

PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="icon" href="data:image/svg+xml,%3Csvg viewBox=%220 0 64 64%22 xmlns=%22http://www.w3.org/2000/svg%22%3E%3Cpath d=%22M32.0 20.6L34.1 20.7L36.1 21.1L38.1 21.7L39.9 23.0L41.3 24.6L43.0 26.1L43.9 28.1L44.0 30.4L44.8 32.6L44.7 34.9L43.4 36.9L42.9 39.2L41.9 41.4L39.6 42.4%22 fill=%22none%22 stroke=%22%238e3f3f%22 stroke-width=%222.4%22 stroke-linecap=%22round%22 stroke-linejoin=%22round%22/%3E%3Cpath d=%22M39.6 42.4L37.8 44.0L35.8 45.7L33.2 45.3L30.8 45.5L28.1 46.1L25.9 44.6L23.9 43.2L21.2 42.3L19.8 40.1L19.0 37.5L17.2 35.4L16.7 32.7L17.6 30.1L17.3 27.2%22 fill=%22none%22 stroke=%22%23d0837d%22 stroke-width=%222.4%22 stroke-linecap=%22round%22 stroke-linejoin=%22round%22/%3E%3Cpath d=%22M17.3 27.2L18.0 24.5L20.3 22.7L21.7 20.2L23.6 17.9L26.6 17.5L29.2 16.4L32.0 15.2L34.9 16.2L37.6 17.0L40.8 17.2L43.0 19.4L44.8 21.8L47.4 23.7L48.5 26.6%22 fill=%22none%22 stroke=%22%23c99a3a%22 stroke-width=%222.4%22 stroke-linecap=%22round%22 stroke-linejoin=%22round%22/%3E%3Cpath d=%22M48.5 26.6L48.5 29.8L49.7 32.8L49.5 36.0L47.7 38.7L47.0 41.9L45.4 44.8L42.4 46.3L39.9 48.3L37.1 50.3L33.6 50.1L30.4 50.3L26.8 50.7L23.8 49.0L21.1 47.0%22 fill=%22none%22 stroke=%22%235f8f92%22 stroke-width=%222.4%22 stroke-linecap=%22round%22 stroke-linejoin=%22round%22/%3E%3Cpath d=%22M21.1 47.0L17.7 45.7L15.8 42.7L14.6 39.4L12.5 36.5L11.9 32.9L12.9 29.4L12.7 25.7L13.8 22.2L16.5 19.7L18.5 16.6L21.1 13.8L24.9 13.0L28.3 11.7L32.0 10.4%22 fill=%22none%22 stroke=%22%236f93ab%22 stroke-width=%222.4%22 stroke-linecap=%22round%22 stroke-linejoin=%22round%22/%3E%3Cpath d=%22M32.0 10.4L35.7 11.4L39.3 12.5L43.3 13.1L46.2 15.8L48.5 18.8L51.7 21.4L53.1 25.1L53.3 29.1L54.5 33.0L54.2 37.1L52.2 40.6L51.0 44.5L48.9 48.1L45.2 50.2%22 fill=%22none%22 stroke=%22%23b07aa1%22 stroke-width=%222.4%22 stroke-linecap=%22round%22 stroke-linejoin=%22round%22/%3E%3Cpath d=%22M45.2 50.2L42.0 52.7L38.3 55.0L34.1 54.9L29.9 55.1L25.5 55.4L21.7 53.3L18.2 50.9L14.2 49.0L11.7 45.4L10.2 41.3L7.8 37.5L7.1 33.1L8.1 28.8L8.2 24.3%22 fill=%22none%22 stroke=%22%238e3f3f%22 stroke-width=%222.4%22 stroke-linecap=%22round%22 stroke-linejoin=%22round%22/%3E%3Cpath d=%22M8.2 24.3L9.6 20.0L12.7 16.6L15.4 13.0L18.7 9.8L23.1 8.3L27.4 6.9L32.0 5.8L36.6 6.6L41.1 7.7L45.6 9.3L49.4 12.1L52.7 15.5L55.5 19.3L57.5 23.7%22 fill=%22none%22 stroke=%22%23d0837d%22 stroke-width=%222.4%22 stroke-linecap=%22round%22 stroke-linejoin=%22round%22/%3E%3Ccircle cx=%2232%22 cy=%2232%22 r=%229.1%22 fill=%22%233b2f2b%22/%3E%3Ccircle cx=%2232%22 cy=%2232%22 r=%226.9%22 fill=%22%23433733%22 stroke=%22%235c504b%22 stroke-width=%221.3%22/%3E%3Ccircle cx=%2232%22 cy=%2232%22 r=%223.3%22 fill=%22%232b221f%22/%3E%3Cpath d=%22M30.3 31.3A2.0 2.0 0 0 1 31.6 30.1%22 fill=%22none%22 stroke=%22%23f2eee6%22 stroke-width=%221.0%22 stroke-linecap=%22round%22/%3E%3C/svg%3E">
<title>HypnoMix</title>
<style>
:root{--ui-scale:1.5;--bg0:#0f1217;--bg:#0f1217;--bg1:#161a22;--bg2:#1d222c;--bg3:#242b38;--bg4:#2d3646;--card:#161a22;--line:#283140;--line2:#374357;--tx0:#f2f5fa;--tx1:#d2dae6;--tx2:#9ca7b8;--tx3:#939eb0;--ink:#f2f5fa;--ink2:#d2dae6;--mute:#9ca7b8;--muted:#9ca7b8;--hi:#e2705f;--med:#f5a623;--low:#60a5fa;
--info:#9ca7b8;--ok:#60a5fa;--skip:#9ca7b8;--chg:#f5a623;--accent:#f5a623;--accent-ink:#140d02;--acc:#f5a623;--acc2:#fbbf24;--acc-dim:#d9820b;--acc-bg:rgba(245,166,35,.16);--acc-2:rgba(245,166,35,.16);--acc-ink:#140d02;--focus:#fbbf24;--btn-blue:#3b82f6;--btn-blue-hi:#60a5fa;--btn-blue-ink:#ffffff;--ai:#aa9ee0;--ai-2:rgba(170,158,224,.13);--ai-ink:#15112a;--warn:#f5a623;--bad:#e2705f;--shadow:0 1px 2px rgba(0,0,0,.35),0 10px 30px rgba(0,0,0,.38);--ui:"Inter","SF Pro Text",-apple-system,BlinkMacSystemFont,"Segoe UI",system-ui,sans-serif;--mono:"JetBrains Mono","SF Mono",ui-monospace,Menlo,Consolas,monospace;--serif:"Iowan Old Style","New York","Charter","Palatino Linotype",ui-serif,Georgia,serif;--r1:2px;--r2:5px;--r3:7px;}
:root[data-scale=comfortable]{--ui-scale:1.15}
:root[data-scale=compact]{--ui-scale:1}
:root[data-scale=large]{--ui-scale:1.3}
:root[data-scale=xlarge]{--ui-scale:1.5}
@media (prefers-color-scheme:dark){:root{--bg0:#0f1217;--bg:#0f1217;--bg1:#161a22;--bg2:#1d222c;--bg3:#242b38;--bg4:#2d3646;--card:#161a22;--line:#283140;--line2:#374357;--tx0:#f2f5fa;--tx1:#d2dae6;--tx2:#9ca7b8;--tx3:#939eb0;--ink:#f2f5fa;--ink2:#d2dae6;--mute:#9ca7b8;--muted:#9ca7b8;
--hi:#e2705f;--med:#f5a623;--low:#60a5fa;--info:#9ca7b8;--ok:#60a5fa;--skip:#9ca7b8;--chg:#f5a623;--accent:#f5a623;--accent-ink:#140d02;--acc:#f5a623;--acc2:#fbbf24;--acc-dim:#d9820b;--acc-bg:rgba(245,166,35,.16);--acc-2:rgba(245,166,35,.16);--acc-ink:#140d02;--focus:#fbbf24;--btn-blue:#3b82f6;--btn-blue-hi:#60a5fa;--btn-blue-ink:#ffffff;--ai:#aa9ee0;--ai-2:rgba(170,158,224,.13);--ai-ink:#15112a;--warn:#f5a623;--bad:#e2705f;--shadow:0 1px 2px rgba(0,0,0,.35),0 10px 30px rgba(0,0,0,.38);}}
:root[data-theme=dark]{color-scheme:dark;--bg0:#0f1217;--bg:#0f1217;--bg1:#161a22;--bg2:#1d222c;--bg3:#242b38;--bg4:#2d3646;--card:#161a22;--line:#283140;--line2:#374357;--tx0:#f2f5fa;--tx1:#d2dae6;--tx2:#9ca7b8;--tx3:#939eb0;--ink:#f2f5fa;--ink2:#d2dae6;--mute:#9ca7b8;--muted:#9ca7b8;--hi:#e2705f;--med:#f5a623;--low:#60a5fa;--info:#9ca7b8;--ok:#60a5fa;--skip:#9ca7b8;--chg:#f5a623;--accent:#f5a623;--accent-ink:#140d02;--acc:#f5a623;--acc2:#fbbf24;--acc-dim:#d9820b;--acc-bg:rgba(245,166,35,.16);--acc-2:rgba(245,166,35,.16);--acc-ink:#140d02;--focus:#fbbf24;--btn-blue:#3b82f6;--btn-blue-hi:#60a5fa;--btn-blue-ink:#ffffff;--ai:#aa9ee0;--ai-2:rgba(170,158,224,.13);--ai-ink:#15112a;--warn:#f5a623;--bad:#e2705f;--shadow:0 1px 2px rgba(0,0,0,.35),0 10px 30px rgba(0,0,0,.38);}
:root[data-theme=session-classic]{color-scheme:light;--bg0:#8e8e8e;--bg:#8e8e8e;--bg1:#a4a4a4;--bg2:#b5b5b5;--bg3:#c4c4c4;--bg4:#d2d2d2;--card:#a4a4a4;--line:#5b5b5b;--line2:#444444;--tx0:#111111;--tx1:#1e1e1e;--tx2:#363636;--tx3:#4d4d4d;--ink:#111111;--ink2:#1e1e1e;--mute:#363636;--muted:#363636;--hi:#d9362e;--med:#e08200;--low:#269c20;--info:#363636;--ok:#269c20;--skip:#4d4d4d;--chg:#e08200;--accent:#ff9d1c;--accent-ink:#111111;--acc:#ff9d1c;--acc2:#ff8c00;--acc-dim:#d47a00;--acc-bg:rgba(255,157,28,.24);--acc-2:rgba(255,157,28,.24);--acc-ink:#111111;--focus:#ff8c00;--btn-blue:#2f8ee5;--btn-blue-hi:#4ca4f5;--btn-blue-ink:#ffffff;--ai:#5f4bb6;--ai-2:rgba(95,75,182,.18);--ai-ink:#ffffff;--warn:#e08200;--bad:#d9362e;--shadow:0 1px 2px rgba(0,0,0,.22),0 6px 18px rgba(0,0,0,.22);}
:root[data-theme=session-mid-dark]{color-scheme:dark;--bg0:#424242;--bg:#424242;--bg1:#505050;--bg2:#5d5d5d;--bg3:#6b6b6b;--bg4:#757575;--card:#505050;--line:#2d2d2d;--line2:#858585;--tx0:#ffffff;--tx1:#ececec;--tx2:#d9d9d9;--tx3:#a2a2a2;--ink:#ffffff;--ink2:#ececec;--mute:#d9d9d9;--muted:#d9d9d9;--hi:#ffb3a8;--med:#ff9e1b;--low:#64e34b;--info:#d9d9d9;--ok:#64e34b;--skip:#d9d9d9;--chg:#ff9e1b;--accent:#ff9e1b;--accent-ink:#121212;--acc:#ff9e1b;--acc2:#ffb64d;--acc-dim:#db7f06;--acc-bg:rgba(255,158,27,.22);--acc-2:rgba(255,158,27,.22);--acc-ink:#121212;--focus:#ffb64d;--btn-blue:#4aa3f0;--btn-blue-hi:#6cb8f8;--btn-blue-ink:#0a141f;--ai:#b6a6f5;--ai-2:rgba(182,166,245,.18);--ai-ink:#141024;--warn:#ff9e1b;--bad:#ff5545;--shadow:0 1px 2px rgba(0,0,0,.32),0 6px 18px rgba(0,0,0,.32);}
:root[data-theme=midnight]{color-scheme:dark;--bg0:#07142b;--bg:#07142b;--bg1:#0c1f40;--bg2:#132d59;--bg3:#1c3e75;--bg4:#265094;--card:#0c1f40;--line:#234785;--line2:#3b6ec2;--tx0:#f0f7ff;--tx1:#cde2ff;--tx2:#93b8e8;--tx3:#7aa2d4;--ink:#f0f7ff;--ink2:#cde2ff;--mute:#93b8e8;--muted:#93b8e8;--hi:#fb7185;--med:#fbbf24;--low:#34d399;--info:#93b8e8;--ok:#34d399;--skip:#93b8e8;--chg:#fbbf24;--accent:#38bdf8;--accent-ink:#041524;--acc:#38bdf8;--acc2:#7dd3fc;--acc-dim:#0284c7;--acc-bg:rgba(56,189,248,.20);--acc-2:rgba(56,189,248,.20);--acc-ink:#041524;--focus:#7dd3fc;--btn-blue:#38bdf8;--btn-blue-hi:#7dd3fc;--btn-blue-ink:#041524;--ai:#c084fc;--ai-2:rgba(192,132,252,.18);--ai-ink:#150929;--warn:#fbbf24;--bad:#fb7185;--shadow:0 1px 2px rgba(0,0,0,.45),0 10px 30px rgba(4,12,38,.55);}
:root[data-theme=forest]{color-scheme:dark;--bg0:#081912;--bg:#081912;--bg1:#0f2a1f;--bg2:#163b2c;--bg3:#1f4f3c;--bg4:#29664e;--card:#0f2a1f;--line:#21523f;--line2:#347a5f;--tx0:#ecfdf5;--tx1:#c7f2df;--tx2:#8ec9b0;--tx3:#70ab92;--ink:#ecfdf5;--ink2:#c7f2df;--mute:#8ec9b0;--muted:#8ec9b0;--hi:#fb7185;--med:#fbbf24;--low:#4ade80;--info:#8ec9b0;--ok:#4ade80;--skip:#70ab92;--chg:#fbbf24;--accent:#34d399;--accent-ink:#042016;--acc:#34d399;--acc2:#6ee7b7;--acc-dim:#10b981;--acc-bg:rgba(52,211,153,.20);--acc-2:rgba(52,211,153,.20);--acc-ink:#042016;--focus:#6ee7b7;--btn-blue:#34d399;--btn-blue-hi:#6ee7b7;--btn-blue-ink:#042016;--ai:#fbbf24;--ai-2:rgba(251,191,36,.16);--ai-ink:#1f1402;--warn:#fbbf24;--bad:#fb7185;--shadow:0 1px 2px rgba(0,0,0,.45),0 10px 30px rgba(2,20,12,.55);}
:root[data-theme=crimson]{color-scheme:dark;--bg0:#1a0a0f;--bg:#1a0a0f;--bg1:#281018;--bg2:#381722;--bg3:#4a202e;--bg4:#5e2a3c;--card:#281018;--line:#522333;--line2:#7d364f;--tx0:#fff1f4;--tx1:#f5ccd6;--tx2:#cc94a3;--tx3:#ad7484;--ink:#fff1f4;--ink2:#f5ccd6;--mute:#cc94a3;--muted:#cc94a3;--hi:#ff4d6d;--med:#fbbf24;--low:#4ade80;--info:#cc94a3;--ok:#4ade80;--skip:#ad7484;--chg:#fbbf24;--accent:#ff4d6d;--accent-ink:#1f0409;--acc:#ff4d6d;--acc2:#ff859b;--acc-dim:#e11d48;--acc-bg:rgba(255,77,109,.22);--acc-2:rgba(255,77,109,.22);--acc-ink:#1f0409;--focus:#ff859b;--btn-blue:#ff4d6d;--btn-blue-hi:#ff859b;--btn-blue-ink:#1f0409;--ai:#facc15;--ai-2:rgba(250,204,21,.16);--ai-ink:#1f1700;--warn:#fbbf24;--bad:#ff4d6d;--shadow:0 1px 2px rgba(0,0,0,.48),0 10px 30px rgba(24,4,10,.58);}
:root[data-theme=slate]{color-scheme:dark;--bg0:#18262b;--bg:#18262b;--bg1:#21343b;--bg2:#2b434c;--bg3:#36545f;--bg4:#436774;--card:#21343b;--line:#34525d;--line2:#4e7887;--tx0:#f2fbfc;--tx1:#d0e8ec;--tx2:#9bc0c7;--tx3:#82aab2;--ink:#f2fbfc;--ink2:#d0e8ec;--mute:#9bc0c7;--muted:#9bc0c7;--hi:#f87171;--med:#fcd34d;--low:#6ee7b7;--info:#9bc0c7;--ok:#6ee7b7;--skip:#82aab2;--chg:#fcd34d;--accent:#2dd4bf;--accent-ink:#041d1a;--acc:#2dd4bf;--acc2:#5eead4;--acc-dim:#14b8a6;--acc-bg:rgba(45,212,191,.20);--acc-2:rgba(45,212,191,.20);--acc-ink:#041d1a;--focus:#5eead4;--btn-blue:#2dd4bf;--btn-blue-hi:#5eead4;--btn-blue-ink:#041d1a;--ai:#b4a4f5;--ai-2:rgba(180,164,245,.16);--ai-ink:#15112a;--warn:#fcd34d;--bad:#f87171;--shadow:0 1px 2px rgba(0,0,0,.32),0 10px 28px rgba(0,0,0,.36);}
:root[data-theme=analog]{color-scheme:dark;--bg0:#22160e;--bg:#22160e;--bg1:#302015;--bg2:#402b1c;--bg3:#523825;--bg4:#66462f;--card:#302015;--line:#573c28;--line2:#825b3d;--tx0:#fff6e8;--tx1:#ebd6ba;--tx2:#c7a982;--tx3:#ab8c64;--ink:#fff6e8;--ink2:#ebd6ba;--mute:#c7a982;--muted:#c7a982;--hi:#e05a47;--med:#f4b942;--low:#88c973;--info:#c7a982;--ok:#88c973;--skip:#ab8c64;--chg:#f4b942;--accent:#f4b942;--accent-ink:#1f1304;--acc:#f4b942;--acc2:#ffd16e;--acc-dim:#d1911b;--acc-bg:rgba(244,185,66,.22);--acc-2:rgba(244,185,66,.22);--acc-ink:#1f1304;--focus:#ffd16e;--btn-blue:#f4b942;--btn-blue-hi:#ffd16e;--btn-blue-ink:#1f1304;--ai:#e09f7d;--ai-2:rgba(224,159,125,.18);--ai-ink:#241108;--warn:#f4b942;--bad:#e05a47;--shadow:0 1px 2px rgba(0,0,0,.45),0 10px 28px rgba(14,7,2,.52);}
:root[data-theme=psychedelic]{color-scheme:dark;--bg0:#0a031a;--bg:#0a031a;--bg1:#13062d;--bg2:#1d0a45;--bg3:#2a1061;--bg4:#391880;--card:#13062d;--line:#491e9e;--line2:#ff2bd6;--tx0:#fff5ff;--tx1:#f0d6ff;--tx2:#b894ff;--tx3:#8d6be0;--ink:#fff5ff;--ink2:#f0d6ff;--mute:#b894ff;--muted:#b894ff;--hi:#ff2a6d;--med:#ffe600;--low:#00ffa2;--info:#b894ff;--ok:#00ffa2;--skip:#8d6be0;--chg:#ffe600;--accent:#00f5ff;--accent-ink:#070214;--acc:#00f5ff;--acc2:#b8ff00;--acc-dim:#00c4d4;--acc-bg:rgba(0,245,255,.20);--acc-2:rgba(255,43,214,.22);--acc-ink:#070214;--focus:#b8ff00;--btn-blue:#ff2bd6;--btn-blue-hi:#ff66e4;--btn-blue-ink:#12021a;--ai:#b8ff00;--ai-2:rgba(184,255,0,.18);--ai-ink:#0d1600;--warn:#ffe600;--bad:#ff2a6d;--shadow:0 0 18px rgba(255,43,214,.22),0 10px 32px rgba(0,0,0,.62);}
:root[data-theme=rainbow]{color-scheme:dark;--bg0:#0c0c10;--bg:#0c0c10;--bg1:#14141b;--bg2:#1d1d27;--bg3:#272734;--bg4:#333344;--card:#14141b;--line:#343447;--line2:#5a5a7a;--tx0:#ffffff;--tx1:#ede6ff;--tx2:#c2b4eb;--tx3:#9b8ac9;--ink:#ffffff;--ink2:#ede6ff;--mute:#c2b4eb;--muted:#c2b4eb;--hi:#fb3765;--med:#fb923c;--low:#4ade80;--info:#c2b4eb;--ok:#4ade80;--skip:#9b8ac9;--chg:#fb923c;--accent:#ff4fd8;--accent-ink:#12041a;--acc:#ff4fd8;--acc2:#fde047;--acc-dim:#d92cb4;--acc-bg:rgba(255,79,216,.20);--acc-2:rgba(56,189,248,.20);--acc-ink:#12041a;--focus:#fde047;--btn-blue:#38bdf8;--btn-blue-hi:#7dd3fc;--btn-blue-ink:#071926;--ai:#fde047;--ai-2:rgba(253,224,71,.18);--ai-ink:#1f1a00;--warn:#fb923c;--bad:#fb3765;--shadow:0 0 18px rgba(255,79,216,.18),0 10px 30px rgba(0,0,0,.55);}
:root[data-theme=light]{color-scheme:light;--bg0:#ffffff;--bg:#ffffff;--bg1:#f2f4f7;--bg2:#e5e9f0;--bg3:#d8dee9;--bg4:#cbd3e1;--card:#f2f4f7;--line:#cfd7e3;--line2:#b4c0d2;--tx0:#0f172a;--tx1:#1e293b;--tx2:#475569;--tx3:#526074;--ink:#0f172a;--ink2:#1e293b;--mute:#475569;--muted:#475569;--hi:#dc2626;--med:#d97706;--low:#16a34a;--info:#475569;--ok:#16a34a;--skip:#526074;--chg:#d97706;--accent:#2563eb;--accent-ink:#ffffff;--acc:#2563eb;--acc2:#3b82f6;--acc-dim:#1d4ed8;--acc-bg:rgba(37,99,235,.13);--acc-2:rgba(37,99,235,.13);--acc-ink:#ffffff;--focus:#1d4ed8;--btn-blue:#2563eb;--btn-blue-hi:#3b82f6;--btn-blue-ink:#ffffff;--ai:#6366f1;--ai-2:rgba(99,102,241,.11);--ai-ink:#ffffff;--warn:#d97706;--bad:#dc2626;--shadow:0 1px 2px rgba(15,23,42,.06),0 8px 24px rgba(15,23,42,.10);}
:root[data-theme=paper]{color-scheme:light;--bg0:#f3e6cf;--bg:#f3e6cf;--bg1:#e8d7ba;--bg2:#dcc7a4;--bg3:#cfb68e;--bg4:#c2a578;--card:#e8d7ba;--line:#bfa57d;--line2:#9e835a;--tx0:#23180c;--tx1:#3a2a18;--tx2:#574128;--tx3:#634b30;--ink:#23180c;--ink2:#3a2a18;--mute:#574128;--muted:#574128;--hi:#b52e1e;--med:#9a6508;--low:#3a6e38;--info:#574128;--ok:#3a6e38;--skip:#634b30;--chg:#9a6508;--accent:#b24921;--accent-ink:#fff8f0;--acc:#b24921;--acc2:#d96d32;--acc-dim:#8c3615;--acc-bg:rgba(178,73,33,.16);--acc-2:rgba(178,73,33,.16);--acc-ink:#fff8f0;--focus:#a33e18;--btn-blue:#2563eb;--btn-blue-hi:#3b82f6;--btn-blue-ink:#ffffff;--ai:#6b46a8;--ai-2:rgba(107,70,168,.12);--ai-ink:#ffffff;--warn:#9a6508;--bad:#b52e1e;--shadow:0 1px 2px rgba(60,40,15,.08),0 8px 24px rgba(60,40,15,.13);}
:root[data-scheme=amber]{--acc:#f5a623;--acc-dim:#d9820b;--acc-bg:rgba(245,166,35,.16);--acc-2:rgba(245,166,35,.16);--accent:#f5a623;--accent-ink:#140d02;--acc-ink:#140d02;--focus:#fbbf24;}
:root[data-scheme=cyan]{--acc:#5cc8d8;--acc-dim:#3d9aa8;--acc-bg:rgba(92,200,216,.16);--acc-2:rgba(92,200,216,.16);--accent:#5cc8d8;--accent-ink:#091c20;--acc-ink:#091c20;--focus:#82dce8;}
:root[data-scheme=emerald]{--acc:#5bc98c;--acc-dim:#3d9a67;--acc-bg:rgba(91,201,140,.16);--acc-2:rgba(91,201,140,.16);--accent:#5bc98c;--accent-ink:#0a1e13;--acc-ink:#0a1e13;--focus:#80dca8;}
:root[data-scheme=violet]{--acc:#b098f0;--acc-dim:#8870cc;--acc-bg:rgba(176,152,240,.16);--acc-2:rgba(176,152,240,.16);--accent:#b098f0;--accent-ink:#171029;--acc-ink:#171029;--focus:#c8b6f7;}
:root[data-scheme=rose]{--acc:#f07b94;--acc-dim:#c45870;--acc-bg:rgba(240,123,148,.16);--acc-2:rgba(240,123,148,.16);--accent:#f07b94;--accent-ink:#240c12;--acc-ink:#240c12;--focus:#f79fb2;}
:root[data-scheme=cobalt]{--acc:#6fa3f5;--acc-dim:#4c7cc8;--acc-bg:rgba(111,163,245,.16);--acc-2:rgba(111,163,245,.16);--accent:#6fa3f5;--accent-ink:#0b1629;--acc-ink:#0b1629;--focus:#96bdf9;}
:root[data-theme=light][data-scheme=amber],:root[data-theme=paper][data-scheme=amber]{--acc:#b2562d;--acc-dim:#8c4120;--acc-bg:rgba(178,86,45,.13);--acc-2:rgba(178,86,45,.13);--accent:#b2562d;--accent-ink:#fff8f2;--acc-ink:#fff8f2;--focus:#9e4822;}
:root[data-theme=light][data-scheme=cyan],:root[data-theme=paper][data-scheme=cyan]{--acc:#0e7488;--acc-dim:#0a5a6a;--acc-bg:rgba(14,116,136,.13);--acc-2:rgba(14,116,136,.13);--accent:#0e7488;--accent-ink:#fff;--acc-ink:#fff;--focus:#0b6173;}
:root[data-theme=light][data-scheme=emerald],:root[data-theme=paper][data-scheme=emerald]{--acc:#1e7a4c;--acc-dim:#155e39;--acc-bg:rgba(30,122,76,.13);--acc-2:rgba(30,122,76,.13);--accent:#1e7a4c;--accent-ink:#fff;--acc-ink:#fff;--focus:#17653e;}
:root[data-theme=light][data-scheme=violet],:root[data-theme=paper][data-scheme=violet]{--acc:#6750c2;--acc-dim:#4f3ba0;--acc-bg:rgba(103,80,194,.13);--acc-2:rgba(103,80,194,.13);--accent:#6750c2;--accent-ink:#fff;--acc-ink:#fff;--focus:#5741ae;}
:root[data-theme=light][data-scheme=rose],:root[data-theme=paper][data-scheme=rose]{--acc:#b83354;--acc-dim:#922440;--acc-bg:rgba(184,51,84,.13);--acc-2:rgba(184,51,84,.13);--accent:#b83354;--accent-ink:#fff;--acc-ink:#fff;--focus:#9e2946;}
:root[data-theme=light][data-scheme=cobalt],:root[data-theme=paper][data-scheme=cobalt]{--acc:#2558b8;--acc-dim:#1b4391;--acc-bg:rgba(37,88,184,.13);--acc-2:rgba(37,88,184,.13);--accent:#2558b8;--accent-ink:#fff;--acc-ink:#fff;--focus:#1d499e;}
:root[data-theme=high-contrast],:root[data-theme=high-contrast][data-scheme]{color-scheme:dark;--bg0:#000000;--bg:#000000;--bg1:#0a0a0a;--bg2:#121212;--bg3:#1c1c1c;--bg4:#262626;--card:#0a0a0a;--line:#ffffff;--line2:#ffe600;--tx0:#ffffff;--tx1:#f5f5f5;--tx2:#dcdcdc;--tx3:#b0b0b0;--ink:#ffffff;--ink2:#f5f5f5;--mute:#dcdcdc;--muted:#dcdcdc;--hi:#ff7a8c;--med:#ffaa00;--low:#00ff66;--info:#dcdcdc;--ok:#00ff66;--skip:#dcdcdc;--chg:#ffaa00;--accent:#ffe600;--accent-ink:#000000;--acc:#ffe600;--acc2:#fff27a;--acc-dim:#ffe600;--acc-bg:rgba(255,230,0,.28);--acc-2:rgba(255,230,0,.28);--acc-ink:#000000;--focus:#ffe600;--btn-blue:#ffe600;--btn-blue-hi:#fff27a;--btn-blue-ink:#000000;--ai:#00f0ff;--ai-2:rgba(0,240,255,.24);--ai-ink:#000000;--warn:#ffaa00;--bad:#ff7a8c;--shadow:0 0 0 1px #ffffff;}
:root[data-theme=session-mid-dark] #hxver:hover,:root[data-theme=session-mid-dark] #rpbtn:hover,:root[data-theme=session-mid-dark] #dc:hover{color:var(--tx0);text-decoration:underline}
*{box-sizing:border-box}html{font-size:calc(16px * var(--ui-scale))}html,body{margin:0}body{background:var(--bg);color:var(--ink);font:1rem/1.5 var(--ui);-webkit-font-smoothing:antialiased}
header{position:sticky;top:0;z-index:5;background:var(--bg1,var(--bg));background:color-mix(in srgb,var(--bg1,var(--bg)) 92%,transparent);backdrop-filter:blur(10px);-webkit-backdrop-filter:blur(10px);border-bottom:1px solid var(--line);box-shadow:inset 0 1px 0 rgba(255,255,255,.04),0 2px 12px rgba(0,0,0,.22);display:flex;gap:6px;
align-items:center;justify-content:space-between;padding:8px 20px;flex-wrap:wrap;row-gap:6px}
header::after{content:"";position:absolute;left:0;right:0;bottom:0;height:2px;pointer-events:none;
background:linear-gradient(90deg,var(--btn-blue,#3b82f6) 0%,var(--btn-blue-hi,#60a5fa) 35%,var(--acc,#f5a623) 70%,var(--btn-blue,#3b82f6) 100%);background-size:220% 100%;opacity:.82;
animation:hx-prism-bar 14s ease-in-out infinite}
@keyframes hx-prism-bar{0%{background-position:0% 50%}50%{background-position:100% 50%}100%{background-position:0% 50%}}
@keyframes hx-pop-in{from{opacity:0;transform:translateY(-4px) scale(.985)}to{opacity:1;transform:none}}
header .brand{display:inline-flex;align-items:center;gap:8px;font-weight:700;letter-spacing:.14em;text-transform:uppercase;margin-right:8px;flex-shrink:0}header .brand svg{width:22px;height:22px;flex:none}
header nav{display:flex;gap:4px;flex-wrap:wrap;row-gap:4px;min-width:0;flex:1 0 auto;max-width:100%}
header nav{justify-content:space-evenly}
header nav::-webkit-scrollbar{display:none}
header nav button.tab{flex-shrink:0;white-space:nowrap;padding:6px 11px;min-height:0;font-size:.88rem;border-radius:var(--r3,7px);transition:background 140ms ease,color 140ms ease,border-color 140ms ease,box-shadow 140ms ease}
header nav button.tab:hover{background:var(--bg3,var(--bg2));color:var(--ink);border-color:var(--line2,var(--line))}
header nav button.tab.on{position:relative;border-color:var(--acc);border-color:color-mix(in srgb,var(--acc) 55%,var(--line2,var(--line)));background:var(--bg2);color:var(--ink);font-weight:650;box-shadow:inset 0 1px 0 rgba(255,255,255,.06),0 2px 10px rgba(0,0,0,.22)}
header nav button.tab[data-daw]{position:relative;border:1px solid transparent;
background:linear-gradient(var(--bg2),var(--bg2)) padding-box,linear-gradient(90deg,var(--btn-blue,#3b82f6),var(--acc,#f5a623),var(--btn-blue-hi,#60a5fa)) border-box;
background-size:100% 100%,200% 100%;animation:hx-prism-bar 14s ease-in-out infinite;font-weight:650}
header .live{margin-left:auto;font-size:.82rem;color:var(--mute);white-space:nowrap;flex-shrink:0}
header>:not(nav){flex-shrink:0;white-space:nowrap}@media(max-width:700px){header{flex-wrap:wrap}}
[aria-invalid="true"]{border-color:var(--hi)}
a{color:var(--accent)}
header .live b{color:var(--ok)}
main{max-width:min(calc(1140px * var(--ui-scale, 1)), 96vw);margin:0 auto;padding:24px 20px 140px}
h1{font-size:1.55rem;margin:0 0 6px;letter-spacing:-.01em}h2{font-size:1.14rem;margin:28px 0 8px}.sub{color:var(--mute);margin:0 0 18px}
button,.btn{font:inherit;border:1px solid var(--line2,var(--line));background:var(--bg3,var(--bg2));color:var(--ink);border-radius:var(--r3,7px);box-shadow:inset 0 1px 0 rgba(255,255,255,.045);
padding:calc(7px * var(--ui-scale)) calc(13px * var(--ui-scale));min-height:calc(34px * var(--ui-scale));cursor:pointer;transition:border-color 140ms ease,background 140ms ease,box-shadow 140ms ease}button:hover{background:var(--bg4,var(--bg3));border-color:var(--acc);border-color:color-mix(in srgb,var(--acc) 55%,var(--line2,var(--line)))}button:disabled{opacity:.5;cursor:default}
button.primary{background:var(--accent);color:var(--accent-ink);border-color:var(--accent);font-weight:650;box-shadow:inset 0 1px 0 rgba(255,255,255,.22)}
button.primary:hover{filter:brightness(1.08);box-shadow:inset 0 1px 0 rgba(255,255,255,.26),0 2px 12px rgba(0,0,0,.28);box-shadow:inset 0 1px 0 rgba(255,255,255,.26),0 2px 12px color-mix(in srgb,var(--accent) 32%,transparent)}
button.tab{border-color:transparent;background:none;color:var(--ink2);box-shadow:none}button.tab.on{border-color:var(--line2,var(--line));background:var(--bg2);color:var(--ink);font-weight:600}
button.on.approve{background:var(--ok);color:var(--accent-ink);border-color:var(--ok)}
button.on.skip{background:var(--skip);color:var(--accent-ink);border-color:var(--skip)}
button.on.change{background:var(--chg);color:var(--accent-ink);border-color:var(--chg)}
.card{position:relative;background:var(--bg1);border:1px solid var(--line);border-radius:10px;padding:18px;margin:12px 0;box-shadow:inset 0 1px 0 rgba(255,255,255,.045),var(--shadow);overflow:hidden;transition:border-color 160ms ease,box-shadow 160ms ease}
.card::before{content:"";position:absolute;left:0;right:0;top:0;height:2px;pointer-events:none;
background:linear-gradient(90deg,var(--btn-blue,#3b82f6),var(--acc,#f5a623),var(--btn-blue-hi,#60a5fa));background-size:200% 100%;opacity:0;
animation:hx-prism-bar 14s ease-in-out infinite;transition:opacity 200ms ease}
.card:hover::before,.card.cur::before{opacity:.88}
.card:hover{border-color:var(--line2,var(--line))}
.card.drop-over{border-color:var(--acc);box-shadow:inset 0 1px 0 rgba(255,255,255,.06),0 0 0 2px var(--acc-bg),var(--shadow);background:var(--bg2)}
.card.drop-over::before{opacity:1}
.drop-banner{display:none;margin:0 0 10px;padding:7px 12px;border:1px dashed var(--acc);border-radius:var(--r3,7px);background:var(--acc-bg);color:var(--ink);font-size:.88rem;font-weight:600;pointer-events:none}
.card.drop-over .drop-banner{display:block}
.row{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin:8px 0}.row label{min-width:150px;color:var(--ink2)}
input[type=text],input[type=search],select,textarea{font:inherit;padding:7px 10px;border:1px solid var(--line);border-radius:var(--r3,7px);
background:var(--bg0,var(--bg));color:var(--ink);flex:1;min-width:200px;box-shadow:inset 0 1px 2px rgba(0,0,0,.22);transition:border-color 140ms ease,box-shadow 140ms ease}
input[type=text]:focus,input[type=search]:focus,select:focus,textarea:focus{border-color:var(--acc);box-shadow:inset 0 1px 2px rgba(0,0,0,.22),0 0 0 2px var(--acc-bg)}
.path{flex:1;min-width:200px;color:var(--mute);overflow-wrap:anywhere;font-size:.92rem}
.note{font-size:.88rem;color:var(--mute);margin:6px 0 0;overflow-wrap:anywhere}.warn{white-space:pre-line;border-left:3px solid var(--hi);padding:4px 12px;margin:0 0 14px}
.prefs{border-left:3px solid var(--accent);padding:4px 12px;margin:0 0 14px;color:var(--mute)}
.bar{position:sticky;top:var(--hh,49px);background:var(--bg);padding:10px 0;border-bottom:1px solid var(--line);display:flex;gap:8px;
flex-wrap:wrap;align-items:center;z-index:2}.bar .count{margin-right:auto;font-variant-numeric:tabular-nums}
.item{scroll-margin-top:calc(var(--hh,49px) + 110px);scroll-margin-bottom:24px}.item.st-approve,.item.st-dflt{border-left:5px solid var(--ok)}.item.st-skip{border-left:5px solid var(--skip)}.item.st-change{border-left:5px solid var(--chg)}
.item.cur{box-shadow:0 0 0 2px var(--accent)}.head{display:flex;gap:8px;align-items:baseline;flex-wrap:wrap}h4.title{margin:0;font-size:1rem}
.sev{font-size:.75rem;font-weight:700;text-transform:uppercase;letter-spacing:.04em}
.sev.high{color:var(--hi)}.sev.medium{color:var(--med)}.sev.low{color:var(--low)}.sev.info{color:var(--info)}
.tag{font-size:.75rem;border:1px solid var(--line);border-radius:99px;padding:1px 8px;color:var(--mute)}
.tag.prot{border-color:var(--hi);color:var(--hi)}.where{color:var(--mute);font-variant-numeric:tabular-nums}
.title{font-weight:600}.fix{color:var(--mute);margin:6px 0 0;white-space:pre-wrap;overflow-wrap:anywhere}
pre{font:13px/1.45 var(--mono);background:var(--bg0,var(--card));border:1px solid var(--line);padding:10px;border-radius:var(--r3,7px);
overflow:auto;white-space:pre-wrap;overflow-wrap:anywhere;max-height:60vh;margin:8px 0}
pre.fix{max-height:220px;background:var(--bg)}
.ab{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin:12px 0 0}.ab label{font-size:.8rem;color:var(--mute);display:block}
.ab audio{width:100%}.act{display:flex;gap:8px;flex-wrap:wrap;margin:12px 0 0}.act input{flex:1;min-width:160px}
.song{display:flex;gap:12px;align-items:center;flex-wrap:wrap}.song .name{font-weight:600;margin-right:auto;min-width:0;overflow-wrap:anywhere}.song .btns{white-space:nowrap}
.meter{display:inline-block;height:8px;background:var(--line);width:120px;border-radius:4px;overflow:hidden;vertical-align:middle}
.meter i{display:block;height:100%;background:var(--ok,#60a5fa)}.bands{display:inline-flex;gap:2px;align-items:flex-end;height:22px;vertical-align:middle}
.bands i{display:block;width:7px;background:var(--mute)}.num{font-variant-numeric:tabular-nums;white-space:nowrap}
table{border-collapse:collapse;width:100%}
.tblwrap{max-width:100%;overflow-x:auto}table.cmds td{overflow-wrap:anywhere}
__OVCSS__td{padding:6px 8px;border-top:1px solid var(--line);vertical-align:top}
td code{font:13px var(--mono)}tr.cmd{cursor:pointer}tr.cmd:hover td{background:var(--bg2,var(--bg))}
.grp td{font-weight:700;border-top:2px solid var(--line);padding-top:14px}
.spin{display:inline-block;width:12px;height:12px;border:2px solid var(--line);border-top-color:var(--accent);border-radius:50%;
animation:sp 1s linear infinite;vertical-align:-1px;margin-right:6px}@keyframes sp{to{transform:rotate(360deg)}}
.tag.dflt{border-color:var(--ok);color:var(--ok)}.tag.off{border-style:dashed}
button.on.dflt{background:var(--ok);color:var(--accent-ink);border-color:var(--ok)}
.banner{border-left:4px solid var(--med);background:var(--card);border-radius:6px;padding:8px 14px;margin:12px 0}
.banner.bad{border-left-color:var(--hi)}.banner h2{margin:4px 0 6px}.banner p{margin:6px 0}
.bad{color:var(--hi)}.ok{color:var(--ok)}.res h2{margin:22px 0 6px}.res .card b{display:block;margin-bottom:4px}
ul.plain{margin:6px 0;padding-left:20px}ul.plain li{margin:3px 0}.fileline{display:flex;gap:10px;align-items:baseline;flex-wrap:wrap;margin:6px 0}
.fileline .nm{font-weight:600;overflow-wrap:anywhere}.fileline .note{margin:0}
:focus-visible{outline:3px solid var(--focus);outline-offset:2px;border-radius:4px}
main:focus,main:focus-visible,h1:focus,h2:focus,.lesson h1:focus,.wa h1:focus{outline:none}.item:focus{outline:none}.item:focus-visible{outline:3px solid var(--focus);outline-offset:2px}
::placeholder{color:var(--mute);opacity:1}
.sr{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}
.skiplink{position:absolute;left:8px;top:-6em;background:var(--card);border:2px solid var(--focus);padding:6px 12px;border-radius:8px;z-index:20;color:var(--ink)}.skiplink:focus{top:8px}
#conn{position:fixed;left:0;right:0;top:0;z-index:50;display:flex;gap:12px;justify-content:center;align-items:baseline;padding:10px 16px;background:var(--hi, #c0392b);color:#fff;font-size:14px;font-weight:600}#conn button{font:inherit}
#msg{position:sticky;top:var(--hh,49px);z-index:6;margin:0 auto;max-width:min(calc(900px * var(--ui-scale, 1)), 96vw);padding:0 16px}#msg .banner{display:flex;gap:12px;align-items:baseline;margin:8px 0;background:var(--card);box-shadow:0 2px 8px rgba(0,0,0,.15)}#msg .banner span{flex:1;overflow-wrap:anywhere}
kbd{font:12px var(--mono);border:1px solid var(--line2,var(--line));border-bottom-width:2px;border-radius:var(--r2,5px);padding:0 5px;background:var(--bg2,var(--card))}
table.keys td{border-top:0;padding:2px 10px 2px 0}.helpbox{margin:8px 0}
#rvhelp:not([hidden]){position:fixed;top:calc(var(--hh,49px) + 12px);right:12px;width:min(440px,calc(100vw - 24px));max-height:calc(100vh - var(--hh,49px) - 36px);overflow:auto;z-index:25;margin:0;box-shadow:0 10px 30px rgba(0,0,0,.3)}
.filters{display:flex;gap:6px;flex-wrap:wrap;align-items:center;margin:10px 0}.chip{border-radius:99px;padding:3px 12px}.chip.on{background:var(--accent);color:var(--accent-ink);border-color:var(--accent)}
.filters select{flex:0 0 auto;min-width:0;padding:3px 8px}
h2 .cnt,h3 .cnt{font-size:.8rem;font-weight:400}h3.sevhead{font-size:.8rem;text-transform:uppercase;letter-spacing:.05em;margin:18px 0 4px}
h3.sevhead.high{color:var(--hi)}h3.sevhead.medium{color:var(--med)}h3.sevhead.low{color:var(--low)}h3.sevhead.info{color:var(--info)}
details.recslist{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px 18px;margin:22px 0}details.recslist summary{cursor:pointer;font-weight:600}.recsgrid{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:16px;margin-top:14px;align-items:start}.rcard{background:var(--bg);border:1px solid var(--line);border-radius:10px;padding:10px 14px}.rcard.main{border-color:var(--ok,var(--line))}.rcard h4{margin:0 0 8px}.rcard li{display:flex;gap:10px;align-items:flex-start;margin:8px 0}.rcard input{margin-top:3px}details.byhand{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:10px 16px;margin:22px 0}details.byhand summary{cursor:pointer;font-weight:600}
.tag.warnp{border-color:var(--med);color:var(--med)}.tag.heard{border-color:var(--ok);color:var(--ok)}
.ab1{margin:12px 0 0}.abtop{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin:0 0 6px}.ab1 audio{width:100%}
.abbtn.on{background:var(--accent);color:var(--accent-ink);border-color:var(--accent);font-weight:600}
.rvmodal{position:fixed;inset:0;background:rgba(8,10,14,.62);backdrop-filter:blur(4px);-webkit-backdrop-filter:blur(4px);z-index:30;display:flex;align-items:center;justify-content:center;padding:16px}
.rvbox{max-width:760px;width:100%;max-height:85vh;display:flex;flex-direction:column;margin:0}.rvbox h2{margin:0 0 8px}.rvbody{overflow:auto;flex:1;min-height:0}
.tbl{overflow:auto;max-height:42vh;border:1px solid var(--line);border-radius:8px;margin:8px 0}.tbl th{text-align:left;font-size:.8rem;padding:4px 8px;position:sticky;top:0;background:var(--bg2,var(--card))}.tbl td{font-size:.88rem}
.jprog{margin:6px 0 14px}.jprog .big{font-weight:600}
.more{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin:10px 0 18px}.more .note{margin:0}
@media (prefers-reduced-motion:reduce){.spin,header::after,.card::before,header nav button.tab[data-daw],.theme-pop{animation:none}*{scroll-behavior:auto!important;transition:none!important}}
@media (max-width:560px){.ab{grid-template-columns:1fr}.row label{min-width:100%}}
#btnTheme{padding:4px 9px;font-size:.82rem;border-radius:var(--r3,7px)}
.theme-pop{position:fixed;z-index:40;width:224px;max-height:calc(100vh - 76px);overflow-y:auto;padding:10px;background:var(--bg2,var(--card));background:color-mix(in srgb,var(--bg2,var(--card)) 92%,transparent);backdrop-filter:blur(10px);-webkit-backdrop-filter:blur(10px);border:1px solid var(--line2,var(--line));border-radius:10px;box-shadow:inset 0 1px 0 rgba(255,255,255,.05),var(--shadow);color:var(--ink);animation:hx-pop-in 140ms cubic-bezier(.2,.7,.2,1)}
.theme-pop-h{font-size:.72rem;font-weight:700;letter-spacing:.06em;text-transform:uppercase;color:var(--mute);margin:0 0 6px}
.theme-pop-h:not(:first-child){margin-top:10px}
.theme-pop-list{display:flex;flex-direction:column;gap:3px}
.theme-opt{display:flex;align-items:center;justify-content:space-between;width:100%;padding:5px 8px;border:1px solid transparent;border-radius:6px;background:transparent;color:var(--ink);font-size:.86rem;text-align:left;cursor:pointer;box-shadow:none}
.theme-opt:hover{border-color:var(--line2,var(--line));background:var(--bg3,var(--bg2))}
.theme-opt.on{background:var(--acc-bg);border-color:var(--acc);font-weight:600}
.theme-pop-swatches{display:grid;grid-template-columns:repeat(2,1fr);gap:5px}
.scheme-chip{display:inline-flex;align-items:center;gap:6px;padding:5px 8px;border:1px solid var(--line);border-radius:6px;background:var(--bg0,var(--bg));color:var(--ink);font-size:.84rem;cursor:pointer;box-shadow:none}
.scheme-chip.on{background:var(--acc-bg);border-color:var(--acc);font-weight:600}
.scheme-dot{width:10px;height:10px;border-radius:50%;flex:none;border:1px solid rgba(0,0,0,.22)}
</style><link rel="stylesheet" href="/workspace.css"></head><body>
<a class="skiplink" href="#main">Skip to the page</a>
<header><span class="brand"><svg viewBox="0 0 32 32" class="brand-mark" aria-hidden="true"><path d="M16.0 10.2L16.9 10.2L17.9 10.4L18.8 10.6L19.7 11.0L20.4 11.8L21.1 12.4L21.9 13.2L22.2 14.1L22.2 15.2L22.7 16.2L22.8 17.3L22.2 18.2L21.8 19.2L21.6 20.4" fill="none" stroke="#8e3f3f" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/><path d="M21.6 20.4L20.8 21.2L19.7 21.6L18.9 22.5L18.0 23.3L16.7 23.1L15.6 23.1L14.4 23.5L13.2 23.2L12.3 22.3L11.1 21.8L9.9 21.3L9.4 20.1L9.0 18.9L8.1 17.9" fill="none" stroke="#d0837d" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/><path d="M8.1 17.9L7.7 16.6L8.2 15.3L8.2 14.1L8.1 12.6L8.9 11.5L9.9 10.6L10.5 9.3L11.5 8.3L13.0 8.1L14.2 7.7L15.6 6.9L17.0 7.0L18.3 7.7L19.8 7.8" fill="none" stroke="#c99a3a" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/><path d="M19.8 7.8L21.3 8.1L22.2 9.4L23.1 10.5L24.4 11.4L25.1 12.8L25.1 14.4L25.5 15.8L25.9 17.4L25.3 18.9L24.5 20.2L24.2 21.9L23.3 23.2L21.8 23.9L20.5 24.9" fill="none" stroke="#5f8f92" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/><path d="M20.5 24.9L19.2 26.0L17.6 26.2L15.9 26.0L14.2 26.4L12.5 26.3L11.1 25.2L9.7 24.3L8.0 23.6L7.0 22.2L6.4 20.5L5.4 19.1L4.7 17.4L5.0 15.6L5.3 13.9" fill="none" stroke="#6f93ab" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/><path d="M5.3 13.9L5.2 12.0L5.9 10.3L7.3 9.0L8.3 7.5L9.5 6.0L11.3 5.3L13.1 4.9L14.9 4.0L16.8 3.8L18.6 4.5L20.5 4.9L22.5 5.3L24.0 6.6L25.1 8.2" fill="none" stroke="#b07aa1" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/><path d="M25.1 8.2L26.7 9.5L27.8 11.2L28.0 13.2L28.4 15.2L28.9 17.2L28.5 19.2L27.5 21.0L26.9 23.0L25.9 24.9L24.1 26.1L22.4 27.2L20.7 28.6L18.7 29.3L16.5 29.1" fill="none" stroke="#8e3f3f" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/><path d="M16.5 29.1L14.4 29.3L12.2 29.3L10.2 28.3L8.4 27.1L6.4 26.1L4.8 24.5L3.8 22.5L2.8 20.5L2.0 18.4L1.8 16.2L2.0 13.9L2.3 11.6L3.1 9.5L4.3 7.5" fill="none" stroke="#d0837d" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/><circle cx="16" cy="16" r="4.6" fill="#3b2f2b"/><circle cx="16" cy="16" r="3.5" fill="#433733" stroke="#5c504b" stroke-width="0.9"/><circle cx="16" cy="16" r="1.7" fill="#2b221f"/><path d="M15.1 15.6A1.0 1.0 0 0 1 15.8 15.0" fill="none" stroke="#f2eee6" stroke-width="0.8" stroke-linecap="round"/></svg>HypnoMix</span>
<nav aria-label="Main"><button class="tab" data-daw hidden title="DAW: HypnoDAW (Arrangement, Session, Mixer, Review) on the HypnoDAW engine">Studio</button><button class="tab" data-view="home">Songs</button><button class="tab" data-view="create" title="Workshop: make new parts, textures and effects from your own song">Workshop</button><button class="tab" data-view="prefs">Preferences</button>
<button class="tab" data-view="chat">Assistant</button><button class="tab" data-view="wiki">Wiki</button><button class="tab" data-view="teach" title="Teacher: make a song from scratch, step by step, in your DAW">Teacher</button><button class="tab" data-view="live">Live</button><button class="tab" data-view="tools">Tools</button><button class="tab" data-view="job" id="jobtab" hidden>Activity</button><button class="tab" data-setup title="How you work with HypnoMix: AI provider, keys, your DAW, teacher mode">Setup</button></nav>
<button type="button" id="btnTheme" aria-label="Theme and color scheme" aria-haspopup="dialog" aria-expanded="false" title="Theme &amp; color scheme">Theme</button>
<span class="live" id="live" role="status"></span></header>
<div id="msg" role="alert"></div><div id="sr" class="sr" role="status" aria-live="polite"></div>
<main id="main" tabindex="-1"></main>
<script>
try {
  const _th = {dark:1,'session-classic':1,'session-mid-dark':1,midnight:1,forest:1,crimson:1,slate:1,analog:1,psychedelic:1,rainbow:1,light:1,paper:1,'high-contrast':1}, _sc = {amber:1,cyan:1,emerald:1,violet:1,rose:1,cobalt:1}, _sz = {comfortable:1,compact:1,large:1,xlarge:1};
  const t0 = localStorage.getItem('hx_theme') || localStorage.getItem('hx.theme');
  document.documentElement.dataset.theme = _th[t0] ? t0 : 'dark';
  const s0 = localStorage.getItem('hx_scheme');
  document.documentElement.dataset.scheme = _sc[s0] ? s0 : 'amber';
  const sc0 = localStorage.getItem('hx_ui_scale');
  document.documentElement.dataset.scale = _sz[sc0] ? sc0 : 'xlarge';
  const zPct0 = parseFloat(localStorage.getItem('hx.uiZoom') || '');
  if (isFinite(zPct0) && zPct0 >= 70 && zPct0 <= 130) {
    const pct0 = Math.round(zPct0);
    const scNum0 = Math.round(1.5 * (pct0 / 100) * 1000) / 1000;
    document.documentElement.style.setProperty('--ui-scale', String(scNum0));
    document.documentElement.dataset.uiZoom = String(pct0);
  } else {
    const zm0 = parseFloat(localStorage.getItem('hx_ui_zoom') || '');
    if (isFinite(zm0) && zm0 >= 1.05 && zm0 <= 1.95) document.documentElement.style.setProperty('--ui-scale', String(zm0));
    else document.documentElement.dataset.uiZoom = '100';
  }
} catch (e) { document.documentElement.dataset.theme = 'dark'; document.documentElement.dataset.scheme = 'amber'; document.documentElement.dataset.scale = 'xlarge'; }
const TOKEN = "__TOKEN__";
const $ = s => document.querySelector(s);
const esc = s => String(s == null ? '' : s).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
// BEGIN conn
// Whether the app is still there. A fetch that fails outright for more than 3 s means HypnoMix has stopped; a 403 that says
// "open the app's own page" means this page was loaded by an earlier start of the app (each start has its own token).
const CONN = {lostAt: 0, stale: false, timer: null};
function connBanner() {
  const lost = !!CONN.lostAt && Date.now() - CONN.lostAt > 3000;
  const text = CONN.stale ? 'HypnoMix was restarted. Reload this page.' : lost ? 'HypnoMix has stopped. Open the app again, then reload this page.' : '';
  let b = document.getElementById('conn');
  if (!text) { if (b) b.remove(); return; }
  if (!b) { b = document.createElement('div'); b.id = 'conn'; b.setAttribute('role', 'alert'); document.body.appendChild(b); }
  b.innerHTML = '<span>' + esc(text) + '</span>' + (CONN.stale ? '<button type="button" id="connreload">Reload</button>' : '');
}
function connLost() { if (!CONN.lostAt) CONN.lostAt = Date.now(); clearTimeout(CONN.timer); CONN.timer = setTimeout(connBanner, 3100); }
function connUp() { if (CONN.lostAt) { CONN.lostAt = 0; clearTimeout(CONN.timer); connBanner(); } }
document.addEventListener('click', e => { if (e.target.id === 'connreload') location.reload(); });
async function apiJson(p, emptyOk) {
  let r;
  try { r = await p; } catch (e) { if (!(e && e.name === 'AbortError')) connLost(); throw e; }   // a poll we gave up on is not the app stopping
  connUp();
  const j = await r.json().catch(() => null);
  if (!r.ok) {
    if (r.status === 403 && /own page/.test((j && j.error) || '')) { CONN.stale = true; connBanner(); }
    const e = new Error((j && j.error) || r.statusText || 'The request failed (' + r.status + ')');
    e.fromServer = true; e.status = r.status; e.data = j || {}; e.errors = j && j.errors; throw e;
  }
  if (j === null && !emptyOk) throw new Error('HypnoMix sent an answer this page cannot read.');
  return j === null ? {} : j;
}
// A background poll passes ms: an answer that has not come by then is given up, so a stuck ask never holds a connection
// (a browser sends at most six at once to one place) or blocks the next poll for good.
const fetchWithin = (u, ms) => {
  if (!ms || typeof AbortController !== 'function') return fetch(u);
  const ac = new AbortController(), t = setTimeout(() => ac.abort(), ms);
  return fetch(u, {signal: ac.signal}).finally(() => clearTimeout(t));
};
const get = (u, ms) => apiJson(ms ? fetchWithin(u, ms) : fetch(u));
const post = (u, body) => apiJson(fetch(u, {method:'POST', headers:{'Content-Type':'application/json','X-Hypnomix':TOKEN},
  body: JSON.stringify(body || {})}), true);
// END conn
// What the browser remembers for this person (it can come back empty, or refuse: nothing depends on it).
const LS = {
  get(k, d) { try { const v = localStorage.getItem(k); return v == null ? d : JSON.parse(v); } catch (e) { return d; } },
  set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) { /* private window or blocked storage */ } },
};
const DAW_MODE = __DAWMODE__;     // `hypnomix app --daw`: the DAW view is the first page
const NAV_TYPE = (() => { try { const n = performance.getEntriesByType('navigation')[0]; return n ? n.type : ''; } catch (e) { return ''; } })();
// The DAW view is the first page, but a reload (or Back) of this page keeps the person where they were: start() restores hx.nav (a review, a tab).
if (DAW_MODE && !location.hash && NAV_TYPE !== 'reload' && NAV_TYPE !== 'back_forward') location.replace('/daw/');
const FORM0 = {source:'', mix:'', key:'', like:'', deep:false, devices:true};
const saved = LS.get('hx.form', {});
let S = {view:'home', state:null, form:Object.assign({}, FORM0, ['source', 'mix', 'key', 'like'].reduce((o, k) => (typeof saved[k] === 'string' ? Object.assign(o, {[k]: saved[k]}) : o), {}),
    {deep: !!saved.deep, devices: saved.devices !== false}), review:null, logAt:0, logLines:[], tool:null,
  outName:{}, histOpen:false, hist:null, result:null, jobInfo:null, commands:[], cmdRev:''};
const saveForm = () => LS.set('hx.form', S.form);
// A pasted path loses the quotes a file manager's "copy as path" puts round it (and a file:// start): the server does the same, so either alone is enough.
const barePath = v => {
  let s = String(v == null ? '' : v).trim();
  const pairs = {'"': '"', "'": "'", '“': '”', '‘': '’'};
  if (s.length >= 2 && pairs[s[0]] === s[s.length - 1]) s = s.slice(1, -1).trim();
  if (/^file:\/\//i.test(s)) {
    let rest = s.slice(7);
    const low = rest.toLowerCase();
    if (low === 'localhost' || low.startsWith('localhost/') || low.startsWith('localhost\\')) {
      rest = rest.slice(9) || '/';
    } else if (rest.startsWith('//') || rest.startsWith('\\\\')) {
      rest = '//' + rest.replace(/^[/\\]+/, '');
    } else if (!rest.startsWith('/') && !rest.startsWith('\\') && !/^[A-Za-z](?::|%3[Aa])(?:[\\/]|$)/.test(rest) && rest) {
      rest = '//' + rest;
    }
    s = rest.replace(/(?:%[0-9a-fA-F]{2})+/g, m => { try { return decodeURIComponent(m); } catch (_) { return m; } });
    if (/^[/\\][A-Za-z]:(?:[\\/]|$)/.test(s)) s = s.slice(1);
  }
  return s;
};
// An error or a notice is shown in the page, where a screen reader reads it too: never in a pop-up that takes the page away.
// kind: 'ok' (a notice that goes by itself), 'hint' (something to do or fill in: no "Report this", it is not a fault), or none (an error).
function showMsg(text, kind) {
  const m = document.getElementById('msg'); if (!m) return;
  const err = kind !== 'ok' && kind !== 'hint';
  m.innerHTML = text ? `<div class="banner${err ? ' bad' : ''}"><span>${esc(text)}</span>${err ? '<button type="button" data-report="msg">Report this</button>' : ''}<button type="button" id="msgx" aria-label="Dismiss this message">Dismiss</button></div>` : '';
  if (text && kind === 'ok') setTimeout(() => { if (m.textContent.includes(text)) m.innerHTML = ''; }, 6000);
}
window.alert = t => showMsg(t);
const errKind = err => (err && err.fromServer && err.status >= 400 && err.status < 500 ? 'hint' : undefined);   // the server turned the input down (a path not found, a missing answer): a hint, not a fault
document.addEventListener('click', e => { if (e.target.closest('#msgx')) showMsg(''); });

__OVJS__
function go(view, extra) {
  Object.assign(S, extra || {}); S.view = view; saveNav(); showMsg('');
  // Each tab has its own address (#prefs, #store …), so a reload stays on it and Back returns to the tab before. A tool's
  // or an article's own address (#tools/<cmd>, #wiki/<id>) stays while that tab is open.
  const h = location.hash, deep = (h.startsWith('#tools/') && view === 'tools' && S.tool) || (h.startsWith('#wiki/') && view === 'wiki');
  // Without the DAW the address with no tab is the workspace (the chat), so Songs carries its own.
  const want = !['home', 'prefs', 'chat', 'wiki', 'teach', 'live', 'tools', 'store', 'create'].includes(view) && !(view === 'listening' && !DAW_MODE)
    || (view === 'chat' && !DAW_MODE && h !== '#chat') ? '' : '#' + view;
  if (!deep && h !== want) { try { history.pushState(null, '', location.pathname + location.search + want); } catch (e) {} }
  render(); window.scrollTo(0, 0);
}      // a notice belongs to the screen that raised it
// Keep the keyboard where it was when a screen is drawn again: the control that had focus gets it back (same id, else same data- attribute).
function focusKey(root) {
  const a = document.activeElement;
  if (!a || a === document.body || !root || !root.contains(a)) return null;
  if (a.id) return '#' + CSS.escape(a.id);
  const at = [...a.attributes].find(x => x.name.startsWith('data-') && x.value !== '');
  return at ? '[' + at.name + '="' + CSS.escape(at.value) + '"]' : null;
}
function restoreFocus(root, key) {
  if (!key || !root || (document.activeElement && document.activeElement !== document.body)) return false;
  const el = root.querySelector(key);
  if (el && el.focus) { el.focus({preventScroll: true}); return true; }
  return false;
}
// Where the person was, so a refresh reopens the same tab and the same review (a job or a result is not reopened).
function saveNav() { LS.set('hx.nav', {view: ['job', 'result'].includes(S.view) ? 'home' : S.view, dir: S.view === 'review' && S.review ? S.review.dir : ''}); }
document.addEventListener('click', e => { const t = e.target.closest('button[data-view]'); if (t) go(t.dataset.view, t.dataset.view === 'tools' && t.classList.contains('tab') ? {tool: null} : undefined); });   // the Tools tab opens the list of tools, not the last one
document.addEventListener('click', e => { if (e.target.closest('button.tab[data-daw]')) location.href = '/daw/'; });   // the nav tab only: Setup's DAW choices are buttons with data-daw too
// The Studio tab is shown only when there is an engine to drive: `hypnomix app --daw`, an engine program found, or a window attached.
function updateStudioBanner(st) {
  const host = $('#studioAddonBanner');
  if (!host) return;
  const ad = (st && st.addon) || {};
  const hasEngine = !!(DAW_MODE || (st && (st.daw_mode || st.binary || st.mode || st.connected)));
  if (hasEngine || !ad.available || st.studio_supported === false) {
    host.hidden = true;
    host.innerHTML = '';
    return;
  }
  host.hidden = false;
  const busy = ad.busy;
  host.innerHTML = `<div class="prefs"><span><b>HypnoDAW</b> (built-in DAW add-on${ad.size_text ? ' · ' + esc(ad.size_text) : ''}${ad.beta ? ' · beta' : ''}) is ready to add.${busy ? ' Downloading now — see Setup for progress.' : ' Click to download and unlock the Studio tab.'}</span> <button type="button" data-setup="1">${busy ? 'View progress…' : 'Add HypnoDAW…'}</button></div>`;
}
async function dawTab() {
  try {
    const st = await get('/api/daw/state');
    S.dawState = st;
    const b = $('button.tab[data-daw]');
    if (b) b.hidden = (st.studio_supported === false) || !(DAW_MODE || st.daw_mode || st.binary || st.mode || st.connected);
    updateStudioBanner(st);
  } catch (e) { /* no answer: the tab stays as it was */ }
}
dawTab(); setInterval(dawTab, 15000);
async function openTool(cmd, push) {
  S.view = 'tools'; S.tool = cmd; S.toolArgs = ''; S.toolHelp = ''; saveNav(); showMsg('');
  if (push) { try { history.pushState(null, '', '#tools/' + encodeURIComponent(cmd)); } catch (e) {} }
  render(); window.scrollTo(0, 0);
  try {
    const h = await get('/api/help?cmd=' + encodeURIComponent(cmd));
    if (S.view === 'tools' && S.tool === cmd) { S.toolHelp = h.help || h.error || 'No help for this command.'; render(); }
  } catch (e) { /* help stays as is */ }
}
// A link to a tab (/#prefs, /#teach, /#setup, /#tools/<cmd> …), from the Studio screen's bar or a bookmark, opens that tab.
function fromHash() {
  const v = location.hash.slice(1);
  if (!v) {
    if (S.view === 'tools' && S.tool) { S.tool = null; render(); }
    return;
  }
  if (v.startsWith('tools/')) {
    const cmd = decodeURIComponent(v.slice(6));
    if (cmd) { openTool(cmd, false); return; }
  }
  if (v.startsWith('wiki/')) {
    const id = decodeURIComponent(v.slice(5));
    if (id && typeof wikiOpen === 'function') { if (S.view !== 'wiki' || W.id !== id) wikiOpen(id, true); return; }   // Back already drew it (popstate comes first)
    if (id) { go('wiki'); return; }
  }
  if (v === 'setup') {
    const b = document.querySelector('button.tab[data-setup]'); if (b) b.click();
    try { history.replaceState(null, '', location.pathname + location.search); } catch (e) { /* the address stays */ }
  }
  else if (['home', 'prefs', 'chat', 'wiki', 'teach', 'live', 'tools', 'store', 'create'].includes(v) || (v === 'listening' && !DAW_MODE)) go(v, v === 'tools' ? {tool: null} : undefined);   // go() keeps the tab's address
}
window.addEventListener('hashchange', fromHash);
// Back to the page's first address (no tab named): Home, or the workspace in the app without the DAW
window.addEventListener('popstate', () => {
  if (location.hash) return;
  if (!DAW_MODE) { if (['home', 'listening', 'prefs', 'wiki', 'teach', 'live', 'tools', 'store', 'create'].includes(S.view)) go('chat'); return; }
  if (S.view !== 'home' && ['prefs', 'chat', 'wiki', 'teach', 'live', 'tools', 'store'].includes(S.view)) go('home');
});

// The state is asked again every second or so. It says its `rev`; asked with it, an unchanged state costs a few bytes (no song rows again), and the asking slows down while nothing happens.
const POLL_MS = 20000;                                       // the longest a background poll waits for its answer
let quiet = 0;                                              // asks in a row that found nothing new
// Surface which Live transport is connected: LiveOSCQuery (port 7120) vs AbletonOSC (port 11000), or the Live device.
function liveTransportInfo(state, probe) {
  const st = state || {}, pr = probe || {};
  const raw = String(st.live_transport || st.liveTransport || pr.live_transport || pr.transport || '').trim().toLowerCase();
  const isOq = raw === 'oscquery' || raw === 'liveoscquery' || !!(st.live_oscquery || st.oscquery || pr.live_oscquery || pr.oscquery);
  const isOsc = raw === 'abletonosc' || raw === 'osc' || !!(st.live_abletonosc || pr.live_abletonosc);
  if (isOq) {
    const port = Number(st.live_port || pr.live_port) || 7120;
    return { kind: 'oscquery', port, label: 'LiveOSCQuery (port ' + port + ')' };
  }
  if (isOsc) {
    const port = Number(st.live_port || pr.live_port) || 11000;
    return { kind: 'abletonosc', port, label: 'AbletonOSC (port ' + port + ')' };
  }
  if (st.live) return { kind: 'device', port: null, label: 'Live device' };
  return { kind: 'none', port: null, label: '' };
}
function liveStatusText(state, noLive, probe) {
  const info = liveTransportInfo(state, probe);
  if (info.kind === 'oscquery' || info.kind === 'abletonosc') {
    return '<b aria-hidden="true">●</b> Live connected · ' + esc(info.label);
  }
  if (info.kind === 'device') return '<b aria-hidden="true">●</b> Live device connected';
  return noLive ? '' : 'Live device not connected';
}
async function refresh() {
  try {
    const r = await get('/api/state' + (S.state && S.stateRev ? '?rev=' + encodeURIComponent(S.stateRev) : ''), POLL_MS);
    if (r.same && S.state) quiet++; else { S.state = r; S.stateRev = r.rev || ''; quiet = 0; }
  } catch (e) { return; }
  if (S.state.commands_rev !== S.cmdRev) {                      // the command list is sent once, and again only if it changed
    S.cmdRev = S.state.commands_rev;
    get('/api/commands').then(r => { S.commands = r.commands || []; if (S.view === 'tools') render(); }).catch(() => { S.cmdRev = ''; });
  }
  // the Live pill is for a person who uses Live: a REAPER or HypnoDAW song on screen (or that DAW chosen in Setup) never sees "Live device not connected"
  const rk = S.view === 'review' && S.review ? S.review.kind : '', noLive = rk ? (rk === 'rpp' || rk === 'ardour') : ['reaper', 'ardour', 'other'].includes(S.state.daw);
  const lv = $('#live'), lt = liveStatusText(S.state, noLive, S.probe);
  if (lv.dataset.t !== lt) { lv.dataset.t = lt; lv.innerHTML = lt; lv.hidden = !lt; }            // only when it changes: a screen reader is not told every second
  syncLiveBanner();
  $('#jobtab').hidden = S.state.job.status === 'idle';
  document.querySelectorAll('button.tab').forEach(b => b.classList.toggle('on', b.dataset.view === S.view || (S.view === 'review' && b.dataset.view === 'home')));
}

// ---------------------------------------------------------------- home
const KIND_WORD = {als:'Live set', rpp:'REAPER project', ardour:'HypnoDAW session', folder:'folder of recordings', file:'audio file'};
const AUDIO_FILE_RE = /\.(wav|wave|bwf|aif|aiff|aifc|flac|mp3|ogg|oga|caf|w64|rf64|m4a|m4b|m4p|aac|opus|wma|alac|mp4|mov|webm|amr|ac3|wv|ape|mpc|mka)$/i;
function songCard(s) {
  const tags = [];
  if (s.damaged) tags.push(`<span class="tag prot">${s.damaged === 'decisions.json' ? "this song's decisions file is damaged" : "this scan's results file is damaged"}</span>`);
  if (s.incomplete) tags.push(`<span class="tag">${s.running ? 'scanning now…' : 'the scan did not finish'}</span>`);
  if (s.stale) tags.push('<span class="tag prot">saved after the scan</span>');
  if (s.source_missing) tags.push('<span class="tag prot">original not found</span>');
  const counts = s.incomplete ? '' : `${s.findings} to review${s.by_hand ? ' · ' + s.by_hand + ' by hand' : ''} · ${s.decided} decided · ${s.approved} approved${s.on_default ? ' · ' + s.on_default + ' on by default' : ''}${s.applied ? ' · applied' : ''} · `;
  return `<div class="card song"><div class="name">${esc(s.name)} ${tags.join(' ')}
    <div class="note">${esc(KIND_WORD[s.kind] || '')}${s.same_name && s.parent ? ' in ' + esc(s.parent) : ''}</div></div>
    <span class="note">${counts}${esc(s.when)}</span>
    <span class="btns">${s.incomplete ? '' : `<button data-open="${esc(s.dir)}">Open review</button>`}${s.can_rescan && !s.running ? ` <button data-rescan="${esc(s.dir)}" data-kind="${esc(s.kind)}" title="Run the scan again on the song as it is now">Re-scan</button>` : ''}</span></div>`;
}
function homeView() {
  const st = S.state, f = S.form, ch = st.chooser !== false;        // false when no system chooser can open here (no PowerShell on Windows, no tkinter elsewhere): the Path boxes do the job
  const songs =st.scans.map(songCard).join('') || `<p class="note">No songs yet.</p>${st.demo ? '<p><button data-demo="1">Try it on a demo song</button> <span class="note">makes a short song with problems planted in it, then scans it: nothing of yours is touched</span></p>' : ''}`;
  return `<h1>First pass on a song</h1>
  <p class="sub">Every check runs at once. Nothing is changed. You then hear each proposed fix and decide.</p>
  <div id="studioAddonBanner" hidden></div>
  ${st.unanswered ? `<div class="prefs">${st.unanswered} preference question(s) not answered yet. <button data-view="prefs">Answer them</button> so the review starts from how you work.</div>` : ''}
  <div class="card firstpass-drop" id="firstpass">
    <div class="drop-banner" aria-hidden="true">Drop any audio file, DAW project, or folder here</div>
    <div class="row"><label>Song</label><span class="path">${esc(f.source) || 'a Live set (.als), REAPER project (.rpp), HypnoDAW session (.ardour), a folder of stems, or any audio file (.wav, .m4a, .mp3, .flac, .aiff, .aac, .ogg, .opus, etc.)'}</span>
      ${ch ? '<button data-pick="source:song">Choose project…</button><button data-pick="source:audio">Choose audio file…</button><button data-pick="source:folder">Choose folder…</button>' : ''}</div>
    <div class="row"><label for="src">Path</label><input type="text" id="src" placeholder="paste a path, or drop any audio file or project onto this card" value="${esc(f.source)}"></div>
    <div class="row"><label for="mixp">Bounce of the mix <span class="note">(optional)</span></label><input type="text" id="mixp" data-form="mix" placeholder="paste its path: adds loudness, release checks and the key" value="${esc(f.mix)}">${ch ? '<button data-pick="mix:audio">Choose…</button>' : ''}${f.mix ? '<button data-clear="mix">Clear</button>' : ''}</div>
    <div class="row"><label for="likep">A song you love <span class="note">(optional)</span></label><input type="text" id="likep" data-form="like" placeholder="paste its path: compare tone, dynamics and width with it" value="${esc(f.like)}">${ch ? '<button data-pick="like:audio">Choose…</button>' : ''}${f.like ? '<button data-clear="like">Clear</button>' : ''}</div>
    <div class="row"><label for="key">Key <span class="note">(optional)</span></label><input type="text" id="key" placeholder='e.g. F# major: needed before any vocal tuning is applied' value="${esc(f.key)}"></div>
    <div class="row"><label for="quick_mix">Quick Mix / Master</label><input type="checkbox" id="quick_mix" ${f.quick_mix ? 'checked' : ''}> <span class="note">Skip slow review &amp; repair checks (pitch, timing, clicks, breaths) and jump straight to mixing &amp; mastering fixes</span></div>
    <div class="row"><label for="deep">Deep scan</label><input type="checkbox" id="deep" ${f.deep ? 'checked' : ''}> <span class="note">Also render every track to check frequency clashes and mic phase (slower)</span></div>
    ${(() => {
      const src = (f.source || '').trim();
      const isLive = /\.als$/i.test(src), isReaper = /\.rpp$/i.test(src);
      const isStudio = /\.ardour$/i.test(src) || (Boolean(src) && !/\.[a-z0-9]{2,5}$/i.test(src));
      if (!isLive && !isReaper && !isStudio) return '';
      const lbl = isReaper ? 'REAPER plug-ins' : isLive ? 'Live devices' : 'HypnoDAW plug-ins';
      const note = isReaper ? 'project with the HypnoMix plug-ins (a probe on every track, HypnoMix Main on the master)'
        : isLive ? 'set with the HypnoMix devices on every track (probes, the review device, HypnomixMain on Main)'
        : 'session with the HypnoMix default plug-ins on every track and Main (ACE EQ, ACE Compressor, HypnoMix Limiter)';
      return `<div class="row"><label for="devices">${lbl}</label><input type="checkbox" id="devices" ${f.devices ? 'checked' : ''}> <span class="note">also write a copy of the ${note}, next to yours</span></div>`;
    })()}
    <div class="row"><button class="primary" id="scan">Start the first pass</button>
      <span class="note">Read-only. Close nothing: your project is not touched (only your saved list of installed plug-ins is refreshed)${(/\.(als|rpp|ardour)$/i.test(f.source || '') || (Boolean((f.source || '').trim()) && !/\.[a-z0-9]{2,5}$/i.test((f.source || '').trim()))) && f.devices ? ' (the devices go into a new copy)' : ''}. A song you scanned before is scanned again in its own folder.</span></div>
  </div>
  <h2>Your songs</h2>${songs}
  <p class="note">Kept in ${esc(st.home)}</p>`;
}

// ---------------------------------------------------------------- activity
function fileLines(files) {
  return (files || []).map(f => `<div class="fileline"><span class="nm">${esc(f.name)}</span><span class="note">in ${esc(f.folder)}${f.what ? ' · ' + esc(f.what) : ''}</span><button data-reveal="${esc(f.path)}">Show in folder</button></div>`).join('');
}
function secWords(n) { if (n < 1) return 'under a second'; n = Math.max(0, Math.round(n)); return n < 90 ? n + ' s' : Math.floor(n / 60) + ' min' + (n % 60 ? ' ' + (n % 60) + ' s' : ''); }
// How far a running job has got, in the command's own counts: never a percentage, and an estimate only from a past run's times.
function progressHTML(p) {
  if (!p) return '';
  const left = (p.eta != null && !p.over) ? ` · about ${secWords(p.eta)} left (last time it took ${secWords(p.last_total)})`
    : (p.eta != null && p.over) ? ` · taking longer than last time (${secWords(p.last_total)})` : '';
  if (p.kind === 'scan') {
    const names = (p.pending || []).map(g => esc(g) + (p.last && p.last[g] != null ? ` (last time ${secWords(p.last[g])})` : ''));
    const first = p.eta == null && p.total ? ' · no estimate: there is no earlier scan of this song to compare with' : '';
    return `<div class="big">${p.total != null ? `${p.done} of ${p.total} checks done` : 'Starting the checks'} · ${secWords(p.elapsed)} so far${left}${first}</div>
      ${names.length ? `<div class="note">Still running: ${names.join(', ')}</div>` : ''}`;
  }
  if (p.kind === 'ab') return `<div class="big">Building the before / after clips: ${p.done} step${p.done === 1 ? '' : 's'} so far · ${secWords(p.elapsed)} so far${left}</div>`;
  if (p.kind === 'abset') {
    const est = p.eta != null ? ` · about ${secWords(p.eta)} left` : '';
    return `<div class="big">${p.total != null ? `${p.done} of ${p.total} fixes built` : 'Building fixes'} · ${secWords(p.elapsed)} so far${est}</div>`;
  }
  if (p.kind === 'fix') return `<div class="big">${p.total && p.done <= p.total ? `${p.done} of ${p.total} tools done` : `${p.done} step${p.done === 1 ? '' : 's'} done`} · ${secWords(p.elapsed)} so far</div>`;
  return `<div class="big">${secWords(p.since_start)} so far</div>`;
}
function jobView() {
  const j = S.state.job, info = S.jobInfo && S.jobInfo.id === j.id ? S.jobInfo : {};
  const running = j.status === 'running';
  const sub = running ? `<span class="spin" aria-hidden="true"></span>${esc(j.step)}…` : j.status === 'done' ? 'Finished.' : j.status === 'failed' ? (info.stopped ? 'Stopped: you pressed Stop.' : 'Stopped with an error.') : '';
  const why = !running && j.status === 'failed' && info.reason && !info.stopped ? `<div class="banner bad"><b>Why it stopped:</b> ${esc(info.reason)}<br><span class="note">The last lines of the log are below.</span> <button type="button" data-report="job">Report this</button></div>` : '';
  const files = !running && info.files && info.files.length ? `<h2>Files made</h2>${fileLines(info.files)}` : '';
  const text = !running && info.text ? `<h2>The handoff list</h2><pre>${esc(info.text)}</pre>` : '';
  const back = !running && j.dir && j.has_review ? `<button class="primary" data-open="${esc(j.dir)}">${['fix', 'undo', 'handoff'].includes(j.kind) ? 'Back to the review' : 'Open the review'}</button>` : '';
  return `<h1>${esc(j.title || 'Activity')}</h1>
  <p class="sub" id="jobsub" role="status" aria-live="polite">${sub}</p><div class="jprog" id="jobprog" role="status" aria-live="polite">${running ? progressHTML(S.progress) : ''}</div>${why}
  <div class="row">${running ? '<button id="stop">Stop</button>' : ''}${back}</div>${files}${text}
  <pre id="log" role="log" aria-label="What the command printed" aria-live="off" tabindex="0">${esc(S.logLines.join('\n'))}</pre>`;
}
async function pollJob() {
  if (!S.state || S.state.job.status === 'idle') return;
  const sj = S.state.job;
  if (sj.status !== 'running' && S.lastStatus !== 'running' && S.jobId === sj.id && S.jobInfo && S.jobInfo.id === sj.id) return;   // a job that ended and was already taken: nothing more to ask
  const j = await get('/api/job?since=' + S.logAt, POLL_MS);
  if (j.id !== S.jobId) { S.jobId = j.id; S.logLines = []; S.logAt = 0; return; }
  S.progress = j.progress;
  const pe = $('#jobprog'); if (pe && j.status === 'running') { const h = progressHTML(j.progress); if (pe.dataset.h !== h) { pe.dataset.h = h; pe.innerHTML = h; } }
  if (j.skipped) S.logLines.push(`… ${j.skipped} older line${j.skipped === 1 ? '' : 's'} of the output left out: the log keeps the newest ${j.keeps || 4000} …`);   // a long job: the oldest lines go, the newest never do
  if (j.log.length) { S.logLines.push(...j.log); S.logAt = j.total; const el = $('#log'); if (el) { el.textContent = S.logLines.join('\n'); el.scrollTop = el.scrollHeight; } }
  if (j.status !== 'running' && (!S.jobInfo || S.jobInfo.id !== j.id) && S.lastStatus !== 'running') {   // a job that ended before this page looked: take its reason from the app
    S.jobInfo = j; if (S.view === 'job') render();
  }
  if (S.lastStatus === 'running' && j.status !== 'running') {
    S.jobInfo = j;
    await refresh();
    if (S.view === 'job') {
      if (j.kind === 'fix' && j.dir) await showResult(j.dir);
      else if (j.status === 'done' && j.dir && !['tool', 'handoff', 'undo'].includes(j.kind)) openReview(j.dir).catch(e => { showMsg(e.message); render(); });
      else render();
    }
  }
  S.lastStatus = j.status;
}
function startJob() { S.logLines = []; S.logAt = 0; S.lastStatus = 'running'; S.jobInfo = null; return refresh().then(() => go('job')); }

// ---------------------------------------------------------------- what an apply did
async function showResult(dir) { S.result = await get('/api/fix/result?dir=' + encodeURIComponent(dir)); go('result'); }
function logHTML(run) {
  if (!run) return '<p class="note">Nothing has been applied for this song yet.</p>';
  const by = g => run.sections.filter(x => x.group === g);
  const block = (h, secs, cls) => secs.length ? `<h2 class="${cls || ''}">${h}</h2>` + secs.map(x => `<div class="card"><b>${esc(x.title)}</b><pre class="fix">${x.lines.map(l => l.bad ? `<span class="bad">${esc(l.t)}</span>` : esc(l.t)).join('\n')}</pre></div>`).join('') : '';
  return (run.intro.length ? `<p class="note">${esc(run.intro.join(' · '))}</p>` : '') + block('What was applied', by('applied'))
    + block('Also applied because they are on by default', by('default')) + block('What was NOT applied, and why', by('not_applied'))
    + block('FAILED', by('failed'), 'bad') + (run.history ? `<p class="note">${esc(run.history)}</p>` : '');
}
function resultView() {
  const r = S.result, bad = r.status === 'failed', part = bad && !r.wrote_nothing, u = r.wrote_nothing ? null : r.undo;     // part: it stopped, but a new file was written first
  const head = part ? `<h1>Applied in part: ${esc(r.name)}</h1>` : bad ? `<h1>Apply stopped: ${esc(r.name)}</h1>` : r.wrote_nothing ? `<h1>Nothing applied: ${esc(r.name)}</h1>` : `<h1>Applied: ${esc(r.name)}</h1>`;
  const why = bad ? `<div class="banner bad"><h2>${r.stopped ? 'You stopped it' : part ? 'Some steps did not run' : 'It could not finish'}</h2>${r.reason ? `<p>${esc(r.reason)}</p>` : ''}
    ${r.tail && r.tail.length ? `<details><summary class="note">The last lines it printed</summary><pre class="fix">${esc(r.tail.join('\n'))}</pre></details>` : ''}<p class="note">${part ? 'The new file below has the steps that did run.' : 'Nothing was written.'} Your original was not changed. <button type="button" data-report="job">Report this</button></p></div>` : '';
  const nothing = r.wrote_nothing && !bad ? `<div class="banner"><b>Nothing was written.</b> ${r.note ? esc(r.note) + '.' : 'None of the approved fixes could be applied.'} Your original was not changed. The log below says what happened to each item.</div>` : '';
  const files = r.wrote_nothing ? '' : r.files.length ? `<h2>${r.files.length === 1 ? 'The new file' : 'The new files'}</h2>${fileLines(r.files)}`
    : (!bad ? `<h2>New files</h2><p class="note">${r.kind === 'folder' ? 'Repaired copies are in this scan\'s "fixed" folder.' : 'No new project file was written.'}</p>${r.kind === 'folder' ? `<button data-reveal="${esc(r.dir)}/fixed">Show the fixed folder</button>` : ''}` : '');
  const listen = r.listen.length && !r.wrote_nothing ? `<h2>Listen at these spots</h2><p class="note">HypnoMix re-checked what it changed; only you can hear it. Open the new project and A/B each spot against the original.</p>
    <ul class="plain">${r.listen.map(x => `<li><b>${esc(x.track)}</b>${x.where ? ' at <span class="where">' + esc(x.where) + '</span>' : ''}${x.what ? ': ' + esc(x.what) : ''}</li>`).join('')}</ul>` : '';
  const undo = u && u.can_undo ? `<button data-undo="${u.n}" data-undoname="${esc(u.undo_name)}" data-undowhere="${esc(u.undo_where || '')}">Undo this</button>`
    : (u ? `<p class="note">${esc(u.why_not)}</p>` : '');
  return `<div class="res">${head}${why}${nothing}${files}${r.default_ids.length ? `<p class="note">These steps were on by default in this run: ${esc(r.default_ids.join(', '))}.</p>` : ''}
  <div class="row"><button class="primary" data-open="${esc(r.dir)}">Open the review again</button>${u && u.can_undo ? undo : ''}<button data-handoff="${esc(r.dir)}">Make the handoff list</button></div>
  ${u && !u.can_undo ? undo : ''}${listen}${logHTML(r.run)}</div>`;
}

// ---------------------------------------------------------------- review (the screen itself is review.js)
async function openReview(dir) {
  const r = await get('/api/review?dir=' + encodeURIComponent(dir));
  if (!r || r.error) throw new Error((r && r.error) || 'that review could not be opened');      // a scan that is gone (the browser remembered it) is not a review
  S.review = r; S.histOpen = false; S.hist = null; S.rvScroll = true; go('review'); }

// ---------------------------------------------------------------- preferences & UI size
const UI_ZOOMS = [
  {pct:70,  name:'70%'},
  {pct:80,  name:'80%'},
  {pct:90,  name:'90%'},
  {pct:100, name:'100% (Default)'},
  {pct:110, name:'110%'},
  {pct:120, name:'120%'},
  {pct:130, name:'130%'},
];
const UI_SCALES = [
  {key:'xlarge',name:'100% (Default)',pct:100},
  {key:'large',name:'Large',pct:87},
  {key:'comfortable',name:'Comfortable',pct:77},
  {key:'compact',name:'Compact',pct:67},
];
function zoomPref() {
  try {
    const raw = parseFloat(localStorage.getItem('hx.uiZoom') || '');
    if (isFinite(raw) && raw >= 70 && raw <= 130) return Math.round(raw);
  } catch (e) {}
  return 100;
}
function scalePref() { return String(zoomPref()); }
function syncScalePref(s) {
  const sel = $('#pf-scale');
  if (!sel) return;
  const pct = isFinite(Number(s)) ? Math.round(Math.max(70, Math.min(130, Number(s)))) : zoomPref();
  const nearest = UI_ZOOMS.reduce((a, b) => Math.abs(b.pct - pct) < Math.abs(a.pct - pct) ? b : a, UI_ZOOMS[3]);
  sel.value = String(nearest.pct);
}
function setScale(s) {
  let pct = Number(s);
  if (!isFinite(pct) || pct < 70 || pct > 130) {
    const legacyEntry = UI_SCALES.find(x => x.key === s);
    if (legacyEntry && s !== 'xlarge') {
      try { localStorage.setItem('hx_ui_scale', legacyEntry.key); localStorage.removeItem('hx_ui_zoom'); localStorage.removeItem('hx.uiZoom'); } catch (e) {}
      document.documentElement.dataset.scale = legacyEntry.key;
      document.documentElement.style.removeProperty('--ui-scale');
      syncScalePref(legacyEntry.pct);
      headerHeight();
      return;
    }
    pct = 100;
  }
  pct = Math.round(Math.max(70, Math.min(130, pct)));
  const scNum = Math.round(1.5 * (pct / 100) * 1000) / 1000;
  try {
    localStorage.setItem('hx.uiZoom', String(pct));
    if (pct === 100) localStorage.setItem('hx_ui_scale', 'xlarge');
    localStorage.removeItem('hx_ui_zoom');
  } catch (e) {}
  document.documentElement.dataset.scale = pct === 100 ? 'xlarge' : '';
  document.documentElement.dataset.uiZoom = String(pct);
  document.documentElement.style.setProperty('--ui-scale', String(scNum));
  syncScalePref(pct);
  headerHeight();
}
syncScalePref(scalePref());
document.addEventListener('keydown', e => {
  if (e._hxZoomDone) return;
  const mod = e.metaKey || e.ctrlKey;
  if (!mod || e.altKey) return;
  if (e.key === '=' || e.key === '+' || e.key === '-' || e.key === '_' || e.key === '0') {
    e._hxZoomDone = true;
    e.preventDefault();
    const next = e.key === '0' ? 100 : Math.max(70, Math.min(130, zoomPref() + (e.key === '-' || e.key === '_' ? -10 : 10)));
    setScale(next);
  }
});
window.addEventListener('storage', e => {
  if (e.key === 'hx.uiZoom') {
    const raw = e.newValue != null ? parseFloat(e.newValue) : NaN;
    const pct = (isFinite(raw) && raw >= 70 && raw <= 130) ? Math.round(raw) : 100;
    const scNum = Math.round(1.5 * (pct / 100) * 1000) / 1000;
    document.documentElement.dataset.scale = pct === 100 ? 'xlarge' : '';
    document.documentElement.dataset.uiZoom = String(pct);
    document.documentElement.style.setProperty('--ui-scale', String(scNum));
    syncScalePref(pct);
    headerHeight();
  } else if (e.key === 'hx_ui_scale') {
    const v = UI_SCALES.some(x => x.key === e.newValue) ? e.newValue : 'xlarge';
    document.documentElement.dataset.scale = v;
    document.documentElement.style.removeProperty('--ui-scale');
    syncScalePref(zoomPref());
    headerHeight();
  } else if (e.key === 'hx_ui_zoom') {
    const zn = e.newValue != null ? parseFloat(e.newValue) : NaN;
    if (isFinite(zn) && zn >= 1.05 && zn <= 1.95) document.documentElement.style.setProperty('--ui-scale', String(zn));
    else document.documentElement.style.removeProperty('--ui-scale');
    headerHeight();
  }
});
// ---------------------------------------------------------------- preferences & theme/color scheme
const THEMES = [
  {id:'dark', label:'Studio Dark', bg:'#0f1217'}, {id:'midnight', label:'Deep Midnight', bg:'#0b0e14'}, {id:'slate', label:'Cool Slate', bg:'#16191d'},
  {id:'light', label:'Daylight', bg:'#f6f4ef'}, {id:'paper', label:'Warm Paper', bg:'#fbf7ee'},
  // the rest of HypnoDAW's themes, by the names it gives them: a theme picked there is the theme here too
  {id:'high-contrast', label:'High Contrast', bg:'#000000'}, {id:'session-classic', label:'Ableton Classic (Gray)', bg:'#a4a4a4'},
  {id:'session-mid-dark', label:'Ableton Dark (Mid-Gray)', bg:'#424242'}, {id:'forest', label:'Emerald Studio', bg:'#0f2a1f'},
  {id:'crimson', label:'Obsidian Crimson', bg:'#281018'}, {id:'analog', label:'Analog Console (Wood)', bg:'#302015'},
  {id:'psychedelic', label:'Psychedelic Future', bg:'#160738'}, {id:'rainbow', label:'Maximum Rainbow', bg:'#16161f'},
];
const SCHEMES = [
  {id:'amber', label:'Amber', swatch:'#f5a623'}, {id:'cyan', label:'Cyan', swatch:'#5cc8d8'},
  {id:'emerald', label:'Emerald', swatch:'#5bc98c'}, {id:'violet', label:'Violet', swatch:'#b098f0'},
  {id:'rose', label:'Rose', swatch:'#f07b94'}, {id:'cobalt', label:'Cobalt', swatch:'#6fa3f5'},
];
const _TH_OK = new Set(THEMES.map(x => x.id)), _SC_OK = new Set(SCHEMES.map(x => x.id));
function themePref() { try { const t = localStorage.getItem('hx_theme') || localStorage.getItem('hx.theme'); return _TH_OK.has(t) ? t : ''; } catch (e) { return ''; } }
function schemePref() { try { const s = localStorage.getItem('hx_scheme'); return _SC_OK.has(s) ? s : 'amber'; } catch (e) { return 'amber'; } }
let _themePop = null;
function _syncThemePop() {
  if (!_themePop) return;
  const ct = document.documentElement.dataset.theme || themePref() || 'dark';
  const cs = document.documentElement.dataset.scheme || schemePref() || 'amber';
  _themePop.querySelectorAll('[data-theme-pick]').forEach(b => { const on = b.dataset.themePick === ct; b.classList.toggle('on', on); b.setAttribute('aria-pressed', String(on)); });
  _themePop.querySelectorAll('[data-scheme-pick]').forEach(b => { const on = b.dataset.schemePick === cs; b.classList.toggle('on', on); b.setAttribute('aria-pressed', String(on)); });
}
function setTheme(t) {
  try {
    if (t && _TH_OK.has(t)) { localStorage.setItem('hx_theme', t); localStorage.setItem('hx.theme', t); }
    else { localStorage.removeItem('hx_theme'); localStorage.removeItem('hx.theme'); }
  } catch (e) {}
  if (t && _TH_OK.has(t)) document.documentElement.dataset.theme = t; else delete document.documentElement.dataset.theme;
  _syncThemePop();
}
function setScheme(s) {
  const next = _SC_OK.has(s) ? s : 'amber';
  try { localStorage.setItem('hx_scheme', next); } catch (e) {}
  document.documentElement.dataset.scheme = next;
  _syncThemePop();
}
function _closeThemePop(refocus) {
  if (!_themePop) return;
  _themePop.hidden = true;
  const btn = document.getElementById('btnTheme');
  if (btn) { btn.setAttribute('aria-expanded', 'false'); if (refocus) btn.focus(); }
}
function _toggleThemePop() {
  const btn = document.getElementById('btnTheme');
  if (!_themePop) {
    const el = document.createElement('div');
    el.id = 'themePopover'; el.className = 'theme-pop'; el.setAttribute('role', 'dialog'); el.setAttribute('aria-label', 'Theme and color scheme'); el.hidden = true;
    el.innerHTML = `<div class="theme-pop-h">Theme</div><div class="theme-pop-list">${THEMES.map(x => `<button type="button" class="theme-opt" data-theme-pick="${x.id}">${esc(x.label)}</button>`).join('')}</div>`
      + `<div class="theme-pop-h">Accent</div><div class="theme-pop-swatches">${SCHEMES.map(x => `<button type="button" class="scheme-chip" data-scheme-pick="${x.id}" aria-label="${esc(x.label)}"><i class="scheme-dot" style="background:${x.swatch}"></i><span>${esc(x.label)}</span></button>`).join('')}</div>`;
    el.addEventListener('click', e => {
      const tb = e.target.closest('[data-theme-pick]'); if (tb) { setTheme(tb.dataset.themePick); return; }
      const sb = e.target.closest('[data-scheme-pick]'); if (sb) { setScheme(sb.dataset.schemePick); return; }
    });
    document.body.appendChild(el); _themePop = el;
  }
  if (!_themePop.hidden) { _closeThemePop(false); return; }
  _syncThemePop(); _themePop.hidden = false;
  if (btn) {
    const r = btn.getBoundingClientRect();
    _themePop.style.top = Math.round(r.bottom + 6) + 'px';
    _themePop.style.right = Math.max(8, Math.round(window.innerWidth - r.right)) + 'px';
    btn.setAttribute('aria-expanded', 'true');
  }
}
document.addEventListener('click', e => {
  if (e.target.closest('#btnTheme')) { e.stopPropagation(); _toggleThemePop(); return; }
  if (_themePop && !_themePop.hidden && !_themePop.contains(e.target)) _closeThemePop(false);
});
document.addEventListener('keydown', e => {
  if (e.key === 'Escape' && _themePop && !_themePop.hidden) { e.preventDefault(); _closeThemePop(true); }
});
window.addEventListener('storage', e => {
  if (!e) return;
  if (e.key === 'hx_theme' || e.key === 'hx.theme') {
    if (e.newValue && _TH_OK.has(e.newValue)) document.documentElement.dataset.theme = e.newValue;
    else if (e.newValue == null) delete document.documentElement.dataset.theme;
    _syncThemePop();
  } else if (e.key === 'hx_scheme' && e.newValue && _SC_OK.has(e.newValue)) {
    document.documentElement.dataset.scheme = e.newValue;
    _syncThemePop();
  }
});
const OPTION_WORDS = {live: 'Ableton Live', reaper: 'REAPER', ardour: 'HypnoDAW', other: 'Another DAW'};      // the stored words for the DAW question, as people say them
const optWord = (key, o) => key === 'tools.daw' && OPTION_WORDS[o] ? OPTION_WORDS[o] : String(o);
const plainText = s => String(s == null ? '' : s).replace(' (live = Ableton Live, reaper = REAPER, ardour = HypnoDAW, other)', '').replace(' (they see it in `hypnomix prefs`)', ' (they can read your answers)').replace(' (the review page\'s own explanations are switched with review.teach)', ' (the review page has its own on / off for its explanations)').replace('`fix` refuses them by default', 'fixing refuses them by default').replace('`hypnomix plugins --save` fills it in', 'the plugins tool in Tools can fill it in');
async function prefsView() {
  const qs = await get('/api/prefs');
  return `<h1>Preferences</h1><p class="sub">Asked once. They shape what is proposed; taste calls are still always asked.</p>
  <div class="card">${qs.map(q => {
    const v = Array.isArray(q.value) ? q.value.join(', ') : (q.value == null ? '' : q.value);
    const id = 'pf-' + q.key.replace(/[^\w-]/g, '-'), nums = !!q.options && q.options.length > 0 && q.options.every(o => typeof o === 'number');
    // A number question takes any number its help says (the usual ones are suggestions); a saved answer that is not in a list still shows as the answer.
    const own = q.options && v !== '' && !q.options.some(o => String(o) === String(v)) ? `<option value="${esc(v)}" selected>${esc(optWord(q.key, v))}</option>` : '';
    const field = nums ? `<input type="text" inputmode="decimal" autocomplete="off" id="${id}" data-pref="${esc(q.key)}" data-num="1" list="${id}-l" value="${esc(v)}" placeholder="not answered: ${esc(q.default)}" aria-describedby="${id}-why"><datalist id="${id}-l">${q.options.map(o => `<option value="${esc(o)}"></option>`).join('')}</datalist>`
      : q.options ? `<select id="${id}" data-pref="${esc(q.key)}" aria-describedby="${id}-why"><option value="">(not answered: ${esc(optWord(q.key, q.default))})</option>${q.options.map(o => `<option value="${esc(o)}" ${String(o) === String(v) ? 'selected' : ''}>${esc(optWord(q.key, o))}</option>`).join('')}${own}</select>`
      : `<input type="text" id="${id}" data-pref="${esc(q.key)}" value="${esc(v)}"${q.hint ? ` placeholder="${esc(q.hint)}"` : ''} aria-describedby="${id}-why">`;
    return `<div class="row" style="align-items:flex-start"><label for="${id}" style="min-width:100%;color:var(--ink)">${esc(plainText(q.ask))}</label>${field}<p class="note" id="${id}-why" style="min-width:100%;margin:0">${esc(plainText(q.why))}</p></div>`;
  }).join('')}
  <div class="row"><label for="pf-theme" style="min-width:100%;color:var(--ink)">Theme</label><select id="pf-theme"><option value="">Follow this computer</option>${THEMES.map(x => `<option value="${x.id}" ${themePref() === x.id ? 'selected' : ''}>${esc(x.label)}</option>`).join('')}</select><p class="note" style="min-width:100%;margin:0">Applies at once, here and in HypnoDAW. Kept in this browser only.</p></div>
  <div class="row"><label for="pf-scheme" style="min-width:100%;color:var(--ink)">Accent color scheme</label><select id="pf-scheme">${SCHEMES.map(x => `<option value="${x.id}" ${schemePref() === x.id ? 'selected' : ''}>${esc(x.label)}</option>`).join('')}</select><p class="note" style="min-width:100%;margin:0">Applies cleanly to any theme, here and in HypnoDAW.</p></div>
  <div class="row"><label for="pf-scale" style="min-width:100%;color:var(--ink)">UI zoom</label><select id="pf-scale">${UI_ZOOMS.map(z => `<option value="${z.pct}" ${zoomPref() === z.pct ? 'selected' : ''}>${esc(z.name)}</option>`).join('')}</select><p class="note" style="min-width:100%;margin:0">Applies at once, here and in HypnoDAW. Kept in this browser only.</p></div>
  <div class="row"><span style="min-width:100%;color:var(--ink)">Studio Link</span><a href="/studio-link">Phone and tablet remote</a><p class="note" style="min-width:100%;margin:0">Off unless you turn it on. Lets a device you pair play, stop and mix the open session and, if you allow it, send notes and orders for your remixes.</p></div>
  <div class="row"><button class="primary" id="saveprefs">Save</button><span class="note" id="saved" role="status"></span></div></div>`;
}

// ---------------------------------------------------------------- live (probes)
function liveRows(P) {
  if (!P.tracks.length) return '<p class="note">No probes are sending. In Live: put <b>HypnomixProbe</b> last on each track and on Main (install it with <code>hypnomix probe device</code>; <code>hypnomix probe insert SET.als</code>, or the first pass with Live devices ticked, writes a copy of the set with it on every track), then press play.</p>';
  const band = b => b.map(x => `<i style="height:${Math.max(1, Math.min(22, (x + 70) / 3))}px"></i>`).join('');
  return '<table><tr><td>Track</td><td>Told in Live</td><td>Loudness now</td><td class="num">short-term</td><td class="num">peak</td><td>tone (sub → air)</td><td class="num">L/R</td></tr>'
    + P.tracks.map(t => `<tr${t.live ? '' : ' style="opacity:.5"'}><td>${t.main ? '<b>Main</b>' : esc(t.name)}</td>
      <td class="note">${esc(t.main ? [t.card.genre, t.card.key && t.card.key !== 'not set' ? t.card.key + ' ' + (t.card.scale || '') : '', t.card.target != null ? t.card.target + ' LUFS' : ''].filter(x => x && x !== 'not set').join(' · ') : [t.card.role, t.card.priority && t.card.priority !== 'normal' ? t.card.priority.split(':')[0] : '', String(t.card.protect || '').startsWith('on') ? 'protected' : ''].filter(x => x).join(' · '))}</td>
      <td>${t.momentary != null && t.momentary > -100 ? `<span class="meter"><i style="width:${Math.max(0, Math.min(100, (t.momentary + 60) / 0.6))}%"></i></span> <span class="num">${t.momentary.toFixed(1)}</span>` : '<span class="note">silent</span>'}</td>
      <td class="num">${t.short != null && t.short > -100 ? t.short.toFixed(1) + ' LUFS' : ''}</td><td class="num">${t.peak != null && t.peak > -100 ? t.peak.toFixed(1) + ' dB' : ''}</td>
      <td>${t.bands ? `<span class="bands">${band(t.bands)}</span>` : ''}</td><td class="num">${t.corr != null ? t.corr.toFixed(2) : ''}</td></tr>`).join('') + '</table>';
}
let _lastLiveBannerKey = '';
function liveBannerKey(state, probe) {
  const info = liveTransportInfo(state, probe);
  return info.kind + ':' + (info.port || 0) + ':' + (state && state.live ? '1' : '0');
}
function liveTransportBanner(state, probe) {
  const info = liveTransportInfo(state, probe);
  if (info.kind === 'oscquery') {
    return `<div class="prefs" id="liveTransportBanner"><b>Connected via ${esc(info.label)}</b> · targeted HTTP/OSCQuery transport active alongside AbletonOSC (port 11000).</div>`;
  }
  if (info.kind === 'abletonosc') {
    return `<div class="prefs" id="liveTransportBanner"><b>Connected via ${esc(info.label)}</b> · Live 12.1+ also supports LiveOSCQuery (port 7120) with zero port conflict.</div>`;
  }
  if (info.kind === 'device') {
    return '<div class="prefs" id="liveTransportBanner"><b>Live device connected</b> · supports AbletonOSC (port 11000) and LiveOSCQuery (port 7120).</div>';
  }
  return '<p class="note" id="liveTransportBanner">Live transport: not connected · supports <b>LiveOSCQuery (port 7120)</b> (Live 12.1+) and <b>AbletonOSC (port 11000)</b>. Run <code>hypnomix doctor</code> to check your connection.</p>';
}
function syncLiveBanner() {
  if (S.view !== 'live') return;
  const el = $('#liveTransportBanner');
  if (!el) return;
  const key = liveBannerKey(S.state, S.probe);
  if (key === _lastLiveBannerKey) return;
  _lastLiveBannerKey = key;
  const html = liveTransportBanner(S.state, S.probe);
  if (typeof document !== 'undefined' && typeof document.createElement === 'function' && typeof el.replaceWith === 'function') {
    const tmp = document.createElement('div');
    tmp.innerHTML = html;
    if (tmp.firstElementChild) { el.replaceWith(tmp.firstElementChild); return; }
  }
  el.outerHTML = html;
}
function liveView() {
  const P = S.probe || {tracks: [], recording: false, error: ''};
  _lastLiveBannerKey = liveBannerKey(S.state, P);
  return `<h1>Live: measure while you play</h1>
  <p class="sub">Every track at once, after all of its plug-ins. Nothing is rendered or exported, and nothing in the set is changed.</p>
  ${liveTransportBanner(S.state, P)}
  ${P.error ? `<div class="warn">The probe receiver is not running: ${esc(P.error)}</div>` : ''}
  <div class="card"><div class="row">
    ${P.recording ? '<button class="primary" id="probestop">Stop and review</button><span class="note"><span class="spin"></span>recording what the probes hear…</span>'
                  : `<button class="primary" id="probestart"${P.error ? ' disabled title="The probe receiver is not running, so there is nothing to record (see above)."' : ''}>Record</button><span class="note">${P.error ? 'Record is off until the probe receiver is running (see above).' : 'Press Record, play the song (or the part you are working on) in Live, then Stop. A review is made from what was heard.'}</span>`}
  </div></div>
  <div id="probes">${liveRows(P)}</div>`;
}
async function pollProbe() {
  if (S.view !== 'live') return;
  const prevErr = (S.probe && S.probe.error) || '';
  const prevRec = !!(S.probe && S.probe.recording);
  try { S.probe = await get('/api/probe/status', POLL_MS); } catch (e) { return; }
  if (S.view !== 'live') return;   // the person moved to another tab while the poll was out: leave that tab alone
  if (((S.probe && S.probe.error) || '') !== prevErr || !!(S.probe && S.probe.recording) !== prevRec) {
    const m = $('#main'); if (m) m.innerHTML = liveView();
    return;
  }
  syncLiveBanner();
  const el = $('#probes'); if (el) el.innerHTML = liveRows(S.probe);
}

// ---------------------------------------------------------------- tools
// A chosen file goes after the flag the command's own usage line names for it (`key` wants --set or --audio); a command that takes the file as an argument gets it bare.
function pickFlag(kind) {
  const m = String(S.toolHelp || '').match(/usage:[\s\S]*?(?:\n\s*\n|$)/), u = m ? m[0].replace(/\s+/g, ' ') : '';
  const flag = ({set: ['--set'], audio: ['--audio', '--mix'], folder: ['--folder', '--dir']}[kind] || []).find(f => {
    const hit = new RegExp('[\\s\\[|]' + f + '(?=[\\s\\]=,|])(?:\\s+([^\\s\\]|]+))?').exec(u);
    return hit && !(hit[1] || '').includes('=');          // a metavar like FORMAT=DIR is not a plain path: a bare path would be refused
  });
  return flag ? flag + ' ' : '';
}
const READONLY_TOOLS = new Set(['measure', 'qc', 'translate', 'report', 'project', 'spectrogram', 'key', 'pitchcheck', 'clicks', 'punch', 'stems', 'reference', 'match', 'compare', 'tonal', 'harsh', 'sections', 'critique', 'doctor', 'plugins', 'refs', 'diff', 'check', 'preflight', 'mine', 'diagnose', 'soundcheck', 'watch']);   // tools that only read: no "writes a NEW set" note
function toolsView() {
  const st = S.state;
  if (S.tool) {
    const c = S.commands.find(x => x.name === S.tool) || {name: S.tool, about: ''};
    return `<p><button id="backtools">← All tools</button></p><h1>hypnomix ${esc(c.name)}</h1><p class="sub">${esc(c.about)}</p>
    <div class="card">${c.name === 'qc' ? '<div class="row"><label for="qc-target">Loudness target (LUFS)</label><input type="text" inputmode="decimal" id="qc-target" placeholder="-14" style="max-width:120px;min-width:90px"><label for="qc-for" style="min-width:0">Release for</label><select id="qc-for" style="max-width:160px;min-width:120px"><option value="">Streaming (default)</option><option value="cd">CD</option><option value="vinyl">Vinyl</option></select></div>' : ''}<div class="row"><label for="args">${c.name === 'qc' ? 'Advanced options' : 'Options'}</label><input type="text" id="args" placeholder='what you would type after "hypnomix ${esc(c.name)}"' value="${esc(S.toolArgs || '')}"></div>
    <div class="row">${st.chooser === false ? '' : '<button data-toolpick="set">Add a set…</button><button data-toolpick="audio">Add an audio file…</button><button data-toolpick="folder">Add a folder…</button>'}
    <button class="primary" id="runtool">Run</button></div>
    ${READONLY_TOOLS.has(c.name) ? '' : '<p class="note">Tools that write a set always write a NEW one. Read the options below first.</p>'}</div>
    <pre>${esc(S.toolHelp || 'loading…')}</pre>`;
  }
  let last = '';
  const rows = S.commands.map(c => (c.group !== last ? (last = c.group, `<tr class="grp"><td colspan="2">${esc(c.group)}</td></tr>`) : '')
    + `<tr class="cmd" data-tool="${esc(c.name)}" tabindex="0"><td><code>${esc(c.name)}</code></td><td>${esc(c.about)}</td></tr>`).join('');
  return `<h1>Tools</h1><p class="sub">Every HypnoMix command. Choose one to see its options and run it.</p><div class="tblwrap"><table class="cmds">${rows}</table></div>`;
}

// ---------------------------------------------------------------- render + events
async function render() {
  const inWs = typeof WS !== 'undefined' && WS && WS.show(S.view);      // the workspace (chat and listening) draws itself: workspace.js
  const gen = S.rgen = (S.rgen || 0) + 1;      // a view that is slow to build is dropped if the person has moved on (or drawn again) meanwhile
  if (inWs) { refresh(); return; }
  if (!S.state) {
    try { await refresh(); } catch (e) { return; }
  }
  if (gen !== S.rgen || !S.state) return;
  const m = $('#main'), fk = focusKey(m), v0 = S.view;
  try {
  if (S.view === 'home') { m.innerHTML = homeView(); updateStudioBanner(S.dawState); }
  else if (S.view === 'job') m.innerHTML = jobView();
  else if (S.view === 'review') { m.innerHTML = reviewView(); rvMounted(); }
  else if (S.view === 'result') m.innerHTML = resultView();
  else if (S.view === 'prefs') { const h = await prefsView(); if (gen !== S.rgen) return; m.innerHTML = h; }
  else if (S.view === 'tools') m.innerHTML = toolsView();
  else if (S.view === 'chat') { m.innerHTML = chatView(); chatPoll(true).catch(() => {}); }
  else if (S.view === 'wiki') { const h = await wikiView(); if (gen !== S.rgen) return; m.innerHTML = h; wikiAfter(); }
  else if (S.view === 'teach') { const h = await teachView(); if (gen !== S.rgen) return; m.innerHTML = h; }
  else if (S.view === 'create') { const h = await createView(); if (gen !== S.rgen) return; m.innerHTML = h; createAfter(); }
  else if (S.view === 'store') { const h = await storeView(); if (gen !== S.rgen) return; m.innerHTML = h; storeAfter(); }
  else if (S.view === 'live') { await pollProbe(); if (gen !== S.rgen) return; m.innerHTML = liveView(); }
  } catch (e) {      // a tab that could not be built shows that, never the tab before it under the new tab's name
    if (gen !== S.rgen) return;
    const label = (document.querySelector('button.tab[data-view="' + v0 + '"]') || {}).textContent || 'This tab';
    m.innerHTML = '<h1>' + esc(label) + '</h1><div class="banner bad"><p>' + (e && e.fromServer ? 'HypnoMix answered with an error: ' + esc(e.message) : 'This tab could not load. HypnoMix is not answering right now.') + '</p><button type="button" data-retry="1">Try again</button></div>';
    return;
  }
  if (S.view === v0) restoreFocus(m, fk);
  refresh();
}
document.addEventListener('click', e => { if (e.target.closest('button[data-retry]')) render(); });
document.addEventListener('click', async e => {
  const b = e.target.closest('button, tr.cmd'); if (!b || b.closest('.wa')) return;   // an article's own markup never drives the app's buttons
  const ds = b.dataset;
  try {
    if (ds.pick) { const [field, kind] = ds.pick.split(':'); const r = await post('/api/pick', {kind}); if (r.path) { S.form[field] = r.path; saveForm(); render(); } }
    else if (ds.rescan) {
      if (ds.kind !== 'als' && !confirm('This kind of project cannot carry your decisions into a new scan. They are kept in a file next to the scan, and you decide again. Re-scan now?')) return;
      await post('/api/rescan', {dir: ds.rescan}); await startJob();
    }
    else if (ds.handoff) { await post('/api/handoff', {dir: ds.handoff}); await startJob(); }
    else if (ds.demo) { await post('/api/demo'); await startJob(); }
    else if (ds.restore) { await post('/api/restore-decisions', {dir: ds.restore, fresh: !!ds.fresh}); await openReview(ds.restore); }
    else if (ds.hist) {
      S.histOpen = !S.histOpen; S.hist = null; rvToggleHistory();
      if (S.histOpen) { const dir = S.review.dir, h = await get('/api/history?dir=' + encodeURIComponent(dir)); S.hist = Object.assign(h, {dir}); if (S.view === 'review') rvToggleHistory(); }
    }
    else if (ds.undo) {
      const dir = S.view === 'result' ? S.result.dir : S.review.dir;
      if (!confirm(`This writes a new set named "${ds.undoname}" ${ds.undowhere || 'next to your original'}, equal to what version ${ds.undo} started from. Nothing is overwritten. Go on?`)) return;
      await post('/api/undo', {dir, n: +ds.undo}); await startJob();
    }
    else if (ds.clear) { S.form[ds.clear] = ''; saveForm(); render(); }
    else if (b.id === 'scan') {
      const src = $('#src'); if (src && src.value) S.form.source = barePath(src.value);
      if (!S.form.source) { showMsg('Choose a song first, or paste the path of one.', 'hint'); return; }
      S.form.key = $('#key').value; S.form.deep = $('#deep').checked; if ($('#quick_mix')) S.form.quick_mix = $('#quick_mix').checked; if ($('#devices')) S.form.devices = $('#devices').checked; saveForm();
      await post('/api/scan', S.form); await startJob();
    }
    else if (ds.open) await openReview(ds.open);
    else if (ds.jump) { const r = await post('/api/live/jump', {dir: S.review.dir, id: ds.jump}); if (!r.device) showMsg(S.review.kind === 'rpp' ? 'Sent, but the HypnoMix Review panel is not open in REAPER. Open the project, then run "hypnomix reaper review".'
      : 'Sent, but the HypnoMix device is not connected. Load it on any track in your Live set (run "hypnomix device" to make it).', 'hint'); }
    else if (b.id === 'apply') {
      const body = {dir: S.review.dir, out: $('#out') ? $('#out').value : '', key: $('#fkey') ? $('#fkey').value : '', allow_protected: $('#prot') ? $('#prot').checked : false};
      const said = typeof rvAnswers === 'function' ? rvAnswers() : [];            // answers to the key questions: read section by section once there are some
      if (said.length) { body.answers = said; if ($('#fkey') && !body.key.trim()) body.key = 'sections'; }
      if ($('#fkey') && !body.key.trim()) { showMsg('Vocal tuning is approved, and it needs the song\'s key: type it in "Confirmed key" (for example F# major), or turn the tuning off, then apply.', 'hint'); $('#fkey').focus(); return; }
      const made = [b.dataset.writes ?(withSuffix(body.out, S.review.suffix) || S.review.suggested_out) : '', b.dataset.archive].filter(x => x).join(' and ');
      const applyWhere = S.review.apply_where || 'next to your original';
      if (!confirm(`Apply now? ${made ? 'This writes ' + made + ' ' + applyWhere + '.' : 'This writes repaired copies in this scan\'s fixed folder.'} Your original is not changed.${S.review.kind === 'als' ? ' Is the set closed in Live?' : ''}`)) return;
      await post('/api/fix', body); await startJob();
    }
    else if (ds.reveal) { const r = await post('/api/reveal', {path: ds.reveal}); showMsg(r.shown ? 'Showing it in your file manager: ' + ds.reveal : (r.message || 'Could not open the folder.')); }
    else if (b.id === 'probestart') { await post('/api/probe/start', {label: ''}); await pollProbe(); render(); }
    else if (b.id === 'probestop') { const r = await post('/api/probe/stop', {song: ''}); const j = await post('/api/probe/report', {capture: r.capture});
      S.logLines = []; S.logAt = 0; S.lastStatus = 'running'; await refresh(); go('job'); }
    else if (b.id === 'abbuild') { await post('/api/ab/build', {dir: S.review.dir, key: S.form.key}); await startJob(); }
    else if (b.id === 'stop') await post('/api/stop');
    else if (b.id === 'saveprefs') {
      document.querySelectorAll('.pref-err').forEach(n => n.remove());
      document.querySelectorAll('[data-pref][aria-invalid]').forEach(el => el.removeAttribute('aria-invalid'));
      const sv = $('#saved'); if (sv) sv.textContent = '';
      const body = {}; document.querySelectorAll('[data-pref]').forEach(el => { body[el.dataset.pref] = el.value; });
      try {
        const res = await post('/api/prefs', body);
        if (res && res.saved) { if (sv) sv.textContent = 'Saved.'; showMsg('Preferences saved.', 'ok'); refresh(); }
      } catch (err) {
        if (err.errors && err.errors.length) {
          let first = null;
          err.errors.forEach(item => {
            const el = document.querySelector('[data-pref="' + CSS.escape(item.key) + '"]');
            if (!el) return;
            el.setAttribute('aria-invalid', 'true');
            if (!first) first = el;
            const p = document.createElement('p');
            p.className = 'note bad pref-err'; p.setAttribute('role', 'alert'); p.style.minWidth = '100%'; p.style.margin = '0';
            p.textContent = item.message;
            const row = el.closest('.row');
            if (row) row.appendChild(p);
          });
          if (first) first.focus();
          showMsg(err.data && err.data.saved ? 'Other preferences were saved, but some answers need fixing.' : 'Some answers need fixing.', 'hint');
          refresh();
        } else { showMsg(err.message, errKind(err)); }
      }
    }
    else if (ds.tool) { openTool(ds.tool, true); }
    else if (b.id === 'backtools') { S.tool = null; if (location.hash.startsWith('#tools/')) { try { history.pushState(null, '', location.pathname + location.search); } catch (e) {} } render(); }
    else if (ds.toolpick) { const r = await post('/api/pick', {kind: ds.toolpick}); if (r.path) { S.toolArgs = (($('#args').value || '') + ' ' + pickFlag(ds.toolpick) + '"' + r.path + '"').trim(); render(); } }
    else if (b.id === 'runtool') { S.toolArgs = $('#args').value; if (S.tool === 'qc') { const tg = ($('#qc-target') || {}).value, fr = ($('#qc-for') || {}).value; if (tg && tg.trim() && !/--target\b/.test(S.toolArgs)) S.toolArgs += ' --target ' + tg.trim(); if (fr && !/--for\b/.test(S.toolArgs)) S.toolArgs += ' --for ' + fr; S.toolArgs = S.toolArgs.trim(); } await post('/api/tool', {cmd: S.tool, args: S.toolArgs}); S.logLines = []; S.logAt = 0; S.lastStatus = 'running'; await refresh(); go('job'); }
  } catch (err) { showMsg(err.message, errKind(err)); }
});
document.addEventListener('keydown', e => { if (e.key === 'Enter' && e.target.matches('tr.cmd')) e.target.click(); });
function dropPathFromEvent(e) {
  const dt = e.dataTransfer;
  if (!dt) return '';
  const files = dt.files ? Array.from(dt.files) : [];
  if (files[0] && typeof files[0].path === 'string' && files[0].path.trim()) return barePath(files[0].path);
  for (const mime of ['text/uri-list', 'text/plain']) {
    let raw = '';
    try { raw = dt.getData(mime) || ''; } catch (_) {}
    const line = raw.split(/\r?\n/).map(s => s.trim()).find(s => s && !s.startsWith('#')) || '';
    if (!line) continue;
    const p = barePath(line);
    if (/^(?:\/|[A-Za-z]:[\\/]|\\\\[^\\/]+[\\/]|~[\\/])/.test(p)) return p;
  }
  return '';
}
document.addEventListener('dragover', e => {
  const card = e.target && e.target.closest ? e.target.closest('#firstpass') : null;
  if (!card || !e.dataTransfer) return;
  const types = Array.from(e.dataTransfer.types || []);
  if (!types.includes('Files') && !types.includes('text/uri-list') && !types.includes('text/plain')) return;
  e.preventDefault();
  e.dataTransfer.dropEffect = 'copy';
  card.classList.add('drop-over');
});
document.addEventListener('dragleave', e => {
  const card = e.target && e.target.closest ? e.target.closest('#firstpass') : null;
  if (card && !card.contains(e.relatedTarget)) card.classList.remove('drop-over');
});
document.addEventListener('drop', async e => {
  const card = e.target && e.target.closest ? e.target.closest('#firstpass') : null;
  if (!card || !e.dataTransfer) return;
  e.preventDefault();
  card.classList.remove('drop-over');
  const inp = e.target && e.target.closest ? e.target.closest('#mixp, #likep') : null;
  const field = (inp && inp.dataset && inp.dataset.form) ? inp.dataset.form : 'source';
  const direct = dropPathFromEvent(e);
  if (direct) {
    S.form[field] = direct; saveForm(); render();
    showMsg('Selected: ' + direct.split(/[\\/]/).pop(), 'ok');
    return;
  }
  const files = e.dataTransfer.files ? Array.from(e.dataTransfer.files) : [];
  if (!files.length) return;
  const file = files[0];
  if (AUDIO_FILE_RE.test(file.name || '')) {
    showMsg('Preparing ' + file.name + '…', 'ok');
    try {
      const up = await apiJson(fetch('/api/daw/upload?name=' + encodeURIComponent(file.name), {
        method: 'POST',
        headers: {'X-Hypnomix': TOKEN, 'Content-Type': 'application/octet-stream'},
        body: file,
      }));
      if (up && up.path) {
        S.form[field] = up.path; saveForm(); render();
        showMsg('Ready for first pass: ' + file.name, 'ok');
      }
    } catch (err) {
      showMsg((err && err.message) || 'Could not load that audio file.', errKind(err));
    }
    return;
  }
  showMsg('Dropped ' + file.name + ': click Choose project… or paste its full path into Path.', 'hint');
});
window.HX = window.HX || {};
if (!window.HX.onNativeFileDrop) {
  window.HX.onNativeFileDrop = function (paths) {
    const raw = Array.isArray(paths) ? paths[0] : paths;
    const p = barePath(raw);
    if (p && S.view === 'chat' && typeof WS !== 'undefined' && WS) { WS.dropPaths(Array.isArray(paths) ? paths : [paths]); return; }
    if (!p || S.view !== 'home') return;
    S.form.source = p; saveForm(); render();
    showMsg('Selected: ' + p.split(/[\\/]/).pop(), 'ok');
  };
}
const withSuffix = (v, suf) => { v = String(v || '').trim().replace(/\.(als|rpp|ardour)$/i, ''); return v ? v + suf : ''; };
document.addEventListener('input', e => {
  const t = e.target;
  if (t.id === 'src') { S.form.source = barePath(t.value); saveForm(); }
  else if (t.id === 'key') { S.form.key = t.value; saveForm(); }
  else if (t.dataset && t.dataset.form) { S.form[t.dataset.form] = barePath(t.value); saveForm(); }
  else if (t.id === 'out' && S.review) { S.outName[S.review.dir] = t.value; const sh = $('#outshow'); if (sh) sh.textContent = t.value; }
});
let ptrDown = false;
document.addEventListener('pointerdown', () => { ptrDown = true; }, true);
document.addEventListener('pointerup', () => { setTimeout(() => { ptrDown = false; }); }, true);
document.addEventListener('change', e => {
  const t = e.target;
  if (t.id === 'pf-theme') { setTheme(t.value); return; }
  if (t.id === 'pf-scale') { setScale(t.value); return; }
  if (t.id === 'pf-scheme') { setScheme(t.value); return; }
  if (t.id === 'src') { S.form.source = barePath(t.value); saveForm(); if (ptrDown) setTimeout(render, 0); else render(); return; }   // a click on Start that blurred the box must not lose its button to a redraw
  if (t.id === 'deep' || t.id === 'devices') { S.form[t.id] = t.checked; saveForm(); return; }
  if (t.id === 'out' && S.review) {
    const v = withSuffix(t.value, S.review.suffix) || S.review.suggested_out;
    t.value = v; S.outName[S.review.dir] = v; const sh = $('#outshow'); if (sh) sh.textContent = v;
    return;
  }
});
document.addEventListener('play', e => { document.querySelectorAll('audio').forEach(a => { if (a !== e.target) a.pause(); }); }, true);
// Start on the tab and the review the person was on (after every script on the page has loaded).
function headerHeight() { const h = document.querySelector('header'); if (h) document.documentElement.style.setProperty('--hh', h.offsetHeight + 'px'); }
window.addEventListener('resize', headerHeight);
if (window.ResizeObserver) new ResizeObserver(headerHeight).observe(document.querySelector('header'));      // the disk and update notices make it taller later
function start() {
  headerHeight();
  if (['home', 'prefs', 'chat', 'wiki', 'teach', 'live', 'tools', 'store', 'create'].includes(location.hash.slice(1)) || (location.hash === '#listening' && !DAW_MODE) || location.hash.slice(1).startsWith('tools/') || location.hash.slice(1).startsWith('wiki/')) { fromHash(); return; }   // a link to a tab, tool or wiki article wins over where the person last was
  const nav = LS.get('hx.nav', {});
  if (!DAW_MODE && NAV_TYPE !== 'reload' && NAV_TYPE !== 'back_forward') { S.view = 'chat'; render(); fromHash(); return; }      // the app without the DAW opens on its workspace
  if (nav.view === 'review' && typeof nav.dir === 'string' && nav.dir) { openReview(nav.dir).catch(() => go('home')); return; }
  if (!DAW_MODE) S.view = 'chat';                       // no tab in the address: the workspace
  else if (['home', 'prefs', 'tools', 'chat', 'wiki', 'live', 'teach', 'store', 'create'].includes(nav.view)) S.view = nav.view;
  render();
  fromHash();                                           // /#setup opens Setup on top of that tab
}
document.addEventListener('DOMContentLoaded', start);
// Asked every second while the page is in front, and not at all in a tab nobody is looking at (one catch-up ask when it comes back).
// While a job runs (or the Activity and Live screens are open) it is every second; after ten asks that found nothing new it is every fifth second.
// One ask of each kind at a time: when the app is slow to answer (a heavy scan), asks no longer pile up one a second and hold up the person's own clicks.
let beat = 0;
const pollBusy = {};
const pollOnce = (k, fn) => {
  if (pollBusy[k]) return;
  pollBusy[k] = true;
  Promise.resolve().then(fn).catch(() => {}).then(() => { pollBusy[k] = false; });
};
const tick = () => {
  const busy = !S.state || S.state.job.status === 'running' || S.view === 'job' || S.view === 'live';
  if (busy || quiet < 10 || ++beat % 5 === 0) pollOnce('state', refresh);
  pollOnce('job', pollJob); pollOnce('probe', pollProbe);
};
setInterval(() => { if (!document.hidden) tick(); }, 1000);
document.addEventListener('visibilitychange', () => { if (!document.hidden) { quiet = 0; tick(); } });
</script><script src="/review.js"></script><script src="/voice.js"></script><script src="/chat.js"></script><script src="/wiki.js"></script><script src="/teacher.js"></script><script src="/create.js"></script><script src="/setup.js"></script><script src="/update.js"></script><script src="/diskcare.js"></script><script src="/report.js"></script><script src="/store.js"></script><script src="/workspace.js"></script></body></html>
"""

from hypnomix.workflow.review import OVERSIGHT_CSS as _OC, OVERSIGHT_JS as _OJ   # noqa: E402
PAGE = PAGE.replace("__OVCSS__", _OC).replace("__OVJS__", _OJ)
