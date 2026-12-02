"""Local lung segmentation with the pretrained CXAS U-Net / ResNet-50."""

import hashlib
import logging
import os
from functools import lru_cache
from numbers import Real
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import RLock

import cv2
import numpy as np
import requests

from src.config import CXAS_CACHE_DIR, CXAS_DEVICE
from src.exception import AppError, ValidationError
from src.processing.image_io import validate_grayscale_image

MODEL_FILENAME = "baseline_models_cxas_UNet_ResNet50_default_repack.pth"
MODEL_URL = (
    "https://github.com/mlmed/torchxrayvision/releases/download/v1/"
    + MODEL_FILENAME
)
MODEL_SHA256 = "44c0161a9a375b8bbe6df747c73959defce8c91c3b507ce575f5a1d5addee030"
ALGORITHM_VERSION = "cxas-unet-resnet50-xrv1.5.7-44c0161a-v1"
INPUT_SIZE = 512

_logger = logging.getLogger(__name__)
_model_lock = RLock()

def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()

def download_cxas_weights(cache_dir: Path = CXAS_CACHE_DIR) -> Path:
    """Download the pinned official checkpoint atomically and verify its digest."""
    cache_dir = Path(cache_dir)
    temporary_path = None
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
        destination = cache_dir / MODEL_FILENAME

        if destination.is_file():
            if _sha256(destination) != MODEL_SHA256:
                raise AppError(
                    "CXAS 모델 파일이 손상되었습니다. 모델 캐시의 가중치 파일을 "
                    "삭제한 뒤 다시 다운로드해 주세요."
                )
            return destination

        with NamedTemporaryFile(
            dir=cache_dir, suffix=".part", delete=False,
        ) as stream:
            temporary_path = Path(stream.name)
            digest = hashlib.sha256()

            with requests.get(
                MODEL_URL, stream=True, timeout=(15, 120),
            ) as response:
                response.raise_for_status()
                for chunk in response.iter_content(chunk_size=1024 * 1024):
                    if chunk:
                        digest.update(chunk)
                        stream.write(chunk)

        if digest.hexdigest() != MODEL_SHA256:
            raise AppError("다운로드한 CXAS 모델의 체크섬이 일치하지 않습니다.")

        os.replace(temporary_path, destination)
        return destination

    except (requests.RequestException, OSError) as error:
        _logger.exception("CXAS checkpoint download failed")
        raise AppError(
            "CXAS 모델 파일을 준비하지 못했습니다. "
            "네트워크와 모델 저장 경로를 확인해 주세요."
        ) from error

    finally:
        if temporary_path is not None:
            try:
                temporary_path.unlink(missing_ok=True)
            except OSError:
                _logger.warning(
                    "Could not remove temporary CXAS checkpoint: %s",
                    temporary_path,
                )

@lru_cache(maxsize=1)
def _load_model():
    # Keep the other algorithms usable without importing the AI runtime.
    try:
        import torch
        from torchxrayvision.baseline_models.chestx_anatomy import UNetResNet50
    except (ImportError, OSError, RuntimeError) as error:
        raise AppError(
            "폐 분할 패키지가 준비되지 않았습니다. "
            "python -m pip install -r requirements.txt 명령으로 설치해 주세요."
        ) from error

    device = CXAS_DEVICE
    if device == "auto":
        device = "cuda" if torch.cuda.is_available() else "cpu"

    if device not in {"cpu", "cuda", "mps"}:
        raise AppError("CXAS_DEVICE는 cpu, cuda, mps 또는 auto여야 합니다.")

    if device == "cuda" and not torch.cuda.is_available():
        raise AppError(
            "CUDA를 사용할 수 없습니다. CXAS_DEVICE를 cpu로 설정해 주세요."
        )

    if device == "mps" and not torch.backends.mps.is_available():
        raise AppError(
            "MPS를 사용할 수 없습니다. CXAS_DEVICE를 cpu로 설정해 주세요."
        )

    try:
        download_cxas_weights()
        model = UNetResNet50(weights=True, cache_dir=str(CXAS_CACHE_DIR))
        model = model.to(device).eval()
        lung_index = model.targets.index("lung")
    except AppError:
        raise
    except Exception as error:
        _logger.exception("CXAS model initialization failed")
        raise AppError(
            "CXAS 모델을 불러오지 못했습니다. 설치 환경과 가중치를 확인해 주세요."
        ) from error

    return torch, model, device, lung_index

def _predict_lung_probability(image: np.ndarray) -> np.ndarray:
    """Infer a whole-image lung probability map on the model's 512 x 512 grid."""
    with _model_lock:
        torch, model, device, lung_index = _load_model()
        try:
            # XRV expects [-1024, 1024], then repeats the channel and performs
            # CXAS ImageNet normalization inside the official wrapper.
            resized = cv2.resize(
                image,
                (INPUT_SIZE, INPUT_SIZE),
                interpolation=cv2.INTER_LINEAR,
            )
            normalized = resized.astype(np.float32) / 255.0 * 2048.0 - 1024.0
            tensor = (
                torch.from_numpy(normalized)
                .unsqueeze(0)
                .unsqueeze(0)
                .to(device)
            )

            with torch.inference_mode():
                logits = model(tensor)

                if tuple(logits.shape) != (
                    1, len(model.targets), INPUT_SIZE, INPUT_SIZE,
                ):
                    raise AppError("CXAS 모델 출력 형식이 올바르지 않습니다.")

                probability = (
                    logits[0, lung_index].sigmoid().float().cpu().numpy()
                )

        except AppError:
            raise
        except Exception as error:
            _logger.exception("CXAS inference failed")
            raise AppError(
                "폐 분할 추론에 실패했습니다. 실행 장치와 메모리를 확인해 주세요."
            ) from error

    return probability


def apply_segmentation(
    image: np.ndarray, *, threshold: float = 0.5, output: str = "masked",
) -> np.ndarray:
    """Return the masked radiograph or a 0/255 lung mask at the original size."""
    validate_grayscale_image(image)

    if (
        isinstance(threshold, bool)
        or not isinstance(threshold, Real)
        or not np.isfinite(threshold)
        or not 0 < threshold < 1
    ):
        raise ValidationError("폐 분할 임계값은 0보다 크고 1보다 작아야 합니다.")

    if not isinstance(output, str) or output not in {"masked", "mask"}:
        raise ValidationError(
            "폐 분할 결과 형식은 masked 또는 mask여야 합니다."
        )

    probability = _predict_lung_probability(image)
    if (
        probability.shape != (INPUT_SIZE, INPUT_SIZE)
        or not np.isfinite(probability).all()
        or np.any((probability < 0) | (probability > 1))
    ):
        raise AppError("CXAS 폐 분할 확률값이 올바르지 않습니다.")

    # Restore coordinates without cropping: keep masks aligned with original
    # pixels, ROI coordinates and DICOM distance measurements.
    rows, columns = image.shape
    probability = cv2.resize(
        probability,
        (columns, rows),
        interpolation=cv2.INTER_LINEAR,
    )
    mask = probability >= threshold

    if not mask.any():
        raise AppError(
            "폐 영역을 찾지 못했습니다. 흉부 X선 영상과 분할 임계값을 확인해 주세요."
        )

    if output == "mask":
        return mask.astype(np.uint8) * 255

    return np.where(mask, image, 0).astype(np.uint8)

if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(
        description="Download the official CXAS checkpoint."
    )
    parser.add_argument("--download", action="store_true", required=True)
    parser.parse_args()
    print(download_cxas_weights())
