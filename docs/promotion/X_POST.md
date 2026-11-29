# Launch posts for X — SpikeSort Studio (v2: hyped + detailed)

Repo: https://github.com/huhugyto177-hub/spikesort-studio
Demo page: https://spikesort-studio.vercel.app
Video: attach `spikesort-studio-demo-animated.mp4` natively to the main post (do not link it)

Positioning (from the README, use these words): **"A desktop reviewer you train, and an agent that uses it."**
You label units → your labels train an identifier that belongs to you → your AI agent works the same open session with it → your hand labels always stay in charge.

---

## Main post — standard length (attach the animated video)

🚨 Your AI agent can write code, browse the web, and run your lab meetings.

Now it can sort your spikes. 🧠⚡

Meet **SpikeSort Studio** — a desktop spike-sorting reviewer YOU train, that your agent then uses with you:

You label → it learns your judgment → Claude / Codex / Grok / Muse / Cursor works the same session.

Free. Open source. Your data never leaves your machine. 👇
github.com/huhugyto177-hub/spikesort-studio

#neuroscience #ephys #BCI #openscience

---

## Long post — hyped & detailed (X Premium, attach the animated video)

🧠⚡ **SPIKESORT STUDIO IS LIVE** ⚡🧠

Spike sorting has a bottleneck nobody talks about: the SORT is automated, but the REVIEW is still you, alone, clicking channel by channel, deciding neuron vs noise, hundreds of times per session.

I built the reviewer I always wanted — and then I gave it to my AI agent. 🔥

**Meet SpikeSort Studio: a desktop reviewer you train, and an agent that uses it.**

Here's the loop:
1️⃣ YOU curate in the desktop app — PCA (2D + 3D), waveforms (200 snippets a unit), ISI with the 2 ms refractory line, PETH aligned to your TTLs, LFP that follows the electrode you selected.
2️⃣ You label: Good. MUA. Noise. Shift+click, **Combine selected**, done.
3️⃣ Those labels TRAIN an identifier — yours. Name it, save it. It learns *your* judgment, not some generic model's.
4️⃣ Then your agent steps in. Claude, Codex, Grok, Muse, Cursor — leave the desktop window open and the agent works the SAME open session over a local API: same file, same identifier, same exports. No re-parsing gigabytes. No second copy of your data.
5️⃣ And your hand labels? They ALWAYS win. On this session and the next one. The model suggests — you rule. 👑

Under the hood it's the modern stack, no conversion gymnastics:
🔹 Formats: Plexon .plx/.pl2, SpikeGLX, Open Ephys, Blackrock, Intan, NWB, Neuralynx, TDT, Axon, Spike2, EDF + more — auto-detected
🔹 Sorters: Kilosort4, MountainSort5, SpykingCircus2, Tridesclous2 — whatever SpikeInterface finds on your machine
🔹 Exports: CSV, Phy, MATLAB .mat, NPY/NPZ, XLSX, JSON — waveforms, PCA, and LFP included when you ask
🔹 QC with integrity: spike counts, firing rates, ISI violations computed from REAL spike trains. SNR only when actually measured — otherwise it says n/a. No invented numbers. Ever.

Built for real lab reality:
💾 Huge files stay on YOUR disks — inspect in seconds, validate on a 5-minute slice, then commit to the full sort
🛡️ Agents act through logged tools, destructive actions preview first, originals never mutated
🆓 Free, MIT-licensed, runs 100% locally

This is v0.1, built in the open by a working electrophysiologist (19 years of ephys), and it's improving fast. Real-data bug reports are gold — open an issue with your inspect output and it jumps the queue.

⭐ Star it. Clone it. Sort your next session with it — then let your agent do the second one.
👉 github.com/huhugyto177-hub/spikesort-studio

#neuroscience #ephys #BCI #neurotech #openscience #AIagents #MCP

---

## Thread version (9 posts)

**1/** 🚨 Your AI agent writes your code and reads your papers.

Now it can review your spike sorting. 🧠⚡

**SpikeSort Studio** — a desktop reviewer you train, and an agent that uses it. Free, open source, live now. 🧵👇

**2/** The dirty secret of ephys: sorting is automated, REVIEW isn't.

Channel by channel: is this cluster a neuron? Are those two the same cell? Is that cloud just noise?

That's the job SpikeSort Studio is built for — a real desktop reviewer: channel sheet, 2D/3D PCA, waveforms, ISI, PETH, LFP, all live for the channel you select.

**3/** You curate the way an electrophysiologist actually thinks:

🎯 PCA in 2D or 3D, one color per unit, noise in grey
🌊 Up to 200 waveform snippets per unit
📏 ISI with the 2 ms refractory line drawn in
⏱️ PETH from EVERY spike of the unit, aligned to your TTL
📉 LFP that follows the electrode — select SPK16, you're looking at FP16

**4/** Label it your way: **Good / MUA / Noise.**

Split unit? Shift+click the rows, **Combine selected**, move on.

No dialogs. No wizards. Just judgment, at keyboard speed.

**5/** Now the twist 🔥

Every label you save TRAINS an identifier — a small model of YOUR judgment. Name it. Save it. It belongs to you, not to a vendor's cloud.

Next session, it pre-labels the way YOU would.

**6/** And then… hand it to your agent. 🤖

Claude, Codex, Grok, Muse, Cursor — any MCP agent. Leave the desktop window open and it joins the SAME session through a local API (127.0.0.1:8765): same file, same identifier, same exports.

"Sort today's PL2. Flag ISI violations over 2%. Export the good units with LFP."
That's a prompt, not a pipeline ticket.

**7/** The engine underneath is the modern open stack:

Formats: Plexon .plx/.pl2 · SpikeGLX · Open Ephys · Blackrock · Intan · NWB · Neuralynx · TDT · and more, auto-detected
Sorters: Kilosort4 · MountainSort5 · SpykingCircus2 · Tridesclous2 (via SpikeInterface)
Exports: CSV · Phy · MATLAB · NPY/NPZ · XLSX · JSON — with waveforms, PCA, LFP

**8/** Two promises:

🔒 Your data stays yours. Everything runs locally, originals are never mutated, agent actions are audit-logged, and your hand labels override the model — always.

🔢 No fake QC. Spike counts, rates, ISI violations come from real spike trains. SNR appears only when genuinely measured. Unmeasured = n/a. In 2026, software should not invent your results.

**9/** It's v0.1, MIT, built in the open by a working electrophysiologist — and moving fast.

⭐ Star it, clone it, break it on your weirdest dataset, and tell me what happened:
github.com/huhugyto177-hub/spikesort-studio

Your next session, you curate. The one after that, your agent helps. 🧠🤖

#neuroscience #ephys #BCI #neurotech #openscience

---

## Quote-tweet / second-wave alt

Every lab is about to have an AI agent.
Almost none of them can touch the data that actually matters — the spikes.

SpikeSort Studio fixes that: a desktop reviewer you train with your own labels, that any MCP agent (Claude, Codex, Grok, Muse, Cursor) can then work alongside you — same session, your labels in charge.

Open source. Local-first. Live today:
github.com/huhugyto177-hub/spikesort-studio

---

## Posting notes
- Attach the **animated** video natively to the main post — native video massively out-reaches links.
- If the account has Premium, use the long post as the opener and pin the thread under it an hour later; otherwise lead with the standard post + thread.
- Best windows: weekday 9–11 am ET (US + EU labs awake).
- First 2 hours: answer every technical reply; when someone mentions PLX/PL2, walk them through inspect → slice → sort.
- Keep the honesty line — "v0.1, built in the open" is the credibility engine, not a weakness.
