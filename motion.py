import cv2
import numpy as np

class MotionDetector:
    """
    Tier 1 CPU-bound motion detector using Background Subtraction.
    Supports resolution-adaptive thresholding for low-pixel cameras.
    """
    def __init__(self, threshold="auto", history=500, varThreshold=16):
        self.threshold = threshold
        self.bg_subtractor = cv2.createBackgroundSubtractorMOG2(history=history, varThreshold=varThreshold, detectShadows=True)
        # Morphological kernels: open to remove isolated sensor noise, dilate to merge broken blobs
        self.kernel_open = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
        self.kernel_dilate = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))

    def get_effective_threshold(self, frame_shape):
        """Calculates adaptive threshold proportional to frame area if set to 'auto'."""
        if self.threshold == "auto" or self.threshold is None or str(self.threshold).lower() == "auto":
            h, w = frame_shape[:2]
            # 0.03% of frame area, clamped to minimum 25 pixels (e.g. ~25 px for 320x240, ~92 px for 640x480)
            return max(25, int(h * w * 0.0003))
        try:
            return max(10, int(self.threshold))
        except (ValueError, TypeError):
            return 100

    def check_motion(self, frame, roi_pixels=None):
        """
        Takes a BGR frame and an optional ROI polygon.
        Returns (has_motion: bool, fg_mask: np.ndarray, boxes: list)
        """
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        fg_mask = self.bg_subtractor.apply(gray)
        
        # Strictly enforce the ROI Boundary if provided
        if roi_pixels is not None and len(roi_pixels) > 2:
            roi_mask = np.zeros_like(fg_mask)
            pts = np.array(roi_pixels, dtype=np.int32)
            cv2.fillPoly(roi_mask, [pts], 255)
            fg_mask = cv2.bitwise_and(fg_mask, roi_mask)
            
        _, fg_mask = cv2.threshold(fg_mask, 254, 255, cv2.THRESH_BINARY)
        
        # Morphological open to remove noise, then dilate to connect small fragmented parts
        fg_mask = cv2.morphologyEx(fg_mask, cv2.MORPH_OPEN, self.kernel_open)
        fg_mask = cv2.dilate(fg_mask, self.kernel_dilate, iterations=1)
        
        # Find contours
        contours, _ = cv2.findContours(fg_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        
        effective_thresh = self.get_effective_threshold(frame.shape)
        has_motion = False
        boxes = []
        for contour in contours:
            if cv2.contourArea(contour) > effective_thresh:
                has_motion = True
                x, y, w, h = cv2.boundingRect(contour)
                boxes.append((x, y, w, h))
                
        return has_motion, fg_mask, boxes

