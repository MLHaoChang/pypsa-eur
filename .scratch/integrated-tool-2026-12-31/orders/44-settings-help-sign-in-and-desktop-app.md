# Settings, help, sign-in and desktop app

## Order (page lead, 31 December 2026; read on master afd1f0c6; shared rules in `../page-orders.md`)

The library pages (LIBRARY-DESIGN-1, tasks 78 and 79) are not in this order; they get theirs when the library pages are drawn.

**Files today:** `pages/LocalSettings.tsx` (232), `pages/AccountPage.tsx`, `layout/SettingsButton.tsx`, `UserMenu.tsx`, `pages/admin/` (`AdminLayout`, `OrgsPage`, `UsersPage` 407, `LegacyMigratePage` 301, `EmailSettingsPage`, `LiveFetchPage` 520, `liveFetchWords.ts`), `pages/auth/` (`AuthSplitLayout`, `LoginPage`, `PasswordTokenPage`, `SetPasswordPage`, `ResetPasswordPage`), `auth/` (12 files: providers, gates, requests; logic, kept), `public/login.html`, `spa.html`, `vite.auth-gate.ts`, `components/AssistantModelSettings.tsx` (902), `McpServerSettings.tsx`, `components/memory/` (`MemoryDialog`, `MemoryCard`, `MemoryEditForm`, `MemoryHistory`, `ParameterMemory`, `DreamReview`), `catalogue/GuideDrawer.tsx` (369) with `guideModel.ts`, `guideStore.ts`, `searchIndex.ts`, `openParameter.ts`, `panelPlan.ts`, `components/GuidedTour.tsx`, `hooks/useRunNotifications.ts`, `useLocalSettings.ts`, `useLLMSettings.ts`, the desktop wrapper (`pypsa-gui.spec`, start scripts).

**New in `pages/settings/` and `pages/signin/`; every protection of today stays where it is (the gates in `auth/` and on the server are not rebuilt)**

| Page | Props and data | Functions | Replaces, deleted in the same slice |
|---|---|---|---|
| `SignIn` | sign in and out; set or reset a password from an emailed link; the token leaves the address bar and is still sent; the page holds no credential | H26, H27 | `pages/auth/`, `public/login.html` look (its text stays identical to `index.html`'s gate, see `brand.theme` test) |
| `Account` | my account, workspaces and role in plain words, change password; browser notice when a calculation finishes | H28, A82 | `AccountPage.tsx`, `UserMenu.tsx` |
| `Assistant` settings | model profiles and keys (a stored key is never shown, only "set" or "not set"); model for memory reviews; outside tool servers; let an outside agent use this app; own skills; memories: browse, edit, retire, share | H34, H36, H37, H38, H39, H48, H64 | `AssistantModelSettings.tsx`, `McpServerSettings.tsx`, the look of `components/memory/` dialogs |
| `Calculation` settings | which solvers are installed and allowed; release a stuck calculation lock; pause or resume the whole queue | D14, D04, D09 | those parts of `LocalSettings.tsx` and of the old queue panel |
| `Prices` service | store the access token of the price service; switch price fetching on or off for an organisation or for all | B48, B49 | that part of `LiveFetchPage.tsx` and `LocalSettings.tsx` |
| `Admin` | organisations; invite users, resend or revoke; assign older projects on disk to an organisation; email set-up with a test mail; the assistant's live web lookup with who may switch it on | H29, H30, H31, H32, H33 | `pages/admin/` |
| `Help` | the parameter guide; see and filter parameters by purpose and depth; where a value came from and why (the page behind every source mark, TEMPLATE-LINK-1); tours | A30, A31, A32, H77 | `catalogue/GuideDrawer.tsx`, `GuidedTour.tsx` |
| `Desktop` | start, one instance only, downloads, where the log is (show or copy) | H35, N14 | the desktop part of `LocalSettings.tsx` |

Settings, help and library never mark a step as current in the step list.

**States:** signed out; link expired or used; wrong current password (the server's sentence); server busy (nobody is signed out); no key set; a member who may not set keys (told whom to ask, no form); an outage (shown, not "not for you"); desktop and web builds (web has no local settings and makes no request for them); admin of one organisation and super-admin (each sees only their pages); nothing to migrate; email not set up; view only does not apply here, roles do.

**Tests** (`../tests-replaced.md` S5, A5): keys and members keep today's protections, each proven again on the new page: signed-out users reach only the sign-in pages and the gate fails closed; a stored key is never requested back or displayed; only a super-admin sets the key and the live lookup, and an admin can always switch the lookup off; an invite link is shown once; a member's pages make no forbidden request; sign-out clears the user even if the request fails and drops the user's caches; a busy server signs nobody out; a memory names no project the user cannot open; the password token leaves the address bar; the guide opens the right field with Back; contrast of the sign-in page in both themes. Security reads every slice.

Three behaviours that land on today's page before this task (a small change by another builder, 31 December) are kept and tested again here: the Anthropic preset has a locked address and the server refuses another one with its reason, while a stored profile that has one stays unchanged and says so; a custom OpenAI-compatible profile needs its base address; a rejected key names the model and where to check it.

**Pictures:** sign-in, set password, account, each settings page, admin pages, help with one parameter and with "where this value comes from"; member, admin and super-admin; desktop; both themes; phone (sign-in and account).

**Slices:** (1) `SignIn`, `Account`; deletes `pages/auth/`, `AccountPage.tsx`, about 1,200; (2) `Assistant` settings; deletes `AssistantModelSettings.tsx`, about 1,400; (3) `Admin`, `Prices` service; deletes `pages/admin/`, about 1,400; (4) `Help` with the value's origin page; deletes `GuideDrawer.tsx`, `GuidedTour.tsx`, about 1,300; (5) `Calculation`, `Desktop`; deletes `LocalSettings.tsx`, about 800.

**Waits for:** task 14 (frame), task 13. Slice 1 needs only task 13 (the sign-in page stands outside the frame).

**Depends on the owner's approval of the redrawn pages:** the look of sign-in and of the settings list, and how help and tours are opened. The protections and who sees which page do not.

**Checked against the redrawn pages (`prototype-v2` and `pictures-v2`, 31 December; not approved yet; the page wins over this order where they differ in look or words):** Settings, TemplateValues. Tabs Account, Assistant, Memory, Data sources, Units, Users and workspaces, Help. The page of one value ("In your project", "In the library", "Usual range", "Your value", "Confirm this value") is built in order 78 (`ValuePage`) and linked from Help.
