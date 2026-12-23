import contextlib
import io
from pathlib import Path

from rtlsim.__main__ import main as rtlsim_main

PROJECT = Path(__file__).resolve().parents[2]


def sample_vcd(directory: str) -> Path:
    """Generate the counter example VCD, since VCD files are not committed."""
    path = Path(directory) / "waveform.vcd"
    with contextlib.redirect_stdout(io.StringIO()):
        rtlsim_main(["run", str(PROJECT / "examples" / "counter.sv"),
                     str(PROJECT / "scenarios" / "counter_basic.json"), "--vcd", str(path)])
    return path
