from __future__ import annotations

from dataclasses import dataclass
import math
import os
from pathlib import Path
import threading

# Batas piksel hasil dekode (bom dekompresi: PNG kecil bisa mengembang jadi ratusan MB). Harus diset sebelum cv2 diimpor.
os.environ.setdefault("OPENCV_IO_MAX_IMAGE_PIXELS", "40000000")

import cv2
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _resolve_model_path(raw_path: str) -> Path:
    p = Path(raw_path)
    if p.exists():
        return p
    candidate = PROJECT_ROOT / p
    if candidate.exists():
        return candidate
    raise FileNotFoundError(f"Model ONNX tidak ditemukan: {raw_path}")


@dataclass
class DetectedFace:
    bbox: tuple[int, int, int, int]  # (x, y, w, h)
    confidence: float
    detector: str
    cropped_jpeg: bytes
    embedding: list[float]
    blur_score: float = 0.0
    image_size: tuple[int, int] = (0, 0)  # (lebar, tinggi) frame asal, untuk menilai jarak wajah ke kamera


class VisionEngine:
    EMBEDDING_DIM = 128
    DETECTOR_NAME = "yunet-sface"

    def __init__(
        self,
        yolo_model_path: str = "yolov8n.pt",
        enable_yolo: bool = False,
        yunet_model_path: str = "models/face_detection_yunet_2023mar.onnx",
        sface_model_path: str = "models/face_recognition_sface_2021dec.onnx",
        min_face_size: int = 48,
    ):
        self.enable_yolo = enable_yolo
        self.yolo_model_path = yolo_model_path
        self.min_face_size = max(24, int(min_face_size))
        self._lock = threading.Lock()
        yunet_file = _resolve_model_path(yunet_model_path)
        sface_file = _resolve_model_path(sface_model_path)
        self._detector = cv2.FaceDetectorYN.create(
            str(yunet_file), "", (320, 320), 0.68, 0.3, 5000
        )
        self._recognizer = cv2.FaceRecognizerSF.create(str(sface_file), "")

    @staticmethod
    def decode_image(image_bytes: bytes) -> np.ndarray:
        arr = np.frombuffer(image_bytes, dtype=np.uint8)
        try:
            img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        except cv2.error as exc:
            raise ValueError("Invalid image bytes") from exc
        if img is None:
            raise ValueError("Invalid image bytes")
        return img

    @staticmethod
    def cosine_similarity(a: list[float], b: list[float]) -> float:
        if not a or not b or len(a) != len(b):
            return 0.0
        dot = sum(x * y for x, y in zip(a, b))
        na = math.sqrt(sum(x * x for x in a))
        nb = math.sqrt(sum(y * y for y in b))
        if na < 1e-8 or nb < 1e-8:
            return 0.0
        return max(0.0, min(1.0, dot / (na * nb)))

    def detect_faces(self, image_bytes: bytes, allow_center_fallback: bool = False) -> list[DetectedFace]:
        # shortcut: single-face attendance ignores allow_center_fallback so non-face frames never produce fake embeddings; add multi-angle gallery only if extreme profile poses are needed
        _ = allow_center_fallback
        img = self.decode_image(image_bytes)
        ih, iw = img.shape[:2]

        scale = min(1.0, 640.0 / float(max(ih, iw)))
        if scale < 1.0:
            det_w = max(16, int(round(iw * scale)))
            det_h = max(16, int(round(ih * scale)))
            det_img = cv2.resize(img, (det_w, det_h), interpolation=cv2.INTER_AREA)
        else:
            det_w, det_h = iw, ih
            det_img = img

        with self._lock:
            self._detector.setInputSize((det_w, det_h))
            _, raw_faces = self._detector.detect(det_img)
            if raw_faces is None or len(raw_faces) == 0:
                return []

            candidates: list[tuple[float, np.ndarray, list[float], float, float]] = []
            for row in raw_faces:
                face_row = row.astype(np.float32).copy()
                if scale < 1.0:
                    face_row[:14] /= scale
                w = float(face_row[2])
                h = float(face_row[3])
                score = float(face_row[14])
                if w < self.min_face_size or h < self.min_face_size:
                    continue

                aligned = self._recognizer.alignCrop(img, face_row)
                feat = self._recognizer.feature(aligned).flatten().astype(np.float32)
                norm = float(np.linalg.norm(feat))
                if norm > 1e-8:
                    feat = feat / norm

                gray_aligned = cv2.cvtColor(aligned, cv2.COLOR_BGR2GRAY)
                blur_score = float(cv2.Laplacian(gray_aligned, cv2.CV_64F).var())
                emb = [round(float(v), 6) for v in feat]
                candidates.append(((w * h) * score, face_row, emb, blur_score, score))

        candidates.sort(key=lambda item: item[0], reverse=True)
        results: list[DetectedFace] = []
        for _, face_row, emb, blur_score, score in candidates:
            bx = max(0, int(round(float(face_row[0]))))
            by = max(0, int(round(float(face_row[1]))))
            bw = max(1, min(iw - bx, int(round(float(face_row[2])))))
            bh = max(1, min(ih - by, int(round(float(face_row[3])))))

            pad_x = int(bw * 0.35)
            pad_y = int(bh * 0.40)
            x1 = max(0, bx - pad_x)
            y1 = max(0, by - pad_y)
            x2 = min(iw, bx + bw + pad_x)
            y2 = min(ih, by + bh + pad_y)
            crop = img[y1:y2, x1:x2]
            if crop.size == 0:
                crop = img
            ok, buf = cv2.imencode(".jpg", crop, [int(cv2.IMWRITE_JPEG_QUALITY), 92])
            if not ok:
                raise ValueError("Failed to encode face crop")

            results.append(
                DetectedFace(
                    bbox=(bx, by, bw, bh),
                    confidence=round(score, 3),
                    detector=self.DETECTOR_NAME,
                    cropped_jpeg=buf.tobytes(),
                    embedding=emb,
                    blur_score=round(blur_score, 2),
                    image_size=(iw, ih),
                )
            )
        return results

    def prepare_for_apilogy(
        self,
        image_bytes: bytes,
        bbox: tuple[int, int, int, int] | None = None,
        max_side: int = 384,
        jpeg_quality: int = 78,
    ) -> bytes:
        """Pastikan ukuran & margin wajah memenuhi syarat detektor Apilogy BigVision."""
        img = self.decode_image(image_bytes)
        if bbox is None:
            faces = self.detect_faces(image_bytes)
            if faces:
                bbox = faces[0].bbox

        ih, iw = img.shape[:2]
        if max(ih, iw) > max_side:
            scale = max_side / float(max(ih, iw))
            img = cv2.resize(
                img,
                (max(1, int(round(iw * scale))), max(1, int(round(ih * scale)))),
                interpolation=cv2.INTER_AREA,
            )
            if bbox is not None:
                bbox = (
                    int(round(bbox[0] * scale)),
                    int(round(bbox[1] * scale)),
                    max(1, int(round(bbox[2] * scale))),
                    max(1, int(round(bbox[3] * scale))),
                )
            ih, iw = img.shape[:2]

        if bbox is not None:
            bx, by, bw, bh = bbox
            min_margin = 0.25 * max(bw, bh)
            is_tight = (
                max(bw / max(iw, 1), bh / max(ih, 1)) > 0.48
                or bx < min_margin
                or by < min_margin
                or (iw - (bx + bw)) < min_margin
                or (ih - (by + bh)) < min_margin
            )
            if is_tight:
                target_w = max(iw, int(math.ceil(bw / 0.42)))
                target_h = max(ih, int(math.ceil(bh / 0.42)))
                min_pad = int(math.ceil(0.35 * max(bw, bh)))
                pad_left = max(0, min_pad - bx, (target_w - iw) // 2)
                pad_right = max(0, min_pad - (iw - (bx + bw)), target_w - iw - pad_left)
                pad_top = max(0, min_pad - by, (target_h - ih) // 2)
                pad_bottom = max(0, min_pad - (ih - (by + bh)), target_h - ih - pad_top)
                if pad_left or pad_right or pad_top or pad_bottom:
                    img = cv2.copyMakeBorder(
                        img, pad_top, pad_bottom, pad_left, pad_right, cv2.BORDER_REPLICATE
                    )
                    ih, iw = img.shape[:2]

        if max(ih, iw) > max_side:
            scale = max_side / float(max(ih, iw))
            img = cv2.resize(
                img,
                (max(1, int(round(iw * scale))), max(1, int(round(ih * scale)))),
                interpolation=cv2.INTER_AREA,
            )

        ok, buf = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), jpeg_quality])
        if not ok:
            raise ValueError("Failed to encode image for Apilogy")
        return buf.tobytes()
