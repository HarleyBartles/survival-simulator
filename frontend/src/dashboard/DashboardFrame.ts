import styled from 'styled-components'

const DashboardFrame = styled.section`
padding-bottom: 26px;
.dashboard-tabs { display: flex; gap: 4px; padding: 12px 30px 0; border-bottom: 1px solid var(--line); background: white; }
.dashboard-tabs a { cursor: pointer; }
.manager-dashboard-content { display: grid; gap: 14px; padding: 20px 30px; }
.dashboard-heading, .dashboard-card-heading { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.dashboard-heading h1 { margin: 3px 0 0; color: var(--ink); font-size: 23px; }
.dashboard-heading h2, .dashboard-section h2, .dashboard-cross-stage h2 { margin: 0; color: #243742; font-size: 16px; }
.dashboard-source, .dashboard-muted { color: #84939a; font-size: 10px; overflow-wrap: anywhere; }
.dashboard-summary { display: flex; flex-wrap: wrap; gap: 10px 18px; margin: 0; padding: 12px 15px; border: 1px solid var(--line); border-radius: 8px; background: white; color: #687983; font-size: 11px; }
.dashboard-summary strong { color: #2a4552; }
.dashboard-stage-list, .dashboard-session-list, .dashboard-slices, .dashboard-queue, .dashboard-questions { display: grid; gap: 10px; }
.dashboard-stage, .dashboard-session, .dashboard-section, .dashboard-cross-stage { padding: 15px; }
.dashboard-completed-stage > summary { cursor: pointer; list-style-position: inside; }
.dashboard-completed-stage > summary .dashboard-card-heading { display: inline-flex; width: calc(100% - 20px); vertical-align: middle; }
.dashboard-session-details { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 9px 16px; margin: 0; }
.dashboard-session-details dt { color: #607682; font-size: 10px; font-weight: 700; }
.dashboard-session-details dd { margin: 2px 0 0; color: #243742; font-size: 11px; overflow-wrap: anywhere; }
.dashboard-table-wrap { overflow-x: auto; }
.dashboard-table-wrap table { width: 100%; border-collapse: collapse; font-size: 10px; }
.dashboard-table-wrap th, .dashboard-table-wrap td { padding: 7px; border-bottom: 1px solid #e8edef; text-align: left; vertical-align: top; }
.dashboard-table-wrap th { color: #607682; white-space: nowrap; }
.dashboard-section h3 { margin: 0; color: #243742; font-size: 12px; }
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
.dashboard-tabs a { padding: 8px 12px; border: 1px solid transparent; border-radius: 6px; color: #50636d; text-decoration: none; background: transparent; font-size: 12px; }
.dashboard-tabs a[aria-current="page"] { border-color: #cbdde1; color: #1e5964; background: #eaf4f4; font-weight: 700; }
.dashboard-tabs a:focus-visible { outline: 3px solid #3988a3; outline-offset: 2px; }
@media (max-width: 820px) { .dashboard-tabs { padding-inline: 14px; }.manager-dashboard-content { padding: 15px 12px; }.dashboard-empty, .dashboard-updated { margin-inline: 12px; }.dashboard-heading { align-items: flex-start; flex-direction: column; } }
`

export default DashboardFrame
