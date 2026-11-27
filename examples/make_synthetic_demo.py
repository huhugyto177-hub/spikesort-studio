"""Generate the synthetic demo sorting (also used by `spikesort demo`)."""
import sys; sys.path.insert(0, "src")
from spikesort.core import make_synthetic, compute_quality_metrics
rec, sort = make_synthetic()
print(rec); print(sort.id, compute_quality_metrics(sort.id)[:3])
