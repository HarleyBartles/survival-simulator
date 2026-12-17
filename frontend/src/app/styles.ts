import { createGlobalStyle, styled } from 'styled-components'

export const GlobalStyle = createGlobalStyle`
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
}
* { box-sizing: border-box; }
body { margin: 0; min-width: 320px; min-height: 100vh; }
button, select, input { font: inherit; }
button { cursor: pointer; }
button:disabled { cursor: not-allowed; opacity: .55; }
`

export const AppFrame = styled.main`
  min-height: 100vh;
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
.app-navigation { display: flex; gap: 8px; padding: 10px 30px; border-bottom: 1px solid var(--line); background: #f8fafb; }
.app-navigation a { padding: 8px 12px; border: 1px solid transparent; border-radius: 6px; color: #50636d; background: transparent; font-size: 12px; text-decoration: none; }
.app-navigation a[aria-current="page"] { border-color: #cbdde1; color: #1e5964; background: #eaf4f4; font-weight: 700; }
.app-navigation a:focus-visible { outline: 3px solid #3988a3; outline-offset: 2px; }
.error-banner { margin: 12px 30px 0; padding: 12px 14px; display: flex; justify-content: space-between; border: 1px solid #f0c4c4; background: #fff4f4; border-radius: 7px; color: #9f4245; font-size: 12px; }
.error-banner button { border: 0; background: none; color: inherit; text-decoration: underline; }
@media (max-width: 1100px) { .topbar { gap: 15px; padding: 0 16px; }.brand { min-width: auto; }.run-picker { min-width: 140px; }.top-actions { gap: 9px; } }
@media (max-width: 820px) { .topbar { height: auto; min-height: 70px; flex-wrap: wrap; padding: 12px 14px; }.top-actions { width: 100%; justify-content: space-between; order: 3; }.run-picker { margin-left: auto; }.app-navigation { padding-inline: 14px; } }
@media (max-width: 520px) { .brand { font-size: 10px; }.run-picker { min-width: 120px; }.top-actions { gap: 8px; }.select-wrap { display: none; }.primary-button { padding-inline: 9px; font-size: 10px; }.seed-wrap input { width: 62px; } }
`
