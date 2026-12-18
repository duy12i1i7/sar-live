import os
from pathlib import Path
from threading import Lock

import onnxruntime as ort
import numpy as np


class Detector:
    """YOLO26n end-to-end. The player supplies a letterboxed RGBA canvas."""
    side = 512
    frame_bytes = side * side * 4

    def __init__(self):
        options = ort.SessionOptions()
        options.intra_op_num_threads = max(1, min(4, (os.cpu_count() or 2) - 1))
        options.add_session_config_entry("session.intra_op.allow_spinning", "0")
        self.net = ort.InferenceSession(str(Path(__file__).with_name("yolo26n.onnx")),
                                        options, providers=["CUDAExecutionProvider" if os.getenv("DEVICE","cuda")=="cuda" else "CPUExecutionProvider"])
        self.device = "CUDA" if "CUDAExecutionProvider" in self.net.get_providers() else "CPU"
        if os.getenv("DEVICE","cuda")=="cuda" and self.device!="CUDA":
            raise RuntimeError("CUDA unavailable. Check NVIDIA driver and Docker WSL2 GPU support.")
        self.input = self.net.get_inputs()[0].name
        self.lock = Lock()

    def __call__(self, frame):
        with self.lock:
            image = np.frombuffer(frame, np.uint8).reshape(self.side, self.side, 4)
            data = np.ascontiguousarray(image[:, :, :3].transpose(2, 0, 1), dtype=np.float32)
            data /= 255
            rows = self.net.run(None, {self.input: data[None]})[0][0]
            return rows[(rows[:, 4] >= .35) & (rows[:, 5] == 0), :5].tolist()
