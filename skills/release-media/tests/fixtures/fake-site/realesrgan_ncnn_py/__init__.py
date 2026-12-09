"""A stand-in for `realesrgan-ncnn-py` 2.0.0 with its interface: `Realesrgan(...).process_pil(img)` → ×4.

There is no Vulkan device where the tests run. It scales by nearest neighbour, which is exact, so a
strip-by-strip ×4 can be compared pixel for pixel with a whole-image ×4. It logs each call's input
size and the constructor's arguments, so the tests see the device and the strips the tool chose.
"""
import json
import os

from PIL import Image

__all__ = ["Realesrgan"]


def _log(entry):
    path = os.environ.get("FAKE_ENGINE_LOG")
    if path:
        with open(path, "a") as fh:
            fh.write(json.dumps(entry) + "\n")


class Realesrgan:
    def __init__(self, gpuid=0, tta_mode=False, tilesize=0, model=0):
        if os.environ.get("FAKE_ENGINE_BROKEN"):
            raise ImportError("libomp.so.5: cannot open shared object file")
        _log({"init": {"gpuid": gpuid, "tilesize": tilesize, "model": model}})
        # ncnn prints its device and progress from C, straight to file descriptor 1.
        os.write(1, b"[0 AMD Radeon RX 6800M (RADV NAVI22)]  queueC=1[2]\n")

    def process_pil(self, image):
        _log({"process": list(image.size)})
        os.write(1, b"0.00%\n50.00%\n100.00%\n")
        return image.resize((image.width * 4, image.height * 4), Image.Resampling.NEAREST)
