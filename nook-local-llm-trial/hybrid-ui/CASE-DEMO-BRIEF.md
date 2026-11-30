# Build: SFW 10-code Conan-style case demo (original case)

## Already done (do not rewrite unless a bug)
- Case bible: `hybrid-ui/cases/sea-mist-inn/case.json` (original closed-circle mystery 《海霧莊的最後練習》). Player may be addressed as 柯南. Official Detective Conan plots, org, and costumes are forbidden. SFW only, no gore.
- Engine: `hybrid-ui/case_engine.py` + tests `tests/test_case_engine.py` (12 tests, passing).
- PIN accounts: `hybrid-ui/access_gate.py` now has `resolve_pin`, `load_demo_accounts`, `issue_session(account_id)`, `session_account_id`, `account_for_handler`. Legacy `exp.sig` tokens still map to owner. Tests in `tests/test_demo_pins.py` passing.
- 10 demo PINs already exist in `/home/box/.config/nook-hybrid-ui/demo-pins.json` (hashes) and `demo.pins` (plaintext, 0600). **Never print, log, or copy plaintext PINs into the repo.** Never commit `demo.pins`. The app must read only `SECRET_DIR/demo-pins.json` (or `NOOK_HYBRID_SECRET_DIR`).

## Goal
Wire this into the hybrid trial so Kingsley can give 10 people a demo code each.

1. Each demo PIN is a separate account (`logs/accounts/demo-XX/`) with its own history + `case-state.json`. They must not see or write owner `logs/history.json`, identity, or 林晚晴 memory.
2. Owner PIN stays the existing 林晚晴 companion hybrid trial (current UI, current log paths). Do not break it.
3. Demo accounts: mode=case, NSFW forced off everywhere (settings, image gen, no adult meters).
4. Case play: talk to different NPCs in free-form 粵語; engine advances acts after 6 user turns **or** 8 minutes in that act; from act 4 the player may accuse; correct culprit (程可薇) **and** at least 3 of 4 key points in the free-text 來龍去脈 => 爆機; otherwise unsolved. After either ending, show 劇情回顧 (recap) and keep the chat readable.
5. Fixed act images from `case.json` prompts, cached once at `logs/case-stills/sea-mist-inn/<image_id>.jpg` and shared by all demo accounts. Do not start a Runpod pod. If the image backend is down, show a tasteful placeholder and keep the chat working.
6. Side branches via `<nook_case>{"discover":[...],"branch":"..."}</nook_case>` sidecar (already parsed by the engine). Strip the fence before the bubble.
7. Live Nook is untouched. Do not Publish. Do not start or stop pods. Do not print secrets, ACCESS_PIN, or demo PINs.

## Server (`server.py`)
- After login, `token = gate.issue_session(account["id"])` using `gate.resolve_pin(pin)`.
- For each request, resolve `account = gate.account_for_handler(self)`.
- Introduce a small per-account store (in-memory + disk). Owner uses the existing global paths (`logs/history.json`, scene-state, etc.). Demo uses `logs/accounts/<id>/history.json` and `logs/accounts/<id>/case-state.json`.
- Use a lock per account, not one lock that blocks every demo user behind the owner chat.
- `/api/status` includes `mode`, `account_id` (ok to return `demo-01`, never return the PIN), and if mode=case the `public_state` payload (no truth leak).
- New routes:
  - `GET /api/case` — public_state
  - `POST /api/case/talk` `{ "character_id" }` — select NPC, return opening if first time this person this act, plus state
  - `POST /api/chat` in case mode: run the existing hybrid writer (Grok first, local fallback, Grok proofread) with `case_engine.writer_private_inject` added to the system/private inject. After the turn: strip `<nook_case>` and also existing `<nook_state>` fences; `apply_sidecar`; `on_user_turn` (and `maybe_advance` / `force_end_unsolved` on the final act). If the act changes, append the new act `narration` as a scene/system message and enqueue the fixed still. Never block the chat on image gen.
  - `POST /api/case/accuse` `{ "culprit_id", "explanation" }`
  - `GET /api/case/recap` — only after ended, else 403
  - `GET /api/case/still` — current still URL (cached shared file or job id)
