# 0139: Android mobile chrome and recovery refresh

- Date: 2026-12-02
- Status: confirmed
- Phase: mobile chat parity and recovery
- Source: incident 015; Android showed the orb document controls in chat and recovery options reverted after refresh

## Question

Why does Android show duplicate prompt/mode/suggestion controls and why does
the recovery card lose its checked state on refresh?

## Finding

The orb HTML includes its own prompt bar, mode controls, and suggestion chips.
The app hid them only through `injectedJavaScriptBeforeContentLoaded`; the
official React Native WebView reference says this injection is not fully
reliable on Android. The live bridge also equated any active turn with the
failed turn becoming active again, even when the active work belonged to a
different session. Mobile refreshes every 1.5 seconds and merges terminal
history, making that downgrade visible shortly after the status action.

Evidence: `OrbView.tsx`, `orbCss.ts`, `orbPage.json`, `mobile_bridge.py`, and
`index.tsx`. WebView platform note:
[React Native WebView reference](https://github.com/react-native-webview/react-native-webview/blob/master/docs/Reference.md#injectedjavascriptbeforecontentloaded).

## Consequence

Embed the chrome-hiding CSS in the orb HTML source so it applies on first paint,
and keep runtime injection as a fallback. Compute recovery status from the
failed turn's own saved status during refresh. Keep global active-work checks at
the action-start boundary, where they prevent concurrent recovery work.
