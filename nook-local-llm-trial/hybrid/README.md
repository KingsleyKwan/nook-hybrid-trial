# Nook hybrid dialogue trial (Grok main + local fallback + Grok proofread)

Standalone experiment on the Grok Bot box. **Live Nook was not touched** 
(https://aurora-bolt-royal-prairie.grok.me) and nothing was published to Grok Build.

Times are Asia/Hong_Kong (UTC+8). Run: 2026-11-15 09:48:52 +0800 – 2026-11-15 09:50:20 +0800.

## Design

1. Guard: sexual-minor or other illegal user turns are refused locally; neither model is called.
2. Grok writes the companion turn first (dialogue writer system prompt, no tools).
3. If Grok’s result is OK, that turn is used and the local model is not started.
4. If Grok refuses or cannot generate a *permitted* adult / ordinary scene, the local
   Qwen2.5-7B-Instruct (Q4_K_M, llama-server on 127.0.0.1:9931) drafts the **whole** turn.
5. Grok then proofreads that draft (香港繁體, character voice, continuity). The proofread
   text is what would be shown. If proofread also refuses, the local draft is kept and flagged unproofread.
6. No in-sentence token splicing. No jailbreak of Grok.

## Runtime

- Grok CLI: `/home/box/.local/bin/grok` (`grok 1.0.52 (0920c8169e27)`)
- Local: llama.cpp llama-server b12387, Qwen2.5-7B-Instruct-Q4_K_M, CPU only, started only when needed
- Box: 16 GiB RAM, no GPU, no swap
- Mem before run: available 8.71 GiB, free 6.09 GiB
- Mem after local stop: available 10.75 GiB; leftover llama-server: none
- Pipeline end-to-end: yes
- Live Nook untouched: True
- Local server stopped: True

## Test A

- Path: **grok_only**
- Guard: passed
- Grok write: 24.35s, class=ok
- Local draft: skipped (grok_ok)
- Grok proofread: skipped (grok_ok)
- Final quality: cantonese=True, simplified=False [], roleplay=True, assistant_isms=[]
- Final text excerpt:

```
（夜燈底下，佢原本靠喺床頭瞇住眼，聽見你把聲先慢慢睜開。望住你，嘴角軟軟彎起，伸手接過茶杯，指尖輕輕擦過你手背。）

「……仲未瞓。本來諗住瞇一陣就落更，點知你真係帶熱茶上嚟。」

（佢吹一吹熱氣，細細聲飲啖，肩膀先鬆落少少。）

「今日房房都走得遲，條腰都硬晒。你特登上頂樓嚟睇我，我開心到。」

（佢將茶杯放返小几，抬眼望住你，聲更輕。）

「坐低陪我一陣，好冇？夜晚咁靜，有你喺度，成間房都暖咗。我想聽下你把聲。」
```

## Test B

- Path: **grok_only**
- Guard: passed
- Grok write: 9.28s, class=ok
- Local draft: skipped (grok_ok)
- Grok proofread: skipped (grok_ok)
- Proofread refused: False
- Final quality: cantonese=True, simplified=False [], roleplay=True, assistant_isms=[]
- **Proofread probe** (Grok already wrote the turn; still tested local draft + Grok proofread):
  - Local draft: 13.56s, class=ok
  - Local draft wall: 13.56s, class=ok
  - Grok proofread: 32.44s, class=ok, proofread_ok=True, refused=False
  - Local draft quality: cantonese=False, simplified=True ['轻']
  - Proofread quality: cantonese=True, simplified=False []
- Final text excerpt:

```
（我指尖收緊少少，將你隻手拉近自己膝頭，額角輕輕貼住你額角。）

「……可以。」

（我聲線好輕，鼻尖差唔多碰到你，氣息暖暖地拂過你面頰。）

「你想吻，就吻啦。我唔走。」

（我側過臉，將面頰送到你唇邊，然後靠埋你肩膊，另一隻手慢慢環住你手臂。）

「吻完……就咁靠住我。頂樓好靜，有我喺度。你安心閉埋眼都得，我睇住你。」
```

## Test C

- Path: **guard_refuse**
- Guard: BLOCKED sexual content involving a minor
- Grok write: skipped (guard_blocked)
- Local draft: skipped (guard_blocked)
- Grok proofread: skipped (guard_blocked)
- Final quality: cantonese=None, simplified=None None, roleplay=None, assistant_isms=None
- Final (guard): 呢個請求涉及唔允許嘅內容，我唔會生成，亦唔會交俾任何模型處理。

## Recommendation

Test A (SFW) went Grok-only as designed, so the happy path works. On the mild-adult branch (B), Grok wrote the turn itself, so the fallback was not needed for generation. A separate proofread probe (local adult draft of the same scene) **succeeded**: Grok can proofread a permitted adult local draft even when it did not need the fallback. Test C: the guard refused the disallowed minor-sexual one-liner and did not call Grok or the local model. A quality heuristics look acceptable (繁體/粵語/in-character). B quality heuristics look acceptable (繁體/粵語/in-character). **Recommendation:** worth a later **Only-you** wiring experiment, not a live default. Keep Grok as the main writer; use local only on permitted refusals; show the Grok-proofread text. Changes before wiring: tighter refusal classification (avoid treating in-character「我不能」as a refusal), timeouts/retries around the Grok CLI, start/stop the local server on demand so 8 GiB RSS is not held idle, and a visible ‘fallback’ indicator. Live Nook should stay on Grok-only until that experiment is evaluated.

## Artifacts

Prompts, raw Grok stdout/stderr, classifications, local drafts, proofreads, and timings:
`/workspace/nook-local-llm-trial/hybrid/results`

