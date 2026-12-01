"""Execute one isolated fit using the original market-suite v2 experiment and package code."""
from pathlib import Path
import sys
import json

from threadpoolctl import threadpool_limits

source = Path(__file__).resolve().parents[1] / "vendor/market_suite/source"
sys.path.insert(0, str(source))
from ensemble import main as stack
from optimize_experiment import additions
from package import main as package
from pipeline import prepare_models
from train import dump, now, sha, train_one


def fit(root, cutoff):
    tasks = prepare_models(root, cutoff)
    for model_id, experiment in tasks.items():
        contract = json.loads((root / "models" / model_id / "feature_contract.json").read_text())
        experiment["configs"].extend(additions(contract["task"]))
    dump(root / "suite_plan_before_training.json", dict(
        created_at=now(), fit_as_of=cutoff, tasks=tasks, experiment="bounded_causal_v2",
        source_sha256={p.name: sha(p) for p in sorted(source.glob("*.py"))},
        snapshot_sha256=sha(root / "snapshot_manifest.json"), production_eligible=False))
    with threadpool_limits(limits=1):
        for model_id, experiment in tasks.items():
            print(f"Fitting {model_id}", flush=True)
            train_one(root / "models" / model_id, experiment)
        print("Fitting ensemble_h1", flush=True)
        stack(root)
    package(root)


if __name__ == "__main__":
    fit(Path(sys.argv[1]), sys.argv[2])
