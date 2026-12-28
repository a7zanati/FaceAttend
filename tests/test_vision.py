"""Pipeline tests on sample images (real face T1, spoof F1/F2 from Silent-Face samples)."""
import cv2
import numpy as np
import pytest

from conftest import SAMPLES


def noisy(img, seed):
    rng = np.random.RandomState(seed)
    return np.clip(img.astype(np.int16) + rng.randint(-2, 3, img.shape), 0, 255).astype(np.uint8)


@pytest.fixture
def vctx(ctx):
    ctx.load_models()
    return ctx


def run(vctx, img, n=8):
    from faceattend.core.pipeline import Pipeline
    p = Pipeline(vctx.engine, vctx.pad, vctx.gallery, vctx.settings)
    out = []
    for i in range(n):
        _, d, _ = p.process(noisy(img, i), i + 1)
        out += d
    return out


@pytest.mark.skipif(not SAMPLES.exists(), reason="external Silent-Face sample images not present")
def test_real_face_enrolled_is_accepted(vctx):
    img = cv2.imread(str(SAMPLES / "image_T1.jpg"))
    f = vctx.engine.detect(img)
    assert len(f) == 1
    pid = vctx.persons.save(1, {"full_name": "T1", "code": "T1", "consent": True})
    vctx.persons.set_templates(1, pid, [vctx.engine.embed(img, f[0])], [0.9], "camera")
    vctx.settings.set("quality_min_face_px", "20")
    d = [x for x in run(vctx, img) if x.kind != "info"]
    assert d and d[0].kind == "accept" and d[0].person_id == pid, d


@pytest.mark.skipif(not SAMPLES.exists(), reason="external Silent-Face sample images not present")
@pytest.mark.parametrize("name", ["image_F1.jpg", "image_F2.jpg"])
def test_spoof_samples_rejected(vctx, name):
    vctx.settings.set("quality_min_face_px", "20")
    img = cv2.imread(str(SAMPLES / name))
    d = run(vctx, img)
    assert d and d[0].kind in ("spoof", "attack"), d
    assert all(x.kind != "accept" for x in d)


@pytest.mark.skipif(not SAMPLES.exists(), reason="external Silent-Face sample images not present")
def test_frozen_feed_detected(vctx):
    from faceattend.core.pipeline import Pipeline
    img = cv2.imread(str(SAMPLES / "image_T1.jpg"))
    p = Pipeline(vctx.engine, vctx.pad, vctx.gallery, vctx.settings)
    kinds = []
    for i in range(12):
        _, d, _ = p.process(img, i + 1)       # bit-identical frames
        kinds += [(x.kind, x.attack_type) for x in d]
    assert ("attack", "PA-07") in kinds


def test_models_and_frozen_feed_without_external_samples(vctx):
    from faceattend.core.biometrics import Face
    from faceattend.core.pipeline import Pipeline
    img = np.full((480, 640, 3), 120, np.uint8)
    assert vctx.engine.detect(img) == []
    fake_face = Face((180.0, 100.0, 220.0, 260.0),
                     np.array([[240, 190], [340, 190], [290, 240], [250, 300], [330, 300]], np.float32),
                     0.95,
                     np.array([180, 100, 220, 260, 240, 190, 340, 190, 290, 240, 250, 300, 330, 300, 0.95], np.float32))
    emb = vctx.engine.embed(img, fake_face)
    assert emb.shape == (128,) and abs(float(np.linalg.norm(emb)) - 1.0) < 1e-4
    score = vctx.pad.live_score(img, fake_face)
    assert 0.0 <= score <= 1.0
    p = Pipeline(vctx.engine, vctx.pad, vctx.gallery, vctx.settings)
    kinds = []
    for i in range(12):
        _, d, _ = p.process(img, i + 1)
        kinds += [(x.kind, x.attack_type) for x in d]
    assert ("attack", "PA-07") in kinds


def test_replayed_sequence_rejected(vctx):
    from faceattend.core.pad import FrameStamp
    fs = FrameStamp()
    img = np.zeros((10, 10, 3), np.uint8)
    assert fs.accept(5, img)[0]
    assert fs.accept(5, img + 1) == (False, "replayed_sequence")


def test_virtual_camera_guard():
    from faceattend.core.pad import CameraGuard
    assert not CameraGuard().check_name("OBS Virtual Camera")[0]
    assert not CameraGuard().check_name("ManyCam Video Source")[0]
    assert CameraGuard().check_name("Integrated Webcam")[0]
    assert not CameraGuard("Logitech C920").check_name("Integrated Webcam")[0]


def test_planar_residual_flat_vs_3d():
    from faceattend.core.pad import planar_residual
    lm = np.array([[100, 100], [160, 100], [130, 130], [108, 160], [152, 160]], np.float32)
    # flat photo rotated/scaled: affine transform of all points -> residual ~0
    M = cv2.getRotationMatrix2D((130, 130), 12, 1.1)
    flat = cv2.transform(lm[None], M)[0]
    assert planar_residual(lm, flat) < 0.01
    # real head turning: nose moves relative to the eye/mouth plane
    turned = lm.copy(); turned[:, 0] *= 0.9; turned[2, 0] += 14
    assert planar_residual(lm, turned) > 0.1
