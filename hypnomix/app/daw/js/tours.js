/* HypnoDAW · the guided tours: DATA only. The engine that runs them is js/tour.js.

   Adding a tour is adding an object to `tours` below; nothing else needs to change.

   tour   { id, title, blurb, minutes, steps: [ step, ... ] }
   step   { id, title, say: [one or two short sentences], target, ... }
     target   a key of `targets` (or a list of keys: the first one that is on screen is used). Leave it out only for a
              closing step, and then give a `reason` (why this step points at nothing).
     view     'arrange' | 'session' | 'mixer' | 'review': the tour switches to this view first, and says so.
     panel    'browser' | 'devices' | 'assistant': when that panel is closed and nothing of the step is on screen, the tour
              opens it, once, and says so (the simple layout starts with the Library and the devices closed).
     missing  what to open when the target cannot be found (required with a target).
     wait     optional: the thing the person is asked to do, by the name of a check in tour.js (CHECKS). The tour
              notices it; it never does it. "Next" is always there ("I'll do it later").
     doing    the line that asks for it ("Press play."), shown with `wait`.
     done     what the tour says when it noticed (optional: there is a default).
     then     target key(s) the step points at once it is done (the findings that a scan made).
     busy     one of the step's target keys that means "what it waits for is running" (the scan's progress bar): the card says so.
     demoSay  what the step says instead of `say` on the made-up demo song, when the real thing is not on screen there.
     emptySay a real session with no regions yet says this instead of `say`, and the step waits for nothing (tour.js, noRegions).
     demoDoing  what the step asks for instead of `doing` on the demo song.
     needsRegions (on a tour) starting it on a real session with no regions offers the demo song or an import first.
     chords   letters of the Cmd/Ctrl shortcuts the step asks for ('z'): they pass out of the tour card to the DAW, so the
              step can be done with the card holding the keyboard. Every other key typed in the card stays in the card.
   Text: **bold** marks a term the step explains; {mod} is the Command key on a Mac and Ctrl elsewhere.

   targets  { key: { sel: CSS selector, file: the file that makes it, needle: text that is in that file, made: the function
              that makes it (omitted for the page's own markup), resolver: optional, a name from tour.js RESOLVERS } }
     tests/test_daw_tour.py reads the file and looks for the needle: renaming a control fails that test, not a person's tour.

   Words: first use of a term is in bold and explained; no product, hardware, artist, song or person is named. */
