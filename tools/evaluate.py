"""Field evaluation (FPIR/FNIR for 1:N, APCER/BPCER for PAD).

Folder layout:
  gallery/<person_code>/*.jpg     enrollment images (3-5 per person)
  probes/<person_code>/*.jpg      genuine probes of enrolled persons
  probes/_unknown/*.jpg           persons NOT enrolled (for FPIR)
  pad/live/*.jpg  pad/attack/*.jpg

  python tools/evaluate.py --data DIR [--threshold 0.45 --margin 0.06]
"""
import argparse
from pathlib import Path

import cv2
import numpy as np

from faceattend.core.biometrics import FaceEngine
from faceattend.core.pad import PassivePAD


def load(p):
    return cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_COLOR)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--threshold", type=float, default=0.45)
    ap.add_argument("--margin", type=float, default=0.06)
    a = ap.parse_args()
    d = Path(a.data)
    eng = FaceEngine()

    def emb(p):
        img = load(p)
        f = eng.detect(img)
        return None if len(f) != 1 else eng.embed(img, f[0])

    gal = {}
    for pdir in sorted((d / "gallery").iterdir()):
        vs = [v for v in (emb(p) for p in pdir.glob("*.jpg")) if v is not None]
        if vs:
            gal[pdir.name] = np.stack(vs)

    def identify(v):
        scores = sorted(((float(np.max(m @ v)), k) for k, m in gal.items()), reverse=True)
        top, k = scores[0]
        second = scores[1][0] if len(scores) > 1 else -1
        return k if top >= a.threshold and top - second >= a.margin else None

    gen = wrong = miss = 0
    for pdir in (d / "probes").iterdir():
        if pdir.name == "_unknown":
            continue
        for p in pdir.glob("*.jpg"):
            v = emb(p)
            if v is None:
                continue
            gen += 1
            r = identify(v)
            miss += r is None
            wrong += r is not None and r != pdir.name
    unk = fp = 0
    for p in (d / "probes" / "_unknown").glob("*.jpg"):
        v = emb(p)
        if v is not None:
            unk += 1
            fp += identify(v) is not None
    print(f"gallery={len(gal)} genuine_probes={gen} unknown_probes={unk}")
    print(f"FNIR={(miss + wrong) / max(gen, 1):.4f}  (misidentified={wrong})  FPIR={fp / max(unk, 1):.4f}")
    if (d / "pad").exists():
        pad = PassivePAD()
        res = {}
        for kind in ("live", "attack"):
            sc = []
            for p in (d / "pad" / kind).glob("*.jpg"):
                img = load(p)
                f = eng.detect(img)
                if len(f) == 1:
                    sc.append(pad.live_score(img, f[0]))
            res[kind] = np.array(sc)
        thr = 0.30
        print(f"APCER={float(np.mean(res['attack'] >= thr)) if len(res['attack']) else float('nan'):.4f}  "
              f"BPCER={float(np.mean(res['live'] < thr)) if len(res['live']) else float('nan'):.4f}  (thr={thr})")


if __name__ == "__main__":
    main()
