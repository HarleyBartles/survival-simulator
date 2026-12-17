import { createGlobalStyle } from 'styled-components'

const GlobalStyle = createGlobalStyle`
:root {
  font-family: 'DM Sans', 'Segoe UI', sans-serif;
  color: #1c2933;
  background: #f1f4f5;
  font-synthesis: none;
  text-rendering: optimizeLegibility;
  -webkit-font-smoothing: antialiased;
  --ink: #182733;
  --muted: #71808b;
  --line: #dce3e7;
  --panel: #fff;
  --navy: #18334a;
  --aqua: #74c7ff;
  --green: #3bbf9a;
  --amber: #e8a94f;
  --red: #e16c72;
  --mono: 'DM Mono', Consolas, monospace;
  font-synthesis: none;
}

* { box-sizing: border-box; }
body { margin: 0; min-width: 320px; min-height: 100vh; }
button, select, input { font: inherit; }
button { cursor: pointer; }
button:disabled { cursor: not-allowed; opacity: .55; }
.app-shell { min-height: 100vh; }

.topbar {
  height: 76px; display: flex; align-items: center; gap: 32px; padding: 0 30px;
  border-bottom: 1px solid #d9e1e5; background: #fff; position: sticky; top: 0; z-index: 10;
}
.brand { display: flex; align-items: center; gap: 12px; min-width: 215px; color: var(--ink); text-decoration: none;
  font-size: 12px; line-height: 1.15; font-weight: 800; letter-spacing: .11em; }
.brand small { display: block; margin-top: 4px; font: 9px var(--mono); letter-spacing: .13em; color: #748591; }
.brand-mark { width: 34px; height: 34px; display: grid; place-items: center; border-radius: 10px;
  background: var(--navy); color: white; font: 800 15px 'Manrope', sans-serif; }
.run-picker { display: flex; flex-direction: column; gap: 4px; min-width: 200px; }
.run-picker label, .select-wrap span, .count-wrap span, .seed-wrap span { font: 9px var(--mono); letter-spacing: .08em; color: #86939b; }
.run-picker select, .select-wrap select, .count-wrap select, .seed-wrap input {
  height: 30px; border: 0; color: var(--ink); background: transparent; font-size: 12px; outline-color: #92bdcf;
}
.top-actions { margin-left: auto; display: flex; align-items: center; gap: 18px; }
.select-wrap, .count-wrap, .seed-wrap { display: flex; flex-direction: column; gap: 2px; }
.select-wrap select { min-width: 120px; }
.provider-readiness { max-width: 245px; color: #74858e; font-size: 8px; line-height: 1.25; }
.provider-readiness.ready { color: #347d5f; }.provider-readiness.not_loaded { color: #987239; }
.provider-readiness.unsupported_version, .provider-readiness.unavailable, .provider-readiness.model_missing { color: #9b4a47; }
.count-wrap select { width: 60px; }
.seed-wrap input { width: 84px; }
.primary-button { min-height: 36px; padding: 0 14px; border: 0; border-radius: 7px; color: white;
  background: #1b3a53; font-size: 11px; font-weight: 700; transition: background .15s, transform .15s; }
.primary-button:hover { background: #28506d; transform: translateY(-1px); }
.primary-button span { margin-left: 12px; font-size: 15px; }

.welcome { max-width: 820px; margin: 9vh auto; padding: 58px 64px; position: relative; overflow: hidden;
  background: radial-gradient(circle at 92% 12%, #dff3f3 0, transparent 32%), #fff; }
.welcome::after { content: '18:00'; position: absolute; right: 54px; top: 84px; color: #eff4f4;
  font: 800 clamp(46px, 10vw, 110px) 'Manrope', sans-serif; letter-spacing: -.07em; z-index: 0; }
.welcome > * { position: relative; z-index: 1; }
.welcome h1 { margin: 20px 0; color: #19344a; font: 800 58px/1.04 'Manrope', sans-serif; letter-spacing: -.055em; }
.welcome p { max-width: 470px; margin: 0 0 28px; color: #657782; font-size: 14px; line-height: 1.7; }
.welcome-notes { display: flex; flex-wrap: wrap; gap: 16px; margin-top: 52px; padding-top: 18px; border-top: 1px solid var(--line);
  color: #8a979f; font: 9px var(--mono); letter-spacing: .04em; }

.run-strip { display: flex; align-items: center; gap: 28px; padding: 20px 30px; border-bottom: 1px solid #dce3e7; background: #f8fafb; }
.run-title { min-width: 200px; }
.eyebrow { color: #8b9aa2; font: 9px var(--mono); letter-spacing: .1em; text-transform: uppercase; }
.run-title h1 { margin: 4px 0 0; color: var(--ink); font: 700 23px 'Manrope', sans-serif; letter-spacing: -.035em; }
.time-readout { display: flex; flex-direction: column; gap: 2px; padding-left: 28px; border-left: 1px solid var(--line); }
.time-readout span, .time-readout small { color: #82909a; font: 9px var(--mono); letter-spacing: .06em; }
.time-readout strong { color: #1e3d53; font: 700 25px var(--mono); letter-spacing: -.06em; }
.run-status { display: flex; align-items: center; gap: 7px; color: #677984; font-size: 11px; text-transform: capitalize; }
.status-light { width: 7px; height: 7px; border-radius: 50%; background: #aab5bb; }
.status-light.running { background: var(--green); box-shadow: 0 0 0 4px #e6f7f1; }
.status-light.paused, .status-light.ready { background: var(--amber); box-shadow: 0 0 0 4px #fcf1df; }
.run-controls { margin-left: auto; display: flex; gap: 7px; }
.control-button { height: 34px; border: 1px solid #d5dfe4; border-radius: 6px; padding: 0 11px; color: #415560;
  background: #fff; font-size: 10px; font-weight: 600; }
.control-button:hover { border-color: #8da9b6; background: #f5f9fa; }
.play-button { border-color: #b9d7d5; color: #1b665d; background: #e9f6f3; }
.error-banner { margin: 12px 30px 0; padding: 12px 14px; display: flex; justify-content: space-between;
  border: 1px solid #f0c4c4; background: #fff4f4; border-radius: 7px; color: #9f4245; font-size: 12px; }
.error-banner button { border: 0; background: none; color: inherit; text-decoration: underline; }
.repeat-input-panel { margin: 12px 30px 0; padding: 11px 14px; border: 1px solid #dce5e7; border-radius: 7px;
  background: #f7f9fa; color: #586c76; font-size: 10px; line-height: 1.5; }
.repeat-input-panel .eyebrow { color: #647c86; }
.repeat-input-panel p { margin: 5px 0 7px; }
.repeat-input-panel ul { display: grid; gap: 5px; margin: 0; padding: 0; list-style: none; }
.repeat-input-panel li { display: flex; flex-wrap: wrap; gap: 4px 12px; }
.repeat-input-panel li strong { color: #3c5661; }
.repeat-input-panel li span { overflow-wrap: anywhere; }
.decision-banner { margin: 14px 30px 0; padding: 12px 16px; display: flex; align-items: center; gap: 12px;
  border: 1px solid #d6e9e9; border-radius: 8px; background: #eff8f7; }
.decision-icon { font-size: 20px; color: #43867d; }
.decision-banner div { display: flex; flex-direction: column; gap: 3px; }
.decision-banner strong { color: #285d58; font-size: 12px; }
.decision-banner small { color: #69837f; font-size: 10px; }
.decision-status-details { flex: 0 1 310px; min-width: 155px; color: #426b66; }
.decision-status-details summary { cursor: pointer; font-size: 10px; font-weight: 700; }
.decision-status-list { max-height: 160px; overflow: auto; margin-top: 5px; border-top: 1px solid #d6e9e9; }
.decision-status-list:focus-visible { outline: 2px solid #38877d; outline-offset: 2px; }
.decision-banner .decision-status-row { display: grid; grid-template-columns: minmax(72px, 1fr) minmax(120px, 1.5fr) auto;
  align-items: baseline; gap: 7px; padding: 4px 0; border-bottom: 1px solid #e0eeee; }
.decision-banner .decision-status-row strong, .decision-banner .decision-status-row span,
.decision-banner .decision-status-row small { overflow-wrap: anywhere; font-size: 9px; }
.decision-banner .decision-status-row strong { color: #425b59; }
.decision-banner button { margin-left: auto; height: 31px; border: 1px solid #bddbd5; border-radius: 5px; padding: 0 11px;
  color: #2b6a61; background: white; font-size: 10px; font-weight: 700; }

.workspace { display: grid; grid-template-columns: minmax(0, 1fr) 360px; gap: 20px; padding: 22px 30px 30px; align-items: start; }
.main-column { min-width: 0; }
.side-column { min-width: 0; position: sticky; top: 96px; }
.board-heading, .section-head, .panel-heading { display: flex; justify-content: space-between; align-items: center; }
.board-heading { margin: 0 0 11px; }
.board-heading h2, .section-head h2, .panel-heading h2 { margin: 3px 0 0; color: #243742; font: 700 17px 'Manrope', sans-serif; letter-spacing: -.025em; }
.board-meta { display: flex; align-items: center; gap: 14px; color: #7a8992; font-size: 10px; }
.board-meta select { padding: 6px 8px; border: 1px solid var(--line); border-radius: 5px; background: #fff; color: #495c68; font-size: 10px; }
.panel { border: 1px solid #e0e6e9; border-radius: 9px; background: var(--panel); box-shadow: 0 2px 8px #263d4a08; }
.map-panel { overflow: hidden; }
.legend { height: 42px; padding: 0 16px; display: flex; align-items: center; flex-wrap: wrap; gap: 17px;
  border-bottom: 1px solid #edf0f1; color: #72818b; font-size: 9px; }
.legend > span { display: inline-flex; align-items: center; gap: 6px; }
.legend-dot, .legend-ring { width: 10px; height: 10px; display: inline-block; border-radius: 50%; }
.legend-dot.guest { background: var(--aqua); border: 1px solid #3994c9; }
.legend-dot.staff { background: var(--navy); border: 1px solid #0d1e2b; }
.legend-ring { border: 2px solid var(--green); }
.legend-ring.moving { border-color: #53aee0; }.legend-ring.working { border-color: var(--amber); }.legend-ring.danger { border-color: var(--red); }
.map-tools { min-height: 38px; padding: 4px 12px; display: flex; align-items: center; justify-content: flex-end; gap: 7px;
  border-bottom: 1px solid #edf0f1; background: #fbfcfc; }
.map-tools button { min-width: 30px; padding: 5px 8px; border: 1px solid var(--line); border-radius: 5px;
  color: #536974; background: #fff; font-size: 10px; }
.map-tools output { min-width: 38px; color: #798990; text-align: center; font: 9px var(--mono); }
.map-scroll { max-height: min(70vh, 690px); overflow: auto; background: #f8faf9; }
.hotel-map { display: block; }
.map-unavailable { min-height: 260px; display: grid; place-items: center; padding: 24px; color: #667980; text-align: center; }
.space-footprint { fill: #fff; stroke: #71858d; stroke-width: 3; }
.space-footprint.service-space { fill: #f3f7f4; }
.space-footprint.corridor-space { fill: #e9eff0; }
.door-gap { stroke: #f8faf9; stroke-width: 9; }
.door-leaf { stroke: #9a724e; stroke-width: 2; }
.planned-route { fill: none; stroke: #3b92bf; stroke-width: 4; stroke-dasharray: 12 8; opacity: .42; pointer-events: none; }
.planned-route.current-leg { stroke-width: 6; opacity: .82; }
.planned-stair-label { fill: #287ba2; font: 600 9px var(--mono); paint-order: stroke; stroke: #f8faf9; stroke-width: 4px; }
.space-label { text-anchor: start; fill: #435966; font: 600 10px 'DM Sans', sans-serif; }
.occupancy-label { fill: #809098; font: 8px var(--mono); }
.occupancy-label.over-capacity { fill: #b33131; font-weight: 700; }
.activity-label { fill: #9aa9b0; font: 8px var(--mono); }
.floor-caption { fill: #acb8bd; font: 9px var(--mono); letter-spacing: .1em; }
.person-marker { cursor: pointer; outline: none; }
.marker-ring { fill: #fff; stroke-width: 2; transition: r .15s; }
.marker-ring.guest { stroke: var(--green); }.marker-ring.staff { stroke: var(--green); }
.marker-ring.moving { stroke: #4caad9; }.marker-ring.working { stroke: var(--amber); }.marker-ring.idle { stroke: var(--green); }
.marker-core.guest { fill: var(--aqua); stroke: #2783b8; stroke-width: .7; }
.marker-core.staff { fill: var(--navy); stroke: #0a1d2b; stroke-width: .7; }
.person-marker:hover .marker-ring, .person-marker:focus .marker-ring { stroke-width: 3.5; }
.map-caption { display: flex; justify-content: space-between; padding: 9px 14px; border-top: 1px solid #edf0f1;
  color: #98a4aa; font-size: 9px; }

.lower-grid { display: grid; grid-template-columns: minmax(220px, .78fr) minmax(230px, .82fr) minmax(300px, 1.2fr); gap: 14px; margin-top: 16px; }
.people-panel, .timeline-panel { overflow: hidden; }
.section-head { padding: 14px 15px 11px; border-bottom: 1px solid #edf0f1; }
.count-pill { min-width: 22px; height: 22px; display: grid; place-items: center; border-radius: 20px; color: #758892;
  background: #f0f4f5; font: 9px var(--mono); }
.people-list, .timeline-list { max-height: 395px; overflow-y: auto; }
.person-row { width: 100%; display: flex; align-items: center; gap: 9px; text-align: left; padding: 9px 13px;
  border: 0; border-bottom: 1px solid #f0f3f4; background: #fff; color: var(--ink); }
.person-row:hover, .person-row.selected { background: #f2f8f9; }
.mini-person { width: 13px; height: 13px; border: 2px solid var(--green); border-radius: 50%; display: grid; place-items: center; flex: 0 0 auto; }
.mini-person.guest { background: var(--aqua); }.mini-person.staff { background: var(--navy); }
.mini-person i { width: 4px; height: 4px; border-radius: 50%; background: transparent; }
.mini-person i.travel { background: #50a8d7; }.mini-person i.service { background: var(--amber); }
.person-row-copy { min-width: 0; display: flex; flex-direction: column; gap: 2px; }
.person-row-copy strong { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 10px; font-weight: 600; }
.person-row-copy small { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: #88969e; font-size: 9px; }
.person-row-need { margin-left: auto; color: #84929b; font: 9px var(--mono); }
.timeline-item { display: grid; grid-template-columns: 15px 1fr; gap: 9px; padding: 10px 14px 8px; border-bottom: 1px solid #f0f3f4; }
.timeline-marker { display: flex; justify-content: center; padding-top: 4px; }
.timeline-marker i { width: 7px; height: 7px; border-radius: 50%; background: #8ec7c0; box-shadow: 0 0 0 3px #e7f5f2; }
.timeline-marker i.decision { background: #d3a2da; box-shadow: 0 0 0 3px #f4eaf5; }
.timeline-top { display: flex; justify-content: space-between; gap: 8px; }
.timeline-top strong { color: #455a66; font-size: 10px; font-weight: 600; text-transform: capitalize; }
.timeline-top time { flex: 0 0 auto; color: #96a2a8; font: 9px var(--mono); }
.timeline-item p { margin: 3px 0 0; color: #89979e; font-size: 9px; }
.timeline-item small { color: #6a8c99; font: 8px var(--mono); }
.recorded-playback { display: grid; gap: 8px; margin: 10px; padding: 10px; border: 1px solid #d9e7e9; border-radius: 8px; background: #f7fbfb; }
.recorded-playback > div:first-child > strong { color: #294957; font-size: 11px; }
.recorded-playback p { margin: 3px 0 0; color: #71838b; font-size: 9px; line-height: 1.45; }
.recorded-playback-controls { display: flex; flex-wrap: wrap; gap: 5px; }
.recorded-playback-controls .control-button { padding: 5px 7px; font-size: 9px; }
.recorded-playback-boundary, .recorded-playback-note { color: #6a8c99 !important; font: 8px var(--mono); }
.recorded-playback-current { display: grid; gap: 4px; padding: 8px; border: 1px solid #c9dce4; border-radius: 6px; background: white; }
.recorded-playback-current > small { color: #6a8c99; font: 8px var(--mono); }
.recorded-playback-current p { color: #455a66; font-size: 10px; }
.recorded-playback-current > small:last-child { line-height: 1.4; }
.historical-person-state { display: grid; gap: 6px; padding: 9px; border: 1px solid #d4e2e5; border-radius: 6px; background: #fff; }
.historical-person-state-head { display: flex; flex-wrap: wrap; align-items: baseline; justify-content: space-between; gap: 4px 10px; }
.historical-person-state-head strong { color: #294957; font-size: 10px; }
.historical-person-state-head small, .historical-person-state-coverage { color: #72858d; font: 8px var(--mono); }
.historical-person-state p { margin: 0; color: #617680; font-size: 9px; line-height: 1.45; }
.historical-person-state-facts { display: grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); gap: 8px; }
.historical-person-state-facts span { display: grid; gap: 3px; }
.historical-person-state-facts span small { color: #72858d; font: 8px var(--mono); }
.historical-person-state-facts span strong { color: #334e59; font-size: 10px; font-weight: 600; overflow-wrap: anywhere; }
.historical-person-state-coverage { grid-column: 1 / -1; line-height: 1.4; }
.historical-person-state-boundary { border-top: 1px solid #edf1f2; padding-top: 5px; }
.timeline-item.playback-selected { border-left: 3px solid var(--aqua); background: #f2f8f9; }

.person-panel { padding: 17px; max-height: calc(100vh - 110px); display: flex; flex-direction: column; }
.person-panel .panel-heading { align-items: flex-start; }
.person-panel h2 { margin-top: 4px; font-size: 20px; }
.work-task-card { display: grid; gap: 5px; margin-top: 12px; padding-top: 10px; border-top: 1px solid #e5ecee; }
.work-task-card > span { color: #71838b; font-size: 11px; }
.offered-task-card { padding: 9px; border: 1px solid #c9dce4; border-radius: 6px; background: #f1f8fb; }
.meal-seat-wait-card { padding: 9px; border: 1px solid #ead6b6; border-radius: 6px; background: #fffaf1; }
.meal-seat-wait-card .eyebrow { color: #927044; }
.tasks-panel { padding: 15px; }
.task-list { display: grid; gap: 9px; max-height: 380px; overflow-y: auto; }
.task-row { display: grid; gap: 4px; padding: 9px; border: 1px solid #e3eaec; border-radius: 8px; }
.task-row strong { font-size: 12px; }
.task-row span, .task-row small { color: #71838b; font-size: 10px; }
.task-row small { line-height: 1.45; }
.meal-status-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; margin-bottom: 10px; }
.meal-status-grid > div { display: grid; gap: 2px; padding: 8px; border-radius: 6px; background: #f3f7f7; }
.meal-status-grid strong { color: #294957; font: 600 15px var(--mono); }
.meal-status-grid span, .meal-seat-row span { color: #71838b; font-size: 9px; }
.meal-seat-list, .meal-preparation-list { display: grid; gap: 5px; margin-bottom: 10px; }
.meal-seat-row { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 3px 8px; padding: 7px 8px; border: 1px solid #e3eaec; border-radius: 6px; }
.meal-seat-row strong { grid-column: 1 / -1; font-size: 10px; font-weight: 600; }
.icon-button { width: 26px; height: 26px; border: 1px solid var(--line); border-radius: 6px; background: white; color: #819099; font-size: 17px; line-height: 1; }
.profile-tags { display: flex; flex-wrap: wrap; gap: 5px; padding: 12px 0 14px; border-bottom: 1px solid #edf0f1; }
.profile-tags span { padding: 4px 7px; border-radius: 4px; background: #f1f5f6; color: #687a84; font-size: 9px; }
.profile-tags .wet-tag { color: #2476a2; background: #e4f3fa; }
.staff-schedule-card { display: grid; gap: 5px; margin-top: 10px; padding: 9px 10px; border: 1px solid #e2e9eb; border-radius: 7px; background: #f8fafb; color: #687a84; font-size: 9px; }
.staff-schedule-card .eyebrow { color: #4e7581; }
.person-panel h3 { margin: 15px 0 9px; color: #60727c; font: 600 10px var(--mono); letter-spacing: .07em; text-transform: uppercase; }
.pressure-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 10px 12px; }
.pressure-label { display: flex; justify-content: space-between; color: #7c8c94; font-size: 9px; text-transform: capitalize; }
.pressure-label b { color: #52636d; font: 9px var(--mono); }
.pressure-track { height: 4px; margin-top: 5px; background: #edf1f2; border-radius: 5px; overflow: hidden; }
.pressure-fill { height: 100%; border-radius: 5px; background: #5eb7d2; }
.pressure-fill.thirst { background: #61a8ce; }.pressure-fill.fatigue { background: #c5a8d9; }
.pressure-fill.recreation { background: #e4b35d; }.pressure-fill.danger { background: var(--red); }
.intent-card { margin-top: 16px; padding: 12px; border: 1px solid #e2e9eb; border-radius: 7px; background: #f8fafb; }
.intent-card strong { display: block; margin-top: 5px; color: #334c59; font-size: 11px; line-height: 1.45; }
.activity-line { display: flex; flex-direction: column; gap: 4px; margin-top: 10px; padding-top: 8px; border-top: 1px solid #e6ecee; color: #819098; font-size: 9px; }
.activity-state { color: #468da6; font: 9px var(--mono); text-transform: uppercase; }.activity-state.service { color: #a87b30; }
.detail-scroll { overflow-y: auto; min-height: 0; }
.fact-list { display: flex; flex-direction: column; gap: 6px; }
.fact-card { padding: 8px 9px; border: 1px solid #edf0f1; border-radius: 6px; background: #fff; }
.fact-main { display: flex; justify-content: space-between; gap: 7px; color: #526672; font-size: 9px; }
.fact-main strong { text-transform: capitalize; }.fact-main span { color: #758690; text-align: right; overflow-wrap: anywhere; }
.fact-source { margin-top: 4px; color: #9aa5aa; font: 8px/1.4 var(--mono); overflow-wrap: anywhere; }
.provider-attempt-list { display: grid; gap: 3px; margin-top: 6px; padding-top: 5px; border-top: 1px solid #edf0f1;
  color: #72838b; font: 8px/1.35 var(--mono); }
.provider-attempt-list strong { color: #526c76; font: 600 8px/1.35 var(--mono); }
.muted { color: #98a4aa; font-size: 10px; }
.empty-panel { min-height: 270px; justify-content: center; align-items: flex-start; }
.empty-panel h2 { margin: 5px 0; }.empty-panel p { color: #8c9aa1; font-size: 11px; line-height: 1.6; }
.empty-icon { color: #77abb6; font-size: 25px; }
.app-footer { display: flex; justify-content: space-between; padding: 12px 30px 20px; color: #98a4aa; font: 9px var(--mono); }

@media (max-width: 1100px) {
  .topbar { gap: 15px; padding: 0 16px; }.brand { min-width: auto; }.run-picker { min-width: 140px; }
  .top-actions { gap: 9px; }.workspace { grid-template-columns: minmax(0, 1fr) 315px; padding-inline: 16px; }
  .run-strip { padding-inline: 16px; gap: 16px; }.run-title { min-width: 155px; }
}
@media (max-width: 820px) {
  .topbar { height: auto; min-height: 70px; flex-wrap: wrap; padding: 12px 14px; }
  .top-actions { width: 100%; justify-content: space-between; order: 3; }.run-picker { margin-left: auto; }
  .workspace { display: flex; flex-direction: column; padding: 15px 12px; }.main-column, .side-column { width: 100%; }
  .side-column { position: static; }.person-panel { max-height: none; }
  .run-strip { flex-wrap: wrap; }.run-controls { width: 100%; margin-left: 0; }
  .lower-grid { grid-template-columns: 1fr; }.board-meta { gap: 7px; }
}
@media (max-width: 520px) {
  .brand { font-size: 10px; }.run-picker { min-width: 120px; }.top-actions { gap: 8px; }
  .select-wrap { display: none; }.primary-button { padding-inline: 9px; font-size: 10px; }
  .seed-wrap input { width: 62px; }.welcome { margin: 20px 12px; padding: 32px 22px; }.welcome h1 { font-size: 44px; }
  .run-strip { padding: 14px 12px; }.time-readout { padding-left: 12px; }.run-title h1 { font-size: 19px; }
  .board-heading { align-items: flex-end; }.board-meta > span:nth-child(2) { display: none; }
  .legend { height: auto; min-height: 42px; gap: 9px; padding-block: 9px; }.map-caption { gap: 8px; font-size: 8px; }
  .app-footer { padding-inline: 12px; font-size: 8px; gap: 10px; }.decision-banner { margin-inline: 12px; }
  .repeat-input-panel { margin-inline: 12px; }
}

.app-navigation { display: flex; gap: 8px; padding: 10px 30px; border-bottom: 1px solid var(--line); background: #f8fafb; }
.app-navigation a, .dashboard-tabs button { padding: 8px 12px; border: 1px solid transparent; border-radius: 6px; color: #50636d; background: transparent; font-size: 12px; text-decoration: none; }
.app-navigation a[aria-current="page"], .dashboard-tabs button[aria-current="page"] { border-color: #cbdde1; color: #1e5964; background: #eaf4f4; font-weight: 700; }
.app-navigation a:focus-visible, .dashboard-tabs button:focus-visible { outline: 3px solid #3988a3; outline-offset: 2px; }
.manager-dashboard { padding-bottom: 26px; }
.dashboard-tabs { display: flex; gap: 4px; padding: 12px 30px 0; border-bottom: 1px solid var(--line); background: white; }
.dashboard-tabs button { cursor: pointer; }
.manager-dashboard-content { display: grid; gap: 14px; padding: 20px 30px; }
.dashboard-heading, .dashboard-card-heading { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.dashboard-heading h1 { margin: 3px 0 0; color: var(--ink); font-size: 23px; }
.dashboard-heading h2, .dashboard-section h2, .dashboard-cross-stage h2 { margin: 0; color: #243742; font-size: 16px; }
.dashboard-source, .dashboard-muted { color: #84939a; font-size: 10px; overflow-wrap: anywhere; }
.dashboard-summary { display: flex; flex-wrap: wrap; gap: 10px 18px; margin: 0; padding: 12px 15px; border: 1px solid var(--line); border-radius: 8px; background: white; color: #687983; font-size: 11px; }
.dashboard-summary strong { color: #2a4552; }
.dashboard-stage-list, .dashboard-session-list, .dashboard-slices, .dashboard-queue, .dashboard-questions { display: grid; gap: 10px; }
.dashboard-stage, .dashboard-session, .dashboard-section, .dashboard-cross-stage { padding: 15px; }
.dashboard-stage > p, .dashboard-slice p, .dashboard-session p { color: #627681; font-size: 12px; line-height: 1.5; }
.dashboard-counts { display: flex; flex-wrap: wrap; gap: 12px; color: #71828b; font-size: 10px; }
.dashboard-badge { padding: 4px 8px; border-radius: 20px; color: #536770; background: #eef2f3; font-size: 9px; text-transform: capitalize; }
.dashboard-badge.active { color: #23715c; background: #e7f6ef; }.dashboard-badge.blocked, .dashboard-badge.needs_check { color: #965b21; background: #fff1dc; }
.dashboard-badge.done, .dashboard-badge.complete { color: #486a8d; background: #eaf1f8; }
.dashboard-slice { display: grid; gap: 3px; padding: 10px; border: 1px solid #e8edef; border-radius: 6px; background: #fbfcfc; }
.dashboard-slice p { margin: 2px 0; }.dashboard-slice small, .dashboard-session small { color: #71838b; font-size: 10px; }
.dashboard-warning-text, .dashboard-warnings { color: #925d2e !important; }
.dashboard-section { display: grid; gap: 10px; }.dashboard-section > .dashboard-muted { margin: 0; }
.dashboard-warnings { margin: 0; padding: 9px 12px 9px 28px; border: 1px solid #f0d6aa; border-radius: 6px; background: #fff9ed; font-size: 11px; }
.dashboard-completed { border-top: 1px solid var(--line); padding-top: 10px; color: #566b76; font-size: 11px; }
.dashboard-completed summary { cursor: pointer; font-weight: 600; }.dashboard-completed li { margin: 7px 0; }
.dashboard-empty { margin: 14px 30px 0; padding: 13px 15px; border: 1px solid #e4e9eb; border-radius: 7px; background: white; color: #647681; font-size: 12px; }
.dashboard-error { color: #9f4245; border-color: #f0c4c4; background: #fff4f4; }
.dashboard-updated { display: grid; gap: 8px; margin: 0 30px; padding-top: 10px; border-top: 1px solid var(--line); color: #87959b; font: 9px var(--mono); }
.dashboard-updated dl { display: flex; flex-wrap: wrap; gap: 8px 16px; margin: 0; }
.dashboard-updated dl div { display: flex; flex-wrap: wrap; gap: 4px; }
.dashboard-updated dt { color: #607682; }.dashboard-updated dd { margin: 0; overflow-wrap: anywhere; }
@media (max-width: 820px) { .app-navigation { padding-inline: 14px; }.dashboard-tabs { padding-inline: 14px; }.manager-dashboard-content { padding: 15px 12px; }.dashboard-empty { margin-inline: 12px; }.dashboard-updated { margin-inline: 12px; }.dashboard-heading { align-items: flex-start; flex-direction: column; } }


@media (max-width: 1100px) {
  .topbar { gap: 15px; padding: 0 16px; }
}

@media (max-width: 820px) {
  .app-navigation { padding-inline: 14px; }
}

@media (max-width: 520px) {
  .app-footer { padding-inline: 12px; }
}


`
export default GlobalStyle
