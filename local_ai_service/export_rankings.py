"""Export the ACTIVE (published) rankings to exports/<date>/ and exports/latest/ as CSV + JSON."""
from lab import maintenance, store

store.init()
out, summary, _ = maintenance.export_active_rankings()
for s in summary:
    print(f"{s['frequency']}: {s['model']} cutoff {s['cutoff']} -> {s['target_end']} ({s['timing']}), {s['tickers']} ma")
    print("  TOP   :", " ".join(s["top"]))
    print("  BOTTOM:", " ".join(s["bottom"]))
print("Exported to", out)
