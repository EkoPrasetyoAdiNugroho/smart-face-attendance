from __future__ import annotations

from dataclasses import dataclass
from typing import Any
import httpx


@dataclass
class FaceMatchResult:
    matched: bool
    similarity: float  # 0..100 scale
    provider: str
    raw: dict[str, Any]


@dataclass
class LivenessResult:
    passed: bool
    score: float  # 0..100 scale
    label: str
    raw: dict[str, Any]


def _parse_percent(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        val = float(value)
    except (TypeError, ValueError):
        return None
    if 0.0 < val <= 1.0:
        val *= 100.0
    return round(max(0.0, min(100.0, val)), 2)


def _extract_liveness_result(payload: Any) -> tuple[bool, float, str]:
    passed: bool | None = None
    score: float | None = None
    label: str | None = None

    def walk(obj: Any) -> None:
        nonlocal passed, score, label
        if isinstance(obj, dict):
            for k, v in obj.items():
                kl = k.lower()
                if kl in ("liveness", "label", "prediction", "status") and isinstance(v, str) and v.strip():
                    low = v.strip().lower()
                    if any(bad in low for bad in ("spoof", "fake", "not real", "not live", "attack", "print", "replay")):
                        if passed is None:
                            passed = False
                            label = low
                    elif low in ("real", "live", "genuine", "alive"):
                        if passed is None:
                            passed = True
                            label = low
                elif kl in ("is_live", "live", "real", "passed") and isinstance(v, bool) and passed is None:
                    passed = v
                    label = "real" if v else "spoof"
                elif kl in ("spoof", "is_spoof", "fake") and isinstance(v, bool) and passed is None:
                    passed = not v
                    label = "spoof" if v else "real"
                elif kl in ("confidence", "score", "probability", "percentage", "liveness_score") and score is None:
                    parsed = _parse_percent(v)
                    if parsed is not None:
                        score = parsed
                walk(v)
        elif isinstance(obj, list):
            for item in obj:
                walk(item)

    walk(payload)
    return bool(passed), (score if score is not None else 0.0), (label or "unknown")


def _extract_similarity_and_match(payload: Any, threshold: int) -> tuple[float, bool]:
    score: float | None = None
    explicit_match: bool | None = None

    def walk(obj: Any):
        nonlocal score, explicit_match
        if isinstance(obj, dict):
            for k, v in obj.items():
                kl = k.lower()
                if kl in ("similarity", "similarity_score", "percentage", "score", "confidence", "distance") and isinstance(
                    v, (int, float)
                ):
                    val = float(v)
                    if kl == "distance":
                        val = max(0.0, (1.0 - val) * 100.0) if val <= 1.0 else max(0.0, 100.0 - val)
                    elif 0.0 < val <= 1.0:
                        val = val * 100.0
                    if score is None or kl in ("similarity", "similarity_score", "percentage"):
                        score = round(val, 2)
                elif kl == "status" and isinstance(v, str):
                    vl = v.strip().lower()
                    if "person" in vl:
                        # BigVision FR: {"results": {"status": "same person" | "not same person", "percentage": N}}
                        explicit_match = vl == "same person"
                    elif "face not detected" in vl:
                        explicit_match = False
                elif kl in ("verified", "is_same", "is_match", "match", "same_person", "is_identical") and isinstance(
                    v, bool
                ):
                    explicit_match = v
                walk(v)
        elif isinstance(obj, list):
            for item in obj:
                walk(item)

    walk(payload)
    final_score = score if score is not None else (100.0 if explicit_match else 0.0)
    if explicit_match is not None and score is not None:
        matched = explicit_match and (final_score >= float(threshold))
    elif explicit_match is not None:
        matched = explicit_match
    else:
        matched = final_score >= float(threshold)
    return final_score, matched


class ApilogyClient:
    def __init__(
        self,
        api_key: str,
        base_url: str = "https://bigvision.api.apilogy.id/bigvision-fr-prod/1.0.0",
        timeout: float = 15.0,
        transport: httpx.BaseTransport | None = None,
    ):
        self.api_key = api_key.strip()
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._transport = transport
        self._http = httpx.Client(
            timeout=self.timeout,
            transport=self._transport,
            headers={
                "x-api-key": self.api_key,
                "Accept": "application/json",
            },
        )

    def close(self) -> None:
        self._http.close()

    def compare_faces(self, image_1_bytes: bytes, image_2_bytes: bytes, threshold: int = 70) -> FaceMatchResult:
        if not self.api_key:
            raise ValueError("APILOGY_API_KEY belum diisi")
        url = f"{self.base_url}/analytics/fr/face-similarity"
        files = {
            "image_1": ("capture.jpg", image_1_bytes, "image/jpeg"),
            "image_2": ("reference.jpg", image_2_bytes, "image/jpeg"),
        }
        data = {"threshold": str(int(threshold))}
        resp = self._http.post(url, files=files, data=data)
        resp.raise_for_status()
        payload = resp.json()
        sim, matched = _extract_similarity_and_match(payload, threshold)
        return FaceMatchResult(matched=matched, similarity=sim, provider="apilogy", raw=payload)

    def check_liveness(self, image_bytes: bytes, version: str = "v3") -> LivenessResult:
        if not self.api_key:
            raise ValueError("APILOGY_API_KEY belum diisi")
        url = f"{self.base_url}/analytics/fr/face-liveness/{version}"
        files = {"image": ("capture.jpg", image_bytes, "image/jpeg")}
        resp = self._http.post(url, files=files)
        if resp.status_code == 400 and "face not detected" in resp.text.lower():
            try:
                payload = resp.json()
            except Exception:
                payload = {"message": resp.text}
            return LivenessResult(passed=False, score=0.0, label="face_not_detected", raw=payload)
        resp.raise_for_status()
        payload = resp.json()
        passed, score, label = _extract_liveness_result(payload)
        return LivenessResult(passed=passed, score=score, label=label, raw=payload)

    def detect_face_remote(self, image_bytes: bytes, return_with_image: bool = False) -> dict[str, Any]:
        if not self.api_key:
            raise ValueError("APILOGY_API_KEY belum diisi")
        url = f"{self.base_url}/analytics/fr/face-detection"
        files = {"image": ("capture.jpg", image_bytes, "image/jpeg")}
        data = {"return_with_image": "true" if return_with_image else "false"}
        resp = self._http.post(url, files=files, data=data)
        resp.raise_for_status()
        return resp.json()
