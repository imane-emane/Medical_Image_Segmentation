"""Quick test: python test_service.py path/to/image.jpg  (service must be running on port 8001)."""
import base64, sys, requests

r = requests.post("http://localhost:8001/predict", files={"file": open(sys.argv[1], "rb")})
r.raise_for_status()
d = r.json()
open("mask_out.png", "wb").write(base64.b64decode(d.pop("mask_png_base64")))
print(d, "-> mask saved as mask_out.png")