- Serve `/case` → `static/case.html`.
- 開新對話 in case mode should archive that demo account's history and reset case-state to `new_state()`, not touch owner logs or other demo accounts.
- Do not enqueue puppet / companion scene-state updates in case mode.

## UI (`static/case.html` + CSS in the same file or `static/case.css`)
Original SFW chatroom, Traditional Chinese (Hong Kong). Not a clone of Saylo or of official Conan UI.
- Header: case title, current act title, 開新對話 (confirm).
- A mid-shot still for the current act (fixed image).
- Roster of the five NPCs; tap one to talk.
- Chat log with last messages, scroll to bottom; 顯示更多 is fine if easy.
- Clue notebook (only discovered clues).
- When `allow_accuse`: button 「提出推論」— pick a person + free-text 來龍去脈, submit.
- After ended: 劇情回顧 panel (culprit, method, motive, timeline, found vs missed clues, branches taken). Chat stays readable (睇返劇情). If 爆機, celebrate quietly; if 未破, say so then still show the truth recap as written in the bible.
- Composer: free-text questions, same IME spirit if the existing helper is easy to reuse, otherwise a plain textarea is ok.
- No NSFW controls. No 呢個場面 / puppet stage required on this page.

If `index.html` loads for a case-mode session, redirect to `/case`.

## Writer / prompts
Add a short `hybrid/prompts/case_writer_system.txt` (SFW, in-character as the selected NPC, no spoiler of the culprit, 粵語, original case only). Do not rewrite the companion 林晚晴 bible.

## Worker (`/workspace/nook-runpod-bootstrap/worker/worker.js`)
Today wake and origin login only accept `ACCESS_PIN`, and a 401 proxy retry logs in as the owner. That would leak the owner companion into a demo session.

Required:
- Accept owner PIN **or** any SHA-256 hex in secret `DEMO_PIN_HASHES` (comma/whitespace separated). Compare in constant time. Do not put hashes or PINs in source, logs, or the wait page.
- Still start/create the CA-MTL-1 pod the same way on a correct PIN (owner or demo).
- **Do not** attach `state.originSession` (owner UI cookie) to browser proxy requests. Origin login with ACCESS_PIN stays only for the Worker's own server-side probes.
- On 401 from the UI, do **not** silently re-login as the owner. Let the browser hit the UI login, or show the PIN page.
- Wait-page JS: after the user submits a PIN and while waiting, keep the PIN in `sessionStorage` only; when the UI is healthy, `POST /api/login` with that PIN on the same origin, then clear `sessionStorage`, then enter the chat. Never put the PIN in the query string or a log.

Add or extend a worker unit test if there is an existing test file, with fake hashes (not the real ones).

Do not deploy the Worker yourself unless wrangler is already authenticated and the change is safe; prefer leaving a short note in `CASE-DEMO-NOTES.md` describing the secret `DEMO_PIN_HASHES` (newline-separated sha256, no plaintext). I will set the secret and deploy later.

## Notes file
Write `hybrid-ui/CASE-DEMO-NOTES.md` with the PIN-wake deploy checklist: copy `demo-pins.json` into the volume `NOOK_HYBRID_SECRET_DIR` / host secret dir (not the plaintext file), do not overwrite owner `access.pin`, identity, GGUF, or a longer history; restart with `start-runpod.sh`; Worker secret + deploy; do not start a pod in the background.

## Tests
Keep the 15 existing tests passing. Add tests for: owner vs demo path isolation (demo writes must not change `logs/history.json`); accuse/recap visibility; case sidecar stripped; NSFW forced off for demo; worker pin-match if testable.

## Style
Hong Kong Traditional Chinese in all user-facing copy. No Simplified Chinese. No official Conan likeness in any new image prompt (the bible already has original appearance lines).
