# Example prompts — use with Claude / Codex / Grok / Muse once MCP is connected

1. **End-to-end:** "Use SpikeSort: load synthetic demo, list sorters, run mountainsort5, compute QC, show units with ISI violation > 0.02"

2. **Curation:** "For sorting <id>, dry-run merge units 3 and 7, show me what changes, then merge if I say yes. Label units with SNR < 3 as noise."

3. **Comparison:** "Run kilosort4 and mountainsort5 on the same preprocessed recording, compare n_units and QC pass rate, which do you recommend and why?"

4. **Export:** "Export the good units only to Phy and to CSV, and write a one-paragraph methods summary (sorter, filter, reference, QC thresholds)."

5. **Batch:** "For each recording in this project, preprocess + sort with mountainsort5 and give me a table of units passing QC."
