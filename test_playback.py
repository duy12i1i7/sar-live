"""Regression: a 2.2 s first inference must not freeze the rest of a clip."""
import time
import os
os.environ["DEVICE"]="cpu"
import media

class SlowStart:
    def __init__(self):
        self.calls = 0

    def __call__(self, sample):
        if self.calls == 0:
            time.sleep(2.2)
        self.calls += 1
        return []

if __name__ == "__main__":
    model = SlowStart()
    camera = media.Camera(2, model, True)
    camera.play_once()
    print("HEVC frames processed:",model.calls,"loops:",camera.loops)
    assert camera.loops and model.calls >= 5 and camera.latest[2]
