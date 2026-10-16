import cv2
import numpy as np


class ImageEnhancer:
    """
    High-performance image quality enhancement module for low-pixel,
    degraded, or noisy camera streams:
      - CLAHE (Contrast Limited Adaptive Histogram Equalization) on LAB luminance
      - Lanczos4 / Bicubic high-quality upscaling to target resolution
      - Subtle unsharp masking for edge restoration (human/car silhouettes)
      - Diagnostic metrics computation (contrast, brightness, sharpness)
    """

    def __init__(self, target_width: int = 640, clip_limit: float = 2.5, grid_size: tuple = (8, 8)):
        self.target_width = target_width
        self.clip_limit = clip_limit
        self.grid_size = grid_size
        self._clahe = cv2.createCLAHE(clipLimit=clip_limit, tileGridSize=grid_size)

    @staticmethod
    def compute_metrics(frame: np.ndarray) -> dict:
        """
        Computes diagnostic quality metrics for a given frame:
          - contrast: standard deviation of pixel intensities
          - brightness: mean pixel intensity
          - sharpness: Laplacian variance (standard measure of blur/focus)
        """
        if frame is None or frame.size == 0:
            return {"contrast": 0.0, "brightness": 0.0, "sharpness": 0.0}

        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if len(frame.shape) == 3 else frame
        contrast = float(gray.std())
        brightness = float(gray.mean())
        sharpness = float(cv2.Laplacian(gray, cv2.CV_64F).var())
        return {
            "contrast": round(contrast, 2),
            "brightness": round(brightness, 2),
            "sharpness": round(sharpness, 2),
        }

    def enhance(self, frame: np.ndarray, upscale: bool = True):
        """
        Enhances frame quality for low-pixel cameras:
        Returns:
            enhanced_frame (np.ndarray): Enhanced BGR image
            scale_factor (float): Ratio of width after upscaling vs before (1.0 if not upscaled)
        """
        if frame is None or frame.size == 0:
            return frame, 1.0

        h, w = frame.shape[:2]

        # 1. CLAHE Contrast Equalization on Luminance (LAB color space)
        lab = cv2.cvtColor(frame, cv2.COLOR_BGR2LAB)
        l, a, b = cv2.split(lab)
        cl = self._clahe.apply(l)
        enhanced_lab = cv2.merge((cl, a, b))
        bgr = cv2.cvtColor(enhanced_lab, cv2.COLOR_LAB2BGR)

        # 2. Subtle Unsharp Masking to restore edges (vehicle boundaries, human silhouettes)
        gaussian = cv2.GaussianBlur(bgr, (0, 0), 2.0)
        sharpened = cv2.addWeighted(bgr, 1.35, gaussian, -0.35, 0)

        # 3. High-Quality Upscaling if frame is low resolution (< target_width)
        scale = 1.0
        if upscale and w < self.target_width:
            scale = self.target_width / float(w)
            target_h = int(round(h * scale))
            upscaled = cv2.resize(sharpened, (self.target_width, target_h), interpolation=cv2.INTER_LANCZOS4)
            return upscaled, scale

        return sharpened, scale
