# Example prompts

Use these with the desktop app open, so the agent calls `http://127.0.0.1:8765` and reuses the loaded file. A separate MCP process should call `open_session` first.

1. **Review:** "Open the demo, list units on the first channel, and tell me which ones your identifier would call good. Do not change labels."

2. **Curation:** "For sorting <id>, dry-run merge units 3 and 7, show me what changes, then merge if I say yes. Label units with SNR < 3 as noise."

3. **Comparison:** "Run kilosort4 and mountainsort5 on the same preprocessed recording, compare n_units and QC pass rate, which do you recommend and why?"

4. **Export:** "Export the good units to Excel, including timestamps and LFP for the whole recording. Leave noise and waveforms out."

5. **Train:** "List the channels I have labeled. Do not train the identifier until I check Train on this channel myself."
