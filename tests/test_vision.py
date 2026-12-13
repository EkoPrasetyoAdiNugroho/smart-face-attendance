import cv2
import numpy as np
from pathlib import Path
from src.config import load_settings, save_settings
from src.vision import VisionEngine

PHOTOS_DIR = Path(__file__).resolve().parent / "fixtures" / "faces"


def _make_synthetic_non_face_jpeg() -> bytes:
    img = np.full((300, 300, 3), 220, dtype=np.uint8)
    cv2.ellipse(img, (150, 150), (70, 90), 0, 0, 360, (180, 200, 225), -1)
    cv2.circle(img, (125, 130), 10, (30, 30, 30), -1)
    cv2.circle(img, (175, 130), 10, (30, 30, 30), -1)
    cv2.ellipse(img, (150, 180), (28, 12), 0, 0, 180, (40, 40, 150), 3)
    ok, buf = cv2.imencode(".jpg", img)
    assert ok
    return buf.tobytes()


def _make_perturbed_webcam_frame(photo_path: Path) -> bytes:
    img = cv2.imread(str(photo_path))
    assert img is not None
    h, w = img.shape[:2]
    mat = cv2.getRotationMatrix2D((w / 2, h / 2), 8.0, 0.95)
    rotated = cv2.warpAffine(img, mat, (w, h), borderMode=cv2.BORDER_REPLICATE)
    darkened = cv2.convertScaleAbs(rotated, alpha=0.85, beta=-8)
    canvas = np.full((480, 640, 3), 195, dtype=np.uint8)
    resized = cv2.resize(darkened, (200, 200), interpolation=cv2.INTER_AREA)
    canvas[140:340, 220:420] = resized
    ok, buf = cv2.imencode(".jpg", canvas, [int(cv2.IMWRITE_JPEG_QUALITY), 75])
    assert ok
    return buf.tobytes()


def test_settings_roundtrip(tmp_path: Path):
    s1 = load_settings(tmp_path)
    assert s1.apilogy_base_url == "https://bigvision.api.apilogy.id/bigvision-fr-prod/1.0.0"
    assert s1.recognition_mode == "hybrid_apilogy"
    assert s1.enable_liveness is True
    assert s1.allow_local_fallback is False
    assert s1.face_cosine_threshold == 0.45
    assert s1.confirm_frames == 2
    s2 = save_settings(
        tmp_path,
        {
            "apilogy_api_key": "test-key-123",
            "recognition_mode": "local",
            "enable_liveness": False,
            "allow_local_fallback": True,
            "face_cosine_threshold": 0.5,
            "confirm_frames": 3,
        },
    )
    assert s2.apilogy_api_key == "test-key-123"
    assert s2.recognition_mode == "local"
    assert s2.enable_liveness is False
    assert s2.allow_local_fallback is True
    assert s2.face_cosine_threshold == 0.5
    assert s2.confirm_frames == 3


def test_vision_rejects_non_face_and_blank_images():
    engine = VisionEngine(enable_yolo=False)
    blank = np.zeros((240, 320, 3), dtype=np.uint8)
    ok, buf = cv2.imencode(".jpg", blank)
    assert ok
    assert engine.detect_faces(buf.tobytes(), allow_center_fallback=True) == []
    assert engine.detect_faces(_make_synthetic_non_face_jpeg(), allow_center_fallback=True) == []


def test_yunet_sface_separates_different_employees_and_matches_perturbed_self():
    engine = VisionEngine(enable_yolo=False)
    eko_faces = engine.detect_faces((PHOTOS_DIR / "EKOP-001.jpg").read_bytes())
    makb_faces = engine.detect_faces((PHOTOS_DIR / "MAKB-002.jpg").read_bytes())
    eko_webcam_faces = engine.detect_faces(_make_perturbed_webcam_frame(PHOTOS_DIR / "EKOP-001.jpg"))

    assert len(eko_faces) == 1
    assert len(makb_faces) == 1
    assert len(eko_webcam_faces) == 1
    assert eko_faces[0].detector == "yunet-sface"
    assert len(eko_faces[0].embedding) == 128

    same_sim = VisionEngine.cosine_similarity(eko_faces[0].embedding, eko_webcam_faces[0].embedding)
    diff_sim = VisionEngine.cosine_similarity(eko_faces[0].embedding, makb_faces[0].embedding)
    assert same_sim > 0.60  # jauh di atas ambang produksi face_cosine_threshold (0.45) walau frame sengaja dirusak
    assert diff_sim < 0.36
    assert same_sim - diff_sim > 0.40


def test_prepare_for_apilogy_pads_tight_crop_and_limits_size():
    engine = VisionEngine(enable_yolo=False)
    raw_makb = (PHOTOS_DIR / "MAKB-002.jpg").read_bytes()
    prepared_makb = engine.prepare_for_apilogy(raw_makb)

    img = VisionEngine.decode_image(prepared_makb)
    ih, iw = img.shape[:2]
    assert max(ih, iw) <= 384
    assert len(prepared_makb) <= 25_000

    faces = engine.detect_faces(prepared_makb)
    assert len(faces) == 1
    _, _, bw, bh = faces[0].bbox
    assert max(bw / iw, bh / ih) <= 0.50

    prepared_eko = engine.prepare_for_apilogy((PHOTOS_DIR / "EKOP-001.jpg").read_bytes())
    eko_img = VisionEngine.decode_image(prepared_eko)
    assert max(eko_img.shape[:2]) <= 384
    assert len(prepared_eko) <= 25_000
    assert len(engine.detect_faces(prepared_eko)) == 1
