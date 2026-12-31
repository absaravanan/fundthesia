"""Reproduce the original holdout in isolation, including its recorded script paths."""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    with tempfile.TemporaryDirectory() as directory:
        work = Path(directory)
        shutil.copytree(ROOT / "eval", work / "eval")
        scripts = work / "scripts"
        scripts.mkdir()
        # selection.json binds the original baseline filename and exact bytes.
        shutil.copyfile(ROOT / "scripts/eval-score.py", scripts / "assignment-eval-score.py")
        scorer = scripts / "eval-holdout-score.py"
        shutil.copyfile(ROOT / "eval/holdout/scorer.py", scorer)
        result = Path("eval/holdout/results.json")
        (work / result).unlink()
        subprocess.run([sys.executable, str(scorer), "score"], cwd=work, check=True)
        if (work / result).read_bytes() != (ROOT / result).read_bytes():
            raise SystemExit("Holdout differs from the recorded results")
        print("Reproduced the recorded holdout results byte for byte.")


if __name__ == "__main__":
    main()
