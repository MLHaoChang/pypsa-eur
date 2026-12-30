# Continuous voice UX and interruption

Status: ready-for-agent; audit 2026-11-19: 03a merged (#1657); left: continuous voice UI, captions, live-mode lifecycle, mute/end, media acceptance (need 01); partly done (#1657, #1063, #1183), checked 2026-12-30; left: Parts of the continuous voice screen exist, but there is no shipped audio link, no mute control and no real-device test.
Progress: Presence-led Live grid node shipped; no continuous media, real-device gates or speech transport; blocked on issue 01
Type: task
Blocked by: 02, 08, 09 (typed UI); 01, 11 (media/monitoring acceptance)

Implement steps 2 and 4's UI in [the plan](../../../docs/superpowers/plans/2026-10-10-live-voice-conversation.md).
The floating Compose/Dictate/Live presence is [issue 12](12-companion-launcher.md)
and can land before media. This issue owns continuous conversation. Live stays
on the page the user is already using: the companion lights up, a short caption
sits beside it, and the shared harness navigates, creates, and announces
downloads there. Confirmation is a card beside the companion. Live does not
open the console. The console remains the typed composer, uploads, history,
and reviewed dictation.
Begin the persistent assistant dock redesign using typed chat after issue 02;
media-dependent acceptance requires issue 01. Add project/run context, inline
evidence/progress/download/confirmation cards and natural request-driven navigation.
Add independent live-mode lifecycle, captions, input/output audio, mute/end,
playback stop and distinct task cancellation. Retain reviewed dictation and typed
fallback. Cover stale grants, echo/autoplay, navigation and validated project rebind.
Cover all mapped panels/result tabs/editors/filters/selections, cursor monitoring
and versioned results refresh. Newer user navigation wins over notifications.
Keep durable current-view and discussed-result context distinct.

Done when Chromium integration and real-device gates pass; microphone/speaker
resources close on every exit. See [spec](../spec.md).

## Comments

- 2026-11-23 status sweep: landed in #1657 (d6e60d7f5d): 03a current-view. Remains: continuous voice UI, captions, lifecycle, mute/end, media acceptance.
