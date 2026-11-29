"""Checks for the synthetic recording used by the desktop demo."""
import sys; sys.path.insert(0, "src")
from spikesort.core import make_synthetic, compute_quality_metrics, list_units, merge_units, label_units

def test_synthetic_pipeline():
    rec, sort = make_synthetic()
    assert len(sort.unit_ids) >= 5
    m = compute_quality_metrics(sort.id)
    assert all("snr" in x and "isi_violation_ratio" in x for x in m)
    clean = list_units(sort.id, min_snr=5, max_isi_violation=0.05)
    assert isinstance(clean, list)

def test_merge_and_label():
    rec, sort = make_synthetic()
    out = merge_units(sort.id, sort.unit_ids[:2])
    assert out["n_units"] == len(sort.unit_ids) - 1
    lab = label_units(sort.id, [sort.unit_ids[0]], "noise", dry_run=True)
    assert lab["dry_run"] is True