(function () {
  'use strict';
  const HX = (window.HX = window.HX || {});

  const markup = (sel, needle) => ({ sel, file: 'index.html', needle });
  const made = (sel, file, fn, needle) => ({ sel, file, made: fn, needle });

  HX.TOURS = {
    version: 1,

    /* sentences the tour itself says */
    ui: {
      listTitle: 'Tours inside HypnoDAW',
      listIntro: 'Each tour points at the real controls, one step at a time. Nothing changes unless you do it yourself, and Escape ends a tour whenever you like.',
      offerTitle: 'New here?',
      offerText: 'A short, optional tour points at the real controls of HypnoDAW, a step at a time. You can start it later: press ? and choose Take a tour, or use the Tour button in the top bar.',
      offerSpeak: 'A short guided tour is on offer at the bottom right of the page. Press Escape to dismiss it.',
      accept: 'Show me around',
      decline: 'Not now',
      declined: 'No problem. The Tour button in the top bar (or the ? key, then Take a tour) lists the tours any time.',
      step: 'Step {i} of {n}',
      back: 'Back',
      next: 'Next',
      later: 'I’ll do it later',
      finish: 'Finish',
      skip: 'Skip this tour',
      close: 'End the tour',
      done: 'That worked. Press Next when you are ready.',
      switched: 'Switched to the {view} view for this step.',
      opened: 'Opened {panel} for this step.',
      openView: 'Open the {view} view (the buttons at the top) to see it.',
      noRegionsTitle: 'This session has no regions yet',
      noRegionsText: 'This tour edits regions, and there are none to edit. You can practise on the demo song, or import audio first and start the tour again.',
      noRegionsDemo: 'Open the practice song',
      noRegionsImport: 'Import audio first',
      noRegionsGo: 'Start the tour anyway',
      paused: 'The tour is paused',
      nosession: 'The tours need a song on screen. Choose “Practice with the demo song” (it is highlighted), or start the engine. The tour carries on by itself.',
      busy: 'The scan is running. The findings appear here when it is done.',
      lost: 'The engine stopped answering, so the tour is paused. It carries on by itself when the engine is back.',
      finished: 'Tour finished: {title}. The Tour button, or the ? key, lists more.',
      resumed: 'Carrying on with {title}, at step {i}.',
      closingNote: 'The last step of the tour: there is nothing to point at here.',
      tourButton: 'Tour',
      tourButtonInfo: 'Guided tours of HypnoDAW: each step is shown on the real screen',
      helpButton: 'Take a tour',
      start: 'Start',
      cont: 'Continue',
      again: 'Do it again',
      startOver: 'Start over',
      doneBadge: 'Done',
      leftAt: 'Left at step {i} of {n}',
      minutes: 'About {m} minutes',
      closeList: 'Close',
    },

    /* the things a step can point at (see the note at the top) */
    targets: {
      transport: markup('#transport', 'id="transport"'),
      mixerTab: markup('#viewTabs [data-view="mixer"]', 'data-view="mixer"'),
      reviewTab: markup('#viewTabs [data-view="review"]', 'data-view="review"'),
      undoBtns: markup('#btnUndo', 'id="btnUndo"'),
      save: markup('#btnQuickSave', 'id="btnQuickSave"'),
      exportBtn: markup('#btnQuickExport', 'id="btnQuickExport"'),
      engine: markup('#btnConnect', 'id="btnConnect"'),
      appNav: markup('#appNav', 'id="appNav"'),
      browser: markup('#browser', 'id="browser"'),
      devices: markup('#devices', 'id="devices"'),
      assistant: markup('#assistant', 'id="assistant"'),
      gate: markup('#noEngineBtns', 'id="noEngineBtns"'),

      trackList: made('.arr-headers', 'js/arrange.js', 'mountArrange', "h('div.arr-headers')"),
      timeline: made('.arr-lanes', 'js/arrange.js', 'mountArrange', "h('div.arr-lanes'"),
      region: Object.assign(made('.arr-lanes', 'js/arrange.js', 'mountArrange', "h('div.arr-lanes'"), { resolver: 'clip' }),
      autoToggle: made('.arr-headers .tog.au', 'js/automation.js', 'A.toggle', "h('button.tog.au'"),
      tempoBtn: made('#tempoBtn', 'js/arrange.js', 'mountArrange', "tool('#tempoBtn'"),

      strip: made('#viewMixer .strip', 'js/mixer.js', 'strip', "h('div.strip'"),
      fader: made('#viewMixer .strip .fader', 'js/mixer.js', 'strip', "h('div.fader'"),
      pan: made('#viewMixer .strip .knob.bi', 'js/mixer.js', 'strip', "knob('.bi'"),
      muteSolo: made('#viewMixer .strip .s-foot-btns', 'js/mixer.js', 'strip', "h('div.s-foot-btns'"),
      send: made('#viewMixer .strip .s-sends .knob:not(.bi)', 'js/mixer.js', 'strip', "h('div.s-sec.s-sends'"),

      addPlugin: made('#viewMixer .strip .ins.empty', 'js/mixer.js', 'strip', "h('div.ins.empty'"),
      deviceKnob: made('#devices .dev .knob', 'js/devices.js', 'device', "h('div.knob'"),

      reviewPane: markup('#viewReview', 'id="viewReview"'),
      /* Review opens as a guided page (js/guided_review.js); the Advanced layout has its own list, player and buttons (js/review.js) */
      scanGo: made('#viewReview #rviGo', 'js/review_intake.js', 'panel', "h('button.btn.primary.rvi-big#rviGo'"),
      scanStart: made('#viewReview .rv-empty .hx-empty-acts .btn', 'js/review.js', 'scanBox', "'Improve the mix (measured checks)'"),
      scanConfirm: made('#viewReview .rv-empty .rv-actions .btn.primary', 'js/review.js', 'scanBox', "h('button.btn.primary', { type: 'button', onclick: () => scan(true) }"),
      scanning: made('#viewReview .rv-empty:has(.scanbar)', 'js/review.js', 'scanBox', "h('div.scanbar'"),
      fixCard: made('#grChatHost .hx-card-ab.hx-card-open', 'js/chat_cards.js', 'renderAB', "hx-card-ab"),
      cardSides: made('#grChatHost .hx-card-ab .hx-ab-sides', 'js/chat_cards.js', 'renderAB', "h('div.hx-ab-sides'"),
      cardHow: made('#grChatHost .hx-card-ab.hx-card-open .hx-ab-how', 'js/chat_cards.js', 'renderAB', "h('div.hx-ab-how'"),
      cardDecide: made('#grChatHost .hx-card-ab [data-card-action="approve"]', 'js/chat_cards.js', 'renderAB', "'data-card-action': a.id"),
      applyBar: made('#viewReview #grApply', 'js/review.js', 'guidedApplyBar', "h('div.gr-apply#grApply'"),
      findings: made('#viewReview .rv-list', 'js/review.js', 'render', "h('div.rv-list')"),
      finding: made('#viewReview .rv-detail', 'js/review.js', 'render', "h('div.rv-detail')"),
      abSwitch: made('#viewReview .rv-actions .seg', 'js/review.js', 'render', "'A = as it is, B = with the fix"),
      approve: made('#viewReview .rv-actions .btn.primary', 'js/review.js', 'render', "'Approve '"),
      applyBtn: made('#viewReview .rv-bar .btn.primary', 'js/review.js', 'render', "new snapshot'"),

      assistantBox: made('#assistant .as-input', 'js/assistant.js', 'HX.mountAssistant', "h('div.as-input'"),
      assistantBody: made('#assistant .as-body', 'js/assistant.js', 'HX.mountAssistant', "h('div.as-body')"),
      card: made('#assistant .card:not(.done):not(.cancelled):has([data-approve])', 'js/assistant.js', 'cardEl', "h('div.card'"),
      hearIt: made('#assistant .card:not(.done):not(.cancelled) .card-f .btn.ghost', 'js/assistant.js', 'cardEl', "h('div.card-f')"),
      cardApprove: made('#assistant .card:not(.done):not(.cancelled) [data-approve]', 'js/assistant.js', 'cardEl', "'data-approve': '1'"),
    },

    tours: [
      /* ───────────────────────────── First look ───────────────────────────── */
      {
        id: 'first-look', title: 'First look', minutes: 4,
        blurb: 'Every part of the window in eleven steps: the transport, tracks, timeline, automation, mixer, effects, Library, Review, Assistant, Save and the engine.',
        steps: [
          { id: 'transport', title: 'The transport', target: 'transport', wait: 'play',
            say: ['Welcome to HypnoDAW. A **DAW** (digital audio workstation) is the program where you play, edit and mix a song.',
              'These buttons are the **transport**, like the buttons on a tape player: metronome click (with level, record-only, emphasis and count-in when the engine offers them), back to the start, play, stop, loop and record.'],
            doing: 'Press play and watch the line move.',
            demoDoing: 'Press play. The demo song is made up and plays no sound, but you will see the line move.',
            done: 'That moving line is the **playhead**: it marks where you are in the song. Press stop when you like.',
            missing: 'The transport sits at the top of the window. If you cannot see it, make the window wider.' },
          { id: 'tracks', title: 'The track list', target: 'trackList', view: 'arrange',
            say: ['Each row is a **track**: one lane for one sound, such as the lead vocal or the drums. Click a name to select that track.',
              '**M** mutes a track, which silences it. **S** solos it, so you hear only that one. The small numbers are its volume and its **pan**, left to right.'],
            missing: 'The track list is on the right of the Arrange view. Open the Arrange view to see it.' },
          { id: 'timeline', title: 'The timeline and its regions', target: 'timeline', view: 'arrange', wait: 'select-region',
            say: ['The wide area is the **timeline**: time runs left to right, counted in bars. The coloured blocks are **regions**, pieces of recording.',
              'Click empty space to move the playhead there. Click a region to select it.'],
            emptySay: ['The wide area is the **timeline**: time runs left to right, counted in bars. Recordings you add show up here as coloured blocks, called **regions**.',
              'This session has none yet. Press Import audio… in the toolbar above the tracks, or drop audio files here, to add some.'],
            doing: 'Click a region.', done: 'Selected. Its outline is bright now.',
            missing: 'The timeline is in the Arrange view. Open the Arrange view to see it.' },
          { id: 'automation', title: 'Automation lanes', target: ['autoToggle', 'tempoBtn'], view: 'arrange',
            say: ['An **automation lane** moves a control over time, such as volume or pan. Click **A** on a track header to show a lane, or **Tempo** at the top for the tempo track.',
              'HypnoDAW keeps level moves smooth: gentle S-curves, at most 3 dB from the original line (4 dB for a trim), under 7 dB/s. It never automates a bus carrying non-vocal tracks, plug-ins included.'],
            missing: 'The A button sits on each track header in the Arrange view, and Tempo is in the bar above the timeline. Open the Arrange view to see them.' },
          { id: 'mixer', title: 'The mixer', target: 'strip', view: 'mixer',
            say: ['This is the **mixer**. Each track has a **channel strip** with a **fader** (the volume slider), a **pan** knob, and mute and solo buttons.',
              'Moving a fader changes how loud that track is in the song. The Mix tour lets you try it.'],
            missing: 'The mixer is one of the views at the top. Open the Mixer view to see the strips.' },
          { id: 'devices', title: 'The device chain', target: 'devices', view: 'arrange', panel: 'devices',
            say: ['The **device chain** holds the effects on the selected track, in order from left to right. A **device**, also called a **plug-in**, changes the sound: an equaliser, a compressor, a reverb.',
              'The small light on a device switches it off and on, so you can hear what it does.'],
            missing: 'The device chain is the panel under the main view. Press Devices in the bar at the bottom to open it.' },
          { id: 'browser', title: 'The Library', target: 'browser', view: 'arrange', panel: 'browser',
            say: ['The **Library** holds sounds, drums, instruments, effects and the pieces of your project. Click a category to open its list.',
              'In the list, double-click an effect to add it to the selected track.'],
            missing: 'The Library is closed. Press Library in the bar at the bottom, or {mod}Alt+B. In a narrow window, make the window wider first.' },
          { id: 'review', title: 'Review', target: 'reviewPane', view: 'review',
            say: ['**Review** measures your song, finds what may need fixing and goes through the fixes with you, the most useful ones first.',
              'Nothing changes until you approve it, and a fix can be taken out again. The Scan and review tour walks through it.'],
            missing: 'Review is one of the views at the top. Open the Review view to see it.' },
          { id: 'assistant', title: 'The Assistant', target: 'assistant', view: 'arrange', panel: 'assistant',
            say: ['The **Assistant** answers questions about your session in plain words, and can change things for you.',
              'Every change arrives as a card with **Approve** and **Cancel**. Nothing happens until you press Approve.'],
            missing: 'The Assistant is hidden. Press Ask AI at the bottom left to bring it back.' },
          { id: 'save', title: 'Save', target: 'save',
            say: ['**Save** writes your song to disk, and so does {mod}S. The button lights up while there are changes that are not saved.',
              'Only you save your song. A safety copy beside it (every minute, unless you change it in Options) is there for a crash.'],
            demoSay: ['**Save** writes your song to disk, and so does {mod}S. The button lights up while there are changes that are not saved.',
              'On the demo song Save stays grey: nothing real is open, so there is nothing to save.'],
            missing: 'Save is in the bar at the top and in the File menu. {mod}S works from anywhere.' },
          { id: 'engine', title: 'The engine panel', target: 'engine',
            say: ['The **engine** is the separate program that plays, records and saves. The dot on this button is lit when it is connected.',
              'Press it to start, restart or stop the engine, and to open or make a session. That is the first look. The Tour button, or the ? key, lists the short tours.'],
            missing: 'The engine button is at the top left of the window. Make the window wider to see it.' },
        ],
      },

      /* ───────────────────────────── Edit a region ───────────────────────────── */
      {
        id: 'edit-region', title: 'Edit a region', minutes: 3, needsRegions: true,
        blurb: 'Select, move, trim, split and fade a region, then undo it.',
        steps: [
          { id: 'select', title: 'Select a region', target: ['region', 'timeline'], view: 'arrange', wait: 'select-region',
            say: ['A **region** is a piece of recording on a track. Click one to select it: its outline turns bright.',
              'The steps after this one all work on the selected region.'],
            emptySay: ['This step works on a region, and this session has none yet. Import audio first: the toolbar above the tracks has Import audio…, or drop files on the lanes.',
              'Or end the tour and start it again: it then offers the demo song to practise on.'],
            doing: 'Click a region.', done: 'Selected. Its outline is bright now.',
            missing: 'Regions live in the Arrange view. Open the Arrange view, then click a coloured block.' },
          { id: 'move', title: 'Move it', target: ['region', 'timeline'], view: 'arrange', wait: 'move-region',
            say: ['Drag a region sideways to play it earlier or later. Drag it up or down to put it on another track.',
              'It snaps to the grid so it stays in time. Hold Alt (Option on a Mac) while dragging to move it freely.'],
            emptySay: ['This step works on a region, and this session has none yet. Import audio first: the toolbar above the tracks has Import audio…, or drop files on the lanes.',
              'Or end the tour and start it again: it then offers the demo song to practise on.'],
            doing: 'Drag the middle of a region a little.', done: 'Moved. {mod}Z puts it back.',
            missing: 'Open the Arrange view to move a region.' },
          { id: 'trim', title: 'Trim the start or end', target: ['region', 'timeline'], view: 'arrange', wait: 'trim-region',
            say: ['Drag the very left or right edge of a region to **trim** it: to make it shorter or longer.',
              'Trimming only hides the part you cut off. The recording itself is not deleted.'],
            emptySay: ['This step works on a region, and this session has none yet. Import audio first: the toolbar above the tracks has Import audio…, or drop files on the lanes.',
              'Or end the tour and start it again: it then offers the demo song to practise on.'],
            doing: 'Drag one edge of a region.', done: 'Trimmed.',
            missing: 'Open the Arrange view to trim a region.' },
          { id: 'split', title: 'Split it in two', target: ['region', 'timeline'], view: 'arrange', wait: 'split-region',
            say: ['To **split** a region, first click inside it where you want the cut: that puts the playhead there.',
              'Then press {mod}E. Each half becomes its own region, so you can move, mute or delete one without the other.'],
            emptySay: ['This step works on a region, and this session has none yet. Import audio first: the toolbar above the tracks has Import audio…, or drop files on the lanes.',
              'Or end the tour and start it again: it then offers the demo song to practise on.'],
            chords: ['e'], doing: 'Click inside a region, then press {mod}E.', done: 'Split. You now have two regions.',
            missing: 'Open the Arrange view to split a region.' },
          { id: 'fades', title: 'Fade the edges', target: ['region', 'timeline'], view: 'arrange', wait: 'fade-region',
            say: ['A **fade** raises or lowers the volume over the first or last moments of a region, so it does not start or stop with a click.',
              'Select a region, then drag the small square at its top-left or top-right corner.'],
            emptySay: ['This step works on a region, and this session has none yet. Import audio first: the toolbar above the tracks has Import audio…, or drop files on the lanes.',
              'Or end the tour and start it again: it then offers the demo song to practise on.'],
            doing: 'Drag a corner square of the selected region.', done: 'Faded.',
            missing: 'Open the Arrange view to fade a region.' },
          { id: 'undo', title: 'Undo anything', target: 'undoBtns', wait: 'undo',
            say: ['Edits can be undone. Press {mod}Z to undo and {mod}Shift+Z to redo.',
              'The two arrows at the top do the same.'],
            chords: ['z'], doing: 'Press {mod}Z.', done: 'Undone. Press {mod}Shift+Z to do it again.',
            missing: 'The undo arrow is at the top right of the window. {mod}Z does the same.' },
          { id: 'end', title: 'That is editing', reason: 'closing',
            say: ['That is the whole edit kit: select, move, trim, split, fade, undo.',
              'Small edits, listened to as you go, beat big ones. The Mix tour is next.'] },
        ],
      },

      /* ───────────────────────────── Mix ───────────────────────────── */
      {
        id: 'mix', title: 'Mix', minutes: 4,
        blurb: 'Faders, pan, mute and solo, sends, then add an effect and turn one knob.',
        steps: [
          { id: 'open', title: 'Open the mixer', target: 'mixerTab', wait: 'view-mixer',
            say: ['The **mixer** shows every track side by side, like the desk in a studio.',
              'Open it with the Mixer button, or with {mod}3.'],
            chords: ['3'], doing: 'Press Mixer, or {mod}3.', done: 'You are in the mixer.',
            missing: 'The view buttons are at the top of the window. Make the window wider to see them.' },
          { id: 'fader', title: 'Move a fader', target: 'fader', view: 'mixer', wait: 'fader',
            say: ['A **fader** sets how loud a track is. Drag it up for louder and down for quieter. Double-click it to put it back to 0.',
              'The number is in **dB** (decibels). 1 dB is a small change and 6 dB is a lot, so make small moves.'],
            doing: 'Drag a fader a little.', done: 'Good. Small moves are the habit to build.',
            missing: 'Open the Mixer view to see the faders.' },
          { id: 'pan', title: 'Pan a track', target: 'pan', view: 'mixer', wait: 'pan',
            say: ['**Pan** places a sound between the left and right speaker.',
              'Drag the knob up or down. Double-click it to put the sound back in the centre.'],
            doing: 'Turn a pan knob.', done: 'Panned.',
            missing: 'Open the Mixer view to see the pan knobs.' },
          { id: 'mute-solo', title: 'Mute and solo', target: 'muteSolo', view: 'mixer', wait: 'mute-solo',
            say: ['**M** mutes a track: you stop hearing it. **S** solos it: you hear only that track.',
              'They help you listen to one part at a time. They are not permanent, so press again to switch them off.'],
            doing: 'Press M or S on a track, then press it again.', done: 'Good. Press it again to switch it off.',
            missing: 'Open the Mixer view to see the mute and solo buttons.' },
          { id: 'send', title: 'Send to an effect', target: 'send', view: 'mixer', wait: 'send',
            say: ['A **send** copies some of a track to a shared effect track, called a **return**, for example a reverb. One reverb can serve many tracks.',
              'Turn a send knob up to put more of that track into the effect.'],
            doing: 'Turn a send knob.', done: 'The more send, the more of the effect you hear.',
            missing: 'This session has no send knobs. Sends feed a return track, such as a reverb, and a session without one has none.' },
          { id: 'add-device', title: 'Add an effect', target: 'addPlugin', view: 'mixer', wait: 'add-device',
            say: ['Press **+ Add plugin** on a track. A list opens: type what you look for, such as “reverb”, and click one to add it.',
              'On a real song this changes your track. {mod}Z takes it back.'],
            doing: 'Press + Add plugin and choose an effect.', done: 'Added. Look at the device chain under the main view.',
            missing: 'Press Inserts above the strips in the Mixer view to see the + Add plugin slots.' },
          { id: 'knob', title: 'Turn a knob', target: ['deviceKnob', 'devices'], panel: 'devices', wait: 'device-knob',
            say: ['Each device has knobs. Drag a knob up or down to change one setting. Hold Shift for fine steps.',
              'Watch the picture on the device change as you turn it.'],
            doing: 'Turn a knob on a device.', done: 'Good. Listen as you turn: the ear decides.',
            missing: 'The device chain is the panel under the main view. Press Devices in the bar at the bottom to open it.' },
          { id: 'end', title: 'That is mixing', reason: 'closing',
            say: ['That is the whole mixer kit: level, pan, mute and solo, sends and effects.',
              'Mixing is small moves and careful listening. {mod}Z is always there if you go too far.'] },
        ],
      },

      /* ───────────────────────────── Scan and review ───────────────────────────── */
      {
        id: 'scan-review', title: 'Scan and review', minutes: 4,
        blurb: 'Scan your song, read a fix, hear it before and after when it can be played, approve it, and put it in your song.',
        steps: [
          { id: 'open', title: 'Open Review', target: 'reviewTab', wait: 'view-review',
            say: ['**Review** measures your song, finds what may need fixing, and goes through the fixes with you. Nothing changes until you say so.',
              'Open it with the Review button, or with {mod}4.'],
            chords: ['4'], doing: 'Press Review, or {mod}4.', done: 'You are in Review.',
            missing: 'The view buttons are at the top of the window. Make the window wider to see them.' },
          { id: 'scan', title: 'Scan your song', target: ['scanConfirm', 'scanGo', 'scanning', 'scanStart'], busy: 'scanning', then: ['fixCard', 'findings'], view: 'review', wait: 'review-scanned',
            say: ['A **scan** saves your song first, then measures every track. It changes nothing in your song. A long song takes a few minutes.',
              'It asks what kind of music it is and how polished it should be. Leave that as it is when you are not sure.'],
            doing: 'Press Improve the mix, look at the questions, then press Improve the mix again.', done: 'The scan is done. The first fixes are here.',
            missing: 'This song was scanned already. Go on with the next step, or press Quick Listen at the top of Review for the first fixes.' },
          { id: 'read', title: 'Read a fix', target: ['fixCard', 'finding', 'findings'], view: 'review',
            say: ['Each card is one **fix**: what may be wrong, on which track, where in the song, and what would be done about it.',
              'The most useful fixes come first. You can write below them in plain words, for example what you want from this song.'],
            missing: 'There is no fix to read yet. Run the scan first, or press Quick Listen at the top of Review.' },
          { id: 'hear', title: 'Hear before and after', target: ['cardSides', 'cardHow', 'abSwitch'], view: 'review', wait: 'review-ab',
            say: ['**A** is your song as it is. **B** is the song with the fix. Switch between them and listen for the difference.',
              'Not every fix can be played before it is approved. The card says how you can hear it.'],
            doing: 'If the card has A and B, press B, then A.', done: 'You heard both. Which did you like?',
            missing: 'This fix has no before and after to play. You can approve it, put it in the song, listen, and take it out again.' },
          { id: 'approve', title: 'Approve or skip', target: ['cardDecide', 'approve'], view: 'review', wait: 'review-decided',
            say: ['**Approve** says yes to this fix. **Skip** says no. **Change it** lets you ask for less, more, or something else.',
              'Approving does not change your song yet. It only records your answer.'],
            doing: 'Press Approve or Skip.', done: 'Recorded. Your song has not been changed.',
            missing: 'There is no fix to answer yet. Run the scan first, or press Quick Listen at the top of Review.' },
          { id: 'apply', title: 'Put it in the song', target: ['applyBar', 'applyBtn'], view: 'review', wait: 'review-applied',
            say: ['Approved fixes wait in this bar. **Put it in the song** makes the change in the open song. **Take it out** puts back what was there.',
              'A repair of the recording itself goes into a **new version** of the song instead. Your own version stays as it is.'],
            doing: 'Press the button in the bar.', done: 'Done. Listen to the song with the fix in it.',
            missing: 'The bar appears at the top of Review when you have approved a fix that HypnoDAW can do for you.' },
          { id: 'end', title: 'That is the loop', reason: 'closing',
            say: ['That is the loop: scan, listen, decide, put it in. Nothing was changed without your yes.',
              'Scan again after a few fixes to hear what is left.'] },
        ],
      },

      /* ───────────────────────────── Ask the Assistant ───────────────────────────── */
      {
        id: 'ask-assistant', title: 'Ask the Assistant', minutes: 3,
        blurb: 'Ask a question, ask for a change, and read the card that comes back.',
        steps: [
          { id: 'where', title: 'The Assistant', target: 'assistant', view: 'arrange', panel: 'assistant',
            say: ['This is the **Assistant**. You write to it in plain words, as you would to a helper sitting next to you.',
              '{mod}K jumps to its box from anywhere.'],
            missing: 'The Assistant is hidden. Press Ask AI at the bottom left to bring it back.' },
          { id: 'ask', title: 'Ask a question', target: 'assistantBox', view: 'arrange', panel: 'assistant', wait: 'assistant-asked',
            say: ['Type a question and press Enter. For example: “What can you do?”',
              'A question only reads. It never changes your session.'],
            doing: 'Type a question and press Enter.', done: 'Asked. The answer comes straight away.',
            missing: 'The Assistant is hidden. Press Ask AI at the bottom left to bring it back.' },
          { id: 'answer', title: 'Read the answer', target: 'assistantBody', view: 'arrange', panel: 'assistant',
            say: ['Read-only answers come at once and need no approval.',
              'The small grey lines above an answer show what it looked at, so you can see what its reply is based on.'],
            missing: 'The Assistant is hidden. Press Ask AI at the bottom left to bring it back.' },
          { id: 'change', title: 'Ask for a change', target: 'assistantBox', view: 'arrange', panel: 'assistant', wait: 'assistant-card',
            say: ['Now ask for a change, for example: “Make the lead vocal sit forward”.',
              'The Assistant does not change anything yet. It shows you a card.'],
            doing: 'Ask for a change and press Enter.', done: 'A card has arrived.',
            missing: 'The Assistant is hidden. Press Ask AI at the bottom left to bring it back.' },
          { id: 'card', title: 'Read the card', target: 'card', view: 'arrange', panel: 'assistant',
            say: ['Every change arrives as a **card**: what will change, from what to what. Anything it would change is drawn in violet.',
              'Nothing happens until you press **Approve**. **Cancel** throws the card away (outside a tour, the Esc key does too).'],
            missing: 'There is no open card. Ask for a change in the step before, and the card appears here.' },
          { id: 'hear', title: 'Hear it first', target: 'hearIt', view: 'arrange', panel: 'assistant', wait: 'assistant-hear',
            say: ['**Hear it** lets you listen to the change before you decide. Press it again to go back.',
              'On a real session, Hear it really changes your open session until you press it again, cancel or approve. On the demo song it only pretends.'],
            doing: 'Press Hear it.', done: 'You are hearing the change. Press it again to hear the original.',
            missing: 'This card has no Hear it button. Cards from the app’s own Assistant ask you to approve straight away.' },
          { id: 'decide', title: 'Approve or cancel', target: 'cardApprove', view: 'arrange', panel: 'assistant', wait: 'assistant-answered',
            say: ['Press **Approve** to make the change, or **Cancel** to leave everything as it is.',
              'An approved change is one step: {mod}Z undoes it. You are always the one who decides.'],
            doing: 'Press Approve or Cancel.', done: 'Answered. That is how every change works here.',
            missing: 'There is no open card to answer.' },
        ],
      },

      /* ───────────────────────────── Save and export ───────────────────────────── */
      {
        id: 'save-export', title: 'Save and export', minutes: 3,
        blurb: 'What saved means, what a snapshot is, how to make an audio file of your mix, and how to leave safely.',
        steps: [
          { id: 'name', title: 'Saved or not?', target: 'save',
            say: ['The Save button lights up while your song has changes that are not saved.',
              'Saved work lives in a file on your computer. Between saves a safety copy is kept beside it for a crash: every minute, unless you change that in Options.'],
            demoSay: ['The Save button lights up while a song has changes that are not saved. On the demo song it stays grey.',
              'Saved work lives in a file on your computer. Between saves a safety copy is kept beside it, for a crash.'],
            missing: 'Save is in the bar at the top and in the File menu. {mod}S works from anywhere.' },
          { id: 'save', title: 'Save', target: 'save', wait: 'saved',
            say: ['Press **Save**, or {mod}S, to write your song to disk. The safety copy never touches the file you saved.',
              'To keep an older version as well, choose Save As in the File menu.'],
            demoSay: ['Press **Save**, or {mod}S, to write a song to disk.',
              'On the demo song Save stays grey: nothing real is open, so there is nothing to save.'],
            chords: ['s'], doing: 'Press Save, or {mod}S.', done: 'Saved.',
            missing: 'Save is in the bar at the top and in the File menu. {mod}S works from anywhere.' },
          { id: 'snapshots', title: 'Snapshots', target: 'browser', view: 'arrange', panel: 'browser',
            say: ['A **snapshot** is a named copy of the song at one moment. Save As writes one, and Review writes one for repaired recordings.',
              'They are listed in the Library under Snapshots, so you can go back to one.'],
            missing: 'The Library is closed. Press Library in the bar at the bottom, or {mod}Alt+B. In a narrow window, make the window wider first.' },
          { id: 'export', title: 'Make an audio file', target: 'exportBtn',
            say: ['Press **Export** (or ⇧⌘R) to bounce your mix or stems as WAV, FLAC, or MP3, or ask the Assistant to bounce it for you.',
              'The file is always a new one, never written over another, and while it bounces play and stop wait.'],
            missing: 'Export is in the bar at the top and in the File menu.' },
          { id: 'leave', title: 'Leaving safely', target: 'appNav',
            say: ['Songs, Assistant and Wiki lead back to the rest of the app.',
              'If you leave with changes that are not saved, the DAW asks first: Save, Don’t save or Cancel.'],
            missing: 'The links to the rest of the app are at the top of the window. Make the window wider to see them.' },
          { id: 'engine', title: 'Open another session', target: 'engine',
            say: ['The engine panel can open another session or make a new one. It asks about unsaved changes first, too.',
              'That is saving, and leaving, without losing anything.'],
            missing: 'The engine button is at the top left of the window. Make the window wider to see it.' },
        ],
      },
    ],
  };

  /* Keep the first-open .tour-offer clear of the Library (#browser), status bar, and topbar across all viewports,
     and allow Escape to dismiss it cleanly while returning focus. */
  if (typeof document !== 'undefined' && typeof window !== 'undefined' && typeof document.addEventListener === 'function') {
    let prevFocusBeforeOffer = null;
    const visRect = (sel) => {
      const el = document.querySelector && document.querySelector(sel);
      if (!el || !el.getBoundingClientRect) return null;
      const cs = window.getComputedStyle ? window.getComputedStyle(el) : null;
      if (cs && (cs.display === 'none' || cs.visibility === 'hidden')) return null;
      const r = el.getBoundingClientRect();
      return (r.width >= 1 && r.height >= 1) ? r : null;
    };
    const placeOffer = (el) => {
      if (!el || !el.style || !el.getBoundingClientRect) return;
      placeInCorner(el);
      clearOfHeaders(el);
    };
    /* The track headers (Mute, Solo, volume) end in the same corner: beside them, never over them */
    const clearOfHeaders = (el) => {
      const heads = visRect('.arr-headers'), body = visRect('.arr-body');
      if (!heads || !body || visRect('#noEngine')) return;
      const r = el.getBoundingClientRect(), g = 12, browserR = visRect('#browser');
      const top = Math.max(heads.top, body.top), bottom = Math.min(heads.bottom, body.bottom);
      if (!(r.left < heads.right && r.right > heads.left && r.top < bottom && r.bottom > top)) return;
      const left = heads.left - g - r.width;
      const besides = [browserR, visRect('#assistant'), visRect('#grChatHost')].filter((q) => q && q.right < heads.left + 1 && q.top < r.bottom && q.bottom > r.top);
      if (left < Math.max(0, ...besides.map((q) => q.right)) + g) return;       // no room between the chat (or the Library) and them
      el.style.left = Math.round(left) + 'px'; el.style.right = 'auto'; el.style.width = Math.round(r.width) + 'px';
    };
    const placeInCorner = (el) => {
      const vw = window.innerWidth || 1280;
      const vh = window.innerHeight || 800;
      const statusR = visRect('.status');
      const topbarR = visRect('.topbar');
      const browserR = visRect('#browser');
      const asR = visRect('#assistant');
      const genR = visRect('#genSidebar');
      const noRoom = !!genR && genR.left - 12 - 220 < (browserR ? browserR.right + 16 : 8);       // the panel is all there is: the offer waits behind it
      const wait = noRoom || !!visRect('#viewCreate') || !!visRect('#viewRemix');      // Compose and Remix fill the page with things to choose: the offer waits there too
      el.style.visibility = wait ? 'hidden' : '';
      if (wait) return;
      let minBottom = statusR ? Math.max(12, Math.ceil(vh - statusR.top) + 10) : 44;
      const topFloor = topbarR ? Math.ceil(topbarR.bottom) + 8 : 8;
      if (asR && asR.top > topFloor + 160) {
        minBottom = Math.max(minBottom, Math.ceil(vh - asR.top) + 12);
      }
      el.style.top = 'auto';
      el.style.bottom = minBottom + 'px';
      if (vw > 600) {
        const rightGap = genR ? Math.ceil(vw - genR.left) + 12 : 16;       // the Gen AI panel fills the right edge: beside it
        const maxAllowedW = browserR ? Math.max(220, Math.floor(vw - browserR.right - rightGap - 16)) : Math.min(312, vw - rightGap - 16);
        const targetW = Math.min(312, maxAllowedW);
        el.style.left = 'auto';
        el.style.right = rightGap + 'px';
        el.style.width = targetW + 'px';
      } else {
        el.style.left = '8px';
        el.style.right = '8px';
        el.style.width = 'auto';
      }
      const availH = Math.max(110, vh - minBottom - topFloor);
      el.style.maxHeight = availH + 'px';
      el.style.overflowY = 'auto';
      const or = el.getBoundingClientRect();
      if (or.top < topFloor) {
        const nextBottom = Math.max(8, vh - (topFloor + or.height));
        el.style.bottom = Math.min(minBottom, Math.max(8, nextBottom)) + 'px';
      }
      /* Final safety: if #browser is visible and still intersects on any layout, shift right of #browser */
      const over = (a, b) => a.left < b.right && a.right > b.left && a.top < b.bottom && a.bottom > b.top;
      if (!genR && browserR && over(el.getBoundingClientRect(), browserR) && vw - browserR.right >= 180) {
        el.style.left = Math.round(browserR.right + 12) + 'px';
        el.style.right = '12px';
        el.style.width = 'auto';
      }
      /* The chat is where a new person looks first: beside it, else above it, and only when there is no room at all over
         its messages - never over the line they type in or its buttons. */
      const chatR = [visRect('#assistant'), visRect('#grChatHost')].find((r) => r && over(el.getBoundingClientRect(), r));
      if (!chatR) return;
      const g = 12, h = el.getBoundingClientRect().height, leftEdge = (browserR && browserR.right < chatR.left ? browserR.right : 0) + g;
      const spot = (left, width) => { el.style.left = Math.round(left) + 'px'; el.style.right = 'auto'; el.style.width = Math.round(width) + 'px'; };
      const roomL = chatR.left - g - leftEdge, roomR = vw - g - chatR.right - g;
      if (roomL >= 200) { const w = Math.min(312, roomL); spot(chatR.left - g - w, w); }
      else if (roomR >= 200) spot(chatR.right + g, Math.min(312, roomR));
      else if (chatR.top - g - topFloor >= h) el.style.bottom = Math.ceil(vh - chatR.top + g) + 'px';
      else {
        const line = visRect('#grChatHost .hx-chat-tray') || visRect('#grChatHost .hx-chat-composer') || visRect('#assistant .as-input');
        const said = visRect('#grChatHost .hx-chat-stream');
        const floor = line ? line.top - 8 : chatR.bottom - 8;
        const under = Math.max(topFloor, Math.ceil(chatR.top) + 40);      // under the chat's own title line
        const top = said && floor - h >= said.bottom + 8 ? floor - h : under;                    // the free room under the messages, when there is some
        el.style.top = Math.round(top) + 'px';
        el.style.bottom = 'auto';
        el.style.maxHeight = Math.max(110, Math.floor(floor - top)) + 'px';
      }
    };
    /* A chat that is dragged, docked or grows says so by its size or its style: the offer moves with it at once, before
       the next picture, also on a slow computer where the event of the dock comes before the chat has its new place. */
    let chatWatch = null, watched = [];
    const watchChat = (on) => {
      if (typeof ResizeObserver !== 'function' || typeof MutationObserver !== 'function') return;
      const now = on ? ['assistant', 'grChatHost', 'app'].map((id) => document.getElementById(id)).filter(Boolean) : [];
      if (now.length === watched.length && now.every((x, i) => x === watched[i])) return;
      if (chatWatch) chatWatch.forEach((o) => o.disconnect());
      watched = now;
      chatWatch = now.length ? [new ResizeObserver(() => syncOffer()), new MutationObserver(() => syncOffer())] : null;
      now.forEach((x) => { chatWatch[0].observe(x); chatWatch[1].observe(x, { attributes: true, attributeFilter: ['class', 'style', 'hidden'] }); });
    };
    let offerTimer = 0;
    const syncOffer = () => {
      const el = document.querySelector && document.querySelector('.tour-offer');
      if (el) placeOffer(el);
      watchChat(!!el);
      if (el && !offerTimer && typeof setInterval === 'function') offerTimer = setInterval(syncOffer, 600);      // docks, views and a dragged chat move under it
      else if (!el && offerTimer) { clearInterval(offerTimer); offerTimer = 0; }
    };
    document.addEventListener('focusin', (e) => {
      const offer = document.querySelector && document.querySelector('.tour-offer');
      if (!offer) { prevFocusBeforeOffer = null; return; }
      if (e && e.target && !offer.contains(e.target)) prevFocusBeforeOffer = e.target;
    }, true);
    document.addEventListener('keydown', (e) => {
      if (!e || e.key !== 'Escape') return;
      if ((HX.modalOpen && HX.modalOpen()) || (HX.noEngineScreen && HX.noEngineScreen())) return;
      const offer = document.querySelector && document.querySelector('.tour-offer');
      if (!offer) return;
      const at = document.activeElement;       // somebody in an open panel means that panel: the offer is not theirs to answer by Escape
      const panel = at && at.closest && !offer.contains(at) && at.closest('aside:not(#browser), [role="dialog"]');
      if (panel) return;
      if (document.querySelector('.overlay:not([hidden]), .tour-card:not([hidden]), .hx-app-ov, .hx-scene-fa-pop, .hx-quant-pop, .dj-edit-pop')) return;
      if (typeof e.preventDefault === 'function') e.preventDefault();
      if (typeof e.stopPropagation === 'function') e.stopPropagation();
      const wasInside = !!(document.activeElement && offer.contains(document.activeElement));
      const declineBtn = offer.querySelector('button:not(.primary)') || offer.querySelector('button');
      if (declineBtn && typeof declineBtn.click === 'function') declineBtn.click();
      else offer.remove();
      if (wasInside) {
        const fallback = (prevFocusBeforeOffer && (!document.contains || document.contains(prevFocusBeforeOffer)))
          ? prevFocusBeforeOffer
          : (document.getElementById('btnTour') || document.querySelector('.topbar button') || document.body);
        try { if (fallback && typeof fallback.focus === 'function') fallback.focus({ preventScroll: true }); } catch (_) {}
      }
      prevFocusBeforeOffer = null;
    }, true);
    let bodyObserver = null;
    const ensureBodyObserver = () => {
      if (bodyObserver || typeof MutationObserver !== 'function' || !document.body) return;
      bodyObserver = new MutationObserver(() => syncOffer());
      bodyObserver.observe(document.body, { childList: true });
    };
    ensureBodyObserver();
    if (typeof window.addEventListener === 'function') {
      window.addEventListener('resize', syncOffer);
      window.addEventListener('DOMContentLoaded', () => {
        ensureBodyObserver();
        syncOffer();
      });
    }
    if (HX && typeof HX.on === 'function') {
      ['layoutMode', 'chat-dock', 'view'].forEach((ev) => HX.on(ev, () => { syncOffer(); setTimeout(syncOffer, 60); }));
    }
    HX._placeTourOffer = syncOffer;
  }
})();
